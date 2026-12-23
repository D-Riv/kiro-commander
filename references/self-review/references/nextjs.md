# Next.js checklist

Loaded when the diff touches an App Router frontend. These frontends are thin: they query the BFF and adapt field names for the UI library. Business logic belongs in the BFF.

## Verify first
```bash
npm run lint && npm run test && npm run build
npm run typecheck 2>/dev/null || npx tsc --noEmit
```
`next build` catches server/client boundary violations that typecheck misses. Run it.

## Server and client boundary
- Default is a Server Component. `'use client'` is justified only by state, effects, event handlers, browser APIs, or an interactive library component.
- No data fetching inside a client component when a server parent could pass props.
- Nothing from `process.env` without the `NEXT_PUBLIC_` prefix is read in a client component. Anything with the prefix is public: check it holds no secret.
- Server-only modules (`server-only` import, DB clients, service tokens) are not imported from client files.

## Data fetching and caching
- Fetches declare their caching intent (`cache`, `next.revalidate`, or `dynamic`). Silent defaults change between Next versions.
- Tenant identification comes from the request (host, header, or middleware), never from a module-level constant. The same build serves every tenant.
- GraphQL fragments query only fields the component uses. Field names match the BFF schema exactly.

## Components
- Section components are thin adapters: rename fields, coalesce `null` to `undefined`, narrow strings with `as` to the union the UI library expects. Anything more is BFF work.
- UI comes from the shared component library, not reimplemented locally.
- Named exports, barrel-exported from the directory index.
- New sections are registered everywhere the integration checklist requires: fragment, fragment barrel, sections fragment, types, component, component barrel, constant, renderer. One missing step is Must Fix. The repo's own `.kiro/skills/pr-review` has the exact paths.

## Types
- No `any`. Use `unknown` and narrow.
- Nullability mirrors the GraphQL schema: nullable fields are `T | null`.
- Interface field names match the fragment field names exactly.

## Dependencies
- Internal packages (the UI library, plugins) are pinned exactly, no caret or tilde. Caret on an internal package is Must Fix.
- `eslint-config-next` and `@types/react*` majors match `next` and `react`.
- A lockfile change without a matching package.json change, or vice versa, is a question for the author.

## Routing and metadata
- New routes export `metadata` or `generateMetadata`.
- Dynamic segments validate their params and return `notFound()` on miss instead of rendering empty.
- Middleware changes are reviewed for every tenant, not the one the author tested.
