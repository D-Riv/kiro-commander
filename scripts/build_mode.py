#!/usr/bin/env python3
"""build_mode.py — which pass is the Build lane on? A fresh Build agent has no memory, so it asks the ticket.
  build_mode.py [--config-name N | --config P] <item_id>
Prints JSON {mode, reason, ...} and exits 0:
  plan     the ticket's playbook has an approval gate and no plan is posted yet: write the plan, post it, stop
  wait     a plan is posted and nobody has answered: do nothing, report "awaiting approval", stop
  revise   the person replied `not approved: <reason>`: revise the plan (reason is included), post it, stop
  build    no gate, or the plan is approved, and nothing was built yet: build (reuse any worktree/branch/PR from a crashed try)
  rebuild  a build handoff already exists: Review, QA or the person sent it back: fix what they said
  blocked  the ticket names a playbook that does not exist
`rebuild` wins over everything else because a `not approved` written after QA's pass is the final gate's rejection,
not a plan rejection. A playbook has a gate when its playbook.json says `"plan_gate": true`. stdlib only.
"""
from __future__ import annotations
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import approval  # noqa: E402
import handoff  # noqa: E402
import playbooks  # noqa: E402

BOARD = HERE / "board.py"


def playbook_of(spec: str) -> str | None:
    m = re.search(r"^\s*playbook:\s*([a-z0-9][a-z0-9-]*)", spec or "", re.M)
    return m.group(1) if m else None


def mode_for(card: dict, playbooks_dir: Path = playbooks.PLAYBOOKS) -> dict:
    updates = card.get("updates") or []
    builds = sum(1 for u in updates if (h := handoff.parse(u.get("body") or "")) and h["from"] == "build")
    name = playbook_of(card.get("spec") or "")
    manifest = None
    if name:
        manifest, problems = playbooks.load(playbooks_dir / playbooks.resolve(name))
        if manifest is None:
            return {"mode": "blocked", "reason": f"the ticket names playbook '{name}' but it does not exist ({'; '.join(problems)})", "playbook": name}
        if manifest.get("runner") == "agent":
            return {"mode": "blocked", "reason": f"playbook '{name}' is not a ticket playbook: it runs in its own agent (`{manifest.get('command')}`)", "playbook": name}
    base = {"playbook": playbooks.resolve(name) if name else None, "builds": builds}
    if builds:
        return {**base, "mode": "rebuild", "reason": f"this ticket was built {builds} time(s) already: read the newest handoff addressed to build"}
    if not (manifest or {}).get("plan_gate"):
        return {**base, "mode": "build", "reason": "no approval gate on this ticket's playbook" if name else "a plain ticket: no playbook, no gate"}
    verdict = approval.decide(updates, "plan")
    if not verdict["revision"]:
        return {**base, "mode": "plan", "reason": "no plan is posted yet", "revision": 1}
    if verdict["state"] == "approved":
        return {**base, "mode": "build", "reason": f"plan revision {verdict['revision']} is approved", "revision": verdict["revision"]}
    if verdict["state"] == "rejected":
        return {**base, "mode": "revise", "reason": verdict["reason"], "revision": verdict["revision"] + 1}
    return {**base, "mode": "wait", "reason": f"plan revision {verdict['revision']} is waiting for the person's reply", "revision": verdict["revision"]}


def fetch_card(cfg: list[str], item_id: str) -> dict:
    p = subprocess.run([sys.executable, str(BOARD), *cfg, "get-card", str(item_id)], capture_output=True, text=True)
    if p.returncode != 0:
        sys.stderr.write(p.stderr)
        sys.exit(2)
    return json.loads(p.stdout or "{}")


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--config-name")
    ap.add_argument("--config")
    ap.add_argument("item_id")
    a = ap.parse_args(argv)
    cfg = (["--config-name", a.config_name] if a.config_name else []) + (["--config", a.config] if a.config else [])
    print(json.dumps(mode_for(fetch_card(cfg, a.item_id)), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
