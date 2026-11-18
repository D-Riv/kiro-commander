#!/usr/bin/env python3
"""stack_launch.py — exec a command in a new session with an env file exported.

Used by stack.sh:  stack_launch.py <envfile|-> <command> [args...]

Every KEY=VALUE line of the env file is put into the environment (surrounding quotes
stripped), so secrets reach the service without appearing on any command line. The
new session lets `stack.sh down` stop the service and all its children as one group.
stdlib only.
"""
import os
import re
import sys

LINE = re.compile(r"\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$")


def load(path: str) -> dict:
    env = {}
    with open(path) as fh:
        for raw in fh:
            m = LINE.match(raw.rstrip("\n"))
            if not m:
                continue
            value = m.group(2).strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
                value = value[1:-1]
            env[m.group(1)] = value
    return env


def main(argv: list) -> None:
    if len(argv) < 2:
        sys.exit("usage: stack_launch.py <envfile|-> <command> [args...]")
    envfile, cmd = argv[0], argv[1:]
    if envfile != "-":
        os.environ.update(load(envfile))
    os.setsid()
    os.execvp(cmd[0], cmd)


if __name__ == "__main__":
    main(sys.argv[1:])
