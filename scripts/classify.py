#!/usr/bin/env python3
"""classify.py — what kind of component is this: static, collection feed, search or filter? And what can be reused?

  classify.py <storybook url | Name> [--tenant tenant1|tenant2] [--storybook DIR] [--root DIR]

Reads the component's Storybook source (the props interface and the item types it uses) and prints JSON:
  content_source   static | collection | search | filter        (how the content on the page is supplied)
  confidence       high | medium | low, and `ask` = true when the person should confirm it
  evidence         the props and fields that decided it
  reuse            same-named components in other tenants, the Strapi `dynamic.*` components that already exist, the BFF
                   collection queries, the frontends that already render a feed, and where this component is already wired
  recommendation   plain words: reuse what, build what

The four kinds (see playbooks/multi-tenant-component-create/DYNAMIC.md):
  static      editors fill every field in Strapi (FeatureCards, ComparisonBox)
  collection  Strapi holds settings only; the cards come from the shared content-feed query (PostFeed, InsightsFeed, BlogCards)
  search      a results page driven by a query and the content-search query (SearchResults)
  filter      a section whose options and results both come from the collection (FilterSection)
It is a cheap, deterministic guess from names and field shapes, never a verdict: anything but a clear case says `ask`.
Read-only. stdlib only.
"""
from __future__ import annotations
import argparse, json, re, subprocess, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import intake  # noqa: E402

DATE = {"date", "publishdate", "publisheddate", "publishedat", "timestamp"}
LINK = {"href", "link", "url", "linkhref"}
META = {"category", "assettype", "duration", "durationminutes", "tag", "tags", "author", "contenttype"}
IMAGE = {"image", "imageurl", "imagesrc", "imagealt"}
PAGING = {"onloadmore", "hasmore", "hasmoreresults", "loadmorecount", "initialcount", "pagesize", "loadmorelabel"}
SEARCH_PROPS = {"onsearch", "totalcount", "searchplaceholder", "onsearchsubmit", "onsearchchange"}
FILTER_PROPS = {"dropdowns", "ondropdownchange", "onfilterchange", "onclearall", "activepills", "onpilldismiss"}
FEED_NAME = re.compile(r"(Feed|Posts|Articles|Archive|Listing)$")
LIST_PROP = {"posts", "cards", "items", "results", "articles", "entries", "feed"}


def interfaces(text: str) -> dict[str, dict[str, str]]:
    """{interface name: {field: type}} for every `interface X { ... }` in the text (top-level fields only)."""
    out: dict[str, dict[str, str]] = {}
    for m in re.finditer(r"interface\s+(\w+)[^{]*\{", text):
        depth, i, body = 1, m.end(), []
        while i < len(text) and depth:
            depth += {"{": 1, "}": -1}.get(text[i], 0)
            body.append(text[i])
            i += 1
        fields, depth = {}, 0
        for line in "".join(body[:-1]).splitlines():
            if depth == 0:
                f = re.match(r"\s*(?:readonly\s+)?(\w+)\??\s*:\s*(.+?);?\s*$", line)
                if f:
                    fields[f.group(1)] = f.group(2)
            depth += line.count("{") - line.count("}")
        out[m.group(1)] = fields
    return out


def element_type(type_str: str) -> str | None:
    m = re.search(r"(\w+)\[\]|Array<(\w+)>", type_str)
    return (m.group(1) or m.group(2)) if m else None


def content_like(fields: dict[str, str]) -> list[str]:
    """The metadata a content-entry card carries: a date, a link, and a category/type or an image."""
    low = {k.lower(): k for k in fields}
    has = lambda s: [low[k] for k in low if k in s]  # noqa: E731
    if has(DATE) and has(LINK) and (has(META) or has(IMAGE)):
        return has(DATE) + has(LINK) + has(META) + has(IMAGE)
    return []


def load_types(component_dir: Path) -> dict[str, dict[str, str]]:
    """Interfaces from the component's folder and from each sibling folder it imports (`from '../BlogCard'`)."""
    types: dict[str, dict[str, str]] = {}
    folders = {component_dir}
    for f in component_dir.glob("*.tsx"):
        for rel in re.findall(r"from\s+'(\.\./[\w-]+)'", f.read_text(errors="ignore")):
            folders.add((component_dir / rel).resolve())
    for d in folders:
        for f in sorted(d.glob("*.ts*")) if d.is_dir() else []:
            if ".stories." not in f.name and ".test." not in f.name:
                types.update(interfaces(f.read_text(errors="ignore")))
    return types


def analyse(name: str, component_dir: Path) -> dict:
    types = load_types(component_dir)
    props = types.get(f"{name}Props") or next((v for k, v in types.items() if k.endswith("Props") and k.startswith(name)), {})
    low = {k.lower(): k for k in props}
    score = {"collection": 0, "search": 0, "filter": 0}
    evidence: list[str] = []
    static_lists: list[str] = []
    for prop, typ in props.items():
        elem = element_type(typ)
        if not elem or elem not in types:
            continue
        meta = content_like(types[elem])
        if meta:
            score["collection"] += 3
            evidence.append(f"`{prop}: {elem}[]` is a list of content-entry cards ({', '.join(meta)}): their content belongs to the collection, not to Strapi")
        elif prop.lower() in LIST_PROP:
            static_lists.append(f"`{prop}: {elem}[]` ({', '.join(list(types[elem])[:5])}) has no date, so it reads as editorial cards")
    paging = [low[k] for k in low if k in PAGING]
    if paging:
        score["collection"] += 2
        evidence.append(f"paging props: {', '.join(paging)}")
    if FEED_NAME.search(name):
        score["collection"] += 1
        evidence.append(f"the name ends in a feed word ({FEED_NAME.search(name).group(1)})")
    if "query" in low and [k for k in low if k in SEARCH_PROPS]:
        score["search"] += 3
        evidence.append(f"search props: query, {', '.join(low[k] for k in low if k in SEARCH_PROPS)}")
    if "search" in name.lower():
        score["search"] += 2
        evidence.append("the name contains Search")
    filt = [low[k] for k in low if k in FILTER_PROPS]
    if filt:
        score["filter"] += 3
        evidence.append(f"filter props: {', '.join(filt)}")
    if "filter" in name.lower():
        score["filter"] += 2
        evidence.append("the name contains Filter")
    best = max(score, key=lambda k: score[k])
    if score["filter"] >= 3:
        kind, conf = "filter", "high"
    elif score["search"] >= 3:
        kind, conf = "search", "high" if score["search"] >= 5 else "medium"
    elif score["collection"] >= 3:
        kind = "collection"
        conf = "high" if score["collection"] >= 4 else "medium"
    elif score[best] > 0:
        kind, conf = "static", "low"
        evidence.append("some dynamic signals but not enough to call it")
    else:
        kind, conf = "static", "high"
    if kind == "static":
        evidence = static_lists + evidence or ["no list of content-entry cards, no paging, search or filter props: editors fill the fields"]
    return {"content_source": kind, "confidence": conf, "ask": conf != "high", "evidence": evidence, "scores": score}


def _git_lines(path: Path, *args: str) -> list[str]:
    r = subprocess.run(["git", "-C", str(path), *args], capture_output=True, text=True)
    return r.stdout.splitlines() if r.returncode == 0 else []


def reuse_report(component: str, kind: str, root: Path, sb: Path) -> dict:
    import base_branch, tenants, verify_detect
    pascal = intake.names(component)[0]
    out: dict = {"same_name_in_other_tenants": [], "strapi_dynamic": [], "collection_queries": [], "frontends_with_feeds": {}, "wired": None}
    for code in intake.TENANTS:
        try:
            intake.find_component(sb, code, pascal)
            out["same_name_in_other_tenants"].append(code)
        except intake.IntakeError:
            pass
    for slug, path in sorted(verify_detect.workspace_repos(root)):
        kindname = verify_detect.repo_kind(path)
        ref = "origin/" + base_branch.resolve(path)[0]
        if kindname.startswith("strapi"):
            for f in (x for x in _git_lines(path, "ls-tree", "-r", "--name-only", ref) if re.search(r"src/components/dynamic/[^/]+\.json$", x)):
                try:
                    attrs = list(json.loads("\n".join(_git_lines(path, "show", f"{ref}:{f}"))).get("attributes", {}))
                except json.JSONDecodeError:
                    attrs = []
                out["strapi_dynamic"].append({"file": f, "repo": slug, "settings": [a for a in attrs if "preview" not in a]})
        elif kindname == "go service":
            for line in _git_lines(path, "grep", "-h", "-o", "-E", r"(contentFeed|contentSearch|contentByPath)\(", ref, "--", "api/graphql"):
                q = line.rstrip("(")
                if q not in out["collection_queries"]:
                    out["collection_queries"].append(q)
    for code, t in tenants.resolve(root).items():
        if t.get("path"):
            ref = "origin/" + base_branch.resolve(Path(t["path"]))[0]
            files = [l.split(":", 1)[1] for l in _git_lines(Path(t["path"]), "grep", "-l", "-i", "-E", "contentFeed|content-feed", ref, "--", "src") if ":" in l]
            out["frontends_with_feeds"][code] = files[:8]
    try:
        out["wired"] = intake.wired(pascal, root)
    except intake.IntakeError:
        pass
    return out


def recommend(kind: str, found: dict, tenant: str) -> str:
    dyn = [d["file"].rsplit("/", 1)[-1].removesuffix(".json") for d in found["strapi_dynamic"]]
    wired = (found.get("wired") or {}).get("wired")
    if kind == "static":
        return "Static: editors fill every field. Use the normal flow (a new Strapi component, a BFF mapping, a frontend section)."
    if kind == "search":
        return ("Search: a results page driven by the `contentSearch` query. Build it as a frontend route that follows the existing search "
                "page; no Strapi section is needed unless editors manage settings for it.")
    base = (f"Collection-driven: Strapi holds settings only and the cards come from the shared content-feed query. Existing dynamic Strapi "
            f"components: {', '.join(dyn) or 'none'}. ")
    if wired:
        base += "This component is already wired in at least one layer, so reuse that wiring and add only what this tenant lacks. "
    if dyn:
        base += ("Reuse an existing dynamic component when it carries the settings needed; add optional fields (or a `type` for a different "
                 "layout) when it nearly does; create a new `dynamic.*` only for genuinely new settings. The card content is NOT added to Strapi.")
    else:
        base += "No dynamic Strapi component exists yet, so this one creates the first (settings only)."
    if kind == "filter":
        base += " Filter options are built by the BFF from the collection's tag dimensions, not typed into Strapi."
    return base


def classify(target: str, tenant: str | None, sb: Path, root: Path) -> dict:
    url_tenant, slug = intake.tenant_from_url(target)
    tenant = tenant or url_tenant
    codes = [t for t in (tenant or "").split(",") if t] or list(intake.TENANTS)
    found = None
    for code in codes:
        try:
            d = intake.find_component(sb, code, slug if url_tenant else target)
            found = (code, d)
            break
        except intake.IntakeError:
            continue
    if not found:
        raise intake.IntakeError(f"no component '{slug if url_tenant else target}' in the Storybook folders for {', '.join(codes)}")
    code, d = found
    result = {"component": d.name, "tenant": code, "source": f"storybook-app/{d.relative_to(sb)}/", **analyse(d.name, d)}
    result["reuse"] = reuse_report(d.name, result["content_source"], root, sb)
    result["recommendation"] = recommend(result["content_source"], result["reuse"], code)
    return result


def main(argv: list[str]) -> int:
    import config_paths as reg
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("target")
    ap.add_argument("--tenant")
    ap.add_argument("--storybook", default="storybook-app")
    ap.add_argument("--root")
    a = ap.parse_args(argv)
    root = Path(a.root).expanduser().resolve() if a.root else (reg.find_workspace_root() or Path.cwd())
    try:
        print(json.dumps(classify(a.target, a.tenant, Path(a.storybook).resolve() if Path(a.storybook).is_absolute() else (root / a.storybook).resolve(), root), indent=2))
    except intake.IntakeError as e:
        print(f"classify: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
