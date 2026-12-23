#!/usr/bin/env python3
"""intake.py — turn a Storybook URL (or component name) into a ready `multi-tenant-component-create` ticket.

  intake.py resolve <url|Name> [--tenant tenant1|tenant2|tenant2,tenant1] [--storybook DIR]
      JSON: tenant, component (real PascalCase), source folder, and the files to read.
  intake.py draft   <url|Name> --story "As a …, I want … so that …" [--tenant …] [--ac "extra criterion"]… [--create] [--force] [--config-name N]
      prints the ticket (title + body). With --create it files it on the board via board.py.
  intake.py wired   <Name>
      JSON: where the component already exists (Strapi schema, BFF, each tenant frontend) on each repo's base branch.
  intake.py update  <Name> --tenant T --change "what to change" --story "As a …, I want … so that …" [--ac …]… [--create] [--force] [--config-name N]
      the same draft/create flow for an UPDATE ticket (`multi-tenant-component-update`): no Storybook URL needed; refuses
      a component that isn't wired anywhere yet (that is a new component).

  intake.py change  --layers strapi,bff,frontend,storybook --change "what to change" --story "…" [--tenant T] [--ac …]… [--create] [--force]
      a ticket for `multi-tenant-change`: a change to only the listed layers (no component). --tenant is required when
      frontend is listed; it files on that tenant's board, else on the workspace default.
The Storybook story id lowercases the name (`tenants-tenant-one-components-featurecards--default`),
so the real name is looked up in the component folders under `<storybook>/src/components/molecules/`.
Every new ticket needs a user story (--story); it is written above the acceptance criteria.
--create refuses when any board already has a ticket for the component (use --force to override).
Nothing else is guessed: an unknown or ambiguous name exits 2 with the candidates. stdlib only.
"""
from __future__ import annotations
import argparse, json, re, subprocess, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config_paths as reg  # noqa: E402
import story as story_mod  # noqa: E402

BOARD = Path(__file__).resolve().parent / "board.py"
TENANTS = {"tenant1": ("tenant-one", "Tenant One"), "tenant2": ("tenant2", "Tenant Two")}
BASE_AC = (
    "Editor can add {c} to a page in Strapi and fill every field",
    "The published page renders it on the {t} frontend (visible, not blank, no console errors)",
    "Editing a text field in Strapi is reflected on the frontend, and every value of every enum field and both states of every toggle changes the page as intended (tested one field at a time)",
)


class IntakeError(Exception):
    pass


def tenant_from_url(text: str) -> tuple[str | None, str]:
    """(tenant, slug) from a story id/URL; (None, text) when it isn't one."""
    m = re.search(r"(?:id=|/story/|/docs/)(tenants-(?:tenant-one|tenant2)-[a-z0-9-]+)", text.lower())
    if not m:
        return None, text
    sid = m.group(1).split("--")[0]
    tenant = "tenant1" if sid.startswith("tenants-tenant-one-") else "tenant2"
    slug = sid.split("tenants-tenant-one-" if tenant == "tenant1" else "tenants-tenant2-", 1)[1]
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
        raise IntakeError("need a tenant: pass --tenant tenant1|tenant2|tenant2,tenant1 or a Storybook story URL")
    slug = Path(slug.strip().rstrip("/")).name
    if not re.fullmatch(r"[A-Za-z0-9_-]+", slug):
        raise IntakeError(f"'{slug}' is not a component name or a Storybook story URL")
    folders = {t: find_component(sb, t, slug) for t in tenants}
    names = {d.name for d in folders.values()}
    if len(names) != 1:
        raise IntakeError(f"the component is named differently per tenant: {sorted(names)}; file one ticket per tenant")
    files = []
    for d in folders.values():
        files += [str(p) for p in sorted(d.rglob("*")) if p.is_file() and p.suffix in (".tsx", ".ts", ".scss")]
        files += [str(p) for p in sorted((sb / "src" / "stories").rglob(f"{d.name}*.stories.*"))]
    return {"tenant": ",".join(tenants), "component": names.pop(),
            "source": " ".join(f"storybook-app/{d.relative_to(sb)}/" for d in folders.values()).strip(),
            "files_to_read": files}


SOURCES = ("static", "collection", "search", "filter")
# Where the content on the page comes from (playbooks/multi-tenant-component-create/DYNAMIC.md). Static is BASE_AC above.
CONTENT_FROM = {
    "collection": "the content collection, through the shared `contentFeed` query (Strapi holds settings only)",
    "filter": "the content collection: filter options from its tags, results from `contentFeed` (Strapi holds settings only)",
    "search": "the `contentSearch` query (a results page; usually no Strapi section)",
}
DYNAMIC_AC = {
    "collection": (
        "Editor can add {c} to a page in Strapi and set its settings (title, counts, tags); there is no card content to fill in",
        "The published page on the {t} frontend renders the items the BFF's content feed returns for those settings: the right items, in order, up to the first-batch count",
        "Load more reveals the next batch and stops when nothing is left",
        "Changing a setting in Strapi (a count, a tag filter, or any enum or toggle, every value of it) changes what renders",
        "With no matching content the section shows a sensible empty state, not a broken layout"),
    "filter": (
        "Editor can add {c} to a page in Strapi and set its settings; the filter options are not typed into Strapi",
        "The filter options on the {t} frontend come from the collection's tags and match what the BFF returns",
        "Choosing options (and typing a search) narrows the results through the server query; clearing restores them",
        "Load more works with filters applied, and no results shows an empty state",
        "Changing a setting in Strapi changes the section"),
    "search": (
        "The {t} search page returns the results the BFF's content search returns for a query: the right items, order and total count",
        "Load more reveals more results and stops at the end",
        "A query with no results shows a clear no-results state, and an empty query is handled",
        "The query is in the URL, so a refresh keeps the results"),
}


def story_block(story: str | None) -> str:
    """The user-story section a new ticket carries above its acceptance criteria (required on new tickets)."""
    try:
        return story_mod.section(story)
    except story_mod.StoryError as e:
        raise IntakeError(str(e))
def draft(r: dict, extra_ac: list[str], content_source: str = "static", story: str | None = None) -> dict:
    story_md = story_block(story)
    labels = " + ".join(TENANTS[t][1] for t in r["tenant"].split(","))
    base = DYNAMIC_AC.get(content_source, BASE_AC)
    acs = [a.format(c=r["component"], t=labels) for a in base] + [a.strip() for a in extra_ac if a.strip()]
    frontends = " + ".join(f"`{'tenant1' if t == 'tenant1' else 'tenant2'}-app-fe`" for t in r["tenant"].split(","))
    body = (f"## 🧩 {r['component']} · {labels}\n\n"
            f"- **Component:** `{r['component']}`\n- **Tenant:** {labels}\n"
            f"- **Storybook source:** `{r['source']}`\n"
            f"- **Layers:** Strapi, the BFF and {frontends} (Build checks `dev` and changes only what is missing)\n"
            f"- **Merge order:** Strapi, then BFF, then Frontend\n"
            + (f"- **Content comes from:** {CONTENT_FROM[content_source]}\n" if content_source in CONTENT_FROM else "") + "\n"
            f"### 📋 Ticket spec (read by the pipeline)\n```yaml\nplaybook: multi-tenant-component-create\ntenant: {r['tenant']}\n"
            f"component: {r['component']}\nsource: {r['source']}\n"
            + (f"content_source: {content_source}\n" if content_source != "static" else "") + "```\n\n"
            + story_md + "### ✅ Acceptance criteria\n" + "\n".join(f"- [ ] {a}" for a in acs) + "\n\n"
            "> Next: `/kiro-commander run`. The agent posts a plan (what it adds, to which content types and dynamic zones) "
            "for your `approved` before it writes any code.")
    return {"title": f"{r['component']} → Strapi/BFF/FE ({r['tenant']})", "body": body}


def names(name: str) -> tuple[str, str, str]:
    """(PascalCase, kebab-case, snake_case) of a component name given in any of those shapes or as words."""
    words = re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+", name.strip())
    if not words or not re.fullmatch(r"[A-Za-z0-9 _-]+", name.strip()):
        raise IntakeError(f"'{name}' is not a component name")
    low = [w.lower() for w in words]
    return "".join(w.capitalize() for w in low), "-".join(low), "_".join(low)


def _tree(path: Path, ref: str) -> list[str]:
    r = subprocess.run(["git", "-C", str(path), "ls-tree", "-r", "--name-only", ref], capture_output=True, text=True)
    return r.stdout.splitlines() if r.returncode == 0 else []


def _grep(path: Path, ref: str, word: str, where: str) -> list[str]:
    r = subprocess.run(["git", "-C", str(path), "grep", "-l", "-w", word, ref, "--", where], capture_output=True, text=True)
    return [l.split(":", 1)[1] for l in r.stdout.splitlines() if ":" in l]


def wired(component: str, root: Path) -> dict:
    """Where the component already exists, read from each repo's base branch (never the checked-out branch)."""
    import base_branch, tenants, verify_detect
    pascal, kebab, snake = names(component)
    local = dict(verify_detect.workspace_repos(root))
    out: dict = {"component": pascal, "kebab": kebab, "dynamic": False, "layers": {"strapi": None, "bff": None, "frontends": {}}}
    def look(path: Path):
        base = base_branch.resolve(path)[0]
        return base, f"origin/{base}"
    for slug, path in sorted(local.items()):
        kind = verify_detect.repo_kind(path)
        if kind.startswith("strapi"):
            base, ref = look(path)
            hits = [f for f in _tree(path, ref) if re.search(rf"(^|/)src/components/.+/{re.escape(kebab)}\.json$", f)]
            if hits:
                out["layers"]["strapi"] = {"repo": slug, "base": base, "files": hits[:12]}
                out["dynamic"] = any("/dynamic/" in h for h in hits)  # a settings-only component: its content comes from a collection
        elif kind == "go service":
            base, ref = look(path)
            hits = [f for f in _tree(path, ref) if kebab in f.lower() or snake in f.lower()]
            if hits:
                out["layers"]["bff"] = {"repo": slug, "base": base, "files": hits[:15]}
    for code, t in tenants.resolve(root).items():
        path = Path(t["path"]) if t.get("path") else None
        if not path or not path.is_dir():
            continue
        base, ref = look(path)
        files = [f for f in _tree(path, ref) if (pascal.lower() in f.lower() or kebab in f.lower()) and f.startswith(("src/", "app/"))]
        files += [f for f in _grep(path, ref, pascal, "src") if f not in files]
        out["layers"]["frontends"][code] = {"repo": t["repo"], "base": base, "files": files[:15]}
    layers = out["layers"]
    out["wired"] = bool(layers["strapi"] or layers["bff"] or any(v["files"] for v in layers["frontends"].values()))
    out["consumers"] = sorted(c for c, v in layers["frontends"].items() if v["files"])
    return out


def draft_update(component: str, tenant: str, change: str, extra_ac: list[str], found: dict, content_source: str = "static",
                 story: str | None = None) -> dict:
    change = " ".join(change.split())
    if not change:
        raise IntakeError("say what to change (--change)")
    story_md = story_block(story)
    codes = tenant.split(",")
    acs = [f"{change}: works end to end (Strapi → BFF → {', '.join(codes)} frontend) and the published page renders it",
           "Content that already exists for this component keeps rendering unchanged (nothing existing breaks)",
           "Every other tenant that uses this component is unaffected, or the plan lists what it needs"]
    if content_source != "static":
        acs.append("The section still shows exactly what the BFF's content feed/search returns (settings, order and paging unchanged unless the change says so)")
    acs += [a.strip() for a in extra_ac if a.strip()]
    layers = found["layers"]
    here = [n for n, v in (("Strapi", layers["strapi"]), ("BFF", layers["bff"])) if v] + [f"{c} frontend" for c, v in layers["frontends"].items() if v["files"]]
    missing = [c for c in codes if not layers["frontends"].get(c, {}).get("files")]
    body = (f"## 🔧 Update {component} · {', '.join(codes)}\n\n"
            f"- **Component:** `{component}` (already built)\n- **Tenant frontend(s) to change:** {', '.join(codes)}\n"
            f"- **Already wired in:** {', '.join(here) or 'nothing found'}\n"
            f"- **Other tenants using it:** {', '.join(c for c in found['consumers'] if c not in codes) or 'none found'}\n"
            + (f"- **Content comes from:** {CONTENT_FROM[content_source]}\n" if content_source in CONTENT_FROM else "") + "\n"
            f"### 📋 Ticket spec (read by the pipeline)\n```yaml\nplaybook: multi-tenant-component-update\ntenant: {tenant}\n"
            f"component: {component}\nchange: {change}\n" + (f"content_source: {content_source}\n" if content_source != "static" else "") + "```\n\n"
            + story_md + "### ✅ Acceptance criteria\n" + "\n".join(f"- [ ] {a}" for a in acs) + "\n\n"
            + (f"> Note: {', '.join(missing)} doesn't render this component yet, so this update also adds it there.\n\n" if missing else "")
            + "> Next: `/kc run`. The agent posts a plan (what exists now, what changes, who is affected, and whether it is breaking) "
            "for your `approved` before it writes any code.")
    return {"title": f"{component} update ({tenant}): {change[:60]}", "body": body}


LAYERS = ("strapi", "bff", "storybook", "frontend")  # the build order
def draft_change(layers: list[str], tenant: str | None, change: str, extra_ac: list[str], story: str | None = None) -> dict:
    change = " ".join(change.split())
    if not change:
        raise IntakeError("say what to change (--change)")
    bad = [x for x in layers if x not in LAYERS]
    if bad or not layers:
        raise IntakeError(f"--layers must list some of {', '.join(LAYERS)}, got {', '.join(bad) or 'nothing'}")
    layers = [x for x in LAYERS if x in layers]
    if "frontend" in layers and not tenant:
        raise IntakeError("the frontend is listed, so say which tenant (--tenant)")
    if tenant and "frontend" not in layers:
        tenant = None  # a tenant only scopes a frontend change
    story_md = story_block(story)
    names = {"strapi": "Strapi", "bff": "BFF", "frontend": f"{tenant} frontend", "storybook": "Storybook"}
    acs = [f"{change}: works across {', '.join(names[x] for x in layers)}",
           "Nothing outside the listed layers changes (one draft PR per listed layer, no others)",
           "Existing content and callers keep working unchanged, or the plan marks the change BREAKING with a migration"]
    if "frontend" in layers:
        acs.append(f"The {tenant} frontend shows the change on desktop, tablet and mobile with no console errors")
    acs += [a.strip() for a in extra_ac if a.strip()]
    scope = ", ".join(layers) + (f" · {tenant}" if tenant else "")
    body = (f"## 🔧 Change · {scope}\n\n- **Layers:** {', '.join(names[x] for x in layers)}\n"
            + (f"- **Tenant frontend:** {tenant}\n" if tenant else "") + "\n"
            f"### 📋 Ticket spec (read by the pipeline)\n```yaml\nplaybook: multi-tenant-change\nlayers: {', '.join(layers)}\n"
            + (f"tenant: {tenant}\n" if tenant else "") + f"change: {change}\n```\n\n"
            + story_md + "### ✅ Acceptance criteria\n" + "\n".join(f"- [ ] {a}" for a in acs) + "\n\n"
            "> Next: `/kc run`. The agent posts a plan (each layer's change, who is affected, and whether it is breaking) "
            "for your `approved` before it writes any code.")
    return {"title": f"Change ({scope}): {change[:60]}", "body": body}
def _board(args: list[str]) -> str:
    p = subprocess.run([sys.executable, str(BOARD), *args], capture_output=True, text=True)
    if p.returncode != 0:
        raise IntakeError(p.stderr.strip() or "board.py failed")
    return p.stdout


def create(card: dict, component: str | None, cfg: list[str], force: bool, scan: list[str] = ()) -> dict:
    """component=None matches a duplicate by the exact title (a change ticket has no component name)."""
    if not force:
        dupes = [c for c in json.loads(_board([*scan, "list-all"]) or "[]")
                 if (re.search(rf"\b{re.escape(component)}\b", c.get("name") or c.get("title") or "") if component
                     else (c.get("name") or c.get("title") or "").strip() == card["title"])]
        if dupes:
            raise IntakeError("a ticket for this component already exists: "
                              + ", ".join(f"#{c.get('item_id')} ({c.get('config')})" for c in dupes)
                              + ". Use --force to file another.")
    return json.loads(_board([*cfg, "create-card", card["title"], card["body"]]) or "{}")


def _wired_or_update(a) -> int:
    import tenants
    root = Path(a.root).expanduser().resolve() if a.root else (reg.find_workspace_root() or Path.cwd())
    found = wired(a.target, root)
    if a.cmd == "wired":
        print(json.dumps(found, indent=2))
        return 0
    known = tenants.resolve(root)
    codes = [c.strip() for c in a.tenant.split(",") if c.strip()]
    bad = [c for c in codes if c not in known]
    if not codes or bad:
        raise IntakeError(f"unknown tenant {', '.join(bad) or '(none)'}; this workspace has: {', '.join(known) or 'none recorded (run onboard)'}")
    if not found["wired"]:
        raise IntakeError(f"{found['component']} isn't wired in any layer on its base branch, so it looks new: use the multi-tenant-component-create playbook "
                          "(a Storybook URL) instead of an update")
    source = a.content_source or ("collection" if found.get("dynamic") else "static")
    card = draft_update(found["component"], ",".join(codes), a.change, a.ac, found, source, a.story)
    print(card["title"] + "\n\n" + card["body"])
    if a.create:
        scan = ["--config", a.config] if a.config else []
        name = a.config_name
        if not scan and not name:
            name = tenants.board_for(root, codes)
            if name:
                print(f"\nfiling on board '{name}'")
        print("\nfiled:", json.dumps(create(card, found["component"], scan or (["--config-name", name] if name else []), a.force, scan)))
    return 0


def _change(a) -> int:
    import tenants
    root = Path(a.root).expanduser().resolve() if a.root else (reg.find_workspace_root() or Path.cwd())
    if a.tenant and a.tenant not in tenants.resolve(root):
        raise IntakeError(f"unknown tenant {a.tenant}; this workspace has: {', '.join(tenants.resolve(root)) or 'none recorded (run onboard)'}")
    layers = [x.strip().lower() for x in a.layers.split(",") if x.strip()]
    card = draft_change(layers, a.tenant, a.change, a.ac, a.story)
    print(card["title"] + "\n\n" + card["body"])
    if a.create:
        scan = ["--config", a.config] if a.config else []
        codes = [a.tenant] if a.tenant and "frontend" in layers else []  # no frontend: the workspace default board
        name = a.config_name or (None if scan else tenants.board_for(root, codes))
        if name and not a.config_name:
            print(f"\nfiling on board '{name}'")
        print("\nfiled:", json.dumps(create(card, None, scan or (["--config-name", name] if name else []), a.force, scan)))
    return 0
def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("resolve", "draft"):
        s = sub.add_parser(name)
        s.add_argument("target")
        s.add_argument("--tenant")
        s.add_argument("--storybook", default="storybook-app")
    w = sub.add_parser("wired")
    w.add_argument("target")
    w.add_argument("--root")
    u = sub.add_parser("update")
    u.add_argument("target")
    u.add_argument("--tenant", required=True)
    u.add_argument("--change", required=True)
    u.add_argument("--ac", action="append", default=[])
    u.add_argument("--story", help='the user story: "As a <role>, I want <capability> so that <benefit>" (required)')
    u.add_argument("--content-source", choices=SOURCES, help="default: collection when the component lives in Strapi's dynamic/ folder, else static")
    u.add_argument("--create", action="store_true")
    u.add_argument("--force", action="store_true")
    u.add_argument("--config-name")
    u.add_argument("--config")
    u.add_argument("--root")
    c = sub.add_parser("change")
    c.add_argument("--layers", required=True, help="comma-separated: strapi, bff, frontend, storybook")
    c.add_argument("--tenant", help="required when frontend is listed")
    c.add_argument("--change", required=True)
    c.add_argument("--ac", action="append", default=[])
    c.add_argument("--story", help='the user story: "As a <role>, I want <capability> so that <benefit>" (required)')
    for flag in ("--create", "--force"):
        c.add_argument(flag, action="store_true")
    for flag in ("--config-name", "--config", "--root"):
        c.add_argument(flag)
    d = sub.choices["draft"]
    d.add_argument("--ac", action="append", default=[])
    d.add_argument("--story", help='the user story: "As a <role>, I want <capability> so that <benefit>" (required)')
    d.add_argument("--create", action="store_true")
    d.add_argument("--force", action="store_true")
    d.add_argument("--content-source", choices=SOURCES, default="static", help="where the content comes from (classify.py guesses; the person confirms)")
    d.add_argument("--config-name")
    d.add_argument("--config", help="one board config file (tests); used for the duplicate scan and filing")
    a = ap.parse_args(argv)
    try:
        if a.cmd in ("wired", "update"):
            return _wired_or_update(a)
        if a.cmd == "change":
            return _change(a)
        r = resolve(a.target, a.tenant, Path(a.storybook).resolve())
        if a.cmd == "resolve":
            print(json.dumps(r, indent=2))
            return 0
        card = draft(r, a.ac, a.content_source, a.story)
        print(card["title"] + "\n\n" + card["body"])
        if a.create:
            scan = ["--config", a.config] if a.config else []  # list-all spans every board unless pinned to one file
            name = a.config_name
            if not scan and not name:
                # A tenant's tickets live on that tenant's own board; several tenants (or none known) use the workspace default.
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
