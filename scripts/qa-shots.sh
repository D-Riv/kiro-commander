#!/usr/bin/env bash
# qa-shots.sh — commit a card's QA screenshots to the PR branch and print the markdown for the PR.
#
#   qa-shots.sh --worktree <frontend PR worktree> --shots <dir of .png> --card <item id>
#               [--repo owner/name] [--no-commit]
#
# Copies <shots>/*.png to <wt>/docs/qa-evidence/<card>/, commits them, and prints a table
# (step, image) on stdout. Each image is linked by a raw GitHub URL pinned to the commit sha,
# never a public image host, so it renders for people with access to the repo once the branch
# is pushed. The caller pushes, then posts the table: gh pr comment <pr> --body-file -
# --no-commit only prints (re-run after the commit exists).
# Exit codes: 0 ok · 64 usage · 70 failed (no shots, no GitHub remote)
set -euo pipefail
die() { echo "qa-shots: $1" >&2; exit "${2:-70}"; }
WT="" SHOTS="" CARD="" REPO="" COMMIT=1
while [ $# -gt 0 ]; do
  case "$1" in
    --worktree) WT="$2"; shift 2 ;;
    --shots) SHOTS="$2"; shift 2 ;;
    --card) CARD="$2"; shift 2 ;;
    --repo) REPO="$2"; shift 2 ;;
    --no-commit) COMMIT=0; shift ;;
    *) die "unknown arg $1" 64 ;;
  esac
done
[ -n "$WT" ] && [ -n "$SHOTS" ] && [ -n "$CARD" ] || die "needs --worktree --shots --card" 64
case "$CARD" in *[!A-Za-z0-9._-]*|.|..) die "card id must be letters, digits, . _ -" 64 ;; esac
[ -d "$SHOTS" ] || die "no shots dir $SHOTS"
if [ -z "$REPO" ]; then
  url=$(git -C "$WT" remote get-url origin 2>/dev/null || true)
  REPO=$(printf '%s' "$url" | sed -nE 's#^(git@github\.com:|ssh://git@github\.com/|https://([^@/]+@)?github\.com/)([^/]+/[^/]+)$#\3#p' | sed 's/\.git$//')
  [ -n "$REPO" ] || die "origin is not a GitHub remote ($url); pass --repo owner/name"
fi
DEST="docs/qa-evidence/$CARD"
mkdir -p "$WT/$DEST"
n=0
for f in "$SHOTS"/*.png; do
  [ -f "$f" ] || continue
  cp "$f" "$WT/$DEST/"; n=$((n + 1))
done
[ "$n" -gt 0 ] || die "no .png files in $SHOTS"
if [ "$COMMIT" = 1 ]; then
  git -C "$WT" add -- "$DEST"
  git -C "$WT" diff --cached --quiet -- "$DEST" || git -C "$WT" commit -q \
    -m "📸 [qa] card $CARD: evidence screenshots" -- "$DEST"
fi
SHA=$(git -C "$WT" rev-parse HEAD)
echo "### QA evidence · card $CARD · \`$(git -C "$WT" rev-parse --short HEAD)\`"
echo
echo "| Step | Screenshot |"
echo "|---|---|"
for f in "$WT/$DEST"/*.png; do
  b=$(basename "$f"); step=$(printf '%s' "${b%.png}" | sed -E 's/^[0-9]+-//')
  w=480; case "$step" in *mobile) w=220 ;; esac
  echo "| $step | <img src=\"https://github.com/$REPO/raw/$SHA/$DEST/$b\" width=\"$w\"> |"
done
