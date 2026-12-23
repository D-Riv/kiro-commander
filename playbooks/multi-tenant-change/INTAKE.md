# Intake: multi-tenant-change (layers + change → ticket)
How the orchestrator drafts and files a ticket for a change to only some layers of the stack (`/kc add`, once this playbook is
chosen, or when a plain task turns out to touch the stack's repos). Board work only: you help write ONE ticket and file it.
You never write code and never start a run.
All commands run from the workspace root as `python3 ~/.kiro/skills/kiro-commander/scripts/intake.py …`.
1. **Ask for what's missing, in one short message:** what should change, in a sentence or two; which layers it touches
   (strapi, bff, frontend, storybook); and, when the frontend is one of them, which tenant (`python3 scripts/tenants.py` lists the
   codes). Offer your guess at the layers from the description and let the user correct it.
2. **Check it isn't a component ticket.** If the change is wiring a Storybook component into Strapi pages, or changing one
   that is already wired (`intake.py wired <Name>` finds it), offer `multi-tenant-component-create` or
   `multi-tenant-component-update` instead.
3. **Write checkable criteria.** Offer 2-4 acceptance criteria a reviewer could check (what the API returns, what the page
   shows, what must not change). Examples: `GET /members/{id} returns planState`, `The profile page shows the plan state
   and hides the row when it is empty`.
4. **Propose the user story** in the same message: "As a <role>, I want <capability> so that <benefit>". Let the user reword it.
5. **Draft.** `intake.py change --layers <l,l> [--tenant <code>] --change "<one line>" --story "<the story>" --ac "<criterion>" …`.
   Baseline criteria are added for you (the change works across the listed layers, nothing outside them changes, existing
   content and callers keep working, and the frontend renders it when the frontend is listed); don't repeat them. Don't write
   the schema or the code here: Build posts a plan for approval.
6. **Confirm.** Show the draft verbatim and say which board it lands on (the tenant's own when there is one tenant, else the
   workspace default). Do not file without a clear yes. File it ONCE.
7. **File.** Repeat the same `change` command with `--create`. It refuses a second open ticket with the same title unless the
   user wants one (`--force`). Report the issue URL and the next step: `/kc run`.
Rules: a rename, removal or newly required field is allowed, but the plan will be marked BREAKING and needs a Migration section
and your explicit approval; tell the user when the change sounds breaking. Never edit an existing issue; never move a ticket out of Backlog.
