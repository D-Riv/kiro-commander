#!/usr/bin/env python3
"""Offline test of scripts/intake.py: story URL -> real component name -> ticket, and filing with
a fake `gh`. A throwaway storybook tree; no network.
    python3 tests/test_intake.py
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
import intake  # noqa: E402
STORY = "As an editor, I want to add this component to a page so that the page shows the right content"

FAKE_GH = r'''#!/usr/bin/env python3
import json, os, sys
a = sys.argv[1:]
log = os.path.join(os.environ["KC_T"], "created.json")
if a[:2] == ["issue", "list"]:
    print(os.environ.get("KC_ISSUES", "[]")); sys.exit(0)
if a[:2] == ["issue", "create"]:
    json.dump({"title": a[a.index("--title") + 1], "body": a[a.index("--body") + 1], "label": a[a.index("--label") + 1],
               "assignee": a[a.index("--assignee") + 1] if "--assignee" in a else None}, open(log, "w"))
    print("https://github.com/acme/board/issues/77"); sys.exit(0)
sys.exit("fake gh: unhandled " + " ".join(a))
'''


def tree():
    sb = Path(tempfile.mkdtemp(), "storybook-app")
    for tenant, names in (("tenant-one", ["FeatureCards", "BentoBoxCard"]), ("tenant2", ["FeatureCards", "Hero"])):
        for n in names:
            d = sb / "src/components/molecules" / tenant / n
            d.mkdir(parents=True)
            (d / f"{n}.tsx").write_text("export {}")
            (d / f"{n}.scss").write_text("")
    st = sb / "src/stories/tenants/tenant-one"
    st.mkdir(parents=True)
    (st / "FeatureCards.stories.tsx").write_text("export default {}")
    return sb


class Resolve(unittest.TestCase):
    def setUp(self):
        self.sb = tree()

    def test_story_url_gives_tenant_and_real_name(self):
        for url in ("http://localhost:6006/?path=/story/tenants-tenant-one-components-featurecards--default",
                    "https://x.chromatic.com/iframe.html?id=tenants-tenant-one-components-featurecards--primary&viewMode=story",
                    "http://localhost:6006/?path=/docs/tenants-tenant-one-components-featurecards--docs"):
            r = intake.resolve(url, None, self.sb)
            self.assertEqual((r["tenant"], r["component"]), ("tenant1", "FeatureCards"), url)
        self.assertEqual(r["source"], "storybook-app/src/components/molecules/tenant-one/FeatureCards/")
        self.assertTrue(any(f.endswith("FeatureCards.stories.tsx") for f in r["files_to_read"]))
        self.assertTrue(any(f.endswith("FeatureCards.tsx") for f in r["files_to_read"]))

    def test_tenant2_url_and_bare_name(self):
        r = intake.resolve("http://x/?path=/story/tenants-tenant2-components-hero--default", None, self.sb)
        self.assertEqual((r["tenant"], r["component"]), ("tenant2", "Hero"))
        r = intake.resolve("bentoboxcard", "tenant1", self.sb)
        self.assertEqual(r["component"], "BentoBoxCard")

    def test_both_tenants(self):
        r = intake.resolve("FeatureCards", "tenant2,tenant1", self.sb)
        self.assertEqual(r["tenant"], "tenant2,tenant1")
        self.assertEqual(r["source"].count("storybook-app/"), 2)

    def test_errors(self):
        for target, tenant, why in (("Nope", "tenant1", "unknown component"),
                                    ("FeatureCards", None, "no tenant"),
                                    ("Hero", "tenant2,tenant1", "missing in one tenant"),
                                    ("../../etc", "tenant1", "path traversal"),
                                    ("FeatureCards", "acme", "unknown tenant")):
            with self.subTest(why):
                with self.assertRaises(intake.IntakeError):
                    intake.resolve(target, tenant, self.sb)

    def test_name_differs_between_tenants(self):
        (self.sb / "src/components/molecules/tenant2/BentoBoxcard").mkdir()
        with self.assertRaisesRegex(intake.IntakeError, "named differently"):
            intake.resolve("bentoboxcard", "tenant1,tenant2", self.sb)

    def test_draft_has_playbook_fields_and_criteria(self):
        card = intake.draft(intake.resolve("FeatureCards", "tenant1", self.sb), ["Card count follows add/remove"], story=STORY)
        self.assertEqual(card["title"], "FeatureCards → Strapi/BFF/FE (tenant1)")
        for want in ("playbook: multi-tenant-component-create", "tenant: tenant1", "component: FeatureCards",
                     "- [ ] Editor can add FeatureCards", "Tenant One frontend", "- [ ] Card count follows add/remove"):
            self.assertIn(want, card["body"])


class ContentSource(unittest.TestCase):
    def setUp(self):
        self.sb = tree()
        self.r = intake.resolve("FeatureCards", "tenant1", self.sb)

    def test_static_tickets_are_unchanged_and_carry_no_content_source_line(self):
        card = intake.draft(self.r, [], story=STORY)
        self.assertNotIn("content_source", card["body"])
        self.assertNotIn("Content comes from", card["body"])
        self.assertIn("- [ ] Editor can add FeatureCards to a page in Strapi and fill every field", card["body"])

    def test_each_dynamic_kind_gets_its_own_criteria_and_says_where_content_comes_from(self):
        cases = {"collection": ("content_source: collection", "there is no card content to fill in", "contentFeed", "Load more reveals the next batch"),
                 "filter": ("content_source: filter", "filter options are not typed into Strapi", "its tags", "narrows the results through the server query"),
                 "search": ("content_source: search", "search page returns the results", "contentSearch", "The query is in the URL")}
        for kind, wants in cases.items():
            with self.subTest(kind):
                body = intake.draft(self.r, ["extra criterion"], kind, STORY)["body"]
                for w in wants + ("- [ ] extra criterion", "Content comes from"):
                    self.assertIn(w, body)
                self.assertNotIn("fill every field", body, "a dynamic ticket must not ask editors to fill card content")

    def test_cli_option_and_unknown_kind(self):
        sb = str(self.sb)
        r = subprocess.run([sys.executable, str(PACK / "scripts/intake.py"), "draft", "FeatureCards", "--story", STORY, "--tenant", "tenant1", "--storybook", sb,
                            "--content-source", "collection"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("content_source: collection", r.stdout)
        bad = subprocess.run([sys.executable, str(PACK / "scripts/intake.py"), "draft", "FeatureCards", "--story", STORY, "--tenant", "tenant1", "--storybook", sb,
                              "--content-source", "magic"], capture_output=True, text=True)
        self.assertNotEqual(bad.returncode, 0)


class Create(unittest.TestCase):
    def run_cli(self, existing, *extra):
        t = tempfile.mkdtemp()
        b = Path(t, "bin"); b.mkdir()
        (b / "gh").write_text(FAKE_GH); (b / "gh").chmod(0o755)
        cfg = Path(t, "cfg.json"); cfg.write_text(json.dumps({"provider": "github", "repo": "acme/board", "labels": {}}))
        sb = tree()
        env = dict(os.environ, PATH=f"{b}:{os.environ['PATH']}", KC_T=t, KC_ISSUES=json.dumps(existing))
        r = subprocess.run([sys.executable, str(PACK / "scripts/intake.py"), "draft", "FeatureCards", "--story", STORY, "--tenant", "tenant1",
                            "--storybook", str(sb), "--create", "--config", str(cfg), *extra],
                           capture_output=True, text=True, env=env)
        made = Path(t, "created.json")
        return r, json.loads(made.read_text()) if made.exists() else None

    def test_files_ticket_with_backlog_label(self):
        r, made = self.run_cli([])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(made["label"], "status:backlog")
        self.assertEqual(made["assignee"], "@me")  # the person logged in to gh, like the PRs
        self.assertIn("component: FeatureCards", made["body"])
        self.assertIn("- **Tenant:** Tenant One", made["body"])
        self.assertIn("issues/77", r.stdout)

    def test_a_config_can_turn_assigning_off(self):
        import providers.github as gh_provider  # noqa: F401  (imported for the signature check below)
        calls = []
        real = gh_provider._gh
        gh_provider._gh = lambda args, cfg: (calls.append(args), "https://github.com/acme/board/issues/78")[1]
        try:
            gh_provider.create_card({"repo": "acme/board", "labels": {}}, "t", "b")
            gh_provider.create_card({"repo": "acme/board", "labels": {}, "assign_issues": False}, "t", "b")
        finally:
            gh_provider._gh = real
        self.assertIn("--assignee", calls[0])
        self.assertNotIn("--assignee", calls[1])
    def test_refuses_duplicate_unless_forced(self):
        dup = [{"number": 5, "title": "FeatureCards → Strapi/BFF/FE (tenant1)", "body": "", "url": "u",
                "labels": [{"name": "status:in-progress"}]}]
        r, made = self.run_cli(dup)
        self.assertEqual(r.returncode, 2)
        self.assertIn("#5", r.stderr)
        self.assertIsNone(made)
        r, made = self.run_cli(dup, "--force")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIsNotNone(made)


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]], verbosity=1)
