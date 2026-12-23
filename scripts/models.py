#!/usr/bin/env python3
"""models.py — `kc models`: which AI model each kiro-commander agent uses, and change it to balance cost and quality.
  kc models                       the table, then a menu: pick an agent, pick a model (with its credit cost), repeat
  kc models --list                the table only
  kc models set <agent> <model>   e.g. `kc models set qa claude-haiku-4.5`   (agent: orchestrator, build, review, qa,
                                  pr-review, or the full agent name)
  kc models reset <agent>|all     back to Kiro's default (no model in the agent's config)
  kc models apply                 write your choices into the installed agents (install.sh and `kc update` run this)
  kc models same <a.json> <b.json>  exit 0 when two agent files differ only in `model` (install.sh and doctor use it)
Each agent's model is the `model` field of its config in ~/.kiro/agents/<name>.json (https://kiro.dev/docs/custom-agents.md).
Your choices are kept in ~/.kiro/kiro-commander/models.json, so `kc update` replacing the agent files never loses them.
The models and their credit costs come from `kiro-cli chat --list-models`; a model it doesn't list is refused.
A change takes effect in the next `kc` session (restart an open one). stdlib only.
"""
from __future__ import annotations
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config_paths as reg  # noqa: E402

# (agent file name, short name, label, what it does, what it needs from a model)
AGENTS = [
    ("kiro-commander", "orchestrator", "Orchestrator", "Runs the board: picks the next ticket and hands it to a lane.",
     "Mostly routing and running scripts: a cheaper model usually does fine."),
    ("cmdr-build", "build", "Build", "Plans and writes the code and opens the PRs.",
     "Writes the code: a strong coding model pays for itself in fewer rebuilds."),
    ("cmdr-review", "review", "Review", "Reviews each PR and scores it 1 to 5 before QA.",
     "Judges the code: give it a model at least as strong as Build's."),
    ("cmdr-security", "security", "Security", "Audits each PR against the secure-by-default standard after Review and before QA.",
     "Judges the code for vulnerabilities: give it a model at least as strong as Review's."),
    ("cmdr-qa", "qa", "QA", "Starts the test stack, runs the e2e spec, takes the screenshots.",
     "Mostly tool calls and following the spec: a mid-range model is often enough."),
    ("cmdr-audit", "audit", "Audit", "Runs `kc audit`: a deep security audit that fixes on its own branch and opens PRs.",
     "Judges code and writes fixes: give it a model at least as strong as Build's."),
    ("kc-qa", "plugin-qa", "Plugin QA", "Builds a plugin's QA suite (kc qa build); replays need no model.",
     "Reads plugin code and writes Playwright tests: a strong coding model pays for itself, and the tests then run with no model at all."),
    ("cmdr-pr-apply", "pr-apply", "PR apply", "Applies the feedback left on your PR (kc apply review).",
     "Writes code to match a reviewer's ask: a strong coding model pays for itself."),
    ("kc-review", "pr-chat", "PR review chat", "Hosts kc review: fetches the PR, shows you the comment, posts it on your yes.",
     "Mostly routing and presenting: a cheaper model usually does fine."),
    ("cmdr-pr-review", "pr-review", "PR review", "Reads another person's PR and finds the problems (kc review).",
     "Judgement on someone else's code: a strong model is worth it."),
]
DEFAULT_LABEL = "Kiro's default"
LINE = re.compile(r"^\s*(\*)?\s*([a-z0-9][\w.\-]*)\s+([\d.]+)x credits\s*(.*)$")


class ModelsError(ValueError):
    pass


def agents_dir() -> Path:
    return Path(os.environ.get("KIRO_AGENTS_DIR") or Path.home() / ".kiro" / "agents")


def prefs_file() -> Path:
    return reg.ROOT / "models.json"


def load_prefs() -> dict[str, str]:
    try:
        d = json.loads(prefs_file().read_text())
        return {k: v for k, v in d.items() if isinstance(v, str) and v}
    except (OSError, json.JSONDecodeError, AttributeError):
        return {}


def save_prefs(p: dict[str, str]) -> None:
    f = prefs_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_name(f.name + ".tmp")
    tmp.write_text(json.dumps(dict(sorted(p.items())), indent=2) + "\n")
    os.replace(tmp, f)


def available() -> list[dict]:
    """[{id, credits, about, default}] from `kiro-cli chat --list-models`; [] when kiro-cli can't say."""
    if not shutil.which("kiro-cli"):
        return []
    try:
        p = subprocess.run(["kiro-cli", "chat", "--list-models"], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return []
    out = []
    for line in (p.stdout or "").splitlines():
        m = LINE.match(line)
        if m:
            out.append({"id": m.group(2), "credits": float(m.group(3)), "about": m.group(4).strip(), "default": bool(m.group(1))})
    return out


def resolve_agent(name: str) -> str:
    n = name.strip().lower()
    for file, short, label, _, _ in AGENTS:
        if n in (file, short, label.lower()):
            return file
    raise ModelsError(f"no agent '{name}'. Use one of: {', '.join(a[1] for a in AGENTS)}")


def current(agent: str) -> str | None:
    try:
        return json.loads((agents_dir() / f"{agent}.json").read_text()).get("model") or None
    except (OSError, json.JSONDecodeError):
        return None


def write_agent(agent: str, model: str | None) -> bool:
    """Set (or remove) `model` in the installed agent file. False when the agent isn't installed."""
    f = agents_dir() / f"{agent}.json"
    if not f.is_file():
        return False
    raw = f.read_text()
    d = json.loads(raw)
    if model:
        d["model"] = model
    else:
        d.pop("model", None)
    f.write_text(json.dumps(d, indent=2, ensure_ascii="\\u" in raw) + "\n")
    return True


def set_model(agent: str, model: str, models: list[dict] | None = None) -> str:
    agent = resolve_agent(agent)
    models = available() if models is None else models
    ids = [m["id"] for m in models]
    if ids and model not in ids:
        close = [i for i in ids if model.lower() in i.lower()][:5]
        raise ModelsError(f"kiro-cli doesn't offer a model called '{model}'." + (f" Did you mean: {', '.join(close)}?" if close else " See: kc models --list"))
    p = load_prefs()
    p[agent] = model
    save_prefs(p)
    if not write_agent(agent, model):
        return f"saved {agent} = {model}; it will be applied when the agent is installed (kc update)"
    return f"{agent} now uses {model}" + ("" if ids else " (kiro-cli didn't list its models, so the name wasn't checked)")


def reset(agent: str) -> str:
    targets = [a[0] for a in AGENTS] if agent == "all" else [resolve_agent(agent)]
    p = load_prefs()
    for a in targets:
        p.pop(a, None)
        write_agent(a, None)
    save_prefs(p)
    return f"{', '.join(targets)} back to {DEFAULT_LABEL}"


def apply() -> list[str]:
    """Write the saved choices into the installed agents (after an install replaced the files)."""
    done = []
    for agent, model in load_prefs().items():
        if write_agent(agent, model):
            done.append(f"{agent}={model}")
    return done


def same(a: Path, b: Path) -> bool:
    try:
        x, y = json.loads(a.read_text()), json.loads(b.read_text())
    except (OSError, json.JSONDecodeError):
        return False
    x.pop("model", None)
    y.pop("model", None)
    return x == y


def table(models: list[dict], numbered: bool = False, use_color: bool = False) -> str:
    bold = (lambda s: f"\033[1m{s}\033[0m") if use_color else (lambda s: s)
    cyan = (lambda s: f"\033[36m{s}\033[0m") if use_color else (lambda s: s)
    cost = {m["id"]: m["credits"] for m in models}
    default = next((m["id"] for m in models if m["default"]), None)
    rows = []
    for i, (file, short, label, what, _) in enumerate(AGENTS, 1):
        model = current(file)
        shown = model or DEFAULT_LABEL + (f" ({default})" if default else "")
        credits = cost.get(model or default or "")
        rows.append((f"{i:>2}. " if numbered else "  ", label, shown, f"{credits:.2f}x" if credits is not None else "?", what))
    w1, w2 = max(len(r[1]) for r in rows) + 2, max(len(r[2]) for r in rows) + 2
    pad = " " * len(rows[0][0])
    lines = ["", bold("Which model each agent uses"), "", f"  {pad}{'Agent'.ljust(w1)}{'Model'.ljust(w2)}{'Credits':<9}What it does"]
    for num, label, shown, credits, what in rows:
        lines.append(f"  {num}{cyan(label.ljust(w1))}{shown.ljust(w2)}{credits:<9}{what}")
    lines += ["", "Credits: what a request costs compared with auto (1.00x), from kiro-cli. A change applies to the next kc session."]
    return "\n".join(lines) + "\n"


def choose(models: list[dict], agent: str, read=input) -> str | None:
    file, _, label, _, advice = next(a for a in AGENTS if a[0] == agent)
    ranked = sorted(models, key=lambda m: (m["credits"], m["id"]))
    print(f"\n{label}: {advice}\n")
    print(f"   0. {DEFAULT_LABEL} (remove the setting)")
    for i, m in enumerate(ranked, 1):
        mark = "  ← now" if m["id"] == current(file) else ""
        print(f"  {i:>2}. {m['id']:<22} {m['credits']:.2f}x  {m['about'][:60]}{mark}")
    pick = read("\nPick a model by number (Enter to keep it as it is): ").strip()
    if not pick:
        return None
    if not pick.isdigit() or not 0 <= int(pick) <= len(ranked):
        raise ModelsError(f"'{pick}' isn't one of 0-{len(ranked)}")
    return "" if pick == "0" else ranked[int(pick) - 1]["id"]


def menu(read=input) -> int:
    models = available()
    if not models:
        print("kiro-cli didn't list its models (is it installed and are you logged in?). Use: kc models set <agent> <model>")
        sys.stdout.write(table([], use_color=sys.stdout.isatty()))
        return 0
    while True:
        sys.stdout.write(table(models, numbered=True, use_color=sys.stdout.isatty() and not os.environ.get("NO_COLOR")))
        try:
            pick = read("\nPick an agent to change (number), or press Enter to finish: ").strip()
            if not pick:
                return 0
            if not pick.isdigit() or not 1 <= int(pick) <= len(AGENTS):
                print(f"'{pick}' isn't one of 1-{len(AGENTS)}.")
                continue
            agent = AGENTS[int(pick) - 1][0]
            model = choose(models, agent, read)
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        except ModelsError as e:
            print(e)
            continue
        if model is None:
            continue
        print(reset(agent) if model == "" else set_model(agent, model, models))


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("cmd", nargs="?", choices=("set", "reset", "apply", "same"))
    ap.add_argument("args", nargs="*")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "set":
            if len(a.args) != 2:
                ap.error("set needs <agent> <model>, e.g. kc models set qa claude-haiku-4.5")
            print(set_model(*a.args))
        elif a.cmd == "reset":
            if len(a.args) != 1:
                ap.error("reset needs <agent> or all")
            print(reset(a.args[0]))
        elif a.cmd == "apply":
            done = apply()
            if done:
                print("models: your choices re-applied (" + ", ".join(done) + ")")
        elif a.cmd == "same":
            if len(a.args) != 2:
                ap.error("same needs two agent files")
            return 0 if same(Path(a.args[0]), Path(a.args[1])) else 1
        elif a.json:
            print(json.dumps({a_[0]: current(a_[0]) for a_ in AGENTS}, indent=2))
        elif a.list or not (sys.stdin.isatty() and sys.stdout.isatty()):
            sys.stdout.write(table(available(), use_color=sys.stdout.isatty()))
        else:
            return menu()
    except ModelsError as e:
        print(f"models: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
