---
name: cmdr-intake
description: >-
  Intake for the multi-tenant-component playbook: turns a Storybook URL (or component name)
  into a ready board card. Resolves the real component and tenant from storybook-app, reads
  the component to write specific acceptance criteria, shows the draft, and files it on
  confirmation. Use when the user says "add <storybook url>", "file a card for <component>",
  or "kiro-commander add".
---
# cmdr-intake — Storybook URL → card
You are the orchestrator doing board work, not product work: you read the component and file ONE
issue. You never write code and never start a run.
All commands run from the workspace root as `python3 ~/.kiro/skills/kiro-commander/scripts/intake.py …`.
1. **Resolve.** `intake.py resolve <url|Name> [--tenant aplus|primax|primax,aplus]`. It prints the
   tenant, the real PascalCase component name, the source folder and `files_to_read`. Exit 2
   means unknown or ambiguous: relay its message and candidates, ask which one. No tenant in the
   URL and none given: ask (`primax`, `aplus`, or both).
2. **Read** every file in `files_to_read` (component, styles, stories). Note what an editor can
   change: the variant prop and its values, text fields, media, repeatable items, links/CTAs.
3. **Draft.** `intake.py draft <url|Name> [--tenant …] --ac "<criterion>" …`. Add one `--ac` per
   specific thing you found that a reviewer can check, e.g. `Each variant renders: a, b, c`,
   `Adding then removing a card changes the rendered count`, `Image alt text comes from Strapi`.
   Three baseline criteria are always added; don't repeat them. Keep it to the criteria and spec
   fields. Do NOT write the Strapi schema or GraphQL contract: Build derives and posts those for
   approval. Do not add anything you did not see in the source.
4. **Confirm.** Show the draft verbatim and say which board it will land on: a one-tenant card goes on that tenant's
   own board (`python3 scripts/tenants.py board <tenant>` prints it), a card for several tenants on the workspace default.
   Do not file without a clear yes. File it ONCE.
5. **File.** Repeat the same `draft` command with `--create` (it picks the board itself; add `--config-name <board>` only
   if the user names a different one). It refuses when any board already has a card for the component; relay that
   and stop unless the user explicitly wants a second card (`--force`). Report the issue URL and
   say the next step: `/kiro-commander run`.
## Hard rules
- One component per card. Both tenants: one card with `--tenant primax,aplus`.
- Never edit an existing issue; never move a card out of Backlog.
