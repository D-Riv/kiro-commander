#!/usr/bin/env python3
"""Offline test of scripts/tenants.py and of /kc add filing a ticket on the tenant's own board.
    python3 tests/test_tenants.py
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

STORY = "As an editor, I want to add this component to a page so that the page shows the right content"
PACK = Path(__file__).resolve().parent.parent
FAKE_GH = r'''#!/usr/bin/env python3
import json, os, sys
a = sys.argv[1:]
if a[:2] == ["issue", "list"]:
    print("[]"); sys.exit(0)
if a[:2] == ["issue", "create"]:
    json.dump({"repo": a[a.index("--repo") + 1], "title": a[a.index("--title") + 1]}, open(os.path.join(os.environ["KC_T"], "created.json"), "w"))
    print("https://github.com/acme/x/issues/9"); sys.exit(0)
sys.exit("fake gh: unhandled " + " ".join(a))
'''


def git_repo(path: Path, slug: str):
    path.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    subprocess.run(["git", "-C", str(path), "remote", "add", "origin", f"git@github.com:{slug}.git"], check=True)


class Tenants(unittest.TestCase):
    def setUp(self):
        self.t = Path(tempfile.mkdtemp())
        self.ws = (self.t / "ws").resolve(); self.ws.mkdir()
        self.home = self.t / "home"; (self.home / "configs").mkdir(parents=True)
        for name in ("tenant1-app-fe", "tenant2-app-fe", "strapi-be"):
            git_repo(self.ws / name, f"acme/{name}")
            (self.home / "configs" / f"{name}.json").write_text(json.dumps(
                {"_name": name, "provider": "github", "repo": f"acme/{name}", "labels": {}, "spec_marker": "<!-- spec -->"}))
        sb = self.ws / "storybook-app" / "src/components/molecules/tenant-one/FeatureCards"
        sb.mkdir(parents=True); (sb / "FeatureCards.tsx").write_text("export {}")
        (self.ws / "storybook-app" / "src/components/molecules/tenant2/FeatureCards").mkdir(parents=True)
        (self.ws / "storybook-app" / "src/components/molecules/tenant2/FeatureCards/FeatureCards.tsx").write_text("export {}")
        b = self.t / "bin"; b.mkdir(); (b / "gh").write_text(FAKE_GH); (b / "gh").chmod(0o755)
        self.env = dict(os.environ, PATH=f"{b}:{os.environ['PATH']}", KIRO_COMMANDER_HOME=str(self.home), KC_T=str(self.t))

    def bind(self, **extra):
        import hashlib
        slug = f"ws-{hashlib.sha1(str(self.ws).encode()).hexdigest()[:8]}"
        (self.home / "workspaces" / slug).mkdir(parents=True)
        (self.home / "workspaces" / slug / "bindings.json").write_text(json.dumps(
            {"workspace_root": str(self.ws), "configs": ["tenant1-app-fe", "tenant2-app-fe", "strapi-be"],
             "default": "strapi-be", **extra}))

    def run_py(self, script, *args, cwd=None):
        return subprocess.run([sys.executable, str(PACK / "scripts" / script), *args], capture_output=True, text=True,
                              env=self.env, cwd=str(cwd or self.ws))

    def test_recorded_tenants_are_used(self):
        self.bind(architecture="multi-tenant", tenants={"north": {"repo": "acme/tenant2-app-fe", "board": "tenant2-app-fe"}})
        d = json.loads(self.run_py("tenants.py").stdout)
        self.assertEqual(d, {"north": {"repo": "acme/tenant2-app-fe", "board": "tenant2-app-fe", "path": str(self.ws / "tenant2-app-fe")}})
        self.assertEqual(self.run_py("tenants.py", "board", "north").stdout.strip(), "tenant2-app-fe")

    def test_a_workspace_onboarded_before_falls_back_to_the_known_frontends(self):
        self.bind()
        d = json.loads(self.run_py("tenants.py").stdout)
        self.assertEqual(d["tenant1"]["repo"], "acme/tenant1-app-fe")
        self.assertEqual(d["tenant2"]["board"], "tenant2-app-fe")
        self.assertEqual(self.run_py("tenants.py", "board", "tenant1").stdout.strip(), "tenant1-app-fe")

    def test_several_or_unknown_tenants_use_the_default_board(self):
        self.bind()
        for codes in ("tenant1,tenant2", "nobody", ""):
            self.assertEqual(self.run_py("tenants.py", "board", codes).stdout.strip(), "strapi-be", codes)

    def test_no_onboarding_is_an_error_not_a_guess(self):
        r = self.run_py("tenants.py", "board", "tenant1")
        self.assertEqual(r.returncode, 2)

    def test_add_files_a_ticket_on_the_tenants_own_board(self):
        self.bind()
        r = self.run_py("intake.py", "draft", "FeatureCards", "--story", STORY, "--tenant", "tenant2", "--storybook", str(self.ws / "storybook-app"), "--create")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("filing on board 'tenant2-app-fe' (tenant tenant2)", r.stdout)
        self.assertEqual(json.loads((self.t / "created.json").read_text())["repo"], "acme/tenant2-app-fe")
        (self.t / "created.json").unlink()
        r = self.run_py("intake.py", "draft", "FeatureCards", "--story", STORY, "--tenant", "tenant1", "--storybook", str(self.ws / "storybook-app"), "--create", "--force")
        self.assertEqual(json.loads((self.t / "created.json").read_text())["repo"], "acme/tenant1-app-fe")

    def test_a_ticket_for_both_tenants_goes_on_the_default_board_and_says_why(self):
        self.bind()
        r = self.run_py("intake.py", "draft", "FeatureCards", "--story", STORY, "--tenant", "tenant1,tenant2", "--storybook", str(self.ws / "storybook-app"), "--create")
        self.assertIn("the default board: more than one tenant", r.stdout)
        self.assertEqual(json.loads((self.t / "created.json").read_text())["repo"], "acme/strapi-be")

    def test_an_explicit_board_wins(self):
        self.bind()
        self.run_py("intake.py", "draft", "FeatureCards", "--story", STORY, "--tenant", "tenant2", "--storybook", str(self.ws / "storybook-app"),
                    "--create", "--config-name", "strapi-be")
        self.assertEqual(json.loads((self.t / "created.json").read_text())["repo"], "acme/strapi-be")


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]], verbosity=1)
