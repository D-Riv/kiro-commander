# `kiro-commander status` — read-only live snapshot

> Ported from super-board's status spec (MIT © Eric Tech), adapted to the
> pluggable board. This is the **only read-only verb** — it performs no board
> mutations and is safe to run during a `kiro-commander run`.

## Fast path — always prefer this

Run the script and relay its output verbatim:

```bash
python3 scripts/status.py                       # the workspace's bound board(s)
python3 scripts/status.py --config-name <name>  # just one board, when many are bound
```

Then:

1. **Print its stdout verbatim, inside a single fenced code block.**
2. **Stop.** Write nothing before or after the block.

The script reads the board through `board.py list-all` (so it works identically for
GitHub Issues and Monday, and aggregates across every bound board), renders the
80-column template below in one pass, and reads the newest comment on each Blocked
ticket for its reason tag.

### Do NOT, under any circumstances:

- **Do not** summarize, paraphrase, condense, or rewrite the output.
- **Do not** add a TL;DR, summary, intro, or outro around it.
- **Do not** collapse empty lanes onto one line, or merge the boxes.
- **Do not** strip the `▎Workers` / `▎Block reasons` / `▎Health` headers.
- **Do not** re-render the box-drawing characters or "fix" the alignment.

The fixed-width template is deliberate. If the output looks long, that **is** the
correct length — print it as-is.

## The template

```
📊 kiro-commander · <N> ticket(s) across <M> board(s)
────────────────────────────────────────────────────────────────────────────────
boards: <config names>

┌─ Backlog     [n] ──────────────────────────────────────────────────────────┐
│ #12 #11 #9   (queued, collapsed)                                             │   ← Backlog collapses to numbers
└──────────────────────────────────────────────────────────────────────────────┘
┌─ In Progress [n] ────────────────────────────────────────────────────────────┐
│ 🔨 #8  <title>                                                               │   ← one row per in-flight ticket
└──────────────────────────────────────────────────────────────────────────────┘
┌─ In Review   [n] …                                                           🔍
┌─ Security    [n] …                                                           🛡️
┌─ QA          [n] …                                                           🧪
┌─ Human Review [n] …                                                          👤   ← waiting for YOU️
┌─ Blocked     [n] …                                                           │   ← leading glyph = reason tag
┌─ Done        [n] ────────────────────────────────────────────────────────────┐
│ #3 #2   (merged, collapsed)                                                  │   ← Done collapses too
└──────────────────────────────────────────────────────────────────────────────┘

▎Workers  (from board state)                     ← tickets sitting in In Progress / In Review / Security / QA
▎Block reasons                                   ← grouped by reason emoji, counts, issue ids
▎Health                                          ← queue / in-flight / blocked / done counts
```

## Lanes

The eight board states, left to right: **Backlog · In Progress · In Review · Security · QA · Human Review · Blocked ·
Done**. Backlog and Done collapse to a line of ticket numbers; the middle lanes list each ticket with a glyph
(`🔨` building, `🧪` testing, `🔍` reviewing, `🛡️` auditing security, `👤` waiting for you, a reason emoji when blocked).
## Reason tags (Blocked)

The Blocked glyph comes from the newest comment on the ticket. The vocabulary:

| Emoji | Meaning |
|---|---|
| 🛡 | dependency gate |
| 🔐 | missing creds |
| 💳 | quota / billing |
| ❓ | ambiguous AC |
| ⚙ | infra / tooling |
| 🚫 | other (no recognised tag) |

A lane that blocks a ticket should leave a comment that **starts with** one of these
emoji, so `status` can classify it.

## Workers & Health — board-derived, not a log

super-board read a dispatcher-written run manifest for its Workers/Recent sections.
This port has no such log: the orchestrator drives the lanes with kiro-cli's
`subagent` tool, and the live view of that work is the **terminal** (kiro-cli streams
each subagent inline). So `status` derives "in flight" from the board itself — any
ticket in **In Progress**, **In Review**, **Security** or **QA** is a lane currently working — and the Health
line summarizes the lane counts. Re-run `status` any time for a fresh snapshot.
