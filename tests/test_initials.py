#!/usr/bin/env python3
"""Offline test of scripts/initials.py: the branch suffix is the initials of whoever runs kiro-commander, read from their GitHub
name (or git, or the login), saved once so a ticket's branches keep it, and overridable with KC_INITIALS.
    python3 tests/test_initials.py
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
import initials as I  # noqa: E402


class FromName(unittest.TestCase):
    def test_first_letter_of_the_first_and_last_word(self):
        for name, want in (("Jane Doe", "jd"), ("Ana María López-Díaz", "ad"), ("Jean-Luc Picard", "jp"), ("Mary Ann Smith", "ms"),
                           ("  bob   jones ", "bj"), ("JDoe", "jd"), ("dana", "da"), ("Zoë Ölz", "zo"), ("dev@x.com", "de")):
            with self.subTest(name):
                self.assertEqual(I.from_name(name), want)

    def test_nothing_usable_gives_none(self):
        for name in (None, "", "   ", "123", "x", "李雷"):
            with self.subTest(name):
                self.assertIsNone(I.from_name(name))


FAKE_GH = '#!/usr/bin/env python3\nimport json,os,sys\nif sys.argv[1:3]==["api","user"]:\n    print(os.environ.get("GH_USER","")); sys.exit(0 if os.environ.get("GH_USER") else 1)\nsys.exit(1)\n'


class Resolve(unittest.TestCase):
    def setUp(self):
        self.t = Path(tempfile.mkdtemp())
        (self.t / "bin").mkdir()
        (self.t / "bin/gh").write_text(FAKE_GH); (self.t / "bin/gh").chmod(0o755)
        (self.t / "home").mkdir()

    def run_cli(self, gh_user=None, git_name=None, **env):
        e = {"PATH": f"{self.t / 'bin'}:/usr/bin:/bin", "HOME": str(self.t / "home"), "KIRO_COMMANDER_HOME": str(self.t / "kc"),
             "GH_USER": json.dumps(gh_user) if gh_user else "", **env}
        if git_name:
            subprocess.run(["git", "config", "--global", "user.name", git_name], env=e, check=True)
        r = subprocess.run([sys.executable, str(PACK / "scripts/initials.py"), "--json"], capture_output=True, text=True, env=e)
        return r.returncode, (json.loads(r.stdout) if r.returncode == 0 else r.stderr)

    def saved(self):
        f = self.t / "kc/user.json"
        return json.loads(f.read_text()) if f.exists() else None

    def test_the_github_name_wins_and_is_saved(self):
        self.assertEqual(self.run_cli({"login": "janedoe_acme", "name": "Jane Doe"}, "Someone Else"), (0, {"initials": "jd", "source": "your GitHub name"}))
        self.assertEqual(self.saved()["initials"], "jd")

    def test_once_saved_a_new_display_name_does_not_rename_branches(self):
        self.run_cli({"login": "x", "name": "Jane Doe"})
        code, out = self.run_cli({"login": "x", "name": "Pat Kim"})
        self.assertEqual(out["initials"], "jd")
        os.remove(self.t / "kc/user.json")
        self.assertEqual(self.run_cli({"login": "x", "name": "Pat Kim"})[1]["initials"], "pk")

    def test_no_github_name_falls_back_to_git_then_the_login(self):
        self.assertEqual(self.run_cli({"login": "jdoe", "name": None}, "Jane Doe")[1], {"initials": "jd", "source": "git config user.name"})
        os.remove(self.t / "kc/user.json")
        subprocess.run(["git", "config", "--global", "--unset", "user.name"], env={"HOME": str(self.t / "home"), "PATH": "/usr/bin:/bin"})
        self.assertEqual(self.run_cli({"login": "alexsmith", "name": ""})[1], {"initials": "al", "source": "your GitHub login"})

    def test_kc_initials_overrides_and_is_checked(self):
        self.assertEqual(self.run_cli({"login": "x", "name": "Jane Doe"}, KC_INITIALS="ABC")[1], {"initials": "abc", "source": "KC_INITIALS"})
        code, err = self.run_cli(KC_INITIALS="a1")
        self.assertNotEqual(code, 0)
        self.assertIn("2-4 letters", err)

    def test_nothing_to_go_on_is_an_error_not_a_guess(self):
        code, err = self.run_cli()
        self.assertNotEqual(code, 0)
        self.assertIn("KC_INITIALS", err)
        self.assertIsNone(self.saved())


class Lint(unittest.TestCase):
    def test_pr_lint_uses_the_initials_of_the_person_running_it(self):
        import pr_lint
        sys.path.insert(0, str(PACK / "tests"))
        import test_pr_lint as fx  # the GOOD body and TITLE fixtures
        ns = {"TITLE": fx.TITLE, "GOOD": fx.GOOD}
        os.environ["KC_INITIALS"] = "pk"
        try:
            self.assertEqual(pr_lint.lint(ns["TITLE"], ns["GOOD"], "feature-x-1-pk"), [])
            self.assertTrue(any("'-pk'" in p for p in pr_lint.lint(ns["TITLE"], ns["GOOD"], "feature-x-1-jd")))
        finally:
            del os.environ["KC_INITIALS"]


if __name__ == "__main__":
    unittest.main()
