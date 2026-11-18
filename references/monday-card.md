# monday-card.md — the Monday card contract

A Ready card drives one unattended cycle, so it must carry everything a worker needs.

## Columns the pipeline uses

| Column | Type | Purpose |
|---|---|---|
| **Status** | Status | The loop state. Values below. Its column id goes in `config.json → columns.status`. |
| **Task Spec** (a.k.a. Component Spec) | Long Text | The structured, machine-parseable spec. Column id → `config.json → columns.spec`. |
| Name | (item name) | Human-readable card title. |

The pipeline reads/writes only Status; it reads Task Spec. Any other columns on your
board are untouched, so this coexists with your existing workflow fields.

## Status values (the pipeline's lane model)

This board has **four** Status labels. The pipeline maps its lanes onto them — it does
not need extra columns:

```
Backlog ──► In Progress ──► In Review ──► Dev Testing
              │  ▲ approval gate waits here (comment "approved")
              └──┘ a blocked card stays here with a 🛑 comment
```

| Monday label | Pipeline meaning |
|---|---|
| **Backlog** | the queue — the commander pulls from here; `cmdr-collect` files new cards here. |
| **In Progress** | the Build lane owns it. The multi-tenant-component playbook's **approval gate** also parks here (see below), and a **blocked** card stays here with a `🛑 Blocked` comment. |
| **In Review** | the QA and Review lanes own it. |
| **Dev Testing** | terminal: the PR is merged to `dev`. Invariant: a card here has its code on `dev`, with the PR link in its comments. |

Set the exact label text in `config.json → labels` (already wired to these four).

### The approval gate — a comment, not a column

The multi-tenant-component playbook has ONE human stop. With only four labels there is no
"Needs Approval" column, so the gate works on the card's **update feed** instead:

1. The playbook posts its plan, proposed Strapi schema and GraphQL contract as a card
   update, leaves the card in **In Progress**, and exits.
2. You read it and reply on the card with the word **`approved`** (the
   `approval_reply` in `config.json`; a longer sentence like "approved, go" counts).
3. Each cycle the commander runs `board.py check-approval <item_id>`; once it sees
   the reply, the playbook resumes — hands-off from there. Until then the card sits
   in In Progress and the commander skips it.

## Task Spec field format

Generic card (no playbook) — free text acceptance criteria is enough; the Build lane
does a smallest-safe-change build. Optionally add `difficulty: easy|medium|hard` to
override the router.

Multi-tenant component card:

```
playbook: multi-tenant-component
tenant: primax | aplus | primax,aplus   # optional when source is a Storybook URL
component: <PascalName>
source: <storybook url | component folder | name>
```

Plus acceptance criteria (anywhere in the field or the card body) the Review lane can
check — e.g. "renders on the homepage dynamic zone", "variant switch reflects on the
frontend".

## Example card

- **Name:** `FeatureCards → Strapi/BFF/FE (aplus)`
- **Status:** `Backlog`
- **Task Spec:**
  ```
  playbook: multi-tenant-component
  tenant: aplus
  component: FeatureCards
  source: storybook-app/src/components/molecules/advisors-plus/FeatureCards/
  AC: component registered in page + home dynamic zones; renders on advisorsplus FE;
  variant change in Strapi reflects on the frontend.
  ```

The loop pulls it, the playbook discovers what already exists and posts its plan +
proposed schema, and parks in `In Progress`; you approve; it builds a branch per
changed repo, QAs the live flow, reviews, and opens one draft PR per changed repo,
ending at `Dev Testing` with the links commented back.
