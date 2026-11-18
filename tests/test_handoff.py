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

BUILD = {"from": "build", "to": "qa", "summary": "built FeatureCards (strapi, bff, aplus fe)", "tenant": "aplus",
         "repos": [{"repo": "acme/fe", "role": "frontend", "branch": "feature-x-12-dr",
                    "worktree": "/tmp/wt/fe", "pr": 31, "head": "abc123"}],
         "gates": [{"cmd": "npx tsc --noEmit", "result": "pass"}], "unverified": ["live round trip"]}
QA_PASS = {"from": "qa", "to": "review", "summary": "3/3 ACs pass", "result": "pass",
           "acs": [{"ac": "renders", "result": "pass", "evidence": ["shots/a.png"]}],
           "local_tests": "npm run test:e2e"}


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
        self.assertIn("## 🔨 Build → QA", body)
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
                     "renders \\| fast", "Build picks the card up again"):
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
