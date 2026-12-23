#!/usr/bin/env python3
"""Offline test of scripts/pr_watch.py (`kc watch`): a posted review puts the PR on the list, a push is announced once, a
merged PR is dropped, and nothing here can post or run an agent. A fake `gh`; no network.
    python3 tests/test_pr_watch.py
"""
import contextlib
import io
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
PACK = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PACK / "scripts"))
sys.path.insert(0, str(PACK / "tests"))
import pr_watch as W  # noqa: E402
import test_pr_review as T  # noqa: E402  (its fake gh and PR fixtures)

URL, HEAD1, HEAD2 = T.URL, T.HEAD1, T.HEAD2


class Poll(unittest.TestCase):
    """The decision, with GitHub stubbed out."""
    E = {"repo": "acme/web", "number": 7, "head": HEAD1, "round": 1, "notified": ""}

    def poll(self, head=HEAD1, state="OPEN", entry=None, fail=False):
        def live(repo, n):
            if fail:
                raise W.pr_heads.HeadsError("gh down")
            return {"headRefOid": head, "state": state}
        return W.poll([entry or self.E], live, lambda r, a, b: {"new_commits": ["fix escaping"], "changed_files": 2})

    def test_nothing_moved_is_quiet(self):
        ev, keep = self.poll()
        self.assertEqual((ev, keep), ([], [self.E]))

    def test_a_push_is_announced_once_with_what_arrived(self):
        ev, keep = self.poll(HEAD2)
        self.assertEqual([(e["kind"], e["new_commits"], e["round"]) for e in ev], [("moved", ["fix escaping"], 1)])
        self.assertEqual(keep[0]["notified"], HEAD2)
        again, _ = self.poll(HEAD2, entry=keep[0])
        self.assertEqual(again, [])  # same new head: not announced every poll
        newer, _ = self.poll("d" * 40, entry=keep[0])
        self.assertEqual(len(newer), 1)  # a further push is a new announcement

    def test_a_merged_or_closed_pr_is_reported_once_and_dropped(self):
        for state in ("MERGED", "CLOSED"):
            with self.subTest(state):
                ev, keep = self.poll(state=state)
                self.assertEqual(([e["kind"] for e in ev], keep), (["closed"], []))
                self.assertIn(state.lower(), W.describe(ev[0])[0])

    def test_a_github_error_is_reported_but_the_pr_stays_on_the_list(self):
        ev, keep = self.poll(fail=True)
        self.assertEqual(([e["kind"] for e in ev], keep), (["error"], [self.E]))

    def test_the_message_says_how_to_start_the_re_review(self):
        title, msg = W.describe(self.poll(HEAD2)[0][0])
        self.assertIn("acme/web#7 has new commits since review round 1", title)
        self.assertIn("kc review https://github.com/acme/web/pull/7", msg)


class Notification(unittest.TestCase):
    def test_commit_titles_cannot_break_out_of_the_applescript_string(self):
        q = W.applescript_quote('fix "x" \\ then\n do shell script "rm -rf ~"')
        self.assertNotIn("\n", q)
        self.assertEqual(q.count('\\"'), q.count('"'))  # every quote is escaped
        self.assertTrue(len(W.applescript_quote("a" * 999)) <= 200)

    def test_notify_does_nothing_off_macos(self):
        calls = []
        real, W.subprocess.run = W.subprocess.run, lambda *a, **k: calls.append(a)
        plat, W.sys.platform = W.sys.platform, "linux"
        try:
            W.notify("t", "m")
        finally:
            W.subprocess.run, W.sys.platform = real, plat
        self.assertEqual(calls, [])


class Watching(T.Base):
    """With the fake gh from the review tests: post a review, then the author pushes."""

    def watch(self, *a):
        return subprocess.run([sys.executable, str(PACK / "scripts/pr_watch.py"), "--no-notify", *a], capture_output=True, text=True, env=self.env)

    def entries(self):
        p = Path(self.t, "work", "watch.json")
        return json.loads(p.read_text()) if p.exists() else []

    def test_posting_a_review_starts_watching_the_pr_with_the_commit_that_was_reviewed(self):
        self.post(T.R1)
        self.assertEqual([(e["repo"], e["number"], e["head"], e["round"]) for e in self.entries()], [("acme/web", 7, HEAD1, 1)])

    def test_the_pipeline_publish_and_a_mere_preview_do_not_add_a_watch(self):
        self.preview(T.R1)
        self.assertEqual(self.entries(), [])
        self.assertEqual(self.cli("publish", URL, "--file", "-", stdin=json.dumps(T.R1)).returncode, 0)
        self.assertEqual(self.entries(), [])

    def test_a_push_is_announced_by_kc_watch_once_and_the_second_round_resets_it(self):
        self.post(T.R1)
        quiet = self.watch("--once")
        self.assertIn("nothing new: acme/web#7", quiet.stdout)
        self.set(pr=T.pr_json(HEAD2), compare={"commits": [{"sha": "x", "commit": {"message": "fix escaping\n\nbody"}}], "files": [{"filename": "a"}]})
        first = self.watch("--once")
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertIn("acme/web#7 has new commits since review round 1", first.stdout)
        self.assertIn("fix escaping", first.stdout)
        self.assertIn("nothing new", self.watch("--once").stdout)  # not announced twice
        self.post(T.Rereview.R2)  # the re-review is posted for the new head
        (entry,) = self.entries()
        self.assertEqual((entry["head"], entry["round"], entry["notified"]), (HEAD2, 2, ""))

    def test_a_merged_pr_is_reported_and_dropped(self):
        self.post(T.R1)
        self.set(pr=T.pr_json(state="MERGED"))
        out = self.watch("--once")
        self.assertIn("was merged", out.stdout)
        self.assertEqual(self.entries(), [])
        self.assertIn("nothing to watch yet", self.watch("--once").stdout)

    def test_watching_a_pr_by_url_uses_my_last_review_or_the_current_commit(self):
        out = self.watch(URL, "--once")
        self.assertIn("watching acme/web#7 (from its current commit)", out.stdout)
        self.assertEqual((self.entries()[0]["head"], self.entries()[0]["round"]), (HEAD1, 0))
        self.assertEqual(self.watch("remove", URL).stdout.strip(), "removed")
        self.assertEqual(self.entries(), [])

    def test_a_pr_i_already_reviewed_is_watched_from_my_last_review_not_from_now(self):
        self.post(T.R1)
        Path(self.t, "work", "watch.json").unlink()
        self.set(pr=T.pr_json(HEAD2), compare={"commits": [], "files": []})
        out = self.watch(URL, "--once")
        self.assertIn("(you reviewed it, round 1)", out.stdout)
        self.assertIn("has new commits since review round 1", out.stdout)

    def test_a_bad_url_is_refused_and_a_closed_pr_is_not_added(self):
        bad = self.watch("https://example.com/x", "--once")
        self.assertNotEqual(bad.returncode, 0)
        self.set(pr=T.pr_json(state="MERGED"))
        self.assertIn("is merged, not adding it", self.watch(URL, "--once").stdout)
        self.assertEqual(self.entries(), [])

    def test_the_check_interval_has_a_floor(self):
        self.post(T.R1)
        W.pr_review.HOME = Path(self.t, "work")  # this test runs the watcher in-process
        slept = []

        real = W.time.sleep

        def stop(n):
            if n < 1:  # time.sleep is shared: subprocess polls with tiny sleeps while it waits for gh
                return real(n)
            slept.append(n)
            raise KeyboardInterrupt
        W.time.sleep = stop
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                W.main(["--no-notify", "--interval", "1"])
        finally:
            W.time.sleep = real
        self.assertEqual(slept, [W.MIN_INTERVAL])


class KcDispatch(unittest.TestCase):
    def test_kc_watch_runs_the_watcher_script_and_never_starts_the_agent(self):
        import tempfile
        t = Path(tempfile.mkdtemp())
        (t / "fakepack/scripts").mkdir(parents=True)
        (t / "fakepack/scripts/pr_watch.py").write_text('import sys; print("WATCHER", *sys.argv[1:])')
        (t / "bin").mkdir()
        (t / "bin/kiro-cli").write_text('#!/bin/sh\necho AGENT-STARTED\n'); (t / "bin/kiro-cli").chmod(0o755)
        r = subprocess.run(["bash", str(PACK / "scripts/kc.sh"), "watch", "--once"], capture_output=True, text=True,
                           env=dict(os.environ, KC_PACK=str(t / "fakepack"), PATH=f"{t / 'bin'}:{os.environ['PATH']}"))
        self.assertEqual(r.stdout.strip(), "WATCHER --once")


if __name__ == "__main__":
    unittest.main()
