---
name: self-review
description: Use when reviewing a pull request, self-reviewing branch changes before opening a PR, or when the user says "review this PR", "review my changes", or asks for a code review in any repo of the multi-tenant stack (Go BFF, Next.js frontends, Storybook, Strapi CMS, Playwright, Vite component library).
inclusion: manual
---

# PR Review

## Overview

A review is evidence, not opinion. Read every changed file in full, run the repo's own checks, and trace any data contract across repo boundaries before writing a verdict. This skill is the stack-agnostic core. Stack-specific checklists live in `references/` and are loaded only for the stacks the diff touches.

## Procedure

### 1. Establish the diff

```bash
# Base branch: prefer the repo's convention, else origin HEAD
git branch -a | grep -E '^\s*(remotes/origin/)?(dev|main|master)$'
BASE=dev   # or main — whichever exists; ask if both exist and the PR target is unclear
git fetch origin
git diff --stat $BASE...HEAD          # committed changes on the branch
git diff $BASE                        # self-review: includes uncommitted work
git diff $BASE...HEAD > /tmp/review.patch
```

Read every changed file **in full**, not just the hunks. A hunk that looks fine often breaks an invariant defined 80 lines above it.

### 2. Load repo-local rules

Check for, and read if present:

| Path | Why |
|------|-----|
| `.kiro/skills/pr-review/SKILL.md` | Project-specific review skill. **Apply it in addition to this one.** |
| `.kiro/steering/*.md` | Coding standards, security checklist, structure conventions |
| `CLAUDE.md`, `AGENTS.md`, `README.md` | Verification commands, architecture notes |
| `docs/contracts/**` | Data contracts that the diff must keep in sync |

### 3. Detect the stacks touched and load their checklists

| Signal in repo or diff | Load |
|------------------------|------|
| `go.mod`, `*.go`, `*.graphql` under `api/` | `references/go-bff.md` |
| `next.config.*`, `app/` or `src/app/` routes, `'use client'` | `references/nextjs.md` |
| `.storybook/`, `*.stories.tsx`, `src/themes/` | `references/storybook.md` |
| `@strapi/strapi` in package.json, `src/api/**/schema.json`, `src/components/**/*.json` | `references/strapi.md` |
| `playwright.config.*`, `e2e/`, `*.spec.ts` using `@playwright/test` | `references/playwright.md` |
| `vite.config.*` or `rollup.config.*` with `exports`/`peerDependencies` in package.json | `references/vite-library.md` |
| Diff touches a Strapi schema, a BFF GraphQL type, a frontend fragment, or a UI component props interface | `references/cross-stack-contracts.md` |
| Any diff that renders markup — `*.tsx`/`*.jsx`/`*.vue`/`*.svelte`/`*.html` components, pages, or stories | `references/semantic-html.md` |

Load only what applies. A diff that touches two stacks loads two files.

### 4. Run verification before writing a single finding

Run what the repo provides. Paste the real output into the review. Never write "tests pass" without having run them in this session.

| Repo signal | Commands |
|-------------|----------|
| `Makefile` (Go) | `make fmt && make lint && make test`; `go vet ./...` |
| Go, no Makefile | `gofmt -l .`, `go vet ./...`, `go test ./...` |
| `package.json` scripts | Every one of `typecheck`, `lint`, `test`, `build` that exists in `scripts`. No `typecheck` script: run `npx tsc --noEmit`. |
| `playwright.config.*` | Optional. Run `npm run test:e2e` only when the diff edits an existing spec or the user asks. |
| Strapi | `npm run build` (regenerates `types/generated/*`), then `git diff --stat types/` must be empty |

Always run the test suite the repo provides — unit and integration both. A failing or missing check is a **Must Fix** finding, not a footnote.

**When the repo has no test suite for the code the diff touches**, do not just note the gap — close it:

1. Set up the standard test runner for the stack if none is configured (Go: built-in `testing` + `go test`; Node/TS: the project's runner, else Vitest; add the runner to `devDependencies` and a `test` script).
2. Write **unit tests** for the changed behaviour — the smallest cases that would fail if the change were reverted, including the edge/error paths.
3. Write **integration tests** that exercise the change through its real boundaries (HTTP handler, resolver, DB, or component render) rather than mocking everything.
4. Run them and paste the actual output into the Verification section.
5. Report the newly added tests as part of the review — the missing coverage that prompted them is itself a Should Fix finding on the PR.

Prefer colocating new tests with the code under the project's existing convention. Keep scaffolding minimal and idiomatic for the stack; don't introduce a second test framework when one already exists.

### 5. Review against the universal dimensions

- **Correctness**: nil/undefined paths, off-by-one, unhandled error branches, async ordering, state that survives across tenants or requests.
- **Security**: secrets in code or logs, input reaching a query or shell unvalidated, auth checks bypassed, CORS or headers loosened, PII in cache keys.
- **Tenant isolation**: every query, cache key, file path, and webhook filters by tenant. A missing tenant scope is blocking in every repo of this stack.
- **Contract drift**: a field renamed in one repo and not the others. Trace Strapi → BFF → fragment → type → component props by name.
- **Semantics & accessibility** (any diff that renders UI): load `references/semantic-html.md` and review markup for meaning first — native elements over `div`/`span` (a real list is `<ul>`/`<ol>`, ranked content is `<ol>`, tangential content is `<aside>`, the `<h1>` lives inside `<main>`), ARIA used sparingly and never redundantly. Then the behavioural checks: every interactive control is keyboard-reachable and has a visible focus state; images and media have meaningful `alt` (empty `alt=""` only for decorative assets — an empty alt on a content image is a finding); form inputs have associated labels; ARIA roles/attributes are correct and not redundant; color is not the only signal (state also has text or icon); contrast meets WCAG AA for text; dynamic updates announce via live regions where needed. Non-semantic markup where an HTML5 element exists (a `div`/`span` standing in for a button, link, list, landmark, heading, or table), missing labels, keyboard traps, and non-decorative images with empty alt are all Must Fix; weaker contrast or missing focus polish is Should Fix. Note that full WCAG conformance needs manual assistive-technology testing — flag what you can verify statically and say what you cannot.
- **Tests**: new behaviour has a unit test that would fail if the behaviour were reverted. New UI components have stories for every variant and state. Test coverage is never blocking: a missing unit test is Should Fix, missing end-to-end (Playwright) coverage is a Suggestion at most.
- **Dependencies**: internal packages pinned exactly, new deps justified, lockfile changes match package.json changes.
- **Scope hygiene**: formatter-only changes, unrelated refactors, and commented-out code get flagged for a separate PR.
- **Size**: files over 200 lines, functions doing three things, copy-pasted blocks that should be one helper.

### 6. Write the review

```markdown
## PR Review: [branch] → [base]

### Summary
Two or three sentences: what the PR does, whether it is mergeable, and the single biggest risk.

### Verification
What was run and the actual result, one line per command.

### 🔴 Must Fix (Blocking)
### 🟡 Should Fix (Recommended)
### 🟢 Suggestions (Nice to Have)
### Questions for the Author
### Looks Good
```

Each finding: **File** (`path:line`), **Issue**, **Why** (the consequence, not the rule), **Suggestion** (a concrete change).

### 7. Offer a copyable PR comment

After the review, offer to format the Must Fix and Should Fix items as a paste-ready markdown comment: second person, direct, one short paragraph per item, what and why only.

## Severity rubric

| Level | Meaning |
|-------|---------|
| 🔴 Must Fix | Wrong behaviour, security hole, tenant leak, contract drift, blocking accessibility defect (missing label, keyboard trap, non-decorative image with empty alt), **non-semantic markup where an HTML5 element exists** (`div`/`span` for a button/link/list/landmark/heading/table — see `references/semantic-html.md`), failing lint, typecheck, build, or existing tests |
| 🟡 Should Fix | Works but fragile: missing stories or unit tests, weaker-than-AA contrast or missing focus state, unpinned internal dep, 200-line file, duplicated logic, unrelated changes mixed in |
| 🟢 Suggestion | Naming, small simplification, follow-up idea, end-to-end test coverage |

Style that a formatter or linter enforces is never a finding. Run the formatter and report the result instead.

## Common reviewer mistakes

| Mistake | Fix |
|---------|-----|
| Reviewing hunks without opening the file | Read the whole file. Check callers with grep. |
| "Tests should pass" | Run them. Paste the output. |
| Praising the diff to soften findings | Keep Looks Good to two or three specific items. |
| Flagging quote style or import order | Run the formatter; report drift as one line. |
| Reviewing the frontend change alone | Open the BFF schema and Strapi component it depends on. |
| Treating a missing story as a nit | A UI library component without a story for each variant is Should Fix. |
| Skipping accessibility on UI diffs | Check labels, keyboard access, alt text, and contrast on every rendered change. |
| Accepting `div`/`span` because it renders correctly | Load `references/semantic-html.md`. A list is `<ul>`/`<ol>`, an action is `<button>`, a sidebar is `<aside>` — appearance is not semantics. |
| Treating redundant ARIA as harmless | `role="list"` on `<ul>`, `aria-label` duplicating visible text, a `role` that fights native behaviour are findings, not neutral. |
| Noting "no tests exist" and moving on | Scaffold and run unit + integration tests for the changed behaviour, then report them. |
| Calling it done at the summary | Step 7 is part of the review. |
