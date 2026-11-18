#!/usr/bin/env python3
"""npm_secure.py — run `npm install` / `npm ci` with the secrets saved by `kc env`, without ever giving them to the agent.

  python3 ~/.kiro/skills/kiro-commander/scripts/npm_secure.py install|ci [--prefer-offline ...] [package ...]

The lane agents run this instead of a bare `npm install` in a repo whose .npmrc needs a token. The token is
read from the private secrets file here, passed only to the npm child process, and every line npm prints is
scrubbed of the token (plain, URL-encoded and base64) before it reaches the agent. The agent's own environment
never contains it, so `echo $NAME`, `printenv` and `node -e process.env` print nothing.

Only install-style subcommands, a short list of harmless flags and plain package specs are accepted, so this
can't be used to run arbitrary npm scripts with the token. Exit status is npm's. stdlib only.
"""
from __future__ import annotations
import base64, os, re, shutil, subprocess, sys
from pathlib import Path
from urllib.parse import quote

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import env as kcenv  # noqa: E402

SUBCOMMANDS = {"install", "i", "ci", "add"}
FLAGS = {"--prefer-offline", "--no-audit", "--no-fund", "--legacy-peer-deps", "--silent", "--save-dev", "-D",
         "--save-exact", "-E", "--no-save", "--ignore-scripts"}
LOGLEVEL = re.compile(r"^--loglevel=(silent|error|warn|notice|http|info)$")
SPEC = re.compile(r"^[@A-Za-z0-9][@A-Za-z0-9._/~^<>=-]*$")  # a registry package spec: no URLs (':'), local paths or shell characters


def check_args(argv: list[str]) -> str | None:
    """None when the arguments are acceptable, else why not."""
    if not argv or argv[0] not in SUBCOMMANDS:
        return f"only {', '.join(sorted(SUBCOMMANDS))} are allowed here (got {argv[0] if argv else 'nothing'})"
    for a in argv[1:]:
        if a.startswith("-"):
            if a not in FLAGS and not LOGLEVEL.match(a):
                return f"flag {a} is not allowed here"
        elif not SPEC.match(a) or ".." in a:
            return f"'{a}' is not a plain package name or version"
    return None


def scrubbers(values: list[str]) -> list[str]:
    out: list[str] = []
    for v in values:
        if len(v) >= 4:  # shorter values would mangle ordinary output
            out += [v, quote(v, safe=""), base64.b64encode(v.encode()).decode()]
    return sorted(set(out), key=len, reverse=True)


def scrub(line: str, secrets: list[str]) -> str:
    for s in secrets:
        line = line.replace(s, "***")
    return line


def main(argv: list[str]) -> int:
    why = check_args(argv)
    if why:
        print(f"npm_secure: {why}", file=sys.stderr)
        return 2
    npm = shutil.which("npm")
    if not npm:
        print("npm_secure: npm not found: install Node.js", file=sys.stderr)
        return 127
    saved = kcenv.load()
    env = {**saved, **os.environ}  # a variable the user exported in their terminal still wins
    hide = scrubbers(list(saved.values()) + [os.environ[n] for n in saved if os.environ.get(n)])
    proc = subprocess.Popen([npm, *argv], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env, bufsize=1)
    assert proc.stdout is not None
    for line in proc.stdout:
        sys.stdout.write(scrub(line, hide))
        sys.stdout.flush()
    return proc.wait()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
