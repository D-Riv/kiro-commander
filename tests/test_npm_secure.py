#!/usr/bin/env python3
"""Offline test of scripts/npm_secure.py: npm gets the saved token, the caller never sees it, and only install-style
commands are accepted. A fake `npm` stands in for the real one.
    python3 tests/test_npm_secure.py
"""
import base64
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from urllib.parse import quote

PACK = Path(__file__).resolve().parent.parent
TOKEN = "tok_S3CRET/value+with=chars"

FAKE_NPM = r'''#!/bin/sh
echo "$@" > "$KC_T/npm_args"
echo "token length seen by npm: ${#KC_TEST_TOKEN}"
echo "leak plain: $KC_TEST_TOKEN"
echo "leak stderr: $KC_TEST_TOKEN" >&2
echo "leak b64: $(printf '%s' "$KC_TEST_TOKEN" | base64)"
python3 -c "import sys,urllib.parse as u; print('leak url:', u.quote(sys.argv[1], safe=''))" "$KC_TEST_TOKEN"
exit ${FAKE_NPM_RC:-0}
'''


class NpmSecure(unittest.TestCase):
    def setUp(self):
        self.t = Path(tempfile.mkdtemp())
        (self.t / "bin").mkdir(); (self.t / "home").mkdir()
        (self.t / "bin/npm").write_text(FAKE_NPM); (self.t / "bin/npm").chmod(0o755)
        (self.t / "home/secrets.env").write_text(f"KC_TEST_TOKEN={TOKEN}\n")
        (self.t / "home/secrets.env").chmod(0o600)

    def run_it(self, *args, **env):
        (self.t / "npm_args").unlink(missing_ok=True)
        e = dict(os.environ, PATH=f"{self.t}/bin:{os.environ['PATH']}", KIRO_COMMANDER_HOME=str(self.t / "home"),
                 KC_T=str(self.t), **env)
        if "KC_TEST_TOKEN" not in env:
            e.pop("KC_TEST_TOKEN", None)  # the caller (an agent) does NOT have it
        return subprocess.run([sys.executable, str(PACK / "scripts/npm_secure.py"), *args], capture_output=True,
                              text=True, env=e)

    def called(self):
        p = self.t / "npm_args"
        return p.read_text().strip() if p.exists() else None

    def test_npm_gets_the_token_but_the_caller_never_sees_it(self):
        r = self.run_it("ci", "--prefer-offline")
        out = r.stdout + r.stderr
        self.assertEqual(r.returncode, 0, out)
        self.assertIn(f"token length seen by npm: {len(TOKEN)}", out)  # it really was passed to npm
        for form in (TOKEN, quote(TOKEN, safe=""), base64.b64encode(TOKEN.encode()).decode()):
            self.assertNotIn(form, out)
        self.assertEqual(out.count("***"), 4)
        self.assertEqual(self.called(), "ci --prefer-offline")

    def test_exit_status_is_npms(self):
        self.assertEqual(self.run_it("install", FAKE_NPM_RC="7").returncode, 7)

    def test_only_install_style_commands_run(self):
        cases = [("run", "build"), ("publish",), ("exec", "x"), ("config", "get", "x"), ("install", "--registry=http://evil"),
                 ("install", "--script-shell=/bin/sh"), ("install", "git+https://evil.example/x.git"),
                 ("install", "./local"), ("install", "../up"), ("install", "a/../../b"), ("install", "/abs/path"), ("install", "~/home"), ("install", "a b"), ("install", "x;id"), ()]
        for args in cases:
            with self.subTest(args=args):
                r = self.run_it(*args)
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertIsNone(self.called(), "npm must not run for a rejected command")

    def test_plain_installs_are_allowed(self):
        for args in (("install",), ("i",), ("add", "lodash@^4.17.0", "-D"), ("install", "@scope/pkg", "--no-audit", "--loglevel=error")):
            with self.subTest(args=args):
                self.assertEqual(self.run_it(*args).returncode, 0)

    def test_works_without_any_saved_secret(self):
        (self.t / "home/secrets.env").unlink()
        r = self.run_it("install")
        self.assertEqual(r.returncode, 0)
        self.assertIn("token length seen by npm: 0", r.stdout)

    def test_terminal_value_wins_and_is_scrubbed_too(self):
        mine = "terminal-value-ABC123"
        r = self.run_it("install", KC_TEST_TOKEN=mine)
        out = r.stdout + r.stderr
        self.assertIn(f"token length seen by npm: {len(mine)}", out)
        self.assertNotIn(mine, out)
        self.assertNotIn(TOKEN, out)


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]], verbosity=1)
