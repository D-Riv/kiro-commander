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
# 5. an rc written by an earlier install (old one-line kc) is upgraded in place, once, without losing other lines
printf '%s\n' 'export KEEP=1' '# kiro-commander shortcut (added by install.sh)' 'kc() { kiro-cli chat --v3 --agent kiro-commander "$@"; }' 'export ALSO_KEEP=1' > "$KC_RC"
KC_ADD_SHORTCUT=no bash "$T/src/install.sh" "$T/skills" >/dev/null
grep -q 'scripts/kc.sh' "$KC_RC" || { echo "FAIL: old kc not upgraded"; exit 1; }
! grep -q 'kiro-cli chat --v3' "$KC_RC" || { echo "FAIL: old kc line left behind"; exit 1; }
grep -q '^export KEEP=1$' "$KC_RC" && grep -q '^export ALSO_KEEP=1$' "$KC_RC" || { echo "FAIL: upgrade dropped other rc lines"; exit 1; }
[[ "$(grep -c '^kc()' "$KC_RC")" = 1 ]] || { echo "FAIL: upgrade duplicated kc"; exit 1; }
# 6. the /kc chat alias: installed beside the pack, refreshed on reinstall, and never over someone else's skill
A="$T/skills/kc/SKILL.md"
grep -q '^name: kc$' "$A" && grep -q "kc-alias:" "$A" || { echo "FAIL: /kc alias not installed"; exit 1; }
echo "stale" >> "$A"; bash "$T/src/install.sh" "$T/skills" >/dev/null
! grep -q stale "$A" || { echo "FAIL: reinstall did not refresh the alias"; exit 1; }
bash "$T/skills/kiro-commander/install.sh" "$T/skills" >/dev/null   # self-install path keeps it too
[[ -f "$A" ]] || { echo "FAIL: self-install lost the alias"; exit 1; }
printf -- '---\nname: kc\ndescription: my own skill\n---\n' > "$A"
bash "$T/src/install.sh" "$T/skills" > "$T/out6"
grep -q "my own skill" "$A" || { echo "FAIL: overwrote a foreign kc skill"; exit 1; }
grep -q "different skill" "$T/out6" || { echo "FAIL: no warning for a foreign kc skill"; exit 1; }
echo PASS
