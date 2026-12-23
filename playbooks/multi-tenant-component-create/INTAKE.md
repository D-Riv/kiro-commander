# Intake: multi-tenant-component-create (Storybook URL → ticket)
How the orchestrator drafts and files a ticket for this playbook (`/kc add`, once this playbook is chosen). You are doing
board work, not product work: you read the component and file ONE issue. You never write code and never start a run.
All commands run from the workspace root as `python3 ~/.kiro/skills/kiro-commander/scripts/intake.py …`.
**What the user gives you:** a Storybook story URL, or a component name plus the tenant.
1. **Resolve.** `intake.py resolve <url|Name> [--tenant tenant1|tenant2|tenant2,tenant1]`. It prints the tenant, the real
   PascalCase component name, the source folder and `files_to_read`. Exit 2 means unknown or ambiguous: relay its message
   and candidates, ask which one. No tenant in the URL and none given: ask (the tenant codes this workspace recorded:
   `python3 scripts/tenants.py`; or both).
2. **Kind.** `python3 scripts/classify.py <Name> --tenant <code>`. Show the user its evidence and what it found reusable in
   one or two lines. When `ask` is true, ask which it is: static, collection, search or filter. Remember the answer.
3. **Read** every file in `files_to_read` (component, styles, stories). Note what an editor can change: the variant prop
   and its values, every other enum or toggle, text fields, media, repeatable items, links/CTAs. QA tests every value of every one
   (it reads the list from the Strapi schema), so you only need a criterion for what each value should *look like* when it isn't obvious.
4. **Propose the user story.** One sentence, "As a <role>, I want <capability> so that <benefit>": who benefits (usually an
   editor, sometimes a site visitor), what they can do, and why it matters. Base it on what you read, not on guesses. Show it
   to the user in the same message as your acceptance criteria and let them reword it. A new ticket cannot be drafted without one.
5. **Draft.** `intake.py draft <url|Name> --story "<the story>" [--tenant …] [--content-source collection|search|filter] --ac "<criterion>" …`. Add one `--ac` per specific thing you found
   that a reviewer can check, e.g. `Each variant renders: a, b, c`, `Adding then removing a card changes the rendered
   count`, `Image alt text comes from Strapi`. Three baseline criteria are always added; don't repeat them. Keep it to the
   criteria and spec fields. Do NOT write the Strapi schema or GraphQL contract: Build derives and posts those for
   approval. Do not add anything you did not see in the source.
6. **Confirm.** Show the draft verbatim (the user story sits above the acceptance criteria) and say which board it will land on: a one-tenant ticket goes on that tenant's own
   board (`python3 scripts/tenants.py board <tenant>` prints it), a ticket for several tenants on the workspace default. Do
   not file without a clear yes. File it ONCE.
7. **File.** Repeat the same `draft` command with `--create` (it picks the board itself; add `--config-name <board>` only
   if the user names a different one). It refuses when any board already has a ticket for the component; relay that and stop
   unless the user explicitly wants a second ticket (`--force`). Report the issue URL and say the next step: `/kc run`.
Rules: one component per ticket (both tenants: one ticket with `--tenant tenant2,tenant1`). Never edit an existing issue; never
move a ticket out of Backlog.
