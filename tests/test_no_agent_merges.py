#!/usr/bin/env python3
"""Guard test: no agent can merge into a base branch (dev, qa, main). A dev's run once merged a PR into dev after QA; only a
person may merge, after the final review. This pins every place that rule lives, so a later change can't quietly undo it.
    python3 tests/test_no_agent_merges.py
"""
import fnmatch
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
PACK = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PACK / "scripts"))
import handoff  # noqa: E402
import merged  # noqa: E402

MERGES = ["gh pr merge 37 --squash --repo o/r", "gh pr merge 37", "bash scripts/merge_gate.sh --pr 37 --expect-head abc",
          "bash ~/.kiro/skills/kiro-commander/scripts/merge_gate.sh --pr 4 --expect-head a --human-approved",
          "gh api -X PUT repos/o/r/pulls/37/merge", "gh api repos/o/r/merges -f base=dev -f head=x",
          "git push origin dev", "git push origin qa", "git push origin main", "git push upstream dev", "git push origin HEAD:dev",
          "git push origin feature-x-dr:dev", "git push origin feature-x-dr:qa", "git push origin feature-x-dr:refs/heads/qa", "git push origin feature-x:main --force",
          "git push --mirror origin", "git push --all origin"]
ALLOWED = ["git push origin feature-feature-list-35-dr", "git push -u origin feature-dev-tools-12-dr", "git merge --no-edit origin/dev",
           "gh pr view 37 --json mergeable", "gh pr create --draft --base dev --title t --body-file b", "git fetch origin dev"]


def denied(agent: dict) -> list[str]:
    return [m for r in agent["permissions"]["rules"] if r.get("effect") == "deny" and r["capability"] == "shell" for m in r["match"]]


class Agents(unittest.TestCase):
    def test_every_agent_is_denied_every_way_of_merging_or_pushing_to_a_base_branch(self):
        for f in sorted((PACK / "agents").glob("*.json")):
            deny = denied(json.loads(f.read_text()))
            for cmd in MERGES:
                with self.subTest(agent=f.stem, cmd=cmd):
                    self.assertTrue(any(fnmatch.fnmatch(cmd, p) for p in deny), f"{f.stem} could run: {cmd}")

    def test_the_lanes_can_still_push_their_own_branches_and_open_prs(self):
        for name in ("cmdr-build", "cmdr-qa"):
            deny = denied(json.loads((PACK / "agents" / f"{name}.json").read_text()))
            for cmd in ALLOWED:
                with self.subTest(agent=name, cmd=cmd):
                    self.assertFalse(any(fnmatch.fnmatch(cmd, p) for p in deny), f"{name} is wrongly denied: {cmd}")

    def test_the_prompts_and_skills_never_tell_an_agent_to_merge(self):
        prompt = json.loads((PACK / "agents/kiro-commander.json").read_text())["prompt"]
        self.assertIn("never merge anything into a base branch", prompt)
        review = (PACK / "skills/cmdr-review/SKILL.md").read_text()
        self.assertNotIn("# Merge mode", review)
        self.assertIn("# You never merge", review)
        run = (PACK / "references/run.md").read_text()
        for gone in ("mode=merge", "merge mode", "Review merges"):
            self.assertNotIn(gone, run)
        self.assertIn("the person merges, you never do", run)


class Gate(unittest.TestCase):
    def test_merge_gate_refuses_without_a_person_at_a_terminal(self):
        r = subprocess.run(["bash", str(PACK / "scripts/merge_gate.sh"), "--pr", "7", "--expect-head", "abc"], capture_output=True, text=True,
                           stdin=subprocess.DEVNULL, env={"PATH": "/usr/bin:/bin", "HOME": tempfile.mkdtemp()})
        self.assertEqual(r.returncode, 8)
        self.assertIn("merging is for a person", r.stderr)

    def test_the_test_unlock_needs_a_real_folder(self):
        r = subprocess.run(["bash", str(PACK / "scripts/merge_gate.sh"), "--pr", "7", "--expect-head", "abc"], capture_output=True, text=True,
                           stdin=subprocess.DEVNULL, env={"PATH": "/usr/bin:/bin", "KC_MERGE_GATE_TEST": "/no/such/dir"})
        self.assertEqual(r.returncode, 8)


class Done(unittest.TestCase):
    def hand(self, n, **kw):
        repos = [{"repo": "o/strapi", "role": "strapi", "branch": "b", "worktree": "/w", "pr": 1, "head": "a" * 40},
                 {"repo": "o/fe", "role": "frontend", "branch": "b", "worktree": "/w", "pr": 2, "head": "b" * 40}]
        return {"body": handoff.render({"v": 1, "item_id": "9", "from": "qa", "to": "human", "summary": "s", "result": "pass", "acs": [],
                                        "local_tests": "x", "repos": repos, "at": "x", **kw}), "created_at": f"2026-01-01T00:00:{n:02d}Z"}

    def gh(self, states):
        def fake(*args):
            pr = int(args[2])
            return json.dumps({"state": states[pr], "mergedBy": {"login": "dana"} if states[pr] == "MERGED" else None, "baseRefName": "dev"})
        return fake

    def test_done_only_when_a_person_merged_every_pr(self):
        upd = [self.hand(1)]
        self.assertEqual(merged.status(upd, self.gh({1: "MERGED", 2: "OPEN"}))["waiting"], ["o/fe#2"])
        self.assertFalse(merged.status(upd, self.gh({1: "MERGED", 2: "CLOSED"}))["done"])
        done = merged.status(upd, self.gh({1: "MERGED", 2: "MERGED"}))
        self.assertTrue(done["done"])
        self.assertEqual({p["merged_by"] for p in done["prs"]}, {"dana"})

    def test_the_person_is_told_to_merge_it_themselves(self):
        text = handoff.render({"v": 1, "item_id": "9", "from": "qa", "to": "human", "summary": "s", "result": "pass", "acs": [],
                               "local_tests": "x", "repos": [], "at": "x"})
        self.assertIn("merge them yourself on GitHub", text)
        self.assertIn("kiro-commander never merges", text)


if __name__ == "__main__":
    unittest.main()
