#!/usr/bin/env python3
"""note.py — every comment on a ticket that is not a handoff or a plan: blocked, sent back, stopped, capped, or a plain note.
  note.py [--config-name N | --config P] post   <item_id> --kind blocked|moved|stopped|capped|conflict|info --title T [options]
  note.py                                      render <item_id> ...                      the same, printed instead of posted
Options: --why "<one sentence: what happened>"  --next "<what a person should do>"  --detail "<a bullet>" (repeatable, max 8)
         --log <file|->  (the last 40 lines go in a folded block; tokens and passwords are masked)
One layout for all of them, so a person scanning a ticket sees the same shape every time:
  ## ⛔ Blocked: <title>  ·  > <why>  ·  **What to do:** <next>  ·  bullets  ·  folded log  ·  a small footer
`blocked` and `capped` need --why and --next: a ticket parked for a person has to say what the person should do. The comment is
checked with md_lint.py before it is posted. Logs are masked best-effort (common token shapes), never trust a log to be clean.
stdlib only.
"""
from __future__ import annotations
import argparse
import datetime
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import md_lint  # noqa: E402

BOARD = HERE / "board.py"
KINDS = {"blocked": ("⛔", "Blocked"), "moved": ("🔄", "Sent back to Review"), "stopped": ("⏸", "Stopped"),
         "capped": ("🛑", "Stopped after four builds"), "conflict": ("🔀", "Merge conflict"), "info": ("ℹ️", "Note")}
NEEDS_NEXT = ("blocked", "capped")
LOG_LINES = 40
ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
SECRET = re.compile(r"(?i)((?:token|secret|password|passwd|api[_-]?key|authorization|auth)\w*\s*[=:]\s*)(?:bearer\s+)?\S+")
SHAPES = re.compile(r"(gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|npm_[A-Za-z0-9]{20,}|xox[abpr]-[A-Za-z0-9-]{10,}|sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|eyJ[A-Za-z0-9_-]{15,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{5,})")


class NoteError(ValueError):
    pass


def one_line(name: str, text: str | None, limit: int, required: bool = False) -> str:
    t = " ".join((text or "").split())
    if required and not t:
        raise NoteError(f"{name} is required")
    if len(t) > limit:
        raise NoteError(f"{name} is {len(t)} characters; keep it under {limit} (put the rest in --detail or --log)")
    return t


def mask(line: str) -> str:
    return SHAPES.sub("***", SECRET.sub(r"\1***", line))


def tail(log: str) -> str:
    lines = [mask(ANSI.sub("", l))[:240] for l in log.splitlines() if l.strip()][-LOG_LINES:]
    return "\n".join(lines)


def fenced(text: str) -> str:
    """A code block that the text inside cannot close early."""
    longest = max([len(m) for m in re.findall(r"`+", text)] + [2])
    fence = "`" * (longest + 1)
    return f"{fence}text\n{text}\n{fence}"


def render(kind: str, item_id: str, title: str, why: str | None = None, nxt: str | None = None, details: list[str] | None = None,
           log: str | None = None, now: datetime.datetime | None = None) -> str:
    if kind not in KINDS:
        raise NoteError(f"--kind must be one of {', '.join(KINDS)}")
    icon, label = KINDS[kind]
    title = one_line("--title", title, 90, required=True)
    why = one_line("--why", why, 300, required=kind in NEEDS_NEXT)
    nxt = one_line("--next", nxt, 300, required=kind in NEEDS_NEXT)
    details = [one_line("--detail", d, 300, required=True) for d in details or []]
    if len(details) > 8:
        raise NoteError("at most 8 --detail bullets; put long output in --log")
    out = [f"## {icon} {label}: {title}"]
    if why:
        out.append(f"> {why}")
    if nxt:
        out.append(f"**What to do:** {nxt}")
    if details:
        out.append("\n".join(f"- {d}" for d in details))
    body = tail(log or "")
    if body:
        out.append(f"<details><summary>Last {min(LOG_LINES, len(body.splitlines()))} log lines</summary>\n\n{fenced(body)}\n\n</details>")
    stamp = (now or datetime.datetime.now(datetime.timezone.utc)).strftime("%Y-%m-%d %H:%M UTC")
    out.append(f"<sub>kc-note {kind} · ticket #{item_id} · {stamp}</sub>")
    text = "\n\n".join(out) + "\n"
    res = md_lint.lint(text)
    if res["errors"]:
        raise NoteError("the comment would not render on GitHub: " + "; ".join(res["errors"]))
    return text


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--config-name")
    ap.add_argument("--config")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("post", "render"):
        s = sub.add_parser(name)
        s.add_argument("item_id")
        s.add_argument("--kind", required=True, choices=list(KINDS))
        s.add_argument("--title", required=True)
        s.add_argument("--why")
        s.add_argument("--next", dest="nxt")
        s.add_argument("--detail", action="append", default=[])
        s.add_argument("--log", help="a file, or - for stdin")
    a = ap.parse_args(argv)
    try:
        log = sys.stdin.read() if a.log == "-" else (Path(a.log).read_text(errors="replace") if a.log else None)
        text = render(a.kind, a.item_id, a.title, a.why, a.nxt, a.detail, log)
    except (NoteError, OSError) as e:
        print(f"note: {e}", file=sys.stderr)
        return 2
    if a.cmd == "render":
        sys.stdout.write(text)
        return 0
    cfg = (["--config-name", a.config_name] if a.config_name else []) + (["--config", a.config] if a.config else [])
    p = subprocess.run([sys.executable, str(BOARD), *cfg, "comment", str(a.item_id), text], capture_output=True, text=True)
    if p.returncode != 0:
        print(f"note: board.py comment failed: {p.stderr.strip()}", file=sys.stderr)
        return 2
    print(f"posted a {a.kind} note on #{a.item_id}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
