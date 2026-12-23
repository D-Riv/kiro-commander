# Next.js and React — what to hunt for (verify against the live docs first: see `../freshness.md`)
Judge the repo by the installed `next` and `react` versions; look up the latest and any advisory before you call something current or vulnerable.
- **Server Actions and route handlers are public HTTP endpoints.** Authenticate and authorize inside each one; validate the input (`C1`, `D1`). A check only in a layout, a page or the UI is not a check.
- **Middleware (or `proxy.ts` on versions that renamed it) is not the gate.** An authorization bypass in this layer has shipped before (CVE-2025-29927); authorize where the data is read (`C1`).
- **Env:** nothing secret in `NEXT_PUBLIC_*` (`B1`); env read through one validated config module (`B5`).
- **HTML sinks:** every `dangerouslySetInnerHTML`, rich-text renderer and JSON-LD `<script>` is sanitized or escaped (`<` as `\u003c`) (`E1`, `E3`). The server pass of a sanitizer can be a no-op: check it.
- **Outbound and redirects:** `images.remotePatterns` narrow (the older `images.domains` is deprecated), no `rewrites()`/`redirects()` host built from request input, no open redirect from a `next` or `returnTo` parameter (`G3`, `G4`).
- **Headers:** security headers and CSP in config, checked on a production build, not `next dev` (`H1`, `H2`, `J5`).
- **Data fetching:** server-side secrets stay in server components and route handlers; a fetch that forwards a user's cookie or token to a third party is a finding (`G2`).
- **Errors:** `notFound()` for a genuine missing record, 500 for a transient upstream failure (`I6`); no stack traces or upstream error text in responses (`D10`).
- **Framework security releases:** React Server Components and Next.js have had critical advisories in the last year. Compare the installed `next`, `react` and `react-dom` with the latest patch of their line and with `https://github.com/vercel/next.js/security/advisories` and `https://react.dev/blog` before you rate this stack clean.
- **Config smells:** `typescript.ignoreBuildErrors`, `eslint.ignoreDuringBuilds`, `productionBrowserSourceMaps: true` on a public site, `poweredByHeader` left on (`A9`).
- **Group upgrades:** `next` with `eslint-config-next`; `react` with `react-dom` and their types (`A3`).
