# Playwright checklist

Loaded when the diff adds or changes end-to-end tests. Coverage gaps are optional findings; correctness of specs that are in the diff is not.

## Verify first
```bash
npm run test:e2e                     # optional: only when the diff edits an existing spec or the user asks
npx playwright test --repeat-each=3 path/to/changed.spec.ts   # flake check for new or edited specs
```
A new spec that passes only 2 of 3 repeats is Must Fix, not "flaky on CI".

## Locators
- Role, label, text, or `data-testid` locators. CSS class or nth-child selectors are Should Fix: they break on the next styling change.
- No `page.waitForTimeout`. Wait on a condition: `expect(locator).toBeVisible()`, `toHaveText`, `waitForResponse`.
- Assertions use the auto-retrying `expect(locator)` form, not `expect(await locator.textContent())`.

## Isolation
- Each test sets up its own state. No test depends on another test having run first.
- Tests do not share a mutable module-level variable.
- `test.describe.configure({ mode: 'serial' })` needs a comment explaining why parallel is impossible.
- No `test.only` or `test.skip` left in. The config's `forbidOnly` catches `only` on CI; catch it here.

## Coverage (optional, Suggestion level only)
End-to-end coverage is never a blocking finding. Mention gaps under Suggestions.
- New interactive UI could have one spec covering the happy path and one error or empty state.
- Storybook-hosted components are tested through their story URL (`/iframe.html?id=...`) so the test targets the isolated component.
- Multi-tenant UI is tested with at least two tenant presets when the change is tenant-conditional.

## Configuration
- `trace: 'on-first-retry'` or stricter stays enabled. Removing traces is Should Fix.
- `retries` on CI stays at or below 2. Raising it hides flakes.
- Base URL comes from env with a local default, never hardcoded to a deployed host.
- Browser projects are not silently reduced; dropping WebKit or Firefox needs a stated reason.
