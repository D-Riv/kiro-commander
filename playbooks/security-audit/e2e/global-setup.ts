/**
 * global-setup.ts — logs in to the Strapi admin ONCE per run (Strapi limits logins to 5 per 5 minutes unless the stack relaxed that), in a browser, then keeps
 * the browser session (storageState) for every page test and the admin token (KC_ADMIN_TOKEN) for every API test. Written into the run folder by scripts/audit_smoke.py.
 */
import { chromium } from '@playwright/test';
import { join } from 'node:path';
import { adminLoginToken, loginToStrapi } from './strapi-helpers';

export default async function globalSetup(): Promise<void> {
  // the API token is the one the login API gives (what qa_inventory.py probe recorded with), not the browser's
  process.env.KC_ADMIN_TOKEN = await adminLoginToken();
  const browser = await chromium.launch();
  try {
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();
    await loginToStrapi(page);
    await context.storageState({ path: join(process.env.KC_SMOKE_OUT ?? '.', 'auth.json') });
  } finally {
    await browser.close();
  }
}
