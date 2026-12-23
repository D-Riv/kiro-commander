/**
 * kc-helpers.ts — the generic Playwright steps every multi-tenant-component-create e2e spec shares.
 *
 * The QA lane copies this file ONCE into the tenant frontend repo as `e2e/kc/kc-helpers.ts` (if it
 * is not already there; if it is, reuse it and fix selectors there) and each component's spec
 * (`e2e/components/<kebab>.e2e.ts`, from ../e2e-spec.template.ts) imports it. Nothing here knows
 * about a specific component: the spec says what to fill and what to assert.
 *
 * Proven against Strapi 5 admin on Tenant One (ComparisonBox, card 25). Selectors here are
 * the ones that survived a real run; when Strapi changes, fix them HERE, once, for every spec.
 * Strapi admin limits worth knowing: Super Admin cannot create pages (403) so the multi-domain
 * cookie is set via selectDomain; the guided tour pops over views at random (handled below);
 * Publish reaches the BFF after a settle delay, so frontend checks poll.
 *
 * Env (from the stack's stack.env): KC_STRAPI_URL, KC_FRONTEND_URL, KC_*_PORT, KC_BRANCH_*,
 * KC_TENANT_DOMAIN_NAME, KC_CACHE_TIMEOUT_MS, KC_SHOTS_DIR; credentials STRAPI_LOCAL_EMAIL /
 * STRAPI_LOCAL_PASSWORD (.kiro/.env.test). Never log them.
 */
import { test, expect, type Browser, type Locator, type Page } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import { mkdirSync } from 'node:fs';

export interface KcConfig {
  /** kebab-case component name; the throwaway page slug is `kc-e2e-<kebab>`. */
  kebab: string;
  /** Title for the throwaway page. */
  pageTitle: string;
  /** The component's root on the rendered page. */
  section: (page: Page) => Locator;
  /** Frontend dev port when KC_FRONTEND_URL is unset (tenant1 3001, tenant2 3000). */
  fePort: number;
}

export const STRAPI = process.env.KC_STRAPI_URL ?? 'http://localhost:1337';
export const SETTLE_MS = Number(process.env.KC_CACHE_TIMEOUT_MS ?? 45_000);
const SHOTS_DIR = process.env.KC_SHOTS_DIR ?? 'test-results/kc-shots';
// Frontend screenshots only; the Strapi admin is never shot. Names are part of the evidence filenames (enum_matrix.py coverage reads them).
export const VIEWPORTS = [
  { name: 'desktop', width: 1440, height: 900 },
  { name: 'tablet', width: 768, height: 1024 },
  { name: 'mobile', width: 390, height: 844 },
];

let cfg: KcConfig;
let editUrl = '';
let shotSeq = 0;
export const configureKc = (c: KcConfig): void => { cfg = c; };
export const slug = (): string => `kc-e2e-${cfg.kebab}`;
const frontend = (): string => process.env.KC_FRONTEND_URL ?? `http://localhost:${cfg.fePort}`;

/** Branch checked out in the repo whose server listens on `port` (null if unknown). */
export function servedBranch(port: number): string | null {
  try {
    const pid = execFileSync('lsof', ['-nP', `-iTCP:${port}`, '-sTCP:LISTEN', '-t'], { encoding: 'utf8' }).split('\n')[0];
    if (!pid) return null;
    const out = execFileSync('lsof', ['-a', '-p', pid, '-d', 'cwd', '-Fn'], { encoding: 'utf8' });
    const cwd = out.split('\n').find((l) => l.startsWith('n'))?.slice(1);
    return cwd ? execFileSync('git', ['-C', cwd, 'branch', '--show-current'], { encoding: 'utf8' }).trim() || null : null;
  } catch {
    return null;
  }
}

/** Wrong branch served = testing the wrong code ("Unknown component: sections.x"). Unset KC_BRANCH_* = skipped. */
export function expectServedBranches(): void {
  for (const [name, port, want] of [
    ['Strapi', Number(process.env.KC_STRAPI_PORT ?? 1337), process.env.KC_BRANCH_STRAPI],
    ['BFF', Number(process.env.KC_BFF_PORT ?? 8080), process.env.KC_BRANCH_BFF],
    ['Frontend', Number(process.env.KC_FE_PORT ?? cfg.fePort), process.env.KC_BRANCH_FRONTEND],
  ] as const) {
    if (want) expect(servedBranch(port), `${name} on :${port} is serving the wrong branch`).toBe(want);
  }
}

export async function loginToStrapi(page: Page): Promise<void> {
  const email = process.env.STRAPI_LOCAL_EMAIL;
  const password = process.env.STRAPI_LOCAL_PASSWORD;
  if (!email || !password) test.skip(true, 'STRAPI_LOCAL_EMAIL/PASSWORD not set');
  // Strapi's guided tour pops over the list view at random and swallows clicks.
  const tourSkip = page.getByRole('button', { name: 'Skip', exact: true });
  await page.addLocatorHandler(tourSkip, async () => { await tourSkip.click(); });
  await page.goto(`${STRAPI}/admin`);
  if (page.url().includes('/auth/login')) {
    await page.getByLabel(/email/i).fill(email!);
    await page.getByLabel(/password/i).fill(password!);
    await page.getByRole('button', { name: /log ?in/i }).click();
    await page.waitForURL((u) => !u.pathname.includes('/auth'));
  }
  await selectDomain(page, process.env.KC_TENANT_DOMAIN_NAME ?? 'Tenant One');
}

/** Content writes are scoped to the active multi-domain cookie; Super Admin can't create pages (403). */
async function selectDomain(page: Page, name: string): Promise<void> {
  const item = page.getByRole('menuitem', { name: /select domain/i });
  await expect(async () => {
    await page.getByRole('navigation').locator('button[aria-haspopup=menu]').last().click(); // the user avatar menu
    await expect(item).toBeVisible({ timeout: 2_000 });
  }).toPass({ timeout: 20_000 });
  await item.click();
  const dialog = page.getByRole('dialog');
  await dialog.getByRole('row').filter({ hasText: name }).getByRole('checkbox').click();
  await dialog.getByRole('button', { name: /^select domain$/i }).click();
  await expect(dialog).toBeHidden();
}

// ── setup / teardown (call from beforeAll / afterAll) ─────────────────────────
/** Branch check, a 1440x900 admin page, login, and a fresh throwaway page. Returns the admin page. */
export async function kcSetup(browser: Browser): Promise<Page> {
  expectServedBranches();
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, storageState: process.env.KC_AUTH_STATE });
  const admin = await ctx.newPage();
  await loginToStrapi(admin);
  await createTestPage(admin);
  return admin;
}

export async function kcTeardown(admin: Page | undefined): Promise<void> {
  if (!admin) return; // beforeAll failed before the admin page existed
  await deleteTestPage(admin);
  await admin.context().close();
}

async function createTestPage(admin: Page): Promise<void> {
  await deleteTestPage(admin);
  await admin.goto(`${STRAPI}/admin/content-manager/collection-types/api::page.page/create`);
  await admin.locator('input[name=title]').fill(cfg.pageTitle);
  await admin.locator('input[name=slug]').fill(slug()); // auto-slug would split "E2E"
  await admin.getByRole('button', { name: /^save$/i }).click();
  await admin.waitForURL((u) => /api::page\.page\/[a-z0-9]+$/.test(u.pathname) && !u.pathname.endsWith('/create'));
  editUrl = admin.url();
}

/** Best-effort; never throws, so a cleanup failure can't mask the real result. Also removes crashed-run leftovers. */
export async function deleteTestPage(admin: Page): Promise<void> {
  try {
    const q = `?page=1&pageSize=10&filters[$and][0][slug][$eq]=${slug()}`;
    for (let i = 0; i < 3; i++) {
      await admin.goto(`${STRAPI}/admin/content-manager/collection-types/api::page.page${q}`);
      await expect(admin.getByText(/entr(y|ies) found|no content found/i).first()).toBeVisible({ timeout: 15_000 });
      const row = admin.getByRole('row').filter({ hasText: slug() }).first();
      if (!(await row.isVisible())) return;
      await row.getByRole('button', { name: /row actions/i }).click();
      await admin.getByRole('menuitem', { name: /delete/i }).first().click();
      await admin.getByRole('alertdialog').getByRole('button', { name: /confirm|delete/i }).last().click();
      await expect(row).toBeHidden();
    }
  } catch (err) {
    console.warn(`kc-e2e cleanup failed — remove page "${slug()}" by hand:`, err);
  }
}

// ── Strapi admin steps ───────────────────────────────────────────────────────
/** An input by its form name, e.g. field(admin, 'page.0.title'). */
export const field = (admin: Page, name: string): Locator => admin.locator(`input[name="${name}"]`);

export async function openEntry(admin: Page): Promise<void> {
  await admin.goto(editUrl);
  await expect(admin.locator('input[name=title]')).toBeVisible();
}

/** Add `displayName` to the page's dynamic zone (the "Add a component to …" button). */
export async function addComponent(admin: Page, displayName: string): Promise<void> {
  await admin.getByRole('button', { name: /add a component to/i }).click();
  await admin.getByRole('button', { name: new RegExp(`^${displayName}$`) }).click();
}

/** Re-open the saved entry; dynamic-zone entries load collapsed, so expand `displayName` and wait for `probeField`. */
export async function openFilledEntry(admin: Page, displayName: string, probeField: string): Promise<void> {
  await openEntry(admin);
  await admin.getByRole('button', { name: new RegExp(`^${displayName}$`) }).click();
  await expect(field(admin, probeField)).toBeVisible();
}

/** Pick `option` from the combobox labelled `label` (an enumeration field such as theme or type). */
export async function chooseOption(admin: Page, label: RegExp, option: string): Promise<void> {
  await admin.getByRole('combobox', { name: label }).click();
  await admin.getByRole('option', { name: option, exact: true }).click();
}

/** Switch the boolean field labelled `label` on or off. UNPROVEN selector (Strapi 5 renders booleans as a labelled switch);
 *  the first run that fails here should fix it HERE, once, and say so in the QA report. */
export async function setToggle(admin: Page, label: RegExp, on: boolean): Promise<void> {
  const sw = admin.getByRole('switch', { name: label });
  await ((await sw.count()) > 0 ? sw : admin.getByLabel(label)).first().setChecked(on);
}
/** Put an image from the story into the media field labelled `label`: a local file path (resolve the story's import or
 *  public/ path to the file in storybook-app), or an https URL (downloaded first). UNPROVEN selectors (Strapi 5's media
 *  dialog); the first run that fails here should fix it HERE, once, and say so in the QA report. */
export async function uploadMedia(admin: Page, label: RegExp, source: string): Promise<void> {
  let file = source;
  if (/^https:\/\//.test(source)) {
    const { mkdtempSync, writeFileSync } = await import('node:fs');
    const { tmpdir } = await import('node:os');
    const res = await fetch(source);
    if (!res.ok) throw new Error(`could not download the story image ${source}: ${res.status}`);
    file = `${mkdtempSync(`${tmpdir()}/kc-media-`)}/${source.split('/').pop()?.split('?')[0] || 'image.png'}`;
    writeFileSync(file, Buffer.from(await res.arrayBuffer()));
  }
  await admin.getByRole('button', { name: label }).or(admin.getByLabel(label)).first().click();
  const dialog = admin.getByRole('dialog');
  await dialog.locator('input[type=file]').setInputFiles(file);
  await dialog.getByRole('button', { name: /upload|finish/i }).last().click();
  await dialog.getByRole('button', { name: /^finish$/i }).click().catch(() => undefined);
  await expect(dialog).toBeHidden({ timeout: 30_000 });
}
/** Click the n-th repeatable "Add an entry" button on the page. */
export const addEntry = (admin: Page, nth: number): Promise<void> => admin.getByRole('button', { name: 'Add an entry' }).nth(nth).click();

/** Delete the repeatable row that contains the input `labelFieldName`. */
export async function deleteRow(admin: Page, labelFieldName: string): Promise<void> {
  const row = field(admin, labelFieldName).locator('xpath=ancestor::*[.//button[normalize-space(.)="Delete"]][1]');
  await row.getByRole('button', { name: 'Delete' }).click();
}

// ── publish, frontend polling, screenshots ───────────────────────────────────
export function shotPath(tag: string, suffix: string): string {
  mkdirSync(SHOTS_DIR, { recursive: true });
  return `${SHOTS_DIR}/${String(++shotSeq).padStart(2, '0')}-${tag.replace(/[^\w-]+/g, '-')}-${suffix}.png`;
}

/** Publish (not just Save): the frontend only shows the published version. The Strapi admin is never shot: the frontend
 *  is the evidence. The extra arguments are accepted, and ignored, so specs written for the older helpers still run. */
export async function saveAndPublish(admin: Page, _tag?: string, _opts: { adminShots?: boolean } = {}): Promise<void> {
  const publish = admin.getByRole('button', { name: /^publish$/i });
  await publish.click();
  await expect(publish).toBeDisabled(); // nothing left to publish once the document is published
  await expect(admin.getByText('Published', { exact: true }).first()).toBeVisible(); // header status badge
}

/** Poll the published page until `check` passes; fails on console errors, page errors or 5xx.
 *  With a `tag`, shoots the component at desktop, tablet and mobile once it passes. */
export async function expectOnFrontend(admin: Page, check: (section: Locator, page: Page) => Promise<void>, tag?: string): Promise<void> {
  const page = await admin.context().newPage();
  const problems: string[] = [];
  page.on('console', (m) => { if (m.type() === 'error') problems.push(`console: ${m.text()}`); });
  page.on('pageerror', (e) => { problems.push(`pageerror: ${e.message}`); });
  page.on('response', (r) => { if (r.status() >= 500) problems.push(`${r.status()} ${r.url()}`); });
  try {
    await expect(async () => {
      await page.goto(`${frontend()}/${slug()}`);
      const section = cfg.section(page);
      await expect(section).toBeVisible();
      await expect(section).not.toBeEmpty(); // a 200 with a blank body is a bug
      await check(section, page);
    }).toPass({ timeout: SETTLE_MS, intervals: [2_000, 3_000, 5_000] });
    expect(problems, 'browser errors / 5xx on the frontend').toEqual([]);
    if (tag) {
      for (const vp of VIEWPORTS) {
        await page.setViewportSize({ width: vp.width, height: vp.height });
        await cfg.section(page).screenshot({ path: shotPath(tag, `frontend-${vp.name}`) });
      }
    }
  } finally {
    await page.close();
  }
}
