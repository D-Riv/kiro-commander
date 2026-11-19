#!/usr/bin/env python3
"""config_paths.py — the kiro-commander config registry.

The pack is GLOBAL (one install), but boards are per-project and sometimes
SHARED across projects. So config is a two-level registry under
~/.kiro/kiro-commander/, never inside the pack:

    configs/<name>.json              named, REUSABLE board configs (the library)
    workspaces/<slug>/bindings.json  which named configs a workspace uses

A workspace can bind MANY configs (a 4-repo GitHub workspace binds one config
per repo); a config can be bound by MANY workspaces (a shared Monday board).
`run`/`list-ready` AGGREGATE across every config a workspace binds, so one cycle
drains the whole workspace, each ticket tagged with the config it came from.

The workspace root is recorded EXPLICITLY in bindings.json by onboard — not
guessed from .git/.kiro — so resolution never fragments across sub-repos.

bindings.json shape:
    { "workspace_root": "/abs/path", "configs": ["aplus-monday", "strapi-mt-be-app"],
      "default": "strapi-mt-be-app" }

A named config is a provider config (the same shape board.py already consumes)
plus a "_name" field.

stdlib only.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

# KIRO_COMMANDER_HOME moves the whole registry (tests use it so they never touch yours).
ROOT = Path(os.environ.get("KIRO_COMMANDER_HOME") or Path.home() / ".kiro" / "kiro-commander")
CONFIGS_DIR = ROOT / "configs"
WORKSPACES_DIR = ROOT / "workspaces"
PACK_STUB = Path(__file__).resolve().parent.parent / "references" / "config.json"


# ── slugs & paths ────────────────────────────────────────────────────────────

def _slugify(text: str) -> str:
    return re.sub(r"[^a-zA-Z0-9._-]", "-", text).strip("-") or "x"


def workspace_slug(root: Path) -> str:
    """Stable, collision-safe slug for a workspace root (basename + path hash)."""
    import hashlib
    base = _slugify(root.name)
    tag = hashlib.sha1(str(root.resolve()).encode()).hexdigest()[:8]
    return f"{base}-{tag}"


def config_path(name: str) -> Path:
    return CONFIGS_DIR / f"{_slugify(name)}.json"


def bindings_path(root: Path) -> Path:
    return WORKSPACES_DIR / workspace_slug(root) / "bindings.json"


# ── workspace root resolution ────────────────────────────────────────────────

def find_workspace_root(start: Path | None = None) -> Path | None:
    """The recorded workspace root whose binding covers `start`, else None.

    Scans every workspaces/<slug>/bindings.json and returns the LONGEST
    workspace_root that is an ancestor of (or equal to) start. Longest-match so a
    nested workspace wins over a parent one. None when nothing is onboarded for
    this location — the caller then falls back to the onboard nudge.
    """
    d = (start or Path.cwd()).resolve()
    best: Path | None = None
    if not WORKSPACES_DIR.is_dir():
        return None
    for bp in WORKSPACES_DIR.glob("*/bindings.json"):
        try:
            root = Path(json.loads(bp.read_text()).get("workspace_root", "")).resolve()
        except (OSError, json.JSONDecodeError, ValueError):
            continue
        if root == d or root in d.parents:
            if best is None or len(str(root)) > len(str(best)):
                best = root
    return best


# ── load helpers ─────────────────────────────────────────────────────────────

def load_bindings(root: Path) -> dict | None:
    bp = bindings_path(root)
    if not bp.exists():
        return None
    return json.loads(bp.read_text())


def load_named_config(name: str) -> dict:
    p = config_path(name)
    if not p.exists():
        raise FileNotFoundError(f"no config named '{name}' at {p}")
    cfg = json.loads(p.read_text())
    cfg.setdefault("_name", name)
    return cfg


def list_configs() -> list[dict]:
    """Every named config in the library, as {name, provider, target}."""
    out = []
    if not CONFIGS_DIR.is_dir():
        return out
    for p in sorted(CONFIGS_DIR.glob("*.json")):
        try:
            cfg = json.loads(p.read_text())
        except json.JSONDecodeError:
            continue
        target = cfg.get("repo") or cfg.get("board_id") or "?"
        out.append({"name": p.stem, "provider": cfg.get("provider", "?"), "target": target})
    return out


def resolve_configs(start: Path | None = None, name: str | None = None) -> list[dict]:
    """The configs to operate on for the current location.

    - name given → just that named config (from the library).
    - else → every config bound to the covering workspace (aggregation).
    Returns [] when nothing is onboarded here (caller shows the nudge).
    """
    if name:
        return [load_named_config(name)]
    root = find_workspace_root(start)
    if root is None:
        return []
    b = load_bindings(root)
    if not b or not b.get("configs"):
        return []
    return [load_named_config(n) for n in b["configs"]]
