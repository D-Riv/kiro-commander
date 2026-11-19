/**
 * kiro-commander e2e spec template — multi-tenant-component-create playbook (PLAYBOOK.md § 5).
 *
 * The QA lane copies this to  e2e/components/<component-kebab>.e2e.ts  in the TENANT FRONTEND repo
 * and fills ONLY the three "fill in per component" blocks. Everything generic (login, domain,
 * throwaway page, publish, polling, screenshots, cleanup) lives in kc-helpers.ts, copied once to
 * e2e/kc/kc-helpers.ts. Do not re-implement a helper here: if a step is missing or a selector broke,
 * fix kc-helpers.ts so every later spec benefits (and improve the pack copy in your report).
 *
 * ONLY copy where the frontend already has a Playwright runner (@playwright/test, a
 * playwright.config.* and a test:e2e script). The `.e2e.ts` suffix keeps Vitest from collecting it.
 * LOCAL regression suite, not CI: it drives the real Strapi admin on the isolated stack
 * (`scripts/stack.sh up`, then `set -a; . stack.env`). Keep `test:e2e` out of the default CI run.
 *
 * What it proves, on a throwaway page `kc-e2e-<kebab>` (removed after): add the component and fill
 * every field, publish → renders; edit a text field; switch each variant; add then remove a
 * repeatable item. Tagged steps also write the PR evidence screenshots (see kc-helpers.ts).
 * Known gap: components that embed a form can't prove "edit takes effect" (tickets/form-edit-stale-page-cache.md).
 */
import { expect, test, type Locator, type Page } from '@playwright/test';
import {
  addComponent, chooseOption, configureKc, expectOnFrontend, field, kcSetup, kcTeardown, openEntry, openFilledEntry, saveAndPublish,
} from '../kc/kc-helpers';

// ── fill in per component (1/3): identity ────────────────────────────────────
const COMPONENT = '<Display name in the dynamic-zone picker>'; // e.g. 'Comparison Box'
const FIRST_FIELD = 'page.0.<first field name>'; // an input[name] that exists once the component is expanded
configureKc({
  kebab: '<component-kebab>',
  pageTitle: `KC E2E ${COMPONENT}`,
  section: (page) => page.locator('<css of the component root>'), // prefer a data-testid if the component has one
  fePort: 3001, // aplus 3001, primax 3000
});
const BEFORE = 'KC E2E before';
const AFTER = 'KC E2E after';
const TEXT_FIELD = 'page.0.<text field name>';
// Variants: the enumeration's label in Strapi, the option to choose, and what proves it on the page.
const VARIANTS: { label: RegExp; option: string; assert: (s: Locator) => Promise<void> }[] = [
  // { label: /theme/i, option: 'Dark', assert: async (s) => expect(s).toHaveAttribute('data-dark-mode', 'true') },
];

// ── fill in per component (2/3): fill every field ────────────────────────────
async function fillEveryField(admin: Page): Promise<void> {
  // TODO(per component): fill EVERY field the schema defines incl. nested components and media.
  //   Put BEFORE in TEXT_FIELD. Helpers: field(admin, name).fill(..), addEntry(admin, n), chooseOption(..).
  await field(admin, TEXT_FIELD).fill(BEFORE);
}

test.describe.configure({ mode: 'serial' });
test.describe(`${COMPONENT} — Strapi → frontend`, () => {
  let admin: Page;
  test.beforeAll(async ({ browser }) => { admin = await kcSetup(browser); });
  test.afterAll(async () => { await kcTeardown(admin); });

  test('add the component, fill every field, publish → renders', async () => {
    await openEntry(admin);
    await addComponent(admin, COMPONENT);
    await fillEveryField(admin);
    await saveAndPublish(admin, 'add-component');
    // ── fill in per component (3/3): what must be on the page ──
    await expectOnFrontend(admin, async (s) => {
      await expect(s).toContainText(BEFORE);
      // TODO(per component): one assertion per acceptance criterion (order, optional parts hidden, icons, counts).
    }, 'add-component');
  });

  test('editing a text field takes effect', async () => {
    await openFilledEntry(admin, COMPONENT, FIRST_FIELD);
    await field(admin, TEXT_FIELD).fill(AFTER);
    await saveAndPublish(admin);
    await expectOnFrontend(admin, async (s) => {
      await expect(s).toContainText(AFTER);
      await expect(s).not.toContainText(BEFORE);
    });
  });

  for (const v of VARIANTS) {
    test(`variant "${v.option}" takes effect`, async () => {
      await openFilledEntry(admin, COMPONENT, FIRST_FIELD);
      await chooseOption(admin, v.label, v.option);
      await saveAndPublish(admin, `variant-${v.option}`);
      await expectOnFrontend(admin, v.assert, `variant-${v.option}`);
    });
  }

  // Repeatable items: add one (addEntry + fill), publish, expect count + 1; deleteRow, publish, expect count again.
  // Keep it only when the component has a repeatable; delete this comment otherwise.
});
