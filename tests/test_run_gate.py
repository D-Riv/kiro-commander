#!/usr/bin/env python3
"""Offline test of scripts/run_gate.py: the orchestrator's Stop hook keeps a run going when a person answered a gate, polls a
gate that is still waiting, nudges on leftover work, and never traps anyone in a loop.
    python3 tests/test_run_gate.py
"""
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
PACK = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PACK / "scripts"))
import handoff  # noqa: E402
import run_gate as G  # noqa: E402

GATED = "playbook: multi-tenant-component-create\ntenant: tenant1"
PLAN = {"body": "<!-- kc-plan rev=1 -->\n# 🛑 APPROVAL NEEDED", "created_at": "2026-01-01T00:00:01Z"}
QA_PASS = {"body": handoff.render({"v": 1, "item_id": "9", "from": "qa", "to": "human", "summary": "s", "result": "pass", "acs": [], "local_tests": "x",
                                   "repos": [], "at": "x"}), "created_at": "2026-01-01T00:00:05Z"}


def say(text, n=9):
    return {"body": text, "created_at": f"2026-01-01T00:00:{n:02d}Z"}


class Fake:
    """A board whose tickets can change between polls."""
    def __init__(self, tickets, cards):
        self.tickets, self.cards, self.polls = tickets, cards, 0

    def list_all(self):
        self.polls += 1
        return self.tickets

    def get_card(self, cfg, n):
        c = self.cards[n]
        return c(self.polls) if callable(c) else c


class Decide(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.st = {"since": time.time(), "last": "", "repeats": 0, "idle": 0}
        G.POLL_SECONDS, G.POLL_EVERY = 3, 1
        self.clock = [0.0]

    def decide(self, fake):
        def sleep(s):
            self.clock[0] += s
        return G.decide(self.root, self.st, fake.list_all, fake.get_card, sleep=sleep, clock=lambda: self.clock[0])

    def ticket(self, state, n="35"):
        return {"item_id": n, "config": "fe", "state": state}

    def test_an_approved_plan_nobody_acted_on_keeps_the_turn_going_with_what_to_dispatch(self):
        fake = Fake([self.ticket("In Progress")], {"35": {"spec": GATED, "updates": [PLAN, say("approved")]}})
        r = self.decide(fake)
        self.assertIn("#35 (fe): the person approved the plan (revision 1). Dispatch cmdr-build for #35 now", r)

    def test_a_rejected_plan_says_revise_with_the_reason(self):
        fake = Fake([self.ticket("In Progress")], {"35": {"spec": GATED, "updates": [PLAN, say("not approved: simpler button")]}})
        self.assertIn("replied `not approved: simpler button`", self.decide(fake))
        self.assertIn("says `revise`", self.decide(fake))

    def test_a_waiting_plan_is_polled_and_the_reply_that_arrives_is_acted_on(self):
        late = lambda polls: {"spec": GATED, "updates": [PLAN] + ([say("approved")] if polls >= 3 else [])}  # noqa: E731
        fake = Fake([self.ticket("In Progress")], {"35": late})
        r = self.decide(fake)
        self.assertIn("the person approved the plan", r)
        self.assertGreaterEqual(fake.polls, 3)

    def test_a_silent_gate_is_checked_for_three_rounds_then_the_run_is_parked(self):
        fake = Fake([self.ticket("In Progress")], {"35": {"spec": GATED, "updates": [PLAN]}})
        reasons = [self.decide(fake) for _ in range(4)]
        for i, r in enumerate(reasons[:3], 1):
            self.assertIn(f"round {i} of 3", r)
        self.assertIn("last round", reasons[2])
        self.assertIsNone(reasons[3])

    def test_the_final_gate_works_the_same_way(self):
        ok = Fake([self.ticket("Human Review")], {"35": {"spec": GATED, "updates": [QA_PASS, say("approved", 7)]}})
        r = self.decide(ok)
        self.assertIn("post the ready-to-merge note", r)
        self.assertIn("Never merge yourself", r)
        no = Fake([self.ticket("Human Review")], {"35": {"spec": GATED, "updates": [QA_PASS, say("not approved: wrong colour", 7)]}})
        self.assertIn("rebuild with that reason", self.decide(no))
        early = Fake([self.ticket("Human Review")], {"35": {"spec": GATED, "updates": [say("approved", 1), QA_PASS]}})
        self.assertIn("Still waiting", self.decide(early))  # an `approved` written before QA passed does not count

    def test_leftover_work_is_a_nudge_and_a_drained_board_ends_the_run(self):
        busy = Fake([self.ticket("QA", "40"), self.ticket("Blocked", "41")], {})
        self.assertIn("#40 (fe) is in QA", self.decide(busy))
        G.save(self.root, self.st)
        done = Fake([self.ticket("Done"), self.ticket("Blocked", "41")], {})
        self.assertIsNone(self.decide(done))
        self.assertFalse(G.state_file(self.root).exists())

    def test_the_same_nudge_three_times_in_a_row_lets_the_agent_stop(self):
        busy = Fake([self.ticket("QA", "40")], {})
        got = [self.decide(busy) for _ in range(4)]
        self.assertTrue(all(got[:3]))
        self.assertIsNone(got[3])

    def test_a_built_ticket_back_in_progress_is_work_not_a_gate(self):
        built = {"body": handoff.render({"v": 1, "item_id": "35", "from": "build", "to": "review", "summary": "s", "repos": [], "gates": [], "at": "x"}),
                 "created_at": "2026-01-01T00:00:03Z"}
        fake = Fake([self.ticket("In Progress")], {"35": {"spec": GATED, "updates": [PLAN, say("approved", 2), built, say("not approved: footer", 4)]}})
        self.assertIn("#35 (fe) is In Progress", self.decide(fake))


class Hook(unittest.TestCase):
    """The real hook entry point: inactive unless a run was begun, never fails the turn."""
    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.ws = Path(tempfile.mkdtemp())
        os.environ["KIRO_COMMANDER_HOME"] = str(self.home)
        import importlib
        import config_paths
        importlib.reload(config_paths)
        G.reg = config_paths
        b = config_paths.bindings_path(self.ws)
        b.parent.mkdir(parents=True, exist_ok=True)
        b.write_text(json.dumps({"workspace_root": str(self.ws), "configs": ["fe"], "default": "fe"}))

    def tearDown(self):
        os.environ.pop("KIRO_COMMANDER_HOME", None)

    def run_hook(self):
        out = io.StringIO()
        with redirect_stdout(out):
            code = G.stop_hook(self.ws)
        return code, out.getvalue()

    def test_no_active_run_means_the_hook_does_nothing(self):
        real = G.decide
        G.decide = lambda *a, **k: "dispatch #35"  # even with work on the board, a `status` or `review` session is left alone
        try:
            self.assertEqual(self.run_hook(), (0, ""))
        finally:
            G.decide = real

    def test_an_active_run_blocks_with_the_reason_kiro_reads(self):
        G.begin(self.ws)
        real = G.decide
        G.decide = lambda *a, **k: "dispatch #35"
        try:
            code, out = self.run_hook()
        finally:
            G.decide = real
        self.assertEqual((code, json.loads(out)), (0, {"decision": "block", "reason": "dispatch #35"}))

    def test_an_error_lets_the_turn_end_instead_of_looping(self):
        G.begin(self.ws)
        real = G.board
        G.board = lambda *a: (_ for _ in ()).throw(RuntimeError("gh down"))
        err = io.StringIO()
        try:
            with redirect_stderr(err):
                self.assertEqual(self.run_hook(), (0, ""))
        finally:
            G.board = real
        self.assertIn("gh down", err.getvalue())

    def test_an_old_marker_is_ignored_and_end_clears_it(self):
        G.begin(self.ws)
        st = json.loads(G.state_file(self.ws).read_text()); st["since"] -= 13 * 3600
        G.state_file(self.ws).write_text(json.dumps(st))
        self.assertIsNone(G.load(self.ws))
        G.begin(self.ws)
        self.assertTrue(G.end(self.ws))
        self.assertFalse(G.end(self.ws))

    def test_the_cli_reads_kiros_stop_event_and_never_fails(self):
        env = dict(os.environ, KIRO_COMMANDER_HOME=str(self.home))
        r = subprocess.run([sys.executable, str(PACK / "scripts/run_gate.py"), "stop-hook"], input=json.dumps({"hook_event_name": "Stop", "cwd": str(self.ws)}),
                           capture_output=True, text=True, env=env)
        self.assertEqual((r.returncode, r.stdout), (0, ""))
        r = subprocess.run([sys.executable, str(PACK / "scripts/run_gate.py"), "stop-hook"], input="not json", capture_output=True, text=True, env=env, cwd=str(self.ws))
        self.assertEqual(r.returncode, 0)


class Wiring(unittest.TestCase):
    def test_the_orchestrator_has_the_stop_hook_and_preflight_begins_the_run(self):
        hooks = json.loads((PACK / "agents/kiro-commander.json").read_text())["hooks"]
        (stop,) = hooks["stop"]
        self.assertIn("run_gate.py\" stop-hook", stop["command"])
        self.assertGreater(stop["timeout_ms"], 540_000)  # longer than the default poll window, so Kiro never kills a poll
        self.assertIn("run_gate.begin(root)", (PACK / "scripts/preflight.py").read_text())
        self.assertIn("run_gate.py end", (PACK / "references/run.md").read_text())


if __name__ == "__main__":
    unittest.main()
