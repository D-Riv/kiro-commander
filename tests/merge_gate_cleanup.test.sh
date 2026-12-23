#!/usr/bin/env bash
# Offline test of merge_gate.sh: it reads policy + verify_commands from the REGISTRY
# config (never the pack stub), refuses to merge unverified, and after a merge lands it
# removes the pack's merged lane worktrees (and their branches) and NOTHING else.
# Throwaway git repos, a throwaway registry and a stub `gh`; no network, no real repo
# or registry touched. Run it with the system bash on purpose (macOS 3.2).
#   bash tests/merge_gate_cleanup.test.sh
set -uo pipefail

PACK="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
T="$(mktemp -d)"; [ -n "${KC_TEST_KEEP:-}" ] && echo "keeping $T" || trap 'rm -rf "$T"' EXIT
# refuses outright when no person is at a terminal (an agent's shell): checked before anything else
OUT0="$(bash "$PACK/scripts/merge_gate.sh" --pr 7 --expect-head abc </dev/null 2>&1)" && { echo "FAIL: merged without a person"; exit 1; } || true
echo "$OUT0" | grep -q "merging is for a person" || { echo "FAIL: no refusal message: $OUT0"; exit 1; }
KC_MERGE_GATE_TEST=/nonexistent bash "$PACK/scripts/merge_gate.sh" --pr 7 --expect-head abc </dev/null >/dev/null 2>&1 && { echo "FAIL: a made-up test folder unlocked it"; exit 1; } || true
export KC_MERGE_GATE_TEST="$T"   # the rest of this test drives the merge logic without a terminal
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t
export KIRO_COMMANDER_WORKTREE_ROOT="$T/wtroot"
export GH_STATE="$T/gh"; mkdir -p "$GH_STATE" "$T/bin"
fails=0
ok()   { echo "  ok   $1"; }
bad()  { echo "  FAIL $1"; fails=$((fails + 1)); }
has()  { [ -e "$1" ]; }
gone() { [ ! -e "$1" ]; }
branch_exists() { git -C "$T/repo" show-ref --verify --quiet "refs/heads/$1"; }
check() { local d="$1"; shift; if "$@"; then ok "$d"; else bad "$d"; fi; }

# ---- stub gh (only what merge_gate.sh and cleanup-wt.py call) ----------------
cat > "$T/bin/gh" <<'GH'
#!/usr/bin/env bash
a="$*"
case "$a" in
  "pr view "*"--json headRefOid"*)        cat "$GH_STATE/head" ;;
  "pr view "*"--json additions,deletions"*) echo 10 ;;
  "pr view "*"--json state"*)             cat "$GH_STATE/state" ;;
  "pr diff "*)                            printf 'diff --git a/x b/x\n+hello\n' ;;
  "repo view "*)                          echo acme/repo ;;
  "pr merge "*)                           [ -n "${GH_NOFLIP:-}" ] || echo MERGED > "$GH_STATE/state" ;;
  "pr list --state open"*)                cat "$GH_STATE/open.json" ;;
  "pr list --state merged"*)              cat "$GH_STATE/merged.json" ;;
  *) echo "stub gh: unhandled: $a" >&2; exit 1 ;;
esac
GH
chmod +x "$T/bin/gh"; export PATH="$T/bin:$PATH"

# ---- repos: a bare origin, a main checkout, and a mix of worktrees -----------
git init -q --bare "$T/origin.git"
git clone -q "$T/origin.git" "$T/repo" 2>/dev/null
cd "$T/repo" || exit 1
git checkout -q -b dev; echo base > f; git add f; git commit -q -m base
git push -q origin dev; git push -q origin dev:main
git config "url.$T/origin.git.insteadOf" "git@github.com:acme/repo.git"
git remote set-url origin git@github.com:acme/repo.git
git fetch -q origin 2>/dev/null

mkwt() { # mkwt <dir> <branch> : worktree off dev, one commit, pushed
  git -C "$T/repo" worktree add -q -b "$2" "$1" dev
  echo "$2" > "$1/$2.txt"; git -C "$1" add -A; git -C "$1" commit -q -m "work $2"
  git -C "$1" push -q origin "$2" 2>/dev/null
}
squash() { git -C "$T/repo" merge -q --squash "$1" >/dev/null 2>&1; git -C "$T/repo" commit -q -m "squash $1"; }

mkwt "$T/wtroot/card1" feature-x-1-dr      # merged        -> REMOVED
mkwt "$T/wtroot/card4" feature-x-4-dr      # merged        -> REMOVED
mkwt "$T/wtroot/card2" feature-open-dr     # open PR       -> kept
mkwt "$T/wtroot/card3" feature-dirty-dr    # merged, dirty -> kept
echo junk > "$T/wtroot/card3/untracked.txt"
mkwt "$T/other-wt" other-dr                # merged, but NOT under the root -> untouched
git -C "$T/repo" branch old-merged-dr dev  # merged local branch, no worktree -> untouched
for b in feature-x-1-dr feature-x-4-dr feature-dirty-dr other-dr; do squash "$b"; done
git -C "$T/repo" push -q origin dev 2>/dev/null

tip() { git -C "$T/repo" rev-parse "$1"; }
TIP1="$(tip feature-x-1-dr)"
echo "$TIP1" > "$GH_STATE/head"
echo '[{"number":9,"headRefName":"feature-open-dr","baseRefName":"dev"}]' > "$GH_STATE/open.json"
printf '[{"headRefName":"feature-x-1-dr","headRefOid":"%s"},{"headRefName":"feature-x-4-dr","headRefOid":"%s"},{"headRefName":"feature-dirty-dr","headRefOid":"%s"},{"headRefName":"other-dr","headRefOid":"%s"}]\n' \
  "$TIP1" "$(tip feature-x-4-dr)" "$(tip feature-dirty-dr)" "$(tip other-dr)" > "$GH_STATE/merged.json"
echo "body" > "$T/body.md"

# ---- a throwaway registry: one board config bound to workspace $T ------------
export KIRO_COMMANDER_HOME="$T/home"
mkdir -p "$KIRO_COMMANDER_HOME/configs" "$T/notgit"
write_cfg() { # write_cfg <verify json>
  printf '{"_name":"board","provider":"github","repo":"acme/repo","merge_policy":{"auto_max_lines":400,"human_keywords":["payment"]},"verify_commands":%s}\n' "$1" \
    > "$KIRO_COMMANDER_HOME/configs/board.json"
}
write_cfg '{"acme/repo":"true","other/thing":"true"}'
SLUG="$(PYTHONPATH="$PACK/scripts" python3 -c 'import sys,config_paths as r;from pathlib import Path;print(r.bindings_path(Path(sys.argv[1])))' "$T")"
mkdir -p "$(dirname "$SLUG")"
printf '{"workspace_root":"%s","configs":["board"],"default":"board"}\n' "$(cd "$T" && pwd -P)" > "$SLUG"
merged() { [ "$(cat "$GH_STATE/state")" = MERGED ]; }

gate() { # gate <extra args...> -> output in $OUT, exit in $RC
  OUT="$(cd "$T" && bash "$PACK/scripts/merge_gate.sh" --pr 7 --expect-head "$TIP1" \
          --subject "feat: x" --body-file "$T/body.md" "$@" 2>&1)"; RC=$?
}

echo "bash: $(bash --version | head -1)"

echo "B. PR not MERGED yet -> no cleanup, gate still succeeds"
echo OPEN > "$GH_STATE/state"; GH_NOFLIP=1 gate --repo acme/repo --repo-dir "$T/repo"
check "gate exit 0"                    [ "$RC" -eq 0 ]
check "says it skipped cleanup"        grep -q "not MERGED" <<<"$OUT"
check "card1 worktree still there"     has "$T/wtroot/card1"

echo "C1. --repo-dir that does not exist -> refuse before merging"
echo OPEN > "$GH_STATE/state"; gate --repo acme/repo --repo-dir "$T/does-not-exist"
check "gate exit 2"                    [ "$RC" -eq 2 ]
check "did not merge"                  bash -c "! grep -q MERGED '$GH_STATE/state'"

echo "C2. dir is not a git checkout -> merge proceeds, cleanup skipped with a note"
gate --repo acme/repo --repo-dir "$T/notgit"
check "gate exit 0"                    [ "$RC" -eq 0 ]
check "says it skipped cleanup"        grep -q "skipping worktree cleanup" <<<"$OUT"
check "card1 worktree still there"     has "$T/wtroot/card1"

echo "E. config comes from the registry, not the pack stub"
echo OPEN > "$GH_STATE/state"; write_cfg '{}'
GH_NOFLIP=1 gate --repo acme/repo --repo-dir "$T/repo"
check "no verify_commands -> human gate (exit 7)" [ "$RC" -eq 7 ]
check "names the missing verify"       grep -q "no verify_commands for acme/repo" <<<"$OUT"
check "did not merge"                  bash -c "! grep -q MERGED '$GH_STATE/state'"
write_cfg '{"acme/repo":"exit 3"}'
GH_NOFLIP=1 gate --repo acme/repo --repo-dir "$T/repo"
check "failing verify -> exit 1"       [ "$RC" -eq 1 ]
check "did not merge"                  bash -c "! grep -q MERGED '$GH_STATE/state'"
write_cfg '{"acme/repo":"test -e .git"}'   # only true when run inside the repo
GH_NOFLIP=1 gate --repo acme/repo --repo-dir "$T/repo"
check "verify runs inside --repo-dir"  [ "$RC" -eq 0 ]
echo OPEN > "$GH_STATE/state"
GH_NOFLIP=1 gate --repo acme/repo --repo-dir "$T/notgit"
check "same verify fails elsewhere (exit 1)" [ "$RC" -eq 1 ]
echo OPEN > "$GH_STATE/state"; write_cfg '{"acme/repo":"true","other/thing":"true"}'
OUT="$(cd "$T" && GH_NOFLIP=1 bash "$PACK/scripts/merge_gate.sh" --pr 7 --expect-head "$TIP1" --repo acme/repo --repo-dir "$T/notgit" --config-name nope 2>&1)"; RC=$?
check "unknown --config-name -> exit 2" [ "$RC" -eq 2 ]
mv "$SLUG" "$SLUG.off"
OUT="$(cd "$T" && GH_NOFLIP=1 bash "$PACK/scripts/merge_gate.sh" --pr 7 --expect-head "$TIP1" --repo acme/repo --repo-dir "$T/notgit" 2>&1)"; RC=$?
check "no bound workspace -> exit 2"   [ "$RC" -eq 2 ]
check "did not merge"                  bash -c "! grep -q MERGED '$GH_STATE/state'"
OUT="$(cd "$T" && GH_NOFLIP=1 bash "$PACK/scripts/merge_gate.sh" --pr 7 --expect-head "$TIP1" --repo acme/repo --repo-dir "$T/notgit" --config-name board 2>&1)"; RC=$?
check "--config-name works with no binding" [ "$RC" -eq 0 ]
mv "$SLUG.off" "$SLUG"; echo MERGED > "$GH_STATE/state"

echo "D. checkout belongs to a different repo -> skip"
gate --repo other/thing --repo-dir "$T/repo"
check "gate exit 0"                    [ "$RC" -eq 0 ]
check "says it skipped cleanup"        grep -q "skipping worktree cleanup" <<<"$OUT"
check "card1 worktree still there"     has "$T/wtroot/card1"

echo "A. merged -> the pack's merged worktrees are removed, nothing else"
gate --repo acme/repo --repo-dir "$T/repo"
check "gate exit 0"                    [ "$RC" -eq 0 ]
check "reports what it removed"        grep -q "removed worktree" <<<"$OUT"
check "card1 worktree removed"         gone "$T/wtroot/card1"
check "card1 branch deleted"           bash -c "! git -C '$T/repo' show-ref --verify --quiet refs/heads/feature-x-1-dr"
check "card4 (also merged) removed"    gone "$T/wtroot/card4"
check "open-PR worktree kept"          has  "$T/wtroot/card2"
check "open-PR branch kept"            branch_exists feature-open-dr
check "dirty worktree kept"            has  "$T/wtroot/card3"
check "dirty branch kept"              branch_exists feature-dirty-dr
check "worktree outside the root kept" has  "$T/other-wt"
check "its branch kept"                branch_exists other-dr
check "unrelated merged branch kept"   branch_exists old-merged-dr
check "dev kept"                       branch_exists dev

echo "A2. run from INSIDE the merged worktree (the lane's usual cwd) still cleans it"
mkwt "$T/wtroot/card5" feature-x-5-dr; squash feature-x-5-dr; git -C "$T/repo" push -q origin dev 2>/dev/null
printf '[{"headRefName":"feature-x-5-dr","headRefOid":"%s"}]\n' "$(tip feature-x-5-dr)" > "$GH_STATE/merged.json"
OUT="$(cd "$T/wtroot/card5" && bash "$PACK/scripts/merge_gate.sh" --pr 7 --expect-head "$TIP1" --repo acme/repo 2>&1)"; RC=$?
check "gate exit 0 (no --subject/--body-file, no --repo-dir)" [ "$RC" -eq 0 ]
check "card5 worktree removed"         gone "$T/wtroot/card5"

echo "H. --human-approved skips the keyword/size policy but not the verify commands"
printf '{"_name":"board","provider":"github","repo":"acme/repo","merge_policy":{"auto_max_lines":400,"human_keywords":["hello"]},"verify_commands":{"acme/repo":"true"}}\n' > "$KIRO_COMMANDER_HOME/configs/board.json"
echo OPEN > "$GH_STATE/state"; gate --repo acme/repo --repo-dir "$T/repo"
check "keyword in the diff -> human gate (exit 7)" [ "$RC" -eq 7 ]
check "did not merge"                  bash -c "! grep -q MERGED '$GH_STATE/state'"
gate --repo acme/repo --repo-dir "$T/repo" --human-approved
check "human-approved merges"          [ "$RC" -eq 0 ]
check "says the policy was skipped"    grep -q "policy is skipped" <<<"$OUT"
check "merged"                         merged
printf '{"_name":"board","provider":"github","repo":"acme/repo","merge_policy":{"auto_max_lines":400,"human_keywords":["hello"]},"verify_commands":{"acme/repo":"exit 3"}}\n' > "$KIRO_COMMANDER_HOME/configs/board.json"
echo OPEN > "$GH_STATE/state"; gate --repo acme/repo --repo-dir "$T/repo" --human-approved
check "failing verify still blocks"    [ "$RC" -eq 1 ]
check "did not merge"                  bash -c "! grep -q MERGED '$GH_STATE/state'"
echo
if [ "$fails" -eq 0 ]; then echo "PASS"; else echo "FAILED: $fails check(s)"; echo "--- last gate output:"; echo "$OUT"; exit 1; fi
