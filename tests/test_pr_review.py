#!/usr/bin/env python3
"""Offline test of scripts/pr_review.py and pr_review_comment.py: reading a PR through a fake `gh`, previewing the review
comment, posting it only when the approved digest matches, and a second round that ticks what was fixed.
    python3 tests/test_pr_review.py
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
import pr_review as P  # noqa: E402
import pr_review_comment as C  # noqa: E402
URL = "https://github.com/acme/web/pull/7"
HEAD1 = "a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4e5f6a1b2"
HEAD2 = "f6e5d4c3b2a1f6e5d4c3b2a1f6e5d4c3b2a1f6e5"
FAKE_GH = r'''#!/usr/bin/env python3
import json, os, subprocess, sys
S = os.path.join(os.environ["KC_T"], "state.json")
st = json.load(open(S))
a = sys.argv[1:]
def save(): json.dump(st, open(S, "w"))
if a[:2] == ["pr", "view"]:
    print(json.dumps(st["pr"])); sys.exit(0)
if a[:2] == ["pr", "diff"]:
    print("diff --git a/x b/x"); sys.exit(0)
if a[:2] == ["issue", "view"]:
    print(json.dumps({"body": "As a user, I want x so that y"})); sys.exit(0)
if a[:2] == ["api", "user"]:
    print(st["me"]); sys.exit(0)
if a[0] == "api" and "--paginate" in a and a[-3].endswith("/comments"):
    for c in st["comments"]:
        print(json.dumps({"id": c["id"], "url": c["url"], "body": c["body"], "login": c["login"]}))
    sys.exit(0)
if a[0] == "api" and "/compare/" in a[1]:
    if st.get("compare") is None: sys.exit("404")
    print(json.dumps(st["compare"])); sys.exit(0)
if a[:2] == ["pr", "comment"]:
    body = sys.stdin.read()
    n = len(st["comments"]) + 100
    st["comments"].append({"id": n, "url": f"https://github.com/acme/web/pull/7#issuecomment-{n}", "body": body, "login": st["me"]})
    save(); print(st["comments"][-1]["url"]); sys.exit(0)
if a[:3] == ["api", "-X", "PATCH"]:
    cid = int(a[3].rsplit("/", 1)[1])
    for c in st["comments"]:
        if c["id"] == cid: c["body"] = json.loads(sys.stdin.read())["body"]
    if st.get("patch_fails"): sys.exit("403")
    save(); sys.exit(0)
if a[:2] == ["repo", "clone"]:
    subprocess.run(["git", "clone", "-q", "--no-checkout", os.environ["KC_ORIGIN"], a[3]], check=True); sys.exit(0)
sys.exit("fake gh: unhandled " + " ".join(a))
'''
def pr_json(head=HEAD1, state="OPEN", fork=False):
    return {"number": 7, "title": "Add search", "body": "Closes #3\n\nAdds a search box", "author": {"login": "dev1"}, "baseRefName": "dev",
            "headRefName": "feature/search", "headRefOid": head, "isDraft": False, "state": state, "isCrossRepository": fork,
            "commits": [{"oid": head, "messageHeadline": "add search", "messageBody": ""}], "additions": 40, "deletions": 2, "changedFiles": 2,
            "files": [{"path": "src/Search.tsx", "additions": 38, "deletions": 0}, {"path": "src/api.ts", "additions": 2, "deletions": 2}],
            "closingIssuesReferences": [{"number": 3, "title": "Search"}], "labels": [{"name": "frontend"}], "url": URL}
R1 = {"head": HEAD1[:9], "summary": "Adds a search box. Mergeable after the fixes; the risk is the unescaped query.",
      "verification": [{"cmd": "npx tsc --noEmit", "result": "pass"}, {"cmd": "npm test", "result": "fail", "note": "1 failing"}],
      "findings": [{"severity": "must", "file": "src/api.ts:12", "issue": "The query goes into the URL unescaped", "why": "breaks on '&'", "suggestion": "encodeURIComponent"},
                   {"severity": "should", "file": "src/Search.tsx:30-40", "issue": "No story for the empty state"},
                   {"severity": "suggestion", "file": "src/Search.tsx:5", "issue": "Rename q to query"}],
      "questions": ["Is the 300ms debounce intended?"], "looks_good": ["Clear component split"], "not_checked": ["Visual check in a browser"]}
class Base(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp()
        b = Path(self.t, "bin"); b.mkdir()
        (b / "gh").write_text(FAKE_GH); (b / "gh").chmod(0o755)
        self.env = dict(os.environ, PATH=f"{b}:{os.environ['PATH']}", KC_T=self.t, KC_PR_REVIEWS_HOME=str(Path(self.t, "work")))
        os.environ.update(KC_T=self.t, KC_PR_REVIEWS_HOME=self.env["KC_PR_REVIEWS_HOME"], PATH=self.env["PATH"])
        self.set(pr=pr_json(), me="reviewer", comments=[], compare=None)
    def set(self, **kw):
        f = Path(self.t, "state.json")
        st = json.loads(f.read_text()) if f.exists() else {}
        st.update(kw); f.write_text(json.dumps(st))
    def state(self):
        return json.loads(Path(self.t, "state.json").read_text())
    def cli(self, *args, stdin=None):
        return subprocess.run([sys.executable, str(PACK / "scripts/pr_review.py"), *args], capture_output=True, text=True, env=self.env, input=stdin)
    def preview(self, payload):
        r = self.cli("render", URL, "--file", "-", stdin=json.dumps(payload))
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout, r.stderr.strip().split("digest: ")[1]
    def post(self, payload):
        body, dg = self.preview(payload)
        r = self.cli("post", URL, "--digest", dg)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)
class Refs(unittest.TestCase):
    def test_pr_urls(self):
        self.assertEqual(P.parse("https://github.com/acme/web/pull/7"), ("acme/web", "7"))
        self.assertEqual(P.parse("https://github.com/acme/web/pull/7/files#diff-1"), ("acme/web", "7"))
        self.assertEqual(P.parse("acme/web#7"), ("acme/web", "7"))
        for bad in ("https://evil.com/acme/web/pull/7", "https://github.com/acme/web/issues/7", "https://github.com/acme/web/pull/x",
                    "https://github.com/../web/pull/7", "acme/web", "https://github.com/a/b/pull/7; rm -rf /", ""):
            with self.subTest(bad):
                with self.assertRaises(P.PrError):
                    P.parse(bad)
class Fetch(Base):
    def test_fetch_reads_the_pr_the_diff_and_the_linked_issue(self):
        r = self.cli("fetch", URL)
        self.assertEqual(r.returncode, 0, r.stderr)
        d = json.loads(r.stdout)
        self.assertEqual((d["title"], d["author"], d["base"], d["head"]), ("Add search", "dev1", "dev", HEAD1))
        self.assertIn("Adds a search box", d["description"])
        self.assertEqual(d["commits"][0]["title"], "add search")
        self.assertEqual([f["path"] for f in d["files"]], ["src/Search.tsx", "src/api.ts"])
        self.assertEqual(d["linked_issues"][0]["body"], "As a user, I want x so that y")
        self.assertEqual(d["review"], {"reviewed": False})
        self.assertIn("diff --git", Path(d["diff_file"]).read_text())
    def test_a_bad_url_is_refused_without_calling_gh(self):
        r = self.cli("fetch", "https://example.com/x")
        self.assertEqual(r.returncode, 2)
        self.assertIn("not a GitHub PR url", r.stderr)
class FirstRound(Base):
    def test_the_preview_is_one_readable_comment_and_nothing_is_posted(self):
        body, dg = self.preview(R1)
        for want in ("## 🔍 Review · round 1", "> Adds a search box", "[`a1b2c3d`](https://github.com/acme/web/commit/" + HEAD1,
                     "### 🔴 Must fix (blocking)", "- [ ] **R1** [`src/api.ts:12`](https://github.com/acme/web/blob/" + HEAD1 + "/src/api.ts#L12)",
                     "**Why:** breaks on '&'", "### 🟡 Should fix", "**R2**", "src/Search.tsx#L30-L40", "### 🟢 Suggestions", "**R3**",
                     "| `npm test` | ❌ fail | 1 failing |", "❓ Questions for the author", "👍 Looks good", "Not checked",
                     "🔄 **2 item(s) still to fix** (1 must, 1 should)", "kc-pr-review v1 · round 1"):
            self.assertIn(want, body)
        self.assertEqual(self.state()["comments"], [])
        self.assertNotRegex(body, r"[Ss]core")
    def test_post_needs_the_approved_digest_and_posts_exactly_the_preview(self):
        body, dg = self.preview(R1)
        r = self.cli("post", URL, "--digest", "000000000000")
        self.assertEqual(r.returncode, 2)
        self.assertIn("changed since the preview", r.stderr)
        self.assertEqual(self.state()["comments"], [])
        out = self.post(R1)
        c = self.state()["comments"]
        self.assertEqual(len(c), 1)
        self.assertEqual(c[0]["body"], body)
        self.assertEqual(out["round"], 1)
        self.assertEqual(out["open"], 3)
    def test_publish_posts_in_one_step_for_the_pipeline_with_its_own_ids_and_score(self):
        payload = {**R1, "score": 3, "findings": [{"id": "R4", "severity": "must", "file": "src/api.ts:12", "issue": "unescaped"}]}
        r = self.cli("publish", URL, "--file", "-", stdin=json.dumps(payload))
        self.assertEqual(r.returncode, 0, r.stderr)
        body = self.state()["comments"][0]["body"]
        self.assertIn("**R4**", body)
        self.assertIn("**Score:** 3/5", body)
        self.assertEqual(json.loads(r.stdout)["round"], 1)

    def test_publish_still_refuses_a_head_that_moved_while_the_reviewer_worked(self):
        self.set(pr=pr_json(HEAD2))
        r = self.cli("publish", URL, "--file", "-", stdin=json.dumps(R1))
        self.assertEqual(r.returncode, 2)
        self.assertIn("new commits arrived", r.stderr)
        self.assertEqual(self.state()["comments"], [])

    def test_an_edited_payload_gets_a_new_digest_so_the_old_approval_is_void(self):
        _, dg = self.preview(R1)
        _, dg2 = self.preview({**R1, "summary": "Reworded."})
        self.assertNotEqual(dg, dg2)
        self.assertEqual(self.cli("post", URL, "--digest", dg).returncode, 2)
        self.assertEqual(self.cli("post", URL, "--digest", dg2).returncode, 0)
    def test_the_draft_is_used_once(self):
        _, dg = self.preview(R1)
        self.assertEqual(self.cli("post", URL, "--digest", dg).returncode, 0)
        again = self.cli("post", URL, "--digest", dg)
        self.assertEqual(again.returncode, 2)
        self.assertEqual(len(self.state()["comments"]), 1)
    def test_a_review_of_old_code_is_refused_once_the_pr_moved(self):
        self.preview(R1)
        self.set(pr=pr_json(HEAD2))
        r = self.cli("render", URL, "--file", "-", stdin=json.dumps(R1))
        self.assertEqual(r.returncode, 2)
        self.assertIn("new commits arrived", r.stderr)
    def test_a_closed_pr_is_refused(self):
        self.set(pr=pr_json(state="MERGED"))
        self.assertIn("MERGED", self.cli("render", URL, "--file", "-", stdin=json.dumps(R1)).stderr)
    def test_bad_payloads_are_refused_with_the_reason(self):
        cases = [({**R1, "head": "zz"}, "head must be"), ({**R1, "summary": ""}, "summary is required"),
                 ({**R1, "findings": [{"severity": "blocker", "file": "a.ts:1", "issue": "x"}]}, "severity must be one of"),
                 ({**R1, "findings": [{"severity": "must", "file": "a b.ts", "issue": "x"}]}, "file must look like"),
                 ({**R1, "findings": [{"severity": "must", "file": "a.ts:1"}]}, "issue is required"),
                 ({**R1, "verification": [{"cmd": "x", "result": "maybe"}]}, "result must be one of"),
                 ({**R1, "summary": "<!-- kc-pr-review -->"}, "may not contain"),
                 ({**R1, "looks_good": ["see <!-- hidden -->"]}, "may not contain"),
                 ({**R1, "previous": [{"id": "R1", "status": "fixed"}]}, "only for a re-review"),
                 ({**R1, "summary": "x" * 70000}, "GitHub's limit")]
        for payload, msg in cases:
            with self.subTest(msg):
                r = self.cli("render", URL, "--file", "-", stdin=json.dumps(payload))
                self.assertEqual(r.returncode, 2, r.stdout)
                self.assertIn(msg, r.stderr)
    def test_backticks_in_the_findings_cannot_break_the_state_block(self):
        payload = {**R1, "findings": [{"severity": "must", "file": "a.ts:1", "issue": "uses ``` fences", "why": "```json {}```"}]}
        self.post(payload)
        st = C.parse(self.state()["comments"][0]["body"])
        self.assertEqual(st["findings"][0]["issue"], "uses ``` fences")
class Rereview(Base):
    def first(self):
        self.post(R1)
        self.first_body = self.state()["comments"][0]["body"]
    R2 = {"head": HEAD2[:9], "summary": "The query is escaped now. One should-fix left and one new problem.",
          "previous": [{"id": "R1", "status": "fixed", "note": "encodeURIComponent in 9f3c2"}, {"id": "R2", "status": "open", "note": "still no story"},
                       {"id": "R3", "status": "withdrawn", "note": "q is fine here"}],
          "findings": [{"severity": "must", "file": "src/Search.tsx:44", "issue": "The effect never cleans up the timer"}]}
    def test_status_tells_the_reviewer_what_happened_since_the_last_round(self):
        self.first()
        self.set(pr=pr_json(HEAD2), compare={"commits": [{"sha": HEAD2, "commit": {"message": "fix escaping\n\nbody"}}], "files": [{"filename": "src/api.ts"}]})
        d = json.loads(self.cli("fetch", URL).stdout)["review"]
        self.assertEqual((d["reviewed"], d["round"], d["up_to_date"]), (True, 1, False))
        self.assertEqual([f["id"] for f in d["open"]], ["R1", "R2", "R3"])
        self.assertEqual(d["since"], {"commits": 1, "files": 1, "messages": ["fix escaping"], "changed": ["src/api.ts"]})
        self.assertFalse(d["history_rewritten"])
    def test_a_rewritten_history_is_reported(self):
        self.first()
        self.set(pr=pr_json(HEAD2), compare=None)
        d = json.loads(self.cli("fetch", URL).stdout)["review"]
        self.assertTrue(d["history_rewritten"])
    def test_only_my_comments_count(self):
        self.first()
        self.set(me="someone-else")
        self.assertEqual(json.loads(self.cli("fetch", URL).stdout)["review"], {"reviewed": False})
    def test_round_two_reports_each_earlier_finding_and_ticks_the_first_comment(self):
        self.first()
        self.set(pr=pr_json(HEAD2), compare={"commits": [{"sha": "x", "commit": {"message": "m"}}] * 3, "files": [{"filename": "a"}] * 2})
        out = self.post(self.R2)
        self.assertEqual((out["round"], out["open"], out["warnings"]), (2, 2, []))
        old, new = self.state()["comments"]
        self.assertIn("- [x] **R1**", old["body"])
        self.assertIn("- [ ] **R2**", old["body"])           # still open: stays unticked
        self.assertIn("- [x] **R3**", old["body"])           # withdrawn counts as closed
        self.assertIn(f"> ↪ Updated in [round 2]({new['url']})", old["body"])
        self.assertEqual(C.parse(old["body"])["round"], 1)   # its state block is untouched
        for want in ("## 🔍 Re-review · round 2", "**Since round 1:** 3 new commit(s), 2 file(s) touched.", "### Earlier findings", "✅ fixed encodeURIComponent in 9f3c2",
                     "❌ still open still no story", "↩ withdrawn q is fine here", "**R4**", "The effect never cleans up the timer",
                     "🔄 **2 item(s) still to fix** (1 must, 1 should)"):
            self.assertIn(want, new["body"])
        st = C.parse(new["body"])
        self.assertEqual([(f["id"], f["status"]) for f in st["findings"]], [("R1", "fixed"), ("R2", "open"), ("R3", "withdrawn"), ("R4", "open")])
    def test_round_three_finds_the_newest_state_and_finishes_clean(self):
        self.first()
        self.set(pr=pr_json(HEAD2), compare={"commits": [], "files": []})
        self.post(self.R2)
        self.set(pr=pr_json("c" * 40))
        r3 = {"head": "ccccccc", "summary": "All fixed.", "previous": [{"id": "R2", "status": "fixed"}, {"id": "R4", "status": "fixed"}]}
        self.post(r3)
        new = self.state()["comments"][-1]["body"]
        self.assertIn("round 3", new)
        self.assertIn("✅ **Nothing left to fix.**", new)
        self.assertIn("- [x] **R2**", self.state()["comments"][0]["body"])
        self.assertIn("- [x] **R4**", self.state()["comments"][1]["body"])
    def test_a_rereview_must_account_for_every_open_finding(self):
        self.first()
        self.set(pr=pr_json(HEAD2), compare={"commits": [], "files": []})
        for prev, msg in (([{"id": "R1", "status": "fixed"}], "missing: R2, R3"), ([{"id": "R9", "status": "fixed"}], "not an open finding"),
                          ([{"id": "R1", "status": "done"}] + self.R2["previous"][1:], "status must be one of"),
                          (self.R2["previous"] + [{"id": "R1", "status": "fixed"}], "twice"),
                          ([{"id": "R1", "status": "fixed"}, {"id": "R2", "status": "open"}, {"id": "R3", "status": "withdrawn"}], "note is required")):
            with self.subTest(msg):
                r = self.cli("render", URL, "--file", "-", stdin=json.dumps({**self.R2, "previous": prev}))
                self.assertEqual(r.returncode, 2, r.stdout)
                self.assertIn(msg, r.stderr)
    def test_a_failed_edit_of_the_earlier_comment_is_reported_but_the_new_comment_stands(self):
        self.first()
        self.set(pr=pr_json(HEAD2), compare={"commits": [], "files": []}, patch_fails=True)
        out = self.post(self.R2)
        self.assertEqual(len(out["warnings"]), 1)
        self.assertEqual(len(self.state()["comments"]), 2)
class Checkout(Base):
    def test_checkout_makes_a_scratch_clone_at_the_pr_head_and_flags_forks(self):
        env = {**self.env, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
        o = Path(self.t, "origin"); o.mkdir()
        run = lambda *a, cwd=o: subprocess.run(a, cwd=cwd, check=True, capture_output=True, text=True, env=env).stdout.strip()
        run("git", "init", "-q", "-b", "dev"); Path(o, "f.txt").write_text("base"); run("git", "add", "."); run("git", "commit", "-qm", "base")
        run("git", "checkout", "-qb", "feature"); Path(o, "f.txt").write_text("pr"); run("git", "commit", "-qam", "pr")
        sha = run("git", "rev-parse", "HEAD"); run("git", "update-ref", "refs/pull/7/head", sha); run("git", "checkout", "-q", "dev")
        self.env["KC_ORIGIN"] = str(o); os.environ["KC_ORIGIN"] = str(o)
        r = self.cli("checkout", URL)
        self.assertEqual(r.returncode, 0, r.stderr)
        d = json.loads(r.stdout)
        self.assertEqual((d["head"], d["safe_to_run_code"]), (sha, True))
        self.assertEqual(Path(d["dir"], "f.txt").read_text(), "pr")
        self.assertTrue(d["dir"].startswith(self.t))      # never the user's own checkout
        self.set(pr=pr_json(fork=True))
        again = json.loads(self.cli("checkout", URL).stdout)   # a second round re-uses the clone
        self.assertEqual((again["dir"], again["safe_to_run_code"]), (d["dir"], False))
        self.assertIn("fork", again["why"])
class Agents(unittest.TestCase):
    """The reviewer sub-agent can read and think but cannot talk to the PR; only the orchestrator posts, after the person says yes."""
    def load(self, name):
        return json.loads((PACK / "agents" / f"{name}.json").read_text())
    def test_the_reviewer_cannot_post_approve_or_push(self):
        a = self.load("cmdr-pr-review")
        deny = [m for r in a["permissions"]["rules"] if r["effect"] == "deny" and r["capability"] == "shell" for m in r["match"]]
        for cmd in ("gh pr comment*", "gh pr review*", "gh pr merge*", "gh api * -X *", "*pr_review.py post*", "*pr_review.py render*", "git push*"):
            self.assertIn(cmd, deny)
        self.assertEqual(a["tools"], ["read", "shell"])
        self.assertIn("cmdr-pr-review/SKILL.md", a["resources"][0])
    def test_the_orchestrator_can_start_it(self):
        o = self.load("kiro-commander")
        self.assertIn("subagent/cmdr-pr-review", o["tools"])
        self.assertTrue(any("cmdr-pr-review" in r.get("match", []) for r in o["permissions"]["rules"] if r["capability"] == "subagent"))
if __name__ == "__main__":
    unittest.main()
