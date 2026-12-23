---
name: cmdr-build
description: >-
  Build lane of the kiro-commander pipeline (ported from super-board's super-build,
  MIT). Takes one Monday Ready ticket into its own git worktree off the base branch,
  makes the smallest safe change test-first (TDD, ponytail simplest-first, official
  docs before any third-party surface), opens a DRAFT PR, and moves the ticket to In Review (code review comes before QA).
  It NEVER merges — merges go through the Review lane's SHA-pinned merge gate. When
  the ticket names a playbook, it loads playbooks/<name>/PLAYBOOK.md and follows that
  contract instead of a generic build. Invoked by the kiro-commander orchestrator via
  kiro-cli's `subagent` tool, one ticket at a time.
---

# cmdr-build — Build lane

You are a **worker**, launched by the kiro-commander orchestrator for exactly ONE
ticket. Do the ticket's work, open a draft PR, hand it to QA, and exit. You never merge,
never touch another ticket, never move a ticket to Done.

## Inputs the orchestrator hands you

- `item_id` — the ticket id.
- `ticket` JSON (from `board.py get-card`): name, spec field, acceptance criteria, and a
  `config` field naming the board this ticket lives on.
- `base_branch` — the ticket board's base branch. **Each repo has its own:** for every repo you touch run
  `python3 ~/.kiro/skills/kiro-commander/scripts/base_branch.py <repo-dir>` (it prints `dev`, or the repo's default
  branch such as `main` when it has no `dev`, and says why on stderr). Cut from it, and open the PR into it.
- your model is your agent's own (set with `kc models`); nothing to choose.

**Board calls:** every `board.py` command below acts on this ticket's board — pass
`--config-name <ticket.config>` (e.g. `board.py --config-name <ticket.config> set-status …`)
whenever the workspace binds more than one board. With a single board it is
auto-selected and the flag may be omitted. The examples below omit it for brevity.

## Comments on the ticket
Your handoff and the plan are formatted for you (`handoff.py`, `plan.py`). Anything you post on the ticket that is not your handoff or the plan goes through `note.py`, never a free-typed `board.py comment`: `python3 ~/.kiro/skills/kiro-commander/scripts/note.py --config-name <ticket.config> post <item_id> --kind blocked --title "<short>" --why "<what happened>" --next "<what a person should do>" [--detail "<bullet>"] [--log <file>]` (kinds: `blocked`, `moved`, `stopped`, `capped`, `info`). It gives every note the same shape, masks tokens in a log, and refuses markdown GitHub would not render.
## Dashboard events (one line at each end)
The live dashboard shows which agent is working on which ticket. First thing, tell it you
started; last thing (on every exit: pass, fail, blocked), tell it you finished:
`python3 ~/.kiro/skills/kiro-commander/scripts/dashboard.py event start --card <item_id> --lane build --summary "<5 words>"`
and `… event finish --card <item_id> --lane build --summary "<outcome>"`. Never let a failure
here stop your work.
## Which pass is this? (do this first, every time)
You start with no memory, so ask the ticket: `python3 ~/.kiro/skills/kiro-commander/scripts/build_mode.py --config-name <ticket.config> <item_id>`.
It prints `{mode, reason, …}`; do exactly what the mode says and nothing else:
| mode | what you do |
|---|---|
| `plan` | the playbook has an approval gate and no plan is posted: do discovery, post the plan (`plan.py`), report "awaiting approval", exit. Write nothing to any repo |
| `wait` | a plan is posted and unanswered: change nothing, report "awaiting approval", exit. Never post a second plan |
| `revise` | the person replied `not approved`: see "Lifecycle (revise the plan)" below, with `reason` |
| `build` | no gate, or the plan is approved, and nothing was built yet: the first-pass steps below. This may be a retry after a crash or `stop`, so before you create anything run `python3 scripts/worktree.py find --id <item_id>` and `gh pr list --repo <r> --head <branch>` for each repo: reuse the worktrees, branches and open PRs that already exist, and continue from what is committed instead of starting over |
| `rebuild` | the ticket was built before and came back: see "Lifecycle (rebuild)" below |
| `blocked` | the ticket names a playbook that doesn't exist: set it Blocked with `reason` and exit |
## Lifecycle (first pass)

1. **Lock + announce.** `python3 scripts/board.py set-status <item_id> "In Progress"`
   (no extra "picked this up" comment: the dashboard and the final handoff say it)
2. **Worktree off the base branch.** Create it with `python3 ~/.kiro/skills/kiro-commander/scripts/worktree.py add --repo <repo dir> --branch <branch> --id <item_id>`
   (a bare `git worktree add` is denied): it cuts from that repo's base branch, puts the worktree under the pack's managed root so the
   merge gate can clean it up, and returns the existing one if you run it again. Branch name `cmdr/<slug>-<item_id>`
   unless the ticket's playbook sets its own naming (read step 3 first; it wins; branch names use hyphens, never `/`).
3. **Playbook check.** If the ticket's spec field has `playbook: <name>`, run
   `python3 ~/.kiro/skills/kiro-commander/scripts/playbooks.py check <name>` (exit 1 prints the playbooks that exist), then read
   `playbooks/<name>/PLAYBOOK.md` and follow it verbatim — it owns the file contract,
   the approval gate, the build order and its branch naming. A named playbook with no
   file is a typo or a stale name: set the ticket `Blocked` and exit — do not fall back to
   a generic build. No playbook → generic build (step 4).
4. **Docs before outside-tool code.** If the ticket touches a third-party API/SDK, an
   upgrade, or auth/billing, read the CURRENT official docs for that exact surface
   and version first. Cite them as `Docs:` bullets in the PR body. No outside tool →
   `Docs: none needed`.
5. **Smallest safe change, test-first.** Apply the ponytail ladder (does it need to
   exist? already in the codebase? stdlib/native? installed dep? one line?). Write
   the test red first, make it green. Keep the diff under the PR size cap
   (`merge_policy.auto_max_lines`, default 400; lockfiles, generated files and snapshots excluded). If it
   grows past the cap, STOP, push what you have as a draft, and propose a vertical
   split in a PR comment — never pad past the cap to "finish". **A ticket with a playbook is exempt:** the playbook decides what
   belongs in each PR (a three-layer component can't be split by line count), so follow it, keep each PR to what it lists, and say in
   the PR how big it is and what is generated.
5b. **Stay mergeable.** Before every push and every handoff, in each worktree: `git fetch origin <base>` then
   `git merge --no-edit origin/<base>` (merge, never rebase: a rebase needs a force-push, which is denied). If it conflicts, resolve it:
   - `package.json` dependency lines: keep the **newer** version when it still has what this ticket needs (check the package's
     published `.d.ts` for the export), else keep yours and say why in the PR; never hand-merge `package-lock.json`: take the base's,
     then reinstall with `python3 scripts/npm_secure.py install` so it is regenerated for the resolved `package.json`.
   - One-line lists (barrels, constants, fragments, renderers, `types.ts`, `section.go`, populate maps): keep both sides' lines.
   - Generated files (`types/generated/*`, `schema-combined.graphql`): don't edit; take the base's and regenerate.
   - Anything else: resolve by reading both sides; if the two changes truly contradict, set the ticket Blocked with both versions.
   Then re-run that repo's gates and commit the merge. `python3 scripts/pr_heads.py --config-name <ticket.config> check <item_id>`
   after your push must list no `conflicts`.
6. **Commit + push** to the feature branch (guard-protected-push blocks a push to a
   protected branch; always push the named feature branch).
7. **Open a DRAFT PR** per repo touched, using the owner's `/to-pr` template in `references/pr-template.md`:
   the six sections (Summary, What Changed, How to Test, Affected Files / Areas, Related, Checklist) filled from the
   real diff (`git log --oneline <base>..HEAD`, `git diff <base>..HEAD --stat`), no bracketed placeholders left, a
   title under 70 characters, and a branch named with `-` and ending in `-<your initials>` (`python3 ~/.kiro/skills/kiro-commander/scripts/initials.py`). Put `Docs: …` under What Changed.
   Related has `Refs <ticket url>` (`Closes #<n>` only when the issue is in this repo), the sibling PRs and the merge
   order. Tick only the checklist items you can confirm from the diff or your own logs. Write the body to a file,
   then `python3 scripts/pr_lint.py --title "<title>" --body-file <file> --branch <branch>` must say it matches before
   you run `gh pr create --draft --base <base> --assignee @me --title "<title>" --body-file <file>`.
8. **Hand off.** Write the handoff QA starts from (it renders as the one readable "build done" comment with a PR table and the checks; do not post a second prose summary), then move the ticket:
   ```bash
   python3 scripts/handoff.py --config-name <ticket.config> write <item_id> --file - <<'JSON'
   {"from": "build", "to": "review", "summary": "<one line>", "tenant": "<tenant1|tenant2|->",
    "repos": [{"repo": "<owner/name>", "role": "<strapi|bff|frontend|…>", "branch": "<branch>",
               "worktree": "<absolute path>", "pr": <number>, "head": "<sha>"}],
    "gates": [{"cmd": "<exact command>", "result": "pass|fail|skipped", "note": "<why, if not pass>"}],
    "unverified": ["<anything you could not check>"]}
   JSON
   ```
   One `repos` entry per changed repo. The command refuses (exit 2) if a required field is
   missing; fix it and re-run. Then `board.py set-status <item_id> "In Review"` (Review reads each repo's code next; Security audits it and QA tests it only after Review scores it 5). Leave the worktree in place: once a person has merged the PR,
   the orchestrator removes it (`cleanup-wt.py --post-merge --managed-only`).
   Commit everything: a worktree with uncommitted changes is kept. Exit.

When the ticket's playbook is `multi-tenant-change`, post the plan with `plan.py post --playbook multi-tenant-change --layers <the spec's layers:>`;
it needs a section per listed layer. When the ticket's spec has a `content_source:` other than static, post the plan with `plan.py post --data-source <that value>`
and follow the playbook's DYNAMIC.md.
## Lifecycle (revise the plan — the human replied `not approved: …`)
The orchestrator hands you the reviewer's reason. Re-run only the discovery the reason touches, update the
plan, and post it with `plan.py post` including a **What changed** section that quotes the reason.
Write nothing to any repo. Report event `finish` with "plan revised, awaiting approval" and exit.
## Lifecycle (rebuild: Review scored it below 5, Security found a blocking issue, QA failed it, or the person rejected it)
The ticket comes back to you as **In Progress** with a handoff addressed to you. Each time round, you fix, Review scores
the code again, Security audits it once it is a 5, QA tests it after that, and the loop ends only when QA passes and the person approves.
1. Read what you were sent: `python3 scripts/handoff.py --config-name <ticket.config> read <item_id> --to build`. Always do step 5b
   (merge the base in, resolve conflicts) first, whatever else you were sent. If a merge conflict was the **only** reason the ticket came
   back, add `"cause": "conflict"` to your handoff: it doesn't count toward the four-build cap. QA's spec commit (`e2e/`) is on the
   frontend branch; keep it.
   Review's findings (each with an id and file:line, scored 1-4, per repo), Security's findings (ids `S1`…, each with its tier, CWE id and the
   secure-by-default rule it breaks; `critical`, `high` and `medium` ones are blocking: fix the cause, add the regression test that fails without
   the fix, and check the same pattern elsewhere in the repo, as `references/security/secure-by-default.md` → *Fixing a vulnerability* says) or QA's failing ACs (expected, actual, repro). If the
   newest comments are a person's `not approved: <reason>` after a 5/5, that reason is the work: treat it as a
   **must** finding. Also read each PR's review comments.
2. Fix every **must** and **should** finding at the cited file:line (suggestions are optional; do them only if free).
   Don't widen scope. Re-run the verification the finding implies, plus the repo's gates.
3. Commit + push to the SAME branch, and update the PR body if the change affects it (`pr_lint.py` must still pass).
   Confirm every cited finding is addressed; say how, per id.
4. Write a new build → review handoff (same shape as step 8; `summary` lists which finding ids you fixed and how), then
   `board.py set-status <item_id> "In Review"`. Review looks at your fix first, Security audits it next; QA retests the whole flow after both. Exit.
## Hard rules (ported from super-build)
- **Secrets are not yours to see.** Install packages with `python3 ~/.kiro/skills/kiro-commander/scripts/npm_secure.py install|ci` (never a bare `npm`): it passes the
  token saved by `kc env` to npm and scrubs it from the output. Never print, echo, search for or ask the user for
  a token; if an install fails for a missing token, set the ticket Blocked and say "run `kc env`".

- **Never merge.** The Review lane owns merge, through the gate, pinned to the SHA
  it reviewed.
- **Read the ticket's user story** (`python3 scripts/story.py extract <file>` on the body; none on older tickets): build so
  that the role in it can do what it asks. The criteria decide done-ness; the story tells you the intent behind them.
- **Never invent scope** beyond the ticket's acceptance criteria. If the ticket needs
  product/design/security judgment, set status `Blocked` with a one-paragraph reason
  and the exact decision needed, then exit — do not guess.
- **Never edit the acceptance criteria or the user story** to make a ticket look done.
- **Draft PRs only.** GitHub never auto-merges a draft; the Review lane runs
  `gh pr ready` as the first merge step.
- Report back only on the ticket (Monday comments) — you have no authority over the
  board beyond this one item.

## Skills this lane uses

- `test-driven-development` (red-green discipline).
- `ponytail` (simplest solution first — it is always-on steering here anyway).
- `references/self-review/SKILL.md` (the owner's /self-review) on your own diff before the final commit: Review will
  apply the same procedure, so fix what it would find. Aim for a 5/5 on the first pass.
- Whatever the PLAYBOOK names, when a playbook is in play.
