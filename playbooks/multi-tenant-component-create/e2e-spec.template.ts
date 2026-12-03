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
 * every field, publish → renders; edit a text field; EVERY value of every enum field and both states of every toggle, one
 * field at a time with the others at their defaults; add then remove a repeatable item. Tagged steps also write the PR
 * evidence screenshots (see kc-helpers.ts): the frontend at desktop, tablet and mobile for every value, the Strapi admin once per field.
 * Known gap: components that embed a form can't prove "edit takes effect" (tickets/form-edit-stale-page-cache.md).
 */
import { expect, test, type Locator, type Page } from '@playwright/test';
import { readFileSync } from 'node:fs';
import {
  addComponent, chooseOption, configureKc, expectOnFrontend, field, kcSetup, kcTeardown, openEntry, openFilledEntry, saveAndPublish, setToggle,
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
// ── fill in per component (1b/3): every enum value and toggle ─────────────────
// Never write this list from memory. Generate it from the Strapi schema, then run with KC_ENUM_MATRIX=<that file>:
//   python3 ~/.kiro/skills/kiro-commander/scripts/enum_matrix.py matrix <Component> --strapi <strapi worktree> --out <file>
// (an UPDATE ticket adds --only <the enum fields the change touches>). One entry per value, grouped by field, in the matrix's
// order: the schema default LAST, so each field is tested on its own and leaves the component at its defaults for the next.
// `field` is the matrix name, `label` the field's label in Strapi, `option` the value ('on' / 'off' for a toggle), and
// `assert` what proves it on the page (a class, data attribute, text or role, not just "visible").
interface VariantCase { field: string; label: RegExp; option: string; kind?: 'toggle'; assert: (s: Locator) => Promise<void> }
const VARIANTS: VariantCase[] = [
  // { field: 'type', label: /^type$/i, option: 'Dark', assert: async (s) => expect(s).toHaveAttribute('data-dark-mode', 'true') },
  // { field: 'type', label: /^type$/i, option: 'Light', assert: async (s) => expect(s).not.toHaveAttribute('data-dark-mode', 'true') },
  // { field: 'show_icon', label: /show icon/i, kind: 'toggle', option: 'off', assert: async (s) => expect(s.locator('svg')).toHaveCount(0) },
];
// field -> the value it rests at, only for a field whose schema has no default (the add-component test must set it).
const BASE: Record<string, string> = {};
// 'field=value' -> why it cannot be exercised on the stack. Reported to the person, never silent.
const WAIVED: Record<string, string> = {};
interface MatrixField { field: string; values: string[]; default: string | null }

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

  // Fails first, before any shot is taken, when a value in the schema has no test below.
  test('every enum value and toggle in the Strapi schema has a test', () => {
    const file = process.env.KC_ENUM_MATRIX;
    expect(file, 'set KC_ENUM_MATRIX to the file written by enum_matrix.py matrix').toBeTruthy();
    const fields = (JSON.parse(readFileSync(file as string, 'utf8')) as { fields: MatrixField[] }).fields;
    const problems: string[] = [];
    for (const f of fields) {
      const mine = VARIANTS.filter((v) => v.field === f.field);
      const have = new Set(mine.map((v) => v.option));
      for (const value of f.values) {
        if (!have.has(value) && !WAIVED[`${f.field}=${value}`]) problems.push(`${f.field}=${value} has no test`);
      }
      const rest = BASE[f.field] ?? f.default;
      if (rest === null) problems.push(`${f.field} has no default in the schema: set BASE['${f.field}'] to the value the add-component test leaves it at`);
      else if (mine.length > 0 && mine[mine.length - 1]?.option !== rest) problems.push(`${f.field}: the last test must set "${rest}" (its resting value)`);
    }
    const known = new Set(fields.map((f) => f.field));
    for (const v of VARIANTS) if (!known.has(v.field)) problems.push(`${v.field} is not in the matrix (a typo, or an update that did not list it in --only)`);
    expect(problems, 'enum and toggle coverage').toEqual([]);
  });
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

  // One field at a time: every value of it, the others untouched. The frontend is shot at desktop, tablet and mobile for each
  // value; the Strapi admin is shot once per field (on its first value), because the admin looks the same for every value.
  for (const name of Array.from(new Set(VARIANTS.map((v) => v.field)))) {
    VARIANTS.filter((v) => v.field === name).forEach((v, i) => {
      test(`${name} = "${v.option}" takes effect`, async () => {
        await openFilledEntry(admin, COMPONENT, FIRST_FIELD);
        if (v.kind === 'toggle') await setToggle(admin, v.label, v.option === 'on');
        else await chooseOption(admin, v.label, v.option);
        const tag = `variant-${name}-${v.option}`;
        await saveAndPublish(admin, tag, { adminShots: i === 0 });
        await expectOnFrontend(admin, v.assert, tag);
      });
    });
  }

  // Repeatable items: add one (addEntry + fill), publish, expect count + 1; deleteRow, publish, expect count again.
  // Keep it only when the component has a repeatable; delete this comment otherwise.
});
