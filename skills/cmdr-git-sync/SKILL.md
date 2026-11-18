---
name: cmdr-git-sync
description: >-
  Sync the current branch in one pass (ported from super-board's git-sync, MIT) —
  commit the working tree as one commit per logical change, gate schema/migration
  changes, merge-pull, resolve conflicts hunk by hunk, then push without force.
  Host-agnostic; works in any repo. Use when the user says "git-sync", "sync",
  "commit and push", "pull and push", or "sync my branch".
---

# cmdr-git-sync

Commit what is in the working tree, pull, push, report. One step per line. Stop and
tell the user when a step says stop. NEVER force push, rebase shared history, or skip
a hook (`--no-verify`).

## 1 · Look
1. `git status`, `git branch --show-current`, `git rev-parse --abbrev-ref @{upstream}`.
2. `git fetch` and `git rev-list --left-right --count HEAD...@{upstream}` for ahead/behind.
3. Stop on a detached HEAD.
4. Stop when a merge/rebase/cherry-pick/revert this run did not start is in progress
   (`.git/MERGE_HEAD`, `.git/rebase-merge`, `.git/rebase-apply`, `.git/CHERRY_PICK_HEAD`).
5. Nothing to commit and nothing ahead/behind → say "in sync" and stop.

## 2 · Commit
1. Read the diff (`git diff`, `git diff --staged`, untracked) and group into logical
   changes. One change, one commit.
2. Stage each group by explicit path (`git add -- …`). NEVER `git add -A` / `.` /
   `git commit -a`.
3. NEVER stage secrets: `.env*` (except `.env.example`), keys (`*.pem`, `*.key`,
   `id_rsa*`), credential/token files, or a diff line holding a key. Stop and warn,
   naming the file. (This workspace's Strapi tokens live in `.kiro/settings/mcp.json`
   — never stage that file.)
4. A file that looks like someone else's WIP → leave unstaged, list it in the report.
5. User-staged changes are one group; commit as-is.
6. Run the migration gate (section 3) before any commit touching migration/schema dirs.
7. Commit each group. Let hooks run; a failing hook is a stop, not a `--no-verify` retry.

**Commit format.** The host wins.
1. The host's `AGENTS.md` / `CLAUDE.md` / `CONTRIBUTING.md` defines a format → follow it.
2. Otherwise: emoji + `[type]` + scope + subject + 1–4 bullets + `Closes #N` when the
   commit finishes a ticket (the kiro-commander / super-board writing standard).
3. Keep any attribution trailer the session asks for.

## 3 · Migration gate
Runs only when a commit group touches a migration/schema dir. This workspace:
- **Strapi** schema is static JSON under `strapi-mt-be-app/src/**/schema.json` — a
  changed schema is fine to commit, but confirm it still parses (`python3 -c
  'import json,sys;json.load(open(sys.argv[1]))' <file>`).
- **BFF** has no DB migrations in-repo; a GraphQL schema change means
  `make schema` was run (the `schema-combined.graphql` is generated + gitignored).
- Any other repo with a migrations dir: each schema change gets its own migration
  file; a schema edit with no migration is a stop. Run the project's migration-list
  / advisor check when a CLI is available; an advisor error is a stop, warnings go in
  the report; CLI unavailable → say which checks were skipped, continue.

## 4 · Pull
1. `git pull --no-rebase`. Merge, never rebase.
2. No conflict → Push.
3. Conflict → resolve hunk by hunk, keep both sides' intent.
4. NEVER `-X ours/theirs`, `git checkout --ours/--theirs` on a whole file, or delete a
   side to make the conflict vanish.
5. A hunk whose intent is unclear → stop and ask, showing both sides.
6. Run the host's fast checks before concluding the merge (typecheck/lint/tests per
   `AGENTS.md`/`CLAUDE.md`/`package.json`). For this workspace: `go build ./...` (bff),
   `npx next build` (frontends).
7. Checks fail → fix the merge, not the checks. Still failing → stop and report.
8. Conclude with `git commit --no-edit`.

## 5 · Push
1. Upstream exists → `git push`.
2. New branch → `git push -u origin <branch>` (name it explicitly).
3. NEVER `--force` / `--force-with-lease`.
4. Default/protected branch (`main`, `master`, `dev`, or the repo's default from
   `gh repo view --json defaultBranchRef`) → push only after the user says yes in
   this conversation. Otherwise offer a feature branch + PR instead.
5. Push rejected non-fast-forward → back to Pull once. Rejected again → stop.

## 6 · Report
```
Committed <n> commit(s): <subjects>
Pulled <n> commit(s) (<ahead>/<behind>)
Pushed <n> commit(s) to <remote>/<branch>
Left out <file> — <reason>
Migration <status>
```
Drop lines that do not apply.
