#!/usr/bin/env python3
"""Offline test of scripts/doctor.py (`kc doctor`): fake kiro-cli / gh on PATH, throwaway agents dir and
registry, nothing from your machine is read or changed.
    python3 tests/test_doctor.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PACK = Path(__file__).resolve().parent.parent
SECRET = "s3cr3t-value-123"


class Doctor(unittest.TestCase):
    def setUp(self):
        self.t = Path(tempfile.mkdtemp())
        self.bin = self.t / "bin"; self.bin.mkdir()
        self.agents = self.t / "agents"; self.agents.mkdir()
        self.home = self.t / "home"; (self.home / "workspaces").mkdir(parents=True)
        self.skills = self.t / "skills"; (self.skills / "kc").mkdir(parents=True)
        shutil.copy(PACK / "alias/kc/SKILL.md", self.skills / "kc/SKILL.md")
        self.set_tool("kiro-cli", 'if [ "$1" = "--version" ]; then echo "kiro-cli 3.3.0"; fi\n'
                                  'if [ "$1" = agent ] && [ -n "$KC_BAD" ] && echo "$*" | grep -q "$KC_BAD"; then exit 1; fi')
        self.set_tool("gh", 'if [ "$1" = auth ]; then exit ${KC_GH_RC:-0}; fi')
        self.install_agents()

    def tearDown(self):
        shutil.rmtree(self.t, ignore_errors=True)

    def set_tool(self, name, body):
        p = self.bin / name
        p.write_text("#!/bin/sh\n" + body + "\n"); p.chmod(0o755)

    def install_agents(self, skip=()):
        for f in (PACK / "agents").glob("*.json"):
            if f.stem not in skip:
                shutil.copy(f, self.agents / f.name)

    def doctor(self, cwd=None, **env):
        e = dict(os.environ, PATH=f"{self.bin}:/usr/bin:/bin", KIRO_AGENTS_DIR=str(self.agents),
                 KIRO_COMMANDER_HOME=str(self.home), KIRO_SKILLS_DIR=str(self.skills), **env)
        e.pop("KC_BAD", None) if "KC_BAD" not in env else None
        return subprocess.run([sys.executable, str(PACK / "scripts/doctor.py")], capture_output=True, text=True,
                              cwd=str(cwd or self.t), env=e)

    def test_clean_machine_is_ready_with_one_warning(self):
        r = self.doctor()
        self.assertEqual(r.returncode, 0, r.stdout)
        for want in ("✅ kiro-cli: kiro-cli 3.3.0", "✅ gh login", "✅ agent cmdr-qa: installed and valid", "isn't onboarded"):
            self.assertIn(want, r.stdout)

    def test_problems_are_reported_with_a_fix(self):
        (self.agents / "cmdr-build.json").unlink()
        (self.agents / "cmdr-qa.json").write_text("{}")  # edited / older
        r = self.doctor(KC_GH_RC="1", KC_BAD="cmdr-review")
        self.assertEqual(r.returncode, 1)
        for want in ("❌ gh login: not logged in", "fix: run `gh auth login`", "❌ agent cmdr-build: not installed",
                     "⚠️  agent cmdr-qa: differs from the pack's copy", "❌ agent cmdr-review: fails `kiro-cli agent validate`",
                     "problem(s) to fix"):
            self.assertIn(want, r.stdout)

    def test_kc_alias_states(self):
        self.assertIn("✅ /kc in chat: installed", self.doctor().stdout)
        (self.skills / "kc" / "SKILL.md").write_text("---\nname: kc\n---\nsomeone else's skill\n")
        r = self.doctor()
        self.assertIn("is a different skill", r.stdout)
        self.assertEqual(r.returncode, 0, "a missing alias is a warning, never a blocker")
        shutil.rmtree(self.skills / "kc")
        self.assertIn("/kc in chat: not installed", self.doctor().stdout)

    def test_secrets_file_must_be_private(self):
        f = self.home / "secrets.env"
        f.write_text("A=1\n"); f.chmod(0o644)
        r = self.doctor()
        self.assertIn("readable by other users", r.stdout)
        self.assertIn("chmod 600", r.stdout)
        self.assertEqual(r.returncode, 0, "a loose file is a warning, not a blocker")
        f.chmod(0o600)
        r = self.doctor()
        self.assertIn("✅ secrets file", r.stdout)
        self.assertNotIn("A=1", r.stdout)

    def test_old_kiro_cli_is_blocking(self):
        self.set_tool("kiro-cli", 'echo "kiro-cli 2.9.1"')
        r = self.doctor()
        self.assertEqual(r.returncode, 1)
        self.assertIn("v3 engine", r.stdout)

    def test_missing_kiro_cli_is_blocking(self):
        (self.bin / "kiro-cli").unlink()
        r = self.doctor()
        self.assertEqual(r.returncode, 1)
        self.assertIn("❌ kiro-cli: not found", r.stdout)

    def make_workspace(self):
        ws = self.t / "ws"
        for name in ("strapi-be-app", "fe"):
            d = ws / name; d.mkdir(parents=True)
            subprocess.run(["git", "init", "-q", str(d)], check=True)
            subprocess.run(["git", "-C", str(d), "remote", "add", "origin", f"git@github.com:acme/{name}.git"], check=True)
        (ws / "fe" / "package.json").write_text("{}")
        (ws / "fe" / ".npmrc").write_text("//npm.example/:_authToken=${KCTEST_NPM_TOKEN}\n")
        import hashlib  # the registry names a workspace folder <basename>-<sha1(resolved path)[:8]>
        slug = f"ws-{hashlib.sha1(str(ws.resolve()).encode()).hexdigest()[:8]}"
        (self.home / "workspaces" / slug).mkdir()
        (self.home / "workspaces" / slug / "bindings.json").write_text(
            json.dumps({"workspace_root": str(ws), "configs": ["fe"], "default": "fe"}))
        return ws

    def test_workspace_secret_and_strapi_login_checks_never_print_values(self):
        ws = self.make_workspace()
        (ws / ".kiro").mkdir()
        (ws / ".kiro" / ".env.test").write_text(f"STRAPI_LOCAL_EMAIL=me@x.com\nSTRAPI_LOCAL_PASSWORD={SECRET}\n")
        r = self.doctor(cwd=ws / "fe")
        self.assertIn("❌ $KCTEST_NPM_TOKEN: not set (needed by fe)", r.stdout)
        self.assertIn("✅ QA Strapi login", r.stdout)
        self.assertEqual(r.stdout.count("gh login"), 1, "tools already reported above must not repeat")
        self.assertEqual(r.returncode, 1)
        # exported in the terminal: works, but the agents could read it, so it is a warning with the fix
        r = self.doctor(cwd=ws / "fe", KCTEST_NPM_TOKEN=SECRET)
        self.assertIn("⚠️  $KCTEST_NPM_TOKEN: exported in your terminal, so the agents can read it", r.stdout)
        self.assertIn("unset KCTEST_NPM_TOKEN", r.stdout)
        self.assertNotIn("❌ $KCTEST_NPM_TOKEN", r.stdout)
        # saved by `kc env`: good, and the value is never printed
        (self.home / "secrets.env").write_text(f"KCTEST_NPM_TOKEN={SECRET}\n"); (self.home / "secrets.env").chmod(0o600)
        r = self.doctor(cwd=ws / "fe")
        self.assertIn("✅ $KCTEST_NPM_TOKEN: saved by `kc env`", r.stdout)
        self.assertNotIn(SECRET, r.stdout + r.stderr)

    def test_architecture_is_reported_and_missing_is_only_a_warning(self):
        ws = self.make_workspace()
        r = self.doctor(cwd=ws / "fe", KCTEST_NPM_TOKEN="x")
        self.assertIn("architecture: not recorded", r.stdout)
        import hashlib
        slug = f"ws-{hashlib.sha1(str(ws.resolve()).encode()).hexdigest()[:8]}"
        f = self.home / "workspaces" / slug / "bindings.json"
        b = json.loads(f.read_text())
        f.write_text(json.dumps({**b, "architecture": "multi-tenant", "tenants": {"tenant1": {"repo": "acme/fe", "board": "fe"}}}))
        r = self.doctor(cwd=ws / "fe", KCTEST_NPM_TOKEN="x")
        self.assertIn("✅ architecture: multi-tenant (tenant1 -> fe)", r.stdout)
        self.assertNotIn("not recorded", r.stdout)

    def test_missing_strapi_login_names_are_warned(self):
        ws = self.make_workspace()
        (ws / ".kiro").mkdir()
        (ws / ".kiro" / ".env.test").write_text("STRAPI_LOCAL_EMAIL=me@x.com\nSTRAPI_LOCAL_PASSWORD=\"\"\n")
        r = self.doctor(cwd=ws / "fe", KCTEST_NPM_TOKEN="x")
        self.assertIn("missing in", r.stdout)
        self.assertIn("STRAPI_LOCAL_PASSWORD", r.stdout)


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]], verbosity=1)
