#!/usr/bin/env python3
"""Offline test of scripts/plan.py: required sections, 'Where it goes', revisions, and that the
posted plan never approves itself.
    python3 tests/test_plan.py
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
import approval  # noqa: E402
import plan  # noqa: E402

GOOD = """## 📋 Summary
Full stack. 3 draft PRs.
## 📍 Where it goes
- Collection type `api::page.page`, dynamic zone `sections`
- Single type `api::home.home`, dynamic zone `sections`
## Strapi schema
| field | type |
|---|---|
| title | string |
## GraphQL contract
type X {}
## Frontend
adapter
## Versions
0.3.151
## Risks
none
"""
FAKE_GH = r'''#!/usr/bin/env python3
import json, os, sys
store = os.path.join(os.environ["KC_T"], "c.json")
c = json.load(open(store)) if os.path.exists(store) else []
a = sys.argv[1:]
if a[:2] == ["issue", "comment"]:
    c.append({"body": a[a.index("--body") + 1], "createdAt": f"2026-01-01T00:00:{len(c):02d}Z"}); json.dump(c, open(store, "w")); sys.exit(0)
if a[:2] == ["issue", "view"]:
    print(json.dumps({"number": 1, "title": "t", "body": "", "labels": [], "url": "u", "comments": c})); sys.exit(0)
sys.exit("unhandled")
'''


class Validate(unittest.TestCase):
    def test_good_plan(self):
        plan.validate(GOOD, 1)

    def test_rejections(self):
        cases = [
            ("missing section", GOOD.replace("## Risks\nnone\n", ""), 1, "Risks"),
            ("no uid in where it goes", GOOD.replace("`api::page.page`", "the page type").replace("`api::home.home`", "home"), 1, "uid"),
            ("no dynamic zone", GOOD.replace(", dynamic zone `sections`", ""), 1, "dynamic zone"),
            ("revision 2 needs What changed", GOOD, 2, "What changed"),
        ]
        for name, body, rev, why in cases:
            with self.subTest(name):
                with self.assertRaisesRegex(plan.PlanError, why):
                    plan.validate(body, rev)

    def test_revision_two_accepts_what_changed(self):
        plan.validate(GOOD + "## What changed\n- title now required\n", 2)

    def test_uid_must_be_in_where_it_goes_not_elsewhere(self):
        body = GOOD.replace("`api::page.page`", "x").replace("`api::home.home`", "y").replace("## Risks\nnone", "## Risks\napi::page.page")
        with self.assertRaises(plan.PlanError):
            plan.validate(body, 1)


UPDATE_PLAN = GOOD + """## What exists now
| layer | now | change |
|---|---|---|
| BFF | model | add field |
## Impact
Additive: tenant1 and tenant2 both consume the component; neither breaks.
"""


class UpdatePlaybook(unittest.TestCase):
    def test_an_update_plan_needs_what_exists_now_and_impact(self):
        plan.validate(UPDATE_PLAN, 1, "multi-tenant-component-update")
        plan.validate(GOOD, 1)  # the base playbook is unchanged
        for drop, why in (("## What exists now\n| layer | now | change |\n|---|---|---|\n| BFF | model | add field |\n", "What exists now"), ("## Impact\nAdditive: tenant1 and tenant2 both consume the component; neither breaks.\n", "Impact")):
            with self.subTest(why):
                with self.assertRaisesRegex(plan.PlanError, why):
                    plan.validate(UPDATE_PLAN.replace(drop, ""), 1, "multi-tenant-component-update")

    def test_a_base_plan_is_not_asked_for_update_sections(self):
        plan.validate(GOOD, 1, "multi-tenant-component-create")

    def test_breaking_needs_a_migration_plan(self):
        breaking = UPDATE_PLAN.replace("Additive:", "BREAKING: renames `title` to `heading`;")
        with self.assertRaisesRegex(plan.PlanError, "Migration"):
            plan.validate(breaking, 1, "multi-tenant-component-update")
        plan.validate(breaking + "## Migration\n1. ship the BFF alias first\n2. migrate content\n3. drop the alias\n", 1, "multi-tenant-component-update")
        plan.validate(UPDATE_PLAN.replace("Additive:", "Not breaking:"), 1, "multi-tenant-component-update")  # lowercase word never triggers it

    def test_cli_passes_the_playbook(self):
        f = Path(tempfile.mkdtemp(), "p.md"); f.write_text(GOOD)
        run = lambda *a: subprocess.run([sys.executable, str(PACK / "scripts/plan.py"), "check", "--file", str(f), *a], capture_output=True, text=True)
        self.assertEqual(run().returncode, 0)
        r = run("--playbook", "multi-tenant-component-update")
        self.assertEqual(r.returncode, 2)
        self.assertIn("What exists now", r.stderr)


CHANGE_PLAN = """## 📋 Summary
Show the plan state on the profile page. 2 draft PRs.
## Layers
| repo | base | now | change |
|---|---|---|---|
| bff | dev | `member.go` | add `planState` |
| tenant1-fe | dev | `Profile.tsx` | show it |
## BFF
Add `planState: String` to `Member`.
## Frontend
Render the row; hide it when null.
## Impact
Additive: tenant2 doesn't query `Member`.
## Versions
none
## Risks
none
"""


class ChangePlaybook(unittest.TestCase):
    PB = "multi-tenant-change"

    def test_a_change_plan_needs_one_section_per_listed_layer_and_no_where_it_goes(self):
        plan.validate(CHANGE_PLAN, 1, self.PB, layers="bff, frontend")
        plan.validate(CHANGE_PLAN, 1, self.PB, layers="BFF")
        with self.assertRaisesRegex(plan.PlanError, "Strapi"):
            plan.validate(CHANGE_PLAN, 1, self.PB, layers="strapi,bff,frontend")
        for drop in ("## BFF\nAdd `planState: String` to `Member`.\n", "## Layers\n", "## Impact\n"):
            with self.subTest(drop.split("\n")[0]):
                with self.assertRaisesRegex(plan.PlanError, "missing section"):
                    plan.validate(CHANGE_PLAN.replace(drop, ""), 1, self.PB, layers="bff,frontend")
        with self.assertRaisesRegex(plan.PlanError, "What changed"):
            plan.validate(CHANGE_PLAN, 2, self.PB, layers="bff,frontend")

    def test_layers_are_required_and_checked(self):
        for bad in (None, "", "bff,mobile"):
            with self.subTest(bad):
                with self.assertRaisesRegex(plan.PlanError, "--layers"):
                    plan.validate(CHANGE_PLAN, 1, self.PB, layers=bad)

    def test_breaking_needs_a_migration_plan(self):
        breaking = CHANGE_PLAN.replace("Additive:", "BREAKING: renames `plan`;")
        with self.assertRaisesRegex(plan.PlanError, "Migration"):
            plan.validate(breaking, 1, self.PB, layers="bff,frontend")
        plan.validate(breaking + "## Migration\n1. ship both\n2. drop the old\n", 1, self.PB, layers="bff,frontend")

    def test_cli_passes_the_layers(self):
        f = Path(tempfile.mkdtemp(), "p.md"); f.write_text(CHANGE_PLAN)
        run = lambda *a: subprocess.run([sys.executable, str(PACK / "scripts/plan.py"), "check", "--file", str(f), "--playbook", self.PB, *a],
                                        capture_output=True, text=True)
        self.assertEqual(run("--layers", "bff,frontend").returncode, 0)
        r = run("--layers", "strapi")
        self.assertEqual(r.returncode, 2)
        self.assertIn("Strapi", r.stderr)


class DataSource(unittest.TestCase):
    def test_collection_filter_and_search_need_a_data_source_section(self):
        for kind in ("collection", "filter"):
            with self.subTest(kind):
                with self.assertRaisesRegex(plan.PlanError, "Data source"):
                    plan.validate(GOOD, 1, None, kind)
                plan.validate(GOOD + "## Data source\ncontentFeed; settings only\n", 1, None, kind)
        plan.validate(GOOD, 1, None, "static")
        plan.validate(GOOD, 1, None, None)

    def test_a_search_page_names_a_route_not_a_content_type(self):
        search = GOOD.replace("- Collection type `api::page.page`, dynamic zone `sections`\n- Single type `api::home.home`, dynamic zone `sections`", "- The `/search` route (no Strapi change)") + "## Data source\ncontentSearch\n"
        plan.validate(search, 1, None, "search")
        with self.assertRaisesRegex(plan.PlanError, "route"):
            plan.validate(search.replace("`/search` route (no Strapi change)", "the search page"), 1, None, "search")
        with self.assertRaises(plan.PlanError):
            plan.validate(search, 1, None, None)  # without the search kind the content-type rule still applies

    def test_it_combines_with_the_update_playbook(self):
        body = UPDATE_PLAN + "## Data source\ncontentFeed\n"
        plan.validate(body, 1, "multi-tenant-component-update", "collection")
        with self.assertRaisesRegex(plan.PlanError, "Data source"):
            plan.validate(UPDATE_PLAN, 1, "multi-tenant-component-update", "collection")


class Post(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp()
        b = Path(self.t, "bin"); b.mkdir()
        (b / "gh").write_text(FAKE_GH); (b / "gh").chmod(0o755)
        cfg = Path(self.t, "cfg.json"); cfg.write_text(json.dumps({"provider": "github", "repo": "a/b", "labels": {}}))
        self.env = dict(os.environ, PATH=f"{b}:{os.environ['PATH']}", KC_T=self.t)
        self.cfg = str(cfg)

    def post(self, body):
        return subprocess.run([sys.executable, str(PACK / "scripts/plan.py"), "--config", self.cfg, "post", "1", "--file", "-"],
                              input=body, capture_output=True, text=True, env=self.env)

    def comments(self):
        p = Path(self.t, "c.json")
        return json.loads(p.read_text()) if p.exists() else []

    def test_posts_wrapped_plan_that_is_pending_not_approved(self):
        r = self.post(GOOD)
        self.assertEqual(r.returncode, 0, r.stderr)
        body = self.comments()[0]["body"]
        self.assertIn("kc-plan rev=1", body)
        self.assertIn("APPROVAL NEEDED", body)
        self.assertIn("not approved:", body)
        self.assertEqual(approval.decide(self.comments())["state"], "pending")  # instructions must not count as a verdict

    def test_invalid_plan_posts_nothing(self):
        r = self.post(GOOD.replace("`api::page.page`", "").replace("`api::home.home`", ""))
        self.assertEqual(r.returncode, 2)
        self.assertEqual(self.comments(), [])

    def test_a_plan_github_would_not_render_is_refused_before_it_is_posted(self):
        r = self.post(GOOD.replace("|---|---|\n", "") + "\n```\nnever closed\n")
        self.assertEqual(r.returncode, 2)
        self.assertIn("would not render on GitHub", r.stderr)
        self.assertEqual(self.comments(), [])
    def test_revision_flow_and_cap(self):
        self.post(GOOD)
        c = self.comments(); c.append({"body": "not approved: make title required", "createdAt": "2026-01-01T00:01:00Z"})
        Path(self.t, "c.json").write_text(json.dumps(c))
        self.assertEqual(self.post(GOOD).returncode, 2)  # revision 2 without What changed
        self.assertEqual(self.post(GOOD + "## What changed\n- title required\n").returncode, 0)
        self.assertIn("revision 2", self.comments()[-1]["body"])
        for i in range(2):
            c = self.comments(); c.append({"body": "not approved: again", "createdAt": f"2026-01-01T00:0{i + 2}:00Z"})
            Path(self.t, "c.json").write_text(json.dumps(c))
            self.post(GOOD + "## What changed\n- x\n")
        c = self.comments(); c.append({"body": "not approved: again", "createdAt": "2026-01-01T00:09:00Z"})
        Path(self.t, "c.json").write_text(json.dumps(c))
        r = self.post(GOOD + "## What changed\n- x\n")
        self.assertEqual(r.returncode, 2)
        self.assertIn("Blocked", r.stderr)


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]], verbosity=1)
