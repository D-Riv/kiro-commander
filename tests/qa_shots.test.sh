#!/usr/bin/env bash
# Offline test of scripts/qa-shots.sh: screenshots go to a side branch of a real (local, bare) origin and the PR
# branch, its worktree and its history are never touched.
set -euo pipefail
PACK="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
S="$PACK/scripts/qa-shots.sh"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
fail() { echo "FAIL: $1"; exit 1; }
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t
git init -q --bare -b dev "$T/origin.git"
git clone -q "$T/origin.git" "$T/wt" 2>/dev/null
git -C "$T/wt" checkout -q -b dev; echo base > "$T/wt/f"; git -C "$T/wt" add f; git -C "$T/wt" commit -q -m base
git -C "$T/wt" push -q origin dev 2>/dev/null
git -C "$T/wt" checkout -q -b feature-x-dr; echo change >> "$T/wt/f"; git -C "$T/wt" commit -q -am "feature"
git -C "$T/wt" push -q origin feature-x-dr 2>/dev/null
PR_HEAD="$(git -C "$T/wt" rev-parse HEAD)"; H7="$(git -C "$T/wt" rev-parse --short=7 HEAD)"
mkdir "$T/shots"
for n in 01-add-component-admin-filled 02-add-component-admin-published 03-add-component-frontend-desktop 04-add-component-frontend-tablet 05-add-component-frontend-mobile; do printf 'png-%s' "$n" > "$T/shots/$n.png"; done
ev() { git --git-dir="$T/origin.git" "$@"; }

out="$(bash "$S" --worktree "$T/wt" --shots "$T/shots" --card 42 --repo acme/fe)"
# 1. the PR branch and its worktree are untouched
[ "$(git -C "$T/wt" rev-parse HEAD)" = "$PR_HEAD" ] || fail "the PR branch got a commit"
[ -z "$(git -C "$T/wt" status --porcelain)" ] || fail "the worktree was changed"
[ ! -e "$T/wt/docs" ] || fail "images were written into the worktree"
[ "$(ev rev-parse feature-x-dr)" = "$PR_HEAD" ] || fail "the PR branch moved on origin"
! ev ls-tree -r --name-only dev | grep -q png || fail "images reached the base branch"
! ev ls-tree -r --name-only feature-x-dr | grep -q png || fail "images reached the PR branch"
# 2. they are on the evidence branch, one folder per ticket and PR head, and it shares no history with dev
ev rev-parse --verify -q kc-evidence >/dev/null || fail "no evidence branch on origin"
ev ls-tree -r --name-only kc-evidence | grep -qx "42/$H7/05-add-component-frontend-mobile.png" || fail "image missing on the evidence branch"
[ -z "$(ev merge-base kc-evidence dev 2>/dev/null || true)" ] || fail "the evidence branch shares history with dev"
# 3. the table links are pinned to the evidence commit
sha="$(ev rev-parse kc-evidence)"
echo "$out" | grep -q "https://github.com/acme/fe/raw/$sha/42/$H7/03-add-component-frontend-desktop.png" || fail "raw sha url missing"
echo "$out" | grep -q '^| add component | frontend mobile | <img .*width="220"' || fail "mobile row/width"
echo "$out" | grep -q '^| add component | frontend tablet | <img .*width="320"' || fail "tablet row/width"
echo "$out" | grep -q '^| add component | admin filled | <img .*width="480"' || fail "admin row"
[ "$(echo "$out" | grep -c '<img')" = 5 ] || fail "want 5 images"
echo "$out" | grep -q "not in this PR's diff" || fail "no note that the images are off the diff"
echo "$out" | python3 "$(dirname "$S")/md_lint.py" check - --strict >/dev/null || fail "the screenshot table is not clean markdown: $(echo "$out" | python3 "$(dirname "$S")/md_lint.py" check -)"
# 4. re-running with the same files makes no second commit
before="$(ev rev-parse kc-evidence)"
bash "$S" --worktree "$T/wt" --shots "$T/shots" --card 42 --repo acme/fe >/dev/null
[ "$(ev rev-parse kc-evidence)" = "$before" ] || fail "re-run committed again"
# 5. a new PR head (a QA round after a rebuild) gets its own folder and keeps the old one
echo more >> "$T/wt/f"; git -C "$T/wt" commit -q -am "rebuild"; H7b="$(git -C "$T/wt" rev-parse --short=7 HEAD)"
bash "$S" --worktree "$T/wt" --shots "$T/shots" --card 42 --repo acme/fe >/dev/null
ev ls-tree -r --name-only kc-evidence | grep -qx "42/$H7/01-add-component-admin-filled.png" || fail "old round was lost"
ev ls-tree -r --name-only kc-evidence | grep -qx "42/$H7b/01-add-component-admin-filled.png" || fail "new round missing"
# 6. --no-push leaves origin alone
before="$(ev rev-parse kc-evidence)"
printf x > "$T/shots/05-extra.png"
bash "$S" --worktree "$T/wt" --shots "$T/shots" --card 43 --repo acme/fe --no-push >/dev/null
[ "$(ev rev-parse kc-evidence)" = "$before" ] || fail "--no-push pushed"
# 7. refusals
for bad in ../x a/b "x y" ..; do
  bash "$S" --worktree "$T/wt" --shots "$T/shots" --card "$bad" --repo acme/fe --no-push >/dev/null 2>&1 && fail "accepted ticket id '$bad'"
done
mkdir "$T/empty"; bash "$S" --worktree "$T/wt" --shots "$T/empty" --card 44 --repo acme/fe >/dev/null 2>&1 && fail "accepted empty shots"
git -C "$T/wt" remote set-url origin https://example.com/a/b.git
bash "$S" --worktree "$T/wt" --shots "$T/shots" --card 42 >/dev/null 2>&1 && fail "accepted a non-GitHub remote without --repo"
echo PASS
