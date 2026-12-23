#!/usr/bin/env python3
"""audit_bulk.py — the engine of `kc audit` when you pick several targets (or run `kc audit bulk`): audit them one by one.
Each target runs in its own non-interactive `cmdr-audit` session (a fresh one per target, so a long run never fills one chat), writes
its own log, and ends with a `KC-AUDIT-RESULT {json}` line that this script reads for the summary. A target that fails or times out is
recorded and the run moves on to the next. Ctrl-C stops the current agent and still writes the summary. Nothing is merged: every
agent only pushes its own `security-audit-…` branches and opens draft PRs. Runs live in ~/.kiro/kiro-commander/audits/<time>/
(a log per target and summary.md). stdlib only.
"""
from __future__ import annotations
import datetime as dt
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
RUNS = Path(os.environ.get("KC_AUDIT_DIR") or Path.home() / ".kiro" / "kiro-commander" / "audits")
KIRO = os.environ.get("KC_KIRO_CLI", "kiro-cli")
TIMEOUT = int(os.environ.get("KC_AUDIT_TIMEOUT", "5400"))  # 90 minutes per target
RESULT = re.compile(r"^KC-AUDIT-RESULT\s+(\{.*\})\s*$", re.M)
PR = re.compile(r"https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/pull/\d+")
TIERS = ("critical", "high", "medium", "low")
def parse_selection(text: str, count: int) -> list[int]:
    """'1,3,5-7' or 'all' as 1-based numbers, in the order given, no repeats. ValueError says what is wrong."""
    text = text.strip().lower()
    if text == "all":
        return list(range(1, count + 1))
    out: list[int] = []
    for part in filter(None, (p.strip() for p in text.split(","))):
        m = re.fullmatch(r"(\d+)(?:\s*-\s*(\d+))?", part)
        if not m:
            raise ValueError(f"'{part}' is not a number or a range like 5-7")
        lo, hi = int(m.group(1)), int(m.group(2) or m.group(1))
        if lo > hi or lo < 1 or hi > count:
            raise ValueError(f"'{part}' is outside 1-{count}")
        out += [n for n in range(lo, hi + 1) if n not in out]
    if not out:
        raise ValueError("pick at least one number")
    return out
def run_one(message: str, log: Path, timeout: int = TIMEOUT) -> int:
    with log.open("w") as f:
        try:
            return subprocess.run([KIRO, "chat", "--v3", "--agent", "cmdr-audit", "--no-interactive", message],
                                  stdout=f, stderr=subprocess.STDOUT, timeout=timeout).returncode
        except subprocess.TimeoutExpired:
            f.write(f"\n[audit_bulk] stopped after {timeout}s\n")
            return 124
def read_log(log: Path) -> dict:
    """The agent's own result line, else whatever PR links it printed."""
    try:
        text = log.read_text(errors="ignore")[-200000:]
    except OSError:
        return {}
    found = RESULT.findall(text)
    try:
        res = json.loads(found[-1]) if found else {}
    except json.JSONDecodeError:
        res = {}
    res = res if isinstance(res, dict) else {}
    if not res.get("prs"):
        res["prs"] = list(dict.fromkeys(PR.findall(text)))
    res["has_result"] = bool(found)
    return res
def row(item: dict, rc: int, res: dict, seconds: float) -> dict:
    f = res.get("findings") or {}
    status = "timed out" if rc == 124 else "ok" if rc == 0 and res.get("has_result") else "no result" if rc == 0 else f"failed ({rc})"
    return {"n": item["n"], "label": item["label"], "status": status, "minutes": round(seconds / 60), "prs": res.get("prs") or [],
            "found": " ".join(f"{t[0].upper()}{int(f.get(t) or 0)}" for t in TIERS), "fixed": res.get("fixed"), "not_fixed": res.get("not_fixed"),
            "not_run": res.get("not_run") or []}
def summary(rows: list[dict], skipped: list[dict]) -> str:
    lines = ["# Security audit run", "", "| # | Target | Result | Found | Fixed | Not fixed | Time | Pull requests |", "|---|---|---|---|---|---|---|---|"]
    for r in rows:
        lines.append(f"| {r['n']} | {r['label']} | {r['status']} | {r['found']} | {'' if r['fixed'] is None else r['fixed']} | "
                     f"{'' if r['not_fixed'] is None else r['not_fixed']} | {r['minutes']} min | {' '.join(r['prs']) or '—'} |")
    for r in rows:
        if r["not_run"]:
            lines += ["", f"**Not checked for {r['label']}:** " + "; ".join(r["not_run"])]
    if skipped:
        lines += ["", "**Not finished (stopped early):** " + ", ".join(i["label"] for i in skipped)]
    lines += ["", "Found: C critical, H high, M medium, L low. Nothing was merged: review the draft PRs on GitHub."]
    return "\n".join(lines) + "\n"
def run_bulk(items: list[dict], make_message, out=print, run_dir: Path | None = None) -> int:
    """Audit `items` one at a time. `make_message(item)` is the agent's first message. Returns 0 when every target gave a result."""
    run_dir = run_dir or RUNS / dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=True)
    rows: list[dict] = []
    pending = list(items)
    out(f"\nAuditing {len(items)} target(s) one by one. Logs and summary: {run_dir}\n")
    try:
        while pending:
            item = pending[0]
            out(f"[{len(rows) + 1}/{len(items)}] {item['label']} …")
            start = time.time()
            rc = run_one(make_message(item), run_dir / f"{item['n']:02d}-{item['slug']}.log")
            r = row(item, rc, read_log(run_dir / f"{item['n']:02d}-{item['slug']}.log"), time.time() - start)
            pending.pop(0)
            rows.append(r)
            out(f"      {r['status']} · found {r['found']} · {len(r['prs'])} PR(s) · {r['minutes']} min" + "".join(f"\n      {u}" for u in r["prs"]))
    except KeyboardInterrupt:
        out("\nStopped. Writing the summary so far.")
    text = summary(rows, pending)
    (run_dir / "summary.md").write_text(text)
    out("\n" + text + f"Saved: {run_dir / 'summary.md'}")
    return 0 if rows and not pending and all(r["status"] == "ok" for r in rows) else 1
