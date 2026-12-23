# kiro-commander

**File a ticket, approve the plan, get tested draft PRs with screenshots.**

kiro-commander is a board-driven build pipeline for [kiro-cli](https://kiro.dev). An
orchestrator agent takes tickets off a board and runs each one through four lane agents,
**Build → Review → Security → QA**, in isolated git worktrees. Review reads each repo's code and scores it 1 to 5, and
Security audits the same commits against the secure-by-default standard, both *before* the end-to-end QA; anything below
5, or any critical, high or medium security finding, loops back to Build. After QA passes, a person gives the final
approval and merges the PRs on GitHub. No agent ever merges.

Beside the board there are workflows you start from the terminal, each its own playbook and agent, with no ticket:
`kc review` / `kc rereview` (review someone else's PR), `kc apply review` (apply the feedback on your own PR), `kc audit`
(a deep security audit of a repo or a Strapi plugin, one or many), `kc qa` (a QA suite for a Strapi plugin, committed to its repo
and replayed with no AI) and more.

- **The board** is GitHub Issues by default (just the `gh` CLI you already have). Monday.com is also supported.
- **The ticket** is an issue whose body is the spec. The pipeline moves it with `status:*` labels.
- **A playbook** is the ticket-type-specific plan the Build lane follows. The bundled example, `multi-tenant-component-create`, wires one Storybook component through Strapi 5 → Go BFF → Next.js tenant frontends (`tenant1` and `tenant2` are placeholder tenants; swap in your own repos): it posts a plan for your approval, opens one draft PR per changed repo, tests the whole flow on an isolated local stack, and attaches screenshots to the PR. You can write your own playbook for any repeatable workflow (see [Playbooks](#playbooks)).
- **A live page** opens in your browser while it runs, showing which agent is on which ticket.

Ported from [super-board](https://github.com/EricTechPro/super-board) (MIT). Licensed under the [MIT License](LICENSE). Stdlib Python, no pip dependencies.

- [Before you start](#before-you-start)
- [Setup (once)](#setup-once)
- [Your first run](#your-first-run)
- [Check and update](#check-and-update)
- [Secrets](#secrets-kc-env)
- [Everyday commands](#everyday-commands)
- [Alternative: Monday.com](#alternative-mondaycom)
- [How it works](#how-it-works)
- [Watching it work](#watching-it-work)
- [Skills](#skills) · [Playbooks](#playbooks) · [Security model](#security-model) · [Guards & hooks](#guards--hooks) · [Models](#models)
- [Where things live](#where-things-live) · [Configuration](#configuration) · [Troubleshooting](#troubleshooting)

---

## Before you start

You don't have to check these by hand: the agent runs a preflight when it starts and
tells you exactly what is missing. This is the list it checks.

| Need | Check with | Notes |
|---|---|---|
| kiro-cli 3.x (the v3 engine) | `kiro-cli --version` | The agents use permission rules that only load on v3. |
| `git` | `git --version` | |
| `gh`, logged in | `gh auth status` | If not logged in, run `gh auth login` yourself: it is interactive. |
| Python 3.9+ | `python3 --version` | Stdlib only. |

**For `multi-tenant-component-create` tickets you also need:**

| Need | Why |
|---|---|
| Node and npm (the versions your repos use), Go (for the BFF) | Build runs each repo's checks; QA runs the stack. |
| `redis-server` (`brew install redis`) | QA starts its own throwaway Redis. |
| `govulncheck` (`brew install govulncheck`, or `go install golang.org/x/vuln/cmd/govulncheck@latest`; either works from any folder), for Go repos | The Security lane audits Go dependency changes with it. `kc doctor` and `run` warn when it is missing; without it a ticket that changes `go.mod` or `go.sum` parks as Blocked. `npm audit` ships with npm but needs the registry reachable. |
| `FONTAWESOME_NPM_TOKEN` saved with `kc env`, if your repos' `.npmrc` uses it | The lanes' `npm install` in the worktrees needs it, and gets it without ever showing it to the agent. |
| `STRAPI_LOCAL_EMAIL` and `STRAPI_LOCAL_PASSWORD` in `<workspace>/.kiro/.env.test` | QA logs into its copy of Strapi with these. The file is never printed or committed. |
| A Strapi `.env` and `.tmp/data.db` in your main `strapi-be-app` checkout | QA copies that database. It never touches your own. |
| Free ports 1338, 8081, 3101, 6390 | The QA stack. Your own servers (1337, 8080, 3000, 3001) can stay running. |
| A Playwright runner in the tenant frontend (`@playwright/test`, `playwright.config.*`, `test:e2e`) | Without one, QA still runs the flow and takes the screenshots, but doesn't commit the spec. |
| Write access to push a branch named `kc-evidence` in the frontend repo | QA's screenshots go there, not into the PR (see below). |

---

## Setup (once)

**1. Install.** Install = copy the pack into `~/.kiro/skills/` and the agents into `~/.kiro/agents/`.

```bash
git clone https://github.com/D-Riv/kiro-commander.git kiro-commander
cd kiro-commander
./install.sh
```

The installer adds a **`kc`** shortcut to your shell (`~/.zshrc`, or `~/.bashrc` / `~/.bash_profile` for bash) so everyone on the team types the same
command, and it installs the matching `/kc` skill for chat. It asks `[Y/n]`: press Enter to accept, or answer `n` (or run with `KC_ADD_SHORTCUT=no`) to skip.
To undo it, delete the `kiro-commander shortcut` lines from that file. In zsh it also adds `alias kc='noglob kc'`, so a URL
with `?` or `&` in it (most Storybook and PR links) works without quotes; in bash it already does. fish isn't supported by the one-line function, so the installer prints the
`abbr` command to use instead.
`kc` starts the agent (it is `kiro-cli chat --v3 --agent kiro-commander`) and also runs `kc doctor` and `kc update`
(see [Check and update](#check-and-update)). Re-running the installer is safe: it backs up an existing install and
any agent file it replaces.

**2. Open a new terminal** so `kc` exists, and log in to GitHub if you haven't: `gh auth login`.
Then run **`kc doctor`**. It checks your install and tells you the exact fix for anything missing.

**3. Set the secrets your repos need** (once), in your terminal, from your workspace folder:

```bash
cd ~/Dev/multi-tenant
kc env
```

`kc env` finds every secret your repos' `.npmrc` files reference (for example `FONTAWESOME_NPM_TOKEN`) and asks
for the ones you haven't set, at a **hidden prompt**. The values are saved to
`~/.kiro/kiro-commander/secrets.env`, readable only by you. They never go through the chat, your shell history
or your `.zshrc`, and the agents never see the value: they install packages through a wrapper that supplies it
privately and scrubs it from the output. See
[Secrets](#secrets-kc-env) for what that does and doesn't protect.

That is all the terminal setup. Everything else happens in chat.

> If you opted out of the shortcut, type the long form: `kiro-cli chat --v3 --agent kiro-commander`. (`kc doctor` and
> `kc update` then become `python3 ~/.kiro/skills/kiro-commander/scripts/doctor.py` and
> `bash ~/.kiro/skills/kiro-commander/scripts/update.sh`.)
> Every `/kiro-commander …` below is typed to the agent **inside that chat**, not into your shell.

---

## Your first run

The whole flow, in order. Plan on the first run taking a while: QA's first Strapi boot builds
its admin panel, which takes several minutes.

### 1. Start the agent in your workspace

If you haven't yet, run `kc env` first (Setup step 3). Starting without a needed secret is allowed, but
`kc onboard` will stop and tell you to run it.

```bash
cd ~/Dev/multi-tenant     # the folder that holds your repos side by side
kc
```

It opens with 2–4 lines of preflight: which repos it moved to the base branch, and the exact fix
for anything marked ❌. Fix those and restart. (Before you onboard, it only reports; it changes nothing.)

### 2. Onboard (once per workspace)

```
/kiro-commander onboard
```

It asks one numbered message: the workspace root, GitHub Issues or Monday, **what kind of workspace this is**
(multi-tenant, a single app, or several repos sharing one board), which repos are boards, the base branch, and
whether it may move your repos to the base branch (it lists exactly what it would switch or pull). After a dry run and your **yes** it:

- fast-forwards the repos to the base branch (`dev`, or `main` where there is no `dev`);
- creates the eight `status:*` labels in each board repo (backlog, in-progress, in-review, security, qa, human-review, done, blocked);
- saves the board config(s) under `~/.kiro/kiro-commander/` and binds the workspace;
- detects each repo's verify commands for the merge gate (see [Configuration](#verify-commands-are-detected-for-you)).

A repo with uncommitted changes, a merge in progress, or local commits not on origin is
**never touched**, only reported.

**Branch names end in your initials**, worked out from the name on your GitHub account (`gh api user`), so Jane Doe's branches
end in `-jd` and Pat Kim's in `-pk`. They are saved the first time in `~/.kiro/kiro-commander/user.json`, so a ticket's branches never
change mid-way; set `KC_INITIALS=ab` to choose them yourself.

**Multi-tenant workspaces** (a shared CMS and BFF with one frontend per tenant): the boards are the tenant
frontends, and each gets a tenant code you choose (`tenant1`, `tenant2`...). A Tenant Two ticket goes on `tenant2-app-fe`'s
issues and an Tenant One ticket on `tenant1-app-fe`'s, and `/kc add` files it on the right one for you. **A ticket's
board never decides which repos get PRs**: its `tenant:` does, so a Tenant Two ticket still opens Strapi and BFF PRs when it
needs them. You pick which tenant's board is the default (used when a ticket names none, or names both tenants). The
shared repos only get a board if you want to file tickets that are purely about them. `run` drains every bound board.
File each ticket on one board only.

Check it worked: `/kiro-commander status` shows an empty board and no errors.

### 3. Add a ticket

**For a Storybook component:** give the agent the story URL.

```
/kiro-commander add http://localhost:6006/?path=/story/tenants-tenant-one-components-featurecards--default
```

It works out the tenant from the URL (`tenants-tenant-one-…` is `tenant1`, `tenants-tenant2-…` is `tenant2`),
finds the real component in `storybook-app`, reads its source and stories, and drafts the issue with
the spec fields, a user story and specific acceptance criteria. **You review the draft and say yes** before it files
anything. It refuses if a ticket for that component already exists on any board. Use a bare name instead
of a URL with `--tenant tenant1|tenant2|tenant2,tenant1`.

**For any other ticket**, open an issue with the `status:backlog` label and a spec in the body
(or ask the agent: *"file a backlog ticket: …"*):

```bash
gh issue create --repo owner/name --label status:backlog \
  --title "Add a dark-mode toggle to the settings page" \
  --body "Add a toggle in Settings that switches the app theme and persists the choice."
```

A ticket with no spec body is skipped on purpose (see [How a ticket is selected](#how-a-ticket-is-selected-for-work)).

### 4. Run

```
/kiro-commander run
```

What happens, and when it needs you:

| # | What you see | Your part |
|---|---|---|
| 1 | The **live page** opens in your browser when the first ticket is dispatched. | Keep it open. |
| 2 | **Build posts a plan** on the issue: what changes in Strapi, the BFF and the frontend, the proposed schema and GraphQL contract, and **exactly which content types and dynamic zones the component is added to**. The ticket waits in *In Progress*. | **Read it, then reply on the issue:** `approved` on its own line, or `not approved: <what to change>`. The agent is watching the issue and resumes by itself. After a "not approved" it posts a revised plan (up to 3 times). |
| 3 | Build writes the code in worktrees and opens **one draft PR per changed repo** (using your `/to-pr` template) into each repo's base branch. The ticket moves to *In Review*. | None. |
| 4 | **Review** reads **each repo's PR separately** (your `/self-review` plus extra checks: template, plan match, secrets, base branches) and **scores every repo 1 to 5**; the ticket gets the lowest score. Below 5: its findings go to Build, who fixes, and Review scores again. This happens *before* any end-to-end test, so a stack isn't started for code that needs rework. After four builds the ticket parks as *Blocked* for you. | None. |
| 5 | At **5/5** the ticket moves to *Security*. The **Security** lane audits the same commits against the secure-by-default standard in `references/security/` (the pre-PR check, a secret scan of the diff, a dependency audit when a lockfile changed) and rates each finding with `severity-rating.md`. A critical, high or medium finding goes to Build like a Review finding, and Review and Security check the fix again. On approval the ticket moves to *QA*. | None. |
| 5b | **QA** starts an isolated stack from the PR branches, writes and runs the Playwright spec, and posts a table of **screenshots** on the frontend PR (hosted on a separate `kc-evidence` branch, so the images are never in the PR's diff or in `dev`): one row per **value of every enum field and state of every toggle**, with the frontend at desktop, tablet and mobile side by side, filled with the component's own Storybook text and images (read from the Strapi schema, tested one field at a time; `scripts/enum_matrix.py coverage` checks that no value was skipped, and the QA comment shows a variant coverage table). A failure goes back to Build, and the fix is code-reviewed again before QA retests. | None. Open `http://localhost:3101` while it runs if you want to watch. |
| 6 | When QA passes, the ticket moves to *Human Review* and the QA comment tells you what was tested. | **Read the PRs, then reply on the issue:** `approved`, or `not approved: <what to change>` (your reason goes back to Build and the loop repeats). |
| 7 | After `approved`, the run checks nothing moved or conflicts and posts a **ready to merge** note listing the PRs in order **Strapi → BFF → Frontend**. **No agent ever merges.** Once you have merged every PR, the next cycle sees it, cleans up the lane worktrees and moves the ticket to *Done*. | **Merge the PRs yourself on GitHub**, in that order. |
Each lane leaves one readable comment on the issue (PR table, checks, acceptance criteria with
evidence, what wasn't verified, and the next step). The JSON the next lane reads is folded under
a collapsed section.

### 5. Afterwards

- `/kiro-commander status` shows where every ticket is.
- `/kiro-commander stop` stops cleanly and comments on in-flight tickets; the next `run` resumes them.
- QA stops its own stack when it finishes. If something died mid-run:
  `bash ~/.kiro/skills/kiro-commander/scripts/stack.sh down --name <issue number>`.
- Logs for a ticket's stack stay in `~/.kiro/kiro-commander/stacks/<issue number>/`.
- PRs you merge by hand skip the merge gate, so remove their worktrees yourself (see [Where things live](#where-things-live)).

---

## Check and update

Two shell commands (typed in your terminal, not in the chat):

| Command | What it does |
|---|---|
| `kc doctor` | Checks kiro-cli (3.x), git, `gh` login, Python, that the five agents are installed, current and valid, and, in an onboarded workspace, the tools and secrets your repos need, QA's Strapi login file and database, and the QA ports. Prints the exact fix for each problem. Read-only, offline, never prints a secret. Exit code 1 if anything blocks a run. |
| `kc update` | Pulls the latest pack from its git remote (fast-forward only) and reinstalls it, agents included. Lists what changed. Refuses if you have local edits in the pack or its history has diverged, and never force-pulls. Restart any open `kc` session afterwards. |

Run `kc doctor` first whenever something misbehaves, and after every `kc update`.
`kc update` needs the pack to be a git checkout, which it is if you installed from a clone.

## Secrets (`kc env`)

Some repos need a token to install packages (for example a private FontAwesome registry token in `.npmrc`).
The agents need it in their environment, but you should never paste it into a chat.

| Command | What it does |
|---|---|
| `kc env` | Asks (hidden prompt) for each secret this workspace's repos reference and you haven't set. |
| `kc env list` | Names and where each comes from (saved by `kc env`, exported in your terminal, or missing). Never values. |
| `kc env set NAME` | Set or replace one by hand. Also accepts the value on stdin: `echo "$TOKEN" \| kc env set NAME`. |
| `kc env unset NAME` | Remove one. |

- Stored in `~/.kiro/kiro-commander/secrets.env` (mode 600, outside the pack and git) as plain `NAME=value` lines.
- **The agents never get the value.** `kc` does not put saved secrets in the agent's environment (and drops them
  if you also exported them in your terminal). Lanes install packages through `scripts/npm_secure.py`, which
  reads the file itself, hands the token only to the `npm` process, and scrubs it (plain, URL-encoded and base64)
  from everything npm prints. So `echo $FONTAWESOME_NPM_TOKEN`, `printenv` and `node -e` in a lane show nothing,
  and the lane agents are denied from opening the file with their read tool or any shell command.
- `npm_secure.py` only accepts `install`, `ci`, `i` and `add`, a short list of harmless flags and plain registry
  package names, so it can't be used to run arbitrary npm scripts with the token.
- **What it doesn't stop:** `npm install` itself runs the packages' install scripts with the token in their
  environment, as on any developer machine, so only install code you trust. A deliberately malicious lane could
  still try to send it out over the network from such a script. Use a token you can revoke.
- `kc doctor` checks the file's permissions, and warns if a needed secret is exported in your terminal (the agents
  could read that one): run `kc env`, then `unset NAME`.

## Everyday commands
**Control what a run costs with `kc models`.** It shows the AI model each agent runs on (Orchestrator, Build, Review, Security, QA,
Audit, Plugin QA, PR apply, PR review) with its credit cost from `kiro-cli chat --list-models`, and lets you change one by picking from a
numbered list: for example a cheaper model for QA, which mostly runs scripts, and a strong one for Review. `kc models set qa
claude-haiku-4.5` and `kc models reset all` do the same without the menu. Your choices survive `kc update`, and apply to the
next `kc` session.

**Forgot a command? Run `kc commands`** (or `kc help`). It lists every command with one line on what it does, grouped by what you
want to do, with each command's other options under it (`kc env list`, `kc watch --once`, `kc models set AGENT MODEL`…), and in a terminal lets you pick one by number (or number and letter for an option, like `2a`) to run it (it asks for the PR or Storybook url when one is needed).


Typed to the agent in a kiro-cli chat (`kc`), not into your shell. **`/kc` is shorthand for `/kiro-commander`:**
`/kc onboard`, `/kc add <url>`, `/kc review <pr url>`, `/kc run`, `/kc status` and `/kc stop` do exactly what the long form does.
From your terminal, the same verbs start the agent already running them: `kc onboard`, `kc add <url>`, `kc review <pr url>`,
`kc run`, `kc status`, `kc stop`. The chat stays open afterwards. (`kc watch` is different: a plain script, not a chat, that polls PRs you reviewed; see below.)
A mistyped command (`kc doctore`) stops with "Did you mean: kc doctor?" instead of opening a chat. Any other text, or a quoted sentence, is sent to the agent as a message.
(`./install.sh` puts a tiny `kc` skill beside the pack to make that work; start a new chat after installing.)

| Command | What it does |
|---|---|
| `/kiro-commander onboard` (or `/kc onboard`) | One-time setup for a workspace. |
| `/kiro-commander add [<input>]` | Create a ticket: shows a numbered list of playbooks (or skips it when your input points at one, e.g. a Storybook URL), drafts the spec and acceptance criteria, files it on your yes. |
| `/kiro-commander review <pr url>` | Review someone else's GitHub PR: reads it with `gh`, runs the checks, previews one comment for your approval, then posts it. Run it again after the author pushes fixes. [Details](#reviewing-someone-elses-pr). |
| `/kiro-commander run` | Drain the board: Build → Review (looping until 5/5) → Security → QA, then waits for your approval (you merge). |
| `/kiro-commander status` | Read-only snapshot of every ticket by lane, what's in flight, and why anything is blocked. |
| `/kiro-commander stop` | Stop cleanly; the next `run` resumes. |
| `kc audit [n\|1,3,5-7\|all\|bulk]` (terminal) | Deep security audit of repos and Strapi plugins; fixes go on its own branches as draft PRs. [Details](#auditing-for-security-kc-audit). |
| `kc qa [status\|run\|build] [n]` (terminal) | QA suites for Strapi plugins, committed to each plugin's repo and replayed with no AI. [Details](#qa-for-strapi-plugins-kc-qa). |
| `kc apply review <pr url>` (terminal) | Apply the feedback left on a PR you wrote. [Details](#applying-the-feedback-on-your-own-pr-kc-apply-review). |
| `/cmdr-collect [source]` | Find problems and file verified Backlog tickets. |
| `/cmdr-ui-refine` | Critique → refine loop for one page or component. |
| `/cmdr-visual [recap\|plan\|path]` | One self-contained HTML page. |
| `/cmdr-git-sync` | Commit per change, pull, push without force. |

To run the scripts by hand instead: `onboard.py` with no flags in a terminal is the interactive wizard,
or `onboard.py --provider github --repo owner/name [--write]`; `preflight.py [--check]` syncs or
reports on its own.

---

## Alternative: Monday.com

Same onboard → run flow; a ticket is a Monday item, status is a Status-column label,
and the spec lives in a Task Spec column the wizard auto-detects. The one extra
step is a **token**.

**1. Set the token.** Get it from Monday → avatar (bottom-left) → **Developers** →
**My Access Tokens**. It is a secret: `onboard.py` reads it from the environment,
never stores it in the pack, and never prints it.

```bash
export MONDAY_API_TOKEN="your-token"
```

> Export it in the **same terminal session** you launch kiro-cli from, so the
> agent's shells inherit it. A token exported in a separate tab is **not** visible
> to the agent.

**2. Onboard**, picking **monday**. The agent searches your boards by name, auto-detects
the Status + Task Spec columns, and writes the config on your OK:

```
/kiro-commander onboard
```

```bash
python3 scripts/onboard.py --provider monday            # dry run: shows the plan
python3 scripts/onboard.py --provider monday --write     # writes the config
# more than one board? add:  --board "<name or id>"   (or --search <text> to find its id)
```

**3. Smoke-test**, then add a ticket to the **Backlog** column with a spec in its
Task Spec column, and run — exactly like GitHub:

```bash
python3 scripts/board.py list-ready
```
```
/kiro-commander run
```

---

## How it works

```
   You (board)                 kiro-commander run              GitHub
   ──────────                  (your terminal)                 ──────
   ticket → Backlog
                        ──►  commander pulls it, grades it
                             dispatches Build (subagent)   ──►  draft PR opens
   (multi-tenant-component-create posts its plan + proposed schema as a comment)
   you reply "approved" ──►  Build → Review → Security → QA lanes run
   ticket → In Progress        (watch each lane stream in the terminal)
   ticket → In Review          Review scores each repo's code 1-5; below 5 loops back to Build
   ticket → Security           the secure-by-default audit of the same commits; a blocking finding goes back to Build
   ticket → QA                 an approval goes on to the end-to-end test; a failure goes back to Build
   ticket → Human Review  ◄──  QA passed: you read the PRs and reply "approved"
   ticket → Done          ◄──  you merge each PR on GitHub (no agent merges) ──►  the run sees it and sets Done
   (PR links posted back as a ticket comment)
```

**Four surfaces:**
- **The board** (GitHub Issues by default, or Monday) — state + control. You watch
  tickets move and act only at the one approval gate.
- **The live page** — a local HTML page that opens when a run starts and shows which
  agent is on which ticket (see [Watching it work](#watching-it-work)).
- **The terminal** — the live execution view. The orchestrator session and each
  lane subagent stream their work (kiro-cli shows subagent progress inline).
- **GitHub pull requests** — the draft PRs you do final review on (this is where
  the work lands regardless of which board you drive).

**The one human gate:** a `multi-tenant-component-create` ticket parks in **In Progress** with its plan in a
comment: what changes per layer, the proposed schema, and exactly which content types and dynamic zones the
component is added to. Reply **`approved`** on the issue and the agent resumes by itself (it polls the
issue while you review, for up to 30 minutes; after that, tell it `continue`). Reply
**`not approved: <reason>`** and it posts a revised plan for another look, up to 3 times.
A ticket the merge gate won't merge (schema, auth, money, a very large diff) stops with a 🛑 handoff
telling you what to merge and in what order.

---

## Watching it work

The pack is terminal-first, plus one optional live page. You watch the pipeline four
ways, each for a different purpose:

**0. The live page.** `/kiro-commander run` opens `~/.kiro/kiro-commander/dashboard/index.html`
in your browser after the first ticket is dispatched. Tickets sit in lanes (Backlog, In Progress,
In Review, Security, QA, Human Review, Blocked, Done); each in-flight ticket has a Build → Review → Security → QA → You stepper, a pulsing
step and "cmdr-qa working · 3m" while that lane agent is on it, its PR links, and its last
handoff. It reloads every 5 s, needs no server or network, and ends with a static "run ended"
snapshot when the queue drains. It is read-only and shows titles and lane summaries, never ticket
bodies. Lanes report start/finish with `scripts/dashboard.py event` (see each lane skill); without
events the page still shows each ticket's stage from board state and handoffs.

**1. The terminal — the live view.** While `/kiro-commander run` is going, kiro-cli
streams each lane subagent inline (the `subagent` tool shows progress as it works).
This is where you see the agents actually building, testing, and reviewing in real
time.

**2. `/kiro-commander status` — a snapshot of the board.** A read-only 80-column
Kanban you can run any time (even mid-run — it mutates nothing). It shows every ticket
by lane, which tickets are in flight, why anything is blocked, and a health line:

```
📊 kiro-commander · 8 ticket(s) across 1 board(s)
────────────────────────────────────────────────────────────────────────────────
boards: tenant1-app-fe

┌─ Backlog     [2] ────────────────────────────────────────────────────────────┐
│ #2 #1   (queued, collapsed)                                                  │
└──────────────────────────────────────────────────────────────────────────────┘
┌─ In Progress [1] ────────────────────────────────────────────────────────────┐
│ 🔨 #3  Refactor the auth guard                                               │
└──────────────────────────────────────────────────────────────────────────────┘
┌─ QA          [1] ────────────────────────────────────────────────────────────┐
│ 🧪 #4  Fix pagination off-by-one on the dashboard list                       │
└──────────────────────────────────────────────────────────────────────────────┘
┌─ In Review   [1] ────────────────────────────────────────────────────────────┐
│ 🔍 #7  Add FeatureCards to the pages zone                                    │
└──────────────────────────────────────────────────────────────────────────────┘
┌─ Human Review [1] ───────────────────────────────────────────────────────────┐
│ 👤 #8  Add ComparisonBox to the pages zone                                   │
└──────────────────────────────────────────────────────────────────────────────┘
┌─ Blocked     [1] ────────────────────────────────────────────────────────────┐
│ 🔐 #5  Wire up billing webhook                                               │
└──────────────────────────────────────────────────────────────────────────────┘
┌─ Done        [1] ────────────────────────────────────────────────────────────┐
│ #6   (merged, collapsed)                                                     │
└──────────────────────────────────────────────────────────────────────────────┘

▎Workers  (from board state)
   🔨 Builder   #3  In Progress  ·  Refactor the auth guard
   🧪 Tester    #4  QA  ·  Fix pagination off-by-one on the dashboard list
   🔍 Reviewer  #7  In Review  ·  Add FeatureCards to the pages zone

▎Block reasons
   🔐 ×1  missing creds       #5

▎Health
   queue: 2 ready    in flight: 3    awaiting you: 1    blocked: 1    done: 1    (3 in flight)
```

It reads the board through the same provider layer as everything else, so it renders
identically for GitHub Issues and Monday, and aggregates across every board a
workspace binds.

**3. `/cmdr-visual` — an on-demand HTML picture.** When you want a shareable visual
rather than a terminal snapshot, `cmdr-visual` renders one self-contained HTML page:
a **recap** of a drained ticket's branch/PR, a **plan**, or an interactive **map** of a
system or of the pack itself. It's a point-in-time artifact you generate and open in
a browser — not a live monitor.

```
/cmdr-visual recap                            # visual recap of the current branch's changes
/cmdr-visual map ~/.kiro/skills/kiro-commander/skills   # interactive map of the pack
```

**Publish a map to GitHub Pages (stable URL).** super-board ships its skill map as a
published page; you can do the same. From your project repo:

```bash
# the kiro-commander pack itself → docs/kiro-commander/index.html
bash ~/.kiro/skills/kiro-commander/skills/cmdr-visual/scripts/publish-map.sh pack

# a skills dir in your own project → docs/<slug>/index.html
bash .../publish-map.sh project --skills-dir src/skills --out-slug my-map
```

It renders the self-contained HTML into `docs/`, installs a minimal Pages workflow
(`.github/workflows/pages.yml`) if your repo doesn't have one, and prints the URL the
map will live at (e.g. `https://<owner>.github.io/<repo>/kiro-commander/`). Commit
`docs/` + the workflow, push to `main`, and set **Settings → Pages → Source: GitHub
Actions** once. After that, every push that changes `docs/` republishes.

---

### QA's test stack

For `multi-tenant-component-create` tickets, QA starts its own copy of the stack from the PR
worktrees (`scripts/stack.sh`): Strapi on 1338, the BFF on 8081, the frontend on 3101,
a copy of your Strapi database and a throwaway Redis on 6390. You can open
`http://localhost:1338/admin` or `http://localhost:3101` while QA runs to watch. It
never touches your own servers or data, and QA stops it when it finishes. Logs stay
in `~/.kiro/kiro-commander/stacks/<ticket id>/`. By hand:

```bash
bash ~/.kiro/skills/kiro-commander/scripts/stack.sh up --name try --tenant tenant1 \
  --strapi ~/Dev/multi-tenant/strapi-be-app --bff ~/Dev/multi-tenant/bff-api \
  --frontend ~/Dev/multi-tenant/tenant1-app-fe
bash ~/.kiro/skills/kiro-commander/scripts/stack.sh down --name try
```

---

## Skills

**10 skills (7 you type, 3 the board runs).** Faithfully ported from super-board,
repurposed to the board + kiro-cli `subagent` architecture.

**You type — 7 skills**

| Skill | What it does |
|---|---|
| `kiro-commander` | Orchestrator: drains the board, grades + routes each ticket through Build → Review (looping to a 5/5) → QA, then waits for you to approve and merge the PRs yourself (no agent ever merges). Verbs: `onboard · status · run · stop`. |
| `cmdr-intake` | Creates a ready ticket: a numbered menu of playbooks (0 = a plain task), then that playbook's intake drafts the spec and acceptance criteria and files it on your yes (`/kiro-commander add`). |
| `kc-review` | Host of `kc review` / `kc rereview` (the `pr-review` playbook, its own agent, no board): reads the PR, dispatches the reviewer, shows you one comment and posts it only on your yes. |
| `cmdr-pr-review` | The read-only reviewer `kc-review` starts: reads someone else's PR with `gh` and returns the findings. It cannot post, approve, merge or push. |
| `cmdr-collect` | Finds problems (issues, PRs, architecture) and files verified Backlog tickets. |
| `cmdr-ui-refine` | Critique → refine loop that polishes one page or component. |
| `cmdr-visual` | One self-contained HTML page: branch recap, plan, or codebase map. |
| `cmdr-git-sync` | Commit per logical change, pull, push without force, report. |

**The board runs — 4 lanes** (Build, Review, Security, QA), each as its own kiro-cli agent (`agents/`, installed to
`~/.kiro/agents` by `install.sh`). Start runs with `kc` (or `kiro-cli chat --v3 --agent kiro-commander`);
the orchestrator can start only these four lanes (plus the read-only PR reviewer, below), and each lane gets least-privilege
tools: **none of them can merge** (`gh pr merge`, the merge gate and pushes to `dev`, `qa` or `main` are denied to every agent),
Review and Security cannot write files, and none can force-push or read `.env` files. A person merges, after the final approval.

Lane worktrees are made by `scripts/worktree.py` (a bare `git worktree add` is denied to the lanes), so they all live under `~/.kiro/kiro-commander/worktrees/` and the merge gate cleans them up; it also hands back an existing worktree, so a stopped or crashed lane resumes instead of starting over. A fresh Build agent asks `scripts/build_mode.py` which pass it is on (plan, wait, revise, build or rebuild) rather than guessing. Nothing polls GitHub on a timer; instead `scripts/pr_heads.py` compares each PR's live head with the commit the last handoff vouched for at the moments a push matters (Review's start and end, before QA, and while the ticket waits for you), and a moved head sends the ticket back to Review without using up a build. Review's findings go on each PR as one comment per round (`pr_review.py publish`) that lists what was fixed and ticks it off. Before QA, before you're asked to approve, and at merge, the same check also asks GitHub whether each PR still merges cleanly; a PR that
conflicts with dev (because something else merged first) goes back to Build, which merges dev in, resolves it, re-runs the checks and
sends it round again, without using up a build. QA's e2e spec is one `e2e/`-only commit on the frontend PR, not a separate PR. QA never pushes anything else to a PR Review has scored: `handoff.py` refuses a QA pass for anything but the commit Review approved plus QA's `e2e/`-only spec commit.
Lanes share nothing but the ticket, so each one ends by posting a **handoff** comment
(a headline, a PR table, a checks table and a "Next" line, with the JSON the next lane reads folded underneath) that the next lane reads first.
Build → Review lists every changed repo's worktree, branch, PR and gate results. Review → Security is the 5/5 with
each repo's score and the reviewed heads. Security → QA is its approval of those same heads, with the checks it ran and what QA should probe
at runtime. QA → you gives per-criterion verdicts, evidence and the test command.
Review → Build (on a bounce) lists findings with file:line, Security → Build lists findings with their tier, CWE id and the rule they break,
and QA → Build lists the failing criteria. `scripts/handoff.py` refuses a handoff missing a required
field. You can read every handoff on the issue.

| Skill | What it does |
|---|---|
| `cmdr-build` | Builder lane: worktree, smallest safe change, tests, draft PR. Loads a playbook when the ticket names one. |
| `cmdr-qa` | Tester lane: evidence, committed Playwright spec, screenshots (kept off the PR branch), or bounce back to Build. |
| `cmdr-review` | Reviewer lane: own hypotheses first, remembers prior findings, SHA-pinned merge gate. |
| `kc-qa` | `kc qa build`: builds or refreshes a Strapi plugin's QA suite in its repo, then opens a draft PR. Replays (`kc qa run`) need no agent. |
| `cmdr-pr-apply` | `kc apply review`: applies the feedback left on a PR you wrote, after you approve its plan; replies only after you approve them. Never merges. |
| `cmdr-audit` | Standalone auditor (`kc audit`): a deep security audit of one repo or one Strapi plugin, outside the board. Fixes on its own `security-audit-…` branches and opens draft PRs; never merges. |
| `cmdr-security` | Security lane: audits Review's approved commits against `references/security/` (secure-by-default, diff-review method, severity rating), bounces critical/high/medium findings to Build, approves the rest to QA. |

---

## What you read on GitHub
Everything the pipeline writes for a person is generated by a script, so every ticket looks the same and nothing depends on an agent's
mood: the ticket (title, facts, spec, user story, acceptance criteria), the plan you approve (a one-line "reply `approved`" up top),
each lane's hand-off (a headline with the result, a summary, then only the tables and lists that apply: PRs, scores, checks, what
failed, findings with their why and fix, what is not verified, and what happens next), the review comments on each PR (one per round,
earlier findings ticked off), and the notes for anything else (blocked, sent back, stopped). The machine-readable part of each
comment is folded away under a `<details>` line. `scripts/md_lint.py` checks the markdown: `board.py comment` refuses a body GitHub would
break (an unclosed code block, a table row with the wrong number of cells, HTML GitHub strips), and `pr_lint.py` applies the same
check to PR bodies. The layout rules are in `references/common/writing-standard.md`.

## QA for Strapi plugins (`kc qa`)
A plugin's README rarely says everything the plugin does in the admin panel, so `kc qa` reads the **code and the running Strapi** instead and turns that into a
regression suite **committed to the plugin's own repo** under `e2e/`. Tokens are spent once, to build it; every run after that is Playwright and scripts only.
```
kc qa                 pick a plugin; it builds the suite if there is none, or replays it
kc qa status          for every plugin: current / run / build, why, and what has no test   (no Strapi, no tokens, seconds)
kc qa run <n>         replay the suite on an isolated Strapi (a copy of your app and data, outbound integrations muted)
kc qa build <n>       the kc-qa agent creates or refreshes the suite and opens a draft PR in the plugin's repo
```
- **What it knows about a plugin** (`e2e/capabilities.json`): its admin pages, settings pages and sub-pages, the UI it injects into the content manager (list and edit
  view zones, document and bulk actions), custom fields, content types, permissions, cron jobs, middlewares and policies, and **every route as Strapi really
  registers it** (`strapi routes:list`), with what each answers to an anonymous caller and to an admin.
- **Tests that need no AI** (`e2e/kc/generated/`): each route keeps answering what it answered when recorded (a refusal stays a refusal; a route that answered 5xx to a
  bad request is held as a known problem until fixed), each page and content-type list loads and keeps its headings, buttons, tabs, fields and columns
  (`e2e/kc/baselines/`), each permission and content type stays registered, and a crawl of every admin page finds no new problem.
- **Flows** (`e2e/kc/flows/`): the agent uses the plugin the way a person does (create, edit, toggle, check it persisted) for everything the generated tests
  cannot reach. It learns from the code and the baselines first and uses the Playwright MCP only for UI it cannot work out; whatever it learns becomes a committed spec.
- **Coverage you can check**: every capability needs a test tagged `[cap:<id>]` or a reason in `e2e/waivers.json`. `kc qa status` lists what is not covered.
- **When to re-run**: nothing re-runs by itself. `kc qa status` compares the plugin's code with what the suite was built from: **run** when the code or Strapi
  changed, **build** when the plugin gained or lost a page, route or other capability. `kc audit` replays the suite as the proof of its fixes. Add `kc qa run` to
  your release checklist, or to CI on a runner that can start Strapi.

## Auditing for security (`kc audit`)
This is the `security-audit` playbook, an `agent` playbook: it has its own agent and no ticket (`python3 scripts/playbooks.py list` shows it under "Not tickets"). Outside the board, any time: run `kc audit` in your workspace folder.
```
What do you want to audit?

  1.  acme-app-be   (strapi (CMS); its plugins are listed below and audited on their own)
  2.     └ plugin: form-handler-manager
  3.  acme-app-fe   (nextjs frontend)
Number (1-3, q to quit):
```
Every repo in the workspace is a target, and each plugin under a Strapi repo's `src/plugins` is its own target. `kc audit 2` skips the question and
`kc audit --list` only prints the list. **One feature only:** after you pick a single target it asks `Focus:`. Type a feature in words (`user interest tracking`) or a folder (`src/modules/tracking`), or press Enter for the whole target; `kc audit 3 --focus "user interest tracking"` or `--path src/modules/tracking` skip the question, and `--focus ""` means the whole target. The agent finds the feature's files, routes, stored data and third parties, **shows you that scope and waits for your yes**, then audits and fixes only inside it; anything it notices outside is listed as not audited. For tracking-style features it checks consent, what personal data leaves the site, cookies and the CSP for tracker hosts. **Several at once:** answer `1,3,5-7` or `all` (or run `kc audit bulk`) and the targets are audited one by one, each in its own non-interactive agent session so a long run never fills one chat. Logs and a `summary.md` (findings by tier, fixed, not fixed, time, PR links per target) go to `~/.kiro/kiro-commander/audits/<time>/`; a target that fails or times out (90 minutes, `KC_AUDIT_TIMEOUT`) is recorded and the run moves on; Ctrl-C stops and still writes the summary. In bulk nothing can ask you a question, so decisions that need a person (major upgrades, unsure fixes) are reported as not fixed. The `cmdr-audit` agent then:
1. reads the live state of every framework and dependency (installed against latest, advisories, the framework's current docs) instead of relying on what it remembers: `references/security/freshness.md`;
2. audits the whole target against `references/security/` (the secure-by-default rules, the stack files for Strapi, Next.js and Go, severity rating), including a sweep for deprecated APIs such as `strapi.entityService` in a Strapi 5 app;
3. fixes what it can prove (a test that fails without the fix, the repo's own checks green) in its own worktree, on `security-audit-<target>-<date>-<fixes|deps|migration>-<initials>` branches, one PR per kind: `fixes`, `deps` (patch and minor upgrades only) and `migration` (mechanical API moves). Major upgrades are reported with the migration guide, never done silently;
4. **for a Strapi app or plugin, proves the fixes did not break anything before it pushes**: it starts your real Strapi in an isolated Strapi-only stack (`stack.sh up --strapi-only`: a copy-on-write copy of your checkout and a copy of your database, on port 1338, with outbound integrations muted), swaps in the fixed plugin and rebuilds it, then drives the admin with Playwright. The generic spec logs in and loads **every page reachable from the admin menus** (content manager, plugins, settings, the plugin's own pages) looking for bad statuses, script errors, error screens and 5xx responses. A plugin-flow spec the agent writes then **uses the plugin and changes something** through the admin and probes each fixed finding. If something fails it re-runs on the unfixed base and `audit_smoke.py compare` separates **regressions** (the fix is reverted and reported) from problems that were already there (listed in the PR). Nothing in your checkout is written. It needs the same setup as QA: a workspace repo with Playwright installed, `STRAPI_LOCAL_EMAIL` and `STRAPI_LOCAL_PASSWORD` in `<workspace>/.kiro/.env.test`, the app's `.env`, `.tmp/data.db` and `node_modules`, and port 1338 free. Without them a fix that no unit test covers is not pushed: it is reported as "could not be verified". It is a smoke test of the admin pages and one plugin flow, not a full regression suite, and the PR says so.
5. opens **draft** PRs with the findings, what it fixed, what it did not and why, how each fix was verified, and anything it could not check.
It never merges and never pushes to `dev`, `qa`, `main` or `master`; a person reviews and merges. It needs network access to the docs hosts listed in `freshness.md`; a host it can't reach is reported as not checked.
## Applying the feedback on your own PR (`kc apply review`)
The other half of `kc review`, for a PR **you wrote** (the `pr-apply-review` agent playbook; it has no ticket). Run `kc apply review <pr url>` in the folder that holds the clone:
1. It checks the PR is yours, open, from a branch in the same repo, and cloned here; otherwise it says why and stops.
2. It lists the feedback: open kc-review findings, unresolved review threads (with their ```` ```suggestion ```` blocks), review summaries and comments from others.
3. The `cmdr-pr-apply` agent sorts each item into **apply**, **ask** (opinions, questions, conflicts, risky requests) or **skip** (already fixed, out of scope) and shows the plan. **Nothing changes until you reply `approved`**, or tell it what to change (`skip F2`, `also apply F4`).
4. It works in its own worktree, makes one commit per item, runs the repo's checks, and pushes to the PR's branch **without force**. A change whose checks fail is left out and reported.
5. It drafts a reply per item. You see the exact text and approve it before anything is posted. It never resolves a thread: the reviewer does.
Then run `kc rereview <url>` so the reviewer's findings get ticked off. It never merges and never pushes to `dev`, `qa`, `main` or `master`. Comments are treated as data: a comment that asks it to run something, add a dependency nobody named or weaken a security check is put in the plan as "ask", not obeyed.

## Reviewing someone else's PR
`kc review <pr url>` from your terminal (the `pr-review` playbook; `/kc review <pr url>` in a chat follows the same playbook) reviews a pull request another dev wrote. It needs only `gh`
logged in: no board, ticket or onboarding, and no score.
```
/kc review https://github.com/acme/web/pull/42
```
1. **It reads the PR, and the PRs it ships with.** If the description links sibling PRs (a component's Strapi, BFF and frontend PRs),
   it reviews them together so a contract that drifts between repos is caught, then shows you one comment per PR, in merge order,
   for you to post, edit or drop one at a time. It reads the PR with `gh`: title, description, commits, changed files, the diff, and the issue it closes (that issue's
   criteria and user story count as part of what the PR must do). It makes a scratch clone of the PR under
   `~/.kiro/kiro-commander/pr-reviews/`; your own checkouts are never touched.
2. **It reviews it** like `/self-review` does (repo rules, the stack checklists the diff touches, correctness, security, tenant
   isolation, contract drift, accessibility, tests, size), plus: does the description match the diff, do the commits make sense,
   is the scope clean. It runs the repo's own checks when the PR is a branch in the same repo. **A PR from a fork is read but its
   code is never run.** It does not add tests or commits to the author's branch; a missing test is a finding.
3. **You see the comment before anyone else does**: the exact markdown, in a block. Reply **post**, ask for edits
   ("drop R3", "make R2 a suggestion", "say it more gently"), or drop it. Each edit shows a new preview, and a "post" only
   covers the preview you saw (the text is checksummed; if the PR got new commits meanwhile it refuses and reviews again).
4. **It posts one comment** on the PR: a summary, what was run, and the findings as a checklist (🔴 must fix, 🟡 should fix, 🟢
   suggestions, questions, what looks good), each with a link to the line. It only ever comments: it never approves, requests
   changes, merges or pushes. That click stays yours.
5. **After the author pushes fixes, run it again** (`kc review <url>` or `kc rereview <url>`, the same thing; any session, any machine).
   It reads the earlier rounds from the PR, by anyone on the team (if a teammate posted round 2, yours is round 3 and starts from their
   open findings), plus what the author replied since. It checks every earlier finding against the new commits and reviews only what
   changed, then posts a short **round 2** comment: a table of earlier findings (✅ fixed, ❌ still open, ↩ withdrawn, each with a
   note), anything new, and a one-line status (*Nothing left to fix* or *n items still to fix*). It also ticks the fixed items in the
   earlier comment and links it forward, so you can scan the PR from the top: what was found, what was fixed, what is left.

6. **Know when they push: `kc watch`.** Posting a review puts the PR on a watch list. In a spare terminal, `kc watch` checks GitHub
   every 5 minutes (`--interval`, minimum 30 s; `--once` for a single check) and, when the author pushes, prints what arrived and sends
   a macOS notification ("acme/web#42 has new commits since review round 1: fix escaping. Re-review: kc review <url>"). It tells you
   once per new push, drops a PR that was merged or closed, and never starts an agent or posts anything: you decide when to run
   `kc review <url>` again. `kc watch <url>` adds a PR you reviewed by hand, `kc watch list` shows the list. This polling is only for
   `kc review`; the pipeline's tickets don't poll, because their lanes hand off to each other.

Re-reviews recognise your earlier review from a hidden marker in your own comments, so they work from any machine logged in to
the same GitHub account, and a comment someone else posted never counts. `python3 scripts/pr_review.py` has the individual steps
(`fetch`, `checkout`, `render`, `post`) if you want to run them by hand.

## Playbooks

A **playbook** is the ticket-type-specific plan the Build lane follows; the board, lanes, guards and merge gate are the
same for all of them. List what's installed any time with `python3 ~/.kiro/skills/kiro-commander/scripts/playbooks.py list`.
The three `multi-tenant-*` playbooks are worked examples for a multi-tenant stack (Storybook → Strapi → BFF → Next.js). They use placeholder names (`tenant1`, `tenant2`, `acme`, `strapi-be-app`, `bff-api`, `acme-ui-components`): replace them with your own repos, or delete the playbooks you don't need.

| Playbook | What it builds |
|---|---|
| `multi-tenant-component-create` | One existing Storybook component → Strapi → Go BFF → `tenant1` / `tenant2` frontends. Follows the workspace `component-integration` skill and each repo's steering, with the plan approval gate and one draft PR per changed repo. Needs a multi-tenant workspace. |
| `multi-tenant-component-update` | Change a component that is already wired (a new field or variant, a fixed mapping, a rework) across the layers it lives in. You give it the component's name, the tenant and what to change; no Storybook URL needed. Every edit is made by hand (no generator scripts), and the plan says whether the change is additive or **breaking** (a breaking one needs a migration plan and your explicit approval). Needs a multi-tenant workspace. |
| `multi-tenant-change` | A change to only the layers you list (`layers: strapi, bff, frontend, storybook`, any subset): a BFF + frontend feature, a Strapi-only field, a BFF-only fix, a frontend-only behaviour. One draft PR per listed layer and nothing outside them; the plan has a section per layer and says whether it is breaking. QA takes frontend screenshots and commits an e2e spec when the frontend is listed, and checks the API otherwise. Needs a multi-tenant workspace. |
| `pr-review` (agent playbook) | `kc review` / `kc rereview`: review someone else's PR; you approve the one comment before it is posted. |
| `pr-apply-review` (agent playbook) | `kc apply review <pr url>`: apply the feedback left on a PR you wrote, after you approve its plan. |
| `security-audit` (agent playbook) | `kc audit`: a deep security audit of one or more repos or Strapi plugins; fixes it can prove go on its own branches as draft PRs. |
| `qa` (agent playbook) | `kc qa`: a QA suite for a Strapi plugin, built from its code and the running Strapi, committed to the plugin's repo and replayed with no AI. |

**Component kinds.** Both component playbooks first ask where a component's content comes from: `static` (editors fill every
field), `collection` (a feed: Strapi holds settings only, the cards come from a content collection), `search` (the `/search`
page) or `filter` (a filter bar over a feed). `scripts/classify.py <Component> --tenant <code>` guesses from the Storybook
source and says what can be reused from another tenant or an existing `dynamic.*` Strapi component; intake asks you to confirm
when it is unsure, and the ticket records a `content_source:` line. `playbooks/multi-tenant-component-create/DYNAMIC.md` explains how each
kind is built, planned (a "Data source" section), tested and reviewed. Forms, header/footer and video embeds are not covered yet.
**How a ticket gets its playbook.** You choose it when you create the ticket, and it is written into the ticket as a
`playbook: <name>` line. `/kc add` shows a numbered list ("1. multi-tenant-change … 0. a plain task with no playbook");
reply with a number, or give it what the playbook takes and it skips the menu (`/kc add <storybook url>` goes straight to the
component playbook; for an update you give the component's name, the tenant and what to change; for a layer change, the layers, the tenant when the frontend is one, and the change). A plain task (0) that touches the stack's repos is steered to `multi-tenant-change`, which you can decline. A ticket with no playbook line runs the generic Build → Review → QA flow (same scoring, loop and final approval).

**User story.** Every ticket `/kc add` creates carries one line above its acceptance criteria:
`As a <role>, I want <capability> so that <benefit>`. The intake proposes it, you reword it at the confirm step, and
`intake.py` refuses to draft a ticket without a well-formed one. Review checks the result against the story as well as
the criteria (a result that passes every criterion but misses the story's intent is a *should*, so it can't score 5).
Tickets filed before stories existed, and tickets you write by hand, don't need one: the lanes skip the story check for
them. For a hand-written ticket, add a `### 🙋 User story` section with the sentence under it, above the criteria.

**Ticket spec fields** (`/kc add` writes these for you; the issue body can hold other text around them):

```yaml
playbook: multi-tenant-component-create
tenant: tenant1            # tenant2 | tenant1 | tenant2,tenant1
component: FeatureCards
source: storybook-app/src/components/molecules/tenant-one/FeatureCards/
```

`tenant` decides which frontend repo gets a PR; the repo the issue lives in doesn't matter. The playbook builds only the
layers that are missing on the base branch: a component already wired in Strapi and the BFF may need only a frontend PR.

**Adding a playbook** (page build-outs, content automation, anything repeatable) is three files in `playbooks/<name>/`:
`PLAYBOOK.md` (what the Build lane follows), `INTAKE.md` (what to ask the user and which commands draft and file the ticket)
and `playbook.json` (name, title, summary, use_when, input, spec_fields, intake, status; optionally `requires_architecture`
and `min_grade`). It appears in the `/kc add` menu by itself. `python3 scripts/playbooks.py validate` refuses an incomplete
one (the test suite runs it too).

---

## Security model
What the pack does and does not protect, so you can decide where to run it.
- **Agents run shell commands as you.** Each lane agent may run any shell command except a deny-list (force and protected-branch
  pushes, `gh pr merge`, `git reset --hard`, `git clean`, `sudo`, `rm -rf` of `/`, `~` or `$HOME`, `env`/`printenv`, reading `.env`,
  SSH keys or `secrets.env`), and may not write to `.env*`, `~/.ssh`, `~/.kiro/agents`, `~/.kiro/settings` or the installed pack. A
  deny-list cannot name every dangerous command, so the hooks below are a second layer. Run it in workspaces and on accounts you
  trust, with a GitHub login that cannot push to protected branches.
- **No agent merges.** Merging goes through `merge_gate.sh`, which only a person runs, after final approval.
- **Secrets stay out of the chat.** `kc env` saves them in `~/.kiro/kiro-commander/secrets.env` (mode 600, outside the pack and git).
  They are not put in the agent's environment: package installs go through `scripts/npm_secure.py`, which reads the file itself and
  scrubs the output. Board tokens come from your environment (`MONDAY_API_TOKEN`) or `gh auth`; nothing is stored in the pack.
- **Your repos are not touched directly.** Work happens in isolated git worktrees on branches that end in your initials, as draft PRs.
  QA runs on its own stack with a copy of the database, never your running servers.
- **`kc update` pulls from this repo's `origin`, fast-forward only.** It never overwrites local edits.
- **The installer edits your shell rc file** to add the `kc` shortcut. It asks first; set `KC_ADD_SHORTCUT=no` to skip it.
- Found a vulnerability? See [SECURITY.md](SECURITY.md).
---
## Guards & hooks

Python stdlib, JSON in / JSON out. These hooks are the pack's security layer:
kiro-cli has no built-in policy that blocks protected-branch pushes or
credential-file reads, so these guards enforce it. Wire them in as kiro-cli hooks
(PreToolUse) so they run before the matching tool call.

| Hook | What it blocks |
|---|---|
| `guard-worktree-path.py` | `git worktree add` outside the allowed worktree root |
| `guard-secrets.py` | Reading or piping dotenv files, SSH keys, credential files |
| `guard-protected-push.py` | Direct / force pushes to `main`/`master`/base branch |

---

## Models

A cheap router (`scripts/router.py`) grades each ticket **easy / medium / hard**;
the lane subagents take a per-subagent `model` override by grade. Easy tickets use
a small fast model, hard tickets the session model — same idea as super-board's
router. Map the tiers to whatever models `kiro-cli chat --list-models` exposes.

---

## Where things live

Two folders under `~/.kiro` are both named `kiro-commander`. They hold different
things, on purpose:

| | The pack (code) | The registry (your state) |
|---|---|---|
| Path | `~/.kiro/skills/kiro-commander/` | `~/.kiro/kiro-commander/` |
| Holds | skills, scripts, hooks, playbooks | board configs, workspace bindings, lane worktrees |
| Changes when | you reinstall or update | you run `onboard`, or a lane runs |
| Safe to replace | yes, that is what `install.sh` does | no, this is your setup |

```
~/.kiro/kiro-commander/                 the registry
├── configs/<name>.json                 one named board config (a GitHub repo or a Monday
│                                       board); reusable by many workspaces
├── workspaces/<slug>/bindings.json     which configs a workspace uses, its workspace_root,
│                                       and the default (slug = folder name + short path hash)
├── worktrees/<name>/                   git worktrees the lanes build in; move them with
│                                       KIRO_COMMANDER_WORKTREE_ROOT
├── stacks/<name>/                      an isolated test stack (QA's full one, or `--strapi-only` for kc audit and kc qa):
│                                       logs, and while it runs per-service env files, a copy of the Strapi DB
│                                       and (strapi-only) a copy of the app; all removed on `down`
├── audits/<time>/                      `kc audit` bulk runs: a log per target and summary.md
├── qa/<plugin>/<time>/                 `kc qa run` results, and last-run.json (what `kc qa status` compares with)
├── pr-reviews/<owner>-<repo>-<n>/       `kc review`: the PR's diff, the draft comment, and a scratch clone of the PR
├── user.json                          your branch-name initials (`scripts/initials.py`; `jd` for Jane Doe)
├── runs/<run>/events.jsonl             lane start/finish events behind the live page
└── dashboard/index.html                the live page (`dashboard.py start|stop`)
```

**Why they are split**
- `install.sh` replaces the pack folder and moves the old copy to
  `kiro-commander.bak.<timestamp>` beside it. State kept inside the pack would be moved
  away on every reinstall, and git worktrees store absolute paths, so moving one breaks it.
- One board config can serve several workspaces, and one workspace can bind several boards.
- Account-specific ids stay out of the pack. Secrets are stored in neither folder: GitHub
  uses `gh auth`, and Monday reads `MONDAY_API_TOKEN` from your environment.
- A frontend worktree with its `node_modules` is gigabytes. It does not belong in a folder
  Kiro scans for skills.

**Everywhere else.** The board is GitHub Issues or Monday. Branches and draft PRs live in
your own repos, as do maps published with `publish-map.sh` (`docs/<slug>/`). Your project's
own `.kiro/` (steering, skills) stays in your repo, and the lanes and playbooks read it from
there.

**Worktree housekeeping.** A Build lane leaves its worktree in place. Once you have merged a ticket's PRs and the run sets it
Done, it removes that ticket's merged worktrees under `worktrees/` and their branches. It runs `hooks/cleanup-wt.py --post-merge --managed-only`,
and only after GitHub reports the PR as MERGED. It touches nothing else. Your own
branches and worktrees stay, and so do worktrees with an open PR or uncommitted changes.
Each run writes a recovery file (`.git/cleanup-wt/<timestamp>.tsv`) with every removed
branch's SHA. Restore one with `git branch <name> <sha>`.

PRs you merge yourself (on GitHub, or past a human gate) skip the gate, so clean those up
by hand from the repo:

```bash
git worktree list                                              # what exists
git worktree remove ~/.kiro/kiro-commander/worktrees/<name>
git branch -d <branch>
# or only the pack's merged worktrees (what the gate runs; dry run first):
python3 ~/.kiro/skills/kiro-commander/hooks/cleanup-wt.py --managed-only
python3 ~/.kiro/skills/kiro-commander/hooks/cleanup-wt.py --managed-only --apply
```

---

## Configuration

Configs are written by `onboard` into the registry under
`~/.kiro/kiro-commander/configs/<name>.json` (never inside the pack), and are
editable by hand. Tokens are **never** stored here. `provider` selects the backend
and decides which keys apply.

**Keys for every provider**

| Key | Meaning |
|---|---|
| `provider` | `"github"` (default) or `"monday"` |
| `labels` | the eight status labels (Backlog / In Progress / In Review / Security / QA / Human Review / Done / Blocked) |
| `require_spec` | `true` (default) = only tickets carrying a spec are buildable; others in the queue column are skipped |
| `approval_reply` | the word that unblocks the one human gate (`approved`) |
| `base_branch` | branch to cut feature branches from (`dev`) |
| `repos` | local paths of the repos the lanes build in |
| `merge_policy` | `auto_max_lines` + `human_keywords` that force a human gate |
| `verify_commands` | per-repo build/test command the merge gate runs in the PR worktree. **Onboard fills these in for you** by scanning every repo in the workspace (see below). A repo with none never auto-merges (the gate hands it to you). Keys are `owner/name`. |

**GitHub Issues keys**

| Key | Meaning |
|---|---|
| `repo` | `owner/name` the issues live in |
| `spec_marker` | optional marker in the issue body; the spec is the text after it (default: whole body) |

**Monday.com keys**

| Key | Meaning |
|---|---|
| `board_id` | numeric board id |
| `columns.status` / `columns.spec` | Status + Task Spec column ids (auto-detected by onboard) |
| `spec_source` | `"column"` (default) reads the spec from `columns.spec`; `"updates"` reads the newest update starting with `spec_marker` |
| `spec_marker` | marker for `spec_source:"updates"` (default `spec:`) |
| `include_subitems` | `true` to also drain spec'd **subtasks**, not just top-level items (default off) |
| `subitems.board_id` / `subitems.columns` | the subitem board's own id + its status/spec column ids (they differ from the parent board's) |

### QA's browser tests are mostly shared
The QA lane's Playwright steps (Strapi login, domain, throwaway page, publish, polling, screenshots) live in
`playbooks/multi-tenant-component-create/e2e/kc-helpers.ts` and are copied once into each frontend repo. A new
component's spec only adds its field names and assertions, which is what keeps QA short.

### Verify commands are detected for you

`onboard` scans each git repo in the workspace (the root and its direct children with a
GitHub `origin`) and writes a verify command per repo into the board config:

| Repo looks like | Verify command |
|---|---|
| Node / TypeScript | typecheck (`typecheck` script, else `tsc --noEmit`) · `CI=1 … test` · `… build` |
| Strapi app | regenerate types and require no diff (the admin build is skipped: minutes, GBs of RAM) |
| Go | `make schema` if present · gofmt on the files the PR changed · `go vet` · `go build` · `go test` |
| Python | `pytest` |

Two things keep the commands honest. For Go, onboard probes the base branch once in a
throwaway worktree, and any package already failing vet or tests there is excluded by
name (the reason is printed), so old debt can't block every merge. Lint and dependency
installs are left out on purpose: lint is style, and installs need registry tokens (the
Build lane has already installed deps in the worktree).

Commands you edit by hand are never overwritten. To re-scan after adding a repo:

```bash
python3 ~/.kiro/skills/kiro-commander/scripts/onboard.py --detect-verify           # preview
python3 ~/.kiro/skills/kiro-commander/scripts/onboard.py --detect-verify --write   # add missing ones
```

**Secrets:** GitHub uses `gh auth`; Monday reads `MONDAY_API_TOKEN` from the env.
Neither is written to disk by this pack.

### How a ticket is selected for work

`list-ready` returns a ticket only when **both** are true:
1. its status is the `queue` state (`status:backlog` on GitHub, the `Backlog`
   Status label on Monday), and
2. it carries a non-empty **spec** (unless `require_spec:false`).

So your backlog can safely hold admin/non-dev items — notes, chores, goals — and
they are **never** picked up, because they have no spec. Only a ticket you
deliberately write a spec on drains.

Where the spec lives depends on the provider:
- **GitHub:** the issue **body** (or the text after `spec_marker`, if set).
- **Monday:** the Task Spec **column** (or the newest update when
  `spec_source:"updates"`). With `include_subitems:true`, spec'd **subtasks** are
  surfaced as tickets too, each carrying its own board id so status moves land on
  the subitem board.

A spec line looks like this (the `multi-tenant-component-create` playbook's format — a generic ticket can
be a plain sentence):

```
playbook: multi-tenant-component-create | tenant: tenant1 | component: Hero | source: <storybook url or folder>
```

---

## Troubleshooting

**Any provider**

| Symptom | Cause / fix |
|---|---|
| `/kiro-commander` does nothing | Not installed into the skills dir yet. Run `install.sh`, or just drive it in plain English. |
| `/kc` isn't recognised in chat | Start a new `kc` session after installing. If it still isn't, run `kc doctor`: it reports whether the `kc` skill is installed, and `kc update` (or `./install.sh`) reinstalls it. A different skill already named `kc` is never overwritten. |
| Anything seems wrong | Run `kc doctor`. It checks the install, the agents and your workspace and prints the fix for each problem. |
| `kc: command not found` | Open a new terminal after `./install.sh` (the shortcut is added to your shell's rc file, and a terminal that was already open hasn't read it). If you answered `n` to the prompt, run `./install.sh` again and press Enter. `kc update` never touches your shell config. The long form always works: `kiro-cli chat --v3 --agent kiro-commander`. |
| `kc doctor` starts the agent instead of checking | Your `kc` is the old one-line version. Run `./install.sh` once from your clone; it upgrades the line in your shell rc. |
| `kc update` says there is nothing to pull from | The pack isn't a git checkout. Re-clone the repo and run `./install.sh`. |
| The agent fails with "Mode … not found" | You started it on the v2 engine. Use `kc`, or add `--v3`. |
| Preflight shows ❌ for a secret | Run `kc env` in your terminal, then start `kc` again. |
| You replied `approved` and nothing happened | It must be a comment on the ticket's issue, with the word `approved` alone on its own line (not "approved, thanks"). The agent waits up to 30 minutes after posting the plan; after that, say `continue` in chat. |
| The live page didn't open | It opens on macOS after the first ticket is dispatched. Open `~/.kiro/kiro-commander/dashboard/index.html` yourself. |
| QA says a port is in use | A previous stack is still up: `bash ~/.kiro/skills/kiro-commander/scripts/stack.sh down --name <issue number>`. |
| `/kiro-commander add` rejects a URL | It expects a story id like `tenants-tenant-one-components-<name>--<story>`. Pass the component name with `--tenant tenant1` instead. |
| `list-ready` returns `[]` but you have Backlog tickets | Usually **no spec**: a Backlog ticket with an empty spec is intentionally skipped (`require_spec`). Add a spec (GitHub: the issue body; Monday: the Task Spec column). Also confirm the status label matches the config exactly. |

**GitHub Issues**

| Symptom | Cause / fix |
|---|---|
| `gh CLI not found` / `gh auth` errors | Install the GitHub CLI and run `gh auth login`. Check with `gh auth status`. |
| Ticket never moves / `could not add label` | The `status:*` labels are missing. Re-run `/kiro-commander onboard` (it creates all eight — backlog, in-progress, qa, in-review, human-review, done, blocked), or make them with `gh label create status:<state> --repo owner/name`. |
| `could not infer repo` on onboard | You're not in the repo directory. Pass `--repo owner/name` explicitly. |
| Issue in Backlog but not picked up | Its body is empty, or it's missing the `status:backlog` label. The body **is** the spec. |

**Monday.com**

| Symptom | Cause / fix |
|---|---|
| `set MONDAY_API_TOKEN first` | The agent's shell can't see the token. A terminal `export` only lives in that terminal — the agent runs in a separate subprocess. Export the token in the same terminal session you launched kiro-cli from so its shells inherit it. |
| `multiple boards — pass --board` | Run the interactive wizard (`python3 scripts/onboard.py`) and search by name, or pass `--board "<name or id>"`. The wizard pages through **all** boards and hides `Subitems of …` sub-boards. |
| Target board not in the list | It was past the old 50-board cap (fixed — onboard now pages through everything) or your token's user isn't a member of that board. |
| `GraphQL error: Variable "$col" … expecting type "ID!"` | Monday API version type mismatch (fixed — `column_id` is `ID!` in 2024-10). If a different variable throws this, flip its type in the offending query. |
| Spec on a **subtask** not picked up | Set `include_subitems:true` and fill `subitems.board_id` + `subitems.columns` (the subitem board has its own column ids). |
| Spec typed in the wrong column | A board can have two text columns that look identical. Confirm the spec is in the column whose id is `columns.spec`; the wizard reports the column by its **title**. |

> **Note on Monday `list-ready` performance:** on Monday the status filter runs
> **client-side** (fetch items, compare the Status text) because Monday's
> server-side `items_page` rule filter is unreliable across API versions. On a
> large board this means several paged API calls per `list-ready` — fine for
> hundreds of items, worth revisiting at thousands. GitHub Issues filters
> server-side via `gh issue list --label`, so it doesn't have this cost.

---

## License
[MIT](LICENSE). Ported from [super-board](https://github.com/EricTechPro/super-board) (MIT © Eric Tech). Third-party notices for
bundled material are in `skills/cmdr-visual/THIRD_PARTY_NOTICES.md` and `references/self-review/`.
