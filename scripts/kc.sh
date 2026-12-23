#!/usr/bin/env bash
# kc.sh — what the `kc` shell shortcut runs.
#   kc                 start the kiro-commander agent (kiro-cli chat --v3 --agent kiro-commander)
#   kc onboard | add <url> | review <pr url> | rereview <pr url> | run [flags] | status | stop
#                      start the agent already running that verb (same as typing /kiro-commander <verb> in chat)
#   kc models          which AI model each agent uses (with its credit cost), and change it: kc models set qa claude-haiku-4.5
#   kc commands        every kc command with a one-line explanation, and a menu to run one (also: kc help)
#   kc apply review <pr url>  apply the feedback reviewers left on a PR YOU wrote: shows a plan you approve, commits to the PR's branch, pushes without force, drafts replies you approve (own agent, no board; never merges)
#   kc qa [status|run|build] [n]  QA for a Strapi plugin from a suite committed in its repo: status says when it is stale, run replays it on an isolated Strapi with no AI, build has the agent create or refresh it
#   kc audit [n|1,3,5-7|all|bulk]       list the repos (and Strapi plugins) of this workspace, pick one, and run a deep security audit that fixes on its own branch and opens draft PRs (a separate agent, no board; never merges)
#   kc watch [pr url]  tell me when the author pushes to a PR I reviewed (polls GitHub; no agent; Ctrl-C to stop)
#   kc env             set the secrets your repos need (hidden prompt, saved privately, never in the agent's environment)
#   kc doctor          check the install and the workspace; says how to fix what is wrong
#   kc update          pull the latest pack from its git remote and reinstall (agents included)
# Anything else is passed to the agent as-is, so `kc "status"` still works.
set -euo pipefail
PACK="${KC_PACK:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
# Secrets saved by `kc env` are deliberately NOT put in the agent's environment: lanes install packages through
# scripts/npm_secure.py, which reads the file itself and scrubs npm's output. So `echo $NAME` in a lane prints nothing.
# If one of those names is also exported in your terminal, drop it here so the agent can't see it either.
SECRETS="${KIRO_COMMANDER_HOME:-$HOME/.kiro/kiro-commander}/secrets.env"
if [ -f "$SECRETS" ]; then
  while IFS= read -r line || [ -n "$line" ]; do
    if [[ "$line" =~ ^([A-Z][A-Z0-9_]*)=(.+)$ ]]; then unset "${BASH_REMATCH[1]}"; fi
  done < "$SECRETS"
fi
case "${1:-}" in
  models) shift; exec python3 "$PACK/scripts/models.py" "$@" ;;
  commands|help|--help|-h) shift; exec python3 "$PACK/scripts/commands.py" "$@" ;;
  env) shift; exec python3 "$PACK/scripts/env.py" "$@" ;;
  doctor) shift; exec python3 "$PACK/scripts/doctor.py" "$@" ;;
  apply) shift
    # kc apply review <pr url>: apply the feedback left on a PR you wrote (its own agent, no board)
    if [ "${1:-}" = "review" ]; then shift; exec python3 "$PACK/scripts/apply_review.py" "$@"; fi
    echo "kc: usage: kc apply review <pr url>" >&2; exit 2 ;;
  qa) shift; exec python3 "$PACK/scripts/qa.py" "$@" ;;
  audit) shift; exec python3 "$PACK/scripts/audit.py" "$@" ;;
  watch) shift; exec python3 "$PACK/scripts/pr_watch.py" "$@" ;;
  update) shift; exec bash "$PACK/scripts/update.sh" "$@" ;;
  review|rereview) shift; exec kiro-cli chat --v3 --agent kc-review "kc review $*" ;;  # the pr-review playbook; same flow for both: it finds the earlier rounds itself
  onboard|add|run|status|stop) exec kiro-cli chat --v3 --agent kiro-commander "/kiro-commander $*" ;;
  *)
    # A lone word that is nearly a command ("doctore", "stauts") is a typo, not a message: say so instead of opening a chat.
    if [ "$#" -eq 1 ] && [[ "$1" =~ ^[A-Za-z][A-Za-z-]*$ ]] && command -v python3 >/dev/null 2>&1; then
      # the command words come from scripts/commands.py, the one list of kc commands
      guess="$(python3 -c 'import difflib,subprocess,sys; w=subprocess.run([sys.executable, sys.argv[2], "--names"], capture_output=True, text=True).stdout.split(); m=difflib.get_close_matches(sys.argv[1].lower(), w, n=1, cutoff=0.75); print(m[0] if m else "")' "$1" "$PACK/scripts/commands.py")"
      if [ -n "$guess" ] && [ "$guess" != "$1" ]; then
        echo "kc: '$1' is not a command. Did you mean: kc $guess ?  (kc commands lists them all)" >&2
        echo "    (to send '$1' to the agent as a message, start kc and type it there)" >&2
        exit 2
      fi
    fi
    exec kiro-cli chat --v3 --agent kiro-commander "$@" ;;
esac
