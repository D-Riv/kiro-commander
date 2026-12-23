# monday-card.md — the Monday ticket contract

A Ready ticket drives one unattended cycle, so it must carry everything a worker needs.

## Columns the pipeline uses

| Column | Type | Purpose |
|---|---|---|
| **Status** | Status | The loop state. Values below. Its column id goes in `config.json → columns.status`. |
| **Task Spec** (a.k.a. Component Spec) | Long Text | The structured, machine-parseable spec. Column id → `config.json → columns.spec`. |
| Name | (item name) | Human-readable ticket title. |

The pipeline reads/writes only Status; it reads Task Spec. Any other columns on your
board are untouched, so this coexists with your existing workflow fields.

## Status values (the pipeline's lane model)

This board has **eight** Status labels (add any that are missing). The pipeline maps its lanes onto them:
```
Backlog ─► In Progress ─► In Review ─► Security ─► QA ─► Human Review ─► Done          Blocked = parked for a person
            │  ▲ the plan's approval gate waits here (comment "approved")
            └──┘ a rebuild (Review scored it below 5, Security found a blocking issue, QA failed it, or you rejected it) comes back here
```
| Monday label | Pipeline meaning |
|---|---|
| **Backlog** | the queue — the commander pulls from here; `cmdr-collect` files new tickets here. |
| **In Progress** | the Build lane owns it, including rebuilds. The multi-tenant-component-create playbook's **plan approval gate** also parks here (see below). |
| **In Review** | the Review lane reads each repo's code (the owner's `/self-review`) and scores it 1-5. Below 5 sends it back to In Progress; a 5 moves it to Security. This is *before* any end-to-end test. |
| **Security** | the Security lane audits the same commits against the secure-by-default standard (`references/security/`). A critical, high or medium finding goes back to In Progress (Review and Security then check the fix again); an approval moves it to QA. Add this label to the Status column on a Monday board (GitHub boards get it automatically). |
| **QA** | the QA lane tests the whole flow end to end on an isolated stack. A failure goes back to In Progress (the fix is code-reviewed again); a pass moves it on. |
| **Human Review** | waiting for **you**: reply `approved`, then merge the PRs yourself (Strapi → BFF → Frontend; no agent merges) or `not approved: <reason>`. |
| **Done** | terminal: every PR is merged to its base branch, with the PR links in the ticket's comments. |
| **Blocked** | parked for a person (stopped after four builds, a failed merge, a missing secret...), with a comment saying why. |
Set the exact label text in `config.json → labels` (already wired to these; `done` was named "Dev Testing" in older configs, which still work).
### The approval gate — a comment, not a column

The multi-tenant-component-create playbook's first human stop is the plan. There is no
"Needs Approval" column, so the gate works on the ticket's **update feed** instead:

1. The playbook posts its plan, proposed Strapi schema and GraphQL contract as a ticket
   update, leaves the ticket in **In Progress**, and exits.
2. You read it and reply on the ticket with the word **`approved`** (the
   `approval_reply` in `config.json`; a longer sentence like "approved, go" counts).
3. Each cycle the commander runs `board.py check-approval <item_id>`; once it sees
   the reply, the playbook resumes — hands-off from there. Until then the ticket sits
   in In Progress and the commander skips it.

## Task Spec field format

Generic ticket (no playbook) — free text acceptance criteria is enough; the Build lane
does a smallest-safe-change build. Optionally add `difficulty: easy|medium|hard` to
override the router.

Multi-tenant component ticket:

```
playbook: multi-tenant-component-create
tenant: tenant2 | tenant1 | tenant2,tenant1   # optional when source is a Storybook URL
component: <PascalName>
source: <storybook url | component folder | name>
```

Plus, optionally, a user story under a `### 🙋 User story` heading (`> As a <role>, I want <capability> so that <benefit>`;
`/kc add` always writes one; older tickets without it keep working), and acceptance criteria (anywhere in the field or the ticket body) the Review lane can
check — e.g. "renders on the homepage dynamic zone", "variant switch reflects on the
frontend".

## Example ticket

- **Name:** `FeatureCards → Strapi/BFF/FE (tenant1)`
- **Status:** `Backlog`
- **Task Spec:**
  ```
  playbook: multi-tenant-component-create
  tenant: tenant1
  component: FeatureCards
  source: storybook-app/src/components/molecules/tenant-one/FeatureCards/
  AC: component registered in page + home dynamic zones; renders on tenant1 FE;
  variant change in Strapi reflects on the frontend.
  ```

The loop pulls it, the playbook discovers what already exists and posts its plan +
proposed schema, and parks in `In Progress`; you approve; it builds a branch per
changed repo, QAs the live flow, reviews, and opens one draft PR per changed repo,
ending at `Done` with the links commented back.
