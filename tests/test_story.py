#!/usr/bin/env python3
"""Offline test of the user story on a ticket: scripts/story.py, intake drafting it above the acceptance criteria,
tickets without one still working, and the review handoff's story verdict.
    python3 tests/test_story.py
"""
import subprocess
import sys
import unittest
from pathlib import Path
PACK = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PACK / "scripts"))
import handoff  # noqa: E402
import intake  # noqa: E402
import router  # noqa: E402
import story  # noqa: E402
STORY = "As an editor, I want to add FeatureCards to a page so that the page shows the right content"
R = {"tenant": "tenant1", "component": "FeatureCards", "source": "storybook-app/src/components/molecules/tenant-one/FeatureCards/"}
FOUND = {"component": "ComparisonBox", "consumers": ["tenant1"], "layers": {"strapi": ["x"], "bff": [], "frontends": {"tenant1": {"files": ["f"]}}}}
# A ticket body as it was filed before stories existed.
OLD_BODY = ("## 🧩 FeatureCards · Tenant One\n\n### 📋 Ticket spec (read by the pipeline)\n```yaml\nplaybook: multi-tenant-component-create\n"
            "tenant: tenant1\ncomponent: FeatureCards\n```\n\n### ✅ Acceptance criteria\n- [ ] It renders\n")
class Shape(unittest.TestCase):
    def test_a_well_formed_story_is_accepted_and_tidied(self):
        self.assertEqual(story.validate("  As a   site editor,\nI want X, so that Y. "), "As a site editor, I want X, so that Y.")
        self.assertEqual(story.validate("as an admin, i want a thing so that it works"), "as an admin, i want a thing so that it works")
    def test_malformed_or_missing_stories_are_refused(self):
        for bad in (None, "", "  ", "I want a thing", "As a user, I want a thing", "As a user, so that it works", "As a , I want x so that y",
                    "As a user I want  so that y"):
            with self.subTest(bad):
                with self.assertRaises(story.StoryError):
                    story.validate(bad)
    def test_the_cli_checks_a_story(self):
        run = lambda *a: subprocess.run([sys.executable, str(PACK / "scripts/story.py"), *a], capture_output=True, text=True)
        self.assertEqual(run("check", STORY).returncode, 0)
        self.assertEqual(run("check", "just do it").returncode, 1)
class Drafting(unittest.TestCase):
    def test_a_drafted_create_ticket_carries_the_story_above_the_criteria(self):
        body = intake.draft(R, [], story=STORY)["body"]
        self.assertIn(story.HEADING, body)
        self.assertIn(f"> {STORY}", body)
        self.assertLess(body.index(story.HEADING), body.index("Acceptance criteria"))
        self.assertGreater(body.index(story.HEADING), body.index("Ticket spec"))
        self.assertEqual(story.extract(body), STORY)
    def test_a_drafted_update_ticket_carries_the_story_too(self):
        body = intake.draft_update("ComparisonBox", "tenant1", "add a footnote", [], FOUND, story=STORY)["body"]
        self.assertLess(body.index(story.HEADING), body.index("Acceptance criteria"))
        self.assertEqual(story.extract(body), STORY)
    def test_a_new_ticket_without_a_story_is_refused(self):
        for bad in (None, "", "make it nice"):
            with self.subTest(bad):
                with self.assertRaisesRegex(intake.IntakeError, "user story"):
                    intake.draft(R, [], story=bad)
                with self.assertRaisesRegex(intake.IntakeError, "user story"):
                    intake.draft_update("ComparisonBox", "tenant1", "x", [], FOUND, story=bad)
class OldTickets(unittest.TestCase):
    def test_a_ticket_filed_before_stories_has_none_and_still_parses(self):
        self.assertIsNone(story.extract(OLD_BODY))
        self.assertIsNone(story.extract(""))
        self.assertIsNone(story.extract(None))
        self.assertEqual(router.grade({"name": "x", "spec": OLD_BODY}), "medium")  # the playbook line is still read
    def test_a_story_heading_with_nothing_usable_under_it_counts_as_none(self):
        self.assertIsNone(story.extract(f"{story.HEADING}\n> TBD\n\n### ✅ Acceptance criteria\n- [ ] a\n"))
class ReviewVerdict(unittest.TestCase):
    BASE = {"from": "review", "to": "security", "summary": "s", "result": "approved", "score": 5, "repos": [{"repo": "a/b", "pr": 1, "head": "h"}],
            "repo_scores": [{"repo": "a/b", "score": 5, "checks": {"pass": 9, "n/a": 1, "fail": 0}}]}
    def test_the_story_verdict_is_recorded_and_shown(self):
        for v in ("met", "none"):
            handoff.validate({**self.BASE, "story": v})
        self.assertIn("**User story:** ✅ met", handoff.render({**self.BASE, "story": "met", "v": 1, "item_id": "1"}))
        self.assertNotIn("User story", handoff.render({**self.BASE, "v": 1, "item_id": "1"}))  # old handoffs have no verdict
    def test_a_missed_story_cannot_be_approved_and_an_unknown_verdict_is_refused(self):
        with self.assertRaisesRegex(handoff.HandoffError, "misses the user story"):
            handoff.validate({**self.BASE, "story": "gap"})
        with self.assertRaisesRegex(handoff.HandoffError, "story must be one of"):
            handoff.validate({**self.BASE, "story": "maybe"})
        bounce = {"from": "review", "to": "build", "summary": "s", "result": "bounced", "score": 4, "story": "gap",
                  "findings": [{"severity": "should", "file": "a:1", "issue": "does not do what the story asks"}]}
        handoff.validate(bounce)
if __name__ == "__main__":
    unittest.main()
