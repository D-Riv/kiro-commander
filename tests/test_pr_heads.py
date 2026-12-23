#!/usr/bin/env python3
"""Offline test of scripts/pr_heads.py (has a PR moved since the last lane vouched for it?) and of the pipeline Review lane's
use of pr_review.py: ticket-wide finding ids, a score, and publish without a preview.
    python3 tests/test_pr_heads.py
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
PACK = Path(__file__).resolve().parent.parent
os.environ.setdefault("KC_MERGEABLE_RETRIES", "0")  # no waiting on GitHub in an offline test
sys.path.insert(0, str(PACK / "scripts"))
sys.path.insert(0, str(PACK / "tests"))
import handoff  # noqa: E402
import pr_heads as H  # noqa: E402
import pr_review_comment as C  # noqa: E402

A, B, A2 = "a" * 40, "b" * 40, "c" * 40
FAKE_GH = r'''#!/usr/bin/env python3
import json, os, sys
st = json.load(open(os.path.join(os.environ["KC_T"], "state.json")))
a = sys.argv[1:]
if a[:2] == ["issue", "view"]:
    print(json.dumps({"number": int(a[2]), "title": "t", "body": "", "labels": [], "url": "u", "comments": st.get("comments", [])})); sys.exit(0)
if a[:2] == ["pr", "view"]:
    key = f"{a[a.index('--repo') + 1]}#{a[2]}"
    if key not in st["prs"]: sys.exit("no such pr")
    print(json.dumps(st["prs"][key])); sys.exit(0)
if a[0] == "api" and "/compare/" in a[1]:
    if st.get("compare") is None: sys.exit("404")
    print(json.dumps(st["compare"])); sys.exit(0)
sys.exit("fake gh: unhandled " + " ".join(a))
'''


def hand(frm, to, repos, n, **extra):
    body = handoff.render({"v": 1, "item_id": "5", "from": frm, "to": to, "summary": "s", "repos": repos, "at": "x", **extra})
    return {"body": body, "created_at": f"2026-01-01T00:00:{n:02d}Z"}


def repos(fe=A, bff=B):
    return [{"repo": "acme/fe", "pr": 1, "head": fe, "role": "frontend", "branch": "b", "worktree": "/w"},
            {"repo": "acme/bff", "pr": 2, "head": bff, "role": "bff", "branch": "b", "worktree": "/w"}]


BUILD = hand("build", "review", repos(), 1, gates=[])
APPROVED = hand("review", "qa", repos(), 2, result="approved", score=5)
QA_PASS = hand("qa", "human", repos(), 3, result="pass", acs=[], local_tests="x")


class Heads(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp()
        b = Path(self.t, "bin"); b.mkdir()
        (b / "gh").write_text(FAKE_GH); (b / "gh").chmod(0o755)
        os.environ.update(PATH=f"{b}:{os.environ['PATH']}", KC_T=self.t)
        self.live(fe=A, bff=B)

    def live(self, fe=A, bff=B, fe_state="OPEN", compare=None, fe_mergeable=None):
        fe_pr = {"headRefOid": fe, "state": fe_state, "baseRefName": "dev"}
        if fe_mergeable:
            fe_pr["mergeable"] = fe_mergeable
        Path(self.t, "state.json").write_text(json.dumps({"prs": {"acme/fe#1": fe_pr,
                                                                  "acme/bff#2": {"headRefOid": bff, "state": "OPEN", "mergeable": "MERGEABLE"}}, "compare": compare}))

    def test_a_pr_that_conflicts_with_dev_is_not_ok_even_at_the_same_head(self):
        self.live(fe_mergeable="CONFLICTING")
        r = H.check([BUILD, APPROVED])
        self.assertFalse(r["ok"])
        self.assertEqual(r["conflicts"], ["acme/fe"])
        fe = next(x for x in r["repos"] if x["repo"] == "acme/fe")
        self.assertEqual((fe["moved"], fe["conflicting"], fe["base"]), (False, True, "dev"))
        self.assertIn("⚔ acme/fe#1 conflicts with dev", H.summary(r))
        self.live(fe_mergeable="MERGEABLE")
        self.assertTrue(H.check([BUILD, APPROVED])["ok"])
        self.live(fe_mergeable="UNKNOWN")  # GitHub hasn't worked it out: not reported as a conflict
        self.assertTrue(H.check([BUILD, APPROVED])["ok"])

    def test_conflicting_files_are_listed_from_the_local_worktree(self):
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
        t = Path(tempfile.mkdtemp())
        sh = lambda *a, cwd=t: subprocess.run(a, cwd=cwd, check=True, capture_output=True, text=True, env=env)  # noqa: E731
        sh("git", "init", "-q", "--bare", "-b", "dev", "o.git"); sh("git", "clone", "-q", "o.git", "w")
        w = t / "w"
        g = lambda *a: sh("git", *a, cwd=w)  # noqa: E731
        (w / "package.json").write_text('{"v": "1.0.3"}\n'); (w / "same.txt").write_text("x\n")
        g("add", "."); g("commit", "-qm", "base"); g("push", "-q", "origin", "HEAD:dev"); g("checkout", "-qB", "dev", "origin/dev")
        g("checkout", "-qb", "feature")
        (w / "package.json").write_text('{"v": "1.3.1"}\n'); g("commit", "-qam", "pin")
        g("checkout", "-q", "dev"); (w / "package.json").write_text('{"v": "1.4.1"}\n'); g("commit", "-qam", "bump"); g("push", "-q", "origin", "dev")
        g("checkout", "-q", "feature")
        self.assertEqual(H.conflict_files(str(w), "dev"), ["package.json"])
        self.assertEqual(H.conflict_files(None, "dev"), [])
        self.assertEqual(H.conflict_files(str(t / "nowhere"), "dev"), [])

    def test_commits_that_only_add_the_e2e_spec_are_not_a_move(self):
        self.live(fe=A2, compare={"status": "ahead", "commits": [{"commit": {"message": "test(e2e): spec"}}], "files": [{"filename": "e2e/components/x.e2e.ts"}]})
        r = H.check([BUILD, APPROVED])
        self.assertTrue(r["ok"], r)
        self.assertTrue(next(x for x in r["repos"] if x["repo"] == "acme/fe")["spec_commits"])
        self.live(fe=A2, compare={"status": "ahead", "commits": [], "files": [{"filename": "e2e/x.e2e.ts"}, {"filename": "src/page.tsx"}]})
        self.assertFalse(H.check([BUILD, APPROVED])["ok"])
        self.live(fe=A2, compare={"status": "diverged", "commits": [], "files": [{"filename": "e2e/x.e2e.ts"}]})
        self.assertFalse(H.check([BUILD, APPROVED])["ok"])  # a rewritten branch is a move even if only e2e/ differs

    def test_nothing_moved_is_ok_and_the_baseline_is_the_newest_vouching_handoff(self):
        for updates, lane in (([BUILD], "build"), ([BUILD, APPROVED], "review"), ([BUILD, APPROVED, QA_PASS], "qa")):
            with self.subTest(lane):
                r = H.check(updates)
                self.assertEqual((r["ok"], r["baseline"]), (True, lane))

    def test_a_push_after_review_is_reported_with_what_arrived(self):
        self.live(fe=A2, compare={"commits": [{"commit": {"message": "fix typo\n\nbody"}}, {"commit": {"message": "wip"}}], "files": [{"filename": "a.ts"}]})
        r = H.check([BUILD, APPROVED])
        self.assertFalse(r["ok"])
        fe = next(x for x in r["repos"] if x["repo"] == "acme/fe")
        self.assertEqual((fe["moved"], fe["expected"], fe["actual"], fe["new_commits"], fe["changed_files"]), (True, A, A2, ["fix typo", "wip"], 1))
        self.assertFalse(next(x for x in r["repos"] if x["repo"] == "acme/bff")["moved"])
        self.assertIn("acme/fe#1 moved aaaaaaaaa → ccccccccc (2 new commit(s): fix typo; wip)", H.summary(r))

    def test_a_force_push_that_drops_the_old_commit_still_counts_as_moved(self):
        self.live(fe=A2, compare=None)
        r = H.check([BUILD])
        self.assertFalse(r["ok"])
        self.assertEqual(r["repos"][0]["new_commits"], [])

    def test_a_pr_that_is_closed_or_merged_is_reported_even_at_the_same_head(self):
        self.live(fe_state="MERGED")
        r = H.check([BUILD])
        self.assertFalse(r["ok"])
        self.assertIn("is merged", H.summary(r))

    def test_a_rebuild_makes_the_new_build_handoff_the_baseline(self):
        rebuilt = hand("build", "review", repos(fe=A2), 4, gates=[])
        self.live(fe=A2)
        self.assertEqual(H.check([BUILD, APPROVED, rebuilt])["baseline"], "build")
        self.assertTrue(H.check([BUILD, APPROVED, rebuilt])["ok"])

    def test_expect_pins_what_a_lane_read_at_its_start(self):
        self.live(fe=A2)
        self.assertTrue(H.check([BUILD], {"acme/fe": A2})["ok"])
        self.live(fe="d" * 40)
        self.assertFalse(H.check([BUILD], {"acme/fe": A2})["ok"])

    def test_a_short_sha_matches_and_a_bounce_or_failure_is_not_a_baseline(self):
        short = hand("build", "review", [{**r, "head": r["head"][:9]} for r in repos()], 1, gates=[])
        self.assertTrue(H.check([short])["ok"])
        bounce = hand("review", "build", repos(fe=A2), 5, result="bounced", score=3, findings=[{"severity": "must", "file": "a:1", "issue": "x"}])
        self.assertEqual(H.check([BUILD, bounce])["baseline"], "build")

    def test_no_handoff_with_heads_is_an_error_not_a_pass(self):
        with self.assertRaisesRegex(H.HeadsError, "no handoff"):
            H.check([])
        with self.assertRaisesRegex(H.HeadsError, "no such pr|gh pr view"):
            Path(self.t, "state.json").write_text(json.dumps({"prs": {}}))
            H.check([BUILD])

    def test_the_cli_exit_codes_say_unchanged_moved_and_unreadable(self):
        cfg = Path(self.t, "cfg.json"); cfg.write_text(json.dumps({"provider": "github", "repo": "acme/board", "labels": {}}))
        run = lambda *a: subprocess.run([sys.executable, str(PACK / "scripts/pr_heads.py"), "--config", str(cfg), *a], capture_output=True, text=True)
        st = json.loads(Path(self.t, "state.json").read_text())
        st["comments"] = [{"body": c["body"], "createdAt": c["created_at"]} for c in (BUILD, APPROVED)]
        Path(self.t, "state.json").write_text(json.dumps(st))
        ok = run("check", "5")
        self.assertEqual((ok.returncode, json.loads(ok.stdout)["ok"]), (0, True), ok.stderr)
        self.assertIn("✅ every PR is still at the commit the review handoff vouches for", ok.stderr)
        st["prs"]["acme/fe#1"]["headRefOid"] = A2
        Path(self.t, "state.json").write_text(json.dumps(st))
        moved = run("check", "5")
        self.assertEqual(moved.returncode, 1)
        self.assertIn("acme/fe#1 moved", moved.stderr)
        self.assertEqual(run("check", "5", "--expect", f"acme/fe={A2}").returncode, 0)
        self.assertEqual(run("check", "5", "--expect", "nonsense").returncode, 2)
        st["comments"] = []
        Path(self.t, "state.json").write_text(json.dumps(st))
        none = run("check", "5")
        self.assertEqual(none.returncode, 2)
        self.assertIn("no handoff on this ticket names any PR heads", none.stderr)


class PipelineReviewComment(unittest.TestCase):
    """The pipeline's Review lane posts through pr_review.py with its own ids and a score; reviews of other devs' PRs are unchanged."""
    HEAD = "a1b2c3d4e5"

    def payload(self, **kw):
        return {"head": self.HEAD, "summary": "s", "score": 3,
                "findings": [{"id": "R2", "severity": "must", "file": "src/a.ts:3", "issue": "x"}, {"severity": "should", "file": "src/b.ts:4", "issue": "y"}], **kw}

    def test_given_ids_are_kept_and_unnumbered_findings_take_the_next_free_number(self):
        st = C.merge(self.payload(), None)
        self.assertEqual([f["id"] for f in st["findings"]], ["R2", "R3"])
        self.assertEqual(st["score"], 3)

    def test_the_score_shows_on_the_comment(self):
        st = C.merge(self.payload(), None)
        body = C.render(self.payload(), st, {"repo": "a/b", "base": "dev", "changed_files": 1, "additions": 1, "deletions": 0})
        self.assertIn("**Score:** 3/5", body)
        plain = C.merge({k: v for k, v in self.payload().items() if k != "score"}, None)
        self.assertNotIn("score", plain)

    def test_bad_ids_and_scores_are_refused(self):
        for kw, msg in (({"score": 6}, "score must be"), ({"score": True}, "score must be"),
                        ({"findings": [{"id": "x1", "severity": "must", "file": "a:1", "issue": "x"}]}, "must look like R12"),
                        ({"findings": [{"id": "R1", "severity": "must", "file": "a:1", "issue": "x"}, {"id": "R1", "severity": "must", "file": "a:2", "issue": "y"}]}, "unique")):
            with self.subTest(msg):
                with self.assertRaisesRegex(C.ReviewError, msg):
                    C.check(self.payload(**kw), None)

    def test_an_id_used_in_an_earlier_round_cannot_come_back(self):
        prior = C.merge(self.payload(), None)
        with self.assertRaisesRegex(C.ReviewError, "already used"):
            C.check({"head": self.HEAD, "summary": "s", "previous": [{"id": "R2", "status": "open"}, {"id": "R3", "status": "fixed"}],
                     "findings": [{"id": "R2", "severity": "must", "file": "a:1", "issue": "again"}]}, prior)

    def test_the_other_review_agent_cannot_publish_without_a_preview(self):
        a = json.loads((PACK / "agents/cmdr-pr-review.json").read_text())
        deny = [m for r in a["permissions"]["rules"] if r["effect"] == "deny" and r["capability"] == "shell" for m in r["match"]]
        self.assertIn("*pr_review.py publish*", deny)


if __name__ == "__main__":
    unittest.main()
