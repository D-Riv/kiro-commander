#!/usr/bin/env python3
"""pr_watch.py — `kc watch`: tell me when the author pushes to a PR I reviewed, so I can run the re-review.
  kc watch                    watch every PR you have posted a review on (every 5 minutes) until you press Ctrl-C
  kc watch <pr url>...        also start watching these (a PR you reviewed by hand, or on another machine)
  kc watch --once             check once, print what changed, exit (for cron or a quick look)
  kc watch list | remove <pr url>
Only `kc review` (the review of someone else's PR) uses this. The pipeline's own tickets don't poll: their lanes hand off to each
other. `pr_review.py post` adds the PR to the list (~/.kiro/kiro-commander/pr-reviews/watch.json) with the commit you reviewed.
Each check compares the PR's live head with that commit. New commits: it prints what arrived, sends a macOS notification
(--no-notify to skip) and says to run `kc review <url>`; it tells you once per new head, not every poll. A PR that was merged or
closed is reported once and dropped. It only reads from GitHub (`gh`); it never starts an agent or posts anything. stdlib only.
"""
from __future__ import annotations
import argparse
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import pr_heads  # noqa: E402
import pr_review  # noqa: E402

MIN_INTERVAL = 30  # seconds: a floor so a typo can't hammer the GitHub API
DEFAULT_INTERVAL = 300


def path() -> Path:
    return pr_review.HOME / "watch.json"


def load() -> list[dict]:
    try:
        data = json.loads(path().read_text())
        return [e for e in data if isinstance(e, dict) and e.get("repo") and e.get("number")]
    except (OSError, json.JSONDecodeError):
        return []


def save(entries: list[dict]) -> None:
    p = path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(entries, indent=2))
    os.replace(tmp, p)  # a reader never sees half a file


def record(repo: str, number: str | int, head: str, round_: int) -> None:
    """Start (or update) watching a PR: `head` is the commit just reviewed. Called after a review is posted."""
    entries = [e for e in load() if not (e["repo"] == repo and str(e["number"]) == str(number))]
    entries.append({"repo": repo, "number": int(number), "head": head, "round": round_, "notified": ""})
    save(entries)


def forget(repo: str, number: str | int) -> bool:
    before = load()
    after = [e for e in before if not (e["repo"] == repo and str(e["number"]) == str(number))]
    save(after)
    return len(after) != len(before)


def poll(entries: list[dict], live=pr_heads.live, delta=pr_heads.delta) -> tuple[list[dict], list[dict]]:
    """(events, entries to keep). Events: {kind: moved|closed|error, ...}. `notified` stops the same new head being announced twice."""
    events, keep = [], []
    for e in entries:
        try:
            v = live(e["repo"], e["number"])
        except pr_heads.HeadsError as err:
            events.append({"kind": "error", "repo": e["repo"], "number": e["number"], "error": str(err)})
            keep.append(e)
            continue
        if v["state"] != "OPEN":
            events.append({"kind": "closed", "repo": e["repo"], "number": e["number"], "state": v["state"].lower()})
            continue  # merged or closed: nothing left to watch
        actual = v["headRefOid"]
        if actual != e["head"] and not actual.startswith(e["head"]) and e.get("notified") != actual:
            d = delta(e["repo"], e["head"], actual)
            events.append({"kind": "moved", "repo": e["repo"], "number": e["number"], "round": e.get("round", 1), "reviewed": e["head"], "now": actual,
                           "new_commits": d["new_commits"], "changed_files": d["changed_files"]})
            e = {**e, "notified": actual}
        keep.append(e)
    return events, keep


def applescript_quote(text: str) -> str:
    """Text for a double-quoted AppleScript string: PR commit titles are someone else's words, so nothing in them may break out."""
    clean = re.sub(r"[\x00-\x1f\x7f]", " ", text)
    return clean.replace("\\", "\\\\").replace('"', '\\"')[:200]


def notify(title: str, message: str) -> None:
    if sys.platform != "darwin" or not shutil.which("osascript"):
        return
    subprocess.run(["osascript", "-e", f'display notification "{applescript_quote(message)}" with title "{applescript_quote(title)}"'],
                   capture_output=True, timeout=10)


def describe(ev: dict) -> tuple[str, str]:
    where = f"{ev['repo']}#{ev['number']}"
    if ev["kind"] == "moved":
        what = "; ".join(ev["new_commits"][:3]) or "new commits (history may have been rewritten)"
        return (f"{where} has new commits since review round {ev['round']}",
                f"{what}. Re-review: kc review https://github.com/{ev['repo']}/pull/{ev['number']}")
    if ev["kind"] == "closed":
        return f"{where} was {ev['state']}", "No longer watching it."
    return f"{where}: could not check", ev["error"]


def run_once(do_notify: bool = True, out=print) -> int:
    entries = load()
    events, keep = poll(entries)
    if keep != entries:
        save(keep)
    for ev in events:
        title, msg = describe(ev)
        stamp = datetime.datetime.now().strftime("%H:%M:%S")
        out(f"[{stamp}] {'⚠' if ev['kind'] == 'error' else '🔔'} {title}\n           {msg}")
        if do_notify and ev["kind"] != "error":
            notify(title, msg)
    return len(events)


def pr_ref(text: str) -> tuple[str, str]:
    try:
        return pr_review.parse(text)
    except pr_review.PrError as e:
        raise SystemExit(f"watch: {e}")


def add_urls(urls: list[str]) -> None:
    have = {(e["repo"], str(e["number"])) for e in load()}
    for u in urls:
        repo, n = pr_ref(u)
        if (repo, n) in have:
            continue
        v = pr_heads.live(repo, int(n))
        if v["state"] != "OPEN":
            print(f"watch: {repo}#{n} is {v['state'].lower()}, not adding it")
            continue
        mine = pr_review.my_reviews(repo, n)
        reviewed = mine[-1]["state"] if mine else None
        # no review of mine yet: start from where the PR is now, so only later pushes are announced
        record(repo, n, reviewed["head"] if reviewed else v["headRefOid"], reviewed["round"] if reviewed else 0)
        print(f"watching {repo}#{n}" + (f" (you reviewed it, round {reviewed['round']})" if reviewed else " (from its current commit)"))


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("args", nargs="*", help="PR urls, or: list | remove <url>")
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--interval", type=int, default=DEFAULT_INTERVAL, help=f"seconds between checks (min {MIN_INTERVAL}, default {DEFAULT_INTERVAL})")
    ap.add_argument("--no-notify", action="store_true")
    a = ap.parse_args(argv)
    if a.args[:1] == ["list"]:
        for e in load():
            print(f"{e['repo']}#{e['number']}  round {e.get('round', 1)}  reviewed {e['head'][:9]}")
        return 0
    if a.args[:1] == ["remove"]:
        if len(a.args) != 2:
            ap.error("remove needs one PR url")
        repo, n = pr_ref(a.args[1])
        print("removed" if forget(repo, n) else "it was not on the list")
        return 0
    try:
        add_urls(a.args)
    except (pr_review.PrError, pr_heads.HeadsError) as e:
        print(f"watch: {e}", file=sys.stderr)
        return 2
    if not load():
        print("watch: nothing to watch yet. Review a PR with `kc review <url>` (it is added when you post), or `kc watch <pr url>`.")
        return 0
    if a.once:
        found = run_once(not a.no_notify)
        if not found:
            print("nothing new: " + ", ".join(f"{e['repo']}#{e['number']}" for e in load()))
        return 0
    interval = max(MIN_INTERVAL, a.interval)
    print(f"watching {len(load())} PR(s) every {interval}s; Ctrl-C to stop. `kc watch list` shows them.")
    try:
        while True:
            run_once(not a.no_notify)
            if not load():
                print("every PR you were watching is closed or merged; done.")
                return 0
            time.sleep(interval)
    except KeyboardInterrupt:
        print("\nstopped.")
        return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
