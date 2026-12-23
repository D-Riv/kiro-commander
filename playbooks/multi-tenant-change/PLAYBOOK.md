# Playbook: multi-tenant-change — a change to only the layers the ticket lists
A focused change across some of the stack's layers: **Strapi**, the **BFF**, a tenant **frontend**, and the **Storybook** UI
library. Examples: a BFF resolver fix plus the frontend that shows it; a new field on a Strapi content type only; a BFF cache
fix only; a frontend page's behaviour only. It is not for wiring or updating a page-builder component: those are
`multi-tenant-component-create` and `multi-tenant-component-update`.
## How this relates to `multi-tenant-component-create`
Read `playbooks/multi-tenant-component-create/PLAYBOOK.md` first. For **each layer in `layers:`**, its rules for that layer
apply unchanged: the non-negotiables that concern the layer, the base-branch rule (`base_branch.py`), installs through
`npm_secure.py`, that layer's gates in §3, self-review (§4), draft PRs with the `/to-pr` template (§6), and the review checklist
items for that layer. Rules for a layer that is **not** listed don't apply, because that layer gets no branch. Generators
(`make new-component`, `make update-component`, `scripts/gen-component`) and mapping JSON (`components/mappings/`) are never
used. Below is only what differs.
## Ticket spec
```yaml
playbook: multi-tenant-change
layers: bff, frontend        # any of: strapi, bff, frontend, storybook (in any order)
tenant: tenant1                # required when frontend is listed; omit otherwise
change: show the member's plan state on the profile page
```
`layers:` is the scope. A layer that isn't listed gets no branch and no PR. If the work turns out to need another layer,
stop and say so in the plan (or, after approval, set the ticket Blocked and ask): never widen the scope silently.
## Flow
### 0. Discover what exists now (read-only)
Read `origin/<base>` of each listed repo, never the checked-out branch. Open the files the change touches, in full, and write
down today's behaviour. For a contract the change touches (a Strapi field, a BFF GraphQL type or REST response, a component's
props), list every consumer: other tenant frontends' fragments and types, other BFF services, the UI library's users.
**Classify the change:** **ADDITIVE** (new optional field, new endpoint, new enum value at the end) · **FIX** (behaviour
corrected, no contract change) · **BREAKING** (rename, removal, type change, optional → required, nullable → non-null).
### 1. The approval gate
Post the plan with `python3 scripts/plan.py --config-name <ticket.config> post <item_id> --playbook multi-tenant-change
--layers <the spec's layers> --file -`. It needs these sections, and `plan.py` refuses one that is missing:
- **Summary:** the change in two or three lines; a BREAKING change says **BREAKING** in its first line.
- **Layers:** a table, one row per listed layer: *repo* · *base branch* · *what is there today* (files) · *what changes*.
- **One section per listed layer**, headed `## Strapi`, `## BFF`, `## Frontend` or `## Storybook`: the delta only (fields,
  types, endpoints, props, files) and the tests that prove it.
- **Impact:** the classification (ADDITIVE, FIX or **BREAKING**, in capitals), every consumer found in step 0 and whether
  it is unaffected or needs its own ticket, and whether existing content and callers keep working.
- **Versions:** any dependency or UI library pin that changes (exact pins, no `^`), or "none".
- **Risks.**
- **Migration**, only when Impact says BREAKING: the ordered steps, who does each, and how to roll back (`plan.py` refuses
  a BREAKING plan without it). You document content migrations; you never run one against a database that isn't the local QA copy.
### 2. Branches
One branch per listed layer's repo, as the base playbook §2. Nothing else gets a branch.
### 3. Build in dependency order: Strapi → BFF → Storybook → Frontend
Only the listed layers, each with the base playbook §3 gates for that layer. Also:
- **Characterise before you change.** If the behaviour you change has no test, add one that passes on the base branch first,
  then the new behaviour's test: watch it fail, then make it pass. Prove each new test can fail.
- **Backward compatible by default.** Existing content and callers keep working unless the approved plan is BREAKING.
- **Strapi:** regenerate types (`npx strapi ts:generate-types`) and commit both generated files whenever a schema changes.
- **BFF:** a new populate path goes in both `page_service.go` and `home_service.go` when both serve it; check cache keys
  (`redis-caching.md`); update the contract doc when a GraphQL or REST shape changes.
- **Storybook:** a new or changed prop gets a story; publishing a new `acme-ui-components` version is a person's step, so
  a frontend that needs the new version pins it exactly once published, or the plan says it waits.
- **Frontend:** the frontend only renames what the BFF sends; reshaping belongs in the BFF (ask in the plan if the BFF isn't listed).
### 4. Self-review before pushing
As the base playbook §4, for the listed layers.
### 5. QA (live check and evidence)
On the isolated stack, as the base playbook §5, with these differences:
- **When `frontend` is listed:** a committed e2e spec for the changed behaviour (extend an existing spec under `e2e/` when one
  covers it; else create one from the template), as one `e2e/`-only commit on the frontend PR, never a separate PR. Screenshots of
  the changed page or section at desktop, tablet and mobile, frontend only (never the Strapi admin), published with
  `scripts/qa-shots.sh` and posted on the frontend PR. Name the shots after what they show.
- **When `frontend` is not listed:** no screenshots. The evidence is the API: for the BFF, the GraphQL or REST request and the
  response before and after (trimmed to the changed fields); for Strapi, the content API response or the admin field saved
  and read back through the REST API. Put the commands and results in each criterion's evidence.
- **Storybook listed:** the changed stories render (`npm run build-storybook` passes) and the interaction tests pass.
- Every enum or toggle the change touches has every value tested, as in the update playbook §5.
### 6. Draft PRs and hand-off
As the base playbook §6, one PR per listed layer. "What Changed" lists the delta and says ADDITIVE, FIX or BREAKING. Each PR's
description links its sibling PRs.
## Review checklist
These are the required checks. The base playbook's checklist items for a listed layer also apply where they fit the change
(its dynamic-zone and preview items don't apply to, say, a BFF cache fix): say which you applied.
- [ ] Every PR is in a layer the ticket's `layers:` lists, and every listed layer has a PR (or the plan says why it needed none)
- [ ] The classification is right, and a BREAKING change has a Migration section that matches what was built
- [ ] Existing content and callers still work: nothing newly required, nulls handled, every consumer in the plan's Impact checked
- [ ] No generator ran and no mapping JSON changed (`git diff --name-only origin/<base>... | grep -E 'components/mappings/|schema-combined.graphql'` prints nothing)
- [ ] A test pins the old behaviour where there wasn't one, and a new test covers the change and can fail
- [ ] Strapi: a schema change has regenerated, committed types
- [ ] BFF: a changed GraphQL or REST shape has its contract doc and change-log entry updated; cache keys still cover the change
- [ ] Frontend: no reshaping or business logic that belongs in the BFF; an e2e spec covers the change on the frontend PR
