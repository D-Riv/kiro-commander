#!/usr/bin/env python3
"""Offline test that everything the pipeline writes for a person reads cleanly on GitHub: the linter itself, every producer's output
run through it (no errors, no warnings), note.py's single comment shape, and board.py refusing a comment GitHub would break.
    python3 tests/test_markdown.py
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
import intake  # noqa: E402
import md_lint as L  # noqa: E402
import note  # noqa: E402
import plan  # noqa: E402
import pr_review_comment as C  # noqa: E402

STORY = "As an editor, I want to add this so that pages stay current"


class Linter(unittest.TestCase):
    def errs(self, text):
        return L.lint(text)["errors"]

    def warns(self, text):
        return L.lint(text)["warnings"]

    def test_clean_markdown_has_no_findings(self):
        text = "## Title\n\nSome text.\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n- one\n- two\n\n```json\n{}\n```\n\n<details><summary>x</summary>\n\ntext\n\n</details>\n"
        self.assertEqual(L.lint(text), {"errors": [], "warnings": []})

    def test_an_unclosed_code_block_is_an_error(self):
        self.assertTrue(any("never closed" in e for e in self.errs("## T\n\n```json\n{}\n")))
        self.assertEqual(self.errs("````text\n```\ninner\n```\n````\n"), [])  # a longer fence holds shorter ones

    def test_a_table_row_with_the_wrong_number_of_cells_is_an_error(self):
        e = self.errs("| a | b |\n|---|---|\n| 1 | 2 | 3 |\n")
        self.assertTrue(any("3 cells but the header has 2" in x for x in e), e)
        self.assertTrue(any("no header" in x for x in self.errs("| 1 | 2 |\n| 3 | 4 |\n")))
        self.assertTrue(any("separator row has" in x for x in self.errs("| a | b |\n|---|\n| 1 | 2 |\n")))

    def test_only_an_escaped_pipe_stays_inside_a_cell_even_inside_backticks(self):
        self.assertEqual(self.errs("| a | b |\n|---|---|\n| `x \\| y` | 2 |\n| one \\| two | 3 |\n"), [])
        self.assertTrue(self.errs("| a | b |\n|---|---|\n| `x | y` | 2 |\n"))

    def test_html_that_github_strips_or_that_could_run_is_an_error(self):
        for bad in ("<script>alert(1)</script>", "<iframe src=x></iframe>", "<style>a{}</style>", "<div>x</div>", '<a href="javascript:alert(1)">x</a>', '<img src=x onerror=alert(1)>'):
            with self.subTest(bad):
                self.assertTrue(self.errs(f"## T\n\n{bad}\n"), bad)
        self.assertEqual(self.errs("## T\n\n<details><summary>x</summary>\n\n<img src=\"https://x/y.png\" width=\"200\"><br>\n\n</details>\n<!-- kc-note -->\n"), [])
        self.assertEqual(self.errs("`<div>` in code is fine, and so is\n\n```html\n<div>x</div>\n```\n"), [])

    def test_a_body_over_githubs_limit_is_an_error(self):
        self.assertTrue(any("65,536" in e for e in self.errs("x" * 66000)))

    def test_run_together_blocks_and_skipped_levels_are_warnings(self):
        for text, want in (("text\n## Heading\n", "heading runs on"), ("text\n| a | b |\n|---|---|\n| 1 | 2 |\n", "table runs on"),
                           ("text\n- item\n", "list runs on"), ("text\n```\ncode\n```\n", "code block runs on"),
                           ("## A\n\n#### B\n", "jumps from level 2 to 4"), ("# A\n\n# B\n", "top-level"),
                           ("a → b → c → d\n", "arrows"), (f"| a |\n|---|\n| {'x' * 400} |\n", "table cell")):
            with self.subTest(want):
                self.assertTrue(any(want in w for w in self.warns(text)), (text, self.warns(text)))

    def test_the_cli_exit_codes(self):
        run = lambda text, *a: subprocess.run([sys.executable, str(PACK / "scripts/md_lint.py"), "check", *a], input=text, capture_output=True, text=True)
        self.assertEqual(run("## ok\n").returncode, 0)
        self.assertEqual(run("```\nx\n").returncode, 1)
        self.assertEqual(run("text\n## h\n").returncode, 0)
        self.assertEqual(run("text\n## h\n", "--strict").returncode, 1)


R = [{"repo": "o/strapi", "role": "strapi", "branch": "feature-x-1-dr", "worktree": "/w/s", "pr": 4, "head": "a" * 40},
     {"repo": "o/fe", "role": "frontend", "branch": "feature-x-1-dr", "worktree": "/w/f", "pr": 9, "head": "b" * 40}]
BASE = {"v": 1, "item_id": "1", "at": "2026-05-01T10:00:00+00:00"}
FINDINGS = [{"id": "R1", "severity": "must", "file": "a/b.go:3", "issue": "Missing populate | on home", "why": "never loads", "fix": "add it"},
            {"id": "R2", "severity": "should", "file": "c.ts:9", "issue": "no test"}, {"id": "R3", "severity": "suggestion", "file": "d.ts:1", "issue": "rename"}]
HANDOFFS = {
    "build": {"from": "build", "to": "review", "summary": "built", "tenant": "aplus", "repos": R, "gates": [{"cmd": "go test ./...", "result": "pass"}, {"cmd": "npm run lint", "result": "skipped", "note": "n/a"}], "unverified": ["live round trip"]},
    "bounce": {"from": "review", "to": "build", "result": "bounced", "score": 3, "summary": "fix", "repos": R, "story": "gap", "findings": FINDINGS,
               "repo_scores": [{"repo": "o/strapi", "score": 5}, {"repo": "o/fe", "score": 3}]},
    "approved": {"from": "review", "to": "qa", "result": "approved", "score": 5, "summary": "ok", "repos": R, "story": "met", "findings": [FINDINGS[2]],
                 "repo_scores": [{"repo": "o/strapi", "score": 5}, {"repo": "o/fe", "score": 5}]},
    "qa_pass": {"from": "qa", "to": "human", "result": "pass", "summary": "ok", "repos": R, "local_tests": "npm run test:e2e", "unverified": ["x"],
                "acs": [{"ac": "adds it", "result": "pass", "evidence": ["https://github.com/o/fe/raw/abc/1/x.png"]}],
                "variants": {"fields": [{"field": "type", "kind": "enum", "values": ["Dark", "Light"], "missing": [], "waived": {}, "admin_shot": True}]},
                "e2e_pr": {"repo": "o/fe", "pr": 10, "branch": "e2e-x-1-dr"}},
    "qa_fail": {"from": "qa", "to": "build", "result": "fail", "summary": "bad", "repos": R,
                "acs": [{"ac": "renders | fast", "result": "fail", "expected": "visible", "actual": "blank", "repro": "e2e.ts:40"}, {"ac": "dark", "result": "pass"}]},
    "blocked": {"from": "review", "to": "human", "result": "blocked", "summary": "the PR keeps changing"},
}


class Producers(unittest.TestCase):
    def clean(self, name, text):
        res = L.lint(text)
        self.assertEqual(res, {"errors": [], "warnings": []}, f"{name}: {L.report(res)}\n{text[:600]}")

    def test_every_lane_handoff_reads_cleanly(self):
        for name, p in HANDOFFS.items():
            with self.subTest(name):
                self.clean(name, handoff.render({**BASE, **p}))

    def test_the_plan_the_person_must_answer_reads_cleanly(self):
        body = "## Summary\nAdds it.\n\n## Where it goes\n- `api::page.page` → dynamic zone `sections`\n\n## Strapi schema\n| field | type |\n|---|---|\n| title | string |\n\n## Risks\nNone."
        self.clean("plan", plan.wrap(body, 1))
        self.clean("plan 3", plan.wrap("## What changed\n> reason\n\n" + body, 3))

    def test_every_ticket_the_intake_drafts_reads_cleanly(self):
        r = {"tenant": "aplus,primax", "component": "FeatureCards", "source": "storybook-app/src/components/molecules/x/FeatureCards/"}
        for kind in ("static", "collection", "search", "filter"):
            with self.subTest(kind):
                self.clean(f"create {kind}", intake.draft(r, ["Extra criterion"], kind, STORY)["body"])
        found = {"component": "ComparisonBox", "consumers": ["aplus", "primax"], "layers": {"strapi": ["x"], "bff": [], "frontends": {"aplus": {"files": ["f"]}, "primax": {"files": []}}}}
        self.clean("update", intake.draft_update("ComparisonBox", "aplus", "add a footnote", ["It hides when empty"], found, "collection", STORY)["body"])

    def test_the_review_comment_for_a_prs_first_and_later_rounds_reads_cleanly(self):
        ctx = {"repo": "o/fe", "base": "dev", "changed_files": 3, "additions": 40, "deletions": 2}
        p1 = {"head": "a1b2c3d4e5", "summary": "Adds search.", "score": 3, "verification": [{"cmd": "npm test", "result": "fail", "note": "1 failing"}],
              "findings": [{"id": "R1", "severity": "must", "file": "src/a.ts:12", "issue": "unescaped | query", "why": "breaks", "suggestion": "encode it"},
                           {"severity": "suggestion", "file": "src/b.ts:3-9", "issue": "rename"}],
              "questions": ["Is the debounce intended?"], "looks_good": ["clear split"], "not_checked": ["browser"]}
        s1 = C.merge(p1, None)
        self.clean("round 1", C.render(p1, s1, ctx))
        p2 = {"head": "f6e5d4c3b2", "summary": "Mostly fixed.", "previous": [{"id": "R1", "status": "fixed", "note": "escaped in 9f3c2"}, {"id": "R2", "status": "open", "note": "still no test"}],
              "findings": [{"severity": "must", "file": "src/c.ts:1", "issue": "new problem"}]}
        s2 = C.merge(p2, s1)
        self.clean("round 2", C.render(p2, s2, {**ctx, "since": {"commits": 2, "files": 1}}))
        self.clean("round 2 earlier comment ticked", C.mark_updated(C.render(p1, s1, ctx), s2, "https://github.com/o/fe/pull/1#issuecomment-2"))


class Notes(unittest.TestCase):
    def test_every_kind_has_the_same_shape_and_reads_cleanly(self):
        for kind in note.KINDS:
            with self.subTest(kind):
                text = note.render(kind, "7", "Strapi did not start", "It never answered.", "Fix the cause, then run again.", ["worktree: /w/s"], "line 1\nline 2")
                self.assertEqual(L.lint(text), {"errors": [], "warnings": []}, L.report(L.lint(text)))
                self.assertTrue(text.startswith(f"## {note.KINDS[kind][0]} {note.KINDS[kind][1]}: Strapi did not start\n\n> It never answered.\n\n**What to do:** Fix the cause"))
                self.assertIn(f"<sub>kc-note {kind} · ticket #7 · ", text)

    def test_a_parked_ticket_must_say_what_happened_and_what_to_do(self):
        for kind in ("blocked", "capped"):
            for missing in ("why", "nxt"):
                with self.subTest(kind + missing):
                    args = {"why": "w", "nxt": "n", missing: None}
                    with self.assertRaises(note.NoteError):
                        note.render(kind, "1", "t", **args)
        self.assertIn("## ℹ️ Note: just so you know", note.render("info", "1", "just so you know"))

    def test_the_text_is_kept_short_and_single_line(self):
        self.assertIn("> a b c", note.render("info", "1", "t", "a\n b\tc"))
        for kw in ({"title": "x" * 91}, {"why": "x" * 301}):
            with self.assertRaises(note.NoteError):
                note.render("blocked", "1", **{"title": "t", "why": "w", "nxt": "n", **kw})
        with self.assertRaises(note.NoteError):
            note.render("info", "1", "t", details=["x"] * 9)
        with self.assertRaisesRegex(note.NoteError, "--kind"):
            note.render("urgent", "1", "t")

    def test_a_note_with_html_github_would_strip_is_refused(self):
        with self.assertRaisesRegex(note.NoteError, "would not render"):
            note.render("info", "1", "t", why="see <script>alert(1)</script>")

    def test_tokens_in_a_log_are_masked_and_only_the_tail_is_kept(self):
        log = "\n".join([f"line {i}" for i in range(100)] + ["npm_" + "a" * 30, "token=abc123", "Authorization: Bearer abcdef", "ghp_" + "b" * 30, "_authToken=zzz"])
        text = note.render("blocked", "1", "t", "w", "n", log=log)
        for secret in ("a" * 30, "abc123", "abcdef", "b" * 30, "zzz"):
            self.assertNotIn(secret, text)
        self.assertNotIn("line 10\n", text)
        self.assertIn("line 99", text)
        self.assertIn("Last 40 log lines", text)

    def test_a_log_with_backticks_cannot_close_its_own_block(self):
        text = note.render("blocked", "1", "t", "w", "n", log="```\nescape attempt\n```\n## fake heading")
        self.assertEqual(L.lint(text)["errors"], [])
        self.assertIn("````text", text)

    def test_the_cli_posts_through_the_board(self):
        t = tempfile.mkdtemp()
        b = Path(t, "bin"); b.mkdir()
        (b / "gh").write_text('#!/usr/bin/env python3\nimport json,os,sys\na=sys.argv[1:]\nif a[:2]==["issue","comment"]:\n    open(os.path.join(os.environ["KC_T"],"posted"),"w").write(a[a.index("--body")+1]); sys.exit(0)\nsys.exit("fake gh: "+" ".join(a))\n')
        (b / "gh").chmod(0o755)
        cfg = Path(t, "cfg.json"); cfg.write_text(json.dumps({"provider": "github", "repo": "o/board", "labels": {}}))
        env = dict(os.environ, PATH=f"{b}:{os.environ['PATH']}", KC_T=t)
        r = subprocess.run([sys.executable, str(PACK / "scripts/note.py"), "--config", str(cfg), "post", "7", "--kind", "stopped", "--title", "stopped mid-flight",
                            "--why", "run stopped", "--next", "run again"], capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("## ⏸ Stopped: stopped mid-flight", Path(t, "posted").read_text())
        bad = subprocess.run([sys.executable, str(PACK / "scripts/note.py"), "--config", str(cfg), "post", "7", "--kind", "blocked", "--title", "t"], capture_output=True, text=True, env=env)
        self.assertEqual(bad.returncode, 2)
        self.assertIn("--why is required", bad.stderr)


class BoardGate(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp()
        b = Path(self.t, "bin"); b.mkdir()
        (b / "gh").write_text('#!/usr/bin/env python3\nimport os,sys\na=sys.argv[1:]\nif a[:2]==["issue","comment"]:\n    open(os.path.join(os.environ["KC_T"],"posted"),"w").write(a[a.index("--body")+1]); sys.exit(0)\nsys.exit("fake gh: "+" ".join(a))\n')
        (b / "gh").chmod(0o755)
        self.cfg = Path(self.t, "cfg.json"); self.cfg.write_text(json.dumps({"provider": "github", "repo": "o/board", "labels": {}}))
        self.env = dict(os.environ, PATH=f"{b}:{os.environ['PATH']}", KC_T=self.t)

    def comment(self, body):
        return subprocess.run([sys.executable, str(PACK / "scripts/board.py"), "--config", str(self.cfg), "comment", "7", body], capture_output=True, text=True, env=self.env)

    def test_a_comment_github_would_break_is_refused_and_nothing_is_posted(self):
        r = self.comment("| a | b |\n|---|---|\n| 1 | 2 | 3 |\n")
        self.assertEqual(r.returncode, 2)
        self.assertIn("comment refused", r.stderr)
        self.assertIn("3 cells but the header has 2", r.stderr)
        self.assertFalse(Path(self.t, "posted").exists())
        self.assertEqual(self.comment("```\nnever closed").returncode, 2)

    def test_a_clean_comment_and_the_one_word_approval_go_through(self):
        for body in ("approved", "## ✅ Fine\n\n- one\n- two\n"):
            with self.subTest(body):
                self.assertEqual(self.comment(body).returncode, 0)
        self.assertEqual(Path(self.t, "posted").read_text(), "## ✅ Fine\n\n- one\n- two\n")


if __name__ == "__main__":
    unittest.main()
