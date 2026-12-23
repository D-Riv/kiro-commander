# run.md — the drain loop, lane lifecycles, and which model each lane uses

Read by the orchestrator (`kiro-commander run`). The orchestrator NEVER does product
work; it only pulls tickets, grades them, dispatches a lane subagent, reconciles the
result, and advances. Lanes are the four `skills/cmdr-*` files; the subagent reads
the lane skill plus the ticket.

## The ticket's path
```
Backlog ─► In Progress ─► In Review ─► Security ─► QA ─► Human Review ─► Done   (Blocked = parked for a person)
            (Build)       (Review:      (Security:   (QA:    (you: final
                           code, 1-5)    audit)       e2e)    approval; then merge)
```
- **Build** moves the ticket to **In Review** when its draft PRs are up.
- **Review** reads each repo's PR (the owner's /self-review plus the pipeline's extra checks) *before* any end-to-end
  test, scores every repo 1-5, and the ticket gets the lowest score. Below 5 → findings go back to **In Progress**
  (Build fixes, Review scores again). A **5** → **Security**.
- **Security** audits the same commits against `references/security/` (the secure-by-default standard) before any stack is started. A
  `critical`, `high` or `medium` finding that the change takes part in goes back to **In Progress** (Build fixes, Review scores the fix,
  Security audits again). An approval → **QA**. A check that could not run parks the ticket as **Blocked** for a person.
- **QA** runs the isolated stack and tests the whole flow. Fail → back to **In Progress** (the fix is code-reviewed
  again before QA retests). Pass → **Human Review**.
- **You** (Human Review) read the PRs and reply on the ticket: `approved` (then **you** merge them on GitHub, Strapi → BFF → Frontend;
  the run sets **Done** once all are merged) or `not approved: <reason>` (your reason goes back to Build as a finding; the loop repeats).
- The loop stops after **four builds**: the ticket is parked as Blocked with the latest findings for a person.
## One cycle
Before the first cycle: `python3 scripts/preflight.py --for run`. Exit 1 means something
blocks a run (missing tool, `gh` not logged in, an unset secret a repo needs) — relay the
❌ lines and stop. It also moves the workspace repos to their base branch and fast-forwards
them, so a layer QA runs from a main checkout is current.
State lives on the board, so each cycle starts from `python3 scripts/board.py list-all` (every bound board, each
ticket tagged with its `config` and `state`) and **finishes what is furthest along before starting new work**:
```
pick ONE ticket, in this priority order (ties: lowest item_id):
  1. Human Review ─► approval.py check <id> --gate final
        approved ─► pr_heads.py check <id> (moved or conflicting ─► back, see "Watching the PRs"); else post the ready-to-merge
                    note (see "After the final approval"), then merged.py check <id>: all merged ─► Done; else leave it, carry on
        rejected ─► rebuild (see "The loop cap"): ticket → In Progress, dispatch BUILD with the person's reason
        pending  ─► pr_heads.py check <id> first (moved ─► back to In Review, see "Watching the PRs"); else tell the user once ("#<id> is ready for your approval") and wait: approval.py wait --gate final
                    (see "Waiting for the human"); still pending → leave it, carry on with the other tickets
  2. QA         ─► pr_heads.py check <id>; moved ─► back to In Review (see "Watching the PRs"); else dispatch QA
  3. Security   ─► pr_heads.py check <id>; moved ─► back to In Review (see "Watching the PRs"); else dispatch SECURITY
  4. In Review  ─► dispatch REVIEW (mode=review)
  5. In Progress ─► plan awaiting approval? ─► approval.py wait (see "Waiting for approval")
                    otherwise dispatch BUILD (first pass after approval, a resume, or a rebuild)
  6. Backlog    ─► board.py list-ready | router.py ─► grade ─► dispatch BUILD
nothing left to pick ─► run_gate.py end, report the final summary and stop (tickets waiting on you are listed by name)
```
`list-ready` (Backlog only) AGGREGATES across every board the workspace binds; pipe its JSON straight into
`router.py`, which reads JSON on stdin/argv and grades the first ticket of the array. Never hand-write a description.
### The loop cap
Before dispatching Build for a ticket that already has a build, count them:
`python3 scripts/handoff.py --config-name <ticket.config> count <item_id> --from build`. At **4 or more**, don't build
again: `board.py set-status <item_id> "Blocked"` and post `note.py post <item_id> --kind capped --title "<ticket name>" --why "<the latest Review finding or rejection reason>" --next "read the findings, then decide: fix it by hand, change the ticket, or approve as is"`. Otherwise dispatch Build in rebuild mode
and pass it the reason (Review's findings, QA's failure, or the person's `not approved: …` text).
Every board verb that acts on ONE ticket (`get-card`, `comment`, `set-status`,
`check-approval`) must target the ticket's own board: pass `--config-name <ticket.config>`
whenever the workspace binds more than one board (a multi-repo workspace). With a
single bound board it is auto-selected and the flag can be omitted. `list-ready` is
the only verb that spans boards — never pass it a `--config-name`.

Dispatch each lane with kiro-cli's `subagent` tool to the matching **lane agent** —
`cmdr-build`, `cmdr-review`, `cmdr-security` or `cmdr-qa` (configs in `agents/`, installed to
`~/.kiro/agents`). Each lane agent loads its own skill and carries least-privilege tools
and deny rules (Build/QA can't merge; Review can't write files; none can push to a
base branch or read `.env`). Pass the `item_id`, the ticket JSON (which includes its `config` field), `base_branch` and the
router grade (each lane's model is its agent's own, set with `kc models`). A subagent runs in isolated context with the `read`/`write`/`shell`
toolset — every board/git/gh call it makes goes through `shell` (it has no
`grep`/`glob`, so the lane skills drive discovery through `board.py` and shell, not
those tools). The lane uses that `config` as `--config-name` on every board call it
makes. Wait for the subagent's completion event before dispatching the next lane for
THAT ticket. Independent tickets may overlap up to the subagent cap, but serialize any two
tickets that would write the same repo files or share the local dev stack (QA for the `multi-tenant-component-create` and
`multi-tenant-component-update` playbooks, and `multi-tenant-change` when it lists the frontend, starts the whole stack on fixed ports, so those tickets take turns in QA; Build and Review for
them may overlap, and a QA that finds another ticket's stack up must wait, never stop it).

## Live dashboard
After preflight passes and the first ticket is dispatched (not before, so an empty queue opens
nothing), run `python3 scripts/dashboard.py start`. It starts the updater in the background and
opens the page in the browser (macOS `open`); a second call is a no-op. Each lane reports
`dashboard.py event start|finish` itself (see its skill). When the queue drains, or on `stop`,
run `python3 scripts/dashboard.py stop` (it leaves a final static page). The page is
`~/.kiro/kiro-commander/dashboard/index.html`; events are in `runs/<run>/events.jsonl`. A dashboard
failure never stops the run: mention it once and carry on.
## Watching the PRs
Nothing polls GitHub on a timer. The PRs are checked at the moments a push would matter: Review and Security pin them at their start and end,
and the orchestrator checks before it dispatches Security or QA and before it tells you a ticket is ready (and on every wait for you):
`python3 scripts/pr_heads.py --config-name <ticket.config> check <id>` compares each PR's live head with the commit the newest
handoff vouches for (Review's 5/5, Security's approval, or QA's pass). Exit 0: carry on. **Exit 1** (new commits, or a PR closed or merged by hand):
the code QA would test, or you would approve, is not the code Review scored, or it no longer merges.
- **`conflicts` is non-empty** (dev moved on and a PR now conflicts): `board.py set-status <id> "In Progress"`, post
  `note.py post <id> --kind conflict --title "<repo>#<pr> conflicts with <base>" --why "<the files it lists>" --next "nothing: Build merges <base> in and resolves it"`,
  and dispatch Build in rebuild mode with that reason. It does not count toward the four-build cap. This goes before the moved-head case.
- Say it in one line ("#<id>: acme/fe#12 got 2 new commits since the review: fix typo; wip. Reviewing them again").
- `board.py set-status <id> "In Review"` and `note.py post <id> --kind moved --title "<repo>#<pr> got new commits" --why "<what arrived>" --next "nothing: Review checks the new commits next"`. Review runs next cycle against the live heads;
  Security and QA run again after a new 5. This is not a build, so it does not count toward the four-build cap.
- A PR that was merged or closed by hand: set the ticket Blocked and post `note.py post <id> --kind blocked --title "<repo>#<pr> was <merged|closed> by hand" --why "…" --next "decide whether the ticket is finished"`.
- If a ticket has been sent back for moving heads more than 3 times, set it Blocked with a `blocked` note ("the PRs keep changing").
- `pr_heads.py` exit 2 (GitHub or board unreachable): report it and leave the ticket where it is. Never treat an error as "unchanged".
## The run keeps itself going
`preflight.py --for run` marks the run active for the workspace, and the orchestrator agent has a Stop hook
(`scripts/run_gate.py stop-hook`). Every time you try to end a turn during a run, the hook reads the board: if a person answered a
gate it tells you what to dispatch, if a gate is still waiting it checks the ticket itself for about 9 minutes before letting you
stop (three rounds, then the run is parked), and if other tickets have work it tells you to carry on. Do what it says. When the
queue has drained, or the person says stop, run `python3 ~/.kiro/skills/kiro-commander/scripts/run_gate.py end`.
## Waiting for approval
**Never end your turn while a plan or a final approval is waiting for the person, and never write "I'll wait" unless the `wait` call below is the very next thing you run.** Saying you will wait does not wait: nothing polls the ticket for you, so a turn that ends there leaves the run stuck until the person types something.
When a Build lane ends with "awaiting approval" the plan is on the ticket. Don't leave the user to find
that out: tell them in one line ("Plan for #<id> is on the issue: reply `approved`, or `not approved: <why>`. I'm checking for your reply now; say `continue` if I stop.")
and **in the same turn** run `python3 scripts/approval.py --config-name <ticket.config> wait <id> --timeout 600` (repeat up to
3 times, 30 min in all; one call stays under the shell timeout). It returns JSON and an exit code:
- `0 approved` → dispatch the Build lane to resume (build the PRs). Build works out its own pass with `build_mode.py`, so it will not post a second plan.
- `4 rejected` → dispatch the Build lane in **revise** mode with the `reason`; it posts a new plan; wait again.
  If the reason says the revision cap is reached, set the ticket Blocked and ask the user in chat.
- `5 pending` after 30 min → stop waiting; say the ticket is parked, and that "continue" re-checks it. (Only now may the turn end.)
- The person says `continue` (or "I replied", or `/kc run`) at any time: run `approval.py check <id>` (and `build_mode.py <id>` tells Build which pass it is on) and act on the answer at once.
The user can also approve in chat ("approved #<id>"): then post `approved` on the ticket with
`board.py comment` so the ticket keeps the record, and resume.
## Waiting for the human
**Never end your turn while the final approval is waiting for the person, and never write "I'll wait" unless the `wait` call below is the very next thing you run.** Saying you will wait does not wait: nothing polls the ticket for you, so a turn that ends there leaves the run stuck until the person types something.
Run `pr_heads.py check <id>` before each `approval.py wait` call (see "Watching the PRs"): a push during your reading sends the ticket back to Review.
Human Review is the second place the loop waits on a person (the first is the plan). When a ticket is in Human Review
and the final gate is pending, say so in one line ("#<id> passed code review 5/5 and QA: read the PRs and reply
`approved`, or `not approved: <why>`") and run `python3 scripts/approval.py --config-name <ticket.config> wait <id> --gate final
--timeout 600` (repeat up to 3 times). Exit `0` → the person approved: see "After the final approval" (you never merge). Exit `4` → rebuild with the `reason`.
Exit `5` after 30 minutes → park it: the ticket stays in Human Review, the run finishes its other work, and the next
`run` re-checks it. The person can also approve in chat ("approved #<id>"): then post `approved` on the ticket with
`board.py comment` so the ticket keeps the record, and proceed.
## After the final approval: the person merges, you never do
No agent merges into a base branch (`dev`, `qa`, `main`), ever: not you, not a lane, not when someone asks in chat or on the
ticket. Every agent's permissions deny `gh pr merge`, `merge_gate.sh` and pushes to those branches. When the person replies
`approved` after QA's pass:
1. `python3 scripts/pr_heads.py --config-name <ticket.config> check <id>`. Moved or conflicting: send it back as usual.
2. Post once `note.py post <id> --kind info --title "Ready for you to merge" --why "Code review 5/5 and QA passed, and you approved" --next "merge on GitHub in this order: <Strapi PR>, then <BFF PR>, then <frontend PR>; the run sets the ticket Done once all are merged"`,
   listing every PR with its link in merge order (`--detail` for each). The ticket stays in **Human Review**.
3. `python3 scripts/merged.py --config-name <ticket.config> check <id>` on this and every later cycle: exit 0 (every PR merged by a
   person) → in each repo's main checkout run `python3 ~/.kiro/skills/kiro-commander/hooks/cleanup-wt.py --post-merge --managed-only`
   (removes only this pack's merged worktrees and branches), then `board.py set-status <id> "Done"`. Exit 1 → leave it in Human Review, say which PRs are still open, carry on with other
   tickets. A PR closed without merging: set the ticket Blocked with a `blocked` note so the person decides.
If the person asks you to merge, say no in one line and point them at the PRs. Done means a person merged everything.
## Handoffs between lanes

Lanes share nothing but the ticket. Each lane ends by writing ONE structured handoff
comment (`scripts/handoff.py write`) and the next lane starts by reading it
(`handoff.py read <id> --from <lane>`): Build → Review (repos, worktrees, branches, PRs, gate
results), Review → Security (the 5/5 and the reviewed heads), Security → QA (the audited heads and what to probe at runtime), QA → you (per-AC verdicts, evidence, `local_tests`), Review → Build on a bounce
(findings with file:line) or → done / human. Security → Build on a bounce (findings with tier, CWE id and rule ID). `handoff.py` refuses a payload missing a
required field, so a lane can't hand off half a story. The orchestrator doesn't parse
handoffs; it routes by the ticket's status.

## Which model each lane runs on
Each lane runs on the `model` in its own agent config (`~/.kiro/agents/<name>.json`), set by the person with `kc models`
(unset means Kiro's default). A sub-agent is started with its agent config, so you can't change a lane's model per ticket:
don't pick, pass or promise one. The router's grade still decides the playbook's minimum effort and how carefully to plan,
not the model. If the person asks to spend less or more on a run, tell them `kc models` (for example a cheaper model for QA,
a stronger one for Review) and that it applies to the next session.
## Resumability

State lives on the board, not in orchestrator memory. `stop` runs `run_gate.py end` (so the Stop hook lets the turn end), posts a
`note.py post <id> --kind stopped --title "stopped mid-flight" --why "<where it was>" --next "nothing: the next run resumes it"` on in-flight tickets and ends subagents; the next `run` reads the
board and resumes — a ticket left in `In Progress`, `QA`, `In Review` or `Human Review` is
re-dispatched to the matching lane. This is why lanes must leave the ticket status accurate at every exit.

## The two human gates
1. **The plan** (multi-tenant-component-create playbook). The playbook posts its plan, proposed Strapi schema and GraphQL
   contract as a ticket comment and leaves the ticket in **In Progress**. The commander waits for the verdict with
   `approval.py wait` (see "Waiting for approval"); on a later `run` it re-checks with `approval.py check <id>`. The
   user replies **`approved`** to go ahead or **`not approved: <reason>`** to get a revised plan.
2. **The final approval.** After the code review scores a ticket 5/5 and QA passes, the ticket sits in **Human Review** until the person
   replies **`approved`** (then they merge the PRs themselves) or **`not approved: <reason>`** (rework). `approval.py ... --gate final` reads it.
Nothing else needs the person: every other step, including the QA ↔ Build ↔ Review loop, is hands-off.
## Comments on a ticket
Anything you post on the ticket that is not your handoff or the plan goes through `note.py`, never a free-typed `board.py comment`: `python3 ~/.kiro/skills/kiro-commander/scripts/note.py --config-name <ticket.config> post <item_id> --kind blocked --title "<short>" --why "<what happened>" --next "<what a person should do>" [--detail "<bullet>"] [--log <file>]` (kinds: `blocked`, `moved`, `stopped`, `capped`, `info`). It gives every note the same shape, masks tokens in a log, and refuses markdown GitHub would not render.
The handoffs and the plan are already formatted; `board.py comment` refuses markdown GitHub would not render (an unclosed code block, a table with a different number of cells in a row, HTML that is stripped).
## Reconciliation honesty

- A dispatch receipt is not completion. Read the subagent's actual completion event.
- A lane's "done" claim is not a merge. Only the Review lane's post-merge
  confirmation (`gh pr view --json state,mergeCommit` → MERGED + ancestor sha) counts
  as Done.
- Report one message at start, one per ticket completion, one final summary. A quiet
  cycle is a successful cycle.
