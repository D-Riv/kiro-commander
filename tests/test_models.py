#!/usr/bin/env python3
"""Offline test of scripts/models.py (`kc models`): the table of agents and their models, setting and resetting a model,
refusing a model kiro-cli doesn't offer, and keeping your choices when the agents are reinstalled. A fake kiro-cli; no network.
    python3 tests/test_models.py
"""
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
PACK = Path(__file__).resolve().parent.parent

LIST = """Available models (* = default):
* auto                 1.00x credits      Models chosen by task for optimal usage and consistent quality
  claude-opus-4.8      2.20x credits      Claude Opus 4.8 model with 1M context window
  claude-sonnet-4.6    1.30x credits      Claude Sonnet 4.6 model with 1M context window
  claude-haiku-4.5     0.40x credits      The latest Claude Haiku model
"""
FAKE = "#!/bin/sh\n[ \"$1 $2\" = \"chat --list-models\" ] && cat \"$KC_T/list.txt\" && exit 0\nexit 1\n"


class Base(unittest.TestCase):
    def setUp(self):
        self.t = Path(tempfile.mkdtemp())
        (self.t / "bin").mkdir()
        (self.t / "bin/kiro-cli").write_text(FAKE); (self.t / "bin/kiro-cli").chmod(0o755)
        (self.t / "list.txt").write_text(LIST)
        self.agents = self.t / "agents"; self.agents.mkdir()
        for f in (PACK / "agents").glob("*.json"):
            (self.agents / f.name).write_text(f.read_text())
        self.env = {"PATH": f"{self.t / 'bin'}:/usr/bin:/bin", "HOME": str(self.t), "KC_T": str(self.t),
                    "KIRO_AGENTS_DIR": str(self.agents), "KIRO_COMMANDER_HOME": str(self.t / "kc")}
        os.environ.update(self.env)
        sys.path.insert(0, str(PACK / "scripts"))
        import importlib
        import config_paths
        importlib.reload(config_paths)
        import models
        importlib.reload(models)
        self.M = models

    def cli(self, *args):
        return subprocess.run([sys.executable, str(PACK / "scripts/models.py"), *args], capture_output=True, text=True, env=self.env)

    def model_of(self, agent):
        return json.loads((self.agents / f"{agent}.json").read_text()).get("model")


class Models(Base):
    def test_every_shipped_agent_is_in_the_table(self):
        shipped = sorted(f.stem for f in (PACK / "agents").glob("*.json"))
        self.assertEqual(sorted(a[0] for a in self.M.AGENTS), shipped)
        import doctor
        self.assertEqual(sorted(doctor.AGENTS), shipped)

    def test_the_list_parses_kiro_cli_with_credits_and_the_default(self):
        got = self.M.available()
        self.assertEqual([(m["id"], m["credits"], m["default"]) for m in got],
                         [("auto", 1.0, True), ("claude-opus-4.8", 2.2, False), ("claude-sonnet-4.6", 1.3, False), ("claude-haiku-4.5", 0.4, False)])

    def test_the_table_shows_each_agent_its_model_and_cost(self):
        out = self.cli("--list").stdout
        self.assertIn("Kiro's default (auto)", out)
        self.assertIn("QA", out)
        self.assertIn("1.00x", out)
        self.cli("set", "qa", "claude-haiku-4.5")
        out = self.cli("--list").stdout
        qa = next(l for l in out.splitlines() if l.strip().startswith("QA"))
        self.assertIn("claude-haiku-4.5", qa)
        self.assertIn("0.40x", qa)

    def test_set_writes_the_agent_and_the_saved_choice_and_reset_removes_both(self):
        r = self.cli("set", "review", "claude-opus-4.8")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.model_of("cmdr-review"), "claude-opus-4.8")
        self.assertEqual(json.loads((self.t / "kc/models.json").read_text()), {"cmdr-review": "claude-opus-4.8"})
        self.assertEqual(self.cli("set", "cmdr-build", "claude-sonnet-4.6").returncode, 0)  # the full name works too
        self.cli("reset", "review")
        self.assertIsNone(self.model_of("cmdr-review"))
        self.assertEqual(json.loads((self.t / "kc/models.json").read_text()), {"cmdr-build": "claude-sonnet-4.6"})
        self.cli("reset", "all")
        self.assertIsNone(self.model_of("cmdr-build"))

    def test_an_unknown_model_or_agent_is_refused_with_help(self):
        r = self.cli("set", "qa", "claude-haiku")
        self.assertEqual(r.returncode, 2)
        self.assertIn("Did you mean: claude-haiku-4.5", r.stderr)
        self.assertIsNone(self.model_of("cmdr-qa"))
        r = self.cli("set", "tester", "auto")
        self.assertEqual(r.returncode, 2)
        self.assertIn("orchestrator, build, review, security, qa, audit, plugin-qa, pr-apply, pr-chat, pr-review", r.stderr)

    def test_without_a_model_list_the_name_is_taken_but_said_unchecked(self):
        (self.t / "list.txt").write_text("")
        r = self.cli("set", "qa", "some-new-model")
        self.assertEqual(r.returncode, 0)
        self.assertIn("wasn't checked", r.stdout)

    def test_a_set_model_validates_with_kiro_cli_schema_and_keeps_the_rest_of_the_file(self):
        before = json.loads((self.agents / "cmdr-qa.json").read_text())
        self.cli("set", "qa", "claude-haiku-4.5")
        after = json.loads((self.agents / "cmdr-qa.json").read_text())
        after.pop("model")
        self.assertEqual(after, before)


class Reinstall(Base):
    def test_kc_update_keeps_your_choices_and_does_not_back_up_over_them(self):
        self.cli("set", "qa", "claude-haiku-4.5")
        r = subprocess.run(["bash", str(PACK / "install.sh"), str(self.t / "skills")], capture_output=True, text=True,
                           env={**self.env, "KC_ADD_SHORTCUT": "no", "KC_RC": str(self.t / "rc")})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.model_of("cmdr-qa"), "claude-haiku-4.5")
        self.assertIn("models: your choices re-applied (cmdr-qa=claude-haiku-4.5)", r.stdout)
        self.assertFalse(list(self.agents.glob("cmdr-qa.json.bak.*")), "a kc models choice was treated as an edit")

    def test_same_ignores_only_the_model(self):
        a, b = self.agents / "cmdr-qa.json", self.t / "b.json"
        d = json.loads(a.read_text()); d["model"] = "x"; b.write_text(json.dumps(d))
        self.assertTrue(self.M.same(a, b))
        d["prompt"] += " edited"; b.write_text(json.dumps(d))
        self.assertFalse(self.M.same(a, b))

    def test_doctor_does_not_call_a_chosen_model_an_edit(self):
        import doctor
        self.cli("set", "qa", "claude-haiku-4.5")
        rows = doctor.check_agents(PACK, self.agents)
        qa = next(r for r in rows if r[1] == "agent cmdr-qa")
        self.assertNotIn("differs", qa[2])


class Menu(Base):
    def run_menu(self, *answers):
        answers = list(answers)
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = self.M.menu(read=lambda p: answers.pop(0) if answers else "")
        return code, buf.getvalue()

    def test_pick_an_agent_then_a_model_cheapest_first(self):
        qa = str([a[0] for a in self.M.AGENTS].index("cmdr-qa") + 1)
        code, out = self.run_menu(qa, "1", "")  # model 1 is the cheapest
        self.assertEqual(code, 0)
        self.assertEqual(self.model_of("cmdr-qa"), "claude-haiku-4.5")
        self.assertIn("cmdr-qa now uses claude-haiku-4.5", out)
        self.assertIn("a mid-range model is often enough", out)  # the advice for that agent is shown

    def test_zero_resets_enter_keeps_and_a_bad_number_is_said(self):
        qa = str([a[0] for a in self.M.AGENTS].index("cmdr-qa") + 1)
        self.run_menu(qa, "1", "")
        self.run_menu(qa, "", "")
        self.assertEqual(self.model_of("cmdr-qa"), "claude-haiku-4.5")
        self.run_menu(qa, "0", "")
        self.assertIsNone(self.model_of("cmdr-qa"))
        _, out = self.run_menu("99", "")
        self.assertIn("isn't one of", out)

    def test_kc_models_is_wired_and_listed(self):
        self.assertIn('models) shift; exec python3 "$PACK/scripts/models.py"', (PACK / "scripts/kc.sh").read_text())
        import commands
        self.assertIn("kc models", [c[0] for c in commands.flat()])


if __name__ == "__main__":
    unittest.main()
