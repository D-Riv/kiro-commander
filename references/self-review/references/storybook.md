# Storybook checklist

Loaded when the diff adds or changes components, stories, or theme tokens in a Storybook-driven UI library. Stories are the contract other repos and Strapi previews depend on.

## Verify first
```bash
npm run typecheck && npm run lint && npm run test
npm run build-storybook                      # broken stories fail here, not in typecheck
npx chromatic --dry-run 2>/dev/null || true  # if Chromatic is configured, note whether a baseline exists
```

## Story coverage
- Every new component has a `*.stories.tsx`. A component without stories is Should Fix; in a published library it is Must Fix.
- One story per meaningful variant and per state: default, disabled, error, loading, empty, long content, RTL if supported.
- Stories use `args` and `argTypes` so controls work. Hardcoded JSX-only stories are Should Fix.
- Tenant-specific stories live under the tenant folder and use that tenant's theme preset.
- `autodocs` tag is present for components meant to be consumed by other teams.

## Component API
- Props are typed with an exported interface. No `any`, no `React.FC` with implicit children.
- Required vs optional matches what the CMS will actually supply. A prop that is optional in the story but required in the type is drift.
- Form controls forward `ref`, accept `id`, `name`, `aria-*`, and spread rest props to the underlying element.
- Every input has an associated label, error text is linked with `aria-describedby`, and disabled state uses the native attribute.
- Interactive components handle keyboard: Enter/Space on custom buttons, Escape on dismissables, arrow keys on radio groups and selects.
- **Semantics**: also run `references/semantic-html.md` against every rendered component. Common misses here — a `div` with `onClick` instead of a `<button>`, stacked `div`s where a `<ul>`/`<ol>` belongs, a `<section>` or `<aside>` rendered as a bare `div`, heading levels picked for font size, redundant ARIA on elements that already carry the semantics.

## Theming and tokens
- Component CSS reads only component-scoped tokens (`--button-bg-general`), never tier tokens directly and never raw hex.
- New tokens are added to the default preset **and** every tenant preset, or documented as inheriting. A token in one preset only is Must Fix: the other tenants render unstyled.
- Token names follow the documented tier naming convention in `.kiro/steering/theming.md`.
- Responsive tokens use the `-tablet` / `-mobile` suffixes rather than ad-hoc media queries in component SCSS.

## Exports
- New components are exported from the directory index and from `src/components/index.ts`.
- Nothing internal (helpers, private subcomponents) is exported from the public barrel.

## Tests
- Interaction-heavy components have a `play` function or a Vitest test. Stories alone do not verify behaviour.
- Visual changes to existing components mention Chromatic snapshot updates in the PR description.
