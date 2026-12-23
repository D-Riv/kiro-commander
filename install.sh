#!/usr/bin/env bash
# install.sh — copy kiro-commander into the kiro-cli skills directory.
#
# Picks a target skills dir in this order:
#   1. $1 (explicit target dir)
#   2. $KIRO_SKILLS_DIR
#   3. ~/.kiro/skills        (kiro-cli)
#
# The pack is a single self-contained folder, so install = copy. Nothing is built,
# no pip deps are needed (scripts are Python stdlib). After installing, read
# SKILL.md and run `kiro-commander onboard` — board configs live in the registry
# under ~/.kiro/kiro-commander/, never inside the pack.
set -euo pipefail

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

pick_target() {
  if [[ -n "${1:-}" ]]; then echo "$1"; return; fi
  if [[ -n "${KIRO_SKILLS_DIR:-}" ]]; then echo "$KIRO_SKILLS_DIR"; return; fi
  echo "$HOME/.kiro/skills"
}

TARGET_ROOT="$(pick_target "${1:-}")"
DEST="$TARGET_ROOT/kiro-commander"

echo "kiro-commander installer"
echo "  source: $SRC"
echo "  target: $DEST"

# Preflight: Python 3.9+ and gh are needed at RUN time (not install time); warn only.
command -v python3 >/dev/null 2>&1 || echo "  ⚠ python3 not found — scripts/monday.py needs Python 3.9+"
command -v gh >/dev/null 2>&1 || echo "  ⚠ gh (GitHub CLI) not found — the merge gate needs it"

mkdir -p "$TARGET_ROOT"
# Running from the installed copy: SRC is DEST. Moving it to .bak and copying would
# destroy the pack, so skip the copy and only refresh agents + chmod.
if [[ "$(cd "$DEST" 2>/dev/null && pwd -P)" == "$(cd "$SRC" && pwd -P)" ]]; then
  echo "  source is already the install target — skipping copy, refreshing agents only"
else
  if [[ -e "$DEST" ]]; then
    # Remove any prior backups so they don't accumulate across re-installs.
    rm -rf "$DEST".bak.* 2>/dev/null || true
    BACKUP="$DEST.bak.$(date +%s)"
    echo "  ⚠ $DEST already exists — backing it up to $BACKUP"
    mv "$DEST" "$BACKUP"
  fi
  # Copy everything except any local config that carries board ids.
  cp -R "$SRC" "$DEST"
fi
# The pack ships only the starter STUB; real board configs live in the registry
# (~/.kiro/kiro-commander/) written by onboard, so nothing account-specific travels.
if [[ -f "$DEST/references/config.json" ]]; then
  echo "  note: references/config.json is the starter stub — run onboard to configure boards."
fi

chmod +x "$DEST/scripts/"*.py "$DEST/scripts/"*.sh "$DEST/hooks/"*.py "$DEST/tests/"*.sh 2>/dev/null || true

# Agents: the orchestrator + the three lane agents (least-privilege tools and permissions).
# kiro-cli only discovers agents in ~/.kiro/agents (or a workspace .kiro/agents).
AGENTS_DIR="${KIRO_AGENTS_DIR:-$HOME/.kiro/agents}"
mkdir -p "$AGENTS_DIR"
for f in "$DEST/agents/"*.json; do
  name="$(basename "$f")"
  # a model you chose with `kc models` is not an edit: it is re-applied below, so don't back up over it
  if [[ -f "$AGENTS_DIR/$name" ]] && ! cmp -s "$f" "$AGENTS_DIR/$name" && ! KIRO_AGENTS_DIR="$AGENTS_DIR" python3 "$DEST/scripts/models.py" same "$f" "$AGENTS_DIR/$name" 2>/dev/null; then
    cp "$AGENTS_DIR/$name" "$AGENTS_DIR/$name.bak.$(date +%s)"
    echo "  ⚠ $AGENTS_DIR/$name differed — backed up before replacing"
  fi
  cp "$f" "$AGENTS_DIR/$name"
done
echo "  agents installed: $(cd "$DEST/agents" && ls *.json | sed 's/.json//' | tr '\n' ' ')"
KIRO_AGENTS_DIR="$AGENTS_DIR" python3 "$DEST/scripts/models.py" apply 2>/dev/null | sed 's/^/  /' || true  # your kc models choices

# The in-chat shorthand: a tiny skill named `kc` beside the pack, so `/kc <verb>` works like `/kiro-commander <verb>`.
# Only ever replaces its own file (marked kc-alias); a different skill already named kc is left alone.
ALIAS_DIR="$TARGET_ROOT/kc"
if [[ -f "$ALIAS_DIR/SKILL.md" ]] && ! grep -q "kc-alias:" "$ALIAS_DIR/SKILL.md"; then
  echo "  ⚠ $ALIAS_DIR is a different skill, so /kc was not installed (use /kiro-commander)"
elif [[ -f "$DEST/alias/kc/SKILL.md" ]]; then
  mkdir -p "$ALIAS_DIR" && cp "$DEST/alias/kc/SKILL.md" "$ALIAS_DIR/SKILL.md"
  echo "  alias: /kc <verb> now works in chat, same as /kiro-commander <verb>"
else
  echo "  ⚠ this pack has no alias/kc/SKILL.md, so /kc was not installed"
fi
# Shell shortcut `kc`. It runs scripts/kc.sh, which starts the agent (kiro-cli chat --v3 --agent
# kiro-commander) and also handles `kc doctor` and `kc update`. It is ADDED BY DEFAULT so every developer has the
# same `kc` in the terminal (and the /kc skill in chat): answer `n` at the prompt, or run with KC_ADD_SHORTCUT=no, to opt out.
# Which rc file: $KC_RC (tests), else ~/.zshrc / ~/.bashrc for the shell in $SHELL; a bash user who only has
# ~/.bash_profile (macOS Terminal opens login shells) gets that file. fish uses a different syntax, so it is told how instead.
SHELL_NAME="$(basename "${SHELL:-zsh}")"
if [[ -n "${KC_RC:-}" ]]; then RC="$KC_RC"
elif [[ "$SHELL_NAME" == bash && ! -f "$HOME/.bashrc" && -f "$HOME/.bash_profile" ]]; then RC="$HOME/.bash_profile"
else RC="$HOME/.${SHELL_NAME}rc"; fi
SHORTCUT_MARK="# kiro-commander shortcut (added by install.sh)"
OLD_FN='kc() { kiro-cli chat --v3 --agent kiro-commander "$@"; }'   # written by earlier installs
NEW_FN="kc() { bash \"$DEST/scripts/kc.sh\" \"\$@\"; }"
if [[ -f "$RC" ]] && grep -qxF "$OLD_FN" "$RC"; then
  # You said yes to `kc` before; without this swap `kc doctor` would be sent to the agent as a prompt.
  tmp="$(mktemp)"
  while IFS= read -r line || [[ -n "$line" ]]; do
    if [[ "$line" == "$OLD_FN" ]]; then printf '%s\n' "$NEW_FN"; else printf '%s\n' "$line"; fi
  done < "$RC" > "$tmp"
  cat "$tmp" > "$RC"; rm -f "$tmp"
  echo "  shortcut: upgraded 'kc' in $RC (it now also runs 'kc doctor' and 'kc update')"
elif [[ -f "$RC" ]] && grep -qF "$SHORTCUT_MARK" "$RC"; then
  echo "  shortcut: 'kc' is already in $RC"
elif [[ -z "${KC_RC:-}" && "$SHELL_NAME" == fish ]]; then
  echo "  shortcut: fish needs its own syntax, so 'kc' was not added. Run: abbr -a kc 'bash $DEST/scripts/kc.sh'"
else
  answer="${KC_ADD_SHORTCUT:-}"
  if [[ -z "$answer" && -t 0 ]]; then
    read -r -p "  Add a 'kc' shortcut for kiro-commander to $RC? [Y/n] " answer || answer=""
  fi
  case "$answer" in
    n|N|no|No|NO) echo "  shortcut: skipped as asked. Add it later with: KC_ADD_SHORTCUT=yes ./install.sh   (the long form is: kiro-cli chat --v3 --agent kiro-commander)" ;;
    *)
      printf '\n%s\n%s\n' "$SHORTCUT_MARK" "$NEW_FN" >> "$RC"
      echo "  shortcut: added 'kc' to $RC. Open a new terminal, then just type: kc"
      echo "            (to remove it, delete the kiro-commander shortcut lines from $RC; to skip it next time, run with KC_ADD_SHORTCUT=no)" ;;
  esac
fi
# zsh only: `?` in an unquoted URL is a wildcard there, and zsh stops with "no matches found" before kc even runs
# (kc add https://…/?path=…). `alias kc='noglob kc'` turns wildcards off for kc only. The function is written in the
# `function kc { … }` form, because zsh would expand the alias inside a `kc() { … }` line when ~/.zshrc is sourced again.
if [[ "$SHELL_NAME" == zsh && -f "$RC" ]] && grep -qF "$SHORTCUT_MARK" "$RC"; then
  ZSH_FN="function kc { bash \"$DEST/scripts/kc.sh\" \"\$@\"; }"
  NOGLOB="alias kc='noglob kc'  # kiro-commander: URLs with ? or & work without quotes"
  if ! grep -qxF "$ZSH_FN" "$RC" || ! grep -qxF "$NOGLOB" "$RC"; then
    tmp="$(mktemp)"
    while IFS= read -r line || [[ -n "$line" ]]; do
      case "$line" in
        "$NEW_FN"|"$OLD_FN"|"$ZSH_FN") printf '%s\n%s\n' "$ZSH_FN" "$NOGLOB" ;;
        "$NOGLOB") ;;  # written again right after the function line
        *) printf '%s\n' "$line" ;;
      esac
    done < "$RC" > "$tmp"
    cat "$tmp" > "$RC"; rm -f "$tmp"
    echo "  shortcut: kc now takes URLs with ? and & without quotes (zsh: alias kc='noglob kc'). Open a new terminal to use it"
  fi
fi
echo "✅ installed. Next:"
echo "   1. read $DEST/SKILL.md"
echo "   2. kiro-commander onboard   (bind this workspace's board(s) — new or reused)"
echo "   3. Monday boards need MONDAY_API_TOKEN in the env; GitHub uses gh auth"
echo "   4. start runs with: kc   (or: kiro-cli chat --v3 --agent kiro-commander), then: /kiro-commander run"
echo "   5. set the secrets your repos need (once): kc env      problems? kc doctor      updates: kc update"
echo "   forgot a command? kc commands"
