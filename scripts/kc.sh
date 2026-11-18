#!/usr/bin/env bash
# kc.sh — what the `kc` shell shortcut runs.
#   kc                 start the kiro-commander agent (kiro-cli chat --v3 --agent kiro-commander)
#   kc onboard | add <url> | run [flags] | status | stop
#                      start the agent already running that verb (same as typing /kiro-commander <verb> in chat)
#   kc doctor          check the install and the workspace; says how to fix what is wrong
#   kc update          pull the latest pack from its git remote and reinstall (agents included)
# Anything else is passed to the agent as-is, so `kc "status"` still works.
set -euo pipefail
PACK="${KC_PACK:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
case "${1:-}" in
  doctor) shift; exec python3 "$PACK/scripts/doctor.py" "$@" ;;
  update) shift; exec bash "$PACK/scripts/update.sh" "$@" ;;
  onboard|add|run|status|stop) exec kiro-cli chat --v3 --agent kiro-commander "/kiro-commander $*" ;;
  *) exec kiro-cli chat --v3 --agent kiro-commander "$@" ;;
esac
