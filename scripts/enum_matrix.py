#!/usr/bin/env python3
"""enum_matrix.py — every enum value and on/off toggle a component exposes in Strapi, and proof QA tested each one.
  enum_matrix.py matrix <Component|kebab> --strapi <repo dir> [--only f1,f2] [--file schema.json] [--out F]
      Reads the component's Strapi schema and prints (or writes) JSON: one entry per enumeration or boolean field, with its
      values listed so the DEFAULT COMES LAST (testing one field at a time then leaves it at its default for the next).
      --only limits it to the named fields (an update ticket: the enums the change touches).
  enum_matrix.py coverage --matrix F --shots DIR [--waive field=value:reason]... [--json]
      Checks the screenshots of a QA run: every value has a frontend shot at desktop, tablet and mobile, and every field has
      one Strapi admin shot. Exit 1 lists what is missing. A waiver needs a reason and is reported, never hidden.
The spec template names its shots `variant-<field>-<value>`; the slug rule here is the same as kc-helpers.ts shotPath().
Nested fields (inside a component, repeatable or not) are named `parent.child`, down to two levels. stdlib only.
"""
from __future__ import annotations
import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

FRONTEND_VIEWPORTS = ("desktop", "tablet", "mobile")  # kc-helpers.ts VIEWPORTS; Strapi admin shots are desktop only
TOGGLE = ("on", "off")
MAX_DEPTH = 2


class MatrixError(Exception):
    pass


def slug(text: str) -> str:
    """kc-helpers.ts shotPath(): tag.replace(/[^\\w-]+/g, '-'); JS \\w is ASCII only."""
    return re.sub(r"[^\w-]+", "-", text, flags=re.ASCII)


def _load(path: Path) -> dict:
    try:
        return json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as e:
        raise MatrixError(f"cannot read {path}: {e}")


def find_schema(strapi: Path, component: str) -> Path:
    import intake
    try:
        kebab = intake.names(component)[1]
    except intake.IntakeError as e:
        raise MatrixError(str(e))
    hits = sorted(p for p in (strapi / "src" / "components").glob(f"*/{kebab}.json"))
    if not hits:
        raise MatrixError(f"no Strapi component '{kebab}' under {strapi}/src/components/*/. Is that the Strapi repo, on the PR branch?")
    if len(hits) > 1:
        raise MatrixError(f"'{kebab}' exists in several categories: {', '.join(str(h.relative_to(strapi)) for h in hits)}. Pass --file <the one>")
    return hits[0]


def _label(name: str) -> str:
    return " ".join(re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|\d+", name.replace("_", " "))).lower()


def _default_last(values: list, default) -> list:
    return [v for v in values if v != default] + ([default] if default in values else [])


def _fields(strapi: Path, schema: dict, prefix: str, depth: int, repeatable: bool) -> list[dict]:
    out = []
    for name, attr in (schema.get("attributes") or {}).items():
        full = f"{prefix}{name}"
        kind = attr.get("type")
        if kind == "enumeration":
            values = [str(v) for v in attr.get("enum") or []]
            default = attr.get("default")
            default = str(default) if default is not None else None
            out.append({"field": full, "label_hint": _label(name), "kind": "enum", "values": _default_last(values, default),
                        "default": default, "nested": bool(prefix), "repeatable": repeatable})
        elif kind == "boolean":
            default = {True: "on", False: "off"}.get(attr.get("default"))
            out.append({"field": full, "label_hint": _label(name), "kind": "toggle", "values": _default_last(list(TOGGLE), default),
                        "default": default, "nested": bool(prefix), "repeatable": repeatable})
        elif kind == "component" and depth < MAX_DEPTH and "." in str(attr.get("component", "")):
            cat, _, child = attr["component"].partition(".")
            path = strapi / "src" / "components" / cat / f"{child}.json"
            if path.is_file():
                out += _fields(strapi, _load(path), f"{full}.", depth + 1, bool(attr.get("repeatable")))
    return out


def build(strapi: Path, component: str, only: list[str] | None = None, file: Path | None = None) -> dict:
    path = file or find_schema(strapi, component)
    fields = _fields(strapi, _load(path), "", 0, False)
    if only:
        known = {f["field"] for f in fields}
        unknown = [o for o in only if o not in known]
        if unknown:
            raise MatrixError(f"no enum or toggle named {', '.join(unknown)}; this component has: {', '.join(sorted(known)) or 'none'}")
        fields = [f for f in fields if f["field"] in only]
    for f in fields:
        if not f["values"]:
            raise MatrixError(f"{f['field']} is an enumeration with no values in {path.name}")
    return {"component": component, "schema": str(path), "only": only or None, "fields": fields}


def parse_waivers(items: list[str]) -> dict[tuple[str, str], str]:
    out = {}
    for w in items:
        m = re.fullmatch(r"([^=:]+)=([^:]+):(.+)", w.strip())
        if not m:
            raise MatrixError(f"waiver {w!r} must look like field=value:reason (a reason is required)")
        out[(m.group(1), m.group(2))] = m.group(3).strip()
    return out


def coverage(matrix: dict, shots: Path, waivers: dict[tuple[str, str], str] | None = None) -> dict:
    files = [p.name for p in shots.glob("*.png")] if shots.is_dir() else []
    waivers = waivers or {}
    known = {(f["field"], v) for f in matrix["fields"] for v in f["values"]}
    stray = [f"{k[0]}={k[1]}" for k in waivers if k not in known]
    if stray:
        raise MatrixError(f"waived but not in the matrix: {', '.join(stray)}")
    out = []
    for f in matrix["fields"]:
        missing, waived = [], {}
        for v in f["values"]:
            if (f["field"], v) in waivers:
                waived[v] = waivers[(f["field"], v)]
                continue
            tag = re.escape(slug("variant-%s-%s" % (f["field"], v)))
            lacking = [vp for vp in FRONTEND_VIEWPORTS if not any(re.fullmatch(r"\d+-%s-frontend-%s\.png" % (tag, vp), n) for n in files)]
            if lacking:
                missing.append(v if len(lacking) == len(FRONTEND_VIEWPORTS) else f"{v} (no {', '.join(lacking)} shot)")
        tags = [re.escape(slug("variant-%s-%s" % (f["field"], v))) for v in f["values"]]
        admin = any(re.fullmatch(r"\d+-%s-admin-published\.png" % t, n) for t in tags for n in files)
        out.append({"field": f["field"], "kind": f["kind"], "values": f["values"], "missing": missing, "waived": waived, "admin_shot": admin})
    ok = all(not x["missing"] and (x["admin_shot"] or set(x["waived"]) == set(x["values"])) for x in out)
    return {"ok": ok, "fields": out}


def report(cov: dict) -> str:
    lines = []
    for x in cov["fields"]:
        done = len(x["values"]) - len(x["missing"]) - len(x["waived"])
        mark = "✅" if not x["missing"] and (x["admin_shot"] or len(x["waived"]) == len(x["values"])) else "❌"
        lines.append(f"{mark} {x['field']} ({x['kind']}): {done}/{len(x['values'])} values shot at {'/'.join(FRONTEND_VIEWPORTS)}"
                     + ("" if x["admin_shot"] or len(x["waived"]) == len(x["values"]) else "; no Strapi admin shot"))
        lines += [f"     missing: {m}" for m in x["missing"]]
        lines += [f"     waived: {v}: {r}" for v, r in x["waived"].items()]
    lines.append("every enum value and toggle is covered." if cov["ok"] else "NOT covered: fix the spec (or waive with a reason) and re-run.")
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("matrix")
    m.add_argument("component")
    m.add_argument("--strapi", required=True)
    m.add_argument("--only")
    m.add_argument("--file")
    m.add_argument("--out")
    c = sub.add_parser("coverage")
    c.add_argument("--matrix", required=True)
    c.add_argument("--shots", required=True)
    c.add_argument("--waive", action="append", default=[])
    c.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "matrix":
            only = [x.strip() for x in a.only.split(",") if x.strip()] if a.only else None
            doc = build(Path(a.strapi).expanduser(), a.component, only, Path(a.file) if a.file else None)
            text = json.dumps(doc, indent=2)
            if a.out:
                Path(a.out).write_text(text + "\n")
            print(text if not a.out else f"{len(doc['fields'])} field(s), {sum(len(f['values']) for f in doc['fields'])} value(s) -> {a.out}")
            return 0
        cov = coverage(_load(Path(a.matrix)), Path(a.shots).expanduser(), parse_waivers(a.waive))
        print(json.dumps(cov, indent=2) if a.json else report(cov))
        return 0 if cov["ok"] else 1
    except MatrixError as e:
        print(f"enum_matrix: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
