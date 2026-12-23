/**
 * strapi-helpers.ts — the generic Playwright steps the security audit's Strapi smoke test shares (playbooks/security-audit/PLAYBOOK.md § 4).
 * Copied next to the specs by scripts/audit_smoke.py; a plugin-flow spec imports it. Nothing here knows about a specific plugin.
 * Env: KC_STRAPI_URL (from the stack's stack.env), STRAPI_LOCAL_EMAIL / STRAPI_LOCAL_PASSWORD (.kiro/.env.test, never logged),
 * optional KC_SMOKE_DOMAIN (a multi-domain name to select after login). The stack is a COPY of your data with outbound integrations muted.
 */
import { expect, type APIRequestContext, type Page, request } from '@playwright/test';
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';

export const STRAPI = process.env.KC_STRAPI_URL ?? 'http://localhost:1338';
/** Inside Playwright Test a new API context inherits the run's saved browser session (cookies included). API checks must say exactly who is calling, so they start empty. */
const NO_SESSION = { cookies: [], origins: [] };

/** Logs in to the Strapi admin. Strapi's guided tour pops over views at random and swallows clicks, so it is skipped when it appears. */
export async function loginToStrapi(page: Page): Promise<void> {
  const email = process.env.STRAPI_LOCAL_EMAIL;
  const password = process.env.STRAPI_LOCAL_PASSWORD;
  if (!email || !password) throw new Error('STRAPI_LOCAL_EMAIL/PASSWORD are not set (.kiro/.env.test)');
  const tourSkip = page.getByRole('button', { name: 'Skip', exact: true });
  await page.addLocatorHandler(tourSkip, async () => { await tourSkip.click(); });
  await page.goto(`${STRAPI}/admin`);
  // The admin is a single-page app: right after load it has not yet decided between the login form and the logged-in menu, so wait for one of them.
  const emailField = page.getByLabel(/email/i);
  const menu = page.getByRole('navigation').first();
  await expect(emailField.or(menu), 'the admin showed neither a login form nor a menu').toBeVisible({ timeout: 60_000 });
  if (await emailField.isVisible().catch(() => false)) {
    await emailField.fill(email);
    await page.getByLabel(/password/i).fill(password);
    await page.getByRole('button', { name: /log ?in/i }).click();
    await page.waitForURL((u) => !u.pathname.includes('/auth'), { timeout: 30_000 });
  }
  await expect(menu, 'logged in, but the admin menu did not appear').toBeVisible({ timeout: 60_000 });
  if (process.env.KC_SMOKE_DOMAIN) await selectDomain(page, process.env.KC_SMOKE_DOMAIN);
}

/** Multi-domain installs scope content to a domain cookie: pick it from the user menu (same steps the QA lane uses). */
async function selectDomain(page: Page, name: string): Promise<void> {
  const item = page.getByRole('menuitem', { name: /select domain/i });
  await expect(async () => {
    await page.getByRole('navigation').locator('button[aria-haspopup=menu]').last().click();
    await expect(item).toBeVisible({ timeout: 2_000 });
  }).toPass({ timeout: 20_000 });
  await item.click();
  const dialog = page.getByRole('dialog');
  await dialog.getByRole('row').filter({ hasText: name }).getByRole('checkbox').click();
  await dialog.getByRole('button', { name: /^select domain$/i }).click();
  await expect(dialog).toBeHidden();
}

/** The admin's own JWT, for calling admin APIs the way the admin UI does. Current Strapi 5 keeps it in the `jwtToken` cookie, older admins in storage. */
export async function adminToken(page: Page): Promise<string> {
  const cookie = (await page.context().cookies(STRAPI)).find((c) => c.name === 'jwtToken');
  if (cookie) return decodeURIComponent(cookie.value);
  const raw = await page.evaluate(() => window.localStorage.getItem('jwtToken') ?? window.sessionStorage.getItem('jwtToken'));
  if (!raw) throw new Error('no admin token found: log in first');
  return JSON.parse(raw) as string;
}

/** An API client that is logged in as the admin (authorization header set). Dispose it when done. */
export async function adminApi(page: Page): Promise<APIRequestContext> {
  return request.newContext({ baseURL: STRAPI, storageState: NO_SESSION, extraHTTPHeaders: { Authorization: `Bearer ${await adminToken(page)}` } });
}

/** An API client with NO credentials: what an anonymous visitor can do. */
export async function anonymousApi(): Promise<APIRequestContext> {
  return request.newContext({ baseURL: STRAPI, storageState: NO_SESSION });
}

export interface PageResult { url: string; status: number | null; ok: boolean; problems: string[] }

const ERROR_TEXT = /something went wrong|an unexpected error|oops!? something|failed to load plugin/i;
const SKIP_PATH = /\/(auth|logout)\b/;

/** Same-origin admin links in every navigation on the page (the main menu, the content-manager list, the settings menu). */
export async function navLinks(page: Page): Promise<string[]> {
  const hrefs = await page.$$eval('nav a[href^="/admin"]', (as) => as.map((a) => (a as HTMLAnchorElement).getAttribute('href') ?? ''));
  return [...new Set(hrefs.filter((h) => h && !SKIP_PATH.test(h)))];
}

/** Visits one admin page and reports what is wrong with it: a bad status, an uncaught script error, an error screen, a 5xx from its API calls. */
export async function visitAdminPage(page: Page, path: string): Promise<PageResult> {
  const problems: string[] = [];
  const onError = (e: Error) => problems.push(`script error: ${e.message.slice(0, 200)}`);
  const onResponse = (r: { status(): number; url(): string }) => {
    if (r.status() >= 500) problems.push(`HTTP ${r.status()} from ${new URL(r.url()).pathname}`);
  };
  page.on('pageerror', onError);
  page.on('response', onResponse);
  let status: number | null = null;
  try {
    const res = await page.goto(`${STRAPI}${path}`, { waitUntil: 'domcontentloaded', timeout: 45_000 });
    status = res?.status() ?? null;
    if (status !== null && status >= 400) problems.push(`page returned HTTP ${status}`);
    await page.waitForLoadState('networkidle', { timeout: 15_000 }).catch(() => undefined);
    if (await page.getByText(ERROR_TEXT).first().isVisible().catch(() => false)) problems.push('the page shows an error screen');
    if (page.url().includes('/auth/login')) problems.push('sent back to the login page (session lost)');
  } catch (e) {
    problems.push(`could not load: ${(e as Error).message.slice(0, 200)}`);
  } finally {
    page.off('pageerror', onError);
    page.off('response', onResponse);
  }
  return { url: path, status, ok: problems.length === 0, problems };
}

/** An API client logged in as the admin through the login API (no browser). The token comes from the same credentials as the browser login. */
export async function adminApiByLogin(): Promise<APIRequestContext> {
  return request.newContext({ baseURL: STRAPI, storageState: NO_SESSION, extraHTTPHeaders: { Authorization: `Bearer ${await adminLoginToken()}` } });
}

/** One admin login for the whole run: Strapi rate-limits logins, so the global setup logs in once and every test reuses that token (KC_ADMIN_TOKEN). */
export async function adminLoginToken(): Promise<string> {
  if (process.env.KC_ADMIN_TOKEN) return process.env.KC_ADMIN_TOKEN;
  const email = process.env.STRAPI_LOCAL_EMAIL;
  const password = process.env.STRAPI_LOCAL_PASSWORD;
  if (!email || !password) throw new Error('STRAPI_LOCAL_EMAIL/PASSWORD are not set (.kiro/.env.test)');
  const anon = await request.newContext({ baseURL: STRAPI, storageState: NO_SESSION });
  const res = await anon.post('/admin/login', { data: { email, password } });
  const body = (await res.json().catch(() => ({}))) as { data?: { token?: string; accessToken?: string } };
  await anon.dispose();
  const token = body.data?.token ?? body.data?.accessToken;
  if (!token) throw new Error(`the admin login API answered ${res.status()} without a token (wrong credentials, or too many logins)`);
  process.env.KC_ADMIN_TOKEN = token;
  return token;
}

/** Fills the `:param` placeholders of a route path with a value that matches no record. */
export const fillPath = (path: string): string => path.replace(/:[A-Za-z0-9_]+\*?/g, 'kc-audit-none');

// ── structure baselines: a page keeps its headings, buttons, tabs, fields and table columns, and gains no new problems ──────────────────────
const BASELINES = process.env.KC_QA_BASELINES ?? 'baselines';

/** The names of what a page offers a person, sorted and with digits masked so a row count does not change them. */
export async function structureOf(page: Page): Promise<string[]> {
  const items = await page.evaluate(() => {
    const clean = (t: string | null | undefined) => (t ?? '').replace(/\s+/g, ' ').replace(/\d+/g, '#').trim();
    const out: string[] = [];
    document.querySelectorAll('main h1, main h2, main h3, [role=heading]').forEach((e) => out.push(`heading:${clean(e.textContent)}`));
    document.querySelectorAll('main button, main [role=button]').forEach((e) => out.push(`button:${clean(e.getAttribute('aria-label') || e.textContent)}`));
    document.querySelectorAll('main [role=tab]').forEach((e) => out.push(`tab:${clean(e.textContent)}`));
    document.querySelectorAll('main input, main textarea, main select, main [role=combobox]').forEach((e) => out.push(`field:${clean(e.getAttribute('name') || e.getAttribute('aria-label'))}`));
    document.querySelectorAll('main th').forEach((e) => out.push(`column:${clean(e.textContent)}`));
    return out;
  });
  return [...new Set(items.filter((i) => !i.endsWith(':')))].sort();
}

/** Compares a visited page with its recorded baseline (KC_UPDATE_BASELINES=1 records it): something gone, or a problem that was not there before, fails. */
export async function expectBaseline(page: Page, name: string, result: PageResult): Promise<void> {
  const file = join(BASELINES, `${name.replace(/[^A-Za-z0-9._-]+/g, '_')}.json`);
  const now = { structure: await structureOf(page), problems: result.problems };
  if (process.env.KC_UPDATE_BASELINES) {
    mkdirSync(BASELINES, { recursive: true });
    writeFileSync(file, JSON.stringify(now, null, 2) + '\n');
    return;
  }
  if (!existsSync(file)) throw new Error(`no baseline for ${name}: run kc qa build to record it`);
  const was = JSON.parse(readFileSync(file, 'utf8')) as { structure: string[]; problems: string[] };
  const missing = was.structure.filter((i) => !now.structure.includes(i));
  const fresh = now.problems.filter((p) => !was.problems.includes(p));
  expect({ missing, newProblems: fresh }, `${name} changed since its baseline`).toEqual({ missing: [], newProblems: [] });
}
