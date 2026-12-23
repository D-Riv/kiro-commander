#!/usr/bin/env python3
"""Offline test of scripts/audit_smoke.py: finding the Playwright runner, running the generic spec against a stack, telling a regression
from a failure that was already there, and never leaking the password. A fake `playwright` stands in for the browser run.
    python3 tests/test_audit_smoke.py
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
import audit_smoke as S  # noqa: E402
ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
FAKE = '''#!/usr/bin/env python3
import json, os, sys
out = os.environ["KC_SMOKE_OUT"]
mode = os.environ.get("FAKE_MODE", "pass")
st = lambda ok: {"status": "skipped" if mode == "allskip" else "passed" if ok else ("skipped" if mode == "skip" else "failed"), "error": {"message": "boom pw=" + os.environ["STRAPI_LOCAL_PASSWORD"]}}
specs = [{"title": "the admin login works", "file": "strapi-smoke.spec.ts", "tests": [{"results": [st(True)]}]},
         {"title": "every admin page reachable from the menus loads", "file": "strapi-smoke.spec.ts", "tests": [{"results": [st(mode == "pass")]}]}]
if os.path.exists(os.path.join(out, "specs", "plugin-flow.spec.ts")):
    specs.append({"title": "the plugin does its job", "file": "plugin-flow.spec.ts", "tests": [{"results": [st(mode != "flowfail" and mode != "fail")]}]})
json.dump({"suites": [{"file": "strapi-smoke.spec.ts", "specs": specs[:2], "suites": []}, {"file": "plugin-flow.spec.ts", "specs": specs[2:]}]}, open(os.path.join(out, "results.json"), "w"))
json.dump([{"url": "/admin", "status": 200, "ok": True, "problems": []}, {"url": "/admin/plugins/" + os.environ["KC_PLUGIN_IDS"], "status": 200, "ok": mode == "pass", "problems": [] if mode == "pass" else ["script error: x"]}],
          open(os.path.join(out, "pages.json"), "w"))
sys.exit(0 if mode == "pass" else 1)
'''
def make_repo(root: Path, name: str, runner: bool) -> Path:
    p = root / name
    (p / "node_modules" / "@playwright" / "test").mkdir(parents=True) if runner else p.mkdir(parents=True)
    if runner:
        b = p / "node_modules" / ".bin"
        b.mkdir()
        (b / "playwright").write_text(FAKE)
        (b / "playwright").chmod(0o755)
    subprocess.run(["git", "-C", str(p), "init", "-q", "-b", "dev"], check=True, env=ENV)
    subprocess.run(["git", "-C", str(p), "remote", "add", "origin", f"https://github.com/acme/{name}.git"], check=True, env=ENV)
    return p
class Smoke(unittest.TestCase):
    def setUp(self):
        self.t = Path(tempfile.mkdtemp())
        self.root = self.t / "ws"
        self.root.mkdir()
        make_repo(self.root, "acme-fe", runner=True)
        make_repo(self.root, "acme-be", runner=False)
        (self.root / ".kiro").mkdir()
        (self.root / ".kiro" / ".env.test").write_text("STRAPI_LOCAL_EMAIL=a@b.c\nSTRAPI_LOCAL_PASSWORD=hunter2-secret\n")
        self.home = self.t / "home"
        (self.home / "stacks" / "s1").mkdir(parents=True)
        (self.home / "stacks" / "s1" / "stack.env").write_text('KC_STRAPI_URL=http://localhost:1338\nKC_PLUGINS="a=b"\n')
        os.environ["KIRO_COMMANDER_HOME"] = str(self.home)
        self.addCleanup(os.environ.pop, "KIRO_COMMANDER_HOME", None)
        self.plugin = self.t / "pl"
        self.plugin.mkdir()
        (self.plugin / "package.json").write_text(json.dumps({"strapi": {"name": "example-plugin"}}))
    def run_smoke(self, mode="pass", name="s1", **kw):
        os.environ["FAKE_MODE"] = mode
        self.addCleanup(os.environ.pop, "FAKE_MODE", None)
        return S.run(name, self.t / f"out-{mode}", kw.get("plugins", [self.plugin]), kw.get("specs", []), self.root, 60)
    def test_the_runner_is_the_workspace_repo_that_has_playwright(self):
        self.assertEqual(S.find_runner(self.root).name, "acme-fe")
    def test_pass_writes_smoke_json_with_the_checks_and_the_plugin_id(self):
        res = self.run_smoke("pass")
        self.assertEqual(res["status"], "pass", res)
        self.assertEqual([c["result"] for c in res["checks"]], ["pass", "pass"])
        self.assertEqual(res["plugin_ids"], ["example-plugin"])
        self.assertTrue((self.t / "out-pass" / "smoke.json").is_file())
        self.assertTrue((self.t / "out-pass" / "node_modules").is_symlink(), "the runner's node_modules is linked in, nothing written to its repo")
        self.assertTrue((self.t / "out-pass" / "specs" / "strapi-helpers.ts").is_file())
    def test_a_failing_page_is_a_failed_check_and_listed(self):
        res = self.run_smoke("fail")
        self.assertEqual(res["status"], "fail")
        self.assertIn("/admin/plugins/example-plugin", [p["url"] for p in res["pages"] if not p["ok"]])
    def test_an_extra_spec_is_copied_and_run(self):
        spec = self.t / "plugin-flow.spec.ts"
        spec.write_text("// flow")
        res = self.run_smoke("pass", specs=[spec])
        self.assertIn("plugin-flow.spec.ts: the plugin does its job", [c["id"] for c in res["checks"]])
    def test_the_password_never_reaches_the_log_or_the_report(self):
        self.run_smoke("fail")
        out = self.t / "out-fail"
        for f in ("run.log", "smoke.json"):
            self.assertNotIn("hunter2-secret", (out / f).read_text())
    def test_known_problems_skipped_are_not_failures_but_an_all_skipped_run_proves_nothing(self):
        self.assertEqual(self.run_smoke("skip")["status"], "pass")
        self.assertEqual(self.run_smoke("allskip")["status"], "error")
    def test_missing_credentials_runner_or_stack_cannot_verify(self):
        (self.root / ".kiro" / ".env.test").write_text("OTHER=1\n")
        self.assertEqual(self.run_smoke("pass")["status"], "no-credentials")
        (self.root / ".kiro" / ".env.test").write_text("STRAPI_LOCAL_EMAIL=a\nSTRAPI_LOCAL_PASSWORD=b\n")
        self.assertEqual(self.run_smoke("pass", name="nope")["status"], "error")
        (self.root / "acme-fe" / "node_modules" / ".bin" / "playwright").unlink()
        self.assertEqual(self.run_smoke("pass")["status"], "no-runner")
    def test_cli_exit_codes(self):
        run = lambda mode: subprocess.run([sys.executable, str(PACK / "scripts/audit_smoke.py"), "run", "--stack", "s1", "--out", str(self.t / f"cli-{mode}"),
                                           "--plugin-dir", str(self.plugin), "--root", str(self.root)], capture_output=True, text=True,
                                          env={**os.environ, "FAKE_MODE": mode, "KIRO_COMMANDER_HOME": str(self.home)})
        self.assertEqual(run("pass").returncode, 0)
        r = run("fail")
        self.assertEqual(r.returncode, 1)
        self.assertIn('"problems"', r.stdout)
        self.assertIn("script error: x", r.stdout)
        self.assertEqual(run("allskip").returncode, 3)
    def test_plugin_id_falls_back_to_the_folder_name(self):
        self.assertEqual(S.plugin_id(self.plugin), "example-plugin")
        (self.plugin / "package.json").write_text("{}")
        self.assertEqual(S.plugin_id(self.plugin), "pl")
class Group(unittest.TestCase):
    def test_a_problem_on_every_page_is_one_entry(self):
        pages = [{"url": f"/admin/{i}", "problems": ["HTTP 500 from /p"]} for i in range(5)] + [{"url": "/admin/x", "problems": ["HTTP 500 from /p", "script error: z"]}]
        got = S.group_problems(pages)
        self.assertEqual([(g["problem"], g["pages"]) for g in got], [("HTTP 500 from /p", 6), ("script error: z", 1)])
        self.assertEqual(len(got[0]["examples"]), 3)
class Compare(unittest.TestCase):
    def smoke(self, **results):
        return {"status": "fail" if "fail" in results.values() else "pass", "checks": [{"id": k, "result": v} for k, v in results.items()], "pages": []}
    def test_regression_versus_already_failing_versus_fixed(self):
        before = self.smoke(login="pass", flow="fail", pages="pass", gone="pass")
        after = self.smoke(login="fail", flow="fail", pages="pass", extra="fail")
        res = S.compare(before, after)
        self.assertEqual(res["regressions"], ["login"])
        self.assertEqual(res["already_failing"], ["flow"])
        self.assertEqual(res["new_checks_failing"], ["extra"])
        self.assertFalse(res["ok"])
        self.assertEqual(S.compare(self.smoke(flow="fail"), self.smoke(flow="pass"))["fixed"], ["flow"])
        self.assertTrue(S.compare(self.smoke(a="pass"), self.smoke(a="pass"))["ok"])
    def test_a_page_that_broke_is_a_regression_and_an_old_problem_is_not(self):
        page = lambda url, *problems: {"url": url, "ok": not problems, "problems": list(problems)}
        before = {"status": "fail", "checks": [], "pages": [page("/admin/x"), page("/admin/y", "HTTP 500 from /p")]}
        after = {"status": "fail", "checks": [], "pages": [page("/admin/x", "script error: boom"), page("/admin/y", "HTTP 500 from /p")]}
        res = S.compare(before, after)
        self.assertEqual(res["regressions"], ["page /admin/x: script error: boom"])
        self.assertEqual(res["already_failing"], ["HTTP 500 from /p (on 1 page)"])
        worse = {"status": "fail", "checks": [], "pages": [page("/admin/x"), page("/admin/y", "HTTP 500 from /p", "script error: new")]}
        self.assertEqual(S.compare(before, worse)["regressions"], ["page /admin/y: script error: new"])
    def test_a_page_that_disappeared_is_a_regression(self):
        before = {"status": "pass", "checks": [], "pages": [{"url": "/admin/x", "ok": True, "problems": []}, {"url": "/admin/z", "ok": True, "problems": []}]}
        after = {"status": "pass", "checks": [], "pages": [{"url": "/admin/x", "ok": True, "problems": []}]}
        self.assertEqual(S.compare(before, after)["regressions"], ["page /admin/z no longer reachable"])
    def test_an_unverifiable_after_run_is_never_ok(self):
        self.assertFalse(S.compare(self.smoke(a="pass"), {"status": "no-credentials", "checks": [], "pages": []})["ok"])
if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]], verbosity=1)
