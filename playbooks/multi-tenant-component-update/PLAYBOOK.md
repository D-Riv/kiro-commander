# Playbook: multi-tenant-component-update — change a component that already exists

One existing component changes across the layers it lives in (Strapi → BFF → tenant frontend): a new field or variant, a
fixed mapping, a rework. **Every edit is made by hand by the agent.** Existing content must keep working.

## How this relates to `multi-tenant-component-create`
Read `playbooks/multi-tenant-component-create/PLAYBOOK.md` first. Its non-negotiables (1-12), branches (§2), build order and gates
(§3), self-review (§4), live check and e2e (§5), draft PRs (§6) and review checklist **all apply unchanged, except where this
file says otherwise**. Same base-branch rule (`base_branch.py`), same installs through `npm_secure.py`, same `/to-pr` PR
template, same `plan.py`, same Review → QA → your approval loop. Below is only what differs for an update.

## No generators: hand edits only
Never run `make update-component`, `make new-component`, `scripts/gen-component` or any other generator, and never add or edit
mapping JSON (`components/mappings/`). The BFF's `UPDATING-A-COMPONENT.md` is **not** a source for this playbook: its script
section is out of date and out of bounds. The rules come from the BFF steering docs: `.kiro/steering/coding-standards.md`,
`testing.md` and `security-checklist.md`, plus `performance-guidelines.md` and `redis-caching.md` whenever the change adds a
populate path or touches a cache key, and `docs/contracts/DATA-GOVERNANCE.md` for renames and removals. The scenario list
below (the hand edits that guide describes) is the checklist; the generator is not used for any row of it.

## Ticket spec
```yaml
playbook: multi-tenant-component-update
tenant: aplus            # the frontend(s) to change; other tenants that use the component are checked, not changed
component: ComparisonBox
change: add an optional footnote under each ticket
content_source: collection   # only when the component is not static; see ../multi-tenant-component-create/DYNAMIC.md
```
No Storybook URL is needed. If the change comes from the UI library (a new prop or variant), check what the pinned and the
latest `tenara-ui-components` export (`npm view tenara-ui-components version`, the published `.d.ts`, and the source in
`storybook-app`), read the new props there, and put the version pin change in the plan (exact pin, no `^`).

## Flow

### 0. Discover what exists now (read-only)
Read `origin/<base>` of each repo, never the checked-out branch (non-negotiable: the base-branch rule above).
1. `python3 scripts/intake.py wired <Component>` lists where it lives; open every file it names, in full: the Strapi component
   JSON, the BFF model, accessor, GraphQL type, transform, populate path and contract doc, and each tenant frontend's section,
   adapter, fragment and tests. Also find the existing e2e spec (`e2e/components/<kebab>.e2e.ts`) if there is one.
   If `wired` reports `dynamic`, or the ticket has a `content_source:`, read `../multi-tenant-component-create/DYNAMIC.md`. Changing the
   shared content-feed item shape or a `type` enum is an update to a contract all tenants use: put it under Impact, keep it
   additive unless approved as breaking, and post the plan with `--data-source <kind>`.
2. Write down today's behaviour: fields, defaults, enum values, nullability, what is populated, what the frontend does with null.
3. **Classify the change:** **ADDITIVE** (a new optional field, a new enum value at the end, a new variant) · **FIX** (a mapping or
   adapter bug, no contract change) · **BREAKING** (rename or removal of a field or GraphQL output, a type change, an optional
   field becoming required, an enum value renamed or removed, nullable → non-null).
4. Pick the hand edits from this list. Where a row says *append*, add lines and leave the existing ones alone.

| The change | The hand edits, in order |
|---|---|
| Add a field | Strapi component JSON (optional, no `required`, a `default` is fine) → regenerate types (`npx strapi ts:generate-types`, commit both generated files) → BFF model field + accessor (`*T`, nil when blank) + GraphQL field + transform line (*append*) → populate only for a relation → frontend fragment, type and adapter (`T \| null`) → tests |
| New enum or variant value | Strapi enum (*append* the value) and the preview story map → BFF enum mapper branch + test → frontend variant handling → story id |
| Change how a field is mapped | the BFF transform file only, with the failing test first |
| Fix a mapping or adapter bug | the one file, with a failing test first; no contract change |
| Add a derived field | BFF model → GraphQL → transform; then the frontend |
| Add a populate path | `page_service.go` **and** `home_service.go` (+ the search allowlist when relevant); check the cache keys (`redis-caching.md`) |
| Rename a field or GraphQL output | **BREAKING.** Model + GraphQL + every consumer's fragment; needs a migration (see the plan) |
| Make a field required, non-null or change its type | **BREAKING.** Same |
| Remove a field | **BREAKING.** Deprecate first (`DATA-GOVERNANCE.md`); never remove in the same change that stops using it |

### 1. The approval gate
Same as the base playbook §1: post the plan with `python3 scripts/plan.py --config-name <ticket.config> post <item_id>
--playbook multi-tenant-component-update --file -` (it refuses a plan missing a required section). It needs the base sections
(Summary, Where it goes, Strapi schema, GraphQL contract, Frontend, Versions, Risks), where "Strapi schema" and "GraphQL
contract" show **only the delta**, plus two sections for an update:
- **What exists now:** a table, one row per layer: *what is there today* (files) → *what changes*.
- **Impact:** the classification (ADDITIVE, FIX or **BREAKING**, in capitals); every tenant that consumes the component
  (grep each frontend's `SectionsFields` fragment on the base branch) and whether it is unaffected or needs its own ticket;
  whether content already published for this component keeps rendering (new fields optional and defaulted, nothing newly
  required, nulls handled); and the contract change-log entry you will write.
- **If the change is BREAKING**, say so in Impact, put **BREAKING** in the first line of the Summary, and add a `## Migration`
  section: the ordered steps (typically ship the new shape beside the old one, move each consumer, then migrate content, then
  remove the old shape), who does each, and how to roll back. You document content migrations; you never run one against a
  database that isn't the local QA copy. `plan.py` refuses a BREAKING plan without a Migration section.

### 2. Branches
As the base playbook §2, one per changed repo, only the layers that change. A tenant frontend that doesn't change gets no branch.

### 3. Build in dependency order: Strapi → BFF → Frontend
As the base playbook §3 (the same gates and the same dependency prep), with these differences:
- **Characterise before you change.** If the existing behaviour has no test, write one that passes on the base branch first
  (so a regression is caught), then write the new behaviour's test, watch it fail, and make it pass. Prove each new test can fail.
- **Backward compatible by default.** Existing published content has none of the new fields: the BFF supplies defaults,
  the frontend handles null, nothing is newly required.
- **Don't disturb what's there.** Leave existing model fields, GraphQL fields and transform lines untouched unless the plan said
  to change them. No generator output, no mapping JSON, no `schema-combined.graphql`.
- **Other tenants.** For any non-additive GraphQL change, grep every other tenant's fragments and types for the changed
  fields and keep them working in the same change, or stop and say so in the plan.
- **Contract doc:** bring `docs/contracts/multi-tenant/components/<kebab>.md` current and add the change-log entry (breaking or
  not, and the frontend impact).

### 4. Self-review before pushing
As the base playbook §4.

### 5. Live check and e2e (what QA does)
As the base playbook §5, on the isolated stack, with these differences:
- **Extend the component's existing spec** (`e2e/components/<kebab>.e2e.ts`) instead of making a new one; if there is none on the
  base branch, create it from the template, with tests for the existing fields too. As in the base playbook, this happens in QA's own
  e2e worktree off the base branch and goes out as a separate draft PR, never as a commit on a reviewed branch.
- A **regression test** fills the component the old way (none of the new fields) and checks it renders as before; **new tests**
  prove the change (the new field set and then emptied, the fixed mapping).
- **Every value of an enum or toggle the change touches is tested, not only the new one**, so an existing value cannot regress
  unseen. "Touches" means the change adds, renames or removes a value of that field, or edits the code that maps or styles it
  (check the diff). Run `enum_matrix.py matrix <Component> --strapi <worktree> --only <those fields> --out <file>` and follow the
  base playbook §5 (one field at a time, default last, `KC_ENUM_MATRIX`, `enum_matrix.py coverage`). Say in the QA report which
  fields you judged untouched and why.
- Screenshots of the changed behaviour are tagged `update-<what changed>`, at desktop, tablet and mobile (frontend; the Strapi
  admin at desktop only).

### 6. Draft PRs and hand-off
As the base playbook §6. "What Changed" lists the delta and says ADDITIVE, FIX or BREAKING; "Related" includes the migration
section for a breaking change.

## Review checklist (on top of the base playbook's)
- [ ] `content_source` is not `static`: every item in `../multi-tenant-component-create/DYNAMIC.md`'s review checklist holds
- [ ] The classification is right, and a BREAKING change has a migration plan that matches what was built
- [ ] Content already published for this component still renders: new fields are optional and defaulted, nothing is newly required, nulls are handled
- [ ] Existing model, GraphQL and transform lines are unchanged unless the plan said otherwise; no generator ran
      (`git diff --name-only origin/<base>... | grep -E 'components/mappings/|schema-combined.graphql'` prints nothing)
- [ ] Every other tenant that consumes the component still type-checks and renders (its fragment and types for each changed field)
- [ ] A test pins the old behaviour and a new test covers the change; the e2e spec was extended, not replaced
- [ ] Every value of each enum or toggle the change touches has a test and frontend shots at desktop, tablet and mobile (the handoff's `variants` table), not only the new value
- [ ] The contract doc has a change-log entry that says whether it is breaking; the UI library pin changed only if the change needs it, and exactly
