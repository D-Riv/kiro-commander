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
 * What it proves, on a throwaway page `kc-e2e-<kebab>` (removed after): add the component and fill every field with the
 * STORY'S OWN content (its text and images, so the screenshots look like Storybook), publish → renders; edit a text field
 * and put it back; EVERY value of every enum field and both states of every toggle, one field at a time with the others at
 * their defaults; add then remove a repeatable item. Only the variant tests take screenshots, and only of the frontend
 * (desktop, tablet, mobile): that table is the PR evidence. Every other test asserts without a picture.
 * Known gap: components that embed a form can't prove "edit takes effect" (a known stale page-cache issue).
 */
import { expect, test, type Locator, type Page } from '@playwright/test';
import { readFileSync } from 'node:fs';
import {
  addComponent, chooseOption, configureKc, expectOnFrontend, field, kcSetup, kcTeardown, openEntry, openFilledEntry, saveAndPublish, setToggle,
  uploadMedia,
} from '../kc/kc-helpers';

// ── fill in per component (1/3): identity ────────────────────────────────────
const COMPONENT = '<Display name in the dynamic-zone picker>'; // e.g. 'Comparison Box'
const FIRST_FIELD = 'page.0.<first field name>'; // an input[name] that exists once the component is expanded
configureKc({
  kebab: '<component-kebab>',
  pageTitle: COMPONENT, // the throwaway page is found and removed by its slug (kc-e2e-<kebab>), not its title
  section: (page) => page.locator('<css of the component root>'), // prefer a data-testid if the component has one
  fePort: 3001, // tenant1 3001, tenant2 3000
});
// ── fill in per component (1a/3): the story's content ─────────────────────────
// Copy the text and images from the component's story (the `args` of the default story in storybook-app's *.stories.tsx),
// so what QA publishes and screenshots matches Storybook. Never invent text ("KC E2E", "Lorem"): the first test checks
// every text value below appears in the story file (KC_STORY_FILE). Images: the story's file path or https URL.
const CONTENT = {
  text: {
    // 'page.0.<field name>': '<the exact string from the story args>',
  } as Record<string, string>,
  images: [
    // { label: /<media field label>/i, source: '<path in storybook-app, or https URL from the story>' },
  ] as { label: RegExp; source: string }[],
};
const TEXT_FIELD = 'page.0.<a text field from CONTENT.text>';
const ORIGINAL = (): string => CONTENT.text[TEXT_FIELD] ?? '';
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
  // TODO(per component): fill EVERY field the schema defines, incl. nested components and media, from CONTENT.
  //   Helpers: field(admin, name).fill(..), addEntry(admin, n), chooseOption(..), uploadMedia(admin, label, source).
  for (const [name, value] of Object.entries(CONTENT.text)) await field(admin, name).fill(value);
  for (const img of CONTENT.images) await uploadMedia(admin, img.label, img.source);
}

test.describe.configure({ mode: 'serial' });
test.describe(`${COMPONENT} — Strapi → frontend`, () => {
  let admin: Page;
  test.beforeAll(async ({ browser }) => { admin = await kcSetup(browser); });
  test.afterAll(async () => { await kcTeardown(admin); });

  // Fails first, before any shot is taken, when a value in the schema has no test below.
  test('the content comes from the story, not from QA', () => {
    const file = process.env.KC_STORY_FILE;
    expect(file, 'set KC_STORY_FILE to the component\'s *.stories.tsx in storybook-app').toBeTruthy();
    const story = readFileSync(file as string, 'utf8');
    const values = Object.values(CONTENT.text);
    expect(values.length, 'CONTENT.text is empty: copy the story\'s text').toBeGreaterThan(0);
    const invented = values.filter((v) => /kc[ -]?e2e|lorem ipsum dolor sit amet, consectetur/i.test(v) && !story.includes(v));
    expect(invented, 'placeholder text QA made up instead of the story\'s').toEqual([]);
    expect(values.filter((v) => !story.includes(v)), 'text that is not in the story file (copy it exactly)').toEqual([]);
    expect(CONTENT.text[TEXT_FIELD], 'TEXT_FIELD must be one of the CONTENT.text fields').toBeTruthy();
  });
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
    await saveAndPublish(admin);
    // ── fill in per component (3/3): what must be on the page ──
    // The `default` shots are shown on the PR only when the component has no enum or toggle at all.
    await expectOnFrontend(admin, async (s) => {
      await expect(s).toContainText(ORIGINAL());
      // TODO(per component): one assertion per acceptance criterion (order, optional parts hidden, icons, counts).
    }, VARIANTS.length ? undefined : 'default');
  });
  test('editing a text field takes effect, then it is put back', async () => {
    const edited = `${ORIGINAL()} (edited)`;
    await openFilledEntry(admin, COMPONENT, FIRST_FIELD);
    await field(admin, TEXT_FIELD).fill(edited);
    await saveAndPublish(admin);
    await expectOnFrontend(admin, async (s) => { await expect(s).toContainText(edited); });
    await openFilledEntry(admin, COMPONENT, FIRST_FIELD);
    await field(admin, TEXT_FIELD).fill(ORIGINAL()); // the variant screenshots that follow show the story's text
    await saveAndPublish(admin);
    await expectOnFrontend(admin, async (s) => { await expect(s).not.toContainText(edited); });
  });
  // One field at a time: every value of it, the others untouched. These are the only screenshots: the frontend at desktop,
  // tablet and mobile for each value, which the PR shows as one row per value.
  for (const name of Array.from(new Set(VARIANTS.map((v) => v.field)))) {
    VARIANTS.filter((v) => v.field === name).forEach((v) => {
      test(`${name} = "${v.option}" takes effect`, async () => {
        await openFilledEntry(admin, COMPONENT, FIRST_FIELD);
        if (v.kind === 'toggle') await setToggle(admin, v.label, v.option === 'on');
        else await chooseOption(admin, v.label, v.option);
        await saveAndPublish(admin);
        await expectOnFrontend(admin, v.assert, `variant-${name}-${v.option}`);
      });
    });
  }
  // Repeatable items: add one (addEntry + fill with the story's next item), publish, expect count + 1; deleteRow, publish,
  // expect count again. No screenshots. Keep it only when the component has a repeatable; delete this comment otherwise.
});
