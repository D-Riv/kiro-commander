#!/usr/bin/env python3
"""Offline test of the ticket states: the seven GitHub status labels map to board states and back, an older
config that still says `status:dev-testing` keeps working as Done, and Monday maps the same names.
    python3 tests/test_states.py
"""
import json
import sys
import unittest
from pathlib import Path

PACK = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PACK / "scripts"))
sys.path.insert(0, str(PACK / "scripts" / "providers"))
import github  # noqa: E402
import monday  # noqa: E402

PAIRS = [("status:backlog", "Backlog"), ("status:in-progress", "In Progress"), ("status:qa", "QA"),
         ("status:in-review", "In Review"), ("status:human-review", "Human Review"), ("status:done", "Done"),
         ("status:blocked", "Blocked")]


class Github(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.issues = []
        self.current = []
        orig = github._gh
        self.addCleanup(setattr, github, "_gh", orig)

        def fake(args, cfg):
            self.calls.append(args)
            if args[:2] == ["issue", "list"]:
                return json.dumps(self.issues)
            if args[:2] == ["issue", "view"]:
                return json.dumps({"labels": [{"name": n} for n in self.current]})
            return ""
        github._gh = fake

    def test_every_label_maps_to_its_state(self):
        self.issues = [{"number": i, "title": f"t{i}", "body": "", "url": "u", "labels": [{"name": lab}]}
                       for i, (lab, _) in enumerate(PAIRS)]
        states = {c["item_id"]: c["state"] for c in github.list_all({"labels": {}})}
        self.assertEqual(states, {str(i): st for i, (_, st) in enumerate(PAIRS)})

    def test_set_status_adds_the_label_and_removes_the_others(self):
        for lab, state in PAIRS:
            self.calls.clear()
            self.current = ["status:backlog", "bug"]
            out = github.set_status({"labels": {}}, "7", state)
            self.assertEqual(out["status"], lab)
            edit = next(c for c in self.calls if c[:2] == ["issue", "edit"])
            self.assertEqual(edit[edit.index("--add-label") + 1], lab)
            removed = [edit[i + 1] for i, a in enumerate(edit) if a == "--remove-label"]
            self.assertEqual(removed, [] if lab == "status:backlog" else ["status:backlog"], "other labels are untouched")

    def test_older_configs_with_dev_testing_still_mean_done(self):
        cfg = {"labels": {"done": "status:dev-testing"}}
        self.issues = [{"number": 1, "title": "t", "body": "", "url": "u", "labels": [{"name": "status:dev-testing"}]}]
        self.assertEqual(github.list_all(cfg)[0]["state"], "Done")
        self.current = ["status:in-review"]
        self.assertEqual(github.set_status(cfg, "1", "Done")["status"], "status:dev-testing")
        self.assertEqual(github.set_status(cfg, "1", "Dev Testing")["status"], "status:dev-testing")  # the old lane text

    def test_a_ticket_without_a_status_label_is_not_ours(self):
        self.issues = [{"number": 1, "title": "t", "body": "", "url": "u", "labels": [{"name": "bug"}]}]
        self.assertEqual(github.list_all({"labels": {}}), [])


class Monday(unittest.TestCase):
    def test_state_names(self):
        for text, want in (("Backlog", "Backlog"), ("In Progress", "In Progress"), ("QA", "QA"), ("In Review", "In Review"),
                           ("Human Review", "Human Review"), ("Done", "Done"), ("Dev Testing", "Done"), ("Blocked", "Blocked"),
                           ("something else", "Backlog")):
            with self.subTest(text):
                self.assertEqual(monday._state_for(text, {}), want)


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]], verbosity=1)
