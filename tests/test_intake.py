#!/usr/bin/env python3
"""Offline test of scripts/intake.py: story URL -> real component name -> card, and filing with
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

FAKE_GH = r'''#!/usr/bin/env python3
import json, os, sys
a = sys.argv[1:]
log = os.path.join(os.environ["KC_T"], "created.json")
if a[:2] == ["issue", "list"]:
    print(os.environ.get("KC_ISSUES", "[]")); sys.exit(0)
if a[:2] == ["issue", "create"]:
    json.dump({"title": a[a.index("--title") + 1], "body": a[a.index("--body") + 1], "label": a[a.index("--label") + 1]}, open(log, "w"))
    print("https://github.com/acme/board/issues/77"); sys.exit(0)
sys.exit("fake gh: unhandled " + " ".join(a))
'''


def tree():
    sb = Path(tempfile.mkdtemp(), "storybook-app")
    for tenant, names in (("advisors-plus", ["FeatureCards", "BentoBoxCard"]), ("primax", ["FeatureCards", "Hero"])):
        for n in names:
            d = sb / "src/components/molecules" / tenant / n
            d.mkdir(parents=True)
            (d / f"{n}.tsx").write_text("export {}")
            (d / f"{n}.scss").write_text("")
    st = sb / "src/stories/tenants/advisors-plus"
    st.mkdir(parents=True)
    (st / "FeatureCards.stories.tsx").write_text("export default {}")
    return sb


class Resolve(unittest.TestCase):
    def setUp(self):
        self.sb = tree()

    def test_story_url_gives_tenant_and_real_name(self):
        for url in ("http://localhost:6006/?path=/story/tenants-advisors-plus-components-featurecards--default",
                    "https://x.chromatic.com/iframe.html?id=tenants-advisors-plus-components-featurecards--primary&viewMode=story",
                    "http://localhost:6006/?path=/docs/tenants-advisors-plus-components-featurecards--docs"):
            r = intake.resolve(url, None, self.sb)
            self.assertEqual((r["tenant"], r["component"]), ("aplus", "FeatureCards"), url)
        self.assertEqual(r["source"], "storybook-app/src/components/molecules/advisors-plus/FeatureCards/")
        self.assertTrue(any(f.endswith("FeatureCards.stories.tsx") for f in r["files_to_read"]))
        self.assertTrue(any(f.endswith("FeatureCards.tsx") for f in r["files_to_read"]))

    def test_primax_url_and_bare_name(self):
        r = intake.resolve("http://x/?path=/story/tenants-primax-components-hero--default", None, self.sb)
        self.assertEqual((r["tenant"], r["component"]), ("primax", "Hero"))
        r = intake.resolve("bentoboxcard", "aplus", self.sb)
        self.assertEqual(r["component"], "BentoBoxCard")

    def test_both_tenants(self):
        r = intake.resolve("FeatureCards", "primax,aplus", self.sb)
        self.assertEqual(r["tenant"], "primax,aplus")
        self.assertEqual(r["source"].count("storybook-app/"), 2)

    def test_errors(self):
        for target, tenant, why in (("Nope", "aplus", "unknown component"),
                                    ("FeatureCards", None, "no tenant"),
                                    ("Hero", "primax,aplus", "missing in one tenant"),
                                    ("../../etc", "aplus", "path traversal"),
                                    ("FeatureCards", "velera", "unknown tenant")):
            with self.subTest(why):
                with self.assertRaises(intake.IntakeError):
                    intake.resolve(target, tenant, self.sb)

    def test_name_differs_between_tenants(self):
        (self.sb / "src/components/molecules/primax/BentoBoxcard").mkdir()
        with self.assertRaisesRegex(intake.IntakeError, "named differently"):
            intake.resolve("bentoboxcard", "aplus,primax", self.sb)

    def test_draft_has_playbook_fields_and_criteria(self):
        card = intake.draft(intake.resolve("FeatureCards", "aplus", self.sb), ["Card count follows add/remove"])
        self.assertEqual(card["title"], "FeatureCards → Strapi/BFF/FE (aplus)")
        for want in ("playbook: multi-tenant-component", "tenant: aplus", "component: FeatureCards",
                     "- [ ] Editor can add FeatureCards", "Advisors Plus frontend", "- [ ] Card count follows add/remove"):
            self.assertIn(want, card["body"])


class Create(unittest.TestCase):
    def run_cli(self, existing, *extra):
        t = tempfile.mkdtemp()
        b = Path(t, "bin"); b.mkdir()
        (b / "gh").write_text(FAKE_GH); (b / "gh").chmod(0o755)
        cfg = Path(t, "cfg.json"); cfg.write_text(json.dumps({"provider": "github", "repo": "acme/board", "labels": {}}))
        sb = tree()
        env = dict(os.environ, PATH=f"{b}:{os.environ['PATH']}", KC_T=t, KC_ISSUES=json.dumps(existing))
        r = subprocess.run([sys.executable, str(PACK / "scripts/intake.py"), "draft", "FeatureCards", "--tenant", "aplus",
                            "--storybook", str(sb), "--create", "--config", str(cfg), *extra],
                           capture_output=True, text=True, env=env)
        made = Path(t, "created.json")
        return r, json.loads(made.read_text()) if made.exists() else None

    def test_files_card_with_backlog_label(self):
        r, made = self.run_cli([])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(made["label"], "status:backlog")
        self.assertIn("component: FeatureCards", made["body"])
        self.assertIn("| **Tenant** | Advisors Plus |", made["body"])
        self.assertIn("issues/77", r.stdout)

    def test_refuses_duplicate_unless_forced(self):
        dup = [{"number": 5, "title": "FeatureCards → Strapi/BFF/FE (aplus)", "body": "", "url": "u",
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
