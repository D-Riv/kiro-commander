#!/usr/bin/env bash
# update.sh — `kc update`: fast-forward the installed pack from its git remote and reinstall.
# The installed pack is a git checkout (install.sh copies the clone, .git included). Refuses to
# touch local edits or a diverged history; never force-pulls. Then install.sh refreshes the agents
# in ~/.kiro/agents (backing up any you edited) and the script modes.
set -euo pipefail
PACK="${KC_PACK:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
die() { echo "update: $1" >&2; exit 1; }
[ -d "$PACK/.git" ] || die "$PACK is not a git checkout, so there is nothing to pull. Re-clone the repo and run ./install.sh."
cd "$PACK"
[ -z "$(git status --porcelain --untracked-files=no)" ] || die "you have local changes in $PACK. Commit or stash them first (an update would overwrite them)."
BRANCH="$(git rev-parse --abbrev-ref HEAD)"
[ "$BRANCH" != HEAD ] || die "the pack is on a detached HEAD. Run: git -C $PACK switch main"
echo "update: checking origin ($BRANCH)…"
GIT_TERMINAL_PROMPT=0 git fetch --quiet origin || die "could not reach origin. Check your network and, for a private repo, your GitHub login."
git rev-parse --verify --quiet "origin/$BRANCH" >/dev/null || die "origin has no branch '$BRANCH'."
OLD="$(git rev-parse HEAD)"
if [ "$(git rev-list --count "HEAD..origin/$BRANCH")" = 0 ]; then
  echo "update: already up to date ($(git rev-parse --short HEAD))."
else
  git merge --ff-only --quiet "origin/$BRANCH" || die "your copy has commits that origin doesn't (diverged). Resolve it by hand in $PACK."
  echo "update: $(git rev-parse --short "$OLD") -> $(git rev-parse --short HEAD). What changed:"
  git log --oneline "$OLD..HEAD" | head -15 | sed 's/^/  /'
fi
# Reinstall from the checkout itself: install.sh sees source == target, so it only refreshes agents and modes.
KC_ADD_SHORTCUT="${KC_ADD_SHORTCUT:-no}" bash "$PACK/install.sh" "$(dirname "$PACK")" | sed 's/^/  /'
echo "update: done. Restart any open kc session to use the new version. Check with: kc doctor"
