# run.md — the drain loop, lane lifecycles, and model ladder

Read by the orchestrator (`kiro-commander run`). The orchestrator NEVER does product
work; it only pulls cards, grades them, dispatches a lane subagent, reconciles the
result, and advances. Lanes are the three `skills/cmdr-*` files; the subagent reads
the lane skill plus the card.

## One cycle

Before the first cycle: `python3 scripts/preflight.py --for run`. Exit 1 means something
blocks a run (missing tool, `gh` not logged in, an unset secret a repo needs) — relay the
❌ lines and stop. It also moves the workspace repos to the base branch and fast-forwards
them, so a layer QA runs from a main checkout is current `dev`.

```
board.py list-ready ──► card? ──no──► report "queue empty", stop (exit clean)
       │ yes   (list-ready AGGREGATES across every board the workspace binds;
       │        each card carries a `config` field = the board it came from)
       ▼
board.py list-ready | router.py ──► grade ──► pick model (ladder below)
       │   (PIPE the card JSON straight in — router.py reads JSON on stdin/argv,
       │    never a hand-written description; it grades the first card of the array)
       ▼
card in "In Progress" AND multi-tenant-component playbook awaiting approval?
   ├─ not yet approved  ──► approval.py wait (see "Waiting for approval" below);
   │                        still no reply after the wait → say so, move on
   ├─ approved / no gate ──► dispatch BUILD lane subagent (subagent tool, model=picked)
   ▼
BUILD moves card → In Review ──► dispatch QA lane subagent
       │
       ▼
QA passes → card stays In Review ──► dispatch REVIEW lane subagent
QA fails  → card → Backlog ──► (Build picks up the rebuild next cycle)
       │
       ▼
REVIEW merges (gate) → card Dev Testing ──► comment PR link(s)
REVIEW bounces        → card Backlog/In Review ──► rebuild next cycle
REVIEW human-gate     → card stays In Progress + 🛑 comment ──► report, move on
       │
       ▼
loop to next Ready card until EVERY bound board drains
```

Every board verb that acts on ONE card (`get-card`, `comment`, `set-status`,
`check-approval`) must target the card's own board: pass `--config-name <card.config>`
whenever the workspace binds more than one board (a multi-repo workspace). With a
single bound board it is auto-selected and the flag can be omitted. `list-ready` is
the only verb that spans boards — never pass it a `--config-name`.

Dispatch each lane with kiro-cli's `subagent` tool to the matching **lane agent** —
`cmdr-build`, `cmdr-qa` or `cmdr-review` (configs in `agents/`, installed to
`~/.kiro/agents`). Each lane agent loads its own skill and carries least-privilege tools
and deny rules (Build/QA can't merge; Review can't write files; none can push to a
base branch or read `.env`). Pass the `item_id`, the card JSON (which includes its `config` field), `base_branch`, and the
picked `model`. A subagent runs in isolated context with the `read`/`write`/`shell`
toolset — every board/git/gh call it makes goes through `shell` (it has no
`grep`/`glob`, so the lane skills drive discovery through `board.py` and shell, not
those tools). The lane uses that `config` as `--config-name` on every board call it
makes. Wait for the subagent's completion event before dispatching the next lane for
THAT card. Independent cards may overlap up to the subagent cap, but serialize any two
cards that would write the same repo files or share the local dev stack (the
`multi-tenant-component` playbook uses the whole stack, so run those cards one at a time).

## Live dashboard
After preflight passes and the first card is dispatched (not before, so an empty queue opens
nothing), run `python3 scripts/dashboard.py start`. It starts the updater in the background and
opens the page in the browser (macOS `open`); a second call is a no-op. Each lane reports
`dashboard.py event start|finish` itself (see its skill). When the queue drains, or on `stop`,
run `python3 scripts/dashboard.py stop` (it leaves a final static page). The page is
`~/.kiro/kiro-commander/dashboard/index.html`; events are in `runs/<run>/events.jsonl`. A dashboard
failure never stops the run: mention it once and carry on.
## Waiting for approval
When a Build lane ends with "awaiting approval" the plan is on the card. Don't leave the user to find
that out: tell them in one line ("Plan for #<id> is on the issue: reply `approved`, or `not approved: <why>`")
and run `python3 scripts/approval.py --config-name <card.config> wait <id> --timeout 600` (repeat up to
3 times, 30 min in all; one call stays under the shell timeout). It returns JSON and an exit code:
- `0 approved` → dispatch the Build lane to resume (build the PRs).
- `4 rejected` → dispatch the Build lane in **revise** mode with the `reason`; it posts a new plan; wait again.
  If the reason says the revision cap is reached, set the card Blocked and ask the user in chat.
- `5 pending` after 30 min → stop waiting; say the card is parked, and that "continue" re-checks it.
The user can also approve in chat ("approved #<id>"): then post `approved` on the card with
`board.py comment` so the card keeps the record, and resume.
## Handoffs between lanes

Lanes share nothing but the card. Each lane ends by writing ONE structured handoff
comment (`scripts/handoff.py write`) and the next lane starts by reading it
(`handoff.py read <id> --from <lane>`): Build → QA (repos, worktrees, branches, PRs, gate
results), QA → Review (per-AC verdicts, evidence, `local_tests`), Review → Build on a bounce
(findings with file:line) or → done / human. `handoff.py` refuses a payload missing a
required field, so a lane can't hand off half a story. The orchestrator doesn't parse
handoffs; it routes by the card's status.

## Model ladder (router grade → subagent model)

| run flag | easy | medium | hard |
|---|---|---|---|
| (default) | haiku | sonnet | opus |
| `--low` | haiku | haiku | sonnet |
| `--high` | opus | opus | opus |
| `--model <m>` | pins `<m>` for every card, skips the ladder |

The names are tiers — map them to whatever concrete models the host exposes
(`kiro-cli chat --list-models`). A wrong grade costs a tier, never correctness.

## Resumability

State lives on the Monday board, not in orchestrator memory. `stop` comments
"stopped mid-flight" on in-flight cards and ends subagents; the next `run` reads the
board and resumes — a card left `In Progress`/`QA`/`Review` is re-dispatched to the
matching lane. This is why lanes must leave the card status accurate at every exit.

## The one human gate (multi-tenant-component playbook)

The `multi-tenant-component` playbook posts its plan, proposed Strapi schema and GraphQL
contract as a card comment and leaves the card in **In Progress** (this board has no separate
approval column). The commander waits for the verdict with `approval.py wait` (see "Waiting for
approval"); on a later `run` it re-checks with `approval.py check <id>`. The user replies
**`approved`** to go ahead or **`not approved: <reason>`** to get a revised plan. Once approved,
the playbook resumes. No other gate exists in the happy path — everything
else is hands-off (decisions Q2/Q3/Q11).

## Reconciliation honesty

- A dispatch receipt is not completion. Read the subagent's actual completion event.
- A lane's "done" claim is not a merge. Only the Review lane's post-merge
  confirmation (`gh pr view --json state,mergeCommit` → MERGED + ancestor sha) counts
  as Done.
- Report one message at start, one per card completion, one final summary. A quiet
  cycle is a successful cycle.
