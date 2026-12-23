#!/usr/bin/env python3
"""Offline test of the UPDATE side of scripts/intake.py: finding where a component is already wired (by name, on each
repo's base branch) and drafting/filing an update ticket that needs no Storybook URL.
    python3 tests/test_intake_update.py
"""
import hashlib
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_preflight as tp  # noqa: E402  (a fixture that builds repos with real local origins)

g = tp.g
STORY = "As an editor, I want to add this component to a page so that the page shows the right content"
PACK = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PACK / "scripts"))
FAKE_GH = r'''#!/usr/bin/env python3
import json, os, sys
a = sys.argv[1:]
if a[:2] == ["issue", "list"]:
    print(os.environ.get("KC_ISSUES", "[]")); sys.exit(0)
if a[:2] == ["issue", "create"]:
    json.dump({"repo": a[a.index("--repo") + 1], "title": a[a.index("--title") + 1], "body": a[a.index("--body") + 1]}, open(os.path.join(os.environ["KC_T"], "created.json"), "w"))
    print("https://github.com/acme/x/issues/9"); sys.exit(0)
sys.exit("fake gh: unhandled " + " ".join(a))
'''


class Update(tp.Preflight):
    def setUp(self):
        super().setUp()
        self.home = Path(self.env["KIRO_COMMANDER_HOME"])
        (self.home / "configs").mkdir(parents=True)
        (self.t / "bin" / "gh").write_text(FAKE_GH)
        self.env["KC_T"] = str(self.t)
        self.add("cms", "package.json", json.dumps({"dependencies": {"@strapi/strapi": "5"}}))
        self.add("cms", "src/components/sections/comparison-box.json", "{}")
        self.add("cms", "src/components/dynamic/post-feed.json", "{}")
        self.add("tenant1-fe", "src/common/components/sections/PostFeedSection.tsx", "export const PostFeedSection = () => null\n")
        self.add("api", "go.mod", "module x\n")
        self.add("api", "internal/graphql/comparison_box.go", "package g\n")
        self.add("api", "internal/graphql/other_thing.go", "package g\n")
        self.add("tenant1-fe", "package.json", json.dumps({"dependencies": {"next": "15"}}))
        self.add("tenant1-fe", "src/components/sections/ComparisonBox.tsx", "export const ComparisonBox = () => null\n")
        self.add("tenant2-fe", "package.json", json.dumps({"dependencies": {"next": "15"}}))
        self.add("tenant2-fe", "src/components/sections/Hero.tsx", "export const Hero = () => null\n")
        for name in ("cms", "api", "tenant1-fe", "tenant2-fe"):
            (self.home / "configs" / f"{name}.json").write_text(json.dumps(
                {"_name": name, "provider": "github", "repo": f"acme/{name}", "labels": {}, "spec_marker": "<!-- spec -->"}))
        slug = f"ws-{hashlib.sha1(str(self.ws.resolve()).encode()).hexdigest()[:8]}"
        (self.home / "workspaces" / slug).mkdir(parents=True)
        (self.home / "workspaces" / slug / "bindings.json").write_text(json.dumps(
            {"workspace_root": str(self.ws.resolve()), "configs": ["tenant1-fe", "tenant2-fe", "cms", "api"], "default": "tenant1-fe",
             "architecture": "multi-tenant",
             "tenants": {"tenant1": {"repo": "acme/tenant1-fe", "board": "tenant1-fe"}, "tenant2": {"repo": "acme/tenant2-fe", "board": "tenant2-fe"}}}))

    def add(self, name, rel, text):
        repo = self.ws / name
        if not repo.exists():
            self.make(name, branches=("dev", "main"))
            g(repo, "checkout", "-q", "dev"); g(repo, "pull", "-q", "--ff-only", "origin", "dev")  # make() leaves the clone one behind
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text)
        g(repo, "add", "-A"); g(repo, "commit", "-q", "-m", f"add {rel}"); g(repo, "push", "-q", "origin", "dev")

    def run_py(self, *args):
        env = {**self.env, "PYTHONDONTWRITEBYTECODE": "1"}
        return subprocess.run([sys.executable, str(PACK / "scripts/intake.py"), *args, "--root", str(self.ws)], capture_output=True,
                              text=True, env=env, cwd=str(self.ws))

    def test_wired_finds_each_layer_by_name_in_any_spelling(self):
        for spelling in ("ComparisonBox", "comparison-box", "comparison box", "comparison_box"):
            with self.subTest(spelling):
                d = json.loads(self.run_py("wired", spelling).stdout)
                self.assertEqual((d["component"], d["kebab"], d["wired"]), ("ComparisonBox", "comparison-box", True))
                self.assertEqual(d["layers"]["strapi"]["files"], ["src/components/sections/comparison-box.json"])
                self.assertEqual(d["layers"]["bff"]["files"], ["internal/graphql/comparison_box.go"])
                self.assertIn("src/components/sections/ComparisonBox.tsx", d["layers"]["frontends"]["tenant1"]["files"])
                self.assertEqual(d["layers"]["frontends"]["tenant2"]["files"], [])
                self.assertEqual(d["consumers"], ["tenant1"])
                self.assertEqual(d["layers"]["strapi"]["base"], "dev")

    def test_a_component_in_strapis_dynamic_folder_is_flagged_and_its_update_ticket_says_where_content_comes_from(self):
        d = json.loads(self.run_py("wired", "PostFeed").stdout)
        self.assertTrue(d["dynamic"])
        self.assertFalse(json.loads(self.run_py("wired", "ComparisonBox").stdout)["dynamic"])
        r = self.run_py("update", "--story", STORY, "PostFeed", "--tenant", "tenant1", "--change", "add a third layout")
        self.assertIn("content_source: collection", r.stdout)
        self.assertIn("Content comes from", r.stdout)
        self.assertIn("still shows exactly what the BFF's content feed", r.stdout)
        static = self.run_py("update", "--story", STORY, "ComparisonBox", "--tenant", "tenant1", "--change", "x").stdout
        self.assertNotIn("content_source", static)
        forced = self.run_py("update", "--story", STORY, "PostFeed", "--tenant", "tenant1", "--change", "x", "--content-source", "static").stdout
        self.assertNotIn("content_source", forced)

    def test_a_component_that_exists_nowhere_is_not_wired(self):
        d = json.loads(self.run_py("wired", "BrandNewThing").stdout)
        self.assertFalse(d["wired"])
        self.assertEqual(d["consumers"], [])

    def test_wired_reads_the_base_branch_not_the_checked_out_branch(self):
        g(self.ws / "cms", "checkout", "-q", "-b", "scratch"); (self.ws / "cms/src/components/sections/only-here.json").write_text("{}")
        g(self.ws / "cms", "add", "-A"); g(self.ws / "cms", "commit", "-q", "-m", "wip")
        self.assertFalse(json.loads(self.run_py("wired", "OnlyHere").stdout)["wired"])

    def test_update_ticket_needs_no_storybook_and_lands_on_the_tenants_board(self):
        r = self.run_py("update", "--story", STORY, "comparison-box", "--tenant", "tenant1", "--change", "add an optional footnote under each card",
                        "--ac", "The footnote is hidden when empty", "--create")
        self.assertEqual(r.returncode, 0, r.stderr)
        made = json.loads((self.t / "created.json").read_text())
        self.assertEqual(made["repo"], "acme/tenant1-fe")
        self.assertEqual(made["title"], "ComparisonBox update (tenant1): add an optional footnote under each card")
        for want in ("playbook: multi-tenant-component-update", "tenant: tenant1", "component: ComparisonBox",
                     "change: add an optional footnote under each card", "- [ ] The footnote is hidden when empty",
                     "Content that already exists for this component keeps rendering unchanged",
                     "- **Already wired in:** Strapi, BFF, tenant1 frontend"):
            self.assertIn(want, made["body"])
        self.assertNotIn("storybook", made["body"].lower())

    def test_an_update_for_a_tenant_that_doesnt_render_it_yet_says_so(self):
        r = self.run_py("update", "--story", STORY, "ComparisonBox", "--tenant", "tenant2", "--change", "start rendering it")
        self.assertIn("tenant2 doesn't render this component yet", r.stdout)
        self.assertIn("Other tenants using it:** tenant1", r.stdout)

    def test_refusals(self):
        cases = [(("update", "BrandNewThing", "--tenant", "tenant1", "--change", "x"), "looks new"),
                 (("update", "ComparisonBox", "--tenant", "nobody", "--change", "x"), "unknown tenant nobody"),
                 (("update", "ComparisonBox", "--tenant", "tenant1", "--change", "   "), "say what to change"),
                 (("update", "../etc", "--tenant", "tenant1", "--change", "x"), "is not a component name")]
        for args, msg in cases:
            with self.subTest(msg):
                r = self.run_py(*args)
                self.assertEqual(r.returncode, 2, r.stdout)
                self.assertIn(msg, r.stderr)

    def test_a_second_open_ticket_for_the_component_is_refused_unless_forced(self):
        env_issues = json.dumps([{"number": 5, "title": "ComparisonBox update (tenant1): earlier", "body": "", "url": "u", "labels": [{"name": "status:in-progress"}]}])
        self.env["KC_ISSUES"] = env_issues
        r = self.run_py("update", "--story", STORY, "ComparisonBox", "--tenant", "tenant1", "--change", "x", "--create")
        self.assertEqual(r.returncode, 2)
        self.assertIn("already exists", r.stderr)
        self.assertEqual(self.run_py("update", "--story", STORY, "ComparisonBox", "--tenant", "tenant1", "--change", "x", "--create", "--force").returncode, 0)


# Don't re-run the inherited preflight tests here.
for name in [n for n in dir(tp.Preflight) if n.startswith("test_")]:
    setattr(Update, name, None)

if __name__ == "__main__":
    unittest.main(verbosity=1)
