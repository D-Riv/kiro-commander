# Security — Severity Rating & CWE Classification

How to rate and classify a confirmed finding consistently. Companion to
`best-practices.md`. Severity classification follows the standard appsec model
of **exploitability × impact**; weakness ids come from the
[MITRE CWE catalog](https://cwe.mitre.org/) (used under the CWE Terms of Use,
with attribution).

## Severity Is What Two Answers Imply

Derive severity from the code itself, not from a gut feeling. Two questions:

### 1. Exploitability — how hard is it to trigger?

- Who can trigger it: over the network, or only local/physical access?
- What stands in the way: a defense to defeat, a non-default configuration, a
  runtime precondition?
- What privileges must the attacker already hold?
- Does a victim have to take part (click a link, open a file)?

Rate the access path the **code binds**. Never adjust for a deployment you
cannot see.

### 2. Impact — if triggered, what is the reasonable worst case?

- The effect on confidentiality, integrity, and availability of the system
  holding the code.
- Reach **beyond** the trust boundary only where the code demonstrably carries
  it there (SSRF into internal services, a credential that opens other systems).

## The Tiers

| Tier | Meaning |
|------|---------|
| **CRITICAL** | Severe impact and nothing in the way: network-reachable, simple, no precondition, no privileges, no victim. E.g. unauthenticated RCE, full auth bypass, wholesale data exposure. |
| **HIGH** | Severe impact on at least one property with a realistic path, but **one real hurdle**: required privileges, victim interaction, a deployment precondition, or a defense to defeat. |
| **MEDIUM** | A real vulnerability with bounded impact, or serious impact behind several restrictive conditions. Information disclosure and user enumeration belong here. |
| **LOW** | Limited impact and demanding exploitation: local/physical access, high privileges, or one property only partly affected. |

## Rules for Moving Between Tiers

- Required privileges, deliberate victim participation, or a non-default
  condition all but **rule out CRITICAL**.
- Impact limited on every property **rules out HIGH**.
- Code on a test, example, or debug path rarely has the reach claimed —
  re-examine before rating above MEDIUM.
- **Between two tiers, take the lower.** A false CRITICAL or HIGH costs readers
  more than a conservative rating.

## Severity Is Not Confidence

Keep them separate:

- **Severity** = how bad it is if the finding is real.
- **Confidence** (LOW / MEDIUM / HIGH) = how sure you are that it is real.

Uncertainty goes in `confidence`, never into a lowered severity. If you had to
leave part of the path untraced, say what stopped you and lower confidence —
don't quietly downgrade severity to hedge.

## Assigning the CWE Id

- Give the **single most specific** CWE id (`CWE-89`, not a list).
- Use a **Base or Class** entry the catalog allows for mapping — never a Pillar
  or a plain category.
- Name the **weakness the code has**, not the attack or its impact. The flaw
  that allows SQL injection is CWE-89, regardless of whether the impact is data
  theft or auth bypass.
- Two reviewers who agree on the weakness should land on the same CWE id and
  therefore the same category.

### Common ids for quick reference

| CWE | Weakness |
|-----|----------|
| CWE-22 | Path traversal |
| CWE-78 | OS command injection |
| CWE-79 | Cross-site scripting (XSS) |
| CWE-89 | SQL injection |
| CWE-306 | Missing authentication for critical function |
| CWE-352 | Cross-site request forgery (CSRF) |
| CWE-502 | Deserialization of untrusted data |
| CWE-798 | Use of hard-coded credentials |
| CWE-862 | Missing authorization |
| CWE-918 | Server-side request forgery (SSRF) |

> CWE™ is a trademark of The MITRE Corporation. CWE data is
> Copyright © 2006–2026, The MITRE Corporation, used under the
> [CWE Terms of Use](https://cwe.mitre.org/about/termsofuse.html).

## How the kiro-commander Security lane uses these tiers

The Security lane (`skills/cmdr-security/SKILL.md`) rates every finding with the tiers above and one extra rule: whether it
blocks the ticket.

| Tier | Lane severity | Blocks the ticket? |
|------|---------------|--------------------|
| CRITICAL | `critical` | yes |
| HIGH | `high` | yes |
| MEDIUM | `medium` | yes |
| LOW | `low` | no, goes to the person as a note |

- A finding is blocking only when **the change takes part in the attack path** (`code-review.md`). A flaw whose source, sink and
  guards read the same before the change is `pre-existing`: report it as a note, never as a blocker.
- A rule from `secure-by-default.md` that the diff breaks (for example a new route with no explicit auth, `C1`) is a finding in
  its own right. Rate it by exploitability and impact, and cite the rule ID next to the CWE id.
- A check you could not run (no dependency audit tool, no way to read the diff) is not a pass: report it as not run, and the
  lane hands the ticket to a person instead of approving it.
- Uncertainty goes in `confidence`, never in a lowered severity. A blocking finding you cannot trace to a concrete path stays
  a note with `confidence: low` and the lane says what stopped it.
