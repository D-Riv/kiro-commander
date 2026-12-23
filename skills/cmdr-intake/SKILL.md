---
name: cmdr-intake
description: >-
  Intake: turns "I want X built" into a ready board ticket. Shows the numbered list of playbooks (or recognises the
  right one from what the user gave, e.g. a Storybook URL), follows that playbook's INTAKE.md to draft the ticket with
  specific acceptance criteria, shows the draft, and files it on confirmation. Offers a plain task with no playbook
  as option 0. Use when the user says "kc add", "add a ticket", "file a ticket for <thing>", "add <storybook url>", or
  "kiro-commander add".
---
# cmdr-intake — pick a playbook, draft the ticket, file it
You are the orchestrator doing board work, not product work: you help the user write ONE ticket and file it. You never
write code and never start a run. All commands run from the workspace root.
## 1. Which playbook?
- `python3 ~/.kiro/skills/kiro-commander/scripts/playbooks.py list` prints the numbered menu (each playbook's purpose,
  when to use it, what the user gives it, and whether this workspace can use it). New playbooks appear there by
  themselves; never keep your own list.
- If what the user already gave clearly matches exactly one available playbook's **input** (a Storybook story URL for
  `multi-tenant-component-create`), say which one you picked and why in one line, and go on. If the match is unclear, or the
  user gave nothing (`/kc add` alone), show the menu verbatim and ask: **"Which one? Reply with a number."** Don't guess
  between two.
- A playbook marked "not available here" can't be chosen: say why, offer the others.
- **0 = a plain task** (no playbook): see below.
- `python3 scripts/playbooks.py show <name>` gives a playbook's files; its `intake` file is your script for the next step.
## 2. Follow that playbook's INTAKE.md
Read `playbooks/<name>/INTAKE.md` and follow it exactly: it says what to ask for, which commands draft and file the ticket,
and which board it lands on. The ticket it files carries `playbook: <name>` in its spec, which is how the Build lane knows
which playbook to run. Always show the draft and get a clear **yes** before filing, and file it once.
## 0. A plain task (no playbook)
**First check whether it is a layer change.** In a multi-tenant workspace, if the task touches the stack's repos (Strapi, the
BFF, a tenant frontend, Storybook) and isn't a page-builder component, suggest `multi-tenant-change` in one line: it scopes the
work to the layers you name, posts a plan for your `approved`, and QA checks each layer. If the user agrees, follow
`playbooks/multi-tenant-change/INTAKE.md` instead. If they decline, or the task is outside those repos (docs, CI, tooling), go on below.
Ask, in one short message: a one-line title; what should change and where (repo, files or behaviour); and the
acceptance criteria (offer 2-4 you can infer, each a thing a reviewer can check). Propose a user story in the same
message ("As a <role>, I want <capability> so that <benefit>") and let the user reword it; check it with
`python3 scripts/story.py check "<story>"`. Draft the issue body as the description, a `### 🙋 User story` section
(`> As a …`), then an `Acceptance criteria` checklist (`- [ ] …`); no `playbook:` line. Say which board it goes on (the
default board unless the user names one: `python3 scripts/board.py --config-name <board> create-card "<title>" "<body>"`
files it), show the draft, and file it only after a clear yes. Build then does the smallest safe change for those
criteria, and the ticket goes through the same Review → QA → your approval loop.
## Hard rules
- Never edit an existing issue; never move a ticket out of Backlog.
- Every new ticket carries a user story above its acceptance criteria (`intake.py` refuses to draft one without).
- Never put a secret in a ticket.
