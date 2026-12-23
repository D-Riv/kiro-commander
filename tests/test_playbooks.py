#!/usr/bin/env python3
"""Offline test of scripts/playbooks.py (the playbook catalogue), the router's playbook floor, and that every shipped
playbook is complete.
    python3 tests/test_playbooks.py
"""
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PACK = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PACK / "scripts"))
import playbooks  # noqa: E402
import router  # noqa: E402

GOOD = {"name": "page-buildout", "title": "Build out a page", "summary": "Assemble a page from existing components.",
        "use_when": ["a new landing page is needed"], "input": "a page brief", "spec_fields": ["playbook", "page"],
        "intake": "INTAKE.md", "status": "stable"}


def make(root: Path, name: str, manifest=None, files=("PLAYBOOK.md", "INTAKE.md")):
    d = root / name
    d.mkdir(parents=True)
    for f in files:
        (d / f).write_text("# x")
    if manifest is not None:
        (d / "playbook.json").write_text(json.dumps({**GOOD, "name": name, **manifest}) if isinstance(manifest, dict) else manifest)
    return d


def cli(*args):
    return subprocess.run([sys.executable, str(PACK / "scripts/playbooks.py"), *args], capture_output=True, text=True)


class Shipped(unittest.TestCase):
    def test_every_shipped_playbook_is_complete(self):
        r = cli("validate")
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_the_update_playbook_is_in_the_menu_and_graded(self):
        m = {x["name"]: x for x in playbooks.catalogue()}["multi-tenant-component-update"]
        self.assertEqual(m["requires_architecture"], ["multi-tenant"])
        self.assertEqual(m["spec_fields"], ["playbook", "tenant", "component", "change", "content_source"])
        self.assertEqual(router.grade({"name": "x", "spec": "playbook: multi-tenant-component-update\ntenant: tenant1"}), "medium")

    def test_both_component_playbooks_point_at_dynamic_md(self):
        for name in ("multi-tenant-component-create", "multi-tenant-component-update"):
            text = (playbooks.PLAYBOOKS / name / "PLAYBOOK.md").read_text()
            self.assertIn("DYNAMIC.md", text, name)
        self.assertTrue((playbooks.PLAYBOOKS / "multi-tenant-component-create" / "DYNAMIC.md").exists())

    GENERATORS = ("make update-component", "make new-component", "gen-component")
    PROHIBITION = re.compile(r"never|don't|do not|not a source|skips?\b|out of bounds|no generator")

    def test_no_playbook_tells_the_agent_to_run_a_generator(self):
        """Guard: the BFF generators are outdated. Any mention of one in a playbook must be a prohibition."""
        mentions = 0
        for f in (PACK / "playbooks").glob("*/*.md"):
            for n, line in enumerate(f.read_text().splitlines(), 1):
                if any(g in line for g in self.GENERATORS):
                    mentions += 1
                    self.assertRegex(line.lower(), self.PROHIBITION, f"{f.relative_to(PACK)}:{n} mentions a generator without forbidding it: {line.strip()}")
        self.assertGreater(mentions, 0, "the guard found nothing to check: has the wording moved?")
        # the check itself can fail
        self.assertIsNone(self.PROHIBITION.search("run make update-component name=x"))
        self.assertIsNotNone(self.PROHIBITION.search("never run make update-component"))

    def test_the_multi_tenant_playbook_is_in_the_menu(self):
        names = [m["name"] for m in playbooks.catalogue()]
        self.assertIn("multi-tenant-component-create", names)
        self.assertEqual(playbooks.grade("multi-tenant-component-create"), "medium")


    def test_the_old_playbook_name_on_a_live_ticket_still_resolves(self):
        self.assertEqual(playbooks.resolve("multi-tenant-component"), "multi-tenant-component-create")
        self.assertEqual(playbooks.resolve("multi-tenant-component-update"), "multi-tenant-component-update")
        self.assertEqual(playbooks.grade("multi-tenant-component"), "medium")
        self.assertEqual(router.grade({"name": "x", "spec": "playbook: multi-tenant-component\ntenant: tenant1"}), "medium")
        self.assertEqual(playbooks.main(["check", "multi-tenant-component"]), 0)
class Catalogue(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())

    def test_a_new_folder_appears_in_the_menu_by_itself(self):
        make(self.d, "alpha", {}); make(self.d, "page-buildout", {})
        self.assertEqual([m["name"] for m in playbooks.catalogue(self.d)], ["alpha", "page-buildout"])
        make(self.d, "zeta", {})
        self.assertEqual([m["name"] for m in playbooks.catalogue(self.d)], ["alpha", "page-buildout", "zeta"])

    def test_menu_is_numbered_with_a_plain_task_as_zero(self):
        make(self.d, "aaa", {}); make(self.d, "bbb", {"status": "draft", "title": "Second"})
        text = playbooks.menu(playbooks.catalogue(self.d), None)
        self.assertIn("1. aaa:", text)
        self.assertIn("2. bbb [draft]: Second", text)
        self.assertIn("0. Something else: a plain task with no playbook", text)
        self.assertIn("you give it: a page brief", text)

    def test_json_list_has_numbers_and_availability(self):
        make(self.d, "aaa", {}); make(self.d, "bbb", {"requires_architecture": ["multi-tenant"]})
        items = json.loads(cli("list", "--dir", str(self.d), "--json").stdout)
        self.assertEqual([(i["number"], i["name"], i["available"]) for i in items], [(1, "aaa", True), (2, "bbb", True)])

    def test_architecture_requirements(self):
        m = {**GOOD, "requires_architecture": ["multi-tenant"]}
        self.assertEqual(playbooks.availability(m, "multi-tenant"), "")
        self.assertIn("needs a multi-tenant workspace; this one is single", playbooks.availability(m, "single"))
        self.assertEqual(playbooks.availability(m, None), "", "an unrecorded architecture is a hint, never a blocker")
        self.assertEqual(playbooks.availability(GOOD, "single"), "")
        text = playbooks.menu([m], "single")
        self.assertIn("(not available here: needs a multi-tenant workspace; this one is single)", text)

    def test_check_show_and_grade(self):
        make(self.d, "aaa", {"min_grade": "hard"})
        self.assertEqual(cli("check", "aaa", "--dir", str(self.d)).returncode, 0)
        r = cli("check", "nope", "--dir", str(self.d))
        self.assertEqual(r.returncode, 1)
        self.assertIn("Available: aaa", r.stderr)
        shown = json.loads(cli("show", "aaa", "--dir", str(self.d)).stdout)
        self.assertTrue(shown["files"]["intake"].endswith("aaa/INTAKE.md"))
        self.assertEqual(cli("grade", "aaa", "--dir", str(self.d)).stdout.strip(), "hard")
        self.assertEqual(cli("grade", "nope", "--dir", str(self.d)).returncode, 1)


AGENT_PB = {"runner": "agent", "agent": "kc-qa", "command": "kc example", "spec_fields": None, "intake": None}
def agent_manifest(**over):
    m = {**GOOD, **AGENT_PB, **over}
    return {k: v for k, v in m.items() if v is not None and k != "name"}
class AgentRunner(unittest.TestCase):
    """A playbook with `runner: agent` is a workflow with its own agent and no ticket (its own agent)."""
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
    def test_it_needs_only_playbook_md_and_validates(self):
        make(self.d, "pages", agent_manifest(), files=("PLAYBOOK.md",))
        self.assertEqual(cli("validate", "--dir", str(self.d)).returncode, 0)
    def test_it_is_not_numbered_in_the_ticket_menu_but_is_listed_apart(self):
        make(self.d, "aaa", {}); make(self.d, "pages", agent_manifest(), files=("PLAYBOOK.md",))
        text = playbooks.menu(playbooks.catalogue(self.d), None)
        self.assertIn("1. aaa:", text)
        self.assertNotIn("2. pages", text)
        self.assertIn("- pages", text)
        self.assertIn("run `kc example`", text)
        items = json.loads(cli("list", "--dir", str(self.d), "--json").stdout)
        self.assertEqual({i["name"]: i["number"] for i in items}, {"aaa": 1, "pages": None})
    def test_a_ticket_can_never_name_it(self):
        make(self.d, "pages", agent_manifest(), files=("PLAYBOOK.md",))
        r = cli("check", "pages", "--dir", str(self.d))
        self.assertEqual(r.returncode, 1)
        self.assertIn("Run `kc example` instead", r.stderr)
        import build_mode
        mode = build_mode.mode_for({"spec": "playbook: pages\ntenant: tenant1", "updates": []}, self.d)
        self.assertEqual(mode["mode"], "blocked")
        self.assertIn("own agent", mode["reason"])
    def test_problems_are_named(self):
        for over, want in (({"agent": None}, "missing 'agent'"), ({"command": None}, "missing 'command'"),
                           ({"agent": "nope-agent"}, "has no agents/nope-agent.json"), ({"runner": "robot"}, "runner must be one of")):
            d = Path(tempfile.mkdtemp())
            make(d, "pages", agent_manifest(**over), files=("PLAYBOOK.md",))
            r = cli("validate", "--dir", str(d))
            self.assertEqual(r.returncode, 1, over)
            self.assertIn(want, r.stdout, over)
        d = Path(tempfile.mkdtemp())
        make(d, "pages", agent_manifest(), files=())
        self.assertIn("missing PLAYBOOK.md", cli("validate", "--dir", str(d)).stdout)
class Validation(unittest.TestCase):
    def check(self, manifest, files=("PLAYBOOK.md", "INTAKE.md"), name="pb"):
        d = Path(tempfile.mkdtemp())
        make(d, name, manifest, files)
        r = cli("validate", "--dir", str(d))
        return r.returncode, r.stdout

    def test_problems_are_named(self):
        cases = [("no manifest", None, "no playbook.json"),
                 ("bad json", "{not json", "not valid JSON"),
                 ("missing title", {"title": ""}, "missing 'title'"),
                 ("missing use_when", {"use_when": []}, "missing 'use_when'"),
                 ("name != folder", {"name": "other"}, "must equal the folder name"),
                 ("spec_fields without playbook", {"spec_fields": ["page"]}, "must include 'playbook'"),
                 ("bad status", {"status": "beta"}, "status must be one of"),
                 ("bad grade", {"min_grade": "huge"}, "min_grade must be one of"),
                 ("bad architecture", {"requires_architecture": ["mainframe"]}, "requires_architecture must be a list"),
                 ("use_when not strings", {"use_when": [1]}, "list of non-empty strings")]
        for name, manifest, msg in cases:
            with self.subTest(name):
                rc, out = self.check(manifest, files=("PLAYBOOK.md", "INTAKE.md"))
                self.assertEqual(rc, 1, out)
                self.assertIn(msg, out)

    def test_missing_files_are_named(self):
        rc, out = self.check({}, files=("INTAKE.md",))
        self.assertIn("missing PLAYBOOK.md", out)
        rc, out = self.check({}, files=("PLAYBOOK.md",))
        self.assertIn("missing INTAKE.md", out)
        rc, out = self.check({"intake": "HOWTO.md"}, files=("PLAYBOOK.md", "INTAKE.md"))
        self.assertIn("missing HOWTO.md", out)

    def test_a_complete_playbook_passes(self):
        self.assertEqual(self.check({})[0], 0)


class RouterFloor(unittest.TestCase):
    def test_the_manifests_grade_floor_applies(self):
        self.assertEqual(router.grade({"name": "x", "spec": "playbook: multi-tenant-component-create\ntenant: tenant1"}), "medium")
        self.assertEqual(router.grade({"name": "x", "spec": "playbook: multi-tenant-component-create\nschema change"}), "hard")
        self.assertEqual(router.grade({"name": "fix typo", "spec": "copy change"}), "easy")
        self.assertEqual(router.grade({"name": "x", "spec": "playbook: not-a-playbook\nrename"}), "easy")


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]], verbosity=1)
