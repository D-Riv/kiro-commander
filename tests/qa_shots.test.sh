#!/usr/bin/env bash
# Offline test of scripts/qa-shots.sh against a throwaway git repo.
set -euo pipefail
PACK="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
S="$PACK/scripts/qa-shots.sh"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
fail() { echo "FAIL: $1"; exit 1; }
git init -q "$T/wt"; git -C "$T/wt" remote add origin git@github.com:acme/fe.git
git -C "$T/wt" -c user.name=t -c user.email=t@t commit -q --allow-empty -m init
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t
mkdir "$T/shots"
for n in 01-add-component-admin-filled 02-add-component-admin-published 03-add-component-frontend-desktop 04-add-component-frontend-mobile; do printf 'png' > "$T/shots/$n.png"; done

out="$(bash "$S" --worktree "$T/wt" --shots "$T/shots" --card 42)"
sha="$(git -C "$T/wt" rev-parse HEAD)"
[ -f "$T/wt/docs/qa-evidence/42/04-add-component-frontend-mobile.png" ] || fail "shots not copied"
echo "$out" | grep -q "https://github.com/acme/fe/raw/$sha/docs/qa-evidence/42/03-add-component-frontend-desktop.png" || fail "raw sha url missing"
echo "$out" | grep -q '^| add-component-frontend-mobile | .*width="220"' || fail "mobile row/width"
[ "$(echo "$out" | grep -c '<img')" = 4 ] || fail "want 4 images"
git -C "$T/wt" log -1 --format=%s | grep -q 'card 42' || fail "no evidence commit"

# re-run with identical files: no second commit, same sha
bash "$S" --worktree "$T/wt" --shots "$T/shots" --card 42 >/dev/null
[ "$(git -C "$T/wt" rev-parse HEAD)" = "$sha" ] || fail "re-run committed again"

# path traversal in the card id, empty shots dir, non-GitHub remote
bash "$S" --worktree "$T/wt" --shots "$T/shots" --card ../x >/dev/null 2>&1 && fail "accepted ../x"
mkdir "$T/empty"; bash "$S" --worktree "$T/wt" --shots "$T/empty" --card 43 >/dev/null 2>&1 && fail "accepted empty shots"
git -C "$T/wt" remote set-url origin https://example.com/a/b.git
bash "$S" --worktree "$T/wt" --shots "$T/shots" --card 42 >/dev/null 2>&1 && fail "accepted non-GitHub remote"
bash "$S" --worktree "$T/wt" --shots "$T/shots" --card 42 --repo acme/fe --no-commit >/dev/null || fail "--repo override"
echo PASS
