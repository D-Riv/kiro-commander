#!/usr/bin/env python3
"""dashboard.py — a live, self-contained HTML page of the run: which lane agent is on which
ticket and where each ticket is on Build → QA → Review.

  dashboard.py start [--config-name N] [--no-open]   start the updater in the background, open the page
  dashboard.py stop                                  stop the updater, leave a final static page
  dashboard.py event start|finish --card ID --lane build|qa|review [--summary TEXT]
                                                     tell the page an agent began / ended work (each lane calls this)
  dashboard.py render [--out PATH] [--config-name N | --config P]   one-off render (tests, debugging)

Data: `board.py list-all` (ticket states) + the newest handoff of each ticket in flight (parsed with
handoff.py from ONE `get-card`) + `stack.sh status` + the run's events.jsonl. The page embeds all of
it (no fetch, so it works from file://) and reloads itself every 5 s; the updater rewrites the file
every 10 s. "Working" = a lane's last event for the ticket is `start` with no later `finish`. Without
events the page still shows the stage from board state + handoffs. Only titles, lane summaries and
PR links reach the page, never ticket bodies or env. stdlib only. State: ~/.kiro/kiro-commander/{runs,dashboard}/.
"""
from __future__ import annotations
import argparse, datetime, html, json, os, re, signal, subprocess, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import approval  # noqa: E402
import handoff  # noqa: E402
from config_paths import ROOT  # noqa: E402

RUNS, OUT_DIR = ROOT / "runs", ROOT / "dashboard"
LANES = ("build", "qa", "review", "security")
STEPS = ("build", "review", "security", "qa", "you")  # code review comes before the end-to-end QA; you approve last
STEP_LABEL = {"build": "Build", "review": "Review", "security": "Security", "qa": "QA", "you": "You"}
COLUMNS = tuple((k, k) for k in ("Backlog", "In Progress", "In Review", "Security", "QA", "Human Review", "Blocked", "Done"))
INFLIGHT = ("In Progress", "In Review", "Security", "QA", "Human Review", "Blocked")
IDLE_EXIT_S = 15 * 60


def now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def run_dir() -> Path:
    cur = RUNS / "current"
    rid = cur.read_text().strip() if cur.exists() else ""
    if not rid:
        rid = "adhoc"
    d = RUNS / rid
    d.mkdir(parents=True, exist_ok=True)
    return d


# ── events ──────────────────────────────────────────────────────────────────
def add_event(kind: str, card: str, lane: str, summary: str = "") -> None:
    last = [e for e in read_events() if e["card"] == str(card) and e["lane"] == lane][-1:]
    if last and last[0]["event"] == kind and last[0].get("summary") == summary[:200]:
        return  # a lane and the orchestrator can both report the same finish
    ev = {"t": now_iso(), "event": kind, "card": str(card), "lane": lane, "summary": summary[:200]}
    with open(run_dir() / "events.jsonl", "a") as f:
        f.write(json.dumps(ev) + "\n")


def read_events() -> list[dict]:
    p = run_dir() / "events.jsonl"
    out = []
    for line in (p.read_text().splitlines() if p.exists() else []):
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(e, dict) and e.get("lane") in LANES and e.get("event") in ("start", "finish"):
            out.append(e)
    return out


def working_lane(events: list[dict], card: str) -> dict | None:
    """The lane's `start` event if the newest event for this ticket is a start, else None."""
    mine = [e for e in events if e.get("card") == str(card)]
    return mine[-1] if mine and mine[-1]["event"] == "start" else None


# ── stage logic (pure) ──────────────────────────────────────────────────────
def stages(state: str, hs: dict) -> dict:
    """step -> done | active | pending | blocked. The board state says where the ticket is (each lane sets it);
    for Blocked, the newest handoff says which step it stopped at."""
    st = {l: "pending" for l in STEPS}
    at = {"Backlog": None, "In Progress": 0, "In Review": 1, "Security": 2, "QA": 3, "Human Review": 4, "Done": 5}
    if state == "Blocked":
        newest = max(hs.values(), key=lambda h: h.get("at", ""), default=None)
        idx = ({"build": 1, "review": 2, "security": 3, "qa": 4}.get(newest["from"], 0) if newest else 0)
    else:
        idx = at.get(state)
    if idx is None:
        return st
    for i, step in enumerate(STEPS):
        st[step] = "done" if i < idx else "pending"
    if idx < len(STEPS):
        st[STEPS[idx]] = "blocked" if state == "Blocked" else "active"
    return st


def pr_links(hs: dict) -> list[tuple[str, str]]:
    out = []
    for r in (hs.get("build") or {}).get("repos") or []:
        repo, pr = str(r.get("repo", "")), r.get("pr")
        if re.fullmatch(r"[\w.-]+/[\w.-]+", repo) and isinstance(pr, int):
            out.append((f"{repo.split('/')[1]}#{pr}", f"https://github.com/{repo}/pull/{pr}"))
    return out


# ── data collection ─────────────────────────────────────────────────────────
def _py(args: list[str]) -> str:
    p = subprocess.run([sys.executable, *args], capture_output=True, text=True)
    return p.stdout if p.returncode == 0 else ""


def collect(cfg_args: list[str]) -> dict:
    cards = json.loads(_py([str(HERE / "board.py"), *cfg_args, "list-all"]) or "[]")
    events, details = read_events(), {}
    for c in cards:
        if c.get("state") not in INFLIGHT:
            continue
        cid = str(c.get("item_id") or c.get("number"))
        per = cfg_args or (["--config-name", c["config"]] if c.get("config") else [])
        full = json.loads(_py([str(HERE / "board.py"), *per, "get-card", cid]) or "{}")
        hs: dict = {}
        for u in sorted(full.get("updates") or [], key=lambda u: u.get("created_at") or ""):
            h = handoff.parse(u.get("body") or "")
            if h:
                hs[h["from"]] = h
        stack = subprocess.run(["bash", str(HERE / "stack.sh"), "status", "--name", cid],
                               capture_output=True, text=True).stdout
        ap = approval.decide(full.get("updates") or [])
        waiting = c.get("state") == "In Progress" and not hs and ap["state"] != "approved" and ap["revision"] > 0
        details[cid] = {"hs": hs, "approval": ap if waiting else None, "stack_up": "running" in stack, "work": working_lane(events, cid)}
    return {"cards": cards, "details": details, "events": events[-8:]}


# ── render (pure) ───────────────────────────────────────────────────────────
CSS = """:root{--bg:#f6f7f9;--card:#fff;--fg:#1d2330;--mut:#6b7385;--line:#dde1e8;--ok:#1f9d55;--act:#2f6fed;--bad:#d64545}
@media(prefers-color-scheme:dark){:root{--bg:#14171d;--card:#1c2029;--fg:#e6e9ef;--mut:#8f98aa;--line:#2b303c;--ok:#3ec27a;--act:#6c9bff;--bad:#ff7070}}
*{box-sizing:border-box}body{margin:0;font:14px/1.4 -apple-system,system-ui,sans-serif;background:var(--bg);color:var(--fg)}
header{padding:14px 20px;display:flex;justify-content:space-between;align-items:baseline;border-bottom:1px solid var(--line)}
h1{font-size:16px;margin:0}.mut{color:var(--mut);font-size:12px}
main{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;padding:16px 20px}
.col h2{font-size:12px;text-transform:uppercase;letter-spacing:.05em;color:var(--mut);margin:0 0 8px}
.card{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:10px;margin-bottom:8px}
.card.small{padding:6px 10px}.card a{color:inherit}.title{font-weight:600;word-break:break-word}
.steps{display:flex;gap:4px;margin:8px 0 4px}.step{flex:1;text-align:center;font-size:11px;padding:3px 0;border-radius:4px;border:1px solid var(--line);color:var(--mut)}
.step.done{background:var(--ok);border-color:var(--ok);color:#fff}.step.active{border-color:var(--act);color:var(--act)}
.step.blocked{border-color:var(--bad);color:var(--bad)}.step.working{background:var(--act);color:#fff;animation:p 1.2s ease-in-out infinite}
@keyframes p{50%{opacity:.45}}.who{font-size:12px}.dot{display:inline-block;width:8px;height:8px;border-radius:50%;background:var(--act);margin-right:6px;animation:p 1.2s infinite}
.ask{font-weight:600;color:var(--act)}code{background:var(--line);padding:0 3px;border-radius:3px}.bad{color:var(--bad)}.chips a,.chips span{font-size:11px;margin-right:8px}ul{margin:0;padding:0;list-style:none;font-size:12px}
footer{padding:0 20px 20px}"""


def _ago(t: str, now: datetime.datetime) -> str:
    try:
        s = int((now - datetime.datetime.fromisoformat(t)).total_seconds())
    except ValueError:
        return ""
    return f"{s}s" if s < 60 else f"{s // 60}m"


def render_html(data: dict, now: datetime.datetime | None = None, live: bool = True) -> str:
    esc = lambda s: html.escape(str(s), quote=True)  # noqa: E731
    now = now or datetime.datetime.now(datetime.timezone.utc)
    by_state: dict[str, list] = {k: [] for k, _ in COLUMNS}
    for c in data["cards"]:
        by_state.setdefault(c.get("state", "Backlog"), []).append(c)
    cols = []
    for key, label in COLUMNS:
        body = []
        for c in by_state.get(key, []):
            cid = str(c.get("item_id") or c.get("number") or "?")
            title = esc(c.get("name") or c.get("title") or "")
            url = c.get("url", "")
            head = f'#{esc(cid)} {title}'
            if url.startswith("https://"):
                head = f'<a href="{esc(url)}">{head}</a>'
            d = data["details"].get(cid)
            if not d:
                body.append(f'<div class="card small">{head}</div>')
                continue
            st, work = stages(key, d["hs"]), d["work"]
            steps = "".join(
                f'<div class="step {st[l]}{" working" if work and work["lane"] == l else ""}">{STEP_LABEL[l]}</div>'
                for l in STEPS)
            ap = d.get("approval")
            if work:
                who = f'<span class="dot"></span>cmdr-{esc(work["lane"])} working · {_ago(work["t"], now)}'
                if work.get("summary"):
                    who += f' · {esc(work["summary"])}'
            elif ap:
                who = (f'<span class="ask">👉 plan revision {ap["revision"]} needs your reply on the issue: '
                       f'<code>approved</code> or <code>not approved: why</code></span>' if ap["state"] == "pending"
                       else '<span class="mut">revising the plan after your feedback</span>')
            elif key == "Human Review":
                who = '<span class="ask">👉 ready for your final review: reply <code>approved</code> on the issue to merge, or <code>not approved: why</code></span>'
            elif key == "Blocked":
                who = '<span class="bad">blocked</span>'
            else:
                who = '<span class="mut">waiting for an agent</span>'
            newest = max(d["hs"].values(), key=lambda h: h.get("at", ""), default={})
            last = f'<div class="mut">last handoff {esc(newest["from"])}→{esc(newest.get("to", ""))}: {esc(str(newest.get("summary", ""))[:160])}</div>' if newest else ""
            score = (d["hs"].get("review") or {}).get("score")
            chips = (f'<span class="mut">review {int(score)}/5</span>' if isinstance(score, int) else "")
            chips += "".join(f'<a href="{esc(u)}">{esc(n)}</a>' for n, u in pr_links(d["hs"]))
            chips += '<span class="mut">stack up</span>' if d["stack_up"] else ""
            body.append(f'<div class="card"><div class="title">{head}</div><div class="steps">{steps}</div>'
                        f'<div class="who">{who}</div>{last}<div class="chips">{chips}</div></div>')
        cols.append(f'<section class="col"><h2>{esc(label)} · {len(by_state.get(key, []))}</h2>{"".join(body)}</section>')
    recent = "".join(
        f'<li class="mut">{esc(e["t"][11:19])} UTC · #{esc(e["card"])} cmdr-{esc(e["lane"])} {esc(e["event"])} {esc(e.get("summary", ""))}</li>'
        for e in reversed(data["events"]))
    refresh = '<meta http-equiv="refresh" content="5">' if live else ""
    status = f"live · updated {now.strftime('%H:%M:%S')} UTC" if live else "run ended · final snapshot"
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8">{refresh}'
            f'<meta name="viewport" content="width=device-width,initial-scale=1"><title>kiro-commander</title>'
            f'<style>{CSS}</style></head><body><header><h1>kiro-commander</h1><span class="mut">{status}</span></header>'
            f'<main>{"".join(cols)}</main><footer><ul>{recent}</ul></footer></body></html>')


def write_page(out: Path, data: dict, live: bool = True) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp")
    tmp.write_text(render_html(data, live=live))
    os.replace(tmp, out)  # atomic, so a reload never sees half a page


# ── lifecycle ───────────────────────────────────────────────────────────────
def pid_alive(pid: int) -> bool:
    try:
        if pid <= 0:
            return False
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def watch(cfg_args: list[str], out: Path) -> None:
    pidf, stopped, idle_since = OUT_DIR / "watch.pid", [False], time.time()
    pidf.write_text(str(os.getpid()))
    signal.signal(signal.SIGTERM, lambda *_: stopped.__setitem__(0, True))
    data: dict = {"cards": [], "details": {}, "events": []}
    while not stopped[0]:
        data = collect(cfg_args)
        write_page(out, data)
        if any(c.get("state") in ("In Progress", "In Review", "Security") for c in data["cards"]):
            idle_since = time.time()
        elif time.time() - idle_since > IDLE_EXIT_S:  # orchestrator forgot to stop us
            break
        for _ in range(20):  # 10 s, but wake promptly on SIGTERM
            if stopped[0]:
                break
            time.sleep(0.5)
    write_page(out, collect(cfg_args), live=False)
    if pidf.exists() and pidf.read_text().strip() == str(os.getpid()):
        pidf.unlink()


def start(cfg_args: list[str], do_open: bool) -> Path:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out, pidf = OUT_DIR / "index.html", OUT_DIR / "watch.pid"
    if pidf.exists() and pid_alive(int(pidf.read_text() or 0)):
        return out
    t0 = time.time()
    rid = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    (RUNS / rid).mkdir(parents=True, exist_ok=True)
    (RUNS / "current").write_text(rid)
    subprocess.Popen([sys.executable, str(Path(__file__).resolve()), *cfg_args, "watch"],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
    for _ in range(100):  # wait for the first fresh page, so `open` never shows a stale or missing one
        if out.exists() and out.stat().st_mtime >= t0:
            break
        time.sleep(0.2)
    else:
        sys.exit("dashboard: the updater produced no page within 20 s; run `dashboard.py render` to see why")
    if do_open and sys.platform == "darwin":
        subprocess.run(["open", str(out)])
    return out


def stop() -> None:
    pidf = OUT_DIR / "watch.pid"
    if pidf.exists():
        try:
            os.kill(int(pidf.read_text()), signal.SIGTERM)
        except (OSError, ValueError):
            pass


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--config-name")
    ap.add_argument("--config")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("start").add_argument("--no-open", action="store_true")
    sub.add_parser("stop")
    sub.add_parser("watch")
    e = sub.add_parser("event")
    e.add_argument("kind", choices=("start", "finish"))
    e.add_argument("--card", required=True)
    e.add_argument("--lane", required=True, choices=LANES)
    e.add_argument("--summary", default="")
    r = sub.add_parser("render")
    r.add_argument("--out", default=str(OUT_DIR / "index.html"))
    a = ap.parse_args(argv)
    cfg = (["--config-name", a.config_name] if a.config_name else []) + (["--config", a.config] if a.config else [])
    if a.cmd == "event":
        add_event(a.kind, a.card, a.lane, a.summary)
    elif a.cmd == "start":
        print(start(cfg, not a.no_open))
    elif a.cmd == "stop":
        stop()
    elif a.cmd == "watch":
        watch(cfg, OUT_DIR / "index.html")
    else:
        write_page(Path(a.out), collect(cfg))
        print(a.out)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
