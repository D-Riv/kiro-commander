#!/usr/bin/env python3
"""commands.py — `kc commands`: every kc command, what it does, and (in a terminal) a menu to run one.
  kc commands            the list, grouped, with each command's other options under it (kc env list, kc watch --once…),
                         then "Pick a number (or 2a for an option) to run it, or Enter to quit"
  kc commands --list     the list only (no menu); what you get when the output isn't a terminal
  kc commands --names    just the command words, one per line (kc.sh's typo check reads these)
  kc help                the same as kc commands
This file is the one place the commands are listed: add a command to kc.sh and add it here, and the menu, the typo
check and tests/test_commands.py all follow. A command that needs something (a PR url, a Storybook url) asks for it.
stdlib only.
"""
from __future__ import annotations
import argparse
import os
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

PACK = Path(__file__).resolve().parent.parent

# (group, [(command, needs, what it does)]). `needs` is what the menu asks for before running it ("" = nothing).
COMMANDS: list[tuple[str, list[tuple[str, str, str]]]] = [
    ("Get started", [
        ("kc doctor", "", "Check your install and workspace, and say how to fix anything that's wrong."),
        ("kc env", "", "Save the secrets your repos need (hidden prompt, never shown to the agent)."),
        ("kc onboard", "", "Set up this workspace once: boards, tenants, base branch, labels."),
        ("kc update", "", "Get the latest kiro-commander and reinstall the agents."),
        ("kc models", "", "See which AI model each agent uses and its credit cost, and change it."),
    ]),
    ("Build tickets", [
        ("kc add", "a Storybook url, or a component name (optional)", "Create a ticket: pick a playbook, review the draft, file it."),
        ("kc run", "", "Work the board: build, review, security, QA, then wait for your approval to merge."),
        ("kc status", "", "See every ticket by stage, what's running, and why anything is blocked."),
        ("kc stop", "", "Stop the run cleanly. The next kc run picks up where it left off."),
    ]),
    ("QA", [
        ("kc qa", "", "Pick a Strapi plugin; build its QA suite, or replay it on an isolated Strapi with no AI."),
    ]),
    ("Security", [
        ("kc audit", "", "Pick repos or Strapi plugins; a deep security audit fixes what it can and opens draft PRs."),
    ]),
    ("Review other people's PRs", [
        ("kc review", "the PR url", "Review a PR (and the PRs it ships with); you approve each comment before it's posted."),
        ("kc apply review", "the PR url", "Apply the feedback left on a PR you wrote: you approve a plan, it commits and pushes to the branch."),
        ("kc rereview", "the PR url", "Review it again after the author's fixes. Same as kc review."),
        ("kc watch", "", "Get told when the author pushes to a PR you reviewed. Ctrl-C to stop."),
    ]),
    ("Help", [
        ("kc commands", "", "This list. Also: kc help."),
        ("kc", "", "Open a chat with the kiro-commander agent and type what you want."),
    ]),
]


# The other ways to run a command: (usage, what it does). In a usage, <words> and CAPITALS are what you fill in; the menu asks for them.
VARIANTS: dict[str, list[tuple[str, str]]] = {
    "kc doctor": [("kc doctor --root DIR", "Check a workspace other than the folder you're in.")],
    "kc env": [("kc env list", "Show which secrets are set and where from (names only, never values)."),
               ("kc env set NAME", "Set or replace one secret (hidden prompt)."),
               ("kc env unset NAME", "Remove one saved secret by its name.")],
    "kc models": [("kc models --list", "Just the table, no menu."),
                  ("kc models set AGENT MODEL", "Set one without the menu, e.g. kc models set qa claude-haiku-4.5."),
                  ("kc models reset AGENT", "Put one agent (or all) back to Kiro's default.")],
    "kc qa": [("kc qa status", "Is each plugin's suite still true? What changed, and what has no test."),
              ("kc qa run <number>", "Replay a plugin's committed suite on an isolated Strapi. No AI, no tokens."),
              ("kc qa build <number>", "Have the agent create or refresh the plugin's suite and open a draft PR.")],
    "kc audit": [("kc audit <numbers>", "Audit that entry without being asked; several like 1,3,5-7 or all run one by one."),
                 ("kc audit bulk", "Pick several repos and plugins; each is audited in turn, ending with a summary."),
                 ("kc audit <number> --focus \"<feature>\"", "Audit one feature, e.g. \"user interest tracking\" (--path for a folder)."),
                 ("kc audit --list", "Just print the list of things you can audit.")],
    "kc add": [("kc add <storybook url>", "Go straight to the new-component playbook for that story.")],
    "kc watch": [("kc watch <pr url>", "Start watching a PR you reviewed by hand."),
                 ("kc watch --once", "Check once, say what changed, and exit."),
                 ("kc watch list", "Show the PRs being watched."),
                 ("kc watch remove <pr url>", "Stop watching a PR and drop it from the list."),
                 ("kc watch --interval SECONDS", "Check this often instead of every 5 minutes (30 at the least)."),
                 ("kc watch --no-notify", "Print what changed, without a macOS notification.")],
    "kc commands": [("kc commands --list", "Just the list, no menu.")],
    "kc": [('kc "<message>"', "Open the chat with your first message already sent.")],
}
PLACEHOLDER = __import__("re").compile(r'^"?<[^>]+>"?$|^[A-Z][A-Z_]+$')
TOKEN = __import__("re").compile(r'"<[^>]+>"|<[^>]+>|\S+')


def flat() -> list[tuple[str, str, str]]:
    return [c for _, cmds in COMMANDS for c in cmds]


def names() -> list[str]:
    """The first word after `kc` of every command (what the typo check compares against)."""
    out = []
    for cmd, _, _ in flat():
        word = cmd.split()[1] if len(cmd.split()) > 1 else ""
        if word and word not in out:
            out.append(word)
    return out + ["help"]


def color() -> bool:
    return sys.stdout.isatty() and not os.environ.get("NO_COLOR") and os.environ.get("TERM") != "dumb"


def render(numbered: bool, use_color: bool) -> str:
    bold = (lambda s: f"\033[1m{s}\033[0m") if use_color else (lambda s: s)
    dim = (lambda s: f"\033[2m{s}\033[0m") if use_color else (lambda s: s)
    cyan = (lambda s: f"\033[36m{s}\033[0m") if use_color else (lambda s: s)
    width = max([len(c) for c, _, _ in flat()] + [6 + len(u) for vs in VARIANTS.values() for u, _ in vs]) + 2
    cols = shutil.get_terminal_size((100, 24)).columns
    num_w = 4 if numbered else 2
    side = 2 + num_w + width + 30 <= cols  # room for the explanation beside the command; else it goes underneath

    def entry(head: str, styled: str, text: str) -> list[str]:
        if side:
            indent = 2 + num_w + width
            wrapped = textwrap.wrap(text, cols - indent - 1) or [""]
            pad = " " * (width - len(head))
            return [f"{styled}{pad}{wrapped[0]}"] + [" " * indent + w for w in wrapped[1:]]  # wraps under its text, never cut
        indent = " " * (2 + num_w + (8 if head.startswith(" ") else 4))  # just under its own line
        return [styled] + [indent + w for w in textwrap.wrap(text, max(20, cols - len(indent) - 1))]

    lines, n = ["", bold("kiro-commander commands"), ""], 0
    for group, cmds in COMMANDS:
        lines.append(bold(group))
        for cmd, needs, what in cmds:
            n += 1
            num = f"{n:>2}. " if numbered else "  "
            lines += [f"  {num}" + entry(cmd, cyan(cmd), what)[0]] + entry(cmd, cyan(cmd), what)[1:]
            for k, (usage, does) in enumerate(VARIANTS.get(cmd, [])):
                sub = f"{chr(97 + k)}. " if numbered else "   "
                first, *rest = entry("   " + sub + usage, "   " + sub + dim(usage), does)
                lines += [f"  {' ' * len(num)}{first}"] + rest
        lines.append("")
    lines += [dim(l) for l in textwrap.wrap("<words> and CAPITALS are what you fill in. In a kc chat, type the same thing with a slash: /kc add, /kc review <url>, /kc status.", max(30, cols - 1))]
    return "\n".join(lines) + "\n"


def command_line(cmd: str, extra: str) -> list[str]:
    parts = cmd.split()[1:]
    return ["bash", str(PACK / "scripts" / "kc.sh"), *parts, *([extra] if extra else [])]


def fill(usage: str, read) -> list[str] | None:
    """The words of a variant's usage, asking for each placeholder. None when a required one is left empty."""
    out = []
    for tok in TOKEN.findall(usage)[1:]:
        if PLACEHOLDER.match(tok):
            label = tok.strip('"<>').replace("_", " ").lower()
            value = read(f"{label[0].upper() + label[1:]}: ").strip()
            if not value:
                print(f"{usage} needs {label}.")
                return None
            out.append(value)
        else:
            out.append(tok)
    return out


def menu(read=input, run=None) -> int:
    run = run or (lambda argv: os.execvp(argv[0], argv))
    items = flat()
    sys.stdout.write(render(True, color()))
    try:
        pick = read("Pick a number (or a number and letter, like 2a) to run it, or press Enter to quit: ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        print()
        return 0
    if not pick:
        return 0
    m = __import__("re").fullmatch(r"(\d+)([a-z]?)", pick)
    if not m or not 1 <= int(m.group(1)) <= len(items):
        print(f"'{pick}' isn't one of 1-{len(items)}.")
        return 2
    cmd, needs, _ = items[int(m.group(1)) - 1]
    if m.group(2):
        variants = VARIANTS.get(cmd, [])
        k = ord(m.group(2)) - 97
        if k >= len(variants):
            print(f"{cmd} has no option {m.group(2)}." if variants else f"{cmd} has no other options.")
            return 2
        usage = variants[k][0]
        try:
            words = fill(usage, read)
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if words is None:
            return 2
        print(f"→ kc {' '.join(words)}\n")
        run(["bash", str(PACK / "scripts" / "kc.sh"), *words])
        return 0
    if cmd == "kc commands":
        return 0
    extra = ""
    if needs:
        optional = "(optional)" in needs
        try:
            extra = read(f"{needs[0].upper() + needs[1:]}: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if not extra and not optional:
            print(f"{cmd} needs {needs}.")
            return 2
    print(f"→ {cmd}{' ' + extra if extra else ''}\n")
    run(command_line(cmd, extra))
    return 0


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--list", action="store_true", help="print the list without the menu")
    ap.add_argument("--names", action="store_true", help="the command words, one per line")
    a = ap.parse_args(argv)
    if a.names:
        print("\n".join(names()))
        return 0
    if a.list or not (sys.stdin.isatty() and sys.stdout.isatty()):
        sys.stdout.write(render(False, color()))
        return 0
    return menu()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
