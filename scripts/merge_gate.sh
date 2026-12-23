#!/usr/bin/env bash
# merge_gate.sh — an OPTIONAL helper for a PERSON who wants to merge from the terminal. kiro-commander itself never
# merges: no agent may run this (every agent's permissions deny it), and it refuses to run unless it is in a person's
# terminal and the person types the PR number to confirm. Merging on GitHub works just as well.
#
# Ported from super-board's
# super-board-merge-gate.sh (MIT). Merges a PR ONLY after:
#   1. the PR head still matches the SHA the reviewer reviewed (--expect-head),
#   2. the merge policy passes (size cap + human keywords), and
#   3. this repo's verify_commands pass, run in --repo-dir (the PR worktree).
# A repo with NO verify_commands is a human gate: nothing merges unverified.
# Money / auth / schema / over-size / unverifiable diffs return exit 7 (a person
# merges) instead of merging. Never trust this script's exit code alone — the Review
# lane re-confirms the merge landed via `gh pr view --json state,mergeCommit`.
#
# Usage:
#   merge_gate.sh --pr <N> --expect-head <sha> [--subject "<title>"] [--body-file <path>]
#                 [--repo <owner/name>] [--repo-dir <PR worktree or checkout>]
#                 [--config-name <name> | --config <path>] [--human-approved]
#
# --human-approved: a person gave the final approval on the ticket (after the Review lane scored it 5/5),
#   so the size cap and keyword human-gate are skipped. The head pin and verify_commands still apply.
#
# Config: the ticket's board config from the registry (~/.kiro/kiro-commander/configs/),
#   picked by --config-name (the ticket's `config` field), else --config <path>, else the
#   single config bound to the workspace that contains --repo-dir. Keys read:
#   .merge_policy { auto_max_lines, human_keywords[] }, .verify_commands { "<owner/name>": "<cmd>" }
#
# After the merge lands (PR state MERGED) it removes the pack's merged lane worktrees and
# their branches (hooks/cleanup-wt.py --managed-only: only worktrees under the pack's
# worktree root). Cleanup is best-effort and never changes this script's exit code.
#
# Exit: 0 merged-or-issued · 1 verify failed · 2 usage/config · 6 head moved · 7 human gate · 8 not a person / not confirmed
# Works on macOS /bin/bash 3.2 (no mapfile, no bare empty-array expansion).
set -euo pipefail

PACK_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

PR="" EXPECT_HEAD="" SUBJECT="" BODY_FILE="" REPO="" REPO_DIR="" CONFIG_NAME="" CONFIG="" HUMAN_OK=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --pr) PR="$2"; shift 2 ;;
    --expect-head) EXPECT_HEAD="$2"; shift 2 ;;
    --subject) SUBJECT="$2"; shift 2 ;;
    --body-file) BODY_FILE="$2"; shift 2 ;;
    --repo) REPO="$2"; shift 2 ;;
    --repo-dir) REPO_DIR="$2"; shift 2 ;;
    --config-name) CONFIG_NAME="$2"; shift 2 ;;
    --config) CONFIG="$2"; shift 2 ;;
    --human-approved) HUMAN_OK=1; shift ;;
    *) echo "merge_gate: unknown arg $1" >&2; exit 2 ;;
  esac
done
[[ -z "$PR" || -z "$EXPECT_HEAD" ]] && { echo "merge_gate: --pr and --expect-head are required" >&2; exit 2; }
# A person merges, never an agent: stdin and stdout must be a terminal, and the person types the PR number. (The test suite
# runs it with KC_MERGE_GATE_TEST set to its own temp folder; nothing else sets that.)
if [[ -z "${KC_MERGE_GATE_TEST:-}" || ! -d "${KC_MERGE_GATE_TEST:-/nonexistent}" ]]; then
  if [[ ! -t 0 || ! -t 1 ]]; then
    echo "merge_gate: refusing: merging is for a person, in their own terminal (or on GitHub). kiro-commander never merges." >&2
    exit 8
  fi
  read -r -p "merge_gate: type the PR number ($PR) to merge it, anything else to stop: " typed
  [[ "$typed" == "$PR" ]] || { echo "merge_gate: not confirmed, nothing merged" >&2; exit 8; }
fi

DIR="${REPO_DIR:-$PWD}"
[[ -d "$DIR" ]] || { echo "merge_gate: --repo-dir '$DIR' does not exist — refusing" >&2; exit 2; }
# The first entry of `git worktree list` is the main checkout, even when $DIR is a linked worktree.
MAIN="$(git -C "$DIR" worktree list --porcelain 2>/dev/null | awk '/^worktree /{print substr($0,10); exit}' || true)"

# 0. Resolve the board config from the registry. No silent defaults: no config, no merge.
if [[ -z "$CONFIG" ]]; then
  CONFIG="$(PYTHONPATH="$PACK_DIR/scripts" python3 - "$CONFIG_NAME" "${MAIN:-$DIR}" <<'PY'
import sys
from pathlib import Path
import config_paths as reg
name, where = sys.argv[1], Path(sys.argv[2])
if name:
    p = reg.config_path(name)
    sys.exit(f"no config named '{name}' at {p}") if not p.exists() else print(p)
    sys.exit(0)
root = reg.find_workspace_root(where)
b = reg.load_bindings(root) if root else None
names = (b or {}).get("configs") or []
if len(names) == 1:
    print(reg.config_path(names[0])); sys.exit(0)
if not names:
    sys.exit(f"no workspace bound for {where} — run onboard, or pass --config-name")
sys.exit(f"workspace binds {len(names)} configs ({', '.join(names)}) — pass --config-name <ticket.config>")
PY
)" || { echo "merge_gate: cannot resolve the board config — refusing" >&2; exit 2; }
fi
[[ -f "$CONFIG" ]] || { echo "merge_gate: missing config $CONFIG — refusing" >&2; exit 2; }
cfg() { python3 -c "import json,sys;d=json.load(open(sys.argv[1]));exec(sys.argv[2])" "$CONFIG" "$1"; }

repo_arg=(); [[ -n "$REPO" ]] && repo_arg=(--repo "$REPO")
owner_repo="${REPO:-$(gh repo view --json nameWithOwner -q .nameWithOwner)}"

# 1. Head still matches what was reviewed?
actual_head="$(gh pr view "$PR" ${repo_arg[@]+"${repo_arg[@]}"} --json headRefOid -q .headRefOid)"
if [[ "$actual_head" != "$EXPECT_HEAD" ]]; then
  echo "merge_gate: head moved since review (reviewed $EXPECT_HEAD, now $actual_head) — refusing" >&2
  exit 6
fi

# 2. Human-gate policy: size + keywords (money/auth/schema). Skipped when a person already approved on the ticket.
if [[ -n "$HUMAN_OK" ]]; then
  echo "merge_gate: human approval recorded on the ticket, so the size and keyword policy is skipped for PR #$PR"
else
  auto_max="$(cfg "print(d.get('merge_policy',{}).get('auto_max_lines',400))")"
  changed="$(gh pr view "$PR" ${repo_arg[@]+"${repo_arg[@]}"} --json additions,deletions -q '.additions + .deletions')"
  if (( changed > auto_max )); then
    echo "human-gate: PR #$PR is $changed changed lines (> $auto_max) — please review and merge yourself" >&2
    exit 7
  fi
  kw=()
  while IFS= read -r k; do kw+=("$k"); done < <(cfg "[print(k) for k in d.get('merge_policy',{}).get('human_keywords',['money','auth','schema','migration','payment'])]")
  diff_body="$(gh pr diff "$PR" ${repo_arg[@]+"${repo_arg[@]}"} 2>/dev/null || true)"
  for k in ${kw[@]+"${kw[@]}"}; do
    if grep -qiE "$k" <<<"$diff_body"; then
      echo "human-gate: PR #$PR diff matches policy keyword '$k' — a person merges this one" >&2
      exit 7
    fi
  done
fi
# 3. verify_commands for this repo, run in the PR worktree. None configured → a person merges.
verify="$(python3 -c "import json,sys;print(json.load(open(sys.argv[1])).get('verify_commands',{}).get(sys.argv[2],''))" "$CONFIG" "$owner_repo")"
if [[ -z "$verify" ]]; then
  echo "human-gate: no verify_commands for $owner_repo in $CONFIG — add one, or a person merges this PR" >&2
  exit 7
fi
echo "merge_gate: running verify for $owner_repo in $DIR: $verify"
(cd "$DIR" && bash -c "$verify") || { echo "merge_gate: verify_commands FAILED — refusing merge" >&2; exit 1; }

# 4. Merge, pinned to the reviewed head.
body_arg=(); [[ -n "$BODY_FILE" ]] && body_arg=(--body-file "$BODY_FILE")
subj_arg=(); [[ -n "$SUBJECT" ]] && subj_arg=(--subject "$SUBJECT")
gh pr merge "$PR" ${repo_arg[@]+"${repo_arg[@]}"} --squash --match-head-commit "$EXPECT_HEAD" ${subj_arg[@]+"${subj_arg[@]}"} ${body_arg[@]+"${body_arg[@]}"}
echo "merge_gate: merge command issued for PR #$PR pinned to $EXPECT_HEAD — caller MUST confirm it landed"

# 5. Tidy up. Only when the merge really landed, and only the pack's own merged worktrees.
cleanup_merged_worktrees() {
  set +e +o pipefail  # best-effort: nothing in here may fail the merge
  local state url
  state="$(gh pr view "$PR" ${repo_arg[@]+"${repo_arg[@]}"} --json state -q .state 2>/dev/null || true)"
  if [[ "$state" != "MERGED" ]]; then
    echo "merge_gate: PR #$PR is '${state:-unknown}', not MERGED — skipping worktree cleanup"
    return 0
  fi
  if [[ -z "$MAIN" ]]; then
    echo "merge_gate: no local checkout at '$DIR' (pass --repo-dir) — skipping worktree cleanup"
    return 0
  fi
  url="$(git -C "$MAIN" config --get remote.origin.url 2>/dev/null || true)"
  if [[ "$url" != *"$owner_repo"* ]]; then
    echo "merge_gate: checkout at '$MAIN' is not $owner_repo — skipping worktree cleanup"
    return 0
  fi
  # Run from the main checkout: cleanup-wt never removes the worktree it runs in.
  (cd "$MAIN" && python3 "$PACK_DIR/hooks/cleanup-wt.py" --post-merge --managed-only) || true
}
cleanup_merged_worktrees
