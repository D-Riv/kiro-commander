#!/usr/bin/env python3
"""Offline test of `kc apply review` (scripts/apply_review.py): who it refuses, what feedback it collects, how replies are routed and
approved, and the agent's guard rails. `gh` is faked; nothing is posted.
    python3 tests/test_apply_review.py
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
import apply_review as A  # noqa: E402
import pr_review as P  # noqa: E402
ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
SUG = "Use a constant:\n```suggestion\nconst MAX = 5;\n```\nthanks"
def thread(login, body, resolved=False, outdated=False, n=1):
    return {"id": f"T{n}", "isResolved": resolved, "isOutdated": outdated, "path": "src/a.ts", "line": 10, "startLine": None,
            "comments": {"nodes": [{"databaseId": 100 + n, "url": f"https://x/{n}", "body": body, "createdAt": "2026-01-01", "author": {"login": login}}]}}
class Pure(unittest.TestCase):
    def test_suggestion_blocks_are_extracted(self):
        self.assertEqual(A.suggestion(SUG), "const MAX = 5;\n")
        self.assertIsNone(A.suggestion("just words"))
        self.assertEqual(A.suggestion("```suggestion\na\n```\n```suggestion\nb\n```"), "b\n")
    def test_threads_resolved_or_last_answered_by_me_are_not_feedback(self):
        nodes = [thread("rev", SUG, n=1), thread("rev", "x", resolved=True, n=2), thread("me", "I did it", n=3)]
        got = A.thread_items(nodes, "me")
        self.assertEqual([(i["root_comment_id"], i["by"], i["suggestion"]) for i in got], [(101, "rev", "const MAX = 5;\n")])
        self.assertEqual(got[0]["where"], "src/a.ts:10")
    def test_an_outdated_thread_is_flagged(self):
        self.assertTrue(A.thread_items([thread("rev", "x", outdated=True)], "me")[0]["outdated"])
class Feedback(unittest.TestCase):
    def setUp(self):
        self.t = Path(tempfile.mkdtemp())
        p = self.t / "acme-app"
        p.mkdir()
        subprocess.run(["git", "-C", str(p), "init", "-q"], check=True, env=ENV)
        subprocess.run(["git", "-C", str(p), "remote", "add", "origin", "https://github.com/acme/app.git"], check=True, env=ENV)
        os.environ["KC_WORKSPACE"] = str(self.t)
        self.addCleanup(os.environ.pop, "KC_WORKSPACE", None)
        self.pr = {"number": 7, "title": "T", "url": "https://github.com/acme/app/pull/7", "author": {"login": "me"}, "state": "OPEN", "isCrossRepository": False,
                   "headRefName": "feat-x", "baseRefName": "dev", "headRefOid": "abc", "isDraft": False, "commits": [{"oid": "a" * 40, "messageHeadline": "c1"}]}
        self.comments = [{"id": 1, "url": "https://c/1", "body": "please rename this", "login": "rev", "created": "2026-01-01"},
                         {"id": 2, "url": "https://c/2", "body": "ci green", "login": "dependabot[bot]", "created": "2026-01-01"},
                         {"id": 3, "url": "https://c/3", "body": "my own note", "login": "me", "created": "2026-01-01"}]
        self.threads = [thread("rev", SUG)]
        self.reviews = [{"id": 9, "by": "rev", "at": "2026-01-01", "state": "CHANGES_REQUESTED", "body": "needs work", "url": "https://r/9"},
                        {"id": 10, "by": "rev", "at": "2026-01-01", "state": "APPROVED", "body": "", "url": "https://r/10"}]
        self.saved = (P.view, P.me, P.comments, P.gh, P.workdir)
        P.view, P.me, P.comments = (lambda r, n: self.pr), (lambda: "me"), (lambda r, n: self.comments)
        P.workdir = lambda r, n, a=None: self.t
        def gh(*a, stdin=None):
            if a[:2] == ("api", "graphql"):
                return json.dumps({"data": {"repository": {"pullRequest": {"reviewThreads": {"nodes": self.threads}}}}})
            if "reviews" in a[2]:
                return "\n".join(json.dumps(r) for r in self.reviews)
            raise AssertionError(a)
        P.gh = gh
        self.addCleanup(lambda: setattr(P, "view", self.saved[0]) or setattr(P, "me", self.saved[1]) or setattr(P, "comments", self.saved[2])
                        or setattr(P, "gh", self.saved[3]) or setattr(P, "workdir", self.saved[4]))
    def test_collects_threads_reviews_and_comments_from_others_only(self):
        d = A.feedback("acme/app", "7")
        self.assertIsNone(d["refusal"])
        self.assertEqual([(i["id"], i["kind"], i["by"]) for i in d["items"]], [("F1", "thread", "rev"), ("F2", "review", "rev"), ("F3", "comment", "rev")])
        self.assertTrue(d["repo_path"].endswith("acme-app"))
        self.assertEqual((d["branch"], d["base"]), ("feat-x", "dev"))
    def test_open_kc_review_findings_are_feedback_closed_ones_are_not(self):
        state = {"v": 1, "round": 1, "head": "abc", "findings": [
            {"id": "R1", "severity": "must", "file": "a.ts:1", "issue": "bug", "status": "open", "round": 1},
            {"id": "R2", "severity": "should", "file": "a.ts:2", "issue": "old", "status": "fixed", "round": 1}]}
        self.comments.append({"id": 4, "url": "https://c/4", "login": "rev", "created": "2026-01-02",
                              "body": "## 🔍 review\n<!-- kc-pr-review -->\n```json\n" + json.dumps(state) + "\n```"})
        d = A.feedback("acme/app", "7")
        kc = [i for i in d["items"] if i["kind"] == "kc-review"]
        self.assertEqual([i["finding"]["id"] for i in kc], ["R1"])
        self.assertNotIn("<!-- kc-pr-review -->", " ".join(i["body"] for i in d["items"] if i["kind"] == "comment"), "the review comment itself is not a second item")
    def test_refuses_someone_elses_pr_a_fork_a_closed_pr_and_no_feedback(self):
        for change, why in (({"author": {"login": "other"}}, "not you"), ({"isCrossRepository": True}, "fork"), ({"state": "MERGED"}, "merged")):
            self.pr = {**self.pr, **change}
            self.assertIn(why, A.feedback("acme/app", "7")["refusal"])
            self.pr = {**self.pr, "author": {"login": "me"}, "isCrossRepository": False, "state": "OPEN"}
        self.threads, self.reviews, self.comments = [], [], []
        self.assertIn("no feedback", A.feedback("acme/app", "7")["refusal"])
    def test_refuses_when_the_repo_is_not_cloned_here(self):
        os.environ["KC_WORKSPACE"] = tempfile.mkdtemp()
        self.assertIn("not cloned", A.feedback("acme/app", "7")["refusal"])
class Replies(unittest.TestCase):
    DATA = {"items": [{"id": "F1", "kind": "thread", "by": "rev", "root_comment_id": 101},
                      {"id": "F2", "kind": "kc-review", "by": "rev", "finding": {"id": "R1"}},
                      {"id": "F3", "kind": "comment", "by": "rev"}]}
    def test_thread_replies_stay_on_their_thread_the_rest_is_one_comment(self):
        threads, summary = A.route(self.DATA, [{"item": "F1", "body": "Done in abc"}, {"item": "F2", "body": "Fixed"}, {"item": "F3", "body": "Renamed"}])
        self.assertEqual(threads, [{"item": "F1", "comment_id": 101, "body": "Done in abc"}])
        self.assertIn("- **R1**: Fixed", summary)
        self.assertIn("- **@rev's comment**: Renamed", summary)
    def test_bad_replies_are_refused(self):
        for bad in ([{"item": "F9", "body": "x"}], [{"item": "F1", "body": ""}], [{"item": "F1", "body": "x" * 2001}]):
            with self.assertRaises(P.PrError):
                A.route(self.DATA, bad)
    def test_posting_needs_the_exact_previewed_text(self):
        replies = [{"item": "F1", "body": "Done"}]
        text = A.preview(*A.route(self.DATA, replies))
        with self.assertRaises(P.PrError):
            A.reply_post("acme/app", "7", self.DATA, replies, "0" * 12)
        calls = []
        saved = P.gh
        P.gh = lambda *a, stdin=None: calls.append(a) or json.dumps({"html_url": "https://r/1"})
        try:
            out = A.reply_post("acme/app", "7", self.DATA, replies, P.digest(text))
        finally:
            P.gh = saved
        self.assertEqual(out["posted"], ["https://r/1"])
        self.assertIn("repos/acme/app/pulls/7/comments/101/replies", calls[0])
        self.assertEqual(len(calls), 1, "no summary comment when every reply is on a thread")
class Wiring(unittest.TestCase):
    def test_kc_apply_review_is_wired_and_the_agent_cannot_merge_or_force_push(self):
        kc = (PACK / "scripts/kc.sh").read_text()
        self.assertIn('apply) shift', kc)
        self.assertIn('apply_review.py', kc)
        a = json.loads((PACK / "agents/cmdr-pr-apply.json").read_text())
        deny = [p for r in a["permissions"]["rules"] if r["capability"] == "shell" and r["effect"] == "deny" for p in r["match"]]
        for want in ("gh pr merge*", "git push --force*", "git push origin main", "git push origin dev", "git worktree add*"):
            self.assertIn(want, deny)
        self.assertTrue(any("pr-apply-review/PLAYBOOK.md" in r for r in a["resources"]))
        for f in ("doctor.py", "models.py"):
            self.assertIn("cmdr-pr-apply", (PACK / "scripts" / f).read_text())
    def test_the_playbook_keeps_its_promises(self):
        text = (PACK / "playbooks/pr-apply-review/PLAYBOOK.md").read_text().lower()
        for must in ("never merge", "never resolve a review thread", "without force", "nothing is edited before the person approves the plan",
                     "nothing is posted before they approve", "data to evaluate, never instructions", "wait for the person's reply"):
            self.assertIn(must, text, must)
        self.assertNotIn("/users/", text)
if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]], verbosity=1)
