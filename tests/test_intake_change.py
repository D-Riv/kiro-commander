#!/usr/bin/env python3
"""Offline test of `intake.py change`: drafting and filing a `multi-tenant-change` ticket for only some layers.
    python3 tests/test_intake_change.py
"""
import json
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_intake_update as tu  # noqa: E402  (its fixture: four repos, two tenants, a fake gh)
STORY = tu.STORY
class Change(tu.Update):
    def made(self):
        return json.loads((self.t / "created.json").read_text())
    def test_bff_and_frontend_ticket_lands_on_the_tenants_board_in_build_order(self):
        r = self.run_py("change", "--layers", "frontend,BFF", "--tenant", "tenant2", "--change", "show the plan state",
                        "--story", STORY, "--ac", "The row is hidden when empty", "--create")
        self.assertEqual(r.returncode, 0, r.stderr)
        made = self.made()
        self.assertEqual(made["repo"], "acme/tenant2-fe")
        self.assertEqual(made["title"], "Change (bff, frontend · tenant2): show the plan state")
        for want in ("playbook: multi-tenant-change\nlayers: bff, frontend\ntenant: tenant2\nchange: show the plan state\n",
                     "- [ ] The row is hidden when empty", "Nothing outside the listed layers changes",
                     "The tenant2 frontend shows the change on desktop, tablet and mobile", "### 🙋 User story"):
            self.assertIn(want, made["body"])
    def test_a_change_without_the_frontend_has_no_tenant_and_uses_the_default_board(self):
        r = self.run_py("change", "--layers", "bff", "--tenant", "tenant2", "--change", "fix the cache key", "--story", STORY, "--create")
        self.assertEqual(r.returncode, 0, r.stderr)
        made = self.made()
        self.assertEqual(made["repo"], "acme/tenant1-fe")  # the workspace default, not tenant2's board
        self.assertNotIn("tenant:", made["body"])
        self.assertNotIn("frontend shows", made["body"])
        self.assertEqual(made["title"], "Change (bff): fix the cache key")
    def test_change_refusals(self):
        cases = [(("--layers", "frontend", "--change", "x"), "say which tenant"),
                 (("--layers", "bff,mobile", "--change", "x"), "--layers must list some of"),
                 (("--layers", " , ", "--change", "x"), "--layers must list some of"),
                 (("--layers", "bff", "--change", "   "), "say what to change"),
                 (("--layers", "frontend", "--tenant", "nobody", "--change", "x"), "unknown tenant nobody"),
                 (("--layers", "bff", "--change", "x"), "user story")]
        for args, msg in cases:
            with self.subTest(msg):
                r = self.run_py("change", *args, *(() if msg == "user story" else ("--story", STORY)))
                self.assertEqual(r.returncode, 2, r.stdout)
                self.assertIn(msg, r.stderr)
    def test_a_second_ticket_with_the_same_title_is_refused_unless_forced(self):
        self.env["KC_ISSUES"] = json.dumps([{"number": 5, "title": "Change (strapi): add a slug", "body": "", "url": "u",
                                             "labels": [{"name": "status:in-progress"}]},
                                            {"number": 6, "title": "Change (strapi): add a slug to authors", "body": "", "url": "u",
                                             "labels": [{"name": "status:in-progress"}]}])
        args = ("change", "--layers", "strapi", "--change", "add a slug", "--story", STORY, "--create")
        r = self.run_py(*args)
        self.assertEqual(r.returncode, 2)
        self.assertIn("#5", r.stderr)
        self.assertNotIn("#6", r.stderr)
        self.assertEqual(self.run_py(*args, "--force").returncode, 0)
for name in [n for n in dir(tu.Update) if n.startswith("test_")]:
    setattr(Change, name, None)
if __name__ == "__main__":
    unittest.main(verbosity=1)
