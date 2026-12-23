#!/usr/bin/env python3
"""Offline test of scripts/pr_lint.py against the pack's own PR template.
    python3 tests/test_pr_lint.py
"""
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PACK = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PACK / "scripts"))
import pr_lint  # noqa: E402

CHECKLIST = "\n".join(f"- [ ] item {i}" for i in range(11))
GOOD = f"""## 📋 Summary
Adds ComparisonBox to the Tenant One frontend.
## 🧩 What Changed
- Added: `ComparisonBox` section renderer
## 🧪 How to Test
1. Open `/kc-e2e-comparison-box`
## 📂 Affected Files / Areas
- `src/components/sections/ComparisonBox.tsx`
## 📍 Related Pull Request, Issues, or Tickets
- Refs https://github.com/acme/board/issues/25
## ✅ Checklist
{CHECKLIST}
"""
TITLE, BRANCH = "feat(frontend): render ComparisonBox section", "feature-comparison-box-25-dr"


def replace(body, old, new):
    assert old in body, old
    return body.replace(old, new, 1)


class Lint(unittest.TestCase):
    def test_a_good_pr_is_clean(self):
        self.assertEqual(pr_lint.lint(TITLE, GOOD, BRANCH, 'dr'), [])

    def test_the_pack_template_itself_has_the_six_sections_and_eleven_items(self):
        tpl = (PACK / "references/pr-template.md").read_text()
        for name in pr_lint.SECTIONS:
            self.assertIn(f"## {name}", tpl)
        self.assertEqual(len(re.findall(r"^- \[ \] ", tpl, re.M)), 11)

    def test_problems(self):
        cases = [
            ("empty title", ("", GOOD, BRANCH), "title is empty"),
            ("long title", ("x" * 71, GOOD, BRANCH), "71 characters"),
            ("title period", ("Add a thing.", GOOD, BRANCH), "ends with a period"),
            ("slash branch", (TITLE, GOOD, "feature/x-dr"), "never '/'"),
            ("missing initials", (TITLE, GOOD, "feature-x"), "end in your initials '-dr'"),
            ("someone else's initials", (TITLE, GOOD, "feature-x-ab"), "end in your initials '-dr'"),
            ("missing section", (TITLE, replace(GOOD, "## 🧪 How to Test\n1. Open `/kc-e2e-comparison-box`\n", ""), BRANCH), "missing the '## 🧪 How to Test'"),
            ("empty section", (TITLE, replace(GOOD, "- `src/components/sections/ComparisonBox.tsx`", ""), BRANCH), "'📂 Affected Files / Areas' is empty"),
            ("out of order", (TITLE, replace(replace(GOOD, "## 📋 Summary", "## ZZ"), "## ✅ Checklist", "## 📋 Summary") , BRANCH), "out of order"),
            ("related has no reference", (TITLE, replace(GOOD, "- Refs https://github.com/acme/board/issues/25", "- see the ticket"), BRANCH), "must reference the ticket"),
            ("short checklist", (TITLE, replace(GOOD, "- [ ] item 10", ""), BRANCH), "10 items"),
            ("unclosed code block", (TITLE, GOOD + "\n```bash\nnpm test\n", BRANCH), "would not render on GitHub"),
            ("broken table", (TITLE, GOOD + "\n| a | b |\n|---|---|\n| 1 | 2 | 3 |\n", BRANCH), "cells but the header has"),
            ("placeholder left", (TITLE, replace(GOOD, "Adds ComparisonBox", "Briefly explain what this PR does. Adds ComparisonBox"), BRANCH), "placeholder left"),
        ]
        for name, args, want in cases:
            with self.subTest(name):
                self.assertTrue(any(want in p for p in pr_lint.lint(*args, 'dr')), pr_lint.lint(*args, 'dr'))

    def test_ticked_boxes_count_as_items(self):
        self.assertEqual(pr_lint.lint(TITLE, GOOD.replace("- [ ] item 1", "- [x] item 1"), BRANCH), [])

    def test_cli_exit_codes(self):
        f = Path(tempfile.mkdtemp(), "body.md"); f.write_text(GOOD)
        run = lambda *a: subprocess.run([sys.executable, str(PACK / "scripts/pr_lint.py"), *a], capture_output=True, text=True, env=dict(os.environ, KC_INITIALS="dr"))
        ok = run("--title", TITLE, "--body-file", str(f), "--branch", BRANCH)
        self.assertEqual(ok.returncode, 0, ok.stdout)
        bad = run("--title", TITLE, "--body-file", str(f), "--branch", "feature/x")
        self.assertEqual(bad.returncode, 1)
        self.assertIn("✗", bad.stdout)

    def test_pr_mode_reads_through_gh(self):
        t = Path(tempfile.mkdtemp()); (t / "bin").mkdir()
        (t / "bin/gh").write_text('#!/usr/bin/env python3\nimport json,os\nprint(json.dumps({"title":os.environ["T"],"body":os.environ["B"],"headRefName":os.environ["H"]}))\n')
        (t / "bin/gh").chmod(0o755)
        def run(branch):
            env = dict(os.environ, PATH=f"{t}/bin:{os.environ['PATH']}", T=TITLE, B=GOOD, H=branch, KC_INITIALS="dr")
            return subprocess.run([sys.executable, str(PACK / "scripts/pr_lint.py"), "--pr", "26", "--repo", "a/b"], capture_output=True, text=True, env=env)
        self.assertEqual(run(BRANCH).returncode, 0)
        self.assertEqual(run("bad/branch").returncode, 1)
        self.assertEqual(run("feature-x-ab").returncode, 1)  # another person's initials


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]], verbosity=1)
