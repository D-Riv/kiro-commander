#!/usr/bin/env python3
"""Offline test of scripts/dashboard.py: stage logic, rendering, events, and the real CLI
through board.py with a fake `gh`. No network; the registry is a throwaway dir.
    python3 tests/test_dashboard.py
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

PACK = Path(__file__).resolve().parent.parent
TMP = tempfile.mkdtemp()
os.environ["KIRO_COMMANDER_HOME"] = TMP  # before the import: config_paths reads it at import time
sys.path.insert(0, str(PACK / "scripts"))
import dashboard  # noqa: E402

SECRET = "ghp_SECRETTOKEN1234567890"


def hand(frm, to, result=None, at="2026-01-01T00:00:01+00:00", **kw):
    return {"v": 1, "from": frm, "to": to, "at": at, "summary": f"{frm} done", "result": result, **kw}


def fake_gh(issues, comments):
    return f'''#!/usr/bin/env python3
import json, sys
a = sys.argv[1:]
if a[:2] == ["issue", "list"]:
    print(json.dumps({json.dumps(issues)})); sys.exit(0)
if a[:2] == ["issue", "view"]:
    print(json.dumps({{"number": int(a[2]), "title": "t", "body": "", "labels": [], "url": "u",
                       "comments": {json.dumps(comments)}}})); sys.exit(0)
sys.exit("fake gh: unhandled " + " ".join(a))
'''


class Stages(unittest.TestCase):
    def test_progression_follows_the_board_state(self):
        b = hand("build", "review", at="01")
        rv = hand("review", "security", "approved", at="02", score=5)
        sec = hand("security", "qa", "approved", at="02b")
        qa = hand("qa", "human", "pass", at="03")
        cases = [
            ("Backlog", {}, ("pending",) * 5),
            ("In Progress", {}, ("active",) + ("pending",) * 4),
            ("In Review", {"build": b}, ("done", "active", "pending", "pending", "pending")),
            ("Security", {"build": b, "review": rv}, ("done", "done", "active", "pending", "pending")),
            ("QA", {"build": b, "review": rv, "security": sec}, ("done", "done", "done", "active", "pending")),
            ("Human Review", {"build": b, "review": rv, "security": sec, "qa": qa}, ("done", "done", "done", "done", "active")),
            ("Done", {}, ("done",) * 5),
            # a rebuild after a review bounce, a security bounce or a QA failure is back in Build, whatever the old handoffs say
            ("In Progress", {"build": b, "review": hand("review", "build", "bounced", at="04", score=3)}, ("active",) + ("pending",) * 4),
            ("In Progress", {"build": b, "review": rv, "security": hand("security", "build", "bounced", at="05")}, ("active",) + ("pending",) * 4),
            ("In Progress", {"build": b, "review": rv, "security": sec, "qa": hand("qa", "build", "fail", at="05")}, ("active",) + ("pending",) * 4),
            # Blocked stops at the step after the newest handoff's author
            ("Blocked", {}, ("blocked",) + ("pending",) * 4),
            ("Blocked", {"build": b}, ("done", "blocked", "pending", "pending", "pending")),
            ("Blocked", {"build": b, "review": rv}, ("done", "done", "blocked", "pending", "pending")),
            ("Blocked", {"build": b, "review": rv, "security": sec}, ("done", "done", "done", "blocked", "pending")),
            ("Blocked", {"build": b, "review": rv, "security": sec, "qa": hand("qa", "build", "fail", at="06")}, ("done", "done", "done", "done", "blocked")),
        ]
        for state, hs, want in cases:
            with self.subTest(state=state, lanes=sorted(hs)):
                got = dashboard.stages(state, hs)
                self.assertEqual(tuple(got[l] for l in dashboard.STEPS), want)

    def test_columns_and_steps_put_code_review_then_security_before_qa(self):
        self.assertEqual(dashboard.STEPS, ("build", "review", "security", "qa", "you"))
        names = [c[0] for c in dashboard.COLUMNS]
        self.assertLess(names.index("In Review"), names.index("Security"))
        self.assertLess(names.index("Security"), names.index("QA"))
        self.assertLess(names.index("QA"), names.index("Human Review"))


class Events(unittest.TestCase):
    def test_working_follows_last_event(self):
        ev = [{"card": "7", "lane": "build", "event": "start", "t": "x"}]
        self.assertEqual(dashboard.working_lane(ev, "7")["lane"], "build")
        self.assertIsNone(dashboard.working_lane(ev, "8"))
        ev.append({"card": "7", "lane": "build", "event": "finish", "t": "y"})
        self.assertIsNone(dashboard.working_lane(ev, "7"))

    def test_event_cli_appends_and_ignores_garbage(self):
        run = dashboard.run_dir()
        dashboard.add_event("start", "5", "qa", "x" * 500)
        with open(run / "events.jsonl", "a") as f:
            f.write("not json\n" + json.dumps({"lane": "evil", "event": "start"}) + "\n")
        got = [e for e in dashboard.read_events() if e["card"] == "5"]
        self.assertEqual(len(got), 1)
        self.assertEqual(len(got[0]["summary"]), 200)
        self.assertTrue(all(e["lane"] in dashboard.LANES for e in dashboard.read_events()))


class Dedupe(unittest.TestCase):
    def test_same_finish_twice_is_one_event(self):
        for _ in range(2):
            dashboard.add_event("finish", "77", "review", "human-gated")
        dashboard.add_event("start", "77", "review", "again")
        got = [e["event"] for e in dashboard.read_events() if e["card"] == "77"]
        self.assertEqual(got, ["finish", "start"])


class Render(unittest.TestCase):
    def data(self):
        cards = [{"item_id": "1", "name": "<script>alert(1)</script> Backlog one", "state": "Backlog", "url": "https://x/1"},
                 {"item_id": "2", "name": "Building", "state": "In Progress", "url": "javascript:alert(1)"},
                 {"item_id": "3", "name": "Blocked one", "state": "Blocked", "url": "https://x/3"},
                 {"item_id": "4", "name": "Merged one", "state": "Done", "url": "https://x/4"}]
        work = {"card": "2", "lane": "build", "event": "start", "t": "2026-01-01T00:00:00+00:00", "summary": "wiring <b>BFF</b>"}
        build = hand("build", "qa", repos=[{"repo": "acme/fe", "pr": 31}, {"repo": "bad repo/x", "pr": 1}])
        return {"cards": cards, "events": [work],
                "details": {"2": {"hs": {"build": build}, "stack_up": True, "work": work},
                            "3": {"hs": {}, "stack_up": False, "work": None}}}

    def test_page_content(self):
        out = dashboard.render_html(self.data())
        for want in ("Backlog · 1", "In Progress · 1", "Blocked · 1", "Done · 1", "cmdr-build working",
                     "https://github.com/acme/fe/pull/31", "stack up", 'http-equiv="refresh"', "step blocked"):
            self.assertIn(want, out)
        self.assertNotIn("bad repo", out)
        self.assertIn('class="step active working"', out)

    def test_waiting_for_approval_is_shown(self):
        d = self.data()
        d["details"]["3"]["approval"] = {"state": "pending", "revision": 2, "reason": ""}
        out = dashboard.render_html(d)
        self.assertIn("plan revision 2 needs your reply", out)
        d["details"]["3"]["approval"] = {"state": "rejected", "revision": 1, "reason": "x"}
        self.assertIn("revising the plan", dashboard.render_html(d))

    def test_human_review_ticket_asks_for_the_final_approval_and_shows_the_score(self):
        rv = hand("review", "qa", "approved", at="09", score=5)
        data = {"cards": [{"item_id": "7", "name": "Ready", "state": "Human Review", "url": "https://x/7"}], "events": [],
                "details": {"7": {"hs": {"review": rv, "qa": hand("qa", "human", "pass", at="10")}, "stack_up": False, "work": None, "approval": None}}}
        out = dashboard.render_html(data)
        self.assertIn("Human Review · 1", out)
        self.assertIn("ready for your final review", out)
        self.assertIn("review 5/5", out)
        self.assertIn('class="step active">You', out)

    def test_untrusted_text_is_escaped_and_links_are_https_only(self):
        out = dashboard.render_html(self.data())
        self.assertNotIn("<script>", out)
        self.assertNotIn("<b>BFF", out)
        self.assertNotIn("javascript:", out)

    def test_final_snapshot_stops_refreshing(self):
        out = dashboard.render_html(self.data(), live=False)
        self.assertNotIn("http-equiv", out)
        self.assertIn("run ended", out)


class Cli(unittest.TestCase):
    def test_render_end_to_end_with_fake_gh(self):
        t = tempfile.mkdtemp()
        bin_ = Path(t, "bin"); bin_.mkdir()
        issues = [{"number": 9, "title": "Add FeatureCards", "body": "", "url": "https://github.com/acme/board/issues/9",
                   "labels": [{"name": "status:qa"}]},
                  {"number": 11, "title": "Queued", "body": "", "url": "u", "labels": [{"name": "status:backlog"}]},
                  {"number": 10, "title": "Not ours", "body": "", "url": "u", "labels": [{"name": "bug"}]}]
        body = "🤝 **kc-handoff**\n\n```json\n" + json.dumps(hand("build", "qa", repos=[{"repo": "acme/fe", "pr": 31}])) + "\n```"
        comments = [{"body": body, "createdAt": "2026-01-01T00:00:01Z"}, {"body": f"token {SECRET}", "createdAt": "2026-01-01T00:00:02Z"}]
        (bin_ / "gh").write_text(fake_gh(issues, comments)); (bin_ / "gh").chmod(0o755)
        cfg = Path(t, "cfg.json"); cfg.write_text(json.dumps({"provider": "github", "repo": "acme/board", "labels": {}}))
        out = Path(t, "index.html")
        env = dict(os.environ, PATH=f"{bin_}:{os.environ['PATH']}", GH_TOKEN=SECRET)
        r = subprocess.run([sys.executable, str(PACK / "scripts/dashboard.py"), "--config", str(cfg), "render", "--out", str(out)],
                           capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        page = out.read_text()
        self.assertIn("#9 Add FeatureCards", page)
        self.assertNotIn("Not ours", page)
        self.assertIn('class="card small">#11 Queued', page)  # queued tickets are not fetched or stepped
        self.assertIn("acme/fe".split("/")[1] + "#31", page)
        self.assertIn('class="step done">Build', page)
        self.assertIn('class="step active">QA', page)
        self.assertNotIn(SECRET, page)  # ticket comments and env never reach the page

    def test_start_then_stop_leaves_a_final_page(self):
        home = tempfile.mkdtemp()
        t = tempfile.mkdtemp(); bin_ = Path(t, "bin"); bin_.mkdir()
        (bin_ / "gh").write_text(fake_gh([], [])); (bin_ / "gh").chmod(0o755)
        cfg = Path(t, "cfg.json"); cfg.write_text(json.dumps({"provider": "github", "repo": "a/b", "labels": {}}))
        env = dict(os.environ, PATH=f"{bin_}:{os.environ['PATH']}", KIRO_COMMANDER_HOME=home)
        base = [sys.executable, str(PACK / "scripts/dashboard.py"), "--config", str(cfg)]
        r = subprocess.run(base + ["start", "--no-open"], capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        page = Path(home, "dashboard/index.html")
        self.assertIn('http-equiv="refresh"', page.read_text())
        pid = int(Path(home, "dashboard/watch.pid").read_text())
        subprocess.run(base + ["stop"], env=env, check=True)
        for _ in range(60):
            if not dashboard.pid_alive(pid):
                break
            time.sleep(0.2)
        self.assertFalse(dashboard.pid_alive(pid), "updater still running after stop")
        self.assertIn("run ended", page.read_text())


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]], verbosity=1)
