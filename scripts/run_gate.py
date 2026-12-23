#!/usr/bin/env python3
"""run_gate.py — keep a `run` going until it is really done, so a reply on the issue is never left unread.
  run_gate.py begin [--root DIR]      mark a run active for this workspace (`preflight.py --for run` does this for you)
  run_gate.py end   [--root DIR]      mark it finished (the queue drained, or `stop`); the stop hook then lets turns end
  run_gate.py status [--root DIR]
  run_gate.py stop-hook               the orchestrator agent's Stop hook (agents/kiro-commander.json); reads the event on stdin
Why: the orchestrator is a language model, and twice it ended its turn with "I'll wait for your reply" without running
`approval.py wait`, so the person's `approved` on the issue sat there unread. A Stop hook runs every time the agent tries to
finish a turn; when it prints {"decision": "block", "reason": …}, Kiro starts another turn with that reason
(https://kiro.dev/docs/hooks/types.md, Agent Stop). This hook, only while a run is active for the workspace:
  1. a person answered a gate (the plan, or the final approval) and nobody acted: block, saying exactly what to dispatch;
  2. a gate is still waiting for the person: poll the ticket itself (up to POLL_SECONDS, every 20 s), then block with what
     arrived, or after MAX_IDLE_ROUNDS quiet rounds let the turn end and say the run is parked;
  3. other tickets still have work (Backlog, In Progress, In Review, Security, QA): block, "carry on with the drain loop".
It never blocks the same thing more than MAX_REPEATS times in a row (a lane that can't progress must not loop forever), never
blocks when no run is active or the marker is older than MAX_AGE_HOURS, and any error lets the turn end (exit 0). stdlib only.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import approval  # noqa: E402
import build_mode  # noqa: E402
import config_paths as reg  # noqa: E402

BOARD = HERE / "board.py"
POLL_SECONDS = int(os.environ.get("KC_GATE_POLL_SECONDS", "540"))  # under the hook's 600 s timeout
POLL_EVERY = int(os.environ.get("KC_GATE_POLL_EVERY", "20"))
MAX_IDLE_ROUNDS = 3   # 3 quiet polls (about 27 minutes) and the run is parked for the person
MAX_REPEATS = 3       # the same nudge three times in a row and the agent is clearly stuck: let it stop
MAX_AGE_HOURS = 12
WORK = ("Backlog", "In Progress", "In Review", "Security", "QA")


def state_file(root: Path) -> Path:
    return reg.ROOT / "runs" / f"active-{reg.workspace_slug(root)}.json"


def load(root: Path) -> dict | None:
    try:
        st = json.loads(state_file(root).read_text())
    except (OSError, json.JSONDecodeError):
        return None
    if time.time() - st.get("since", 0) > MAX_AGE_HOURS * 3600:
        return None
    return st


def save(root: Path, st: dict) -> None:
    f = state_file(root)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_name(f.name + ".tmp")
    tmp.write_text(json.dumps(st))
    os.replace(tmp, f)


def begin(root: Path) -> None:
    save(root, {"root": str(root), "since": time.time(), "last": "", "repeats": 0, "idle": 0})


def end(root: Path) -> bool:
    try:
        state_file(root).unlink()
        return True
    except FileNotFoundError:
        return False


def board(*args: str) -> list | dict:
    p = subprocess.run([sys.executable, str(BOARD), *args], capture_output=True, text=True, timeout=120)
    if p.returncode != 0:
        raise RuntimeError(p.stderr.strip() or "board.py failed")
    return json.loads(p.stdout or "null")


def gates(tickets: list[dict], get_card) -> tuple[list[str], list[str], list[str]]:
    """(answered, waiting, other work) as human-readable lines, one per ticket."""
    answered, waiting, work = [], [], []
    for t in tickets:
        n, cfg, state = str(t.get("item_id")), t.get("config"), t.get("state")
        if state == "Human Review":
            v = approval.decide(get_card(cfg, n).get("updates") or [], "final")
            if v["state"] == "approved":
                answered.append(f"#{n} ({cfg}): the person replied `approved` to the final gate. Run pr_heads.py check {n}, post the ready-to-merge note, then merged.py check {n} (Done once a person has merged every PR). Never merge yourself.")
            elif v["state"] == "rejected":
                answered.append(f"#{n} ({cfg}): the person replied `not approved: {v['reason']}` at the final gate. Set it In Progress and dispatch cmdr-build to rebuild with that reason (check the four-build cap first).")
            else:
                waiting.append(f"#{n} ({cfg}) final approval")
            continue
        if state == "In Progress":
            card = get_card(cfg, n)
            m = build_mode.mode_for(card)
            if m["mode"] in ("build", "revise") and m.get("builds", 0) == 0 and m.get("revision"):
                what = "approved the plan" if m["mode"] == "build" else f"replied `not approved: {m['reason']}`"
                answered.append(f"#{n} ({cfg}): the person {what} (revision {m['revision'] - (m['mode'] == 'revise')}). Dispatch cmdr-build for #{n} now; build_mode.py says `{m['mode']}`.")
            elif m["mode"] == "wait":
                waiting.append(f"#{n} ({cfg}) plan revision {m['revision']}")
            else:
                work.append(f"#{n} ({cfg}) is In Progress")
            continue
        if state in WORK:
            work.append(f"#{n} ({cfg}) is in {state}")
    return answered, waiting, work


def decide(root: Path, st: dict, list_all, get_card, sleep=time.sleep, clock=time.monotonic) -> str | None:
    """The reason to keep the turn going, or None to let it end."""
    answered, waiting, work = gates(list_all(), get_card)
    if not answered and waiting:
        end_at = clock() + POLL_SECONDS
        while not answered and clock() < end_at:
            sleep(POLL_EVERY)
            answered, waiting, work = gates(list_all(), get_card)
    if answered:
        st["idle"] = 0
        reason = "A person answered on the board while you were idle:\n- " + "\n- ".join(answered)
    elif waiting:
        st["idle"] = st.get("idle", 0) + 1
        if st["idle"] > MAX_IDLE_ROUNDS:
            return None  # about half an hour of silence: the run is parked; `continue` or `kc run` resumes it
        reason = (f"Still waiting for the person on: {', '.join(waiting)} (checked for {POLL_SECONDS // 60} more minutes, round "
                  f"{st['idle']} of {MAX_IDLE_ROUNDS}). Do not end the turn yet: carry on with any other ticket that has work"
                  + (f" ({'; '.join(work)})" if work else "") + ", otherwise just end your turn again and the hook keeps checking."
                  + " After the last round, tell the person the run is parked and that `continue` resumes it.")
        if st["idle"] == MAX_IDLE_ROUNDS:
            reason += " This is the last round."
    elif work:
        reason = ("The run is still active and these tickets have work: " + "; ".join(work) + ". Continue the drain loop "
                  "(references/run.md, One cycle). If the person asked you to stop, run `python3 ~/.kiro/skills/kiro-commander/scripts/run_gate.py end` first.")
    else:
        end(root)  # nothing left for the run to do: the queue drained
        return None
    key = hashlib.sha1(reason.encode()).hexdigest()
    st["repeats"] = st.get("repeats", 0) + 1 if key == st.get("last") else 1
    st["last"] = key
    if st["repeats"] > MAX_REPEATS:
        return None
    return reason


def stop_hook(root: Path | None) -> int:
    try:
        if not root or not reg.load_bindings(root):
            return 0
        st = load(root)
        if st is None:
            return 0
        cfgs = []
        get_card = lambda cfg, n: board(*(["--config-name", cfg] if cfg else []), "get-card", n)  # noqa: E731
        reason = decide(root, st, lambda: board(*cfgs, "list-all"), get_card)
        if load(root) is not None:
            save(root, st)
        if reason:
            print(json.dumps({"decision": "block", "reason": reason}))
    except Exception as e:  # a broken hook must never trap the person in a loop
        print(f"run_gate: {e}", file=sys.stderr)
    return 0


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("cmd", choices=("begin", "end", "status", "stop-hook"))
    ap.add_argument("--root")
    a = ap.parse_args(argv)
    if a.cmd == "stop-hook":
        try:
            event = json.loads(sys.stdin.read() or "{}")
        except json.JSONDecodeError:
            event = {}
        start = Path(a.root or event.get("cwd") or os.getcwd())
        return stop_hook(reg.find_workspace_root(start))
    root = Path(a.root).resolve() if a.root else reg.find_workspace_root()
    if not root:
        print("run_gate: not inside an onboarded workspace", file=sys.stderr)
        return 2
    if a.cmd == "begin":
        begin(root)
        print(f"run marked active for {root}")
    elif a.cmd == "end":
        print("run marked finished" if end(root) else "no run was active")
    else:
        st = load(root)
        print(json.dumps(st or {"active": False}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
