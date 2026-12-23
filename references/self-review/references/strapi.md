# Strapi CMS checklist

Loaded when the diff touches a Strapi project: component or content-type schemas, lifecycles, plugins, webhooks, or generated types. Schemas here are the source of truth the BFF and frontends derive from.

## Verify first
```bash
npm run build                          # regenerates types/generated/*
git status --short types/ && git diff --stat types/   # must be empty after build
npm run lint 2>/dev/null; npm run test 2>/dev/null
```
Stale generated types are Must Fix.

## Schema design
- Field names are `snake_case`. Enum values have no typos: read each one aloud (`botton`, `seperator`, `horizonal`, `colum`, `grey`/`gray` mixups are the usual suspects).
- The field that selects a component's visual variant is named `type`. Any other name (`variant`, `layout`, `card_type`) breaks the BFF mapping convention: Must Fix.
- Combined enums use the `"value - modifier"` form so the BFF can split them.
- Media fields set `allowedTypes` and `multiple` explicitly. Video uses the video relation, not a media field.
- `required: true` where data integrity depends on it. Conditions use JSON Logic with `{ "var": "field" }`.
- Section components are registered in the page dynamic zone with the right prefix (`sections.*` or `dynamic.*`) and in the existing ordering.
- Nesting depth stays at two or fewer so populate paths remain tractable.
- Section components carry a preview custom field pointing at the Storybook URL, or the PR notes it as follow-up.

## Multi-tenant boundaries
- Every custom controller, service, and lifecycle scopes by tenant. A `find` without a tenant filter is Must Fix.
- Plugin-owned content types are not queried with `populate=*`.
- Tenant configuration lives in data or env, never in code branches keyed on a tenant name.
- Admin permissions for new content types are declared, not left to defaults.

## Code
- `strapi.documents()` API, not the deprecated Entity Service.
- No unbounded queries: every list has `limit` or pagination.
- Lifecycle hooks are idempotent and wrap errors with context.
- Webhook payloads and cache-invalidation model lists are updated when a new top-level collection type is added.
- TypeScript strict, no `any`, files under 200 lines.

## Migrations and data safety
- Renamed or removed fields ship with a migration or a documented backfill. Existing content must not silently lose data.
- Moved components (`sections.x` to `shared.x`) update every referencing schema and the BFF transform key.
- Plugin version bumps are pinned exactly and the lockfile matches.
