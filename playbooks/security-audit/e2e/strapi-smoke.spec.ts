/**
 * strapi-smoke.spec.ts — "does this Strapi still work?" for the security audit (playbooks/security-audit/PLAYBOOK.md § 4).
 * Runs against the isolated Strapi-only stack (`scripts/stack.sh up --strapi-only`), which is a copy of your data with outbound integrations
 * muted. It proves nothing about a specific fix: it catches a boot that broke, a login that no longer works, and any admin page that stopped loading.
 *   1. the admin login works;
 *   2. every page reachable from the admin menus (content manager, plugins, settings, and each plugin's own menu) loads with no bad HTTP status,
 *      no uncaught script error, no error screen and no 5xx from its API calls.
 * The result of each page is written to $KC_SMOKE_OUT/pages.json for scripts/audit_smoke.py.
 */
import { expect, test } from '@playwright/test';
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { loginToStrapi, navLinks, visitAdminPage, type PageResult } from './strapi-helpers';

const MAX_PAGES = Number(process.env.KC_SMOKE_MAX_PAGES ?? 60);
const PLUGIN_IDS = (process.env.KC_PLUGIN_IDS ?? '').split(',').map((s) => s.trim()).filter(Boolean);
const OUT = process.env.KC_SMOKE_OUT ?? 'test-results/kc-smoke';

test.describe.configure({ mode: 'serial' });

test('the admin login works', async ({ page }) => {
  await loginToStrapi(page);
  await expect(page).not.toHaveURL(/\/auth\//);
  await expect(page.getByRole('navigation').first()).toBeVisible();
});

test('every admin page reachable from the menus loads', async ({ page }) => {
  test.setTimeout(MAX_PAGES * 60_000);
  await loginToStrapi(page);
  const queue = ['/admin', '/admin/settings/application-infos', ...PLUGIN_IDS.map((id) => `/admin/plugins/${id}`)];
  const seen = new Set<string>();
  const results: PageResult[] = [];
  while (queue.length && results.length < MAX_PAGES) {
    const path = queue.shift()!;
    const key = path.split('?')[0]!;
    if (seen.has(key)) continue;
    seen.add(key);
    const result = await visitAdminPage(page, path);
    results.push(result);
    // A page that loaded but has a problem (say, an API call that fails everywhere) still leads to more pages: keep crawling unless it did not load at all.
    const loaded = result.status !== null && result.status < 400 && !result.problems.some((p) => /sent back to the login|could not load/.test(p));
    if (loaded) for (const link of await navLinks(page).catch(() => [])) if (!seen.has(link.split('?')[0]!)) queue.push(link);
  }
  mkdirSync(OUT, { recursive: true });
  writeFileSync(join(OUT, 'pages.json'), JSON.stringify(results, null, 2));
  // With a plugin's suite (kc qa), a problem recorded in its crawl baseline is known (a muted service, a bug already reported): only a NEW one fails.
  const baselines = process.env.KC_QA_BASELINES;
  const crawlFile = baselines ? join(baselines, 'crawl.json') : '';
  const all = [...new Set(results.flatMap((r) => r.problems))].sort();
  if (baselines && process.env.KC_UPDATE_BASELINES) {
    mkdirSync(baselines, { recursive: true });
    writeFileSync(crawlFile, JSON.stringify({ known_problems: all, pages: results.map((r) => r.url).sort() }, null, 2) + '\n');
  }
  const known: string[] = baselines && existsSync(crawlFile) ? (JSON.parse(readFileSync(crawlFile, 'utf8')) as { known_problems: string[] }).known_problems : [];
  const bad = results.filter((r) => r.problems.some((p) => !known.includes(p)));
  expect(bad, `pages with new problems:\n${bad.map((r) => `${r.url}: ${r.problems.filter((p) => !known.includes(p)).join('; ')}`).join('\n')}`).toEqual([]);
  expect(results.length, 'the admin menus led to no pages at all').toBeGreaterThan(3);
});
