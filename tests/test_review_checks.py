#!/usr/bin/env python3
"""Offline test of the Review lane's checks: review_checks.py derives them from /self-review and the playbook, a scored PR
comment must report every one with evidence, and an approval hand-off must carry the counts.
    python3 tests/test_review_checks.py
"""
import json
import sys
import unittest
from pathlib import Path
PACK = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PACK / "scripts"))
import handoff  # noqa: E402
import md_lint  # noqa: E402
import pr_review_comment as C  # noqa: E402
import review_checks as RC  # noqa: E402

PB = "multi-tenant-component-create"
CTX = {"repo": "o/fe", "base": "dev", "changed_files": 3, "additions": 40, "deletions": 2}


def all_pass(kind, playbook=PB, **override):
    out = []
    for c in RC.required(kind, playbook):
        r = override.get(c["id"], "pass")
        out.append({"id": c["id"], "result": r, "evidence": {"pass": "`npm test` 201 passed", "n/a": "no markup in this diff", "fail": "R1"}[r]})
    return out


class Derived(unittest.TestCase):
    def ids(self, kind, playbook=PB):
        return [c["id"] for c in RC.required(kind, playbook)]

    def test_the_universal_dimensions_come_from_self_review_section_5(self):
        text = (PACK / "references/self-review/SKILL.md").read_text()
        for name in ("Correctness", "Security", "Tenant isolation", "Contract drift", "Tests", "Dependencies", "Size"):
            self.assertIn(f"**{name}**", text)
            self.assertIn(RC.slug(name), self.ids("go"))

    def test_each_stack_gets_every_section_of_its_self_review_checklist_including_verify_first(self):
        for kind, f in (("strapi", "strapi.md"), ("go", "go-bff.md"), ("nextjs", "nextjs.md")):
            heads = [h for h in __import__("re").findall(r"^## (.+)$", (PACK / "references/self-review/references" / f).read_text(), __import__("re").M)]
            with self.subTest(kind):
                self.assertIn(f"{f[:-3]}-verify-first", self.ids(kind))
                self.assertEqual(sum(i.startswith(f[:-3] + "-") for i in self.ids(kind)), len(heads))

    def test_ui_kinds_add_semantic_html_without_its_guidance_sections(self):
        ui = self.ids("nextjs")
        self.assertIn("semantic-html-headings", ui)
        self.assertFalse(any("severity" in i or "quick-scan" in i for i in ui))
        self.assertFalse(any(i.startswith("semantic-html") for i in self.ids("go")))

    def test_playbook_items_go_to_their_layer_and_qa_items_are_left_to_qa(self):
        self.assertTrue(any(i.startswith("playbook-bff-all-11") for i in self.ids("go")))
        self.assertFalse(any(i.startswith("playbook-bff-") for i in self.ids("nextjs")))
        self.assertTrue(any(i.startswith("playbook-strapi-") for i in self.ids("strapi")))
        self.assertFalse(any("qa-s-e2e" in i for k in ("go", "strapi", "nextjs") for i in self.ids(k)))
        self.assertTrue(any(i.startswith("playbook-the-result-matches") for i in self.ids("nextjs")))

    def test_the_update_playbook_adds_its_list_to_the_base_one(self):
        up = self.ids("go", "multi-tenant-component-update")
        self.assertTrue(any("classification-is-right" in i for i in up))
        self.assertTrue(any(i.startswith("playbook-bff-all-11") for i in up))
        self.assertEqual(len(up), len(set(up)))

    def test_no_playbook_and_unknown_inputs(self):
        self.assertFalse(any(i.startswith("playbook-") for i in self.ids("go", None)))
        with self.assertRaises(RC.ChecksError):
            RC.required("python")
        with self.assertRaises(RC.ChecksError):
            RC.required("go", "made-up")


class ScoredComment(unittest.TestCase):
    def payload(self, **kw):
        return {"head": "a1b2c3d4e5", "summary": "Clean.", "score": 5, "kind": "go", "playbook": PB, "checks": all_pass("go"),
                "verification": [{"cmd": "go test ./...", "result": "pass"}], **kw}

    def test_a_complete_5_is_accepted_and_shows_the_checks_it_passed(self):
        p = self.payload(checks=all_pass("go", **{"semantics-accessibility": "n/a"}))
        C.check(p, None)
        body = C.render(p, C.merge(p, None), CTX)
        n = len(p["checks"])
        self.assertIn(f"### ✅ Checks · {n - 1} passed · 1 not applicable · 0 failed", body)
        self.assertIn("| go-bff: Strapi transforms and populate | ✅ pass |", body)
        self.assertIn("| Semantics & accessibility | ➖ n/a | no markup in this diff |", body)
        self.assertEqual(md_lint.lint(body), {"errors": [], "warnings": []})

    def test_every_check_must_be_reported_with_evidence(self):
        short = self.payload(checks=all_pass("go")[:-3])
        with self.assertRaisesRegex(C.ReviewError, "missing 3"):
            C.check(short, None)
        noev = self.payload(checks=[{**c, "evidence": ""} if c["id"] == "security" else c for c in all_pass("go")])
        with self.assertRaisesRegex(C.ReviewError, "evidence \\(security\\) is required"):
            C.check(noev, None)
        typo = self.payload(checks=all_pass("go") + [{"id": "securty", "result": "pass", "evidence": "x"}])
        with self.assertRaisesRegex(C.ReviewError, "securty"):
            C.check(typo, None)
        dup = self.payload(checks=all_pass("go") + [all_pass("go")[0]])
        with self.assertRaisesRegex(C.ReviewError, "twice"):
            C.check(dup, None)
        bad = self.payload(checks=[{**c, "result": "ok"} if c["id"] == "size" else c for c in all_pass("go")])
        with self.assertRaisesRegex(C.ReviewError, "result must be one of"):
            C.check(bad, None)

    def test_a_failed_check_means_a_finding_and_a_score_below_5(self):
        failed = all_pass("go", **{"go-bff-strapi-transforms-and-populate": "fail"})
        with self.assertRaisesRegex(C.ReviewError, "score of 4 or less"):
            C.check(self.payload(checks=failed), None)
        with self.assertRaisesRegex(C.ReviewError, "score of 4 or less"):
            C.check(self.payload(score=4, checks=failed), None)  # no finding to go with it
        ok = self.payload(score=4, checks=failed, findings=[{"id": "R1", "severity": "should", "file": "page_service.go:85", "issue": "populate ends in *"}])
        C.check(ok, None)
        self.assertIn("❌ Checks", C.render(ok, C.merge(ok, None), CTX))

    def test_a_5_cannot_carry_a_must_or_should(self):
        with self.assertRaisesRegex(C.ReviewError, "a 5 has no open must/should"):
            C.check(self.payload(findings=[{"severity": "should", "file": "a.go:1", "issue": "x"}]), None)
        C.check(self.payload(findings=[{"severity": "suggestion", "file": "a.go:1", "issue": "x"}]), None)

    def test_reviews_of_other_devs_prs_have_no_score_and_no_checks(self):
        C.check({"head": "a1b2c3d4e5", "summary": "s"}, None)
        with self.assertRaisesRegex(C.ReviewError, "go with a score"):
            C.check({"head": "a1b2c3d4e5", "summary": "s", "checks": all_pass("go")}, None)
        with self.assertRaisesRegex(C.ReviewError, "needs kind"):
            C.check({"head": "a1b2c3d4e5", "summary": "s", "score": 5}, None)


class Approval(unittest.TestCase):
    BASE = {"from": "review", "to": "security", "summary": "s", "result": "approved", "score": 5, "repos": [{"repo": "o/fe", "pr": 1, "head": "h"}]}

    def test_an_approval_carries_the_checks_each_repo_passed(self):
        good = {**self.BASE, "repo_scores": [{"repo": "o/fe", "score": 5, "checks": {"pass": 31, "n/a": 4, "fail": 0}}]}
        handoff.validate(good)
        self.assertIn("| [fe#1](https://github.com/o/fe/pull/1) | 5/5 ★★★★★ | 31 passed · 4 n/a · 0 failed |", handoff.render({**good, "v": 1, "item_id": "1"}))

    def test_an_approval_without_checks_or_with_a_failed_one_is_refused(self):
        for scores, msg in (([], "needs repo_scores"), ([{"repo": "o/fe", "score": 5}], "needs the checks it passed"),
                            ([{"repo": "o/fe", "score": 5, "checks": {"pass": 30, "n/a": 1, "fail": 1}}], "needs the checks it passed"),
                            ([{"repo": "o/fe", "score": 5, "checks": {"pass": 0, "n/a": 9, "fail": 0}}], "needs the checks it passed"),
                            ([{"repo": "o/fe", "score": 5, "checks": {"pass": "lots"}}], "counts")):
            with self.subTest(msg):
                with self.assertRaisesRegex(handoff.HandoffError, msg):
                    handoff.validate({**self.BASE, "repo_scores": scores})


class Agent(unittest.TestCase):
    def test_the_review_skill_points_at_the_checks_and_the_stricter_severity_rules(self):
        s = (PACK / "skills/cmdr-review/SKILL.md").read_text()
        for want in ("review_checks.py list", '"checks"', "precedent", "not run is not a pass"):
            self.assertIn(want, s)


if __name__ == "__main__":
    unittest.main()
