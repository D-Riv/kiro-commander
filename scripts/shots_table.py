#!/usr/bin/env python3
"""shots_table.py — the QA screenshot table a person reads on the PR: one row per variant, one column per view.
  shots_table.py --dir <published folder> --base <raw url prefix> [--matrix <enum_matrix file>] [--title T]
  shots_table.py --dir <shots folder> [--matrix F] --list      the file names the table would show (qa-shots.sh publishes only these)
Only frontend shots are shown, and only those that prove a variant: `variant-<field>-<value>` (every enum value and toggle
state), `update-<what>` (an update ticket's changed behaviour), and `default` (the component as filled from the story, shown
only when it has no variant at all). Strapi admin shots, steps like add or remove item, and pictures of other pages (an "existing
home" smoke check) are left out, and not even published: their tests still assert, they just don't need a picture. With --matrix the rows follow the schema's order and read "type: Icon copy left";
without it the label comes from the file name. stdlib only.
"""
from __future__ import annotations
import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import enum_matrix  # noqa: E402

VIEWS = enum_matrix.FRONTEND_VIEWPORTS
WIDTH = {"desktop": 360, "tablet": 240, "mobile": 160}
NAME = re.compile(r"^\d+-(?P<tag>.+?)-(?:frontend-)?(?P<view>" + "|".join(VIEWS) + r")\.png$")  # "-frontend-" is optional


def rows(files: list[str], matrix: dict | None) -> list[tuple[str, dict[str, str]]]:
    shots: dict[str, dict[str, str]] = {}
    order: list[str] = []
    named = [(f, NAME.match(f)) for f in sorted(files)]
    named = [(f, m) for f, m in named if m and "admin" not in m.group("tag")]
    component = [(f, m) for f, m in named if re.match(r"(variant|update)-|default$", m.group("tag"))]
    # A ticket without a playbook (a plain task) names its shots after what they show: show those, rather than nothing.
    for f, m in component or named:
        tag = m.group("tag")
        if tag not in shots:
            shots[tag] = {}
            order.append(tag)
        shots[tag][m.group("view")] = f
    labels: dict[str, str] = {}
    if matrix:
        known = []
        for fld in matrix.get("fields", []):
            for v in fld["values"]:
                tag = enum_matrix.slug(f"variant-{fld['field']}-{v}")
                labels[tag] = f"{fld['field'].replace('_', ' ')}: {v}"
                known.append(tag)
        order = [t for t in known if t in shots] + [t for t in order if t not in known]
    for t in order:
        if t not in labels:
            if t == "default":
                labels[t] = "default (story content)"
            elif t.startswith("update-"):
                labels[t] = "change: " + t[7:].replace("-", " ")
            elif t.startswith("variant-"):
                field, _, value = t[8:].partition("-")
                labels[t] = f"{field.replace('_', ' ')}: {value.replace('-', ' ')}"
            else:
                labels[t] = t.replace("-", " ").replace("_", " ")
    variant_rows = [t for t in order if t != "default"]
    keep = variant_rows or [t for t in order if t == "default"]
    return [(labels[t], shots[t]) for t in keep]


def render(files: list[str], base: str, matrix: dict | None, title: str) -> str:
    table = rows(files, matrix)
    if not table:
        raise SystemExit("shots_table: no variant, update or default frontend screenshots to show")
    first = "Variant" if any(re.match(r"(type|.+?): ", l) and not l.startswith("change") for l, _ in table) else "Shows"
    out = [title, "", f"| {first} | " + " | ".join(v.title() for v in VIEWS) + " |", "|---|" + "---|" * len(VIEWS)]
    for label, shots in table:
        cells = [f'<img src="{base}/{shots[v]}" width="{WIDTH[v]}">' if v in shots else "missing" for v in VIEWS]
        out.append(f"| {label.replace('|', chr(92) + '|')} | " + " | ".join(cells) + " |")
    return "\n".join(out) + "\n"


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dir", required=True)
    ap.add_argument("--base")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--matrix")
    ap.add_argument("--title", default="### QA evidence")
    a = ap.parse_args(argv)
    matrix = json.loads(Path(a.matrix).read_text()) if a.matrix else None
    if a.list:
        print("\n".join(f for _, shots in rows([p.name for p in Path(a.dir).glob("*.png")], matrix) for f in shots.values()))
        return 0
    if not a.base:
        ap.error("--base is required unless --list")
    sys.stdout.write(render([p.name for p in Path(a.dir).glob("*.png")], a.base.rstrip("/"), matrix, a.title))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
