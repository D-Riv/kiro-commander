#!/usr/bin/env bash
# publish-map.sh — render a cmdr-visual map and drop it into a repo's docs/ for
# GitHub Pages, mirroring super-board's published skill-map. The kiro-commander
# pack is global/read-only, so publishing happens in YOUR repo: this renders the
# HTML into <repo>/docs/<slug>/index.html, installs a pages.yml workflow if absent,
# and prints the URL the page will live at once Pages builds.
#
# Usage (run from your project repo root, or pass --repo-dir):
#   publish-map.sh pack   [--repo-dir <dir>] [--out-slug kiro-commander]
#       Map the kiro-commander pack itself (like super-board's /skill-map/).
#   publish-map.sh project --skills-dir <dir> [--repo-dir <dir>] [--out-slug map]
#       Map a skills dir in your own project.
#   publish-map.sh --help
#
# What it does:
#   1. visual.py skillmap <skills-dir> --deep --out <tmp>/map.json
#   2. visual.py render --map <tmp>/map.json --out <repo>/docs/<slug>/index.html \
#        --source-base https://github.com/<owner>/<repo>/blob/<branch>/ --no-open --no-check
#   3. writes <repo>/.github/workflows/pages.yml (only if it does not already exist)
#   4. prints the eventual Pages URL
#
# The rendered HTML is fully self-contained (no CDN, no build) — committing it is
# all that's needed; the workflow just copies docs/ to Pages. stdlib + gh + git.
set -euo pipefail

SKILL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"   # .../cmdr-visual
PACK_DIR="$(cd "$SKILL_DIR/../.." && pwd)"                      # .../kiro-commander
VISUAL="$SKILL_DIR/scripts/visual.py"

die() { echo "publish-map: $1" >&2; exit "${2:-1}"; }
command -v git >/dev/null || die "git is required"
command -v python3 >/dev/null || die "python3 is required"

MODE="${1:-}"; shift || true
[ "$MODE" = "--help" ] || [ "$MODE" = "-h" ] && { sed -n '2,30p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0; }
[ "$MODE" = "pack" ] || [ "$MODE" = "project" ] || die "first arg must be 'pack' or 'project' (see --help)" 64

REPO_DIR="" SKILLS_DIR="" OUT_SLUG=""
while [ $# -gt 0 ]; do
  case "$1" in
    --repo-dir)   REPO_DIR="$2"; shift 2 ;;
    --skills-dir) SKILLS_DIR="$2"; shift 2 ;;
    --out-slug)   OUT_SLUG="$2"; shift 2 ;;
    *) die "unknown arg $1" 64 ;;
  esac
done

REPO_DIR="$(cd "${REPO_DIR:-$PWD}" && pwd)"
git -C "$REPO_DIR" rev-parse --is-inside-work-tree >/dev/null 2>&1 \
  || die "$REPO_DIR is not a git repo — run from your project repo or pass --repo-dir" 64

if [ "$MODE" = "pack" ]; then
  # skillmap maps <dir>/<skill>/SKILL.md, so point at the pack's skills/ subdir
  # (the cmdr-* lanes + cmdr-visual), mirroring super-board's skill-map.
  SKILLS_DIR="$PACK_DIR/skills"
  OUT_SLUG="${OUT_SLUG:-kiro-commander}"
else
  [ -n "$SKILLS_DIR" ] || die "project mode needs --skills-dir <dir>" 64
  SKILLS_DIR="$(cd "$SKILLS_DIR" && pwd)"
  OUT_SLUG="${OUT_SLUG:-map}"
fi

# Resolve owner/repo and default branch for the Source-link base.
REMOTE="$(git -C "$REPO_DIR" remote get-url origin 2>/dev/null || true)"
OWNER_REPO="$(printf '%s' "$REMOTE" | sed -E 's#(git@github.com:|https://github.com/)##; s#\.git$##')"
BRANCH="$(git -C "$REPO_DIR" symbolic-ref --quiet --short HEAD 2>/dev/null || echo main)"
SOURCE_BASE=""
if [ -n "$OWNER_REPO" ]; then
  SOURCE_BASE="https://github.com/$OWNER_REPO/blob/$BRANCH/"
fi

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
OUT_DIR="$REPO_DIR/docs/$OUT_SLUG"
mkdir -p "$OUT_DIR"

echo "publish-map: rendering '$MODE' map of $SKILLS_DIR"
python3 "$VISUAL" skillmap "$SKILLS_DIR" --deep --out "$TMP/map.json"

RENDER_ARGS=(render --map "$TMP/map.json" --out "$OUT_DIR/index.html" --no-open --no-check)
if [ -n "$SOURCE_BASE" ]; then
  RENDER_ARGS+=(--source-base "$SOURCE_BASE")
  # The pack's source files live outside this repo, so Source links only make
  # sense in project mode where the skills dir IS inside the repo.
  if [ "$MODE" = "project" ]; then
    RENDER_ARGS+=(--source-root "$SKILLS_DIR")
  fi
fi
python3 "$VISUAL" "${RENDER_ARGS[@]}"
echo "publish-map: wrote $OUT_DIR/index.html"

# Install a minimal Pages workflow if the repo has none. Copies the whole docs/
# tree to Pages, so adding more maps later needs no workflow change.
WF="$REPO_DIR/.github/workflows/pages.yml"
if [ -e "$WF" ]; then
  echo "publish-map: $WF already exists — left untouched (it should publish docs/)."
else
  mkdir -p "$(dirname "$WF")"
  cat > "$WF" <<'YAML'
name: pages
# Publishes docs/ (cmdr-visual maps + any other static docs) to GitHub Pages.
on:
  push:
    branches: [main]
    paths: ["docs/**", ".github/workflows/pages.yml"]
  workflow_dispatch:
permissions:
  contents: read
  pages: write
  id-token: write
concurrency:
  group: pages
  cancel-in-progress: false
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: assemble site
        run: |
          mkdir -p _site
          cp -R docs/. _site/
          touch _site/.nojekyll
      - uses: actions/configure-pages@v5
      - uses: actions/upload-pages-artifact@v3
        with: { path: _site }
  deploy:
    needs: build
    runs-on: ubuntu-latest
    environment:
      name: github-pages
      url: ${{ steps.deployment.outputs.page_url }}
    steps:
      - id: deployment
        uses: actions/deploy-pages@v4
YAML
  echo "publish-map: wrote $WF (minimal Pages workflow publishing docs/)."
fi

echo
echo "Next:"
echo "  1. git add docs/$OUT_SLUG .github/workflows/pages.yml && commit & push to main"
echo "  2. one-time: repo → Settings → Pages → Source: GitHub Actions"
if [ -n "$OWNER_REPO" ]; then
  USER_SITE="https://$(printf '%s' "$OWNER_REPO" | cut -d/ -f1 | tr 'A-Z' 'a-z').github.io/$(printf '%s' "$OWNER_REPO" | cut -d/ -f2)/$OUT_SLUG/"
  echo "  3. the map will be live at: $USER_SITE"
else
  echo "  3. no 'origin' remote found — once pushed, the map is at <your-pages-url>/$OUT_SLUG/"
fi
