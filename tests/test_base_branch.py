#!/usr/bin/env python3
"""Offline test of scripts/base_branch.py: dev when it exists, else the repo's default, with a note.
    python3 tests/test_base_branch.py
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PACK = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PACK / "scripts"))
import base_branch  # noqa: E402

ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}


def sh(*args, cwd=None):
    subprocess.run(args, check=True, capture_output=True, cwd=cwd, env=ENV)


def make_repo(root: Path, name: str, branches: list[str], default: str) -> Path:
    """A clone whose origin has exactly `branches`, with `default` as origin/HEAD."""
    bare, work = root / f"{name}.git", root / name
    sh("git", "init", "-q", "--bare", "-b", default, str(bare))
    seed = root / f"{name}-seed"
    sh("git", "init", "-q", "-b", default, str(seed))
    (seed / "f").write_text("x")
    sh("git", "add", "f", cwd=seed); sh("git", "commit", "-q", "-m", "init", cwd=seed)
    sh("git", "remote", "add", "origin", str(bare), cwd=seed)
    for b in branches:
        sh("git", "push", "-q", "origin", f"{default}:{b}", cwd=seed)
    sh("git", "clone", "-q", str(bare), str(work))
    return work


class Resolve(unittest.TestCase):
    def setUp(self):
        self.t = Path(tempfile.mkdtemp())

    def test_dev_wins_when_it_exists(self):
        r = make_repo(self.t, "with-dev", ["main", "dev"], "main")
        self.assertEqual(base_branch.resolve(r), ("dev", ""))

    def test_falls_back_to_the_default_branch_and_says_so(self):
        r = make_repo(self.t, "no-dev", ["main"], "main")
        branch, note = base_branch.resolve(r)
        self.assertEqual(branch, "main")
        self.assertIn("no `dev` branch", note)
        self.assertIn("target `main`", note)

    def test_master_default(self):
        r = make_repo(self.t, "old", ["master"], "master")
        self.assertEqual(base_branch.resolve(r)[0], "master")

    def test_another_preferred_branch(self):
        r = make_repo(self.t, "r", ["main", "develop"], "main")
        self.assertEqual(base_branch.resolve(r, "develop"), ("develop", ""))
        self.assertEqual(base_branch.resolve(r, "staging")[0], "main")

    def test_nothing_usable_is_reported_not_guessed_silently(self):
        empty = self.t / "empty"; sh("git", "init", "-q", str(empty))
        branch, note = base_branch.resolve(empty)
        self.assertEqual(branch, "dev")
        self.assertIn("neither", note)

    def test_cli_prints_branch_and_explains_on_stderr(self):
        r = make_repo(self.t, "no-dev", ["main"], "main")
        p = subprocess.run([sys.executable, str(PACK / "scripts/base_branch.py"), str(r)], capture_output=True, text=True)
        self.assertEqual(p.stdout.strip(), "main")
        self.assertIn("no `dev` branch", p.stderr)


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]], verbosity=1)
