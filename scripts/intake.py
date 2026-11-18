#!/usr/bin/env python3
"""intake.py — turn a Storybook URL (or component name) into a ready `multi-tenant-component` card.

  intake.py resolve <url|Name> [--tenant aplus|primax|primax,aplus] [--storybook DIR]
      JSON: tenant, component (real PascalCase), source folder, and the files to read.
  intake.py draft   <url|Name> [--tenant …] [--ac "extra criterion"]… [--create] [--force] [--config-name N]
      prints the card (title + body). With --create it files it on the board via board.py.

The Storybook story id lowercases the name (`tenants-advisors-plus-components-featurecards--default`),
so the real name is looked up in the component folders under `<storybook>/src/components/molecules/`.
--create refuses when any board already has a card for the component (use --force to override).
Nothing else is guessed: an unknown or ambiguous name exits 2 with the candidates. stdlib only.
"""
from __future__ import annotations
import argparse, json, re, subprocess, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config_paths as reg  # noqa: E402

BOARD = Path(__file__).resolve().parent / "board.py"
TENANTS = {"aplus": ("advisors-plus", "Advisors Plus"), "primax": ("primax", "Primax")}
BASE_AC = (
    "Editor can add {c} to a page in Strapi and fill every field",
    "The published page renders it on the {t} frontend (visible, not blank, no console errors)",
    "Editing a text field and switching each variant in Strapi is reflected on the frontend",
)


class IntakeError(Exception):
    pass


def tenant_from_url(text: str) -> tuple[str | None, str]:
    """(tenant, slug) from a story id/URL; (None, text) when it isn't one."""
    m = re.search(r"(?:id=|/story/|/docs/)(tenants-(?:advisors-plus|primax)-[a-z0-9-]+)", text.lower())
    if not m:
        return None, text
    sid = m.group(1).split("--")[0]
    tenant = "aplus" if sid.startswith("tenants-advisors-plus-") else "primax"
    slug = sid.split("tenants-advisors-plus-" if tenant == "aplus" else "tenants-primax-", 1)[1]
    slug = re.sub(r"^components-", "", slug)
    return tenant, slug.replace("-", "")


def find_component(sb: Path, tenant: str, slug: str) -> Path:
    base = sb / "src" / "components" / "molecules" / TENANTS[tenant][0]
    if not base.is_dir():
        raise IntakeError(f"no folder {base}")
    want = slug.lower().replace("-", "").replace("_", "")
    dirs = sorted(d for d in base.iterdir() if d.is_dir())
    hit = [d for d in dirs if d.name.lower() == want]
    if len(hit) != 1:
        close = [d.name for d in dirs if want[:4] and want[:4] in d.name.lower()][:8]
        raise IntakeError(f"{'ambiguous' if hit else 'no'} {TENANTS[tenant][1]} component '{slug}'"
                          + (f"; candidates: {', '.join(close)}" if close else ""))
    return hit[0]


def resolve(text: str, tenant_arg: str | None, sb: Path) -> dict:
    url_tenant, slug = tenant_from_url(text)
    tenants = [t.strip() for t in (tenant_arg or url_tenant or "").split(",") if t.strip()]
    if not tenants or any(t not in TENANTS for t in tenants):
        raise IntakeError("need a tenant: pass --tenant aplus|primax|primax,aplus or a Storybook story URL")
    slug = Path(slug.strip().rstrip("/")).name
    if not re.fullmatch(r"[A-Za-z0-9_-]+", slug):
        raise IntakeError(f"'{slug}' is not a component name or a Storybook story URL")
    folders = {t: find_component(sb, t, slug) for t in tenants}
    names = {d.name for d in folders.values()}
    if len(names) != 1:
        raise IntakeError(f"the component is named differently per tenant: {sorted(names)}; file one card per tenant")
    files = []
    for d in folders.values():
        files += [str(p) for p in sorted(d.rglob("*")) if p.is_file() and p.suffix in (".tsx", ".ts", ".scss")]
        files += [str(p) for p in sorted((sb / "src" / "stories").rglob(f"{d.name}*.stories.*"))]
    return {"tenant": ",".join(tenants), "component": names.pop(),
            "source": " ".join(f"storybook-app/{d.relative_to(sb)}/" for d in folders.values()).strip(),
            "files_to_read": files}


def draft(r: dict, extra_ac: list[str]) -> dict:
    labels = " + ".join(TENANTS[t][1] for t in r["tenant"].split(","))
    acs = [a.format(c=r["component"], t=labels) for a in BASE_AC] + [a.strip() for a in extra_ac if a.strip()]
    frontends = " + ".join(f"`{'advisorsplus' if t == 'aplus' else 'primax'}-app-fe`" for t in r["tenant"].split(","))
    body = (f"## 🧩 {r['component']} · {labels}\n\n"
            f"| | |\n|---|---|\n| **Component** | `{r['component']}` |\n| **Tenant** | {labels} |\n"
            f"| **Storybook source** | `{r['source']}` |\n"
            f"| **Layers** | Strapi → BFF → {frontends} (Build checks `dev` and changes only what is missing) |\n"
            f"| **Merge order** | Strapi → BFF → Frontend |\n\n"
            f"### 📋 Card spec (read by the pipeline)\n```yaml\nplaybook: multi-tenant-component\ntenant: {r['tenant']}\n"
            f"component: {r['component']}\nsource: {r['source']}\n```\n\n"
            "### ✅ Acceptance criteria\n" + "\n".join(f"- [ ] {a}" for a in acs) + "\n\n"
            "> Next: `/kiro-commander run`. The agent posts a plan (what it adds, to which content types and dynamic zones) "
            "for your `approved` before it writes any code.")
    return {"title": f"{r['component']} → Strapi/BFF/FE ({r['tenant']})", "body": body}


def _board(args: list[str]) -> str:
    p = subprocess.run([sys.executable, str(BOARD), *args], capture_output=True, text=True)
    if p.returncode != 0:
        raise IntakeError(p.stderr.strip() or "board.py failed")
    return p.stdout


def create(card: dict, component: str, cfg: list[str], force: bool, scan: list[str] = ()) -> dict:
    if not force:
        dupes = [c for c in json.loads(_board([*scan, "list-all"]) or "[]")
                 if re.search(rf"\b{re.escape(component)}\b", c.get("name") or c.get("title") or "")]
        if dupes:
            raise IntakeError("a card for this component already exists: "
                              + ", ".join(f"#{c.get('item_id')} ({c.get('config')})" for c in dupes)
                              + ". Use --force to file another.")
    return json.loads(_board([*cfg, "create-card", card["title"], card["body"]]) or "{}")


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("resolve", "draft"):
        s = sub.add_parser(name)
        s.add_argument("target")
        s.add_argument("--tenant")
        s.add_argument("--storybook", default="storybook-app")
    d = sub.choices["draft"]
    d.add_argument("--ac", action="append", default=[])
    d.add_argument("--create", action="store_true")
    d.add_argument("--force", action="store_true")
    d.add_argument("--config-name")
    d.add_argument("--config", help="one board config file (tests); used for the duplicate scan and filing")
    a = ap.parse_args(argv)
    try:
        r = resolve(a.target, a.tenant, Path(a.storybook).resolve())
        if a.cmd == "resolve":
            print(json.dumps(r, indent=2))
            return 0
        card = draft(r, a.ac)
        print(card["title"] + "\n\n" + card["body"])
        if a.create:
            scan = ["--config", a.config] if a.config else []  # list-all spans every board unless pinned to one file
            name = a.config_name
            if not scan and not name:
                # A tenant's cards live on that tenant's own board; several tenants (or none known) use the workspace default.
                import tenants
                root = reg.find_workspace_root() or Path.cwd()
                name = tenants.board_for(root, r["tenant"].split(","))
                if name:
                    print(f"\nfiling on board '{name}' ({'tenant ' + r['tenant'] if len(r['tenant'].split(',')) == 1 else 'the default board: more than one tenant'})")
            cfg = scan or (["--config-name", name] if name else [])
            print("\nfiled:", json.dumps(create(card, r["component"], cfg, a.force, scan)))
    except IntakeError as e:
        print(f"intake: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
