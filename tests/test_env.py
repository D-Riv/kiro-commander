#!/usr/bin/env python3
"""Offline test of scripts/env.py (`kc env`): private file, validation, no value ever printed, the workspace
scan, and that no lane agent may read the secrets file.
    python3 tests/test_env.py
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PACK = Path(__file__).resolve().parent.parent
VALUE = "tok_S3CRET-value/with=odd+chars"


class Env(unittest.TestCase):
    def setUp(self):
        self.t = Path(tempfile.mkdtemp())
        self.home = self.t / "home"
        self.file = self.home / "secrets.env"

    def kc_env(self, *args, stdin="", cwd=None, **env):
        e = dict(os.environ, KIRO_COMMANDER_HOME=str(self.home), **env)
        e.pop("FONTAWESOME_NPM_TOKEN", None) if "FONTAWESOME_NPM_TOKEN" not in env else None
        return subprocess.run([sys.executable, str(PACK / "scripts/env.py"), *args], input=stdin, capture_output=True,
                              text=True, env=e, cwd=str(cwd or self.t))

    def workspace(self):
        ws = self.t / "ws"
        for name, npmrc in (("fe", "//npm.example/:_authToken=${FONTAWESOME_NPM_TOKEN}\n"), ("api", "")):
            d = ws / name; d.mkdir(parents=True)
            subprocess.run(["git", "init", "-q", str(d)], check=True)
            subprocess.run(["git", "-C", str(d), "remote", "add", "origin", f"git@github.com:acme/{name}.git"], check=True)
            if npmrc:
                (d / ".npmrc").write_text(npmrc)
        return ws

    def test_set_saves_privately_and_never_prints_the_value(self):
        r = self.kc_env("set", "MY_TOKEN", stdin=VALUE + "\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn(VALUE, r.stdout + r.stderr)
        self.assertEqual(self.file.stat().st_mode & 0o777, 0o600)
        self.assertIn(f"MY_TOKEN={VALUE}\n", self.file.read_text())  # `=`, `/` and `+` survive intact
        self.assertFalse(list(self.home.glob("*.tmp")), "temp file left behind")

    def test_list_shows_names_and_sources_only(self):
        self.kc_env("set", "A_TOKEN", stdin=VALUE + "\n")
        r = self.kc_env("list", EXPORTED_ONE="x")
        self.assertIn("A_TOKEN: saved by kc env", r.stdout)
        self.assertNotIn(VALUE, r.stdout)

    def test_empty_values_in_the_file_do_not_count_as_set(self):
        self.home.mkdir(parents=True)
        self.file.write_text("EMPTY=\nGOOD=1\n# comment\nnot a line\n")
        out = self.kc_env("list").stdout
        self.assertIn("GOOD: saved by kc env", out)
        self.assertNotIn("EMPTY: saved", out)

    def test_unset_removes_and_keeps_others(self):
        self.kc_env("set", "ONE", stdin="1\n"); self.kc_env("set", "TWO", stdin="2\n")
        self.assertEqual(self.kc_env("unset", "ONE").returncode, 0)
        text = self.file.read_text()
        self.assertIn("TWO=2", text); self.assertNotIn("ONE=", text)
        self.assertEqual(self.kc_env("unset", "NOPE").returncode, 1)

    def test_rejects_bad_names_and_values_without_writing(self):
        for name, value in (("OK_NAME", "ab\rcd"), ("lower", "x"), ("1BAD", "x"), ("A B", "x"), ("OK_NAME", ""), ("OK_NAME", "   ")):
            with self.subTest(name=name, value=value):
                r = self.kc_env("set", name, stdin=value + "\n")
                self.assertEqual(r.returncode, 2, r.stdout)
        self.assertFalse(self.file.exists())

    def test_interactive_asks_only_for_missing_names_of_this_workspace(self):
        ws = self.workspace()
        r = self.kc_env(cwd=ws, stdin=VALUE + "\n")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("FONTAWESOME_NPM_TOKEN (needed by fe)", r.stderr)  # the prompt
        self.assertNotIn(VALUE, r.stdout + r.stderr)
        self.assertIn("kc onboard", r.stdout)
        # second run: nothing left to ask
        r = self.kc_env(cwd=ws, stdin="")
        self.assertEqual(r.returncode, 0)
        self.assertIn("✅ FONTAWESOME_NPM_TOKEN: saved by kc env", r.stdout)

    def test_interactive_skip_leaves_it_missing(self):
        r = self.kc_env(cwd=self.workspace(), stdin="\n")
        self.assertEqual(r.returncode, 1)
        self.assertIn("skipped", r.stdout)
        self.assertFalse(self.file.exists())

    def test_exported_in_terminal_counts_as_set(self):
        r = self.kc_env(cwd=self.workspace(), stdin="", FONTAWESOME_NPM_TOKEN="x")
        self.assertEqual(r.returncode, 0)
        self.assertIn("exported in this terminal", r.stdout)

    def test_no_secrets_referenced(self):
        d = self.t / "plain"; d.mkdir()
        r = self.kc_env(cwd=d, stdin="")
        self.assertEqual(r.returncode, 0)
        self.assertIn("nothing to set", r.stdout)


class AgentsCannotReadTheSecretsFile(unittest.TestCase):
    """Guard: the lanes may run `npm install` with the token in their environment, but must not be able to open the file."""

    def test_every_agent_denies_tool_and_shell_access(self):
        for f in sorted((PACK / "agents").glob("*.json")):
            with self.subTest(agent=f.stem):
                rules = json.loads(f.read_text())["permissions"]["rules"]
                fs = [r for r in rules if r["capability"] == "fs_read" and r["effect"] == "deny"]
                sh = [m for r in rules if r["capability"] == "shell" and r["effect"] == "deny" for m in r["match"]]
                self.assertTrue(any("**/secrets.env" in r["match"] for r in fs), "read tool must be denied")
                self.assertIn("*secrets.env*", sh)


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]], verbosity=1)
