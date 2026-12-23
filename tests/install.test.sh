#!/usr/bin/env bash
# install.sh must never destroy the pack when run from the installed copy (SRC == DEST).
set -euo pipefail
PACK="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
export KIRO_AGENTS_DIR="$T/agents"
export KC_RC="$T/rc" KC_ADD_SHORTCUT=no SHELL=/bin/bash  # never touch the real shell rc, never prompt; the zsh case is tested below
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
# 4. the `kc` shortcut: added by default (so every developer has it), opt-out with `no`, and idempotent
KC_ADD_SHORTCUT=no bash "$T/src/install.sh" "$T/skills" >/dev/null
[[ ! -e "$KC_RC" ]] || { echo "FAIL: edited rc after no"; exit 1; }
unset KC_ADD_SHORTCUT
bash "$T/src/install.sh" "$T/skills" </dev/null >"$T/out4"
grep -q '^kc()' "$KC_RC" || { echo "FAIL: no answer and no terminal must add the shortcut"; exit 1; }
grep -q "delete the kiro-commander shortcut lines" "$T/out4" || { echo "FAIL: no word on how to undo it"; exit 1; }
bash "$T/src/install.sh" "$T/skills" </dev/null >/dev/null
KC_ADD_SHORTCUT=yes bash "$T/src/install.sh" "$T/skills" >/dev/null
[[ "$(grep -c '^kc()' "$KC_RC")" = 1 ]] || { echo "FAIL: shortcut missing or duplicated"; exit 1; }
bash -c "source '$KC_RC'; type kc" >/dev/null || { echo "FAIL: rc does not define kc"; exit 1; }
# an interactive answer: Enter means yes, n means no (a pty makes stdin a terminal)
rm -f "$KC_RC"
if command -v python3 >/dev/null; then
  ask() { python3 - "$1" <<'PY'
import os, pty, sys
ans = sys.argv[1].encode()
pid, fd = pty.fork()
if pid == 0:
    os.execvp("bash", ["bash", os.environ["KC_SRC_INSTALL"], os.environ["KC_SKILLS"]])
os.write(fd, ans)
try:
    while os.read(fd, 4096):
        pass
except OSError:
    pass
os.waitpid(pid, 0)
PY
  }
  export KC_SRC_INSTALL="$T/src/install.sh" KC_SKILLS="$T/skills"
  ask "n
"; [[ ! -e "$KC_RC" ]] || { echo "FAIL: 'n' at the prompt still added the shortcut"; exit 1; }
  ask "
"; grep -q '^kc()' "$KC_RC" || { echo "FAIL: Enter at the prompt (the default) did not add the shortcut"; exit 1; }
fi
# which rc file: bash with only ~/.bash_profile uses it; fish is told how, and nothing is written
H="$T/home"; mkdir -p "$H"; touch "$H/.bash_profile"
( unset KC_RC; export HOME="$H" SHELL=/bin/bash KC_ADD_SHORTCUT=yes; bash "$T/src/install.sh" "$T/skills" >/dev/null )
grep -q '^kc()' "$H/.bash_profile" || { echo "FAIL: bash user with only .bash_profile did not get the shortcut there"; exit 1; }
[[ ! -e "$H/.bashrc" ]] || { echo "FAIL: created .bashrc when .bash_profile exists"; exit 1; }
H2="$T/home2"; mkdir -p "$H2"
( unset KC_RC; export HOME="$H2" SHELL=/usr/bin/fish KC_ADD_SHORTCUT=yes; bash "$T/src/install.sh" "$T/skills" >"$T/out_fish" )
grep -q "fish needs its own syntax" "$T/out_fish" && [[ -z "$(ls -A "$H2")" ]] || { echo "FAIL: fish should be told how and nothing written"; exit 1; }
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
# zsh: kc takes a URL with ? unquoted (alias kc='noglob kc'), survives ~/.zshrc being sourced twice, upgrades an old kc() line
if command -v zsh >/dev/null; then
  Z="$T/zsh"; mkdir -p "$Z"
  printf 'export KEEP=1\n# kiro-commander shortcut (added by install.sh)\nkc() { bash "%s/skills/kiro-commander/scripts/kc.sh" "$@"; }\n' "$T" > "$Z/.zshrc"
  ( export KC_RC="$Z/.zshrc" SHELL=/bin/zsh KC_ADD_SHORTCUT=no; bash "$T/src/install.sh" "$T/skills" >/dev/null )
  grep -q "^alias kc='noglob kc'" "$Z/.zshrc" && grep -q '^function kc {' "$Z/.zshrc" && ! grep -q '^kc() {' "$Z/.zshrc" || { echo "FAIL: zsh rc not upgraded to noglob"; exit 1; }
  grep -q '^export KEEP=1$' "$Z/.zshrc" || { echo "FAIL: zsh upgrade dropped other lines"; exit 1; }
  ( export KC_RC="$Z/.zshrc" SHELL=/bin/zsh KC_ADD_SHORTCUT=no; bash "$T/src/install.sh" "$T/skills" >/dev/null )
  [[ "$(grep -c noglob "$Z/.zshrc")" = 1 ]] || { echo "FAIL: noglob alias duplicated"; exit 1; }
  cp "$T/skills/kiro-commander/scripts/kc.sh" "$T/kc.sh.real"; printf '#!/usr/bin/env bash\necho "KC ARGS: $*"\n' > "$T/skills/kiro-commander/scripts/kc.sh"
  out="$(ZDOTDIR="$Z" zsh -i -c 'source $ZDOTDIR/.zshrc; kc add https://sb.example.com/?path=/docs/x--docs' 2>&1)"
  cp "$T/kc.sh.real" "$T/skills/kiro-commander/scripts/kc.sh"
  echo "$out" | grep -q "KC ARGS: add https://sb.example.com/?path=/docs/x--docs" || { echo "FAIL: zsh still globs the url: $out"; exit 1; }
  printf '' > "$T/opted-out.zshrc"
  ( export KC_RC="$T/opted-out.zshrc" SHELL=/bin/zsh KC_ADD_SHORTCUT=no; bash "$T/src/install.sh" "$T/skills" >/dev/null )
  [[ ! -s "$T/opted-out.zshrc" ]] || { echo "FAIL: noglob added for someone who opted out of kc"; exit 1; }
fi
echo PASS
