#!/usr/bin/env python3
"""status.py — read-only live snapshot of the kiro-commander pipeline.

Ported from super-board's super-board-status.py (MIT © Eric Tech) to the
pluggable-board architecture. super-board read a GitHub Projects GraphQL query and
a dispatcher-written run manifest; this port reads the SAME data through the
provider-agnostic `board.py list-all`, so it renders identically for GitHub Issues
AND Monday — and it aggregates across every board the workspace binds.

It renders the 80-column Kanban + Workers / Block reasons / Recent / Health sections
defined in references/status.md. A model COULD hand-draw this, but the token-by-token
box drawing is slow and error-prone; this does it in one Python pass.

What it does:
  1. Run `board.py list-all` (aggregating every bound config) → tickets with a `state`.
  2. For Blocked tickets, run `board.py get-card` to read the newest comment's reason tag.
  3. Derive in-flight workers from the board itself (tickets in In Progress / In Review
     are the live lanes — there is no dispatcher manifest in this port).
  4. Print the locked template.

What it does NOT do:
  - Any board mutations (read-only verb).
  - Poll or wait for workers; it is a single snapshot you re-run.

stdlib only. Auth is the provider's (gh / MONDAY_API_TOKEN). Exit codes:
  0 ok   2 board error (not configured, auth, network — board.py already reported it)

Usage:
  python3 scripts/status.py [--config-name <name>]
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import unicodedata
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
except Exception:
    pass

SCRIPTS_DIR = Path(__file__).resolve().parent
BOARD = SCRIPTS_DIR / "board.py"

# Board lanes, left to right. Backlog and Done collapse to a line of numbers.
BOARD_ORDER: tuple[str, ...] = (
    "Backlog", "In Progress", "In Review", "Security", "QA", "Human Review", "Blocked", "Done",
)
COLLAPSED_TAIL = {
    "Backlog": "(queued, collapsed)",
    "Done": "(merged, collapsed)",
}
# Which lanes count as "a worker is on this ticket right now". Human Review is waiting on YOU, not a worker.
INFLIGHT_STATES = ("In Progress", "In Review", "Security", "QA")
LANE_GLYPH = {"In Progress": "🔨", "QA": "🧪", "In Review": "🔍", "Security": "🛡️", "Human Review": "👤"}
LANE_ROLE = {"In Progress": "Builder ", "QA": "Tester  ", "In Review": "Reviewer", "Security": "Security"}
# ───────────────────────────── pure render helpers ─────────────────────────────
# Control chars from board-controlled titles could redraw the frame — strip them.
_CTRL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")


def sanitize_title(s: str) -> str:
    return _CTRL_CHARS_RE.sub("", s or "")


def visual_width(s: str) -> int:
    w = 0
    for c in s:
        if unicodedata.category(c) == "Mn" or ord(c) == 0xFE0F:
            continue
        if unicodedata.east_asian_width(c) in ("W", "F"):
            w += 2
        elif ord(c) >= 0x2600:
            w += 2
        else:
            w += 1
    return w


def vpad(s: str, width: int) -> str:
    diff = width - visual_width(s)
    return s + (" " * diff) if diff > 0 else s


def truncate_to(s: str, width: int) -> str:
    if visual_width(s) <= width:
        return s
    out = ""
    for c in s:
        if visual_width(out + c) > width - 1:
            return out + "…"
        out += c
    return out


def box_top(label: str, count: int) -> str:
    head = f"┌─ {label:<11} [{count}] "
    fill = "─" * (80 - visual_width(head) - 1)
    return head + fill + "┐"


def box_bot() -> str:
    return "└" + ("─" * 78) + "┘"


def box_line(body: str) -> str:
    return f"│ {vpad(truncate_to(body, 76), 76)} │"


REASON_TABLE: list[tuple[str, str]] = [
    ("🛡", "dependency gate"),
    ("🔐", "missing creds"),
    ("💳", "quota / billing"),
    ("❓", "ambiguous AC"),
    ("⚙", "infra / tooling"),
]


def reason_for(body: str) -> tuple[str, str]:
    for em, txt in REASON_TABLE:
        if em in (body or ""):
            return em, txt
    return "🚫", "other"


# ───────────────────────────── board access ─────────────────────────────


def _board(args: list[str], config_name: str | None) -> str:
    """Run board.py and return stdout. On failure board.py already printed a clear
    message to stderr; we relay the exit code so the snapshot stops cleanly."""
    cmd = [sys.executable, str(BOARD)]
    if config_name:
        cmd += ["--config-name", config_name]
    cmd += args
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        sys.stderr.write(proc.stderr)
        sys.exit(2)
    return proc.stdout


def _card_number(card: dict) -> str:
    return str(card.get("item_id") or card.get("number") or "?")


def _card_title(card: dict) -> str:
    return sanitize_title(card.get("name") or card.get("title") or "")


# ───────────────────────────── sections ─────────────────────────────


def render_collapsed(label: str, items: list[dict]) -> list[str]:
    out = [box_top(label, len(items))]
    if not items:
        out.append(box_line("(empty)"))
    else:
        nums = [f"#{_card_number(x)}" for x in items]
        tail = "   " + COLLAPSED_TAIL[label]
        accum: list[str] = []
        for i, x in enumerate(nums):
            remaining = len(nums) - i - 1
            proposed = " ".join(accum + [x]) + (f" … +{remaining} more" if remaining else "") + tail
            if visual_width(proposed) > 76:
                break
            accum.append(x)
        remaining = len(nums) - len(accum)
        out.append(box_line(" ".join(accum) + (f" … +{remaining} more" if remaining else "") + tail))
    out.append(box_bot())
    return out


def render_kanban(by_state: dict[str, list[dict]], reason_glyph) -> list[str]:
    lines: list[str] = []
    for label in BOARD_ORDER:
        items = by_state.get(label, [])
        if label in COLLAPSED_TAIL:
            lines += render_collapsed(label, items)
            continue
        lines.append(box_top(label, len(items)))
        if not items:
            lines.append(box_line("(empty)"))
        for it in items:
            n = _card_number(it)
            title = _card_title(it)
            if label == "Blocked":
                lines.append(box_line(f"{reason_glyph(n)} #{n}  {title}"))
            else:
                lines.append(box_line(f"{LANE_GLYPH.get(label, '  ')} #{n}  {title}"))
        lines.append(box_bot())
    return lines


# ───────────────────────────── main ─────────────────────────────


def main(argv: list[str]) -> int:
    config_name = None
    if argv and argv[0] == "--config-name":
        if len(argv) < 2:
            sys.stderr.write("usage: status.py [--config-name <name>]\n")
            return 2
        config_name = argv[1]

    cards = json.loads(_board(["list-all"], config_name) or "[]")

    # Group by lane. A ticket without a `state` (shouldn't happen) lands in Backlog.
    by_state: dict[str, list[dict]] = {s: [] for s in BOARD_ORDER}
    for c in cards:
        by_state.setdefault(c.get("state", "Backlog"), []).append(c)
    for s in by_state:
        by_state[s].sort(key=lambda x: str(_card_number(x)), reverse=True)

    # Blocked reason tags: newest comment per blocked ticket.
    reasons: dict[str, str] = {}
    for it in by_state.get("Blocked", []):
        reasons[_card_number(it)] = _board_getcard(it, config_name)

    def reason_glyph(n: str) -> str:
        return reason_for(reasons.get(n, ""))[0]

    # ── header ──
    boards_bound = sorted({c.get("config", "?") for c in cards}) or ([config_name] if config_name else ["(none)"])
    total = len(cards)
    print(f"📊 kiro-commander · {total} ticket(s) across {len(boards_bound)} board(s)")
    print("─" * 80)
    print(f"boards: {', '.join(boards_bound)}")
    print()

    # ── kanban ──
    print("\n".join(render_kanban(by_state, reason_glyph)))

    # ── workers (derived from the board — in-flight lanes) ──
    inflight = [(s, c) for s in INFLIGHT_STATES for c in by_state.get(s, [])]
    print()
    print("▎Workers  (from board state)")
    if not inflight:
        print("   (idle — no ticket in In Progress, In Review or QA)")
    else:
        for state, c in inflight:
            print(f"   {LANE_GLYPH[state]} {LANE_ROLE[state]}  #{_card_number(c)}  {state}  ·  {_card_title(c)}")

    # ── block reasons ──
    print()
    print("▎Block reasons")
    blockers = by_state.get("Blocked", [])
    if not blockers:
        print("   (none)")
    else:
        groups: dict[str, dict] = {}
        for it in blockers:
            em, txt = reason_for(reasons.get(_card_number(it), ""))
            g = groups.setdefault(em, {"text": txt, "issues": []})
            g["issues"].append(f"#{_card_number(it)}")
        for em, g in sorted(groups.items(), key=lambda kv: -len(kv[1]["issues"])):
            print(f"   {em} ×{len(g['issues'])}  {g['text']:<18}  {', '.join(g['issues'])}")

    # ── health ──
    print()
    print("▎Health")
    counts = {s: len(by_state.get(s, [])) for s in BOARD_ORDER}
    ready = counts["Backlog"]
    active = len(inflight)
    blocked = counts["Blocked"]
    done = counts["Done"]
    waiting = counts["Human Review"]
    state = "idle" if active == 0 else f"{active} in flight"
    print(f"   queue: {ready} ready    in flight: {active}    awaiting you: {waiting}    blocked: {blocked}    done: {done}    ({state})")
    print("   note: `run` streams each lane live in the terminal; re-run status for a fresh snapshot.")

    return 0


def _board_getcard(card: dict, default_config: str | None) -> str:
    """Newest comment/update body for a blocked ticket, for reason-tag extraction.
    Targets the ticket's own board (its `config` tag) when the workspace binds many."""
    cfg_name = card.get("config") or default_config
    out = _board(["get-card", str(card.get("item_id") or card.get("number"))], cfg_name)
    try:
        data = json.loads(out)
    except json.JSONDecodeError:
        return ""
    updates = data.get("updates") or []
    if not updates:
        return ""
    # Newest last (both providers return ascending created_at where available).
    def _key(u):
        return u.get("created_at") or u.get("createdAt") or ""
    newest = sorted(updates, key=_key)[-1]
    return newest.get("body") or ""


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
