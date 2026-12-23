# Component kinds: static, collection, search, filter

Read by both `multi-tenant-component-create` (create) and `multi-tenant-component-update`. The first question for any component
is **where its content comes from**, because that decides what Strapi holds, what the BFF serves and what the frontend does.
The ticket records the answer as `content_source:`; `scripts/classify.py` makes a first guess from the Storybook source and the
person confirms it at intake. Build re-checks it in the plan ("Data source" section).

| `content_source` | What editors do in Strapi | Where the cards/results come from | Examples |
|---|---|---|---|
| `static` | fill every field (text, media, nested items) | the component's own fields | FeatureCards, ComparisonBox |
| `collection` | set **settings only** (title, first-batch count, load-more count, tag filter) | the shared content-feed query over a content collection | PostFeed (Tenant Two), InsightsFeed (Tenant One), BlogCards |
| `search` | usually nothing: it is a page route | the content-search query | SearchResults (the `/search` page) |
| `filter` | set settings only (title, placeholder, counts, button label) | **both** the filter options (from the collection's tag dimensions) and the results (the feed query) | FilterSection (Tenant Two) |

Not covered yet, so the plan must say "not covered by a playbook" and ask the person how to proceed instead of guessing: forms
(a form component has its own submission path), global shell parts (header, footer, navigation: site-wide singletons, not page
sections), and media/video embeds (third-party video hosts). `static` is the default for anything that fits none of the four.

## How classify.py decides (so you can sanity-check it)
- **collection**: a list prop whose items look like content entries (a date, a link, and a category/type or an image: `BlogCardProps`,
  `PostItemData`), paging props (`onLoadMore`, `hasMoreResults`, `initialCount`, `loadMoreCount`), a feed-like name (…Feed, …Posts).
- **search**: `query` plus `onSearch`/`totalCount`, a name with Search.
- **filter**: `dropdowns`, `onDropdownChange`, `activePills`, a name with Filter.
- **static**: editorial cards (`FeatureCardProps`: category, description, href, icon, no date), nested editorial fields.
`ask: true` means a person should confirm (a lone list of content-like cards is the usual doubt: it could be either).

## Reuse before new (the order to think in)
1. **Does the component already exist for another tenant?** `classify.py` lists same-named components in the other tenants' Storybook
   folders and the frontends that already render a feed. Tenants usually share the data and differ only in how it is drawn.
2. **Strapi:** `src/components/dynamic/*.json` holds the existing settings-only components (today `post-feed`, `filters-and-search`).
   - A new component in the same family (another layout of a feed) usually needs **no new Strapi component**: Tenant One's
     `InsightsFeed` renders the *same* `dynamic.post-feed` section that Tenant Two's `PostFeed` does, through its own adapter.
   - If an existing one nearly fits, **add optional fields** (a `type` enum for a layout; a new count or label). That is an update
     (`multi-tenant-component-update`), with its Impact section.
   - Create a **new `dynamic.*`** only for settings that don't exist yet. Keep it settings-only: never add card content fields.
3. **BFF:** the content queries are shared: `contentFeed(filterTagIds, filters, page, pageSize)`, `contentSearch(query, page, pageSize)`,
   `contentByPath`. A section's settings are served by its own GraphQL type (`TenantPostFeed`, `TenantFilterSection`). Reuse the queries.
4. **The item shape is a shared contract** (`docs/contracts/multi-tenant/collections/content-feed.md`; `TenantContentFeedItem`:
   title, href, image, imageAlt, publishDate, duration, assetType). If the new cards need data the item doesn't carry (an author, an
   excerpt), that is a change to a **collection contract that every tenant and every feed uses**: treat it as an update with the full
   Impact section, additive only unless the person approves a BREAKING plan. Never fake the missing field in the frontend.
5. **Frontend:** always per tenant: a section component, an adapter from the shared items to that tenant's UI component props, and
   the renderer case. This is usually the whole change when the Strapi and BFF layers already exist.

## What to build, per layer
**Strapi** (only when a new or changed setting is needed): a `src/components/dynamic/<name>.json`, settings only, `required` never,
a preview field (`component-preview`, story id per R2.4), registered in the `page` and `home` dynamic zones like any component.

**BFF** (only when Strapi changed): the section model `internal/models/tenant-strapi/section_<name>.go`, the GraphQL type
`api/graphql/tenant-strapi/sections-<name>.graphql`, the transform with defaults (counts default in the BFF, not the frontend), the
contract doc `docs/contracts/multi-tenant/components/<kebab>.md` (say "dynamic component: no content data here"), and the
usual wiring points. For `filter`, the dropdown options are built by `filter_section_service.go` from the tag dimensions
(`collection_attribute_tags`); never add options to Strapi by hand.

**Frontend**, following the nearest reference (read it in full before writing, on the base branch; names may have moved):
- Tenant Two feed: `src/common/components/sections/PostFeedSection.tsx` (initial items from the server, "load more" re-queries
  `/api/graphql` with `GET_CONTENT_FEED`, `mapToPostItems` adapter).
- Tenant One feed: `InsightsFeedSection.tsx` + `insights-feed-adapter.ts` (+ its test): a thin adapter from `ContentFeedItem` to
  the component's props (newest item = featured; unknown asset types fall back to one category).
- Filter: `FilterSectionSection.tsx`, `use-content-feed-filter.ts`, `filter-to-query.ts` (+ test): selections are tracked by option
  value and translated to tag IDs for the query's `filters`; an option that no longer resolves is skipped, never sent as undefined.
- Search: the `/search` route (`src/app/search/`) with `SearchResultsClient.tsx` over `contentSearch`; the query lives in the URL.
- Data in: the server fetch in `src/common/services/content-feed-service.ts`, passed down by `DynamicTemplate.tsx` and
  `ComponentRenderer.tsx` (props like `postFeedData`), and the query documents in `src/common/graphql/queries/`.
A new section follows the same shape: section component + adapter + adapter test + renderer case + (if new) query.

## The plan: a "Data source" section
Post the plan with `--data-source <collection|filter|search>` (`plan.py` then requires `## Data source`). It states: the
`content_source` and why; the collection and query used (`contentFeed`, `contentSearch`); the Strapi settings (and which existing
dynamic component is reused or why a new one); a small table mapping each item field to the card prop it fills, **and which card props
have no field** (the gaps: each one is either dropped from the design, defaulted, or a contract change); how paging works (server, client,
load-more size); and what an empty collection shows. For `search`, "Where it goes" names the route (for example `/search`) instead of a
content type.

## QA for dynamic components
Don't assert hard-coded card text: the content belongs to the collection.
- Read what the BFF returns for the same settings (`contentFeed` / `contentSearch`, on the stack's BFF) and assert the page shows
  those items: same titles, same order, first-batch count; "load more" adds the configured batch and stops at the end.
- Change a Strapi setting (a count, a tag) and assert the page follows. For `filter`, pick an option, assert the results narrow to
  the BFF's filtered answer, clear it, assert they come back; options must equal the BFF's dropdowns.
- Use the entries already in the stack's database copy. If there are too few to test paging, create throwaway entries (and delete
  them after, like the throwaway page). Never touch your own Strapi.
- Check the empty state (a tag with no entries). Screenshots as usual, tagged `dynamic-<what>`.

## Review checklist (when `content_source` is not `static`)
- [ ] The kind is right and the plan's Data source section matches what was built
- [ ] Strapi holds settings only: no card content fields, nothing `required`, a preview field, both dynamic zones
- [ ] An existing dynamic component was reused or extended where it fit; a new `dynamic.*` has settings that didn't exist before
- [ ] The shared item shape and the collection queries are unchanged, or the change is additive, tested and has the contract change-log entry with every tenant's impact
- [ ] The frontend is a thin section + adapter (+ test) in the pattern of the reference sections: no data fetched in the adapter, no business logic, nulls handled
- [ ] Filter options come from the BFF, not typed in; stale or missing options are skipped safely
- [ ] QA asserts against the BFF's response, covers paging, a setting change and the empty state
