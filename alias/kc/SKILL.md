---
name: kc
description: Shorthand for kiro-commander. `/kc onboard`, `/kc add <storybook url>`, `/kc review <pr url>`, `/kc run`, `/kc status` and `/kc stop` do exactly what the same verb of `/kiro-commander` does. Use when the user types /kc or says "kc <verb>".
---
<!-- kc-alias: installed by kiro-commander's install.sh; delete this folder to remove the /kc shorthand -->
# kc — shorthand for kiro-commander

Treat `/kc <verb> [args]` exactly as `/kiro-commander <verb> [args]`. Follow
`~/.kiro/skills/kiro-commander/SKILL.md` for the verb (read it first if it is not already in your context).
Verbs: `onboard`, `add`, `review` (and `rereview`, which is the same), `run`, `status`, `stop`. `/kc commands` (or `/kc help`): run
`python3 ~/.kiro/skills/kiro-commander/scripts/commands.py --list` and show its output as it is, in a code block. With no verb, ask which one.
