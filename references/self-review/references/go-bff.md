# Go BFF checklist

Loaded when the diff touches `*.go` or GraphQL schema files in a Go repo. The BFF sits between Strapi and the frontends: its job is to do the heavy transformation so frontends stay thin.

## Verify first
```bash
make fmt && git diff --stat        # formatter drift must be empty
make lint && make test && go vet ./...
govulncheck ./...                   # when go.mod or go.sum changed
```

## Errors and context
- Every error is wrapped with context: `fmt.Errorf("fetching page %q: %w", slug, err)`. Lowercase message, `%w` not `%v`.
- No `_ = err` without a comment saying why.
- `context.Context` is the first parameter of anything that does I/O. Never stored in a struct.
- Every outbound call has a deadline: `context.WithTimeout` per request, plus client-level timeouts. No `http.DefaultClient`.

## Concurrency
- Goroutines are bounded: `errgroup` with `SetLimit`, or a worker pool. An unbounded `go func()` in a request path is Must Fix.
- Shared maps and slices written from goroutines are guarded or built per goroutine and merged.

## GraphQL schema and resolvers
- Non-null (`!`) only when the transform guarantees a value. Nullable Strapi content stays nullable.
- Non-null list fields are initialised to an empty slice in the transform, never left nil.
- Every type and field has a `"""doc"""` comment. Enum-like strings document their values.
- Nested relationship resolution uses batching or a DataLoader. Look for a loop that calls a service per item.
- Field names match the transform's JSON tags match the frontend fragment. See `cross-stack-contracts.md`.

## Strapi transforms and populate
- Transforms use the safe accessors (`getStringAttr`, `getIntAttr`, `getBoolAttr`) and type-assert with `ok` guards.
- Relative media URLs are converted with the base-URL helper. A raw `/uploads/...` in output is Must Fix.
- Populate paths are explicit per nested field. `populate=*` on a repeatable or plugin relation is Must Fix (400s and over-fetching).
- The transform switch registers the new component under the exact Strapi key (`sections.name`).

## Caching and tenancy
- Cache keys include the tenant and follow `{entity}:{lookup}:{id}`. A key without the tenant is a cross-tenant leak: Must Fix.
- Every cache entry has a TTL. Invalidation is wired to the webhook, not TTL alone.
- No `KEYS *` in request paths.
- The tenant header is read once in middleware and passed via context, never re-parsed in handlers.

## Security
- JWT parsing sets allowed methods explicitly and rejects `none`.
- Webhook handlers verify the shared secret before decoding the body.
- Request bodies are bounded with `MaxBytesReader`.
- Nothing logs a token, key, or PII.

## Contracts and docs
- New or changed components have a matching file under `docs/contracts/` with the field list, enum mappings, and change log entry. Missing contract is Must Fix.
- File length stays under 200 lines; new transforms live in their own file.
