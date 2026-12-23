# Secure by Default — Build, Change and Fix Standard
Project-agnostic security rules for **writing** code: new features, updates,
bug fixes, refactors, dependency bumps, config and CI changes. Use it while
building and in your own pre-PR check. Companion docs: `best-practices.md`
(reviewing code for vulnerabilities), `code-review.md` (reviewing a diff) and
`severity-rating.md` (rating findings).

Rules carry stable IDs (`S3`, `A2`). PRs and reviews cite the ID. **Never
renumber.** Append new rules at the end of a section; retire a rule by keeping
the ID and marking it `(retired)`. Stack notes at the end apply the rules to
Strapi, Go and Next.js; they add no new principles.

## Principles
1. **Least privilege.** Every token, role, route and process gets the minimum it needs.
2. **Default deny.** Allowlist queries, fields, origins, file types and hosts. Do not blocklist.
3. **Never trust the layer in front of you.** Authorize and validate where the data lives. A proxy, middleware, WAF or UI check can be bypassed or removed.
4. **All content is hostile**, including CMS content, feeds, webhooks and your own database. Validate on input, encode or sanitize on output.
5. **Fail closed.** A missing secret, config or permission rejects the request. It never skips the check.
6. **Cheap to detect, cheap to stop.** Keep logs, kill switches and rotatable secrets.
7. **Attackers chain small gaps.** Review each layer as if the one before it has already failed.

## How to use
| When | Do |
|---|---|
| Designing a feature, endpoint, content type or plugin | Answer the [design questions](#design-questions) first |
| Writing or fixing code | Follow the sections below that your change touches |
| Before opening a PR | Run the [pre-PR check](#pre-pr-check); mark skipped items `n/a (reason)` |
| Fixing a security bug | Follow [Fixing a vulnerability](#fixing-a-vulnerability) |

## Design questions
Answer these in the design doc or PR description before building.
1. Who can call this (anonymous, user, staff, service), and what is the worst each can do?
2. Which credential does it use? Is it the least privileged one? Can the caller steer what the credential does?
3. What data enters, where is it validated, and what happens with a huge body, thousands of repeated items, null, Unicode or `<script>`?
4. What data leaves? Could it leak other users' data, unpublished content, internals, secrets or PII? Does it echo input?
5. Where is it stored and rendered? Is it ever rendered as HTML, and who sanitizes it?
6. What does it call out to? Are the hosts fixed? What if the host is slow, hostile or redirects?
7. How does it fail: closed or open?
8. How do we turn it off without a deploy?
9. How would we notice abuse? What is logged, and who looks?
10. What does it add to the dependency tree, the CSP and the third-party inventory?
11. Could a cache serve one user's or tenant's response to another?
12. Does it change how existing stored data is rendered or transformed?
13. If the layer in front of it fails, is it still safe?

## A. Dependencies and supply chain
- **A1** · Apply framework, runtime and CMS security patches promptly. Subscribe to advisories for each.
  **Why:** scanners and attackers match version strings; one outdated framework can account for most findings.
- **A2** · Target the highest "fixed in" version across all advisories you are fixing, then take the latest patch of that line.
- **A3** · Update related packages as a group (framework and its lint config, React and its types, client and its integrations, runner and its companions). **Why:** mismatched majors cause failures that get blamed on the security change.
- **A4** · Commit the lockfile and install from it in CI and Docker (`npm ci`, `go mod verify`). **Why:** a drifting lockfile reintroduces vulnerable transitive versions.
- **A5** · Run the ecosystem audit (`npm audit`, `govulncheck`, `osv-scanner`) on a schedule and on dependency PRs. Triage by reachability, not only severity.
- **A6** · Pin and patch the runtime (Node, Go toolchain, base images). A runtime CVE is not fixed by upgrading packages.
- **A7** · Before adding a dependency: is it needed, maintained, and spelled right (typosquats)? Plugins run with full backend privileges, so review them like first-party code.
- **A8** · Libraries that parse untrusted files (spreadsheets, images, archives, XML) are a remote-code-execution and denial-of-service path. Review them and cap input size.
- **A9** · Do not suppress build or type errors (`ignoreBuildErrors`, `// @ts-nocheck`, ignored lint). Type errors cluster where validation bugs hide.
- **A10** · Never let a dev-only security downgrade reach production (`NODE_TLS_REJECT_UNAUTHORIZED=0`, `InsecureSkipVerify`, debug flags). Treat dev-server vulnerabilities as real for developer machines.

## B. Secrets, tokens and configuration
- **B1** · No secret in client-exposed config (`NEXT_PUBLIC_*`, `VITE_*`, bundled JS), code, tests, fixtures, logs, screenshots, PRs or chats.
- **B2** · One purpose per credential: read-only where reading is enough, upload-only where uploading is enough. Never a full-access token in an app that serves the public.
- **B3** · Rotate on exposure and when in doubt. Preserve evidence first. A token that was ever public stays valid until **revoked**; changing the env var does not revoke the old value. Verify by calling with the old token and expecting 401.
- **B4** · Never reuse an exposed value under a new name.
- **B5** · Load secrets from the environment or a vault through one config module. Validate required ones at startup and fail fast (principle 5).
- **B6** · Name each credential for its job (`UPLOAD_API_TOKEN`, not `API_TOKEN` in two apps). Remove env vars no code reads, in every environment.
  **Why:** shared generic names lead to one token doing two jobs, and a later downgrade silently breaks the other.
- **B7** · Document every security env var (name, purpose, required, example format). A PR that adds or renames one says so at the top of its deploy notes, with the order: set variable, merge, deploy, delete the old one.
- **B8** · No `.env` files in git except `*.example` with empty values. Check `git ls-files | grep -E '(^|/)\.env'`.
- **B9** · Scan **every** repo, including small and legacy ones, for committed secrets. If one is found, removing it is not enough: revoke it at the provider, review the provider's activity log, and search history (`git log -S NAME`).
- **B10** · Before deleting or downgrading a token, check its last-used date and search every repo for readers. A token's name is a label, not proof of use.
- **B11** · Know what each rotation breaks before you do it (session signing secrets log everyone out; salts that sign API tokens invalidate every token). Rotating the wrong one mid-incident causes an outage.
- **B12** · Fallbacks must not point at developer tooling (tunnels, localhost, test hosts). They widen the set of origins the app trusts.
- **B13** · Separate environments get separate credentials, tokens and databases.
- **B14** · Behavior keyed on an environment value (auth skip, introspection, debug output) takes the secure path for any unset or unknown value. Only explicitly named non-production values relax it.

## C. Authentication, sessions and authorization
- **C1** · Authorize at the data layer. Middleware and proxies are an extra layer, not the gate.
  **Why:** framework bugs have repeatedly let crafted URL variants skip middleware.
- **C2** · Authentication is not authorization. Check role or ownership wherever "logged in" is not enough, server-side. Public self-registration turns "any user" into "anyone".
- **C3** · Every route, resolver and handler declares its auth model explicitly. No `auth: false` or empty scope without a written reason. Frameworks that default to "any authenticated caller" need an explicit scope.
- **C4** · Login, logout and session routes: rate limit, lock out brute force, return generic errors that never reveal whether an account exists, and set cookies `HttpOnly`, `Secure`, `SameSite`.
- **C5** · JWTs: validate the signing algorithm explicitly, reject `none`, check expiry, keep them out of `localStorage` where possible.
- **C6** · Do not log credentials or PII, including the identifier of failed logins.
- **C7** · Never trust `Host`, `Origin` or `x-forwarded-*` for a security decision unless a trusted proxy sets them.
- **C8** · Multi-tenant code scopes every cache key, query filter and token by tenant. One tenant must never read or invalidate another's data.
- **C9** · After any framework or CMS upgrade or new content type, re-verify roles and permissions. New types start with permissions you did not choose.
- **C10** · Compromised accounts: block first, delete later. The records are evidence and their creation dates give the timeline.

## D. Input validation and data access
- **D1** · Validate type, size, count, shape and allowed fields at every trust boundary (query params, bodies, headers, cookies, webhooks, URL segments). Reject unexpected fields. Return 400 for malformed input, never 500.
- **D2** · Cap sizes and counts before parsing: body size, string length, page size, nesting depth, repeated items (for example GraphQL aliases).
  **Why:** cheap requests with expensive responses are the easiest denial of service.
- **D3** · Writes use a field allowlist. Never spread a request body into a create or update (mass assignment).
- **D4** · Parameterized queries only. Never interpolate input into SQL, filters, shell commands or templates. Audit how query-string values reach `where` clauses (filter injection).
- **D5** · Always paginate list endpoints with a default and a hard maximum.
- **D6** · When you parse a structured language (GraphQL, SQL, HTML, URLs), use a real parser. Aliases, fragments and encodings slip past string matching.
- **D7** · Allowlist **arguments**, not just names. A field allowlist alone lets `status: DRAFT` through.
- **D8** · Prefer server-held query documents: the client names an approved operation and supplies variables, and the server supplies the query text.
- **D9** · The service behind a proxy enforces its own limits (body size, depth, introspection off in production). The proxy is only one caller.
- **D10** · Do not reflect client input in errors. Return fixed messages for validation failures and keep internals out of responses. Test every flow that matched on the old message text (login and form errors) after changing error handling.
- **D11** · A generic lookup over several types or tables must be tested against **every** type with real data. Do not swallow errors per item; an unknown attribute otherwise becomes "not found" for every entry.
- **D12** · Draft, unpublished and soft-deleted data are excluded by default. State the visibility explicitly in code that reads it.
- **D13** · Know every copy of your data: derived, search-index, hidden and cached records. Include them in scans and know how they are rebuilt.

## E. Output, rendering and content
- **E1** · Sanitize all HTML from CMS, feeds or users on output with a maintained sanitizer and a strict config. Cover every raw-HTML sink (`dangerouslySetInnerHTML`, `innerHTML`, `v-html`, template `| safe`).
- **E2** · Know where sanitization runs. If it is a no-op on the server, the HTML reaches the browser unsanitized before hydration. Sanitize once at the layer every consumer shares, and again at the component if it renders HTML from props.
- **E3** · Escape `<` as `\u003c` in JSON embedded in a `<script>` (JSON-LD). Never put untrusted data into inline scripts.
- **E4** · Convert HTML to text by **decoding entities first, stripping tags second**, then removing leftover `<` and `>`. Test with encoded payloads.
- **E5** · Do not parse untrusted HTML by assigning it to `innerHTML` on a detached element (`<img onerror>` still fires). Use `DOMParser` or sanitize first.
- **E6** · Derive the sanitizer allowlist from what editors really produce, and test it on real content before merging. For inline CSS use a property allowlist with a value check (no `url(`, `expression`, `javascript`, escapes, comments) rather than all or nothing.
- **E7** · Validate every URL-bearing attribute you allow (`href`, `src`, `srcset`, `poster`, `action`). Keep only `http(s)` links from external content.
- **E8** · Keep accessibility attributes the sanitizer might drop (`alt`, `title`, list `start`).
- **E9** · External feeds (RSS, social) are reduced to plain text. They are attacker-influenced input.
- **E10** · A response that reports "XSS in JSON" is low risk only if it has `nosniff` and no client renders it as HTML. Stop the echo anyway.

## F. Files, uploads and media
- **F1** · Block scripts, HTML, scriptable SVG and executables at the application upload layer, in addition to any CDN rule. **Why:** a script on your own CDN passes origin allowlists.
- **F2** · Check every extension in the file name (`x.js.png`), the declared MIME type and, where possible, the content. File names lie.
- **F3** · The guard runs on every multipart route, including admin media libraries and import endpoints.
- **F4** · Upload credentials are upload-only and separate from read credentials.
- **F5** · Delete media through the application so the file leaves storage too. A database-only delete leaves the file online and breaks links.
- **F6** · Import endpoints require an authorized admin, enforce size limits and parse safely.
- **F7** · Rotating a storage or CDN key: rotate at the provider, update the app secret, redeploy, then test upload **and** delete before removing the old key.

## G. Network, redirects and outbound calls
- **G1** · Every outbound call has explicit connect, read and overall timeouts and propagates cancellation. Reuse one client per upstream. Never use a default client without timeouts.
- **G2** · Server-side fetches of user-influenced URLs are allowlisted by host and block private, link-local and cloud-metadata addresses, including after redirects (SSRF).
- **G3** · Redirect destinations are fixed, allowlisted or same-site. Never build a rewrite or redirect hostname from request input.
- **G4** · Image optimizers and proxies list only hosts you control the DNS of.
- **G5** · Verify TLS everywhere. Never disable certificate verification outside a gated local path.
- **G6** · OAuth: per-request `state` verified on callback; redirect URIs from validated env vars, never from request input.
- **G7** · Webhooks verify a shared secret or signature before processing. A missing configured secret rejects.
- **G8** · CORS uses an explicit origin allowlist, never `*` in production. Origin and key checks compare exactly, not by substring or prefix.
- **G9** · Public endpoints that store data are write primitives. Constrain them with allowlisted fields, bounded sizes, validated types and rate limits.
- **G10** · Rate-limit public endpoints at the app and at the edge. A limiter behind a proxy sees the proxy, so use a client IP it can trust.
- **G11** · Every side-effecting integration (tracking, CRM sync, feeds) has a kill switch. A disabled integration fails visibly and never reports success.

## H. Browser hardening and infrastructure
- **H1** · Send on every response: `X-Content-Type-Options: nosniff`, `Strict-Transport-Security`, `Referrer-Policy`, `frame-ancestors` (or `X-Frame-Options`) and a restrictive `Permissions-Policy`. Verify with `curl -I` against a production build, because a CDN can override them.
- **H2** · Roll out CSP in order: inventory third-party origins, ship `Report-Only`, fix violations with DevTools on real pages, enforce, then work toward dropping `unsafe-inline` and `unsafe-eval`. CSP limits the damage when sanitization fails.
- **H3** · No `http:` or `localhost` origins in a production CSP. Add dev origins from the build environment.
- **H4** · Add `sandbox` to external iframes with minimal flags. Never combine `allow-scripts` and `allow-same-origin` for content you do not trust. Test playback and interaction.
- **H5** · Inventory third-party scripts and review them regularly. Each runs with the page's privileges. Use Subresource Integrity where URLs are stable.
- **H6** · TLS 1.2 minimum, 1.3 preferred, AEAD ciphers only.
- **H7** · The CDN cache key varies on every header that changes the response (framework data and RSC headers, `Accept-Language`). **Why:** otherwise a poisoned cache serves the wrong variant.
- **H8** · CI: pin third-party actions, use OIDC with least-privilege trust, and never interpolate untrusted values (PR titles, branch names, issue bodies) into shell steps.
- **H9** · Containers: pinned base images, non-root user, minimal runtime image, no build-time secrets, `.dockerignore` excludes `.env`.
- **H10** · Test and preview routes are gated by environment or excluded from production builds.
- **H11** · A merge is not a deploy. After a security merge, confirm the production pipeline **succeeded**.
- **H12** · A fix in a layer behind a cache is not live until cached responses expire or are invalidated. Put the invalidation step in the deploy notes.

## I. Logging and detection
- **I1** · Log security events with context and without secrets or PII: failed logins, registrations, permission denials, rejected requests (and why), upload rejections, signature failures.
- **I2** · Know your retention for load balancer, CDN, WAF, app, audit and analytics logs. Retain long enough to investigate a slow incident.
- **I3** · Know what logs cannot show. Access logs omit request bodies; audit logs may cover only UI actions, so API and token writes can be invisible. Compare record timestamps with audit events to find out-of-band changes.
- **I4** · Alert on unexpected registrations, content published outside normal hours or by unknown accounts, 4xx and 5xx spikes, and latency or CPU spikes.
- **I5** · Run periodic content scans across every rich-text, JSON and link field for active tags, event handlers, dangerous URLs, internal or look-alike domains and your own telemetry endpoints. Search encoded forms (base64) of known indicators too.
- **I6** · Pages that are not found return **HTTP 404**, and 404 rates are monitored. A soft 404 (200 with a not-found body) hides breakage.
- **I7** · Export audit logs and version history at the start of an incident. They expire.

## J. Testing and verification
- **J1** · Every security fix ships with a test that fails without it. Pin easy-to-flip invariants: registration off, introspection off in production, allowlist contents.
- **J2** · Reproduce the exploit on the base branch **before** fixing, then show the same request fails after. Replay scanner payloads against a local production build.
- **J3** · Keep a guard test that runs the app's real client queries through the policy, asserting they are allowed and that unsafe variants are blocked.
- **J4** · Test permission changes with a **real** token of the exact type against a local instance, not by reading code.
- **J5** · Test with a production build, not only the dev server. Headers, caching and routing differ.
- **J6** · Test the user flows the change could break (login errors, search, filters, forms, media). Verify what "disabled" actually returns by sending the blocked request.
- **J7** · Compare failures against the **target** branch, not absolute counts. Use a clean install on a fresh worktree of the base.
- **J8** · For changes that alter rendered content (sanitizers, transforms), compare real production pages before and after, with a known-bad positive control.
- **J9** · Confirm the diff contains what the PR claims. Scripted edits must fail loudly when the pattern does not match.
- **J10** · After deploy, verify production by **content**, not status code, for every content type touched.
- **J11** · Unit tests do not touch the network or live services. Mark integration tests clearly and clean up everything they create.
- **J12** · Investigation SQL is read-only by default. Destructive steps dry-run in a transaction and end in `ROLLBACK` until a person changes it. Test scripts on a throwaway database seeded with planted problems **and** clean controls.

## Fixing a vulnerability
1. **Preserve evidence** before changing anything (logs, exports, affected records).
2. **Reproduce** on the base branch (J2).
3. **Fix the root cause once**, in shared code. Grep every caller of what you touch.
4. **Add the regression test** (J1) and the guard for the invariant.
5. **Check the whole class**, not only the instance: other routes, tenants, content types and repos with the same pattern.
6. **Rotate** anything exposed (B3), after evidence is saved.
7. **Ship to every supported branch** (hotfix and development). Cherry-pick with `-x`.
8. **Verify on production** after deploy (H11, J10), and watch error logs and 404 rates for a few days.
9. **Record the lesson.** Add or tighten a rule here with the next free ID.

## Triage of scanner reports
- Group findings by cause. One outdated dependency can explain most of a report.
- For each CVE decide: applies, mitigated by configuration, or not applicable, and write the reason (OS-specific, dev-only, destinations fixed, feature unused).
- Check the same pattern may exist some other way even when the named product is absent.
- Verify "possible XSS" in JSON responses (E10), but fix the echo regardless.
- Split application fixes from infrastructure fixes and give each an owner.
- Rescan after fixing. An aborted scan means partial coverage.

## Pre-PR check
Tick or write `n/a (reason)`. IDs point to the rule and its reason.
- [ ] No secret or PII in code, tests, logs, screenshots or PR text; nothing sensitive in client-exposed config `B1` `B5`
- [ ] New env vars validated, fail closed, documented, with deploy order in the notes `B5` `B7`
- [ ] Credentials are least privileged and named for their job `B2` `B6`
- [ ] New dependency justified, maintained, lockfile committed `A4` `A7`
- [ ] Explicit auth model; authorization at the data layer `C1` `C2` `C3`
- [ ] Inputs validated for type, size, count and fields; bad input returns 400 `D1` `D2` `D3`
- [ ] Queries parameterized; list endpoints paginated with a maximum `D4` `D5`
- [ ] Errors do not reflect input or leak internals `D10`
- [ ] Draft and deleted data excluded by default `D12`
- [ ] Every HTML sink sanitized; external URLs `http(s)` only `E1` `E7`
- [ ] Uploads and imports validated by name, type and size `F1` `F2` `F6`
- [ ] Outbound calls have timeouts; user-influenced URLs allowlisted `G1` `G2`
- [ ] Webhooks and OAuth verified; CORS allowlisted `G6` `G7` `G8`
- [ ] Rate limit and kill switch considered for public or side-effecting paths `G10` `G11`
- [ ] Headers and CSP unchanged or improved, checked on a production build `H1` `H2`
- [ ] Multi-tenant keys, filters and tokens scoped by tenant `C8`
- [ ] Security events logged without secrets or PII `I1`
- [ ] Regression test fails without the change; exploit reproduced on base; real token used for permission changes `J1` `J2` `J4`
- [ ] User-facing flows near the change tested; diff matches the description `J6` `J9`
- [ ] The PR states what is not covered

## Stack notes
Apply the rules above with these stack specifics. They sit beside
any style or framework guidance your team keeps for these stacks, which stays the source for style.

### Strapi (apps and plugins)
- Turn public registration off and force it off on boot, not only in the admin UI `C2`.
- Give every custom GraphQL resolver an explicit scope in `resolversConfig`, and give read-only tokens `find` and `findOne` on custom queries `C3` `J4`.
- Set `auth` explicitly on custom routes. Review Public and Authenticated roles after every upgrade or new content type `C9`.
- Enable only the anonymous actions you need (for example sitemap routes and the login callback) before turning Public off, then test them.
- In production: GraphQL introspection and playground off, `depthLimit` and `amountLimit` set `D9`.
- Use the Document Service with explicit `status`, `fields` and `populate`. No raw `db.query()` writes, no Entity Service, no `populate: "*"` `D3` `D12`.
- Document Service filters use **attribute names**, which can differ in case between types. Test lookups that loop over types against every type `D11`.
- Sanitize in fully custom controllers with `strapi.contentAPI.sanitize` against the correct schema.
- Add an upload guard at the CMS layer (names, MIME, scriptable SVG) and keep upload tokens separate from read tokens `F1` `F4`.
- Do not store integration tokens as fake admin API-token rows; use the settings store.
- Review admin users (Super Admin, MFA), transfer tokens and outbound webhooks regularly.
- Know that the audit log covers only admin-panel actions, and that API writes leave the earlier editor in `updated_by` `I3`.
- Rotation: `ADMIN_JWT_SECRET`, `JWT_SECRET`, `APP_KEYS`, `API_TOKEN_SALT` and `TRANSFER_TOKEN_SALT` each break something different `B11`.
- Hidden types and listing or search-index records are visible on the site even when editors cannot see them `D13`.

### Go services
- Never set `InsecureSkipVerify: true` outside a gated local path `G5`. Never use `http.DefaultClient`; set connect, read and overall timeouts and pass a `context.Context` with a deadline `G1`.
- Cap bodies with `http.MaxBytesReader` and reject unknown fields with `DisallowUnknownFields` `D1` `D2`.
- Validate JWT methods with `jwt.WithValidMethods` `C5`.
- Scope every cache key by tenant `C8`. Run `govulncheck` in CI `A5`.
- Disable introspection and debug output for every environment except explicitly named non-production ones `B14`.
- A BFF in front of GraphQL: parse queries, allowlist root fields and arguments, hold query documents on the server, never attach a server credential to client-steered operations `D6` `D7` `D8`.
- Do not echo upstream error text; map it to fixed messages, but leave upstream auth errors the frontend depends on intact `D10`.

### Next.js
- Never put secrets in `NEXT_PUBLIC_*` `B1`. Read env through one validated config module `B5`.
- Authorize in server components, route handlers and server actions. `proxy.ts` and middleware are not the gate `C1`.
- Sanitize every `dangerouslySetInnerHTML` and rich-text sink; remember the server pass may be a no-op `E1` `E2`.
- Escape JSON-LD (`<` as `\u003c`) `E3`.
- Set `images.remotePatterns` narrowly; never build `rewrites()` or `redirects()` hosts from request input `G3` `G4`.
- Keep security headers in config and verify them on a production build, not `next dev` `H1` `J5`.
- Mark pages that are not found with `notFound()` so they return 404, and surface transient upstream failures as 500 `I6`.
- Pin the Node version (`.nvmrc`, `engines`, Dockerfile) `A6`.

### Any other stack
Map each section to your language's equivalents: the parameterized-query API
(D4), the HTML sanitizer (E1), the HTTP client with timeouts (G1), the
dependency audit tool (A5) and the framework's auth hooks (C1 to C3). If a rule
has no equivalent, write `n/a (reason)` in the PR.

## Keeping this current
When an incident, scan or review teaches something new, add a rule to the
matching section with the next free ID, add a line to the pre-PR check that
cites it, and keep examples free of secrets, real hostnames, account IDs and
details of unfixed weaknesses. Track open issues in your private security
tracker, never here.
