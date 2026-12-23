# PORTING.md — super-board → kiro-commander

This pack is a port of [EricTechPro/super-board](https://github.com/EricTechPro/super-board)
v3.1.2 (MIT © Eric Tech) to the **kiro-cli + pluggable board** architecture. This file
is the map: what moved verbatim, what was repurposed, and what was deliberately
replaced — so you can diff against upstream and know why each file is the way it is.

## The three tiers

### 1. Ported VERBATIM (host-agnostic — upstream logic unchanged)
These needed no Monday/Kiro change; they are byte-for-byte upstream (MIT, attribution
kept in each file):

| kiro-commander path | upstream |
|---|---|
| `references/common/writing-standard.md` | `skills/super-board/references/writing-standard.md` |
| `references/common/block-template.md` | same |
| `references/common/ticket-format.md` | same |
| `references/common/pr-author-notes.md` | same |
| `references/common/decision-policy.md` | `skills/super-build/references/decision-policy.md` |
| `references/common/worker-preamble.md` | `skills/super-build/references/worker-preamble.md` |
| `skills/cmdr-visual/**` | `skills/visual/**` (SKILL + `visual.py` + `template.html` + refs) |
| `skills/cmdr-ui-refine/**` | `skills/ui-refine-loop/**` (SKILL + refs + `shoot.mjs`, `refine-setup.sh`, `pr-shots.sh`) |
| `hooks/guard-delete-outside.py`, `guard-key-literals.py`, `cleanup-wt.py` | same |

**Their logic is unchanged, but their file PATHS have been cleaned to the Kiro
layout** — `.claude/skills` → `~/.kiro/skills`, `.claude/worktrees` → the pack's
`.kiro/` worktree root, `.claude/plans` → `~/.kiro/...`. These were search paths and
defaults, not hard dependencies; the logic stayed, the paths moved. Where a reference
names `super-board-pr-body.sh` (a GitHub-PR-marker helper), treat it as "rewrite the
PR body's marker blocks" — the Review/Build lanes do that directly; see the "Replaced"
tier.

### 2. REPURPOSED (same contract, rebuilt for the pluggable board + kiro-cli `subagent`)
| kiro-commander | upstream it replaces | what changed |
|---|---|---|
| `SKILL.md` (orchestrator) | `skills/super-board/SKILL.md` | drains a pluggable board not GH Projects; dispatches via kiro-cli's `subagent` tool not `claude -p`; verbs onboard/status/run/stop |
| `skills/cmdr-build` | `skills/super-build` | Monday status moves; playbook loading |
| `skills/cmdr-qa` | `skills/super-qa` | committed Playwright specs; Monday ticket state |
| `skills/cmdr-review` | `skills/super-review` | merge gate → `scripts/merge_gate.sh`; Monday status |
| `skills/cmdr-collect` | `skills/super-collect` | files tickets into Monday Backlog |
| `skills/cmdr-git-sync` | `skills/git-sync` | generic migration gate (no Supabase); kiro-commander writing standard |
| `scripts/merge_gate.sh` | `scripts/super-board-merge-gate.sh` | gh-based gate, SHA-pinned, trimmed |
| `playbooks/multi-tenant-component-create/**` | (new — no upstream) | your multi-tenant Storybook→Strapi→BFF→Next.js flow, built on the workspace `component-integration` skill and each repo's steering |

### 3. REPLACED by Kiro/Monday natives (NOT ported — would be dead code)
Upstream has ~26 scripts; most are GitHub-Projects + Claude-Code plumbing your stack
does not use. These are intentionally absent:

| upstream (absent here) | what does the job instead |
|---|---|
| `super-board-card.sh`, `super-board-github-read.py` | `scripts/monday.py` (Monday is the board) |
| `super-board-run.sh` (legacy headless dispatcher), `super-board-codex-*` | kiro-cli `subagent` tool, driven by the orchestrator SKILL.md |
| `super-board-gh-guard.sh`, `super-board-throttle.sh`, `super-board-usage.sh` | Monday API has no GH rate-limit economics; not needed |
| `super-board-setup.py`, `super-board-status.py`, `super-board-stop.py` | the orchestrator's onboard/status/stop verbs do this inline with `monday.py` |
| `super-board-pr-body.sh`, `super-board-approval.py`, `super-board-merge-policy.py` | the lanes write PR bodies directly; merge policy lives in `merge_gate.sh` + `config.json → merge_policy` |
| `collect_sentry.py`, `collect_posthog.py`, `collect_prs.py` | OPTIONAL — drop them into `scripts/collect/` to enable those cmdr-collect sources; github/prs/architecture work without them |
| `workflows/super-board-wave.js`, `ui-refine-loop.js` | the orchestrator drives the loop directly with kiro-cli's `subagent` tool — one subagent per role, as the SKILLs document |

## Path defaults (now Kiro-native) and optional overrides

The ported scripts default to the Kiro layout — no env var is required. The worktree
root defaults under `~/.kiro/kiro-commander/worktrees`, and skill discovery searches
`~/.kiro/skills` (and `.kiro/skills` up the tree). Override only if you want a
different location:

```bash
export SUPER_REFINE_WT_ROOT="$HOME/.kiro/kiro-commander/worktrees"        # ui-refine worktrees
export KIRO_COMMANDER_WORKTREE_ROOT="$HOME/.kiro/kiro-commander/worktrees"  # guard-worktree-path
# To use the external impeccable skill with cmdr-ui-refine, install it under
# ~/.kiro/skills (or .kiro/skills in the repo); without it the loop uses its
# built-in rubric and says so.
```

## Attribution

MIT © Eric Tech. Every verbatim file keeps its upstream attribution. The repurposed
skills credit super-board in their frontmatter. Upstream version ported: **3.1.2**.
