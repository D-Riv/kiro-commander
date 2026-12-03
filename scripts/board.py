#!/usr/bin/env python3
"""board.py — kiro-commander's board entry point. Provider-agnostic.

The lanes call THIS, never a provider directly:
  python3 scripts/board.py list-ready
  python3 scripts/board.py list-all               (every ticket by state — for status)
  python3 scripts/board.py get-card <id>
  python3 scripts/board.py comment <id> <text...>
  python3 scripts/board.py set-status <id> <label>
  python3 scripts/board.py check-approval <id>
  python3 scripts/board.py create-card <name> <spec...>   (cmdr-collect files tickets)

Config comes from the per-workspace registry (see config_paths.py): a workspace
binds one or more NAMED configs. `list-ready` AGGREGATES across every bound
config and tags each ticket with its `config` name, so one cycle drains the whole
workspace. The single-ticket verbs act on one config: it is auto-selected when the
workspace binds exactly one, else pass `--config-name <name>`.

Overrides (before the verb):
  --config <path>        load one config file directly (testing / ad-hoc)
  --config-name <name>   pick one named config from the library

stdlib only. Providers own their own auth (MONDAY_API_TOKEN / `gh auth`).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config_paths as reg  # noqa: E402

PROVIDERS_DIR = Path(__file__).resolve().parent / "providers"


def _die(msg: str, code: int = 1):
    print(f"board.py: {msg}", file=sys.stderr)
    sys.exit(code)


def _validate(cfg: dict) -> dict:
    """Reject the un-onboarded starter stub with the onboard nudge."""
    if str(cfg.get("_note", "")).startswith("STARTER STUB"):
        _die("not configured for this project yet — run `kiro-commander onboard` "
             "to bind a board (monday or github). Configs live under "
             "~/.kiro/kiro-commander/.", 2)
    return cfg


def _configs_for(cfg_path: Path | None, cfg_name: str | None) -> list:
    """The configs to operate on, in priority order:
       explicit --config file  >  --config-name  >  workspace bindings."""
    if cfg_path is not None:
        if not cfg_path.exists():
            _die(f"missing config at {cfg_path}", 2)
        try:
            return [_validate(json.loads(cfg_path.read_text()))]
        except json.JSONDecodeError as exc:
            _die(f"config is not valid JSON: {exc}", 2)
    try:
        cfgs = reg.resolve_configs(name=cfg_name)
    except FileNotFoundError as exc:
        _die(str(exc), 2)
    if not cfgs:
        _die("not configured for this project yet — run `kiro-commander onboard` "
             "to bind a board to this workspace.", 2)
    return [_validate(c) for c in cfgs]


def _load_provider(name: str):
    import importlib.util
    path = PROVIDERS_DIR / f"{name}.py"
    if not path.exists():
        _die(f"unknown provider '{name}' — expected one of: "
             f"{', '.join(p.stem for p in PROVIDERS_DIR.glob('*.py') if p.stem != '__init__')}", 2)
    spec = importlib.util.spec_from_file_location(f"provider_{name}", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _call(cfg: dict, verb: str, rest: list):
    provider = _load_provider(cfg.get("provider", "monday"))
    try:
        if verb == "list-ready":
            return provider.list_ready(cfg)
        if verb == "list-all":
            return provider.list_all(cfg)
        if verb == "get-card":
            return provider.get_card(cfg, rest[0])
        if verb == "check-approval":
            return provider.check_approval(cfg, rest[0])
        if verb == "comment":
            body = " ".join(rest[1:])
            if cfg.get("provider") == "github":  # a comment GitHub would show as a broken table or strip HTML from is refused, not posted
                import md_lint
                bad = md_lint.lint(body)["errors"]
                if bad:
                    _die("comment refused, it would not render on GitHub:\n  " + "\n  ".join(bad) + "\nFix the markdown (see references/common/writing-standard.md) and post again.", 2)
            return provider.comment(cfg, rest[0], body)
        if verb == "set-status":
            return provider.set_status(cfg, rest[0], rest[1])
        if verb == "create-card":
            return provider.create_card(cfg, rest[0], rest[1] if len(rest) > 1 else "")
        _die(f"unknown verb: {verb}", 2)
    except getattr(provider, "ProviderError", Exception) as exc:
        _die(f"[{cfg.get('_name', cfg.get('provider'))}] {exc}", 1)


def _pick_one(cfgs: list) -> dict:
    """A single-ticket verb needs ONE config. Auto-select when unambiguous."""
    if len(cfgs) == 1:
        return cfgs[0]
    names = ", ".join(c.get("_name", "?") for c in cfgs)
    _die(f"workspace binds {len(cfgs)} configs ({names}) — pass "
         f"--config-name <name> to say which board this ticket is on", 2)


def main(argv: list) -> None:
    cfg_path: Path | None = None
    cfg_name: str | None = None
    while argv and argv[0] in ("--config", "--config-name"):
        if len(argv) < 2:
            _die(f"usage: board.py {argv[0]} <value> <verb> [args]", 2)
        if argv[0] == "--config":
            cfg_path = Path(argv[1]).expanduser()
        else:
            cfg_name = argv[1]
        argv = argv[2:]

    if not argv:
        _die("usage: board.py [--config <path>|--config-name <name>] "
             "<list-ready|list-all|get-card|comment|set-status|check-approval|create-card> [args]", 2)
    verb, rest = argv[0], argv[1:]

    usage = {"get-card": 1, "check-approval": 1, "set-status": 2}
    if verb in usage and len(rest) < usage[verb]:
        _die(f"usage: board.py {verb} <id>" + (" <label>" if verb == "set-status" else ""), 2)
    if verb == "comment" and len(rest) < 2:
        _die("usage: board.py comment <id> <text...>", 2)
    if verb == "create-card" and len(rest) < 1:
        _die("usage: board.py create-card <name> [spec...]", 2)
    # create-card: first arg is the title, the rest join as the spec body.
    if verb == "create-card" and len(rest) > 2:
        rest = [rest[0], " ".join(rest[1:])]

    cfgs = _configs_for(cfg_path, cfg_name)

    if verb in ("list-ready", "list-all"):
        # Aggregate across every bound config; tag each ticket with its source.
        cards = []
        for c in cfgs:
            for card in _call(c, verb, rest):
                card["config"] = c.get("_name", c.get("provider"))
                cards.append(card)
        print(json.dumps(cards, indent=2))
        return

    # Single-ticket verbs act on exactly one config.
    result = _call(_pick_one(cfgs), verb, rest)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main(sys.argv[1:])
