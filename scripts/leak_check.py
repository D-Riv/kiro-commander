#!/usr/bin/env python3
"""leak_check.py — fail if any file (or any commit message/added line in history) matches a private denylist.
  leak_check.py [--denylist FILE] [--history] [ROOT]
The denylist is one case-insensitive regex per line (# comments allowed). It is NOT in this repo: keep it outside
(default ~/.kiro/kiro-commander/denylist.txt, or $KC_DENYLIST) so the list itself never leaks. Prints file:line only,
never the matching text. Exit 1 on any hit, 2 if the denylist is missing. stdlib only."""
import argparse, os, re, subprocess, sys
from pathlib import Path

def load(path: Path) -> re.Pattern:
    pats = [l.strip() for l in path.read_text().splitlines() if l.strip() and not l.lstrip().startswith("#")]
    return re.compile("|".join(f"(?:{p})" for p in pats), re.I)

def scan_tree(root: Path, rx: re.Pattern) -> list[str]:
    files = subprocess.run(["git", "-C", str(root), "ls-files", "-co", "--exclude-standard"], capture_output=True, text=True).stdout.split("\n")
    hits = []
    for rel in filter(None, files):
        if rx.search(rel): hits.append(f"{rel}: path")
        try: lines = (root / rel).read_text(encoding="utf-8").splitlines()
        except (UnicodeDecodeError, OSError): continue
        hits += [f"{rel}:{n}" for n, l in enumerate(lines, 1) if rx.search(l)]
    return hits

def scan_history(root: Path, rx: re.Pattern) -> list[str]:
    out = subprocess.run(["git", "-C", str(root), "log", "--all", "-p", "--format=commit %H%n%an <%ae>%n%B"], capture_output=True, text=True).stdout
    commit, hits = "", []
    for l in out.splitlines():
        if l.startswith("commit "): commit = l[7:19]
        elif rx.search(l): hits.append(f"history {commit}")
    return sorted(set(hits))

def main() -> int:
    ap = argparse.ArgumentParser(); ap.add_argument("root", nargs="?", default="."); ap.add_argument("--history", action="store_true")
    ap.add_argument("--denylist", default=os.environ.get("KC_DENYLIST", str(Path.home() / ".kiro/kiro-commander/denylist.txt")))
    a = ap.parse_args(); dl = Path(a.denylist)
    if not dl.is_file(): print(f"leak_check: no denylist at {dl}", file=sys.stderr); return 2
    rx, root = load(dl), Path(a.root)
    hits = scan_tree(root, rx) + (scan_history(root, rx) if a.history else [])
    print("\n".join(hits) if hits else "leak_check: clean")
    return 1 if hits else 0

if __name__ == "__main__": sys.exit(main())
