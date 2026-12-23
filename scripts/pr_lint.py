#!/usr/bin/env python3
"""pr_lint.py — does this PR follow the pipeline's PR template (references/pr-template.md, the owner's /to-pr)?

  pr_lint.py --title T --body-file F --branch B        check text you are about to submit
  pr_lint.py --pr N [--repo owner/name]                 check an open PR through `gh` (title, body, head branch)

Checks: title present, at most 70 characters, no trailing period · branch uses `-`, never `/`, and ends in `-<your initials>` (scripts/initials.py; `-jd` for Jane Doe) ·
all six sections present, in order, with real content (no template placeholders left) · the Related section
points at something (#n or a link) · the checklist has all eleven items · the markdown renders (md_lint.py: closed code blocks,
tables whose rows match their header, no HTML GitHub strips). Exit 0 clean, 1 with every problem listed.
It checks form, not truth: whether the checklist ticks are honest is the Review lane's judgement. stdlib only.
"""
from __future__ import annotations
import argparse, json, re, subprocess, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import md_lint  # noqa: E402

SECTIONS = ("📋 Summary", "🧩 What Changed", "🧪 How to Test", "📂 Affected Files / Areas",
            "📍 Related Pull Request, Issues, or Tickets", "✅ Checklist")
PLACEHOLDERS = ("[Component/File/Function]", "[filename.js]", "[useExample]", "[state management/loading/etc.]",
                "[GitHub pull request number]", "[GitHub issue number]", "Briefly explain what this PR does",
                "Provide clear steps for testing changes", "List all key areas touched by this PR")
BRANCH = re.compile(r"^[a-z0-9][a-z0-9.-]*-[a-z]{2,4}$")  # ends in the author's initials
ITEM = re.compile(r"^\s*- \[[ xX]\] ", re.M)


def lint(title: str, body: str, branch: str, initials: str | None = None) -> list[str]:
    """`initials`: the suffix the branch must end in (default: the person running this, from initials.py)."""
    problems: list[str] = []
    if not title.strip():
        problems.append("title is empty")
    else:
        if len(title) > 70:
            problems.append(f"title is {len(title)} characters (max 70)")
        if title.rstrip().endswith("."):
            problems.append("title ends with a period")
    if initials is None:
        import initials as who
        initials = who.resolve()[0]
    if "/" in branch or not BRANCH.match(branch) or not branch.endswith(f"-{initials}"):
        problems.append(f"branch '{branch}' must use '-' (never '/') and end in your initials '-{initials}', e.g. feature-this-thing-{initials}")
    spots = [(name, body.find(f"## {name}")) for name in SECTIONS]
    for name, at in spots:
        if at < 0:
            problems.append(f"missing the '## {name}' section")
    found = [(n, a) for n, a in spots if a >= 0]
    if [a for _, a in found] != sorted(a for _, a in found):
        problems.append("the template sections are out of order")
    for i, (name, at) in enumerate(found):
        end = found[i + 1][1] if i + 1 < len(found) else len(body)
        text = body[at + len(f"## {name}"):end].strip()
        if not text:
            problems.append(f"'{name}' is empty")
        if name.endswith("Related Pull Request, Issues, or Tickets") and text and not re.search(r"#\d+|https?://", text):
            problems.append("'Related' must reference the ticket or a PR (#n or a link)")
        if name.endswith("Checklist") and len(ITEM.findall(text)) < 11:
            problems.append(f"the checklist has {len(ITEM.findall(text))} items, the template has 11")
    problems += [f"template placeholder left in the body: {p}" for p in PLACEHOLDERS if p in body]
    problems += [f"the body would not render on GitHub: {e}" for e in md_lint.lint(body)["errors"]]
    return problems


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--title")
    ap.add_argument("--body-file")
    ap.add_argument("--branch")
    ap.add_argument("--pr", type=int)
    ap.add_argument("--repo")
    ap.add_argument("--initials", help="the suffix the branch must end in (default: yours, from initials.py; Review passes the PR author's)")
    a = ap.parse_args(argv)
    if a.pr:
        cmd = ["gh", "pr", "view", str(a.pr), "--json", "title,body,headRefName"] + (["--repo", a.repo] if a.repo else [])
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            print(f"pr_lint: gh failed: {r.stderr.strip()}", file=sys.stderr)
            return 2
        d = json.loads(r.stdout)
        title, body, branch = d["title"], d["body"], d["headRefName"]
    elif a.title is not None and a.body_file and a.branch:
        title, body, branch = a.title, open(a.body_file).read(), a.branch
    else:
        ap.error("give --pr N, or --title, --body-file and --branch")
    problems = lint(title, body, branch, a.initials.lower() if a.initials else None)
    for p in problems:
        print(f"✗ {p}")
    print("PR matches the template." if not problems else f"{len(problems)} problem(s): fix them (references/pr-template.md).")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
