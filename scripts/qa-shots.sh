#!/usr/bin/env bash
# qa-shots.sh — publish a ticket's QA screenshots for the PR WITHOUT committing them to the PR branch.
#
#   qa-shots.sh --worktree <frontend PR worktree> --shots <dir of .png> --card <item id>
#               [--repo owner/name] [--matrix <enum_matrix file>] [--no-push]
#
# GitHub has no supported way to attach an image to a comment from the command line, so the images go to a side
# branch of the same repo (`kc-evidence`, an orphan branch that shares no history with dev). The PR branch, its
# worktree and its diff are never touched, and nothing ever merges into dev. The script prints a markdown table
# whose links are pinned to the evidence commit's sha, ready for `gh pr comment <pr> --body-file -`.
#   <ticket>/<PR head sha>/NN-<step>.png on the evidence branch: each QA round gets its own folder.
# Only the frontend shots that prove a variant are published and shown (scripts/shots_table.py): one row per enum value or
# toggle state, with desktop, tablet and mobile side by side. --matrix orders and labels the rows from the Strapi schema.
# --no-push builds the commit locally in a temp clone and only prints (tests). KC_EVIDENCE_BRANCH renames the branch.
# Exit codes: 0 ok · 64 usage · 70 failed (no shots, no GitHub remote, push failed)
set -euo pipefail
die() { echo "qa-shots: $1" >&2; exit "${2:-70}"; }
EVB="${KC_EVIDENCE_BRANCH:-kc-evidence}"
WT="" SHOTS="" CARD="" REPO="" PUSH=1 MATRIX=""
while [ $# -gt 0 ]; do
  case "$1" in
    --worktree) WT="$2"; shift 2 ;;
    --shots) SHOTS="$2"; shift 2 ;;
    --card) CARD="$2"; shift 2 ;;
    --repo) REPO="$2"; shift 2 ;;
    --matrix) MATRIX="$2"; shift 2 ;;
    --no-push) PUSH=0; shift ;;
    *) die "unknown arg $1" 64 ;;
  esac
done
[ -n "$WT" ] && [ -n "$SHOTS" ] && [ -n "$CARD" ] || die "needs --worktree --shots --card" 64
case "$CARD" in *[!A-Za-z0-9._-]*|.|..) die "ticket id must be letters, digits, . _ -" 64 ;; esac
[ -d "$SHOTS" ] || die "no shots dir $SHOTS"
URL=$(git -C "$WT" remote get-url origin 2>/dev/null || true)
[ -n "$URL" ] || die "$WT has no origin remote"
if [ -z "$REPO" ]; then
  REPO=$(printf '%s' "$URL" | sed -nE 's#^(git@github\.com:|ssh://git@github\.com/|https://([^@/]+@)?github\.com/)([^/]+/[^/]+)$#\3#p' | sed 's/\.git$//')
  [ -n "$REPO" ] || die "origin is not a GitHub remote ($URL); pass --repo owner/name" 70
fi
HEAD7=$(git -C "$WT" rev-parse --short=7 HEAD)
n=0
KEEP="$(python3 "$(dirname "$0")/shots_table.py" --dir "$SHOTS" ${MATRIX:+--matrix "$MATRIX"} --list)" || die "could not read $SHOTS"
for f in $KEEP; do [ -f "$SHOTS/$f" ] && n=$((n + 1)); done
[ "$n" -gt 0 ] || die "no variant (or default) frontend screenshots of the component in $SHOTS"

TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
EV="$TMP/ev"
if git -C "$WT" ls-remote --exit-code --heads origin "$EVB" >/dev/null 2>&1; then
  git clone -q --depth 1 --branch "$EVB" "$URL" "$EV" 2>/dev/null || die "could not clone the $EVB branch of $URL"
else
  git init -q "$EV"; git -C "$EV" checkout -q --orphan "$EVB"; git -C "$EV" remote add origin "$URL"
fi
DEST="$CARD/$HEAD7"
mkdir -p "$EV/$DEST"
for f in $KEEP; do cp "$SHOTS/$f" "$EV/$DEST/"; done  # only the component's variant shots: no admin, no steps, no other pages
NAME=$(git -C "$WT" config user.name 2>/dev/null || echo kiro-commander)
MAIL=$(git -C "$WT" config user.email 2>/dev/null || echo kiro-commander@users.noreply.github.com)
git -C "$EV" add -- "$DEST"
git -C "$EV" diff --cached --quiet || git -C "$EV" -c "user.name=$NAME" -c "user.email=$MAIL" commit -q \
  -m "📸 [qa] ticket $CARD: evidence for $HEAD7" -m "Screenshots only. This branch shares no history with the base branch and is never merged."
if [ "$PUSH" = 1 ]; then
  git -C "$EV" push -q origin "$EVB" 2>/dev/null || die "could not push the $EVB branch to $URL (does your login have write access?)"
fi
SHA=$(git -C "$EV" rev-parse HEAD)
python3 "$(dirname "$0")/shots_table.py" --dir "$EV/$DEST" --base "https://github.com/$REPO/raw/$SHA/$DEST" \
  --title "### QA evidence · ticket $CARD · PR head \`$HEAD7\`" ${MATRIX:+--matrix "$MATRIX"} || die "no variant screenshots to show"
echo
echo "<sub>Screenshots live on the \`$EVB\` branch, not in this PR's diff.</sub>"
