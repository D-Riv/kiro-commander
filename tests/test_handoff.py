#!/usr/bin/env python3
"""Offline test of scripts/handoff.py, end to end through the real board.py and the
GitHub provider. A fake `gh` stores issue comments in a JSON file; no network.
    python3 tests/test_handoff.py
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
import handoff  # noqa: E402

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
sys.exit("fake gh: unhandled " + " ".join(a))
'''

BUILD = {"from": "build", "to": "review", "summary": "built FeatureCards (strapi, bff, tenant1 fe)", "tenant": "tenant1",
         "repos": [{"repo": "acme/fe", "role": "frontend", "branch": "feature-x-12-dr",
                    "worktree": "/tmp/wt/fe", "pr": 31, "head": "abc123"}],
         "gates": [{"cmd": "npx tsc --noEmit", "result": "pass"}], "unverified": ["live round trip"]}
QA_PASS = {"from": "qa", "to": "human", "summary": "3/3 ACs pass", "result": "pass",
           "acs": [{"ac": "renders", "result": "pass", "evidence": ["https://github.com/acme/fe/raw/abc/12/abc1234/01-x-desktop.png"]}],
           "local_tests": "npm run test:e2e", "repos": BUILD["repos"]}


class Handoff(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp()
        b = Path(self.t, "bin"); b.mkdir()
        (b / "gh").write_text(FAKE_GH); (b / "gh").chmod(0o755)
        cfg = Path(self.t, "cfg.json")
        cfg.write_text(json.dumps({"provider": "github", "repo": "acme/board", "labels": {}}))
        self.cfg = ["--config", str(cfg)]
        self.env = dict(os.environ, PATH=f"{b}:{os.environ['PATH']}", KC_T=self.t)

    def run_cli(self, *args, stdin=None):
        return subprocess.run([sys.executable, str(PACK / "scripts/handoff.py"), *self.cfg, *args],
                              input=stdin, capture_output=True, text=True, env=self.env)

    def comments(self):
        p = Path(self.t, "comments.json")
        return json.loads(p.read_text()) if p.exists() else []

    def test_write_then_read_round_trip(self):
        r = self.run_cli("write", "12", "--file", "-", stdin=json.dumps(BUILD))
        self.assertEqual(r.returncode, 0, r.stderr)
        body = self.comments()[0]["body"]
        self.assertIn("kc-handoff", body)
        self.assertIn("## 🔨 Build → Review", body)
        self.assertIn("[fe#31](https://github.com/acme/fe/pull/31)", body)  # readable table, linked PR
        self.assertIn("<details>", body)  # the JSON is folded away from the reader
        r = self.run_cli("read", "12", "--from", "build")
        self.assertEqual(r.returncode, 0, r.stderr)
        got = json.loads(r.stdout)
        self.assertEqual(got["repos"][0]["worktree"], "/tmp/wt/fe")
        self.assertEqual((got["v"], got["item_id"]), (1, "12"))
        self.assertIn("at", got)

    def test_missing_field_refused_and_nothing_posted(self):
        bad = json.loads(json.dumps(BUILD)); del bad["repos"][0]["worktree"]
        r = self.run_cli("write", "12", "--json", json.dumps(bad))
        self.assertEqual(r.returncode, 2)
        self.assertIn("repos[0] is missing: worktree", r.stderr)
        self.assertEqual(self.comments(), [])

    def test_lane_specific_rules(self):
        cases = [
            ({**QA_PASS, "local_tests": ""}, "qa pass handoff is missing: local_tests"),
            ({**QA_PASS, "result": "ok"}, "qa result must be one of"),
            ({"from": "review", "to": "build", "summary": "s", "result": "bounced"}, "missing: findings"),
            ({**BUILD, "gates": None}, "gates"),
            ({**BUILD, "to": "elsewhere"}, "to must be one of"),
        ]
        for payload, msg in cases:
            r = self.run_cli("write", "12", "--json", json.dumps(payload))
            self.assertEqual(r.returncode, 2, payload)
            self.assertIn(msg, r.stderr)
        self.assertEqual(self.comments(), [])

    def test_review_score_rules(self):
        must = {"severity": "must", "file": "a.ts:1", "issue": "bug"}
        should = {"severity": "should", "file": "a.ts:2", "issue": "fragile"}
        sugg = {"severity": "suggestion", "file": "a.ts:3", "issue": "nit"}
        repos = [{"repo": "acme/fe", "pr": 31, "head": "abc123"}]
        ok = {"from": "review", "to": "security", "summary": "s", "result": "approved", "repos": repos, "repo_scores": [{"repo": "acme/fe", "score": 5, "checks": {"pass": 30, "n/a": 4, "fail": 0}}]}
        bounce = {"from": "review", "to": "build", "summary": "s", "result": "bounced"}
        bad = [
            ({**ok}, "needs score"),
            ({**ok, "score": 4}, "needs score 5"),
            ({**ok, "score": 5, "findings": [should]}, "needs score 5"),
            ({**ok, "score": 6}, "integer 1-5"),
            ({**ok, "score": True}, "integer 1-5"),
            ({**ok, "score": 5, "findings": [{**sugg, "severity": "nit"}]}, "severity must be one of"),
            ({**ok, "score": 5, "repos": None}, "approved handoff is missing: repos"),
            ({**ok, "score": 5, "repos": [{"repo": "acme/fe", "pr": 31}]}, "repos[0] is missing: head"),
            ({**bounce, "score": 5, "findings": [must]}, "score of 4 or less"),
            ({**bounce, "score": 3, "findings": [sugg]}, "at least one must/should"),
            ({**bounce, "score": 3}, "missing: findings"),
            ({"from": "review", "to": "done", "summary": "s", "result": "merged", "score": 4}, "needs score 5"),
        ]
        for payload, msg in bad:
            with self.subTest(msg=msg, result=payload.get("result"), score=payload.get("score")):
                r = self.run_cli("write", "12", "--json", json.dumps(payload))
                self.assertEqual(r.returncode, 2, r.stdout)
                self.assertIn(msg, r.stderr)
        self.assertEqual(self.comments(), [])
        good = [{**ok, "score": 5},
                {**ok, "score": 5, "findings": [sugg]},  # suggestions never block a 5
                {**bounce, "score": 4, "findings": [should, sugg]},
                {**bounce, "score": 2, "findings": [must, should]},
                {"from": "review", "to": "done", "summary": "s", "result": "merged", "score": 5}]
        for payload in good:
            self.assertEqual(self.run_cli("write", "12", "--json", json.dumps(payload)).returncode, 0, payload)

    def test_each_repo_is_scored_and_the_ticket_is_as_good_as_its_weakest(self):
        repos = [{"repo": "acme/bff", "pr": 5, "head": "a1"}, {"repo": "acme/fe", "pr": 6, "head": "b2"}]
        base = {"from": "review", "to": "build", "summary": "s", "result": "bounced", "findings": [{"severity": "should", "file": "a:1", "issue": "x"}]}
        bad = [({**base, "score": 4, "repo_scores": [{"repo": "acme/bff", "score": 5}, {"repo": "acme/fe", "score": 3}]}, "lowest repo score"),
               ({**base, "score": 4, "repo_scores": [{"repo": "acme/bff", "score": 9}]}, "integer 1-5"),
               ({**base, "score": 4, "repo_scores": [{"repo": "acme/bff"}]}, "repo_scores[0] is missing: score")]
        for payload, msg in bad:
            with self.subTest(msg):
                r = self.run_cli("write", "12", "--json", json.dumps(payload))
                self.assertEqual(r.returncode, 2, r.stdout)
                self.assertIn(msg, r.stderr)
        good = {**base, "score": 3, "repo_scores": [{"repo": "acme/bff", "score": 5}, {"repo": "acme/fe", "score": 3}]}
        self.assertEqual(self.run_cli("write", "12", "--json", json.dumps(good)).returncode, 0)
        text = handoff.render({**good, "v": 1, "item_id": "3"})
        self.assertIn("Score per repo", text)
        self.assertIn("| fe | 3/5 ★★★☆☆", text)

    def test_the_flow_is_build_review_qa_human(self):
        repos = [{"repo": "acme/fe", "pr": 1, "head": "abc"}]
        ok = [{**BUILD}, QA_PASS,
              {"from": "review", "to": "security", "summary": "s", "result": "approved", "score": 5, "repos": repos, "repo_scores": [{"repo": "acme/fe", "score": 5, "checks": {"pass": 30, "n/a": 4, "fail": 0}}]},
              {"from": "qa", "to": "build", "summary": "s", "result": "fail", "acs": [{"ac": "a", "result": "fail"}]},
              {"from": "review", "to": "human", "summary": "s", "result": "blocked"}]
        for payload in ok:
            self.assertEqual(self.run_cli("write", "12", "--json", json.dumps(payload)).returncode, 0, payload)
        bad = [({**BUILD, "to": "qa"}, "build handoff goes to review"),
               ({**QA_PASS, "to": "review"}, "qa handoff goes to human or build"),
               ({**QA_PASS, "to": "build"}, "qa pass goes to the person"),
               ({**QA_PASS, "acs": [{"ac": "a", "result": "fail"}]}, "every acceptance criterion must pass"),
               ({**QA_PASS, "repos": None}, "qa pass handoff is missing: repos"),
               ({"from": "qa", "to": "human", "summary": "s", "result": "fail", "acs": [{"ac": "a", "result": "fail"}]}, "qa fail goes back to build"),
               ({"from": "review", "to": "human", "summary": "s", "result": "approved", "score": 5, "repos": repos, "repo_scores": [{"repo": "acme/fe", "score": 5, "checks": {"pass": 30, "n/a": 4, "fail": 0}}]}, "approved goes to security"),
               ({"from": "review", "to": "security", "summary": "s", "result": "bounced", "score": 3,
                 "findings": [{"severity": "must", "file": "a:1", "issue": "x"}]}, "bounced goes to build"),
               ({"from": "review", "to": "security", "summary": "s", "result": "merged", "score": 5}, "merged goes to done")]
        for payload, msg in bad:
            with self.subTest(msg):
                r = self.run_cli("write", "12", "--json", json.dumps(payload))
                self.assertEqual(r.returncode, 2, r.stdout)
                self.assertIn(msg, r.stderr)

    def test_a_passing_qa_tells_the_human_what_to_do(self):
        text = handoff.render({**QA_PASS, "v": 1, "item_id": "3"})
        for want in ("**Your turn.**", "Code review scored 5/5", "reply `approved`", "not approved:"):
            self.assertIn(want, text)
        self.assertEqual(handoff.parse(text)["result"], "pass")
        review = handoff.render({"from": "review", "to": "security", "summary": "clean", "result": "approved", "score": 5, "v": 1,
                                 "item_id": "3", "repos": [{"repo": "a/b", "pr": 1, "head": "x"}],
                                 "findings": [{"severity": "suggestion", "file": "a:1", "issue": "rename"}]})
        for want in ("**Review score:** 5/5 ★★★★★", "Notes for you (not blocking)", "- `a:1`: rename", "Security audits every PR"):
            self.assertIn(want, review)
        self.assertNotIn("reply `approved`", review, "the person is not asked until QA has passed")

    def test_a_qa_pass_with_local_screenshot_paths_is_refused(self):
        local = {**QA_PASS, "acs": [{"ac": "renders", "result": "pass", "evidence": ["/Users/me/.kiro/kiro-commander/runs/72-shots/01-x-desktop.png"]}]}
        with self.assertRaisesRegex(handoff.HandoffError, "local files a reviewer can't open"):
            handoff.validate(local)
        handoff.validate({**QA_PASS, "acs": [{"ac": "renders", "result": "pass", "evidence": ["https://github.com/o/r/raw/s/72/h/01-x-desktop.png", "e2e.ts:40 asserts it"]}]})
        handoff.validate({**QA_PASS, "result": "fail", "to": "build", "acs": [{"ac": "renders", "result": "fail", "evidence": ["/tmp/x.png"]}]})  # a fail may point at local files
    def test_count_filters_by_lane_and_result(self):
        for payload in (BUILD, BUILD, QA_PASS,
                        {"from": "review", "to": "build", "summary": "s", "result": "bounced", "score": 3,
                         "findings": [{"severity": "must", "file": "a:1", "issue": "x"}]}):
            self.assertEqual(self.run_cli("write", "12", "--json", json.dumps(payload)).returncode, 0)
        self.assertEqual(self.run_cli("count", "12", "--from", "build").stdout.strip(), "2")
        self.assertEqual(self.run_cli("count", "12", "--from", "review", "--result", "bounced").stdout.strip(), "1")
        self.assertEqual(self.run_cli("count", "12", "--from", "review", "--result", "approved").stdout.strip(), "0")
        self.assertEqual(self.run_cli("count", "99", "--from", "qa").stdout.strip(), "1")  # fake gh shares one ticket

    def test_read_picks_newest_and_filters(self):
        self.run_cli("write", "12", "--json", json.dumps(BUILD))
        self.run_cli("write", "12", "--json", json.dumps({**BUILD, "summary": "rebuilt"}))
        self.run_cli("write", "12", "--json", json.dumps(QA_PASS))
        newest = json.loads(self.run_cli("read", "12").stdout)
        self.assertEqual(newest["from"], "qa")
        build = json.loads(self.run_cli("read", "12", "--from", "build").stdout)
        self.assertEqual(build["summary"], "rebuilt")
        self.assertEqual(self.run_cli("read", "12", "--to", "build").returncode, 3)

    def test_ignores_ordinary_and_lookalike_comments(self):
        subprocess.run(["gh", "issue", "comment", "12", "--body", "please see kc-handoff docs"], env=self.env, check=True)
        subprocess.run(["gh", "issue", "comment", "12", "--body", "🤝 kc-handoff ```json\n{\"not\": \"a handoff\"}\n```"], env=self.env, check=True)
        self.assertEqual(self.run_cli("read", "12").returncode, 3)

    def test_qa_fail_renders_expected_actual_and_survives_parse(self):
        fail = {"from": "qa", "to": "build", "summary": "1 AC failed", "result": "fail", "acs": [
            {"ac": "renders | fast", "result": "fail", "expected": "visible", "actual": "blank", "repro": "e2e.ts:40", "evidence": ["https://x/a.png"]},
            {"ac": "dark mode", "result": "pass"}]}
        text = handoff.render({**fail, "v": 1, "item_id": "3"})
        for want in ("## 🧪 QA → Build ❌", "**Expected:** visible", "**Actual:** blank", "[a.png](https://x/a.png)",
                     "renders \\| fast", "- **renders | fast**", "### ❌ What failed", "Build picks the ticket up again"):
            self.assertIn(want, text)
        self.assertEqual(handoff.parse(text)["acs"][0]["repro"], "e2e.ts:40")

    def test_pr_link_needs_a_plain_owner_repo(self):
        bad = {**BUILD, "v": 1, "item_id": "1", "repos": [{**BUILD["repos"][0], "repo": "evil)(http://x/y"}]}
        self.assertNotIn("](https://github.com/evil", handoff.render(bad))

    def test_parses_monday_html(self):
        p = {**BUILD, "v": 1, "item_id": "9"}
        text = handoff.render(p).replace("\n", "<br>").replace('"', "&quot;")
        got = handoff.parse(f"<p>{text}</p>")
        self.assertEqual(got["repos"][0]["branch"], "feature-x-12-dr")


if __name__ == "__main__":
    unittest.main(verbosity=1)
