/**
 * plugin-flow.template.ts — the per-plugin "use it and change something" spec the audit agent writes (playbooks/security-audit/PLAYBOOK.md § 4).
 * Copy it to <run>/specs/plugin-flow.spec.ts and fill the three blocks. Read the plugin first (its admin pages, its routes, its content types):
 * the spec must exercise what THIS plugin does, in the admin, the way a person would, and check the result.
 * Rules: it runs on a COPY of your data with outbound integrations muted, but still never submit to an external service, upload media or
 * send mail; create only throwaway records whose names start with `kc-audit-`, and remove them at the end. Never log credentials.
 */
import { expect, test } from '@playwright/test';
import { adminApi, anonymousApi, loginToStrapi, visitAdminPage } from './strapi-helpers';

// ── fill in (1/3): the plugin ───────────────────────────────────────────────
const PLUGIN_ID = '<plugin id: the name in /admin/plugins/<id>>';
const ROUTES_THAT_NEED_AUTH: string[] = [
  // '/<plugin id>/<route>'   every route the plugin adds (see its server/src/routes), GET ones only here
];

test.describe.configure({ mode: 'serial' });

test('the plugin page opens and shows its content', async ({ page }) => {
  await loginToStrapi(page);
  const r = await visitAdminPage(page, `/admin/plugins/${PLUGIN_ID}`);
  expect(r.problems, r.problems.join('; ')).toEqual([]);
  // ── fill in (2/3): what a person sees on that page ─────────────────────────
  // await expect(page.getByRole('heading', { name: '<the page heading>' })).toBeVisible();
});

test('the plugin does its job: change something through the admin and see it take effect', async ({ page }) => {
  await loginToStrapi(page);
  // ── fill in (3/3): the main thing the plugin does ──────────────────────────
  // open its page, create a `kc-audit-…` record (or toggle a setting), save, reload and assert it persisted; then remove it.
  // Prefer the UI. Use `const api = await adminApi(page)` for a check the UI does not show (a 200 where you expect one, the saved value).
});

test('the plugin routes keep refusing anonymous callers', async () => {
  const anon = await anonymousApi();
  for (const route of ROUTES_THAT_NEED_AUTH) {
    const res = await anon.get(route);
    expect([401, 403], `${route} answered ${res.status()} without credentials`).toContain(res.status());
  }
});
