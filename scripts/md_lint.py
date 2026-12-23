#!/usr/bin/env python3
"""md_lint.py — is this markdown going to look right on GitHub? Every comment and issue body the pipeline writes goes through it.
  md_lint.py check [file|-] [--strict]     prints problems; exit 1 on an error (with --strict, on a warning too)
ERRORS are things that break the rendering or the platform: an unclosed code fence, a table whose rows have a different number of
cells than its header (GitHub then shows plain text), HTML that GitHub strips or that could run (script, iframe, style, on*= handlers,
javascript: links), or a body over GitHub's 65,536-character limit.
WARNINGS are things that make it hard to read: a heading, table, list or code block that runs straight on from the paragraph above,
a heading level skipped (## then ####), more than one `#` title, a table cell over 300 characters, a line of 3+ arrows chained together.
Used by `board.py comment` (github provider: errors refuse the post), by note.py, and by tests/test_markdown.py over every producer.
stdlib only.
"""
from __future__ import annotations
import argparse
import re
import sys

MAX_CHARS = 65000
ALLOWED_TAGS = {"details", "summary", "sub", "sup", "br", "img", "kbd", "hr", "a", "b", "i", "em", "strong", "p", "code", "pre"}
TAG = re.compile(r"<(/?)([A-Za-z][A-Za-z0-9-]*)([^<>]*?)(/?)>")
FENCE = re.compile(r"^(\s{0,3})(`{3,}|~{3,})(.*)$")
HEADING = re.compile(r"^(#{1,6})\s+\S")
SEPARATOR = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$")
LIST_ITEM = re.compile(r"^\s{0,3}([-*+]|\d{1,9}[.)])\s+\S")
ARROWS = re.compile(r"(→|->|=>).*(→|->|=>).*(→|->|=>)")


def cells(row: str) -> int:
    """Number of cells in a table row. GitHub splits on every pipe that is not escaped as \\|, even one inside `code`."""
    text = row.strip().replace("\\|", "x")
    if text.startswith("|"):
        text = text[1:]
    if text.endswith("|"):
        text = text[:-1]
    return text.count("|") + 1


def lint(text: str) -> dict:
    errors: list[str] = []
    warnings: list[str] = []
    if len(text) > MAX_CHARS:
        errors.append(f"{len(text)} characters: GitHub refuses a comment or issue body over 65,536")
    lines = text.splitlines()
    fence: tuple[str, int, int] | None = None  # (char, length, opened on line)
    last_level = 0
    titles = 0
    table_cols: int | None = None
    prev = ""  # the previous line (outside code), "" when blank
    for n, line in enumerate(lines, 1):
        m = FENCE.match(line)
        if fence:
            if m and m.group(2)[0] == fence[0] and len(m.group(2)) >= fence[1] and not m.group(3).strip():
                fence = None
                prev = "```"
            continue
        if m:
            if prev and not HEADING.match(prev) and prev != "```" and not prev.startswith("<") and not LIST_ITEM.match(prev):
                warnings.append(f"line {n}: a code block runs on from the line above; add a blank line before it")
            fence = (m.group(2)[0], len(m.group(2)), n)
            table_cols = None
            prev = line
            continue
        stripped = line.strip()
        h = HEADING.match(line)
        if h:
            level = len(h.group(1))
            titles += level == 1
            if last_level and level > last_level + 1:
                warnings.append(f"line {n}: heading jumps from level {last_level} to {level}")
            last_level = level
            if prev and not prev.startswith("<!--") and prev != "---":
                warnings.append(f"line {n}: a heading runs on from the line above; add a blank line before it")
        # tables: a header row followed by a separator row, then rows of the same width
        if stripped.startswith("|"):
            nxt = lines[n].strip() if n < len(lines) else ""
            if table_cols is None and SEPARATOR.match(nxt) and nxt.startswith(("|", "-", ":")):
                table_cols = cells(stripped)
                if prev and not HEADING.match(prev) and not prev.startswith("<"):
                    warnings.append(f"line {n}: a table runs on from the line above; add a blank line before it")
            elif table_cols is None:
                errors.append(f"line {n}: a table row with no header and separator row (|---|---|) above it, so GitHub shows it as plain text")
            elif SEPARATOR.match(stripped):
                if cells(stripped) != table_cols:
                    errors.append(f"line {n}: the separator row has {cells(stripped)} cells but the header has {table_cols}")
            elif cells(stripped) != table_cols:
                errors.append(f"line {n}: this table row has {cells(stripped)} cells but the header has {table_cols}; an extra or missing `|` (use `\\|` for a literal pipe)")
            for c in stripped.split("|"):
                if len(c) > 300:
                    warnings.append(f"line {n}: a table cell is {len(c)} characters; long text reads better below the table")
                    break
        else:
            table_cols = None
            if stripped and LIST_ITEM.match(line) and prev and not LIST_ITEM.match(prev) and not HEADING.match(prev) and not prev.startswith(("<", "  ")) and prev != "```":
                warnings.append(f"line {n}: a list runs on from the line above; add a blank line before it")
        if ARROWS.search(line) and not stripped.startswith("|") and "`" not in line:
            warnings.append(f"line {n}: steps chained with arrows; put one step per line")
        prev = stripped
    if fence:
        errors.append(f"line {fence[2]}: the code block opened here is never closed")
    outside = re.sub(r"```.*?```", "", re.sub(r"<!--.*?-->", "", text, flags=re.S), flags=re.S)
    outside = re.sub(r"`[^`\n]*`", "", outside)
    for m in TAG.finditer(outside):
        name, attrs = m.group(2).lower(), m.group(3)
        if name not in ALLOWED_TAGS:
            errors.append(f"HTML tag <{name}> is not allowed (GitHub strips it, or it could run); use markdown")
        elif re.search(r"\son\w+\s*=|javascript:", attrs, re.I):
            errors.append(f"<{name}> has a script handler or javascript: link")
    if titles > 1:
        warnings.append(f"{titles} top-level `#` titles; use one, then `##` sections")
    return {"errors": errors, "warnings": warnings}


def report(res: dict) -> str:
    return "\n".join([f"✗ {e}" for e in res["errors"]] + [f"⚠ {w}" for w in res["warnings"]]) or "✓ clean"


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("file", nargs="?", default="-")
    c.add_argument("--strict", action="store_true")
    a = ap.parse_args(argv)
    res = lint(sys.stdin.read() if a.file == "-" else open(a.file).read())
    print(report(res))
    return 1 if res["errors"] or (a.strict and res["warnings"]) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
