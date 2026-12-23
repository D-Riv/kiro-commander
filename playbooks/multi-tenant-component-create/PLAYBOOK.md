# Playbook: multi-tenant-component-create — Storybook → Strapi → BFF → Next.js

A ticket tagged `playbook: multi-tenant-component-create` takes one **existing Storybook
component** and wires it through the multi-tenant stack: Strapi schema → Go BFF →
tenant Next.js frontend(s). The Build lane (`cmdr-build`) loads this file and follows
it instead of a generic build. It has exactly ONE human gate.

Out of scope: building the Storybook component itself. The component must already
exist in `storybook-app`.

This playbook adds the **unattended-run overlay** (gate, branches, PRs, hand-off,
blocked conditions). The *how* lives in the workspace's own docs, listed next. Do not
copy their content into a PR or restate it; follow it.

## Where the rules come from

Highest wins; if two conflict, follow the higher one and say so in the PR.

1. **Non-negotiables** below (the owner's explicit preferences).
2. **Repo steering** — each repo's `.kiro/steering/` (tracked, so it is in your worktree).
3. **`component-integration` skill** — the cross-repo order and file maps.
4. `steering-docs/` — the generic baseline. The per-repo docs lead.

`<ws>` is `workspace_root` from the workspace bindings. The workspace-level `.kiro`
is a **separate git repo and is not in your worktree** — read it from `<ws>/.kiro/…`
and never commit there.

| Read in full before writing, for the layer you are on | Path |
|---|---|
| Every layer | `<ws>/.kiro/skills/component-integration/SKILL.md` and `REFERENCE.md` (R1–R9) · `<ws>/.kiro/steering/coding-standards.md` |
| Strapi | `strapi-be-app/.kiro/steering/component-authoring-ux.md`, `strapi-best-practices.md` |
| BFF | `bff-api/.kiro/steering/coding-standards.md`, `testing.md`, `security-checklist.md` · `docs/component-setup/COMPONENT-INTEGRATION.md`, `docs/contracts/DATA-GOVERNANCE.md` (renames and removals) |
| Frontend | `<fe>/.kiro/steering/bff-integration.md`, `dry-and-reusability.md`, `nextjs-project-structure.md`, `testing.md`, `tech-stack.md`, `dependency-management.md` |
| Storybook (read-only) | the component source and stories; `storybook-app/.kiro/steering/components.md` only when a prop's meaning is unclear |

The older `storybook-to-strapi`, `strapi-to-bff` and `bff-to-frontend` skills are
**not used**. They predate these rules: they hardcode component lists, have no
`required` rule, no types regeneration, no search allowlist and no test requirement.

## Ticket spec field

```
playbook: multi-tenant-component-create
tenant: tenant2 | tenant1 | tenant2,tenant1     # optional when source is a Storybook URL (inferred)
component: <PascalName>                   # e.g. FeatureCards
source: <storybook story/docs url | component folder | name>
content_source: collection | search | filter   # only when not static; see DYNAMIC.md
```

| tenant | Storybook folder (`storybook-app/src/components/molecules/…`) | Frontend repo | FE port | UI-library export |
|---|---|---|---|---|
| tenant2 | `tenant2/<Name>/` | `tenant2-app-fe` | 3000 | `<Name>` |
| tenant1 | `tenant-one/<Name>/` | `tenant1-app-fe` | 3001 | `Tenant1<Name>` |

A story URL `tenants-tenant-one-…` means `tenant1`; `tenants-tenant2-…` means `tenant2`.
**Which repo is a tenant's frontend** is whatever onboarding recorded: run `python3 ~/.kiro/skills/kiro-commander/scripts/tenants.py`
for `{code: {repo, board, path}}`; the table above is the fallback for a workspace onboarded before that. A ticket lives on its
tenant's own board (the frontend repo's issues), and **the ticket's board never decides which repos get PRs**: `tenant:` does.
The shared layers (Strapi, BFF, Storybook) get a PR whenever the component needs one, whichever board the ticket is on.
All repos are siblings under `<ws>`: `storybook-app`, `strapi-be-app`,
`bff-api`, and the frontend(s). **Base branch: `dev`, or the repo's default branch (`main`) where a repo has
no `dev`.** Resolve it per repo with `python3 ~/.kiro/skills/kiro-commander/scripts/base_branch.py <repo-dir>`; wherever
this playbook says `dev` or `origin/dev` it means that repo's base branch (`<base>`).

## Non-negotiables

Each one has caused a review Must Fix or a rework. The Review lane checks them.

1. **Model editorial content, not props.** Never copy Storybook props one-to-one. Drop
   styling, spacing, a11y glue and anything with one correct default. The variant
   selector field is named **`type`**; props that together pick a layout become one
   combined enum. Enum values start with a letter and are plain spaced English.
   8+ flat fields → nest; reuse `shared.*` after `ls`-ing what exists. *(component-authoring-ux, R2)*
2. **No `required: true`** on any field, nested component or relation unless the ticket
   says that exact field must be required. This overrides the steering. A `default`
   is fine. Don't make a field effectively required either (no silently dropping an
   item over one blank field). Check:
   `git diff origin/dev -- src/components src/api | grep '"required"'` → no added lines.
3. **Register in both dynamic zones** (`page` and `home` `schema.json`, added
   deliberately; home is a subset) and **regenerate types**: `npx strapi ts:generate-types`,
   commit both `types/generated/components.d.ts` and `contentTypes.d.ts`.
4. **Preview field**: flat `{ "preview_url": … }` unless a variant enum drives it, then
   `fieldAssociation: true` + `fieldName: "type"`. Build story ids per R2.4.
5. **Optional ⇒ nullable end to end.** Strapi optional → GraphQL `String` → Go getter
   `*string` (nil when blank) → frontend `T | null`, coalesced where the UI library
   calls string methods. Lists are `[T!]!`, initialised with `make`.
6. **BFF owns transforms and defaults; the frontend only renames.** No restructuring
   or business logic in the frontend. If it needs reshaping, change the BFF.
7. **Wire every BFF point (R3.1, all 11)**, including populate in **both**
   `page_service.go` and `home_service.go`, and the search allowlist. Scalars and
   custom fields (url-picker, icon, CKEditor, enums) get **no** populate. Never
   `populate[plugin_relation]=*`.
8. **Data contract.** New component → create `docs/contracts/multi-tenant/components/<kebab>.md`.
   Existing component → bring its contract current, even if stale. Add a change-log
   entry saying whether it is breaking and the frontend impact. Before any breaking
   change, check which tenants consume it (each FE's `SectionsFields` fragment).
9. **Tests ship with the change.** BFF: in-package Go tests for the happy path, empty
   input, missing nested component, malformed repeatable items, each enum/variant
   branch, `nil` for blank optionals, media URLs; extend `search_pages_test.go`.
   Frontend: a pure `to<Pascal>Props` adapter plus `__tests__/` test whenever there is
   mapping logic. No live network in unit tests. Prove a new test can fail (mutation check).
10. **Code standards.** ≤200 lines per file, no `any`, explicit `query<T>()`, barrel
    exports for everything new, no duplicated logic. Go: wrap errors with `%w`,
    `ctx` first, named struct fields.
11. **Wire every frontend point (R4.1, all 9) for each consuming tenant.** The fragment
    spread name, the `PageSection` field and the BFF `TenantSection` field must match
    exactly (camelCase). Pin `acme-ui-components` exactly (no `^`).
12. **Never hand-edit `schema-combined.graphql`** (generated, gitignored). Don't use
    `make new-component` (it pauses for input) and don't add mapping files.

## Flow

### 0. Discover (read-only)

Run component-integration Phase 0 and R1 with one change: **read `origin/dev`, not the
checked-out branch.** The main checkouts are often on unrelated feature branches, so
a plain `ls` or `grep` lies. Use `git -C <repo> fetch origin dev`, then
`git ls-tree`, `git grep <pattern> origin/dev -- <path>` and `git show origin/dev:<file>`.

**Kind first.** Run `python3 scripts/classify.py <Component> --tenant <code>` (or read the ticket's `content_source:`). When it is
`collection`, `search` or `filter`, read `DYNAMIC.md` (same folder) and follow it: reuse the existing `dynamic.*` Strapi component
and the shared BFF feed/search queries before building anything new, and add a "Data source" section to the plan
(`plan.py post … --data-source <kind>`).
Decide, per layer, what changes and why: **full stack**, **reuse a shared Strapi
component** (nest it, add only the new field), or **frontend-only** (Strapi and BFF
already have it; another tenant starts consuming it). Only layers that change get a
branch and PR. Record the UI-library versions: pinned in each frontend, latest
published (`npm view acme-ui-components version`), and the `storybook-app` source version.

If the ticket is really a change to an existing component (not a new one), it belongs to the
`multi-tenant-component-update` playbook (hand edits only; never the BFF's update generator or its guide's script section).

### 1. The approval gate (the one human stop)
Write nothing to any repo yet. Write the plan as markdown with these `##` sections, in this
order, then post it with `plan.py` (it validates the sections, adds the revision number and the
reply instructions, and comments it on the ticket). Keep it scannable: tables for fields, short
bullets, no walls of prose.
1. **Summary**: what changes in one short paragraph, the tenants, and the deliverable (one draft PR
   per changed repo into `dev`, merge order Strapi → BFF → Frontend). Say which layers change and
   which don't, and why (full stack, reuse a shared Strapi component, or frontend-only).
2. **Where it goes**: REQUIRED. List every content type the component is added to, each with its
   uid and dynamic-zone field, e.g. `Collection type api::page.page → dynamic zone sections` and
   `Single type api::home.home → dynamic zone sections`; say which zones it is NOT added to and
   why. Add where an editor finds it ("Content Manager → Page → Add a component → Comparison Box").
3. **Strapi schema**: a table per component (field, type, default, notes), enum values ↔ story names,
   shared components reused, preview shape. State "no required fields" unless the ticket says otherwise.
4. **GraphQL contract**: the types, which fields are nullable, which defaults the BFF supplies.
5. **Frontend**: the files/adapter that change per tenant.
6. **Versions**: UI library pinned / published / source per tenant.
7. **Risks** and anything unverified. From the second plan on, add **What changed** first: quote the
   reviewer's reason and say what you changed in answer.
```bash
python3 scripts/plan.py --config-name <ticket.config> post <item_id> --file - <<'MD'
## Summary …
MD
```
`plan.py` exits 2 and posts nothing if a section is missing or "Where it goes" lacks a content-type
uid and a dynamic zone: fix the plan and post again. Leave the ticket in **In Progress**, then exit
with the status "awaiting approval" (the orchestrator waits for the reply, see `references/run.md`).
The human answers on the ticket:
- `approved` on its own line: resume. `git fetch` and re-run the discovery checks that time could
  have changed before writing anything.
- `not approved: <reason>` (or `changes: <reason>`): do NOT build. Re-read the reason, fix the plan,
  and post it again with `plan.py` (revision 2, 3). Revision 4 is refused: set the ticket Blocked and
  ask the user in chat.
### 2. Branches

One per **changed** repo, each in its own worktree, cut from `origin/dev` after a fetch. **Make every worktree with**
`python3 ~/.kiro/skills/kiro-commander/scripts/worktree.py add --repo <ws>/<repo> --branch <branch> --id <item_id>`: it fetches, cuts
from that repo's base branch, puts the worktree under the managed root (so the merge gate removes it after the merge), and hands back
the existing worktree if you run it again after a stop. A bare `git worktree add` is denied to the lane agents. `worktree.py find --id
<item_id>` lists this ticket's worktrees. The branch name:
`feature-<kebab>-<item_id>-<initials>` (`fix-…` for a bugfix), where `<initials>` is what `python3 scripts/initials.py` prints for
the person running kiro-commander (`jd` for Jane Doe, from their GitHub name). Hyphens only, never `/`; the initials
suffix is the workspace rule and overrides `cmdr-build`'s generic naming. A ticket that already has branches keeps them.
Run `git branch --show-current` before every edit session. Stage files by name, never
`git add .`. Never run dev servers or watchers; run single-shot builds and tests.

### 3. Build in dependency order: Strapi → BFF → Frontend

Follow component-integration Phases 1–3 and the R-sections it names, honouring the
non-negotiables. Gate each layer before starting the next:

| Repo | Run | Expect |
|---|---|---|
| strapi-be-app | `npx strapi ts:generate-types` · `git status --short types/` · the `"required"` diff in non-negotiable 2 | nothing uncommitted; no added `"required"` |
| bff-api | `make schema` · `gofmt -l internal/` · `go vet ./internal/...` · `go build ./...` · `go test ./internal/services/tenant-strapi/ ./internal/graphql/` | clean, including `TestCombinedSchemaMatchesResolvers` |
| each frontend | `npm install` · `npx tsc --noEmit` · `npm run test` · `npm run build` | clean; `next build` logs BFF fetch errors when no BFF is running (expected) |

`npm run lint` crashes in ESLint's config loader on both frontends, unrelated to the
diff. Report "lint unavailable"; never claim it passed.

**Size.** The generic 400-line PR cap in `cmdr-build` does **not** apply to this playbook: a component across three layers needs
its wiring, tests and contract doc, and the merge gate skips its size policy once you approve. Don't stop to split by line count.
Keep each PR to what the plan lists, say in its description how big it is and which part is generated (`types/generated`,
`package-lock.json`, snapshots), and leave any unrelated tidy-up out: Review flags scope creep, not size.

**Self-correct** a failing gate up to **3 focused attempts** on the same error. If it
is still red, stop and set the ticket **Blocked** with the exact error.

#### Frontend dependency prep (do this first, before writing files)

The frontends depend on FontAwesome **Pro** (`@fortawesome/pro-*`), which `.npmrc`
authenticates with `${FONTAWESOME_NPM_TOKEN}`. An install that must download those
tarballs fails with `E401` when the variable is empty. A fully populated checkout
resolves from cache and hides this; a fresh worktree exposes it. The cause is token
reachability, not worktrees, lockfiles or `.npmrc` resolution. kiro-commander never
reads or stores the token; it only requires it to be present.

1. **Preflight is already done.** `kc run` checks that the token is saved (`preflight.py`) before any lane starts, and the token is
   deliberately **not** in your environment, so an empty `${FONTAWESOME_NPM_TOKEN}` means nothing: don't test for it, echo it or ask
   for it. Just install through `npm_secure.py` (step 2). Only if that install **fails with `E401`/"unable to authenticate"** is the
   token missing, expired or revoked: STOP, set the ticket Blocked, and say:
   ```
   The FontAwesome token is missing or no longer valid (npm answered E401).
     • In your terminal run `kc env` (hidden prompt, saved privately), then start `kc` again
     • If it was revoked, regenerate it at FontAwesome → Account → Settings → tokens
   ```
2. **Install.** **Every `npm install` / `npm ci` in this playbook runs as `python3 ~/.kiro/skills/kiro-commander/scripts/npm_secure.py install|ci [flags] [package]`
   (from the worktree), never as a bare `npm`.** It gives npm the token saved by `kc env` and scrubs it from the
   output; your own environment does not contain it, so don't look for it, print it or ask the user to paste it.
   Where this playbook says `npm install`, that is what it means. A fresh worktree has no `node_modules`. The fastest route is an APFS clone of
   the main checkout's (`cp -Rc <ws>/<repo>/node_modules <worktree>/`, seconds, no extra disk
   until files change), then `npm install` to sync it to the branch's lockfile. If it is
   partial (ENOTEMPTY on `@fortawesome/pro-*`): `rm -rf node_modules && npm install`. Never
   symlink `node_modules`; Turbopack rejects it as "outside the filesystem root". Strapi
   worktrees need the same before QA's stack can start them.
3. **UI library.** If the pinned version lacks the component or a prop you need and a
   newer published one has it: `npm install acme-ui-components@<x.y.z> --save-exact`,
   then `npm install`; `git diff package-lock.json` should touch only that package.
   Confirm with `grep` in `node_modules/acme-ui-components/dist/components/…/*.d.ts`.
   **No published version has it → set the ticket Blocked** ("needs a Storybook
   release"). That is a library publish, not a code error.

### 4. Self-review before pushing

Run `/self-review` on **every** changed repo's branch before its first push (standing
workspace rule). Fix findings, re-run the gates, then push.

### 5. Live check and e2e spec (the QA lane consumes this)

QA proves the component end to end through the real editor flow, on a **throwaway
page** `kc-e2e-<kebab>` under the tenant's domain (`KC_TENANT_DOMAIN`). The page is
removed afterwards, even when the run fails; a leftover from a crashed run is deleted
first. The flow is the same whether or not a spec gets committed:

1. **Isolated stack.** `scripts/stack.sh up` starts Strapi, the BFF and the tenant
   frontend from the PR worktrees on their own ports (1338 / 8081 / 3101), with a copy of
   the Strapi database and a throwaway Redis (cmdr-qa Phase 0). It serves the PR branches
   by construction and leaves the user's servers and data alone. Load its `stack.env`
   before the spec runs: it sets `KC_FRONTEND_URL`, `KC_STRAPI_URL` and `KC_BRANCH_*`, so the
   template's served-branch check confirms the stack, not the user's servers. Stop it with
   `stack.sh down` when QA finishes, pass or fail.
2. Add the component, fill **every** field and nested component, **Publish** (a draft
   Save never reaches the frontend).
3. **Poll** the frontend; never assert once. Publish reaches the BFF after a ~6 s settle
   delay, so allow up to 45 s (`KC_CACHE_TIMEOUT_MS`). Pass means the section is visible
   and non-empty, shows the expected content, and the page has no console errors or 5xx.
4. Then edit a text field, **test every enum value and toggle** (below), and add then remove one
   repeatable item, polling after each publish.

**Every enum value and toggle, one field at a time.** The list of what to test comes from the Strapi schema, never from memory:
`python3 scripts/enum_matrix.py matrix <Component> --strapi <the Strapi worktree> --out <file>` lists every enumeration and
boolean field of the component (and of components nested in it, two levels deep), with each field's values ordered so that
**the schema default comes last**. Run the spec with `KC_ENUM_MATRIX=<file>`. The template then:
- tests one field at a time, every value of it, with all the other fields at their defaults (so the last value of each field is
  its default, and the next field starts clean). A boolean has two states, `off` and `on`;
- fails first, before any screenshot, if a value in the schema has no test (`VARIANTS` and `WAIVED` in the template), if a field's
  last test is not its resting value, or if a test names a field that is not in the matrix;
- asserts something specific on the page for each value (a class, a data attribute, text, a role), not just "visible";
- shoots the frontend at **desktop, tablet and mobile for every value**, and nothing else: no Strapi admin shots, and no shots of the
  other tests (add or remove an item, edit a field), which still assert. Nested fields in a repeatable item are tested on the first item.
A value that cannot be exercised on the stack goes in `WAIVED` with the reason; it is reported to the person, never silent.
A field the schema gives no default must have its resting value set in `BASE` (the add-component test leaves it there).
Before passing, QA runs `python3 scripts/enum_matrix.py coverage --matrix <file> --shots "$KC_SHOTS_DIR" [--waive field=value:reason]`.
It checks the screenshot files themselves, exits 1 on any gap, and its `--json` output goes into the QA handoff as `variants`
(the handoff refuses a pass whose matrix has a gap). Props that exist only in Storybook, with no Strapi field, have no
editor control and are not in the matrix; the plan already says why they are not in Strapi.

**The content is the story's.** QA fills every field with the text and images from the component's Storybook story (the default
story's `args` in `storybook-app`'s `*.stories.tsx`), so what is published and photographed looks like Storybook, never "KC E2E" or
made-up text. The template's first test checks each text value appears in the story file (`KC_STORY_FILE`). Images are uploaded
from the story's own file (or its https URL) with `uploadMedia`.

**Screenshots (the PR evidence).** Only the variant tests take pictures, and only of the frontend section, at desktop (1440),
tablet (768) and mobile (390), one set per enum value and toggle state. A component with no enum or toggle gets one `default` set
from the add test instead. Every picture is of the component's section only, never a whole page or another page (a smoke
check of an existing page asserts without a picture), and `qa-shots.sh` publishes only these. QA runs `scripts/qa-shots.sh --matrix <file>`, which publishes them
to a side branch of the frontend repo (`kc-evidence`, an orphan branch with no shared history), under
`<ticket>/<PR head sha>/`, and prints the table QA posts as a PR comment: one row per value (`type: Icon copy left`), in the
schema's order, with the desktop, tablet and mobile pictures side by side.
**The images are never committed to the PR branch, so they are not in the PR's diff and never reach `dev`.**
GitHub has no supported command-line way to attach an image to a comment, so a side branch is the cheapest place to
host them; the branch can be deleted once the ticket is Done (the images in old comments then stop loading).
Limits to report honestly: this checks representative edits, not every field. A
component that embeds a form can't prove "edit takes effect" until
the stale page-cache issue is fixed; mark that part "not verified".

Strapi credentials come from `<ws>/.kiro/.env.test` (`STRAPI_LOCAL_EMAIL`,
`STRAPI_LOCAL_PASSWORD`); never print them. They work on the stack because its database
is a copy of the user's. QA starts and stops only its own stack, never the user's servers.

**Committing the spec** is only safe where the frontend has a Playwright runner:
`@playwright/test` in devDependencies, a `playwright.config.*` (it matches only
`e2e/*.e2e.ts`) and a `test:e2e` script. A frontend gets one only when its own PR adds it; until that PR is merged to `dev`, treat
that repo as having none. Check, don't assume. Without a runner, a `*.spec.ts` is
collected by `npm run test` (Vitest's default glob), and any `.ts` importing the missing
`@playwright/test` fails `tsc --noEmit` and `next build` (tsconfig includes `**/*.ts`).

- **Runner present:** the spec goes **in the frontend PR itself**, as one commit on top of what Review approved, in Build's
  frontend worktree (from Build's handoff), never a separate PR. That commit may touch only files under `e2e/`
  (`test(e2e): <component> Strapi-to-frontend spec`): `pr_heads.py` and the QA handoff accept a reviewed head plus spec-only commits,
  and refuse anything else, so the code Review scored is still exactly what merges. On a later round the spec is already on the
  branch: QA updates it in place (one more `e2e/` commit). Review reads the spec with the rest of the PR when the ticket comes
  back for any reason. Copy `e2e/kc-helpers.ts` to
  `e2e/kc/kc-helpers.ts` there (only if absent; if it is there, reuse it, and when a selector breaks fix it THERE, once, for every
  spec) and copy `e2e-spec.template.ts` to `e2e/components/<kebab>.e2e.ts`. Fill only the template's
  three "fill in per component" blocks (identity, fill every field, what must be on the page). Login,
  domain selection, the throwaway page, publish, polling, screenshots and cleanup are in the helpers
  and proven against the real Strapi admin: don't rewrite them. Iterate on one test with
  `npx playwright test -g "<test name>"` and leave the stack up while you do; run the whole file once
  at the end. The `.e2e.ts`
  suffix keeps Vitest from collecting it. It is a **local** regression suite (it needs
  Strapi, the BFF and the frontend running), so keep `test:e2e` out of the default CI run.
- **Runner absent:** do **not** add the spec or the runner to this PR. Run the same flow
  live, keep the screenshots, and include the proposed spec in the QA report. Write
  "committed spec: skipped, no e2e runner" on the ticket.

### 6. Draft PRs and hand-off

One **draft** PR per changed repo into that repo's base branch. Title `<type>(<scope>): <summary>`
(`feat`, `fix`, `refactor`), under 70 characters. The body is the owner's `/to-pr` template, exactly
(`references/pr-template.md`: Summary, What Changed, How to Test, Affected Files / Areas, Related, Checklist), and the
branch ends in `-<initials>`. `scripts/pr_lint.py` must pass before `gh pr create --draft`, and Review re-runs it.
Reference the ticket (`Refs <ticket url>`; use `Closes #<n>` only when the ticket is an
issue in that same repo). Cross-link the sibling PRs and state the merge order:
**Strapi → BFF → Frontend**. Say what was verified and what was not. Don't tick
"Functionality behaves as described" without a live round trip. Then write the build → qa
handoff (`scripts/handoff.py`, cmdr-build step 8): one `repos` entry per changed repo with its
worktree, branch and PR, the gate results from §3, and `tenant`. QA builds its stack from it.
Then `board.py set-status <item_id> "In Review"`. The ticket runs Review → QA → you. Review reads each repo's PR with
your `/self-review` and scores every repo 1-5 *before* any end-to-end test; below 5 comes back to you as findings
(cmdr-build "rebuild") and Review scores again. Only at 5 does QA run the full flow on the isolated stack; a QA failure
comes back to you, and the fix is code-reviewed again before QA retests. When QA passes, a person gives the final
approval and merges the PRs themselves on GitHub, in order Strapi → BFF → Frontend (no agent merges).

## Review checklist (cmdr-review applies this to every ticket on this playbook, per repo, before QA)

- [ ] Phase 0 outcome stated; only changed layers have PRs; the UI library covers every prop
- [ ] Strapi: editorial model, `type` selector, preview, both zones, both generated type files, **no added `required`**
- [ ] BFF: all 11 wiring points, populate in page **and** home, nullability matches Strapi, search allowlist, `make schema`
- [ ] BFF: contract created or brought current, with a change-log entry and cross-tenant impact
- [ ] BFF tests cover happy, empty, malformed, every variant, nil optionals; mutation check done
- [ ] QA's e2e spec tests every enum value and toggle state in the schema (the handoff's `variants` table is complete, any waiver has a real reason), with frontend shots at desktop, tablet and mobile
- [ ] Frontend (each tenant): all 9 wiring points, thin adapter plus test where there is logic, exact version pin, `package-lock.json` diff limited to the UI library
- [ ] No file over 200 lines, no `any`, barrels updated, no logic added in the frontend
- [ ] Gates run in every repo; lint reported honestly; `/self-review` done; PRs draft, cross-linked, merge order stated
- [ ] Each PR merges cleanly into its base branch: no conflicts (`pr_heads.py check` lists none); a conflict was resolved by merging the base in, with the gates re-run
- [ ] Each PR follows the `/to-pr` template (`pr_lint.py` clean), its branch ends in the author's initials, and it targets that repo's base branch
- [ ] `content_source` is not `static`: every item in DYNAMIC.md's review checklist holds
- [ ] The result matches the approved plan (content types, dynamic zones, schema, contract), or the handoff says why not

## Gotchas that still bite

- Adding a service to `PageService`/`HomeService` (enrichment) changes the
  `NewPageService`/`NewHomeService`/`NewTenantResolver` signatures **and** their call
  sites in `cmd/server/main.go`. Enrichment must be injected into both services.
- Home is not a copy of page: the dynamic-zone lists differ. Add to each deliberately.
- Parallel PRs conflict on the same one-line lists (barrels, constants, fragment,
  renderer, `types.ts`, `section.go`, `page_transform.go`, populate maps). Keep both
  lines. Test with `git merge-tree --write-tree HEAD origin/dev`.
- A nullability change reaches every frontend that queries the type. Grep both.
- "Unknown component: sections.x" in a frontend dev fallback means the *running* app
  has no `case` for it. Check each repo's branch and which process serves it before
  debugging the CMS or BFF.
- Before pushing a follow-up, check `gh pr view <n> --json state`. A push to a merged
  PR's branch never reaches `dev`; branch fresh from `origin/dev`.
- FontAwesome: Tenant Two's `ComponentRenderer` registers the full Pro packs
  (`library.add(fal, far, fas, fad)`), so no per-icon registration is needed. Follow
  what the tenant's renderer already does; don't narrow it.
- Strapi registration is verified in QA against the running local stack, not by
  booting Strapi inside the build.
- The full list of hard-won lessons is in component-integration under "Lessons that
  already cost us time". Read it.
