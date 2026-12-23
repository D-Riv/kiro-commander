# Semantic HTML checklist

Loaded on any diff that renders markup (components, pages, stories). Semantics are the foundation of accessibility: native elements carry behaviour, state, and keyboard support that `div`/`span` plus ARIA only imitate. Review markup for *meaning*, not just appearance.

Adapted from Schalk Neethling's MIT-licensed [`semantic-html`](https://github.com/schalkneethling/webdev-agent-skills/blob/main/semantic-html/SKILL.md) agent skill ([write-up](https://schalkneethling.com/posts/auto-improving-an-agent-skill-applying-karpathy-s-autoresearch-pattern-to-semantic-html/)). Content was rephrased for compliance with licensing restrictions.

## The one rule that catches most issues

**Native over ARIA.** If a native element gives you the semantics and behaviour you need, use it instead of bolting ARIA onto a generic element. A high `div` count paired with a high ARIA count on a component that isn't genuinely complex is the signal that someone patched around missing semantics instead of reaching for the right element.

## Elements over `div`/`span`

Flag a generic element whenever a native one carries the meaning:

| Content | Use | Not |
|---------|-----|-----|
| Something that performs an action | `<button>` | `<div onClick>` |
| Something that navigates to a URL | `<a href>` | `<div onClick>` / `<span role="link">` |
| A collection where the count matters (nav, results, gallery) | `<ul>` / `<li>` | stacked `<div>`s |
| Sequential or ranked items (steps, top-10) | `<ol>` | `<ul>` or `<div>`s with manual numbers |
| Term/description or label/value pairs (metadata, glossary) | `<dl>`/`<dt>`/`<dd>` | `<div>` pairs |
| Tangential content removable without breaking the page (sidebar, pull quote, ad, author bio) | `<aside>` | `<div class="sidebar">` |
| Primary page content (one per page, holds the `<h1>`) | `<main>` | `<div id="content">` |
| A labelled navigation region | `<nav>` | `<div class="nav">` |
| Self-contained, syndication-worthy content (card, post, comment) | `<article>` | `<div class="card">` |
| A labelled thematic region | `<section aria-labelledby>` | `<div class="section">` |
| Search / filter interface | `<search>` | bare `<div>` of inputs |
| Row-and-column data | `<table>` with `<caption>`, `<thead>`, `<th scope>` | stacked `<div>`s |

`<ol>` vs `<ul>`: order and rank are semantic. A ranked top-10 or a numbered process is an `<ol>`; use `reversed` for countdowns and `start` to begin at a value — both native, no JS.

`<aside>` test: would the page still be complete if this content were removed? Yes → `<aside>`. No (a "still need help?" CTA, a key-findings summary) → labelled `<section>`, because it serves the page's primary purpose.

## Landmarks and structure

- One `<main>` per page, and the primary `<h1>` lives **inside** it — not in a `<div>` between `<header>` and `<main>`. Screen reader users jump to `<main>` and otherwise land after the title.
- `<nav>` must be labelled (`aria-label` / `aria-labelledby`); keep the word "navigation" out of the label since AT already announces the role.
- `<section>` and `<form>` only become landmarks when labelled. An unlabelled `<section>` is semantically a `<div>` — either give it an accessible name or use a `<div>`.
- Pages with a nav or repeated header content before the main content need a skip link as the first focusable element, targeting `<main id="main-content" tabindex="-1">`. Sidebar navs placed late in the DOM also warrant a "skip to navigation" link.

## Headings

- One `<h1>` per page; don't skip levels (`h1` → `h3`). The heading sequence should read as a sensible outline on its own.
- **Heading level is structural, not visual.** Text styled large is not automatically an `<h3>`; text that looks like a heading but isn't one in the outline should be a `<p>` with a heading-style utility class. Choosing a level for its font size is a finding.
- Reusable components that render a heading should take the level as a prop (sensible default, e.g. `h3`) so they fit whatever section they land in.

## Interactive elements

- Buttons do things, links go places. A `<div>`/`<span>` with a click handler is a Must Fix: it loses keyboard access, focus, and role unless every one is re-added by hand.
- `disabled` on a `<button>` both announces state and blocks activation. `aria-disabled="true"` announces but does **not** prevent interaction — on an `<a>` it still focuses and activates; drop the `href` or use a real `<button disabled>`.
- Repeated action buttons ("Add to cart", "Read more") need unique accessible names so a screen reader's button list is usable. Keep the visible label and add context via `aria-label`, visually hidden text, or `aria-describedby` pointing at the item's heading.
- Lightweight dropdowns and non-modal overlays: prefer the native Popover API (`popover` + `popovertarget`) or a simple `<details>`/`<summary>` disclosure over a hand-built `role="menu"` pattern. The browser handles focus, light-dismiss, and `aria-expanded`. Reserve `role="menu"`/`menuitem` for true desktop-style application menus. `<details>`/`<summary>` is not a substitute where a `role="dialog"`/`role="menu"` widget is genuinely required.

## Forms

- Every input has an associated `<label>` — no exceptions. Visually hidden labels are fine; placeholders as labels are not (they vanish on input and read poorly). `aria-label` only when a real `<label>` genuinely can't be used.
- Group related controls with `<fieldset>`/`<legend>`, not `<section>`/`<h2>` — the legend gives AT persistent per-field context. This applies to settings sections, address blocks, consent checkboxes.
- Pair the `required` attribute with a visible indicator; hide the asterisk from AT (`aria-hidden`) since `required` already announces the state.
- Associate hint and error text with the input via `aria-describedby` (comma-separated IDs for both). Mark invalid inputs `aria-invalid="true"`; make error text actionable (name the problem and the fix).
- Wrap a search/filter interface — input **and** its filter selects — in one `<search>` or labelled `<form>`, not just the text input.

## ARIA: less is more

Redundant or wrong ARIA is a finding, not neutral — it clutters the tree and can mislead AT:

- `role="list"` on a `<ul>`, `role="presentation"` on `<img alt="">`, `aria-label` duplicating adjacent visible text → remove it; the native semantics are already correct.
- A `role` that changes a native element's announced role without changing its behaviour (`<input type="checkbox" role="switch">`) → wrong; the keyboard/state behaviour still says checkbox. Only add a `role` when you deliberately need different semantics and the behaviour actually matches.
- Decorative CSS `::before`/`::after` separators are already excluded from the accessibility tree — no `aria-hidden` needed (and `aria-hidden` as a CSS property is invalid). Only HTML separators need `<span aria-hidden="true">`.

## Severity for semantic findings

**The default is Must Fix.** Using a `div`/`span` where a proper HTML5 semantic element exists breaks standard document structure, and in this codebase that is always blocking. "It renders correctly" and "there's an existing pattern that does it the old way" are not reasons to downgrade — an established bad pattern in the library is itself a Must Fix to correct, not an excuse to repeat it.

| Finding | Severity |
|---------|----------|
| Interactive `<div>`/`<span>` with click handler instead of `<button>`/`<a>` | 🔴 Must Fix |
| Missing form label, keyboard trap, non-decorative image with empty `alt` | 🔴 Must Fix |
| Genuine list rendered as stacked `<div>`s; bare `<li>` outside a `<ul>`/`<ol>`; `<ul>` where order is meaningful (should be `<ol>`) | 🔴 Must Fix |
| Tangential content as a bare `<div>` instead of `<aside>`; self-contained content that should be `<article>`; a thematic region that should be a labelled `<section>` | 🔴 Must Fix |
| `<h1>` outside `<main>`; skipped heading levels; heading level chosen for visual size | 🔴 Must Fix |
| A control group without `<fieldset>`/`<legend>`; filter controls outside `<search>`/`<form>`; `<table>` data built from `<div>`s | 🔴 Must Fix |
| Redundant/incorrect ARIA (`role="list"` on `<ul>`, a `role` that fights native behaviour, `aria-label` duplicating visible text); unlabelled `<section>` acting as a landmark; missing skip link | 🔴 Must Fix |
| Prefer-native modernization (Popover API or `<details>` over a hand-built, but still semantically valid, ARIA menu) | 🟡 Should Fix |

Only genuinely optional refinements — swapping a working, semantically-valid ARIA widget for a newer native one — stay below Must Fix. Any time a `div` stands in for an element the HTML5 standard provides, flag it as blocking.

## Quick scan for a UI diff

- [ ] No `<div>`/`<span>` doing a button's or link's job
- [ ] Real lists use `<ul>`/`<ol>`/`<dl>`; ranked/ordered content uses `<ol>`
- [ ] Tangential content uses `<aside>`; primary regions use labelled `<section>`/`<article>`
- [ ] One `<h1>`, inside `<main>`, no skipped levels, levels chosen for structure not size
- [ ] Every input has a real label; control groups use `<fieldset>`/`<legend>`
- [ ] No redundant ARIA on elements that already carry the semantics
- [ ] Native disclosure/popover preferred over hand-built ARIA menu widgets

Full WCAG conformance needs manual assistive-technology testing — flag what you can verify statically and say what you cannot.
