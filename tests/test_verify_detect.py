#!/usr/bin/env python3
"""Offline test of scripts/verify_detect.py against throwaway repos.
    python3 tests/test_verify_detect.py
"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PACK = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PACK / "scripts"))
import verify_detect as vd  # noqa: E402


def repo(root: Path, name: str, files: dict, origin="git@github.com:acme/{name}.git") -> Path:
    p = root / name
    p.mkdir(parents=True)
    for rel, body in files.items():
        f = p / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(body if isinstance(body, str) else json.dumps(body))
    subprocess.run(["git", "init", "-q", str(p)], check=True)
    if origin:
        subprocess.run(["git", "-C", str(p), "remote", "add", "origin", origin.format(name=name)], check=True)
    subprocess.run(["git", "-C", str(p), "add", "-A"], check=True)
    return p


class Detect(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())

    def test_workspace(self):
        repo(self.root, "fe", {"package.json": {"scripts": {"dev": "next dev", "build": "next build", "test": "vitest run", "lint": "eslint ."},
                                                 "devDependencies": {"typescript": "5"}},
                               "tsconfig.json": "{}", "package-lock.json": "{}"})
        repo(self.root, "cms", {"package.json": {"scripts": {"build": "strapi build", "develop": "strapi develop"},
                                                  "dependencies": {"@strapi/strapi": "5"}, "devDependencies": {"typescript": "5"}},
                                "tsconfig.json": "{}", "types/generated/components.d.ts": "x"})
        repo(self.root, "api", {"go.mod": "module x", "Makefile": "schema:\n\tbash gen.sh\nbuild: schema\n"})
        repo(self.root, "lib", {"package.json": {"scripts": {"typecheck": "tsc -b", "test": "echo \"Error: no test specified\" && exit 1"}},
                                "pnpm-lock.yaml": ""})
        repo(self.root, "docs", {"README.md": "hi"})
        repo(self.root, "local-only", {"go.mod": "module y"}, origin=None)
        got = vd.detect_workspace(self.root)

        self.assertEqual(sorted(got), ["acme/api", "acme/cms", "acme/docs", "acme/fe", "acme/lib"])
        self.assertEqual(got["acme/fe"]["cmd"], "npx tsc --noEmit && CI=1 npm run test && npm run build")
        self.assertNotIn("lint", got["acme/fe"]["cmd"])
        self.assertEqual(got["acme/cms"]["cmd"], 'npx strapi ts:generate-types && test -z "$(git status --porcelain types/)"')
        self.assertNotIn("strapi build", got["acme/cms"]["cmd"])
        self.assertTrue(got["acme/api"]["cmd"].startswith("make schema && test -z "))
        self.assertIn("go test ./...", got["acme/api"]["cmd"])
        self.assertEqual(got["acme/lib"]["cmd"], "pnpm run typecheck")  # npm placeholder test dropped
        self.assertEqual(got["acme/docs"]["cmd"], "")
        self.assertIn("by hand", got["acme/docs"]["why"][-1])

    def test_go_without_schema_target_and_https_origin(self):
        repo(self.root, "svc", {"go.mod": "module z"}, origin="https://github.com/acme/svc.git")
        got = vd.detect_workspace(self.root)["acme/svc"]["cmd"]
        self.assertFalse(got.startswith("make schema"))
        self.assertTrue(got.endswith("go build ./... && go test ./..."))

    def test_strapi_without_committed_types(self):
        repo(self.root, "cms", {"package.json": {"dependencies": {"@strapi/strapi": "5"}, "scripts": {"build": "strapi build"}}})
        self.assertEqual(vd.detect_workspace(self.root)["acme/cms"]["cmd"], "")

    def test_root_itself_is_a_repo(self):
        r = repo(self.root.parent, self.root.name + "-solo", {"package.json": {"scripts": {"build": "vite build"}}})
        self.assertEqual(vd.detect_workspace(r)["acme/" + r.name]["cmd"], "npm run build")


class GoProbe(unittest.TestCase):
    """Real `go`: a package already failing vet on origin/dev is excluded by name, and the
    resulting command passes on dev but still fails when a PR breaks a test."""

    def setUp(self):
        if subprocess.run(["go", "version"], capture_output=True).returncode != 0:
            self.skipTest("go not installed")
        t = Path(tempfile.mkdtemp())
        self.repo = repo(t, "svc", {
            "go.mod": "module example.com/svc\n\ngo 1.21\n",
            "good/good.go": "package good\n\nfunc One() int { return 1 }\n",
            "good/good_test.go": 'package good\n\nimport "testing"\n\nfunc TestOne(t *testing.T) {\n\tif One() != 1 {\n\t\tt.Fatal("x")\n\t}\n}\n',
            "tools/gen/main.go": 'package main\n\nimport "fmt"\n\nfunc main() { fmt.Println(fmt.Sprintf("%s %s", "a")) }\n',
            "tools/vetonly/v.go": 'package vetonly\n\nfunc F() int {\n\treturn 1\n\tpanic("unreachable")\n}\n',  # vet fails, go test does not
        }, origin=None)
        g = lambda *a: subprocess.run(["git", "-C", str(self.repo), "-c", "user.email=t@t", "-c", "user.name=t", *a],
                                       check=True, capture_output=True)
        g("checkout", "-q", "-b", "dev"); g("commit", "-q", "-m", "base")
        bare = t / "origin.git"
        subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
        g("remote", "add", "origin", str(bare)); g("push", "-q", "origin", "dev"); g("fetch", "-q", "origin")
        self.g = g

    def sh(self, cmd):
        return subprocess.run(["bash", "-c", cmd], cwd=self.repo, capture_output=True, text=True).returncode

    def test_probe_excludes_broken_package_and_still_gates(self):
        self.assertEqual(vd.failing_go_packages(self.repo, "dev"), ["example.com/svc/tools/gen", "example.com/svc/tools/vetonly"])
        cmd = " && ".join(vd._go(self.repo, "dev", True)[0])
        self.assertIn("grep -vxF -e 'example.com/svc/tools/gen' -e 'example.com/svc/tools/vetonly'", cmd)
        self.assertEqual(self.sh(cmd), 0, "detected command must pass on the base branch")
        unprobed = " && ".join(vd._go(self.repo, "dev", False)[0])
        self.assertNotEqual(self.sh(unprobed), 0, "without probing, ./... fails on base")
        (self.repo / "good/bad_test.go").write_text('package good\n\nimport "testing"\n\nfunc TestBad(t *testing.T) { t.Fatal("boom") }\n')
        self.g("add", "-A"); self.g("commit", "-q", "-m", "pr breaks a test")
        self.assertNotEqual(self.sh(cmd), 0, "a broken test in the PR must fail the gate")
        self.assertEqual(subprocess.run(["git", "-C", str(self.repo), "worktree", "list"], capture_output=True,
                                        text=True).stdout.count("\n"), 1, "probe left a worktree behind")

    def test_gofmt_checks_only_changed_files(self):
        (self.repo / "good/old.go").write_text("package good\nfunc   Old( )int{return 2}\n")
        self.g("add", "-A"); self.g("commit", "-q", "-m", "old debt"); self.g("push", "-q", "origin", "dev"); self.g("fetch", "-q", "origin")
        fmt = vd._go(self.repo, "dev", False)[0][0]
        self.assertEqual(self.sh(fmt), 0, "formatting debt already on dev must not block")
        (self.repo / "good/new.go").write_text("package good\nfunc   New( )int{return 3}\n")
        self.g("add", "-A"); self.g("commit", "-q", "-m", "pr adds unformatted")
        self.assertNotEqual(self.sh(fmt), 0, "unformatted code added by the PR must fail")


if __name__ == "__main__":
    unittest.main(verbosity=1)
