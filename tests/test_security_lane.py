#!/usr/bin/env python3
"""Offline test of the Security lane: handoff rules (approve / bounce / blocked), the audited heads, the flow
Review -> Security -> QA, the vendored standard and the agent wiring. No network.
    python3 tests/test_security_lane.py
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
PACK = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PACK / "scripts"))
sys.path.insert(0, str(PACK / "tests"))
import handoff  # noqa: E402
import pr_heads  # noqa: E402
from test_handoff import FAKE_GH  # noqa: E402
REPOS = [{"repo": "acme/fe", "pr": 31, "head": "abc123"}]
CHECKS = {"pass": 18, "n/a": 2, "fail": 0}
FINDING = {"id": "S1", "severity": "high", "file": "src/route.ts:12", "issue": "new route has no auth", "cwe": "CWE-862", "rule": "C1"}
OK = {"from": "security", "to": "qa", "summary": "probe the new route unauthenticated", "result": "approved", "repos": REPOS, "checks": CHECKS}
BOUNCE = {"from": "security", "to": "build", "summary": "s", "result": "bounced", "repos": REPOS, "checks": {**CHECKS, "fail": 1}, "findings": [FINDING]}
REVIEW_OK = {"from": "review", "to": "security", "summary": "s", "result": "approved", "score": 5, "repos": REPOS,
             "repo_scores": [{"repo": "acme/fe", "score": 5, "checks": CHECKS}]}
def refused(payload):
    try:
        handoff.validate(payload)
    except handoff.HandoffError as e:
        return str(e)
    return None
class Rules(unittest.TestCase):
    def test_the_good_shapes_are_accepted(self):
        for p in (OK, BOUNCE, {"from": "security", "to": "human", "summary": "s", "result": "blocked", "not_run": ["npm audit: not installed"]},
                  {**OK, "findings": [{**FINDING, "severity": "low", "cwe": None}]},  # a low is a note
                  {**OK, "findings": [{**FINDING, "preexisting": True}]},  # a flaw the change does not touch is a note
                  REVIEW_OK):
            self.assertIsNone(refused(p), p)
    def test_results_go_to_the_right_lane(self):
        self.assertIn("goes to qa", refused({**OK, "to": "build"}))
        self.assertIn("goes to build", refused({**BOUNCE, "to": "qa"}))
        self.assertIn("goes to security", refused({**REVIEW_OK, "to": "qa"}))
    def test_an_approval_cannot_carry_a_blocking_finding_or_skip_the_checks(self):
        for sev in ("critical", "high", "medium"):
            self.assertIn("cannot carry", refused({**OK, "findings": [{**FINDING, "severity": sev}]}))
        self.assertIn("needs checks", refused({**OK, "checks": None}))
        self.assertIn("needs checks", refused({**OK, "checks": {**CHECKS, "fail": 1}}))
        self.assertIn("needs checks", refused({**OK, "checks": {"pass": 0, "n/a": 5, "fail": 0}}))
        self.assertIn("did not run", refused({**OK, "not_run": ["npm audit"]}))
        self.assertIn("missing: head", refused({**OK, "repos": [{"repo": "acme/fe", "pr": 31}]}))
    def test_a_bounce_needs_a_blocking_finding_with_a_cwe_or_rule(self):
        self.assertIn("at least one critical/high/medium", refused({**BOUNCE, "findings": [{**FINDING, "severity": "low"}]}))
        self.assertIn("at least one critical/high/medium", refused({**BOUNCE, "findings": [{**FINDING, "preexisting": True}]}))
        self.assertIn("cite its CWE", refused({**BOUNCE, "findings": [{k: v for k, v in FINDING.items() if k not in ("cwe", "rule")}]}))
        self.assertIn("severity must be one of", refused({**BOUNCE, "findings": [{**FINDING, "severity": "must"}]}))
    def test_it_renders_tiers_ids_and_the_next_step(self):
        text = handoff.render({**BOUNCE, "v": 1, "item_id": "9", "at": "2026-01-01T00:00:00+00:00"})
        for want in ("## 🛡️ Security → Build", "### 🔴 High", "**S1**", "`CWE-862`", "`C1`", "Security checks:", "Review then scores it again, Security audits it"):
            self.assertIn(want, text)
        self.assertIsNotNone(handoff.parse(text), "the next lane can parse it back")
class Heads(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp()
        b = Path(self.t, "bin"); b.mkdir()
        (b / "gh").write_text(FAKE_GH); (b / "gh").chmod(0o755)
        cfg = Path(self.t, "cfg.json")
        cfg.write_text(json.dumps({"provider": "github", "repo": "acme/board", "labels": {}}))
        self.env = dict(os.environ, PATH=f"{b}:{os.environ['PATH']}", KC_T=self.t)
        self.cfg = str(cfg)
    def write(self, payload):
        return subprocess.run([sys.executable, str(PACK / "scripts/handoff.py"), "--config", self.cfg, "write", "12", "--json", json.dumps(payload)],
                              capture_output=True, text=True, env=self.env)
    def test_security_approves_only_the_commits_review_scored(self):
        self.assertEqual(self.write(REVIEW_OK).returncode, 0)
        moved = self.write({**OK, "repos": [{"repo": "acme/fe", "pr": 31, "head": "def456"}]})
        self.assertEqual(moved.returncode, 2)
        self.assertIn("Security audited def456 but Review approved abc123", moved.stderr)
        gone = self.write({**OK, "repos": [{"repo": "acme/be", "pr": 4, "head": "abc123"}]})
        self.assertIn("missing acme/fe", gone.stderr.replace("repos is ", ""))
        self.assertEqual(self.write(OK).returncode, 0)
    def test_pr_heads_trusts_the_newest_approval_as_the_baseline(self):
        sec = handoff.render({**OK, "v": 1, "item_id": "12", "at": "2026-01-02T00:00:00+00:00", "repos": [{"repo": "acme/fe", "pr": 31, "head": "new999"}]})
        rev = handoff.render({**REVIEW_OK, "v": 1, "item_id": "12", "at": "2026-01-01T00:00:00+00:00"})
        lane, repos = pr_heads.baseline([{"body": rev, "created_at": "2026-01-01T00:00:00Z"}, {"body": sec, "created_at": "2026-01-02T00:00:00Z"}])
        self.assertEqual((lane, repos[0]["head"]), ("security", "new999"))
class Pack(unittest.TestCase):
    def test_the_standard_ships_inside_the_pack_and_the_skill_points_only_there(self):
        ref = PACK / "references" / "security"
        for name in ("secure-by-default.md", "severity-rating.md", "code-review.md", "best-practices.md"):
            self.assertTrue((ref / name).is_file(), name)
        skill = (PACK / "skills/cmdr-security/SKILL.md").read_text()
        for name in re.findall(r"references/security/([\w-]+\.md)", skill):
            self.assertTrue((ref / name).is_file(), name)
        for doc in [skill, *(ref.glob("*.md"))]:
            text = doc.read_text() if isinstance(doc, Path) else doc
            self.assertNotIn("Dev/", text); self.assertNotIn("/Users/", text); self.assertNotIn("acme", text.lower())
    def test_the_severity_doc_says_which_tiers_block(self):
        text = (PACK / "references/security/severity-rating.md").read_text()
        self.assertIn("| MEDIUM | `medium` | yes |", text)
        self.assertIn("| LOW | `low` | no, goes to the person as a note |", text)
    def test_agent_is_wired_least_privilege_and_cannot_merge(self):
        agent = json.loads((PACK / "agents/cmdr-security.json").read_text())
        self.assertEqual(agent["name"], "cmdr-security")
        self.assertEqual(agent["tools"], ["read", "shell"])
        self.assertTrue(any("cmdr-security/SKILL.md" in r for r in agent["resources"]))
        orch = json.loads((PACK / "agents/kiro-commander.json").read_text())
        self.assertIn("subagent/cmdr-security", orch["tools"])
        self.assertIn("cmdr-security", next(r for r in orch["permissions"]["rules"] if r["capability"] == "subagent")["match"])
        for agent_file, names in (("doctor.py", "cmdr-security"), ("models.py", "cmdr-security")):
            self.assertIn(names, (PACK / "scripts" / agent_file).read_text())
    def test_the_run_loop_dispatches_security_between_review_and_qa(self):
        run = (PACK / "references/run.md").read_text()
        self.assertRegex(run, r"In Review ─► Security ─► QA")
        self.assertIn("3. Security   ─► pr_heads.py check <id>", run)
if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]], verbosity=1)
