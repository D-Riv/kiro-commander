#!/usr/bin/env python3
"""env.py — `kc env`: keep the secrets your repos need in one private file, out of the chat.

  kc env                 ask (hidden prompt) for every secret this workspace's repos reference and you haven't set
  kc env list            names only, and where each comes from (never a value)
  kc env set NAME        set one by hand: hidden prompt, or pipe the value in on stdin
  kc env unset NAME

The secrets file is <registry>/secrets.env (default ~/.kiro/kiro-commander/secrets.env), mode 600, outside the
pack and git. It is NOT loaded into the agent's environment: the lanes install packages through
scripts/npm_secure.py, which reads the file itself and scrubs npm's output, so the agent can't print the value.
Which names are needed is read from each repo's .npmrc (`${VAR}`), names only. Values are never printed, logged
or put in a command line. Run this in your terminal, never in the chat. stdlib only.
"""
from __future__ import annotations
import getpass, os, re, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import config_paths as reg  # noqa: E402

NAME = re.compile(r"^[A-Z][A-Z0-9_]*$")
LINE = re.compile(r"^([A-Z][A-Z0-9_]*)=(.*)$")


def secrets_path() -> Path:
    return reg.ROOT / "secrets.env"


def load(path: Path | None = None) -> dict[str, str]:
    p = path or secrets_path()
    out: dict[str, str] = {}
    if p.is_file():
        for line in p.read_text(errors="ignore").splitlines():
            m = LINE.match(line)
            if m and m.group(2):
                out[m.group(1)] = m.group(2)
    return out


def save(values: dict[str, str], path: Path | None = None) -> None:
    p = path or secrets_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)  # private from the first byte
    with os.fdopen(fd, "w") as f:
        f.write("# kiro-commander secrets: written by `kc env`. Mode 600. Never commit or share this file.\n")
        f.writelines(f"{k}={v}\n" for k, v in sorted(values.items()))
    os.chmod(tmp, 0o600)
    os.replace(tmp, p)


def valid(name: str, value: str) -> str | None:
    """None when fine, else why not."""
    if not NAME.match(name):
        return f"'{name}' is not a valid name (use capitals, digits and _, e.g. FONTAWESOME_NPM_TOKEN)"
    if not value.strip():
        return "the value is empty"
    if "\n" in value or "\r" in value:
        return "the value has a line break; it must be one line"
    return None


def read_value(prompt: str) -> str:
    if sys.stdin.isatty():
        return getpass.getpass(prompt)
    print(prompt, file=sys.stderr)  # piped input: show what is being asked, never the value
    return sys.stdin.readline().rstrip("\n")  # `echo "$TOKEN" | kc env set NAME`


def needed() -> dict[str, list[str]]:
    """{secret name: [repos that reference it]} for the workspace in the current folder (names only)."""
    import preflight
    import verify_detect
    root = reg.find_workspace_root() or Path.cwd()
    repos = [p for _, p in verify_detect.workspace_repos(root) if (p / ".git").is_dir()]
    return {s["name"]: s["repos"] for s in preflight.secrets(repos)}


def source(name: str, stored: dict[str, str]) -> str:
    if name in stored:
        return "saved by kc env"
    return "exported in this terminal" if os.environ.get(name) else "missing"


def cmd_interactive() -> int:
    need = needed()
    if not need:
        print("No repo in this folder references a secret, so there is nothing to set.\n"
              "(To store one anyway: kc env set NAME)")
        return 0
    stored, changed = load(), 0
    for name, repos in need.items():
        if source(name, stored) != "missing":
            print(f"✅ {name}: {source(name, stored)}")
            continue
        value = read_value(f"{name} (needed by {', '.join(repos)}); paste it, nothing will show, Enter to skip: ")
        if not value.strip():
            print(f"⚠️  {name}: skipped. Runs will stop until it is set (kc env set {name}).")
        elif (why := valid(name, value)):
            print(f"❌ {name}: not saved, {why}.")
        else:
            stored[name] = value
            changed += 1
            print(f"✅ {name}: saved")
    if changed:
        save(stored)
        print(f"\nSaved to {secrets_path()} (readable only by you). Now run: kc onboard")
    return 1 if any(source(n, stored) == "missing" for n in need) else 0


def main(argv: list[str]) -> int:
    sub = argv[0] if argv else ""
    if sub in ("", "list") and len(argv) <= 1:
        if sub == "":
            return cmd_interactive()
        stored = load()
        names = sorted(set(stored) | set(needed()))
        for n in names or ["(none)"]:
            print(f"{n}: {source(n, stored)}" if names else n)
        return 0
    if sub == "set" and len(argv) == 2:
        value = read_value(f"{argv[1]}: ")
        if (why := valid(argv[1], value)):
            print(f"kc env: not saved, {why}.", file=sys.stderr)
            return 2
        stored = load(); stored[argv[1]] = value; save(stored)
        print(f"✅ {argv[1]}: saved")
        return 0
    if sub == "unset" and len(argv) == 2:
        stored = load()
        if stored.pop(argv[1], None) is None:
            print(f"{argv[1]}: wasn't saved by kc env")
            return 1
        save(stored)
        print(f"{argv[1]}: removed")
        return 0
    print(__doc__.split("\n\n")[0] + "\n\nusage: kc env [list | set NAME | unset NAME]", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
