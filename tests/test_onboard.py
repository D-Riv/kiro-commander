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
        self.assertEqual(calls.count("label create"), 8)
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

    def two_boards(self):
        self.make("tenant1-fe"); self.make("tenant2-fe"); self.make("shared-be")
        for repo in ("tenant1-fe", "tenant2-fe", "shared-be"):
            self.onboard("--provider", "github", "--repo", f"acme/{repo}", "--write", "--no-sync")

    def test_multi_tenant_architecture_records_each_tenants_board(self):
        self.two_boards()
        d = json.loads(self.onboard("--discover").stdout)
        self.assertIsNone(d["architecture"])
        self.assertEqual({r["slug"]: r["kind"] for r in d["repos"]}["acme/tenant1-fe"], "other")
        args = ("--architecture", "multi-tenant", "--tenant", "tenant1=acme/tenant1-fe", "--tenant", "tenant2=tenant2-fe")
        out = self.onboard(*args).stdout
        self.assertIn("tenant tenant1: frontend acme/tenant1-fe, tickets are filed on board 'tenant1-fe'", out)
        self.assertIn("dry run", out)
        self.assertNotIn("architecture", self.bindings(), "a dry run writes nothing")
        self.onboard(*args, "--write")
        b = self.bindings()
        self.assertEqual(b["architecture"], "multi-tenant")
        self.assertEqual(b["tenants"], {"tenant1": {"repo": "acme/tenant1-fe", "board": "tenant1-fe"},
                                        "tenant2": {"repo": "acme/tenant2-fe", "board": "tenant2-fe"}})
        self.assertEqual(b["default"], "tenant1-fe", "the first tenant's board is the default unless --default says otherwise")
        # binding another board later keeps what was recorded
        self.make("extra"); self.onboard("--provider", "github", "--repo", "acme/extra", "--write", "--no-sync")
        self.assertEqual(self.bindings()["tenants"]["tenant2"]["board"], "tenant2-fe")
        self.assertEqual(json.loads(self.onboard("--discover").stdout)["architecture"], "multi-tenant")
        self.onboard(*args, "--default", "tenant2-fe", "--write")
        self.assertEqual(self.bindings()["default"], "tenant2-fe")

    def test_default_accepts_a_tenant_code_and_explains_a_wrong_name(self):
        self.two_boards()
        args = ("--architecture", "multi-tenant", "--tenant", "tenant1=acme/tenant1-fe", "--tenant", "tenant2=acme/tenant2-fe")
        self.onboard(*args, "--default", "tenant2", "--write")
        self.assertEqual(self.bindings()["default"], "tenant2-fe", "a tenant code means that tenant's board")
        r = self.onboard(*args, "--default", "nonsense", "--write", ok=False)
        self.assertEqual(r.returncode, 2)
        self.assertIn("a board, i.e. a config name, not a tenant code", r.stderr)
        self.assertIn("tenant1-fe", r.stderr)

    def test_architecture_refusals(self):
        r = self.onboard("--architecture", "multi-tenant", "--tenant", "a=acme/x", ok=False)
        self.assertEqual(r.returncode, 2)
        self.assertIn("no boards are bound", r.stderr)
        self.two_boards()
        cases = [(("--architecture", "multi-tenant"), "needs at least one --tenant"),
                 (("--architecture", "multi-tenant", "--tenant", "tenant1"), "must look like tenant1=owner/repo"),
                 (("--architecture", "multi-tenant", "--tenant", "Bad_Code=acme/tenant1-fe"), "must look like"),
                 (("--architecture", "multi-tenant", "--tenant", "x=acme/not-a-board"), "is not a bound board"),
                 (("--architecture", "multi-tenant", "--tenant", "tenant1=tenant1-fe", "--default", "nope"), "must be a board"),
                 (("--architecture", "single"), "needs --default"),
                 (("--architecture", "single", "--default", "shared-be", "--tenant", "a=acme/tenant1-fe"), "only applies to --architecture multi-tenant")]
        for args, msg in cases:
            with self.subTest(msg):
                r = self.onboard(*args, "--write", ok=False)
                self.assertEqual(r.returncode, 2, r.stdout)
                self.assertIn(msg, r.stderr)
        self.assertNotIn("architecture", self.bindings())

    def test_single_and_shared_board_architectures(self):
        self.two_boards()
        for arch in ("single", "shared-board"):
            self.onboard("--architecture", arch, "--default", "shared-be", "--write")
            b = self.bindings()
            self.assertEqual((b["architecture"], b["default"]), (arch, "shared-be"))
            self.assertNotIn("tenants", b)

    def test_discovery_describes_what_each_repo_is(self):
        (self.fe / "package.json").write_text(json.dumps({"dependencies": {"next": "15"}}))
        sb = self.make("sb"); (sb / ".storybook").mkdir()
        be = self.make("cms"); (be / "package.json").write_text(json.dumps({"dependencies": {"@strapi/strapi": "5"}}))
        api = self.make("api"); (api / "go.mod").write_text("module x\n")
        kinds = {r["slug"]: r["kind"] for r in json.loads(self.onboard("--discover").stdout)["repos"]}
        self.assertEqual(kinds, {"acme/fe": "nextjs frontend", "acme/sb": "storybook (component library)",
                                 "acme/cms": "strapi (CMS)", "acme/api": "go service"})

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
