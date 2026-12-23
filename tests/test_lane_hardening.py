#!/usr/bin/env python3
"""Offline test of the lane guard rails: worktree.py (one managed place, safe to repeat), build_mode.py (which pass Build is on),
and the QA handoff refusing code that is not what Review approved.
    python3 tests/test_lane_hardening.py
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
import build_mode as B  # noqa: E402
import handoff  # noqa: E402
import worktree as W  # noqa: E402

ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")


def sh(cwd, *args):
    return subprocess.run(args, cwd=cwd, check=True, capture_output=True, text=True, env=ENV).stdout.strip()


class Worktrees(unittest.TestCase):
    def setUp(self):
        t = Path(tempfile.mkdtemp())
        sh(t, "git", "init", "-q", "--bare", "-b", "dev", "origin.git")
        sh(t, "git", "clone", "-q", "origin.git", "fe")
        self.repo = t / "fe"
        (self.repo / "f.txt").write_text("base")
        sh(self.repo, "git", "add", "."); sh(self.repo, "git", "commit", "-qm", "base"); sh(self.repo, "git", "push", "-q", "origin", "HEAD:dev")
        sh(self.repo, "git", "checkout", "-q", "-B", "dev", "origin/dev")
        self.root = t / "managed"
        W.ROOT = self.root

    def test_a_worktree_lands_under_the_managed_root_cut_from_the_base_branch(self):
        out = W.add(self.repo, "feature-box-12-dr", "12")
        self.assertEqual(Path(out["path"]), self.root / "fe-12")
        self.assertEqual((out["reused"], out["base"]), (False, "dev"))
        self.assertEqual(sh(out["path"], "git", "branch", "--show-current"), "feature-box-12-dr")
        self.assertEqual(sh(out["path"], "git", "rev-parse", "HEAD"), sh(self.repo, "git", "rev-parse", "origin/dev"))

    def test_running_it_again_gives_the_same_worktree_back_instead_of_a_second_or_an_error(self):
        first = W.add(self.repo, "feature-box-12-dr", "12")
        again = W.add(self.repo, "feature-box-12-dr", "12")
        self.assertEqual((os.path.realpath(again["path"]), again["reused"]), (os.path.realpath(first["path"]), True))
        self.assertEqual(len(W.listing(self.repo)), 2)

    def test_a_branch_left_without_a_worktree_is_checked_out_again_with_its_commits(self):
        out = W.add(self.repo, "feature-box-12-dr", "12")
        (Path(out["path"]) / "g.txt").write_text("work"); sh(out["path"], "git", "add", "."); sh(out["path"], "git", "commit", "-qm", "wip")
        sh(self.repo, "git", "worktree", "remove", "--force", out["path"])
        back = W.add(self.repo, "feature-box-12-dr", "12")
        self.assertTrue(back["from_existing_branch"])
        self.assertTrue((Path(back["path"]) / "g.txt").exists())

    def test_a_second_worktree_for_the_same_repo_and_ticket_needs_a_suffix(self):
        W.add(self.repo, "feature-box-12-dr", "12")
        e2e = W.add(self.repo, "e2e-box-12-dr", "12", suffix="e2e")
        self.assertEqual(Path(e2e["path"]), self.root / "fe-12-e2e")
        with self.assertRaisesRegex(W.WorktreeError, "already exists"):
            W.add(self.repo, "another-12-dr", "12")

    def test_find_lists_this_tickets_worktrees_and_not_another_tickets(self):
        W.add(self.repo, "feature-box-12-dr", "12")
        W.add(self.repo, "e2e-box-12-dr", "12", suffix="e2e")
        W.add(self.repo, "feature-box-112-dr", "112")
        got = W.find("12")
        self.assertEqual(sorted(g["branch"] for g in got), ["e2e-box-12-dr", "feature-box-12-dr"])
        self.assertTrue(all(g["clean"] and g["repo"] == "fe" for g in got))
        self.assertEqual(W.find("7"), [])

    def test_bad_names_and_non_repos_are_refused(self):
        for branch in ("feature/x", "-rf", "a b", "../x", ""):
            with self.subTest(branch):
                with self.assertRaises(W.WorktreeError):
                    W.add(self.repo, branch, "12")
        with self.assertRaises(W.WorktreeError):
            W.add(self.repo, "ok-12-dr", "../12")
        with self.assertRaises(W.WorktreeError):
            W.add(self.repo, "ok-12-dr", "12", suffix="2e2")
        with self.assertRaisesRegex(W.WorktreeError, "not a git repository"):
            W.add(Path(tempfile.mkdtemp()), "ok-12-dr", "12")


def comment(body, n=[0]):
    n[0] += 1
    return {"body": body, "created_at": f"2026-01-01T00:00:{n[0]:02d}Z"}


PLAN = comment("<!-- kc-plan rev=1 -->\n# 🛑 APPROVAL NEEDED · Plan, revision 1\n\nreply `approved`")
BUILT = comment(handoff.render({"v": 1, "item_id": "5", "from": "build", "to": "review", "summary": "built", "repos": [], "gates": [], "at": "x"}))
GATED = "playbook: multi-tenant-component-create\ntenant: tenant1\ncomponent: X"


class Modes(unittest.TestCase):
    def mode(self, spec, *updates):
        return B.mode_for({"spec": spec, "updates": list(updates)})

    def test_a_gated_ticket_with_no_plan_gets_a_plan_first(self):
        self.assertEqual(self.mode(GATED)["mode"], "plan")

    def test_a_posted_plan_nobody_answered_means_wait_not_a_second_plan(self):
        self.assertEqual(self.mode(GATED, PLAN)["mode"], "wait")

    def test_approval_means_build_and_a_rejection_means_revise_with_its_reason(self):
        self.assertEqual(self.mode(GATED, PLAN, comment("approved"))["mode"], "build")
        r = self.mode(GATED, PLAN, comment("not approved: add the home page"))
        self.assertEqual((r["mode"], r["reason"], r["revision"]), ("revise", "add the home page", 2))

    def test_a_new_plan_after_a_rejection_waits_again(self):
        plan2 = comment("<!-- kc-plan rev=2 -->\nplan 2")
        self.assertEqual(self.mode(GATED, PLAN, comment("not approved: x"), plan2)["mode"], "wait")

    def test_a_ticket_that_was_built_is_a_rebuild_even_when_the_last_words_look_like_a_plan_rejection(self):
        r = self.mode(GATED, PLAN, comment("approved"), BUILT, comment("not approved: the footer is wrong"))
        self.assertEqual((r["mode"], r["builds"]), ("rebuild", 1))

    def test_tickets_without_a_gate_just_build(self):
        self.assertEqual(self.mode("")["mode"], "build")
        self.assertEqual(self.mode("no playbook here, just text")["mode"], "build")
        self.assertEqual(self.mode("", BUILT)["mode"], "rebuild")

    def test_the_old_playbook_name_is_gated_too_and_an_unknown_one_blocks(self):
        self.assertEqual(self.mode("playbook: multi-tenant-component\ntenant: tenant1")["mode"], "plan")
        self.assertEqual(self.mode("playbook: multi-tenant-component-update\ntenant: tenant1")["mode"], "plan")
        r = self.mode("playbook: made-up-name")
        self.assertEqual(r["mode"], "blocked")
        self.assertIn("made-up-name", r["reason"])

    def test_a_playbook_with_no_gate_builds_straight_away(self):
        d = Path(tempfile.mkdtemp())
        (d / "plain").mkdir()
        for f in ("PLAYBOOK.md", "INTAKE.md"):
            (d / "plain" / f).write_text("x")
        (d / "plain" / "playbook.json").write_text(json.dumps({"name": "plain", "title": "t", "summary": "s", "use_when": ["u"], "input": "i",
                                                                "spec_fields": ["playbook"], "intake": "INTAKE.md", "status": "stable"}))
        self.assertEqual(B.mode_for({"spec": "playbook: plain", "updates": []}, d)["mode"], "build")

    def test_both_shipped_multi_tenant_playbooks_declare_the_gate(self):
        import playbooks
        for n in ("multi-tenant-component-create", "multi-tenant-component-update"):
            self.assertIs(playbooks.load(playbooks.PLAYBOOKS / n)[0].get("plan_gate"), True, n)


FAKE_GH = r'''#!/usr/bin/env python3
import json, os, sys
store = os.path.join(os.environ["KC_T"], "comments.json")
c = json.load(open(store)) if os.path.exists(store) else []
a = sys.argv[1:]
if a[:2] == ["issue", "comment"]:
    c.append({"body": a[a.index("--body") + 1], "createdAt": f"2026-01-01T00:00:{len(c):02d}Z"})
    json.dump(c, open(store, "w")); sys.exit(0)
if a[:2] == ["issue", "view"]:
    print(json.dumps({"number": int(a[2]), "title": "t", "body": "", "labels": [], "url": "u", "comments": c})); sys.exit(0)
if a[0] == "api" and "/compare/" in a[1]:
    files = json.loads(os.environ.get("KC_COMPARE_FILES", "[]"))
    print(json.dumps({"status": "ahead", "files": [{"filename": f} for f in files]})); sys.exit(0)
sys.exit("fake gh: unhandled " + " ".join(a))
'''
REVIEWED = [{"repo": "acme/fe", "pr": 1, "head": "a" * 40}, {"repo": "acme/bff", "pr": 2, "head": "b" * 40}]
REVIEW_OK = {"from": "review", "to": "security", "summary": "s", "result": "approved", "score": 5, "repos": REVIEWED,
             "repo_scores": [{"repo": r["repo"], "score": 5, "checks": {"pass": 9, "n/a": 1, "fail": 0}} for r in REVIEWED]}
QA = {"from": "qa", "to": "human", "summary": "s", "result": "pass", "acs": [{"ac": "a", "result": "pass"}], "local_tests": "npm run test:e2e", "repos": REVIEWED}


class TestedHeads(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp()
        b = Path(self.t, "bin"); b.mkdir()
        (b / "gh").write_text(FAKE_GH); (b / "gh").chmod(0o755)
        cfg = Path(self.t, "cfg.json"); cfg.write_text(json.dumps({"provider": "github", "repo": "acme/board", "labels": {}}))
        self.cfg, self.env = ["--config", str(cfg)], dict(os.environ, PATH=f"{b}:{os.environ['PATH']}", KC_T=self.t)

    def write(self, payload):
        return subprocess.run([sys.executable, str(PACK / "scripts/handoff.py"), *self.cfg, "write", "9", "--json", json.dumps(payload)],
                              capture_output=True, text=True, env=self.env)

    def test_qa_passing_the_exact_commits_review_approved_is_accepted(self):
        self.assertEqual(self.write(REVIEW_OK).returncode, 0)
        self.assertEqual(self.write(QA).returncode, 0)

    def test_qa_passing_a_moved_head_is_refused_and_says_why(self):
        self.write(REVIEW_OK)
        moved = {**QA, "repos": [{**REVIEWED[0], "head": "c" * 40}, REVIEWED[1]]}
        r = self.write(moved)
        self.assertEqual(r.returncode, 2, r.stdout)
        self.assertIn("QA tested ccccccccc but Review approved aaaaaaaaa", r.stderr)
        self.assertIn("change more than the e2e spec", r.stderr)

    def test_qa_s_own_spec_commit_on_top_of_the_reviewed_head_is_accepted(self):
        self.write(REVIEW_OK)
        moved = {**QA, "repos": [{**REVIEWED[0], "head": "c" * 40}, REVIEWED[1]]}
        self.env["KC_COMPARE_FILES"] = json.dumps(["e2e/components/box.e2e.ts", "e2e/kc/kc-helpers.ts"])
        self.assertEqual(self.write(moved).returncode, 0)
        self.env["KC_COMPARE_FILES"] = json.dumps(["e2e/components/box.e2e.ts", "src/app/page.tsx"])
        self.assertEqual(self.write(moved).returncode, 2)  # a spec commit that also changes app code is a move

    def test_qa_leaving_out_a_reviewed_repo_is_refused(self):
        self.write(REVIEW_OK)
        r = self.write({**QA, "repos": [REVIEWED[0]]})
        self.assertEqual(r.returncode, 2)
        self.assertIn("repos is missing acme/bff", r.stderr)

    def test_a_qa_fail_may_report_whatever_it_tested_and_nothing_is_checked_without_a_review(self):
        self.write(REVIEW_OK)
        fail = {"from": "qa", "to": "build", "summary": "s", "result": "fail", "acs": [{"ac": "a", "result": "fail"}], "repos": [{**REVIEWED[0], "head": "c" * 40}]}
        self.assertEqual(self.write(fail).returncode, 0)
        fresh = TestedHeads()
        fresh.setUp()
        self.assertEqual(fresh.write({**QA, "repos": [{**REVIEWED[0], "head": "c" * 40}]}).returncode, 0)  # no review handoff on that ticket

    def test_a_sha_written_short_still_matches_the_full_one(self):
        self.write(REVIEW_OK)
        self.assertEqual(self.write({**QA, "repos": [{**r, "head": r["head"][:9]} for r in REVIEWED]}).returncode, 0)


class WaitingRule(unittest.TestCase):
    """The orchestrator once ended its turn after posting a plan ("I'll wait") without running approval.py wait, so a reply on the issue did nothing."""

    def test_the_rule_is_where_the_orchestrator_reads_first_and_in_the_loop_doc(self):
        prompt = json.loads((PACK / "agents/kiro-commander.json").read_text())["prompt"]
        for want in ("Waiting rule", "approval.py wait", "same turn", "continue"):
            self.assertIn(want, prompt)
        run = (PACK / "references/run.md").read_text()
        self.assertEqual(run.count("Never end your turn while"), 2)  # the plan gate and the final gate
        self.assertIn("**in the same turn** run `python3 scripts/approval.py", run)

    def test_a_reply_on_the_issue_is_understood_whatever_the_orchestrator_did(self):
        plan = comment("<!-- kc-plan rev=1 -->\n# 🛑 APPROVAL NEEDED · Plan, revision 1")
        gated = "playbook: multi-tenant-component-create\ntenant: tenant1"
        self.assertEqual(B.mode_for({"spec": gated, "updates": [plan, comment("not approved: make the button simpler")]})["mode"], "revise")
        self.assertEqual(B.mode_for({"spec": gated, "updates": [plan, comment("approved")]})["mode"], "build")


class ConflictBuilds(unittest.TestCase):
    def test_a_conflict_only_build_does_not_count_toward_the_cap_and_cause_is_checked(self):
        b = {"from": "build", "to": "review", "summary": "s", "repos": [{"repo": "a/b", "role": "fe", "branch": "x", "worktree": "/w", "pr": 1}], "gates": []}
        handoff.validate({**b, "cause": "conflict"})
        with self.assertRaisesRegex(handoff.HandoffError, "cause"):
            handoff.validate({**b, "cause": "because"})
        real = handoff._board
        bodies = [handoff.render({**b, "v": 1, "item_id": "1", "at": "x"}), handoff.render({**b, "cause": "conflict", "v": 1, "item_id": "1", "at": "x"})]
        handoff._board = lambda cfg, args: json.dumps({"updates": [{"body": x} for x in bodies]})
        try:
            self.assertEqual(handoff.count([], "1", "build"), 1)
        finally:
            handoff._board = real


class E2ePr(unittest.TestCase):
    def test_the_spec_pr_is_recorded_and_shown_as_separate_from_the_reviewed_code(self):
        p = {**QA, "e2e_pr": {"repo": "acme/fe", "pr": 44, "branch": "e2e-box-9-dr"}}
        handoff.validate(p)
        text = handoff.render({**p, "v": 1, "item_id": "9"})
        self.assertIn("E2E spec (its own draft PR, not part of the reviewed code)", text)
        self.assertIn("[fe#44](https://github.com/acme/fe/pull/44)", text)

    def test_a_malformed_spec_pr_is_refused(self):
        for bad in ({"repo": "acme/fe", "pr": "44", "branch": "b"}, {"repo": "acme/fe", "branch": "b"}, "pr 44"):
            with self.subTest(bad):
                with self.assertRaises(handoff.HandoffError):
                    handoff.validate({**QA, "e2e_pr": bad})
        with self.assertRaisesRegex(handoff.HandoffError, "for a qa handoff"):
            handoff.validate({**REVIEW_OK, "e2e_pr": {"repo": "a/b", "pr": 1, "branch": "x"}})


if __name__ == "__main__":
    unittest.main()
