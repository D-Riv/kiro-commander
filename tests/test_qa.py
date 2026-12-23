#!/usr/bin/env python3
"""Offline tests of `kc qa`: the capability inventory read from a plugin's code (qa_inventory.py), the routes table of `strapi routes:list`,
when a suite must be built or re-run (status), coverage by [cap:...] tags, the generated specs (qa_generate.py) and the qa.py wiring.
A fake plugin on disk; no Strapi, no network.
    python3 tests/test_qa.py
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
import qa_generate as G  # noqa: E402
import qa_inventory as Q  # noqa: E402
ADMIN = """import { PLUGIN_ID } from './pluginId';
export default {
  register(app: any) {
    app.addMenuLink({ to: `plugins/${PLUGIN_ID}`, intlLabel: { id: 'x', defaultMessage: 'X' }, Component: async () => (await import('./pages/App')).App });
    // app.addMenuLink({ to: 'plugins/commented-out' });
    app.customFields.register({ name: 'url-picker', pluginId: 'demo', type: 'string' });
    app.createSettingSection({ id: 'demo', intlLabel: {} }, [{ id: 'cfg', to: '/settings/demo', intlLabel: {} }]);
  },
  bootstrap(app: any) {
    app.getPlugin('content-manager').injectComponent('editView', 'right-links', { name: 'ExportButton', Component: () => null });
    app.getPlugin('content-manager').apis.addDocumentAction(myDeleteAction);
  },
};
"""
APP = "<Routes><Route index element={<Home/>} /><Route path=\"navigation/:documentId\" element={<Nav/>} /><Route path=\"*\" element={<E/>} /></Routes>"
ROUTES = """export default [
  { method: 'GET', path: '/', handler: 'c.index', config: { policies: [] } },
  { method: 'POST', path: '/items/:id', handler: 'c.update', config: { policies: ['admin::isAuthenticatedAdmin'] } },
  // { method: 'DELETE', path: '/gone', handler: 'c.gone' },
];
"""
BOOT = """const actions = [{ section: 'plugins', displayName: 'Import', uid: 'import', pluginName: PLUGIN_ID }];
export default ({ strapi }) => {
  strapi.admin.services.permission.actionProvider.registerMany(actions);
  strapi.cron.add({ 'token-rotation': { task: async () => {}, options: { rule: '0 * * * *' } } });
  strapi.documents.use(async (ctx, next) => next());
};
"""
TABLE = """\x1b[90m┌────┬────┐\x1b[39m
\x1b[90m│\x1b[39m Method             \x1b[90m│\x1b[39m Path                    \x1b[90m│\x1b[39m
\x1b[90m│\x1b[39m HEAD|GET           \x1b[90m│\x1b[39m /api/demo/items         \x1b[90m│\x1b[39m
\x1b[90m│\x1b[39m POST               \x1b[90m│\x1b[39m /demo/items/:id         \x1b[90m│\x1b[39m
\x1b[90m│\x1b[39m HEAD|GET           \x1b[90m│\x1b[39m /api/other/x            \x1b[90m│\x1b[39m
"""
def make_plugin(root: Path) -> Path:
    p = root / "demo"
    files = {"package.json": json.dumps({"name": "demo", "version": "1.2.3", "strapi": {"name": "demo"}}), "admin/src/pluginId.ts": "export const PLUGIN_ID = 'demo';",
             "admin/src/index.ts": ADMIN, "admin/src/pages/App.tsx": APP, "server/src/routes/admin.ts": ROUTES, "server/src/bootstrap.ts": BOOT,
             "server/src/content-types/item/schema.json": json.dumps({"kind": "collectionType", "info": {"singularName": "item"}, "options": {"draftAndPublish": True},
                                                                       "attributes": {"title": {"type": "string"}}}),
             "server/src/policies/is-owner.ts": "export default () => true;", "node_modules/x/index.js": "ignored", "dist/index.js": "ignored"}
    for rel, text in files.items():
        (p / rel).parent.mkdir(parents=True, exist_ok=True)
        (p / rel).write_text(text)
    return p
class Inventory(unittest.TestCase):
    def setUp(self):
        self.p = make_plugin(Path(tempfile.mkdtemp()))
        self.inv = Q.scan(self.p)
        self.ids = {c["id"] for c in self.inv["capabilities"]}
    def test_every_kind_of_capability_is_found_in_the_code(self):
        for want in ("page:/admin/plugins/demo", "page:/admin/plugins/demo/navigation/:documentId", "page:/admin/settings/demo",
                     "zone:editView.right-links:ExportButton", "action:document:myDeleteAction", "custom-field:plugin::demo.url-picker",
                     "content-type:plugin::demo.item", "permission:plugin::demo.import", "cron:token-rotation", "policy:is-owner",
                     "route:GET /demo", "route:POST /demo/items/:id"):
            self.assertIn(want, self.ids)
    def test_commented_out_code_and_build_folders_are_ignored(self):
        self.assertNotIn("page:/admin/plugins/commented-out", self.ids)
        self.assertNotIn("route:DELETE /demo/gone", self.ids)
        self.assertFalse([f for f in self.inv["files"] if f.startswith(("node_modules", "dist"))])
    def test_a_sub_page_with_an_id_is_flagged(self):
        sub = next(c for c in self.inv["capabilities"] if c["id"] == "page:/admin/plugins/demo/navigation/:documentId")
        self.assertTrue(sub["needs_params"])
    def test_the_routes_table_is_read_through_its_colours_and_only_this_plugins_routes_kept(self):
        rows = Q.parse_routes_table(TABLE)
        self.assertEqual(rows, [(["GET"], "/api/demo/items"), (["POST"], "/demo/items/:id"), (["GET"], "/api/other/x")])
    def test_runtime_routes_replace_the_static_ones(self):
        rt = [Q.cap("route", "GET /api/demo/items", method="GET", path="/api/demo/items", surface="content-api", origin="runtime")]
        merged = Q.with_runtime(self.inv, rt)
        routes = [c["id"] for c in merged["capabilities"] if c["kind"] == "route"]
        self.assertEqual(routes, ["route:GET /api/demo/items"])
        self.assertNotEqual(merged["fingerprint"]["surface"], self.inv["fingerprint"]["surface"])
class Status(unittest.TestCase):
    def setUp(self):
        self.p = make_plugin(Path(tempfile.mkdtemp()))
        self.state = Path(tempfile.mkdtemp())
    def commit(self):
        (self.p / "e2e").mkdir(exist_ok=True)
        (self.p / "e2e" / "capabilities.json").write_text(json.dumps(Q.scan(self.p)))
    def record_run(self):
        (self.state / "last-run.json").write_text(json.dumps({"code": Q.scan(self.p)["fingerprint"]["code"]}))
    def test_no_suite_means_build(self):
        self.assertEqual(Q.status(self.p, self.state)["action"], "build")
    def test_a_suite_never_run_on_this_machine_means_run_then_current(self):
        self.commit()
        self.assertEqual(Q.status(self.p, self.state)["action"], "run")
        self.record_run()
        self.assertEqual(Q.status(self.p, self.state)["action"], "current")
    def test_a_code_change_means_run_and_names_the_file(self):
        self.commit()
        self.record_run()
        (self.p / "server" / "src" / "bootstrap.ts").write_text(BOOT + "\n// changed")
        s = Q.status(self.p, self.state)
        self.assertEqual(s["action"], "run")
        self.assertIn("server/src/bootstrap.ts", " ".join(s["reasons"]))
    def test_a_new_capability_means_build(self):
        self.commit()
        self.record_run()
        (self.p / "server" / "src" / "routes" / "admin.ts").write_text(ROUTES.replace("];", "  { method: 'DELETE', path: '/items/:id', handler: 'c.del' },\n];"))
        s = Q.status(self.p, self.state)
        self.assertEqual(s["action"], "build")
        self.assertIn("new capability: route:DELETE /demo/items/:id", s["reasons"])
    def test_committed_runtime_routes_are_not_mistaken_for_a_change(self):
        inv = Q.with_runtime(Q.scan(self.p), [Q.cap("route", "GET /api/demo/items", method="GET", path="/api/demo/items", surface="content-api")])
        (self.p / "e2e").mkdir()
        (self.p / "e2e" / "capabilities.json").write_text(json.dumps(inv))
        self.record_run()
        self.assertEqual(Q.status(self.p, self.state)["action"], "current")
    def test_a_strapi_upgrade_means_run(self):
        self.commit()
        self.record_run()
        was = json.loads((self.p / "e2e" / "capabilities.json").read_text())
        was["plugin"]["strapi_version"] = "5.0.0"
        (self.p / "e2e" / "capabilities.json").write_text(json.dumps(was))
        nm = self.p / "node_modules" / "@strapi" / "strapi"
        nm.mkdir(parents=True)
        (nm / "package.json").write_text(json.dumps({"version": "5.40.0"}))
        s = Q.status(self.p, self.state)
        self.assertEqual(s["action"], "run")
        self.assertIn("Strapi changed: suite built on 5.0.0, now 5.40.0", s["reasons"])
class Coverage(unittest.TestCase):
    def test_tags_and_waivers_and_stale_tags(self):
        p = make_plugin(Path(tempfile.mkdtemp()))
        (p / "e2e" / "kc" / "flows").mkdir(parents=True)
        (p / "e2e" / "capabilities.json").write_text(json.dumps(Q.scan(p)))
        (p / "e2e" / "kc" / "flows" / "x.spec.ts").write_text("test('[cap:zone:editView.right-links:ExportButton] [cap:route:GET /demo] works', ...);\ntest('[cap:route:GET /gone] old', ...)")
        (p / "e2e" / "waivers.json").write_text(json.dumps({"cron:token-rotation": "runs hourly; not worth waiting for"}))
        c = Q.coverage(p)
        self.assertEqual(c["covered"], 2)
        self.assertEqual(c["waived"], ["cron:token-rotation"])
        self.assertNotIn("zone:editView.right-links:ExportButton", c["uncovered"])
        self.assertIn("custom-field:plugin::demo.url-picker", c["uncovered"])
        self.assertEqual(c["stale_tags"], ["route:GET /gone"])
class Generate(unittest.TestCase):
    def setUp(self):
        self.p = make_plugin(Path(tempfile.mkdtemp()))
        inv = Q.scan(self.p)
        for c in inv["capabilities"]:
            if c["id"] == "route:GET /demo":
                c["observed"] = {"anonymous": 401, "admin": 200}
            if c["id"] == "route:POST /demo/items/:id":
                c["observed"] = {"anonymous": 401, "admin": 500}
        (self.p / "e2e").mkdir()
        (self.p / "e2e" / "capabilities.json").write_text(json.dumps(inv))
        self.out = G.generate(self.p)
        self.gen = self.p / "e2e" / "kc" / "generated"
    def test_recorded_answers_become_tests_and_a_5xx_is_a_known_problem_not_a_pass(self):
        routes = (self.gen / "routes.spec.ts").read_text()
        self.assertIn('test("[cap:route:GET /demo] anonymous gets 401"', routes)
        self.assertIn('test("[cap:route:GET /demo] admin gets 200"', routes)
        self.assertIn('test.fixme("[cap:route:POST /demo/items/:id] admin gets 500 (known problem', routes)
        self.assertIn("__kc_invalid__", routes, "mutating routes only get an invalid body")
        self.assertEqual(self.out["known_problems"], 1)
    def test_pages_content_types_and_permissions_get_tests_and_a_page_needing_an_id_does_not(self):
        pages = (self.gen / "pages.spec.ts").read_text()
        self.assertIn("[cap:page:/admin/plugins/demo] loads and keeps its structure", pages)
        self.assertIn("/admin/content-manager/collection-types/plugin::demo.item", pages)
        self.assertNotIn("navigation/:documentId", pages)
        reg = (self.gen / "registry.spec.ts").read_text()
        self.assertIn("[cap:permission:plugin::demo.import] is registered", reg)
    def test_the_suite_scaffold_is_there_and_generated_files_say_do_not_edit(self):
        for f in ("e2e/README.md", "e2e/waivers.json", "e2e/kc/flows", "e2e/kc/baselines"):
            self.assertTrue((self.p / f).exists(), f)
        self.assertTrue((self.gen / "routes.spec.ts").read_text().startswith("// GENERATED"))
    def test_generated_tests_count_toward_coverage(self):
        c = Q.coverage(self.p)
        self.assertNotIn("route:GET /demo", c["uncovered"])
        self.assertIn("zone:editView.right-links:ExportButton", c["uncovered"], "injected UI is left for the flows")
    def test_rerunning_replaces_the_generated_files(self):
        (self.gen / "stale.spec.ts").write_text("old")
        G.generate(self.p)
        self.assertFalse((self.gen / "stale.spec.ts").exists())
class Versions(unittest.TestCase):
    def test_a_checkout_behind_the_installed_package_is_called_out(self):
        sys.path.insert(0, str(PACK / "scripts"))
        import qa
        app = Path(tempfile.mkdtemp())
        p = make_plugin(app / "src" / "plugins")
        (app / "node_modules" / "demo").mkdir(parents=True)
        (app / "node_modules" / "demo" / "package.json").write_text(json.dumps({"name": "demo", "version": "1.9.0"}))
        t = {"plugin_path": str(p), "app_path": str(app), "repo_path": str(p)}
        self.assertEqual(qa.versions(t), {"package": "demo", "checkout": "1.2.3", "installed": "1.9.0"})
        self.assertIn("the app runs demo 1.9.0 from npm, but this checkout is 1.2.3", qa.version_note(t))
        (app / "node_modules" / "demo" / "package.json").write_text(json.dumps({"name": "demo", "version": "1.2.3"}))
        self.assertEqual(qa.version_note(t), "")
class Wiring(unittest.TestCase):
    def test_kc_qa_is_wired_and_the_agent_has_the_browser_for_discovery_only(self):
        self.assertIn('qa) shift; exec python3 "$PACK/scripts/qa.py"', (PACK / "scripts/kc.sh").read_text())
        a = json.loads((PACK / "agents/kc-qa.json").read_text())
        self.assertTrue(any("playbooks/qa/PLAYBOOK.md" in r for r in a["resources"]))
        self.assertIn("@playwright/browser_snapshot", a["tools"])
        self.assertEqual(a["mcpServers"]["playwright"]["args"][0], "@playwright/mcp@0.0.87", "the MCP server version is pinned")
        deny = [p for r in a["permissions"]["rules"] if r["capability"] == "shell" and r["effect"] == "deny" for p in r["match"]]
        for want in ("gh pr merge*", "git push origin main", "git push --force*"):
            self.assertIn(want, deny)
        for f in ("doctor.py", "models.py"):
            self.assertIn("kc-qa", (PACK / "scripts" / f).read_text())
    def test_the_playbook_keeps_its_promises(self):
        text = (PACK / "playbooks/qa/PLAYBOOK.md").read_text()
        for must in ("Only add files under the plugin's `e2e/`", "Never refresh a baseline to turn a failing test green", "MCP is for discovery, never the deliverable",
                     "run the whole suite twice", "uncovered: []", "Never merge", "public_write_routes"):
            self.assertIn(must, text, must)
    def test_qa_status_runs_with_no_strapi(self):
        root = Path(tempfile.mkdtemp())
        env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
        app = root / "acme-be"
        (app / "src" / "plugins").mkdir(parents=True)
        (app / "package.json").write_text(json.dumps({"dependencies": {"@strapi/strapi": "5.0.0"}}))
        subprocess.run(["git", "-C", str(app), "init", "-q"], check=True, env=env)
        subprocess.run(["git", "-C", str(app), "remote", "add", "origin", "https://github.com/acme/acme-be.git"], check=True, env=env)
        make_plugin(app / "src" / "plugins")
        r = subprocess.run([sys.executable, str(PACK / "scripts/qa.py"), "status", "--root", str(root)], capture_output=True, text=True,
                           env={**env, "KIRO_COMMANDER_HOME": str(root / "home")})
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("plugin: demo", r.stdout)
        self.assertIn("→ build", r.stdout)
if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]], verbosity=1)
