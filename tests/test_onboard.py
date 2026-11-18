#!/usr/bin/env python3
"""Offline test of the agent-driven onboard flow (--discover, dry run, --write).
Throwaway workspace + registry, local bare origins dressed as GitHub, a fake `gh`.
    python3 tests/test_onboard.py
"""
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_preflight as tp  # noqa: E402  (reuses the repo fixture)

g = tp.g

PACK = Path(__file__).resolve().parent.parent
FAKE_GH = """#!/usr/bin/env bash
echo "$*" >> "$KC_T/gh-calls.log"
case "$1 $2" in "auth status"|"label create") exit 0 ;; esac
exit 1
"""


class Onboard(tp.Preflight):
    def setUp(self):
        super().setUp()
        (self.t / "bin" / "gh").write_text(FAKE_GH)
        self.env["KC_T"] = str(self.t)
        self.home = Path(self.env["KIRO_COMMANDER_HOME"])
        self.fe = self.make("fe")
        (self.fe / "package.json").write_text('{"scripts": {"build": "next build", "test": "vitest run"}}')
        g(self.fe, "switch", "-q", "-c", "feature-a")  # untracked package.json is fine: not "uncommitted"

    def onboard(self, *args, ok=True):
        r = subprocess.run([sys.executable, str(PACK / "scripts/onboard.py"), "--root", str(self.ws), *args],
                           capture_output=True, text=True, env=self.env, stdin=subprocess.DEVNULL)
        if ok:
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r

    def bindings(self):
        return json.loads(next((self.home / "workspaces").glob("*/bindings.json")).read_text())

    def test_discover_dry_run_then_write(self):
        d = json.loads(self.onboard("--discover").stdout)
        self.assertEqual(d["workspace_root"], str(self.ws.resolve()))
        self.assertEqual([r["slug"] for r in d["repos"]], ["acme/fe"])
        self.assertEqual(d["preflight"]["repos"][0]["status"], "would-switch")

        out = self.onboard("--provider", "github", "--repo", "acme/board").stdout
        self.assertIn("feature-a → dev", out)
        self.assertIn("+ acme/fe: CI=1 npm run test && npm run build", out)
        self.assertFalse((self.home / "configs").exists(), "a dry run writes nothing")
        self.assertEqual(g(self.fe, "branch", "--show-current"), "feature-a", "a dry run switches nothing")
        calls = self.t / "gh-calls.log"
        self.assertNotIn("label create", calls.read_text() if calls.exists() else "", "a dry run creates no labels")

        self.onboard("--provider", "github", "--repo", "acme/board", "--write")
        self.assertEqual(g(self.fe, "branch", "--show-current"), "dev", "write syncs the repos first")
        cfg = json.loads((self.home / "configs/board.json").read_text())
        self.assertEqual(cfg["verify_commands"], {"acme/fe": "CI=1 npm run test && npm run build"})
        self.assertEqual(self.bindings()["workspace_root"], str(self.ws.resolve()))
        self.assertEqual(self.bindings()["default"], "board")
        calls = (self.t / "gh-calls.log").read_text()
        self.assertEqual(calls.count("label create"), 7)
        for label in ("status:backlog", "status:in-progress", "status:qa", "status:in-review", "status:human-review",
                      "status:done", "status:blocked"):
            self.assertIn(f"label create {label} ", calls)
        self.assertNotIn("dev-testing", calls)
        self.assertEqual(cfg["labels"]["qa"], "status:qa")
        self.assertEqual(cfg["labels"]["human_review"], "status:human-review")
        self.assertEqual(cfg["base_branch"], "dev")
        self.assertNotIn("base_note", cfg)

    def test_a_repo_without_dev_falls_back_to_its_default_branch_with_a_note(self):
        self.make("nodev", branches=("main",))
        d = json.loads(self.onboard("--discover").stdout)
        self.assertEqual(d["bases"]["acme/fe"], {"base": "dev", "note": ""})
        self.assertEqual(d["bases"]["acme/nodev"]["base"], "main")
        self.assertIn("no `dev` branch", d["bases"]["acme/nodev"]["note"])
        out = self.onboard("--provider", "github", "--repo", "acme/nodev", "--no-sync").stdout
        self.assertIn("base_branch: main", out)
        self.assertIn("no `dev` branch, so PRs target `main`", out)
        self.onboard("--provider", "github", "--repo", "acme/nodev", "--write", "--no-sync")
        cfg = json.loads((self.home / "configs/nodev.json").read_text())
        self.assertEqual(cfg["base_branch"], "main")
        self.assertIn("target `main`", cfg["base_note"])

    def test_base_flag_is_the_preference(self):
        self.make("nodev", branches=("main", "develop"))
        self.onboard("--provider", "github", "--repo", "acme/nodev", "--write", "--no-sync", "--base", "develop")
        self.assertEqual(json.loads((self.home / "configs/nodev.json").read_text())["base_branch"], "develop")
        # a board repo that isn't checked out here can't be checked, so the requested branch is taken as given
        self.onboard("--provider", "github", "--repo", "acme/remote-only", "--write", "--no-sync", "--base", "staging")
        self.assertEqual(json.loads((self.home / "configs/remote-only.json").read_text())["base_branch"], "staging")

    def test_second_board_keeps_default_unless_asked(self):
        self.onboard("--provider", "github", "--repo", "acme/board", "--write")
        self.onboard("--provider", "github", "--repo", "acme/other", "--write")
        self.assertEqual(self.bindings()["configs"], ["board", "other"])
        self.assertEqual(self.bindings()["default"], "board")
        self.onboard("--provider", "github", "--repo", "acme/other", "--write", "--make-default")
        self.assertEqual(self.bindings()["default"], "other")

    def test_no_sync_and_blocking(self):
        self.onboard("--provider", "github", "--repo", "acme/board", "--write", "--no-sync")
        self.assertEqual(g(self.fe, "branch", "--show-current"), "feature-a")
        (self.t / "bin" / "gh").write_text("#!/usr/bin/env bash\nexit 1\n")  # not logged in
        r = self.onboard("--provider", "github", "--repo", "acme/x", "--write", ok=False)
        self.assertEqual(r.returncode, 2)
        self.assertIn("gh auth login", r.stdout)
        self.assertFalse((self.home / "configs/x.json").exists(), "nothing written when blocked")

    def test_wizard_refuses_without_terminal(self):
        r = subprocess.run([sys.executable, str(PACK / "scripts/onboard.py")], cwd=self.ws, capture_output=True,
                           text=True, env=self.env, stdin=subprocess.DEVNULL, timeout=20)
        self.assertEqual(r.returncode, 2)
        self.assertIn("--discover", r.stderr)


# Don't re-run the inherited preflight tests here.
for name in [n for n in dir(tp.Preflight) if n.startswith("test_")]:
    setattr(Onboard, name, None)

if __name__ == "__main__":
    unittest.main(verbosity=1)
