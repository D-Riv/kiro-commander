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
