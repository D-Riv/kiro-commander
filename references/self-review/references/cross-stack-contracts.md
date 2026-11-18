# Cross-stack contract tracing

Loaded whenever a diff touches any link in the content pipeline. One renamed field breaks every downstream repo silently: the query succeeds, the component renders nothing.

## The chain

```
Strapi component schema (snake_case field, enum values)
  → BFF transform (reads snake_case, emits camelCase JSON tag)
    → BFF GraphQL type (camelCase field, nullability)
      → Frontend fragment (queries the camelCase field)
        → Frontend type interface (same name, nullability mirrored)
          → Section adapter component (maps to UI prop names)
            → UI library component props (Storybook is the reference)
```

## Procedure

1. List every field the diff adds, renames, or removes.
2. For each field, open the sibling repos and check the name at every link. Local checkouts typically sit next to each other; the BFF keeps contracts under `docs/contracts/`.
3. Record the result in a table in the review:

| Field | Strapi | BFF transform | GraphQL | Fragment | Type | UI prop | Status |
|-------|--------|---------------|---------|----------|------|---------|--------|
| card variant | `type` | `type` | `type` | `cardVariant` | `cardVariant` | `variant` | drift at fragment |

4. Any row with drift is Must Fix, even when the PR only touches one repo. The finding names the other repo and file that needs the matching change.

## Rules of the chain
- The Strapi variant field is `type`. The BFF splits combined enums; frontends never parse them.
- The BFF converts relative media URLs to absolute. Frontends never prepend a base URL.
- Nullability flows downstream: nullable in Strapi means nullable in GraphQL means `T | null` in the frontend type. A frontend type that tightens nullability is drift.
- Buttons, links, and media reuse the shared sub-types at every layer. A component-specific button type is drift.
- Enum values are compared character by character across repos. Case and separator differences count.
- A new section component exists in all seven places or the PR description names which repo carries the follow-up.

## Multi-tenant angle
- Tenant-specific overrides (theme presets, tenant story folders, tenant config) are added for every tenant the component ships to, or the PR states which tenants are excluded and why.
- Nothing in the chain hardcodes a tenant name to select behaviour.
