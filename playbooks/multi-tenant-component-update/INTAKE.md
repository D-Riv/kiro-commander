# Intake: multi-tenant-component-update (name + change → ticket)
How the orchestrator drafts and files a ticket that changes a component that already exists (`/kc add`, once this playbook
is chosen). Board work only: you help write ONE ticket and file it. You never write code and never start a run.
**What the user gives you:** the component's name, the tenant, and what to change. A Storybook URL is NOT needed. Ask for it
only when the change comes from the UI library itself (a new prop or variant in Storybook).
All commands run from the workspace root as `python3 ~/.kiro/skills/kiro-commander/scripts/intake.py …`.
1. **Ask for what's missing, in one short message:** the component name; which tenant's frontend this is for (the codes this
   workspace recorded: `python3 scripts/tenants.py`); and the change in a sentence or two. Don't ask for more.
2. **Find it.** `intake.py wired <Name>` reads each layer's base branch and says where the component already exists (Strapi
   schema, BFF, each tenant's frontend) and which tenants already use it. Tell the user what you found in one line per layer.
   If it isn't wired anywhere, say it looks new and offer the `multi-tenant-component-create` playbook (option 1) instead.
   Also run `python3 scripts/classify.py <Name> --tenant <code>` for a feed, search or filter-like component; confirm the kind
   with the user when `ask` is true.
3. **Understand the change enough to write checkable criteria.** Read the files `wired` listed for the layers the change
   touches. Then offer 2-4 acceptance criteria that a reviewer could check (what an editor can now do, what the page must
   show, what must not change). Examples: `The footnote is hidden when it is empty`, `Both new variants render and switch from Strapi`.
4. **Propose the user story.** One sentence, "As a <role>, I want <capability> so that <benefit>", for the change (not the whole
   component): who benefits, what they can do afterwards, and why. Show it in the same message as the criteria and let the user
   reword it. A new ticket cannot be drafted without one.
5. **Draft.** `intake.py update <Name> --tenant <code[,code]> --story "<the story>" [--content-source collection|search|filter] --change "<one line>" --ac "<criterion>" …`. Three baseline
   criteria are added for you (the change works end to end, existing content keeps rendering, other tenants are unaffected or
   listed); don't repeat them. Do NOT write the schema, the migration or the GraphQL here: Build posts those as a plan for approval.
6. **Confirm.** Show the draft verbatim (the user story sits above the acceptance criteria) and say which board it lands on (the tenant's own). If the ticket says the tenant doesn't
   render the component yet, say that too. Do not file without a clear yes. File it ONCE.
7. **File.** Repeat the same `update` command with `--create`. It refuses when any board already has an open ticket for the
   component; relay that and stop unless the user wants a second ticket (`--force`). Report the issue URL and the next step: `/kc run`.
Rules: one component per ticket. A rename, removal or new required field is allowed, but the plan will be marked BREAKING and needs a
migration plan and your explicit approval; tell the user that when the change sounds breaking. Never edit an existing issue; never
move a ticket out of Backlog.
