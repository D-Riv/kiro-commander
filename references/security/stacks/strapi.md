# Strapi — what to hunt for (verify each against the live docs first: see `../freshness.md`)
Applies to the app (`src/api`, `config/`) and to every plugin (`src/plugins/<name>/server`, `admin`). The installed `@strapi/strapi`
version decides which rules apply: a v4 app is judged as v4, with a recommendation to move to the current major.
## Strapi 4 patterns that are deprecated or gone in Strapi 5
Strapi 5 replaced the Entity Service with the Document Service (`strapi.documents('api::x.x')`); `strapi.entityService` is deprecated
(https://docs.strapi.io/cms/migration/v4-to-v5/breaking-changes/entity-service-deprecated). Grep for these and report each use:
| Pattern | Why it matters for security | Move to |
|---|---|---|
| `strapi.entityService.` | Bypasses Document Service middlewares and the draft and publish model; numeric `id` instead of `documentId`, so access checks written for ids silently stop matching | `strapi.documents(uid).findOne/findFirst/findMany/create/update/delete/publish/unpublish/discardDraft/count`. The upgrade tool has a partial codemod: `npx @strapi/upgrade codemods ls` (on a plugin it lists every codemod) |
| `publicationState`, `published_at` writes | Drafts can leak or publish unintentionally | `status: 'published'` or `'draft'`, passed explicitly |
| `findPage`, entity-service decorators | Removed | `findMany` with pagination; Document Service middlewares via `strapi.documents.use(...)` |
| `strapi.query(` (v3) or `strapi.db.query(` for normal reads and writes | Skips validation, sanitization and lifecycle behaviour | Document Service; the Query Engine only when it cannot express the query |
| `strapi.db.lifecycles.subscribe`, `lifecycles.ts` doing cross-cutting work | Runs below the Document Service | Document Service middlewares, unless raw DB access is needed |
| `sanitizeEntity` from `@strapi/utils` (v3) | Gone | `strapi.contentAPI.sanitize.query/output` and `strapi.contentAPI.validate.query` with the correct schema |
| `populate: '*'`, `populate: true` on relations you do not need, any `populate=deep` plugin | Over-exposure that grows silently with the schema | Explicit `fields` and `populate`, at most 2 levels, via route-level middleware |
Also check the data shape consumers expect: v4 REST responses were nested under `data.attributes`; v5 is flat, with `documentId`.
## Strapi configuration and plugin security (both majors)
- `config/plugins.*`: GraphQL `depthLimit` and `amountLimit` set, `playgroundAlways` false and introspection off in production (`D9`); users-permissions registration closed or `allowedFields` set (`C2`); upload provider limits (`F1`).
- `config/middlewares.*`: `strapi::security` CSP not widened to `*` or `unsafe-eval`; `strapi::cors` an explicit origin allowlist (`G8`).
- `config/server.*` and `config/admin.*`: `APP_KEYS`, `API_TOKEN_SALT`, `ADMIN_JWT_SECRET`, `TRANSFER_TOKEN_SALT`, `JWT_SECRET` read from env with no fallback literal (`B1`, `B5`).
- Custom routes: `auth` set explicitly, a policy on every route that is not meant to be public, route-level middleware for fixed population (`C1`, `C3`).
- Custom controllers that do not extend the core factory: they must call `strapi.contentAPI.sanitize.output` and `sanitize.query` against the **right** schema, and check `ctx.state.auth` for anything that returns another user's data (`C2`, `D3`).
- Plugin bootstrap, cron and import code: no broad queries at startup, no `eval`, no unvalidated file parsing (`A8`, `F6`), no shelling out with request input.
- Plugin admin code (`admin/src`): no `dangerouslySetInnerHTML` without a sanitizer; targeted API calls with explicit `fields` and `populate`; no hardcoded colours (a quality note, not a finding).
- Plugin `package.json`: dependencies pinned to exact versions, `@strapi/*` versions equal to the app's, no `populate-deep` style plugin.
- Multi-tenant plugins: every query, cache key and token scoped by tenant (`C8`).
## Strapi version facts to look up, not remember
Latest `@strapi/strapi` (`npm view @strapi/strapi version`), the Node versions it supports (its `engines`), and any advisory for the installed version
(`gh api repos/strapi/strapi/security-advisories`). Strapi's upgrade tool (`npx @strapi/upgrade ...`, see https://docs.strapi.io/cms/upgrade-tool)
pins and upgrades `@strapi/*` together and applies codemods; always review its diff.
