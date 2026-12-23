#!/usr/bin/env python3
"""Offline test of scripts/preflight.py: repo sync safety, secrets, exit codes.
Throwaway repos with local bare origins (dressed up as GitHub URLs); a fake `gh`.
    python3 tests/test_preflight.py
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PACK = Path(__file__).resolve().parent.parent
GIT_ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}


def g(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True, env=GIT_ENV).stdout.strip()


class Preflight(unittest.TestCase):
    def setUp(self):
        self.t = Path(tempfile.mkdtemp())
        self.ws = self.t / "ws"; self.ws.mkdir()
        (self.ws / ".kiro").mkdir()
        bin_ = self.t / "bin"; bin_.mkdir()
        (bin_ / "gh").write_text("#!/usr/bin/env bash\nexit 0\n"); (bin_ / "gh").chmod(0o755)
        self.env = {**GIT_ENV, "PATH": f"{bin_}:{os.environ['PATH']}", "KIRO_COMMANDER_HOME": str(self.t / "home")}
        self.env.pop("KC_TEST_SECRET", None)

    def make(self, name, branches=("dev", "main")):
        """A bare origin with `branches`, cloned into the workspace as `name`; then origin gets one
        more commit on each branch, so the clone is 1 behind."""
        bare = self.t / f"{name}.git"
        seed = self.t / f"{name}-seed"
        g(self.t, "init", "-q", "--bare", "-b", branches[0], str(bare))
        g(self.t, "init", "-q", "-b", branches[0], str(seed))
        (seed / "f.txt").write_text("base\n"); g(seed, "add", "-A"); g(seed, "commit", "-q", "-m", "base")
        for b in branches[1:]:
            g(seed, "branch", b)
        g(seed, "remote", "add", "origin", str(bare)); g(seed, "push", "-q", "origin", *branches)
        url = f"git@github.com:acme/{name}.git"
        clone = self.ws / name
        g(self.t, "clone", "-q", str(bare), str(clone))
        g(clone, "config", f"url.{bare}.insteadOf", url); g(clone, "remote", "set-url", "origin", url)
        for b in branches:
            g(seed, "checkout", "-q", b); (seed / f"{b}.txt").write_text("new\n")
            g(seed, "add", "-A"); g(seed, "commit", "-q", "-m", f"new on {b}"); g(seed, "push", "-q", "origin", b)
        return clone

    def run_pf(self, *args):
        r = subprocess.run([sys.executable, str(PACK / "scripts/preflight.py"), "--root", str(self.ws), "--json", *args],
                           capture_output=True, text=True, env=self.env)
        return r.returncode, json.loads(r.stdout or "{}"), r.stderr

    def repo_row(self, rep, name):
        return next(r for r in rep["repos"] if r["repo"] == name)

    def test_sync_rules(self):
        clean = self.make("clean"); g(clean, "switch", "-q", "-c", "feature-x")
        (clean / "untracked.txt").write_text("keep me\n")
        dirty = self.make("dirty"); g(dirty, "switch", "-q", "-c", "feature-y"); (dirty / "f.txt").write_text("edited\n")
        onlymain = self.make("onlymain", branches=("main",))
        diverged = self.make("diverged"); g(diverged, "switch", "-q", "dev")
        (diverged / "mine.txt").write_text("x\n"); g(diverged, "add", "-A"); g(diverged, "commit", "-q", "-m", "local")
        merging = self.make("merging"); g(merging, "switch", "-q", "-c", "feature-z")
        (Path(g(merging, "rev-parse", "--absolute-git-dir")) / "MERGE_HEAD").write_text(g(merging, "rev-parse", "HEAD") + "\n")
        nolocal = self.make("nolocal"); g(nolocal, "switch", "-q", "-c", "feature-w"); g(nolocal, "branch", "-q", "-D", "dev")

        before = {p.name: g(p, "rev-parse", "HEAD") for p in (clean, dirty, onlymain, diverged, merging, nolocal)}
        code, rep, err = self.run_pf("--check")
        self.assertEqual(code, 0, err)
        self.assertEqual({p.name: g(p, "rev-parse", "HEAD") for p in (clean, dirty, onlymain, diverged, merging, nolocal)},
                         before, "--check must change nothing")
        self.assertEqual(self.repo_row(rep, "clean")["status"], "would-switch")

        code, rep, err = self.run_pf()
        self.assertEqual(code, 0, err)
        row = lambda n: self.repo_row(rep, n)
        # clean feature branch → switched to dev and fast-forwarded; feature branch and untracked file survive
        self.assertEqual((row("clean")["status"], g(clean, "branch", "--show-current")), ("switched", "dev"))
        self.assertEqual(g(clean, "rev-parse", "HEAD"), g(clean, "rev-parse", "origin/dev"))
        self.assertIn("feature-x", g(clean, "branch", "--list", "feature-x"))
        self.assertTrue((clean / "untracked.txt").exists())
        # uncommitted changes → left exactly as it was
        self.assertEqual((row("dirty")["status"], g(dirty, "branch", "--show-current")), ("left", "feature-y"))
        self.assertEqual((dirty / "f.txt").read_text(), "edited\n")
        # no dev on origin → origin's default branch (main), pulled
        self.assertEqual(row("onlymain")["target"], "main")
        self.assertEqual(row("onlymain")["status"], "pulled")
        self.assertEqual(g(onlymain, "rev-parse", "HEAD"), g(onlymain, "rev-parse", "origin/main"))
        # local commits not on origin + behind → not pulled, local commit kept
        self.assertEqual(row("diverged")["status"], "left")
        self.assertIn("local commit(s) not on origin", row("diverged")["detail"])
        self.assertIn("local", g(diverged, "log", "-1", "--format=%s"))
        # merge in progress → untouched
        self.assertEqual((row("merging")["status"], g(merging, "branch", "--show-current")), ("left", "feature-z"))
        self.assertEqual(row("merging")["detail"], "a merge is in progress")
        # target branch missing locally → created tracking origin
        self.assertEqual(g(nolocal, "branch", "--show-current"), "dev")
        self.assertEqual(g(nolocal, "rev-parse", "--abbrev-ref", "dev@{upstream}"), "origin/dev")
        self.assertTrue(any("dirty: left alone" in w for w in rep["warnings"]))

    def test_secrets_and_exit_codes(self):
        r = self.make("fe"); (r / ".npmrc").write_text("//npm.example.com/:_authToken=${KC_TEST_SECRET}\n")
        code, rep, _ = self.run_pf("--check", "--for", "onboard")
        self.assertEqual(code, 0, "a missing secret only warns for onboard")
        self.assertEqual(rep["secrets"], [{"name": "KC_TEST_SECRET", "set": False, "repos": ["fe"]}])
        code, rep, _ = self.run_pf("--check", "--for", "run")
        self.assertEqual(code, 1, "a missing secret blocks a run")
        self.assertTrue(any("KC_TEST_SECRET" in b for b in rep["blocking"]))
        self.assertTrue(all("`kc env`" in b for b in rep["blocking"] if "KC_TEST_SECRET" in b), "the fix must be kc env")
        code, _, _ = self.run_pf("--check", "--for", "spawn")
        self.assertEqual(code, 0, "the spawn hook never fails")
        # a secret saved by `kc env` counts as set (it is not in the environment on purpose)
        home = Path(self.env["KIRO_COMMANDER_HOME"]) if "KIRO_COMMANDER_HOME" in self.env else None
        if home:
            home.mkdir(parents=True, exist_ok=True)
            (home / "secrets.env").write_text("KC_TEST_SECRET=s3cr3t\n")
            code, rep, _ = self.run_pf("--check", "--for", "run")
            self.assertEqual(code, 0, "a saved secret satisfies the run check")
            self.assertTrue(rep["secrets"][0]["set"])
            (home / "secrets.env").unlink()
        self.env["KC_TEST_SECRET"] = "s3cr3t"
        code, rep, _ = self.run_pf("--check", "--for", "run")
        self.assertEqual(code, 0)
        self.assertNotIn("s3cr3t", json.dumps(rep), "secret values are never printed")

    def test_spawn_changes_nothing_in_an_unonboarded_folder(self):
        r = self.make("r"); g(r, "switch", "-q", "-c", "feature-q")
        code, rep, _ = self.run_pf("--for", "spawn")
        self.assertEqual((code, g(r, "branch", "--show-current")), (0, "feature-q"))
        self.assertTrue(any("isn't an onboarded workspace" in w for w in rep["warnings"]))
        sys.path.insert(0, str(PACK / "scripts"))
        os.environ["KIRO_COMMANDER_HOME"] = self.env["KIRO_COMMANDER_HOME"]
        import importlib, config_paths
        importlib.reload(config_paths)
        bp = config_paths.bindings_path(self.ws); bp.parent.mkdir(parents=True)
        bp.write_text(json.dumps({"workspace_root": str(self.ws.resolve()), "configs": [], "default": None}))
        self.run_pf("--for", "spawn")
        self.assertEqual(g(r, "branch", "--show-current"), "dev", "an onboarded workspace is synced at start")

    def test_gh_not_logged_in_blocks(self):
        self.make("x")
        (self.t / "bin" / "gh").write_text("#!/usr/bin/env bash\n[ \"$1 $2\" = 'auth status' ] && exit 1\nexit 0\n")
        code, rep, _ = self.run_pf("--check")
        self.assertEqual(code, 1)
        self.assertTrue(any("gh auth login" in b for b in rep["blocking"]))


class Govulncheck(unittest.TestCase):
    """The Security lane audits Go changes with govulncheck: preflight warns early (never blocks) and finds it outside PATH."""
    def setUp(self):
        sys.path.insert(0, str(PACK / "scripts"))
        import preflight
        self.pf = preflight
        self.t = Path(tempfile.mkdtemp())
        self.go = self.t / "gorepo"; self.go.mkdir(); (self.go / "go.mod").write_text("module x\n")
        self.old = {k: os.environ.get(k) for k in ("PATH", "GOPATH", "GOBIN")}
        os.environ.update(PATH="/usr/bin:/bin", GOPATH=str(self.t / "gopath")); os.environ.pop("GOBIN", None)
        self.addCleanup(lambda: [os.environ.__setitem__(k, v) if v is not None else os.environ.pop(k, None) for k, v in self.old.items()])
    def row(self):
        rows, blocking = self.pf.tools([self.go])
        return next(r for r in rows if r["tool"] == "govulncheck"), blocking
    def test_missing_is_a_warning_with_the_install_command_and_never_blocks(self):
        row, blocking = self.row()
        self.assertFalse(row["ok"])
        self.assertIn("go install golang.org/x/vuln/cmd/govulncheck@latest", row["fix"])
        self.assertIn("brew install govulncheck", row["fix"])
        self.assertFalse([b for b in blocking if "govulncheck" in b])
    def test_found_in_gopath_bin_even_when_not_on_path(self):
        exe = self.t / "gopath" / "bin" / "govulncheck"
        exe.parent.mkdir(parents=True); exe.write_text("#!/bin/sh\n"); exe.chmod(0o755)
        self.assertTrue(self.row()[0]["ok"])
    def test_not_asked_for_when_there_is_no_go_repo(self):
        (self.go / "go.mod").unlink()
        rows, _ = self.pf.tools([self.go])
        self.assertNotIn("govulncheck", [r["tool"] for r in rows])
if __name__ == "__main__":
    unittest.main(verbosity=1)
