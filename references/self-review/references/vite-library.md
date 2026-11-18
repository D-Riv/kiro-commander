# Vite / Rollup component library checklist

Loaded when the diff touches a published component library: build config, `package.json` exports, peer dependencies, or token generation scripts.

## Verify first
```bash
npm run build:lib 2>/dev/null || npm run build
ls dist/                                    # CJS, ESM, CSS, and d.ts all present
npm pack --dry-run                          # confirm only dist and docs ship
npx publint 2>/dev/null || true             # exports map sanity
```

## Package surface
- `exports` map has `types`, `import`, and `require` for the root entry, and the CSS entry is exported explicitly.
- `types` points at the generated declaration entry that actually exists after build.
- `sideEffects` lists CSS and SCSS so tree-shaking keeps styles but drops unused components.
- `files` includes only `dist` and docs. Source, stories, and tests do not ship.
- `react` and `react-dom` are peer dependencies with a range covering every consuming app. They never appear in `dependencies`.
- A new runtime dependency is justified in the PR and sized. Prefer peer or dev.

## Build
- Rollup or Vite externalises peers. A bundled second copy of React is Must Fix.
- Declaration files are generated from `tsconfig.lib.json`, which excludes stories and tests.
- CSS custom properties survive minification; check that the token layer is not inlined away.
- No absolute or machine-specific paths in config.

## Versioning and release
- Consumers pin this package exactly, so a breaking prop change requires a major bump and a changelog entry. A silent breaking change is Must Fix.
- Release automation commits (`chore(release)`) are not mixed into feature PRs.
- Token migration scripts are idempotent and their output is committed.

## Consumers
- After a prop or export change, grep the consuming frontends for the old name. Report which repos need a follow-up PR.
