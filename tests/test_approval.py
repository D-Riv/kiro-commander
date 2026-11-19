#!/usr/bin/env python3
"""Offline test of scripts/approval.py: verdict parsing and the polling wait.
    python3 tests/test_approval.py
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
import approval  # noqa: E402
import handoff  # noqa: E402

PLAN = "<!-- kc-plan rev=1 -->\n# Plan\nReply `approved` to proceed, or `not approved: <reason>`."
OLD_PLAN = "APPROVAL NEEDED — reply 'approved' to proceed.\nPLAN ..."


def u(*bodies):
    return [{"body": b} for b in bodies]


class Decide(unittest.TestCase):
    def test_cases(self):
        cases = [
            ("no plan, no reply", u(), "pending"),
            ("plan only: its own 'reply approved' text is not a verdict", u(PLAN), "pending"),
            ("old-style plan only", u(OLD_PLAN), "pending"),
            ("approved", u(PLAN, "approved"), "approved"),
            ("approved with punctuation/markdown", u(PLAN, "**Approved.**"), "approved"),
            ("quoted reply", u(PLAN, "> some text\napproved"), "approved"),
            ("old-style plan approved", u(OLD_PLAN, "approved"), "approved"),
            ("chatty comment is not approval", u(PLAN, "I have not approved this yet, looks like approved soon"), "pending"),
            ("approved-ish prose is not approval (must be the whole line)", u(PLAN, "approved but please check the schema"), "pending"),
            ("not approved", u(PLAN, "not approved: use required:true on title"), "rejected"),
            ("changes form", u(PLAN, "Changes - add a hero variant"), "rejected"),
            ("rejection then revised plan: pending again", u(PLAN, "not approved: x", "<!-- kc-plan rev=2 -->\nplan"), "pending"),
            ("rejection, revised plan, approved", u(PLAN, "not approved: x", "<!-- kc-plan rev=2 -->", "approved"), "approved"),
            ("approval for an old plan does not carry over", u(PLAN, "approved", "<!-- kc-plan rev=2 -->"), "pending"),
            ("newest verdict wins", u(PLAN, "approved", "not approved: wait"), "rejected"),
        ]
        for name, updates, want in cases:
            with self.subTest(name):
                self.assertEqual(approval.decide(updates)["state"], want)

    def test_reason_and_revision(self):
        v = approval.decide(u(PLAN, "not approved: title must be required\nand drop the arrow"))
        self.assertEqual(v["revision"], 1)
        self.assertEqual(v["reason"], "title must be required\nand drop the arrow")
        self.assertEqual(approval.decide(u(PLAN, "not approved"))["reason"], "(no reason given)")

    def test_revision_cap(self):
        ups = u(PLAN, "not approved: a", PLAN, "not approved: b", PLAN, "not approved: c")
        v = approval.decide(ups)
        self.assertEqual(v["revision"], 3)
        self.assertIn("revision cap", v["reason"])
        self.assertNotIn("revision cap", approval.decide(u(PLAN, "not approved: a"))["reason"])


def final_gate():
    """The QA pass addressed to the person: the moment the ticket starts waiting for them."""
    p = {"v": 1, "item_id": "1", "from": "qa", "to": "human", "summary": "all pass", "result": "pass",
         "acs": [{"ac": "a", "result": "pass"}], "local_tests": "npm test", "repos": [{"repo": "a/b", "pr": 1, "head": "x", "role": "fe", "branch": "b", "worktree": "/w"}]}
    return handoff.render(p)


def review_ok():
    return handoff.render({"v": 1, "item_id": "1", "from": "review", "to": "qa", "summary": "clean", "result": "approved",
                           "score": 5, "repos": [{"repo": "a/b", "pr": 1, "head": "x"}]})


def bounce():
    return handoff.render({"v": 1, "item_id": "1", "from": "review", "to": "build", "summary": "fix", "result": "bounced",
                           "score": 3, "findings": [{"severity": "must", "file": "a:1", "issue": "x"}]})


class FinalGate(unittest.TestCase):
    """The human's last word after a 5/5 review."""
    def test_cases(self):
        cases = [
            ("handoff text must not approve itself", u(final_gate()), "pending"),
            ("approved", u(final_gate(), "approved"), "approved"),
            ("not approved with a reason", u(final_gate(), "not approved: hero text is wrong"), "rejected"),
            ("a plan-stage approval does not count", u(PLAN, "approved", final_gate()), "pending"),
            ("a bounce is not the gate", u(bounce(), "approved"), "pending"),
            ("code review at 5/5 is not the gate: QA hasn't run yet", u(review_ok(), "approved"), "pending"),
            ("rework, a new QA pass, old approval does not carry over", u(final_gate(), "approved", bounce(), review_ok(), final_gate()), "pending"),
            ("rejection, rework, a new QA pass, then approval", u(final_gate(), "not approved: x", bounce(), review_ok(), final_gate(), "approved"), "approved"),
        ]
        for name, updates, want in cases:
            with self.subTest(name):
                self.assertEqual(approval.decide(updates, "final")["state"], want)

    def test_reason_and_no_plan_cap(self):
        v = approval.decide(u(final_gate(), "not approved: use a darker blue"), "final")
        self.assertEqual(v["reason"], "use a darker blue")
        ups = u(final_gate(), "not approved: a", final_gate(), "not approved: b", final_gate(), "not approved: c")
        self.assertNotIn("revision cap", approval.decide(ups, "final")["reason"])

    def test_plan_gate_is_unaffected_by_review_handoffs(self):
        self.assertEqual(approval.decide(u(PLAN, final_gate(), "approved"))["state"], "approved")


class Wait(unittest.TestCase):
    def run_wait(self, script, timeout=100, interval=20):
        calls, now = [], [0.0]
        def fetch(cfg, item_id):
            calls.append(now[0])
            return script[min(len(calls) - 1, len(script) - 1)]
        def sleep(s): now[0] += s
        v = approval.wait([], "1", timeout, interval, fetch_fn=fetch, sleep=sleep, clock=lambda: now[0])
        return v, calls

    def test_resumes_as_soon_as_approved(self):
        v, calls = self.run_wait([u(PLAN), u(PLAN), u(PLAN, "approved")])
        self.assertEqual(v["state"], "approved")
        self.assertEqual(calls, [0.0, 20.0, 40.0])

    def test_returns_rejection(self):
        self.assertEqual(self.run_wait([u(PLAN), u(PLAN, "not approved: no")])[0]["state"], "rejected")

    def test_times_out_pending(self):
        v, calls = self.run_wait([u(PLAN)], timeout=50, interval=20)
        self.assertEqual(v["state"], "pending")
        self.assertEqual(calls[-1], 50.0)  # last sleep is clipped to the deadline


class CliFinal(unittest.TestCase):
    def test_gate_flag_through_board_py(self):
        t = tempfile.mkdtemp()
        b = Path(t, "bin"); b.mkdir()
        (b / "gh").write_text('#!/usr/bin/env python3\nimport json,os\n'
                              'print(json.dumps({"number":1,"title":"t","body":"","labels":[],"url":"u","comments":json.loads(os.environ["KC_C"])}))\n')
        (b / "gh").chmod(0o755)
        cfg = Path(t, "c.json"); cfg.write_text(json.dumps({"provider": "github", "repo": "a/b", "labels": {}}))
        def run(*bodies, gate="final"):
            env = dict(os.environ, PATH=f"{b}:{os.environ['PATH']}",
                       KC_C=json.dumps([{"body": x, "createdAt": f"2026-01-01T00:00:0{i}Z"} for i, x in enumerate(bodies)]))
            return subprocess.run([sys.executable, str(PACK / "scripts/approval.py"), "--config", str(cfg), "wait", "1",
                                   "--gate", gate, "--timeout", "0"], capture_output=True, text=True, env=env)
        for bodies, code in (((final_gate(), "approved"), 0), ((final_gate(), "not approved: r"), 4), ((final_gate(),), 5)):
            r = run(*bodies)
            self.assertEqual(r.returncode, code, r.stdout + r.stderr)
        self.assertEqual(run(PLAN, "approved", gate="plan").returncode, 0)


class Cli(unittest.TestCase):
    def test_exit_codes_through_board_py(self):
        t = tempfile.mkdtemp()
        b = Path(t, "bin"); b.mkdir()
        (b / "gh").write_text('#!/usr/bin/env python3\nimport json,os,sys\n'
                              'print(json.dumps({"number":1,"title":"t","body":"","labels":[],"url":"u","comments":json.loads(os.environ["KC_C"])}))\n')
        (b / "gh").chmod(0o755)
        cfg = Path(t, "c.json"); cfg.write_text(json.dumps({"provider": "github", "repo": "a/b", "labels": {}}))
        def run(comments):
            env = dict(os.environ, PATH=f"{b}:{os.environ['PATH']}", KC_C=json.dumps(comments))
            return subprocess.run([sys.executable, str(PACK / "scripts/approval.py"), "--config", str(cfg), "wait", "1",
                                   "--timeout", "0"], capture_output=True, text=True, env=env)
        mk = lambda *bs: [{"body": x, "createdAt": f"2026-01-01T00:00:0{i}Z"} for i, x in enumerate(bs)]
        for comments, code, state in ((mk(PLAN, "approved"), 0, "approved"), (mk(PLAN, "not approved: r"), 4, "rejected"), (mk(PLAN), 5, "pending")):
            r = run(comments)
            self.assertEqual((r.returncode, json.loads(r.stdout)["state"]), (code, state), r.stderr)


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]], verbosity=1)
