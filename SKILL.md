---
name: kiro-commander
description: >-
  Board-driven autonomous build pipeline for kiro-cli, ported from
  EricTechPro/super-board (MIT). The board backend is PLUGGABLE — Monday.com or
  GitHub Issues, picked in config. Four verbs — onboard, status, run, stop — take the
  board's queue (Backlog) to drained across Build → Review → Security → QA lanes, each ticket run
  through those lanes in an isolated git worktree, self-correcting, merged only
  through a SHA-pinned merge gate. A fifth verb, `review <pr url>`, reviews someone else's GitHub PR with gh and posts one
  comment you approve. Domain-AGNOSTIC: a ticket can be any implementation
  task; when it names a PLAYBOOK (e.g. `multi-tenant-component-create`), the Build lane loads that
  playbook's contract. Use when the user says "kiro-commander", "drain my board",
  "run the commander", "kick off the autonomous loop", "stop the commander", or "review this PR <url>".
---

# kiro-commander — autonomous board → Build/QA/Review pipeline

**Add tickets to the queue, walk away, get reviewed PRs with proof.**

This pack is a faithful port of [super-board](https://github.com/EricTechPro/super-board)
(MIT © Eric Tech) rebuilt for **kiro-cli**, with a **pluggable board backend**: run it
on **Monday.com** (work) or **GitHub Issues** (personal projects — super-board's native
home) by changing one line in config. The architecture is identical either way: one
orchestrator drains a board and routes each ticket through four generic lanes
(Build → Review → Security → QA). What changed in the port:

| super-board (Claude Code) | kiro-commander (kiro-cli) |
|---|---|
| GitHub Projects board (only) | **pluggable board** — Monday OR GitHub Issues (`scripts/board.py`) |
| `claude -p` headless workers | **`subagent` tool** (kiro-cli's native delegation; v1.23+) |
| 6 Python guard hooks | the same hooks, as the pack's security layer (`hooks/`) |
| model router flags | **per-subagent `model` override** (`scripts/router.py`) |
| generic tickets only | generic tickets **+ playbooks** (`playbooks/`) — a ticket can carry a domain playbook |

## The pluggable board — read this first

Every board touch goes through ONE entry point, `scripts/board.py`, which resolves
the workspace's bound config(s) from the registry and dispatches to a provider module:

| provider | a "ticket" is | status is | auth | file |
|---|---|---|---|---|
| `monday` | a Monday item | a Status column label | `MONDAY_API_TOKEN` env | `scripts/providers/monday.py` |
| `github` | a GitHub issue | a `status:*` label | `gh auth` | `scripts/providers/github.py` |

Both expose the identical six-verb contract (`list-ready`, `get-card`, `comment`,
`set-status`, `check-approval`, `create-card`), so **the lanes and playbooks are
byte-identical for both backends** — they only ever call `board.py <verb>`. Adding a
third backend (Jira, Linear) is one new `providers/<name>.py` implementing those
functions.

### Config registry (per-workspace, reusable, multi-board)

The pack is GLOBAL and read-only; config lives in a registry under
`~/.kiro/kiro-commander/`, never inside the pack:

- `configs/<name>.json` — **named, reusable** board configs (the library). A shared
  Monday board is onboarded once and reused by many workspaces.
- `workspaces/<slug>/bindings.json` — which named configs a workspace uses, its
  `workspace_root` (recorded explicitly by onboard, never guessed), and the `default`.

A workspace can bind **many** configs — a multi-repo workspace (e.g. `multi-tenant`
with 4 GitHub repos) binds one config per repo. So:

- `board.py list-ready` **aggregates across every bound config** and tags each ticket
  with its source `config` field — one cycle drains the whole workspace.
- The single-ticket verbs (`get-card`, `comment`, `set-status`, `check-approval`) act on
  ONE config: auto-selected when the workspace binds exactly one, otherwise pass
  `--config-name <name>` (use the ticket's `config` tag from `list-ready`).
- `--config <path>` loads one file directly (ad-hoc / testing), bypassing the registry.

## Portability — the core is skills + stdlib

No pip, no runtime dependency beyond kiro-cli itself: the agent drives the drain loop
by following this skill, dispatching each lane with kiro-cli's native `subagent` tool.
You kick off each `run` yourself. Providers own their own auth (a token in env, or
`gh`); no managed credential, no vendor SDK.

## Verbs

## Invocation

Invoke this skill with **`/kiro-commander <verb>`** in kiro-cli chat (type `/` to see
it in the slash-command list), or just ask in plain English ("run kiro-commander
onboard"). The verb tells the skill what to do. The verbs are backed by real scripts
so they are deterministic, not improvised.

| Verb | Runs | What it does |
|---|---|---|
| `kiro-commander onboard` | you drive `scripts/onboard.py` in chat (see **Onboard** below) | workspace setup: checks tools and `gh` login, moves the workspace repos to the base branch, creates the board's status labels (backlog, in-progress, in-review, security, qa, human-review, done, blocked), writes a reusable `configs/<name>.json`, binds the workspace, and detects every repo's `verify_commands`. **You ask the user; the script does the work.** |
| `kiro-commander status` | `python3 scripts/status.py` | read-only snapshot: the 80-col Kanban (every ticket by lane), the Workers section (tickets in flight), Block reasons, and a Health line. ALWAYS run the script and **print its stdout verbatim inside a single fenced code block** — do not summarize, re-align, or collapse lanes; the fixed-width template is deliberate. If it exits with the onboard nudge, the pack is an un-onboarded stub: relay that and stop. Pass `--config-name <name>` only when the workspace binds many boards and you want just one. |
| `kiro-commander run` | `python3 scripts/preflight.py --for run`, then the drain loop (`references/run.md`) | stop if preflight exits 1 (relay its ❌ lines); else pull the next queue ticket, route it Build → Review → QA (looping on findings), merge after your final approval, repeat until the queue drains. After the first dispatch run `python3 scripts/dashboard.py start` (opens the live page); run `dashboard.py stop` when the queue drains. Resumable — state lives on the board. When a plan is posted, run `approval.py wait` in the same turn (never end the turn saying you will wait). |
| `kiro-commander add [<input>]` | `scripts/playbooks.py list`, then the chosen playbook's `INTAKE.md`, following `skills/cmdr-intake/SKILL.md` | the way to create a ticket: shows the numbered list of playbooks (or recognises the right one from what you gave, e.g. a Storybook URL), follows that playbook's `INTAKE.md` to draft the spec and acceptance criteria, and files it on your yes (option 0 is a plain task). Never starts a run. |
| `kiro-commander review <pr url>` (terminal: `kc review`, `kc rereview`) | `playbooks/pr-review/PLAYBOOK.md` (the `kc-review` agent), `scripts/pr_review.py`, the `cmdr-pr-review` sub-agent | review someone else's GitHub PR with `gh`: read it, run the checks, preview ONE comment for your approval, post it, and on a later `review` of the same PR tick off what was fixed. No board, no ticket, no score |
| `kc apply review <pr url>` | `scripts/apply_review.py`, then the `cmdr-pr-apply` agent (`playbooks/pr-apply-review/PLAYBOOK.md`) | the other half of `review`, for a PR **you wrote**: collects the open kc-review findings, unresolved threads (with their suggestion blocks), review summaries and comments; the agent shows a plan (apply / ask / skip per item) and waits for your `approved`, commits each change to the PR's own branch, pushes without force, then drafts replies you approve before they are posted. It refuses PRs by someone else, forks and closed PRs. It never merges and never resolves a thread. No board, no ticket. |
| `kc qa [status\|run\|build] [n]` | `scripts/qa.py`, and for `build` the `kc-qa` agent (`playbooks/qa/PLAYBOOK.md`) | QA for Strapi plugins from a suite committed in each plugin's repo (`e2e/`): `status` says what changed since the suite was built and what has no test (no Strapi, no tokens), `run` replays it on an isolated Strapi-only stack with Playwright and no AI, `build` has the agent inventory the plugin (`scripts/qa_inventory.py`: its code plus the running Strapi), generate the tests that need no judgement (`scripts/qa_generate.py`), write flows for the rest and open a draft PR. `kc audit` uses the same suite as its proof. |
| `kc audit` | `scripts/audit.py` (a terminal menu), then the `cmdr-audit` agent (`playbooks/security-audit/PLAYBOOK.md`) | standalone security audit outside the board: lists the workspace's repos and each Strapi plugin under `src/plugins` as numbered targets, you pick one (or several: `1,3,5-7`, `all`, `kc audit bulk`, run one by one by `scripts/audit_bulk.py`), and the agent audits it deeply against `references/security/` and the live state of each framework, fixes what it can prove on its own `security-audit-…` branches and opens draft PRs. It never merges and never pushes to a base branch. No ticket, no board. |
| `kiro-commander stop` | `run_gate.py end`, a `stopped` note (`note.py`) on in-flight tickets + end subagents | graceful shutdown (also `dashboard.py stop`). Next `run` resumes. |

If invoked with no verb, ask which one. `commands` or `help`: run `python3 scripts/commands.py --list` and show its output verbatim in a
code block (it is the one list of every kc command).

## Review a PR (`review <pr url>`)
This workflow is its own playbook, kept apart from the board: `playbooks/pr-review/PLAYBOOK.md` (the flow: read, review, preview, edit, post, watch)
and `playbooks/pr-review/REVIEWER.md` (the read-only sub-agent). In a terminal `kc review <url>` and `kc rereview <url>` start the `kc-review` agent
with it. Here in the chat, follow that playbook the same way: dispatch the `cmdr-pr-review` sub-agent, preview one comment, and post only after the person's yes.

## Onboard — you ask, the script works

Never run `onboard.py` with no flags: that is a terminal wizard and it refuses without
a terminal. Drive it like this, and keep every question in ONE short numbered message:

1. **Discover.** `python3 scripts/onboard.py --discover` prints JSON: the workspace root,
   each repo with its branch, `gh` login, boards already configured, and the preflight
   plan (which repos it would switch to the base branch or fast-forward, and why any are
   left alone). Change nothing yet.
2. **Fix blockers first, and STOP.** If `preflight.blocking` is non-empty, or any entry of
   `preflight.secrets` has `set: false`, do NOT ask the step-3 questions and do not run anything else.
   Reply with only this, filled in, and end your turn:
   > ⚠️ **Setup needed before onboarding.** <one line per missing item: what it is and what it stops>
   > 1. Type `/quit` to leave this chat.
   > 2. In your terminal run `kc env` (a hidden prompt; the value never goes through this chat).
   > 3. Run `kc onboard` again.
   For a missing secret (e.g. `FONTAWESOME_NPM_TOKEN`) the fix is always `kc env`. For `gh` not logged in:
   `gh auth login` in their terminal (it is interactive), then `kc onboard`. Never ask the user to paste a
   secret into the chat. Only if they explicitly say "continue anyway" may you go on to step 3, and then the
   ⚠️ block below stays at the end of every message.
3. **Ask** (one message, numbered, with your recommended answer on each):
   1. Workspace root — show `workspace_root`; confirm.
   2. Board: GitHub Issues (default) or Monday.
   3. **What kind of workspace is this?** Use `repos[].kind` from the discovery JSON to propose an answer:
      - **multi-tenant**: a shared back end (CMS, BFF, component library) and one frontend per tenant. Tickets for a tenant
        live on that tenant's frontend repo, and `tenant:` in the ticket decides which repos get PRs.
      - **single app**: one repo holds the app and its board.
      - **several repos, one shared board**: tickets for all of them live in one repo.
   4. **Which repos are boards?** (GitHub: list the discovered repos by number; never recommend a repo the user hasn't
      named, except as follows.) Multi-tenant: recommend the tenant frontends (the `nextjs frontend` repos) as the boards,
      ask each one's **tenant code** (short, lowercase: e.g. `tenant1`, `tenant2`; propose one from the repo name and let them
      correct it), and ask which tenant's board is the **default**. The shared repos (CMS, BFF, library) get a board only
      if they want to file tickets that are purely about them. Single app: that repo. Shared board: the one repo they pick.
      Monday: a board name to search; run `onboard.py --provider monday --search "<text>"` and let them pick an id.
   5. Base branch for PRs: default `dev`. Show `bases` from the discovery JSON: any repo whose `note` is non-empty has
      no `dev`, so its PRs will target its default branch (e.g. `main`); say so per repo so nothing is a surprise, and
      offer another name if they use one (`--base <name>`).
   6. OK to move these repos to the base branch and fast-forward them? List exactly what
      preflight would do. Repos with uncommitted work are never touched.
   **If they chose to continue anyway, or preflight reported any other warning, end that message with a
   warning block as its LAST lines.** Warnings above a list of questions get skipped, so repeat them at the bottom:
   > ⚠️ **Before you run anything:** `FONTAWESOME_NPM_TOKEN` is not set. Without it the agents can't install
   > packages in tenant1-app-fe, tenant2-app-fe or storybook-app, so a run will stop at once.
   > Fix: quit, run `kc env` in your terminal, then start `kc` again. `kc doctor` rechecks.
   Name each missing item, what it stops (which repos or lanes), and the one-line fix.
4. **Dry run.** For each board repo: `python3 scripts/onboard.py --root <root> --provider github --repo <owner/name>`
   (or `--provider monday --board <id>`). Show the plan and the detected verify commands. Then show the architecture the
   same way (it changes nothing without `--write`): multi-tenant
   `onboard.py --root <root> --architecture multi-tenant --tenant tenant1=<owner/repo> --tenant tenant2=<owner/repo> [--default <board>]` (`--default` is a board, i.e. the repo's config name such as `tenant1-app-fe`; a tenant code works too),
   single app or shared board `onboard.py --root <root> --architecture single|shared-board --default <board>`.
5. **On "yes":** run each board's command again plus `--write` (add `--base <name>` if they chose a base other than
   `dev`; add `--no-sync` if they declined step 3.6), then the architecture command plus `--write` (it needs the boards
   to exist first, so it runs last). Then relay: the labels created, the config paths, the verify commands written, which
   board each tenant's tickets land on, the default board, and the next step (`/kc add <storybook url>` files a ticket on
   the right board; or file an issue with the `status:backlog` label and a spec body; then `run`). **Close with the same
   ⚠ warning block again** if anything is still missing, since a run will fail without it.

To re-detect verify commands later: `onboard.py --root <root> --detect-verify` (preview),
then with `--write`.

## Start-up preflight

When you start, an `agentSpawn` hook has already run `scripts/preflight.py --for spawn`:
in an onboarded workspace it moved the repos to the base branch and fast-forwarded them
(never touching uncommitted work); anywhere else it only reports. Its report is in your
context — summarise it for the user in 2-4 lines before anything else.

## Orchestrator vs worker — the cardinal rule (ported verbatim from super-board)

kiro-commander is an **orchestrator, not a worker.** The session that invokes a verb:

- Validates preconditions, then **delegates all build / QA / review work to
  subagents** (kiro-cli's `subagent` tool), one ticket at a time through the lanes.
- **Never does product work itself.** It does not write component code, it does not
  patch a lane mid-run, it does not hold context across many tickets.
- If anything goes wrong, it captures the symptom and reports — it does **not**
  silently expand a ticket into a fix.

This is the rule that keeps the loop honest and the context small. Violate it and
the orchestrator's context fills with one ticket's detail and the drain stalls.

## The drain loop (`run`)

Read `references/run.md` for the full cycle, the loop cap and the two human gates. In summary:

**A ticket's path:** Backlog → In Progress (Build) → In Review (Review reads each repo's code and scores it 1-5) → Security
(audits the same commits against the secure-by-default standard) → QA (end-to-end test) → Human Review (you give the final
approval) → Done. Review and Security come **before** QA so a 20-minute stack isn't spent on code that needs rework or a
fix. Anything below a 5 goes back to In Progress (Build fixes, Review scores again); a critical, high or medium security
finding goes back to Build too, and the fix is code-reviewed and security-audited again before QA runs. A QA failure also goes back to Build, and the fix passes Review and Security again before QA retests. Only after a 5, a security approval **and** a QA
pass does a person see it. After the person replies `approved`, **they merge the PRs themselves** on GitHub (Strapi → BFF → Frontend); no agent ever merges. After
four builds the ticket parks as Blocked.

Each cycle finishes what is furthest along before starting new work (`board.py list-all`, one ticket at a time, in the
order Human Review → QA → Security → In Review → In Progress → Backlog):
1. **Human Review**: `approval.py check <id> --gate final`. `approved` → Review lane in **merge** mode. `not approved:
   <reason>` → back to Build with the reason. Pending → say so once and wait up to 30 minutes, then carry on.
2. **QA** → QA lane. **Security** → Security lane. **In Review** → Review lane in **review** mode. **In Progress** → Build lane (first pass after the
   plan approval, a resume, or a rebuild with the findings), or wait for the plan approval.
3. **Backlog** → `python3 scripts/board.py list-ready | python3 scripts/router.py` grades it easy/medium/hard (never a
   hand-written description). Each lane's model is its agent's own (`kc models`), not chosen per ticket.
Carry each ticket's `config` through its lanes: the single-ticket verbs (`get-card`/`comment`/`set-status`/`check-approval`)
need `--config-name <that config>` when the workspace binds more than one board.

The lanes: **Build** (`skills/cmdr-build`) works in its own worktree off each repo's base branch, opens draft PRs in the
owner's `/to-pr` format, and moves the ticket to In Review. **Review** (`skills/cmdr-review`) follows the owner's
`/self-review` plus the pipeline's extra checks, one repo at a time, scores each 1-5 (the ticket gets the lowest), and sends
a 5 on to Security. **Security** (`skills/cmdr-security`) audits those same commits against `references/security/` (the secure-by-default
standard, severity rating and diff-review method, all inside this pack), bounces a critical, high or medium finding to Build, and approves the rest to QA.
**QA** (`skills/cmdr-qa`) runs the isolated stack, writes and runs the committed Playwright spec,
screenshots per AC, then Human Review or back to In Progress. Review never merges without QA's pass and the person.

Report cadence (ported): one message at start, one per ticket completion, one final
summary. A quiet cycle is a successful cycle — never "nothing new".

## Playbooks — the generalization

A **playbook** is a ticket-type-specific contract the Build lane follows. The board, the lanes, the guards and the merge
gate are domain-agnostic; a playbook is the only place domain knowledge lives. **How a ticket gets its playbook:** it is
chosen when the ticket is created and written into the ticket's spec as `playbook: <name>`. The Build lane reads that line,
checks it with `scripts/playbooks.py check <name>`, and follows `playbooks/<name>/PLAYBOOK.md`. A ticket with no
`playbook:` line gets a generic "smallest safe change for the acceptance criteria" build (super-build's default).

**Component kinds.** The two component playbooks classify `content_source` (`static | collection | search | filter`) with
`scripts/classify.py` at intake, record it on the ticket when non-static, and follow `playbooks/multi-tenant-component-create/DYNAMIC.md`
(reuse existing `dynamic.*` components and shared BFF queries first; plan with `plan.py --data-source <kind>`).
**Choosing one is a numbered menu.** `/kc add` (with nothing, or when what you gave doesn't point at exactly one playbook)
runs `python3 scripts/playbooks.py list` and asks "Which one? Reply with a number": each entry says what the playbook is
for, when to use it, what you give it, and whether this workspace can use it; **0** is a plain task with no playbook.
Giving the input up front skips the menu (`/kc add <storybook url>` goes straight to `multi-tenant-component-create`).

**Adding a playbook = three files in `playbooks/<name>/`, nothing else to register:** `PLAYBOOK.md` (what the Build
lane follows), `INTAKE.md` (what to ask the user and which commands draft and file the ticket), and `playbook.json` (name,
title, summary, use_when, input, spec_fields, intake, status; optional `requires_architecture` and `min_grade`). It then
shows up in the menu by itself. `python3 scripts/playbooks.py validate` (also run by the test suite) refuses an
incomplete one. Shipped playbooks: `python3 scripts/playbooks.py list`.

## The full skill set (all 8 of super-board, ported)

| kiro-commander skill | ported from | role |
|---|---|---|
| `kiro-commander` (this file) | `super-board` | orchestrator — drains the Monday board |
| `cmdr-build` | `super-build` | Build lane (board-run) |
| `cmdr-qa` | `super-qa` | QA lane (board-run) |
| `cmdr-review` | `super-review` | Review lane (board-run) |
| `cmdr-security` | (new in this port) | Security lane: secure-by-default audit after Review, before QA (board-run) |
| `cmdr-collect` | `super-collect` | find problems → file Monday Backlog tickets |
| `cmdr-intake` | (new in this port) | picks a playbook from a numbered menu and files a ready ticket |
| `pr-review` playbook (`playbooks/pr-review/`) | (new in this port) | reviews someone else's GitHub PR with `gh`; you approve the one comment it posts (`kc review <url>`); host `kc-review`, reader `cmdr-pr-review` |
| `cmdr-ui-refine` | `ui-refine-loop` | standalone Impeccable critique→fix loop on one page |
| `cmdr-visual` | `visual` | one self-contained HTML page: recap / plan / map |
| `cmdr-git-sync` | `git-sync` | commit-per-change, pull, push without force |

`cmdr-ui-refine` and `cmdr-visual` carry super-board's logic largely intact, with
their file paths cleaned to the Kiro layout (`~/.kiro/skills`, `.kiro/` worktrees).
`cmdr-ui-refine` optionally uses the external `impeccable` skill; without it it falls
back to its built-in rubric and says so (never silent). See `PORTING.md` for the
complete verbatim / repurposed / replaced map.

## The Monday ticket contract

A Ready ticket drives a cycle unattended, so it must carry enough to run. See
`references/monday-card.md` for the full schema. Minimum:

- A **Component Spec** / **Task Spec** structured field — for a `multi-tenant-component-create` playbook:
  `playbook: multi-tenant-component-create | tenant: <tenant2|tenant1|tenant2,tenant1> | component: <Name> | source: <storybook url|folder|name>`.
- A **user story** (`As a <role>, I want <capability> so that <benefit>`) under a `### 🙋 User story` heading, above the
  criteria. Required on tickets `/kc add` creates; optional on older and hand-written ones (the lanes skip the story check).
- Acceptance criteria the Review lane can check.
- The pipeline's own **Status** column: `Ready → Needs Approval → Approved →
  In Progress → In Review → Security → QA → Human Review → Done` (and `Blocked`). The one human gate flips
  `Needs Approval → Approved` from Monday (decision Q11).

## Files

```
kiro-commander/
├── SKILL.md                    ← this file (orchestrator)
├── PORTING.md                  ← super-board → kiro-commander map (verbatim/repurposed/replaced)
├── install.sh                  ← copies the pack into the kiro-cli skills dir
├── skills/
│   ├── cmdr-build/SKILL.md     ← Build lane (generic; loads a playbook)
│   ├── cmdr-qa/SKILL.md        ← QA lane (evidence + committed spec)
│   ├── cmdr-review/SKILL.md    ← Review lane (merge gate)
│   ├── cmdr-security/SKILL.md  ← Security lane (secure-by-default audit, bounces or approves to QA)
│   ├── cmdr-collect/SKILL.md   ← find problems → Monday Backlog tickets
│   ├── cmdr-git-sync/SKILL.md  ← commit/pull/push, no force
│   ├── cmdr-ui-refine/         ← Impeccable critique→fix loop (verbatim port + refs + scripts)
│   └── cmdr-visual/            ← one HTML page: recap/plan/map (+ publish-map.sh → GitHub Pages)
├── playbooks/
│   └── multi-tenant-component-create/ ← Storybook→Strapi→BFF→Next.js playbook + e2e spec template
├── scripts/
│   ├── board.py                ← provider-agnostic board entry point (lanes call this)
│   ├── config_paths.py         ← config registry: named configs + per-workspace bindings
│   ├── onboard.py              ← workspace wizard (new/reuse boards → bindings)
│   ├── status.py               ← read-only 80-col Kanban snapshot (the `status` verb)
│   ├── handoff.py              ← write/read the structured lane-to-lane handoff on a ticket
│   ├── verify_detect.py        ← detect each repo's verify command (used by onboard)
│   ├── preflight.py            ← tools, gh login, secrets, sync repos to the base branch
│   ├── stack.sh                ← QA's isolated Strapi/BFF/frontend test stack (up/down/status)
│   ├── stack_launch.py         ← starts one stack service with its env file, in its own session
│   ├── providers/              ← monday.py (GraphQL) + github.py (gh); add Jira/Linear here
│   ├── router.py               ← grade a ticket easy/medium/hard
│   └── merge_gate.sh           ← optional terminal merge helper for a PERSON (agents are denied it)
├── agents/                     ← kiro-commander (orchestrator) + cmdr-build/qa/review lane agents
│                                 (install.sh copies them to ~/.kiro/agents)
├── tests/                      ← gate, stack, handoff and verify-detection tests (offline, no network)
├── hooks/                      ← guard-worktree-path/secrets/protected-push/delete-outside/
│   │                             key-literals + cleanup-wt (stdlib; the pack's security layer)
└── references/
    ├── run.md                  ← lane lifecycles + which model each lane uses
    ├── status.md               ← the `status` snapshot template + reason-tag vocabulary
    ├── monday-card.md          ← ticket schema + column model
    ├── security/               ← the Security lane's standard: secure-by-default, code-review, best-practices, severity-rating
    ├── config.json             ← starter STUB only (triggers the onboard nudge; real configs
    │                             live in ~/.kiro/kiro-commander/configs + workspaces/)
    └── common/                 ← writing-standard, block/ticket templates, decision-policy,
                                   worker-preamble, pr-author-notes (verbatim from super-board)
```

## Attribution

Ported from [EricTechPro/super-board](https://github.com/EricTechPro/super-board),
MIT © Eric Tech. The lane contracts, the orchestrator/worker rule, the merge gate,
the "review remembers" and adversarial-truth patterns, and the guard-hook set are
adapted from that project. Rebuilt for kiro-cli (the native `subagent` tool, guard
hooks as the security layer) and a pluggable board backend (`board.py` +
providers/monday.py + providers/github.py) by this workspace.
