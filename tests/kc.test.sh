#!/usr/bin/env bash
# Offline test of `kc` (scripts/kc.sh) and `kc update` (scripts/update.sh), against a local bare origin.
set -euo pipefail
PACK="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
fail() { echo "FAIL: $1"; exit 1; }
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t
export KIRO_AGENTS_DIR="$T/agents" KC_RC="$T/rc" KC_ADD_SHORTCUT=no

# ---- kc.sh dispatch: plain args reach the agent, doctor/update do not -----------------------------
mkdir "$T/bin"
printf '#!/bin/sh\necho "kiro-cli $*" > "%s/called"\n' "$T" > "$T/bin/kiro-cli"; chmod +x "$T/bin/kiro-cli"
PATH="$T/bin:$PATH" bash "$PACK/scripts/kc.sh"
[ "$(cat "$T/called")" = "kiro-cli chat --v3 --agent kiro-commander" ] || fail "kc must start the agent on v3"
PATH="$T/bin:$PATH" bash "$PACK/scripts/kc.sh" "run status please"
[ "$(cat "$T/called")" = "kiro-cli chat --v3 --agent kiro-commander run status please" ] || fail "kc must pass a prompt through"
for args in "onboard" "add http://localhost:6006/?path=/story/x--default --tenant tenant1" "run --low" "status" "stop"; do
  # shellcheck disable=SC2086
  PATH="$T/bin:$PATH" bash "$PACK/scripts/kc.sh" $args
  [ "$(cat "$T/called")" = "kiro-cli chat --v3 --agent kiro-commander /kiro-commander $args" ] || fail "kc $args must start the agent on /kiro-commander $args"
done
# review and rereview are the pr-review playbook: their own agent, no board
for verb in review rereview; do
  PATH="$T/bin:$PATH" bash "$PACK/scripts/kc.sh" $verb https://github.com/acme/web/pull/7
  [ "$(cat "$T/called")" = "kiro-cli chat --v3 --agent kc-review kc review https://github.com/acme/web/pull/7" ] || fail "kc $verb must start the kc-review agent"
done
PATH="$T/bin:$PATH" bash "$PACK/scripts/kc.sh" "run the status check"
[ "$(cat "$T/called")" = "kiro-cli chat --v3 --agent kiro-commander run the status check" ] || fail "a sentence starting with a verb word must stay a plain prompt"
# typos of a command stop with a hint instead of opening a chat; real messages still go through
rm -f "$T/called"
for pair in "doctore:doctor" "stauts:status" "dcotor:doctor" "updat:update" "onbaord:onboard" "reveiw:review"; do
  typo="${pair%%:*}"; want="${pair##*:}"
  msg="$(PATH="$T/bin:$PATH" bash "$PACK/scripts/kc.sh" "$typo" 2>&1)" && fail "kc $typo must not succeed"
  echo "$msg" | grep -q "Did you mean: kc $want" || fail "kc $typo should suggest kc $want, got: $msg"
  [ ! -e "$T/called" ] || fail "kc $typo must not start the agent"
done
for word in hello hi "fix the build" "doctore please"; do
  PATH="$T/bin:$PATH" bash "$PACK/scripts/kc.sh" $word >/dev/null 2>&1 || fail "'$word' is a message and must reach the agent"
  [ -e "$T/called" ] || fail "'$word' must start the agent"; rm -f "$T/called"
done
rm -f "$T/called"
KC_PACK="$T/nowhere" bash "$PACK/scripts/kc.sh" update >/dev/null 2>&1 && fail "kc update must not run without a git checkout"
[ ! -e "$T/called" ] || fail "kc update must not start the agent"

mkdir -p "$T/fakepack/scripts"; echo 'print("DOCTOR RAN")' > "$T/fakepack/scripts/doctor.py"
[ "$(KC_PACK="$T/fakepack" bash "$PACK/scripts/kc.sh" doctor)" = "DOCTOR RAN" ] || fail "kc doctor must run doctor.py"
mkdir -p "$T/plain/scripts"; cp "$PACK/scripts/update.sh" "$T/plain/scripts/"
msg="$(KC_PACK="$T/plain" bash "$T/plain/scripts/update.sh" 2>&1 || true)"
echo "$msg" | grep -q "not a git checkout" || fail "update must explain a non-git pack"

# ---- secrets saved by `kc env` must NOT reach the agent's environment ------------------------------
mkdir -p "$T/reg"
printf '# comment\nKCT_A=alpha\nKCT_B=$(touch PWNED)\nKCT_EXISTING=fromfile\nlower=x\nKCT_OTHER=unrelated\n' > "$T/reg/secrets.env"
printf '#!/bin/sh\nenv | grep "^KCT_" | sort > "%s/seen"\n' "$T" > "$T/bin/kiro-cli"; chmod +x "$T/bin/kiro-cli"
(cd "$T" && KIRO_COMMANDER_HOME="$T/reg" KCT_EXISTING=fromterminal KCT_NOT_SAVED=keep PATH="$T/bin:$PATH" bash "$PACK/scripts/kc.sh")
! grep -q "^KCT_A=" "$T/seen" || fail "a saved secret must not be in the agent's environment"
! grep -q "^KCT_EXISTING=" "$T/seen" || fail "a saved name exported in the terminal must be dropped before the agent starts"
grep -qx "KCT_NOT_SAVED=keep" "$T/seen" || fail "unrelated variables must be left alone"
[ ! -e "$T/PWNED" ] || fail "secrets file must never be evaluated as shell"
printf '#!/bin/sh\necho "kiro-cli $*" > "%s/called"\n' "$T" > "$T/bin/kiro-cli"; chmod +x "$T/bin/kiro-cli"
mkdir -p "$T/envpack/scripts"; echo 'print("ENV RAN")' > "$T/envpack/scripts/env.py"
[ "$(KC_PACK="$T/envpack" bash "$PACK/scripts/kc.sh" env)" = "ENV RAN" ] || fail "kc env must run env.py"
msg="$(PATH="$T/bin:$PATH" bash "$PACK/scripts/kc.sh" envv 2>&1 || true)"
echo "$msg" | grep -q "Did you mean: kc env" || fail "envv should suggest kc env"

# ---- kc update ------------------------------------------------------------------------------------
git init -q --bare -b main "$T/origin.git"
git clone -q "$T/origin.git" "$T/work" 2>/dev/null
mkdir -p "$T/work/scripts" "$T/work/agents" "$T/work/references"
cp "$PACK/install.sh" "$T/work/install.sh"; cp "$PACK/scripts/update.sh" "$PACK/scripts/kc.sh" "$T/work/scripts/"
mkdir -p "$T/work/alias/kc"; cp "$PACK/alias/kc/SKILL.md" "$T/work/alias/kc/"
echo '{"name":"cmdr-qa","v":1}' > "$T/work/agents/cmdr-qa.json"; echo "# pack" > "$T/work/SKILL.md"
git -C "$T/work" add -A; git -C "$T/work" commit -q -m "v1"; git -C "$T/work" push -q origin main 2>/dev/null
mkdir "$T/skills"; git clone -q "$T/origin.git" "$T/skills/kiro-commander" 2>/dev/null
U="bash $T/skills/kiro-commander/scripts/update.sh"
export KC_PACK="$T/skills/kiro-commander"

out="$($U)"; echo "$out" | grep -q "already up to date" || fail "no-op update should say so"
[ -f "$T/agents/cmdr-qa.json" ] || fail "update must still repair a missing agent"
[ -f "$T/skills/kc/SKILL.md" ] || fail "update must install the /kc alias"

echo '{"name":"cmdr-qa","v":2}' > "$T/work/agents/cmdr-qa.json"
git -C "$T/work" commit -q -am "v2: change agent"; git -C "$T/work" push -q origin main 2>/dev/null
out="$($U)"
echo "$out" | grep -q "v2: change agent" || fail "update must list what changed"
grep -q '"v":2' "$T/agents/cmdr-qa.json" || fail "update must install the new agent"
grep -q '"v":2' "$T/skills/kiro-commander/agents/cmdr-qa.json" || fail "update must pull the files"

echo "local edit" >> "$T/skills/kiro-commander/SKILL.md"
echo "v3" > "$T/work/NEW"; git -C "$T/work" add NEW; git -C "$T/work" commit -q -m v3; git -C "$T/work" push -q origin main 2>/dev/null
if $U >/dev/null 2>&1; then fail "update must refuse over local changes"; fi
[ ! -e "$T/skills/kiro-commander/NEW" ] || fail "refused update must not pull"
git -C "$T/skills/kiro-commander" checkout -q -- SKILL.md

git -C "$T/skills/kiro-commander" -c commit.gpgsign=false commit -q --allow-empty -m "local only"
if $U >/dev/null 2>&1; then fail "update must refuse a diverged history"; fi
[ ! -e "$T/skills/kiro-commander/NEW" ] || fail "diverged update must not merge"
echo PASS
