#!/usr/bin/env python3
"""approval.py — the plan-approval gate: wait for the human's verdict on a ticket.

  approval.py [--config-name N | --config P] check <id> [--gate plan|final]
  approval.py [--config-name N | --config P] wait  <id> [--gate plan|final] [--timeout 1800] [--interval 20]

Two gates use the same verdict words. `plan` (default): the verdict is read from the ticket's comments AFTER the
newest plan comment (the one carrying the marker `kc-plan` or, on older tickets, `APPROVAL NEEDED`). `final`: the
human's last word after the code review scored 5/5 AND QA passed; the verdict is read after the newest QA handoff
whose result is `pass` (the one addressed to the person). The words are:
  a line that is exactly `approved`                       -> approved
  a comment whose first line starts `not approved` or `changes`
      (`not approved: <reason>`, `changes: <reason>`; the reason may continue on later lines)
                                                           -> rejected, with the reason
The newest verdict wins. Prints one JSON object {state: approved|rejected|pending, reason, revision}
where `revision` counts plan comments (1 = first plan). Exit: 0 approved · 4 rejected · 5 timed out
(still pending) · 2 board error. `wait` polls so the orchestrator resumes the moment you reply on
the ticket. stdlib only.
"""
from __future__ import annotations
import argparse, json, re, subprocess, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import handoff  # noqa: E402

BOARD = Path(__file__).resolve().parent / "board.py"
PLAN_MARKERS = ("kc-plan", "APPROVAL NEEDED")
MAX_REVISIONS = 3
_REJECT = re.compile(r"^\W*(not\s+approved|changes)\b[\s:,\-—]*(.*)$", re.I | re.S)


def _plain(body: str) -> str:
    return re.sub(r"<[^>]+>", "", body or "")


def _is_approved(body: str) -> bool:
    for line in _plain(body).splitlines():
        if line.strip().lstrip(">").strip().lstrip("*-").strip().strip(".!*").strip().lower() == "approved":
            return True
    return False


def _rejection(body: str) -> str | None:
    """The reason when the comment starts `not approved` / `changes`, else None."""
    text = _plain(body).strip().lstrip(">").strip()
    m = _REJECT.match(text)
    if not m:
        return None
    return m.group(2).strip() or "(no reason given)"


def _is_final_gate(body: str) -> bool:
    """QA passed on code that was reviewed 5/5: the ticket is waiting for the human."""
    h = handoff.parse(body)
    return bool(h and h.get("from") == "qa" and h.get("to") == "human" and h.get("result") == "pass")


def decide(updates: list[dict], gate: str = "plan") -> dict:
    raw = [u.get("body") or "" for u in updates]  # the marker is an HTML comment, so test it before stripping tags
    bodies = [_plain(b) for b in raw]
    plans = [i for i, b in enumerate(raw) if (_is_final_gate(b) if gate == "final" else any(m in b for m in PLAN_MARKERS))]
    revision = len(plans)
    start = plans[-1] + 1 if plans else 0
    verdict = {"state": "pending", "reason": "", "revision": revision}
    if gate == "final" and not plans:
        return verdict  # QA hasn't passed yet, so an early "approved" on the ticket means nothing
    for b in bodies[start:]:
        # a plan comment quotes "reply approved", never a bare line, so bot text can't approve
        reason = _rejection(b)
        if reason is not None:
            verdict.update(state="rejected", reason=reason)
        elif _is_approved(b):
            verdict.update(state="approved", reason="")
    if gate == "plan" and verdict["state"] == "rejected" and revision >= MAX_REVISIONS:
        verdict["reason"] += f"  [revision cap {MAX_REVISIONS} reached: set the ticket Blocked for a human]"
    return verdict


def fetch(cfg: list[str], item_id: str) -> list[dict]:
    p = subprocess.run([sys.executable, str(BOARD), *cfg, "get-card", str(item_id)], capture_output=True, text=True)
    if p.returncode != 0:
        sys.stderr.write(p.stderr)
        sys.exit(2)
    return json.loads(p.stdout or "{}").get("updates") or []


def wait(cfg, item_id, timeout, interval, fetch_fn=fetch, sleep=time.sleep, clock=time.monotonic, gate="plan") -> dict:
    end = clock() + timeout
    while True:
        v = decide(fetch_fn(cfg, item_id), gate)
        if v["state"] != "pending" or clock() >= end:
            return v
        sleep(min(interval, max(0, end - clock())))


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--config-name")
    ap.add_argument("--config")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("item_id")
    c.add_argument("--gate", choices=("plan", "final"), default="plan")
    w = sub.add_parser("wait")
    w.add_argument("item_id")
    w.add_argument("--gate", choices=("plan", "final"), default="plan")
    w.add_argument("--timeout", type=int, default=1800)
    w.add_argument("--interval", type=int, default=20)
    a = ap.parse_args(argv)
    cfg = (["--config-name", a.config_name] if a.config_name else []) + (["--config", a.config] if a.config else [])
    v = decide(fetch(cfg, a.item_id), a.gate) if a.cmd == "check" else wait(cfg, a.item_id, a.timeout, a.interval, gate=a.gate)
    print(json.dumps(v))
    return {"approved": 0, "rejected": 4}.get(v["state"], 5)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
