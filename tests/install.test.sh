#!/usr/bin/env bash
# install.sh must never destroy the pack when run from the installed copy (SRC == DEST).
set -euo pipefail
PACK="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
export KIRO_AGENTS_DIR="$T/agents"
export KC_RC="$T/rc" KC_ADD_SHORTCUT=no   # never touch the real shell rc, never prompt
# 1. fresh install from a source copy
cp -R "$PACK" "$T/src"; rm -rf "$T/src/tests/__pycache__"
bash "$T/src/install.sh" "$T/skills" >/dev/null
[[ -f "$T/skills/kiro-commander/SKILL.md" ]] || { echo "FAIL: fresh install"; exit 1; }
# 2. re-run from the installed copy: pack must survive, no .bak created
bash "$T/skills/kiro-commander/install.sh" "$T/skills" >"$T/out"
[[ -f "$T/skills/kiro-commander/SKILL.md" ]] || { echo "FAIL: self-install destroyed pack"; exit 1; }
if compgen -G "$T/skills/kiro-commander.bak.*" >/dev/null; then echo "FAIL: self-install made a backup"; exit 1; fi
grep -q "skipping copy" "$T/out" || { echo "FAIL: guard message missing"; exit 1; }
# 3. reinstall from source still backs up the old copy
bash "$T/src/install.sh" "$T/skills" >/dev/null
compgen -G "$T/skills/kiro-commander.bak.*" >/dev/null || { echo "FAIL: reinstall lost backup"; exit 1; }
# 4. the optional `kc` shortcut: asks, never edits an rc without a yes, and is idempotent
unset KC_ADD_SHORTCUT
bash "$T/src/install.sh" "$T/skills" </dev/null >/dev/null
[[ ! -e "$KC_RC" ]] || { echo "FAIL: edited rc without a yes"; exit 1; }
KC_ADD_SHORTCUT=no bash "$T/src/install.sh" "$T/skills" >/dev/null
[[ ! -e "$KC_RC" ]] || { echo "FAIL: edited rc after no"; exit 1; }
KC_ADD_SHORTCUT=yes bash "$T/src/install.sh" "$T/skills" >/dev/null
KC_ADD_SHORTCUT=yes bash "$T/src/install.sh" "$T/skills" >/dev/null
[[ "$(grep -c '^kc()' "$KC_RC")" = 1 ]] || { echo "FAIL: shortcut missing or duplicated"; exit 1; }
bash -c "source '$KC_RC'; type kc" >/dev/null || { echo "FAIL: rc does not define kc"; exit 1; }
echo PASS
