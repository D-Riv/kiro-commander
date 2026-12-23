---
name: cmdr-collect
description: >-
  Find problems in the project and file them as tickets into the Monday Backlog — the
  kiro-commander board then fixes them (ported from super-board's super-collect, MIT).
  Sources: sentry (app errors), posthog (exceptions, rage/dead clicks, failure events,
  web vitals, tracking gaps), github (open issues not on the board), prs (recurring
  problems in merged PRs + review comments), architecture (refactor findings), plus
  custom sources. Each candidate is checked by one fresh verifier before filing.
  Dry-run by default. Use when the user says "collect", "cmdr-collect", "triage errors
  onto the board", "what keeps breaking", or "find refactors".
---

# cmdr-collect — find problems, file them into the Monday Backlog

One job: find problems and file tickets into the board's **Backlog** status. The
kiro-commander loop fixes them. cmdr-collect never builds, never edits app code, and
never moves a ticket to `Ready` — a human (or `status` review) decides that.

## Invocation

| Command | Does |
|---|---|
| `cmdr-collect` | every source enabled in `config.json → collect.sources` |
| `cmdr-collect <source…>` | just those: `sentry`, `posthog`, `github`, `prs`, `architecture`, or a custom source name |
| `--since 30d` / `--since 2026-09-01` | window; default `collect.window_days`, else 14 |
| `--yes` | file without the confirm step (never skips verify or dedupe) |

Default is **dry-run**: show the plan table, file on confirm.

## How it differs from the super-board original

- Tickets are filed via `scripts/board.py` into the **Backlog** status label of the
  workspace's **default** bound board (or a specific one with `--config-name <name>`),
  NOT a GitHub Project column. In a multi-board workspace, pick the board the problem
  belongs to (e.g. a frontend bug → the frontend repo's config).
- Secrets (`SENTRY_AUTH_TOKEN`, `POSTHOG_PERSONAL_API_KEY`) come only from the nearest
  `.env` walking up; never printed. Same as the original.
- The fetchers (`collect_sentry.py`, `collect_posthog.py`, `collect_prs.py`) are
  OPTIONAL add-ons — they are the one part of super-collect that ships as separate
  scripts this port does not yet include. Until they are added, the `github`, `prs`
  and `architecture` sources work with `gh` + a read-only sub-agent (no extra script);
  `sentry`/`posthog` report `unavailable` with a one-line "fetcher not installed"
  until you drop the scripts into `scripts/collect/`. A source that cannot be reached
  is `unavailable`, never `empty`.

## Sources

| Source | Fetch | Candidate → ticket |
|---|---|---|
| `github` | `gh issue list --state open --json number,title,body,labels,url --limit 300`, minus issues already represented on the Monday board | real work → **adopt** (link the issue in the ticket body), never copied |
| `prs` | one GraphQL search `is:pr is:merged merged:>=DATE` with comments, reviews, review threads | one recurring root cause → `fix`/`refactor`/`feature`, fp `prs|<area>|<cause>` |
| `architecture` | read-only finder sub-agent (below) | one finding → `refactor`, fp `arch|<module>|<slug>` |
| `sentry` / `posthog` / custom | optional fetcher scripts under `scripts/collect/` | as the super-board original; `unavailable` until installed |

### architecture — the finder
Spawn one fresh, **read-only** sub-agent (edits nothing, commits nothing). It uses,
in order of what is installed: mattpocock `improve-codebase-architecture` (findings
only, skip its HTML/grilling), `codebase-design` (module, interface, depth, seam,
deletion test), plus `ponytail-audit` for over-engineering. It reads any
`CONTEXT.md`/ADRs and does not re-open a recorded decision. Returns
`{module, problem, finding, files, why, severity}`; each finding = one `refactor`
ticket with Problem · Context · Fix · Acceptance Criteria · Risk. Cap at
`collect.architecture.max_findings` (5).

### prs — what to look for
Problems that **recur**, not one-off nits: the same finding shape on 2+ PRs; a
cmdr-review finding marked `fixed` that returns `not fixed`; unresolved threads
pointing at a real defect; a skill/prompt whose reports keep missing the same thing.
Cluster by **root cause at a shared boundary**. One ticket per cause with Problem,
Context, Evidence (every PR + comment link), Fix (names the root cause), AC (at least
one regression check that would have caught it), Risk.

## Verify — one fresh verifier per candidate
Before anything is filed, each candidate goes to **one** fresh verifier sub-agent
(no debate panel). Give it the candidate JSON, the board snapshot and the window.
It checks: **Real** (evidence holds — open the cited event/PR/code), **Still
happening**, **Already fixed** (a closed issue / merged PR that matches + the
fingerprint; a landed refactor counts), **Duplicate** (same symptom + route/module as
an existing ticket). Verdict: `file | drop-fixed | drop-stale | drop-noise |
duplicate | needs-triage`. Unclear is NOT a drop → `needs-triage` files with that
label. Report every drop with its evidence.

## Filing
File each ticket with `scripts/board.py create-card "<title>" "<spec body>"` (add
`--config-name <name>` to target a specific board in a multi-board workspace; omit to
use the default). create-card puts the ticket in the **Backlog/queue** status with the
spec body in the Task Spec field (Monday) or the issue body after the spec marker
(GitHub), so the loop picks it up. The spec body carries Problem · Context · Fix ·
Acceptance Criteria · Risk (bugs add an Evidence table). Record a `collect:<source>`
note in the body. Fingerprint per source (the filer rejects a mismatch):
`prs|<area>|<cause>`, `arch|<module>|<slug>`, `github|<n>`, etc. **Dedupe** is
exact-fingerprint, board-wide: an open hit gets a "Seen again" comment; a closed-only
hit is a recurrence, filed again naming the old ticket. Dry-run shows one table
(`would-file` / `duplicate` / `recurrence` / `would-adopt` + the verifier's drops),
waits for confirm, reruns with `--yes`.

## Report
```
## cmdr-collect: <project> · since <date> (<n>d)
Coverage  github: read 7 | prs: 23 PRs, 6 reports | architecture: 4
Filed     <ticket> refactor <title> (arch|bff-transform|null-media)
Duplicate <ticket> ← PR #301 (comment added)
Dropped   <candidate> drop-fixed — merged in #377, not seen since
Next      review the Backlog in Monday — nothing here is in Ready
```

## Common pitfalls
- One ticket per error event (group by symptom + boundary first).
- Skipping the verifier because the count looks big (volume ≠ still happening).
- Dropping an unclear candidate (file it `needs-triage`).
- Copying a user's issue into a new one (adopt it).
- Editing app code or moving anything to `Ready` (collect files; the loop runs).
