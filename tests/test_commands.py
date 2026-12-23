#!/usr/bin/env python3
"""Offline test of scripts/commands.py (`kc commands`): the list matches what kc.sh really runs, the menu runs the picked
command (asking for a url when it needs one), and the typo check uses the same list.
    python3 tests/test_commands.py
"""
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path
PACK = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PACK / "scripts"))
import commands as C  # noqa: E402

KC = (PACK / "scripts/kc.sh").read_text()


class List(unittest.TestCase):
    def test_every_command_in_the_list_is_one_kc_sh_runs(self):
        cases = re.findall(r"^\s+([a-z|\-]+)\)", KC, re.M)
        handled = {w for c in cases for w in c.split("|")}
        for cmd, _, _ in C.flat():
            word = cmd.split()[1] if len(cmd.split()) > 1 else None
            if word:
                with self.subTest(cmd):
                    self.assertIn(word, handled)

    def test_every_word_kc_sh_runs_is_in_the_list(self):
        cases = re.findall(r"^\s+([a-z|\-]+)\)", KC, re.M)
        handled = {w for c in cases for w in c.split("|")} - {"--help", "-h"}
        self.assertEqual(sorted(handled - set(C.names())), [])

    def test_each_entry_is_short_and_says_something(self):
        for cmd, needs, what in C.flat():
            with self.subTest(cmd):
                self.assertTrue(cmd.startswith("kc"))
                self.assertTrue(20 <= len(what) <= 100, what)
                self.assertTrue(what.endswith("."), what)

    def test_the_plain_list_has_no_colour_codes_and_wraps_instead_of_cutting(self):
        out = subprocess.run([sys.executable, str(PACK / "scripts/commands.py"), "--list"], capture_output=True, text=True,
                             env=dict(os.environ, COLUMNS="60")).stdout
        self.assertNotIn("\033[", out)
        self.assertNotIn("…", out)
        flat_text = " ".join(out.split())
        for cmd, _, what in C.flat():
            self.assertIn(cmd, out)
            self.assertIn(what, flat_text)  # every word of it is there, wrapped, not cut
        self.assertTrue(all(len(l) <= 60 for l in out.splitlines()), max(out.splitlines(), key=len))


SCRIPT = {"doctor": "scripts/doctor.py", "env": "scripts/env.py", "models": "scripts/models.py", "watch": "scripts/pr_watch.py",
          "audit": "scripts/audit.py", "qa": "scripts/qa.py", "commands": "scripts/commands.py", "add": "SKILL.md", "": "scripts/kc.sh"}


class Options(unittest.TestCase):
    def test_every_option_belongs_to_a_listed_command_and_is_short(self):
        listed = {c for c, _, _ in C.flat()}
        for cmd, variants in C.VARIANTS.items():
            self.assertIn(cmd, listed)
            for usage, what in variants:
                with self.subTest(usage):
                    self.assertTrue(usage.startswith(cmd + " "), usage)
                    self.assertTrue(20 <= len(what) <= 100 and what.endswith("."), what)

    def test_every_option_word_is_one_the_script_really_takes(self):
        for cmd, variants in C.VARIANTS.items():
            word = cmd.split()[1] if len(cmd.split()) > 1 else ""
            text = (PACK / SCRIPT[word]).read_text()
            for usage, _ in variants:
                literal = [t for t in C.TOKEN.findall(usage)[2 if word else 1:] if not C.PLACEHOLDER.match(t)]
                for t in literal:
                    with self.subTest(usage=usage, word=t):
                        self.assertIn(t, text)

    def test_the_options_are_shown_under_their_command_with_letters_in_the_menu(self):
        plain = C.render(False, False)
        self.assertIn("kc env list", plain)
        self.assertLess(plain.index("kc env  "), plain.index("kc env list"))
        self.assertLess(plain.index("kc env unset NAME"), plain.index("kc onboard"))
        numbered = C.render(True, False)
        self.assertRegex(numbered, r"\n\s+a\. kc env list\s")
        self.assertRegex(numbered, r"\n\s+c\. kc env unset NAME\s")

    def test_a_narrow_terminal_puts_the_explanation_underneath_and_never_overflows(self):
        out = subprocess.run([sys.executable, str(PACK / "scripts/commands.py"), "--list"], capture_output=True, text=True,
                             env=dict(os.environ, COLUMNS="50")).stdout
        self.assertTrue(all(len(l) <= 50 for l in out.splitlines()), max(out.splitlines(), key=len))
        self.assertIn("kc watch --interval SECONDS", out)


class Menu(unittest.TestCase):
    def pick(self, *answers):
        ran, answers = [], list(answers)
        out = subprocess.run  # silence: the menu prints the list
        import io
        from contextlib import redirect_stdout
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = C.menu(read=lambda prompt: answers.pop(0), run=ran.append)
        return code, ran, buf.getvalue()

    def test_a_number_runs_that_command_through_kc_sh(self):
        code, ran, out = self.pick(str([c for c, _, _ in C.flat()].index("kc status") + 1))
        self.assertEqual(code, 0)
        self.assertEqual(ran, [["bash", str(PACK / "scripts/kc.sh"), "status"]])
        self.assertIn("→ kc status", out)

    def test_a_command_that_needs_a_url_asks_for_it(self):
        n = str([c for c, _, _ in C.flat()].index("kc review") + 1)
        code, ran, _ = self.pick(n, "https://github.com/o/r/pull/1")
        self.assertEqual(ran, [["bash", str(PACK / "scripts/kc.sh"), "review", "https://github.com/o/r/pull/1"]])
        code, ran, out = self.pick(n, "")
        self.assertEqual((code, ran), (2, []))
        self.assertIn("needs the PR url", out)

    def test_an_optional_input_can_be_left_empty_and_subcommands_keep_their_word(self):
        names = [c for c, _, _ in C.flat()]
        _, ran, _ = self.pick(str(names.index("kc add") + 1), "")
        self.assertEqual(ran, [["bash", str(PACK / "scripts/kc.sh"), "add"]])

    def test_a_number_and_letter_runs_that_option_asking_for_what_it_needs(self):
        names = [c for c, _, _ in C.flat()]
        env = str(names.index("kc env") + 1)
        _, ran, out = self.pick(env + "a")
        self.assertEqual(ran, [["bash", str(PACK / "scripts/kc.sh"), "env", "list"]])
        self.assertIn("→ kc env list", out)
        _, ran, _ = self.pick(env + "B", "FONTAWESOME_NPM_TOKEN")
        self.assertEqual(ran, [["bash", str(PACK / "scripts/kc.sh"), "env", "set", "FONTAWESOME_NPM_TOKEN"]])
        models = str(names.index("kc models") + 1)
        _, ran, _ = self.pick(models + "b", "qa", "claude-haiku-4.5")
        self.assertEqual(ran, [["bash", str(PACK / "scripts/kc.sh"), "models", "set", "qa", "claude-haiku-4.5"]])

    def test_an_empty_answer_a_missing_letter_and_a_command_without_options(self):
        names = [c for c, _, _ in C.flat()]
        code, ran, out = self.pick(str(names.index("kc env") + 1) + "b", "")
        self.assertEqual((code, ran), (2, []))
        self.assertIn("needs name", out)
        code, ran, out = self.pick(str(names.index("kc env") + 1) + "z")
        self.assertEqual((code, ran), (2, []))
        self.assertIn("has no option z", out)
        code, ran, out = self.pick(str(names.index("kc run") + 1) + "a")
        self.assertIn("has no other options", out)

    def test_enter_quits_and_a_bad_number_is_said(self):
        self.assertEqual(self.pick("")[:2], (0, []))
        code, ran, out = self.pick("99")
        self.assertEqual((code, ran), (2, []))
        self.assertIn("isn't one of", out)
        self.assertEqual(self.pick("abc")[:2], (2, []))


class Kc(unittest.TestCase):
    def kc(self, *args):
        return subprocess.run(["bash", str(PACK / "scripts/kc.sh"), *args], capture_output=True, text=True, stdin=subprocess.DEVNULL,
                              env=dict(os.environ, PATH=f"/nonexistent:{os.environ['PATH']}"))

    def test_kc_commands_and_kc_help_print_the_list(self):
        for word in ("commands", "help", "--help"):
            with self.subTest(word):
                r = self.kc(word)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertIn("kiro-commander commands", r.stdout)
                self.assertIn("kc review", r.stdout)

    def test_a_typo_suggests_the_command_and_points_at_the_list(self):
        r = self.kc("comands")
        self.assertEqual(r.returncode, 2)
        self.assertIn("Did you mean: kc commands ?", r.stderr)
        self.assertIn("kc commands lists them all", r.stderr)
        self.assertIn("Did you mean: kc rereview ?", self.kc("rereveiw").stderr)


if __name__ == "__main__":
    unittest.main()
