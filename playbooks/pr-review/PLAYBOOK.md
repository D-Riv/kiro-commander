# Review someone else's PR (`kc review`, `kc rereview`)
Reviews a pull request someone else wrote. It needs only `gh` (logged in); no board, ticket or onboarding. You are the
host agent (`kc-review`): the `cmdr-pr-review` sub-agent reads and judges, you show the comment and only post after the person's yes.
`<pack>` is `~/.kiro/skills/kiro-commander`; run scripts as `python3 ~/.kiro/skills/kiro-commander/scripts/<name>` from the workspace, never by cd-ing into the pack.
1. **Read.** `python3 scripts/pr_review.py fetch <url>` (a bad URL exits 2; relay it). Tell the person in one line which PR
   it is (title, author, size) and, from `review`, whether this is round 1 or a re-review (round N, who reviewed last, the commits
   since, how many findings are still open, and whether the author replied). The rounds belong to the PR, not to you: if a teammate
   posted round 2, yours is round 3 and picks up their open findings.
   **Sibling PRs.** `siblings` lists the other PRs this one ships with (the Strapi, BFF and frontend PRs of one component, found from
   the links in their descriptions), in merge order. When there are open ones, say so in that same message ("This is the Strapi PR of
   a set: BFF #122, frontend #37. I'll review all three together, then show you one comment per PR.") and review them all unless
   the person says "just this one". Merged or closed siblings are read for context only. A sibling that is `up_to_date` with nothing
   open is not reviewed again.
2. **Review.** Dispatch `cmdr-pr-review` ONCE with every PR url in the set (it runs `fetch` and `checkout` for each and follows
   `playbooks/pr-review/REVIEWER.md`). It reviews them as one change, so a field renamed in Strapi but not in the BFF or the frontend
   is caught, and returns one `payload.json` per PR.
3. **Preview, one PR at a time, in merge order (Strapi, BFF, frontend).** For each PR in the set, steps 3 to 5, then the next:
   `python3 scripts/pr_review.py render <url> --file <payload.json>`. It validates the payload and prints the
   exact comment; the digest is on stderr. If it refuses (exit 2), fix the payload with the sub-agent, don't paper over it.
   Show the comment **in full inside a four-backtick fence** (` ````markdown `), so it can be read as raw markdown, down
   to the folded `<details>` state block: say that block is appended unchanged (it is how the next round knows what was
   fixed). Then ask: **post it, edit it, or drop it?** Never post without an explicit yes to *this* preview.
4. **Edit.** Apply what the person asks (reword, drop a finding, change a severity, add a note) to the payload and run `render`
   again with the full payload on stdin (`--file -`); show the new preview. A finding that needs more checking goes back to the
   sub-agent. Every edit changes the digest, so an old yes never covers a new text.
5. **Post.** `python3 scripts/pr_review.py post <url> --digest <digest of the approved preview>`. It refuses if the text
   changed since the preview, or the PR got new commits (then fetch and review again). Report the comment URL. On a
   re-review it also ticks the findings that are fixed in the earlier comment and links it to the new round.
6. **Watching.** The post adds the PR to the `kc watch` list (`scripts/pr_watch.py`), so say: "I'm tracking this PR: run `kc watch` in a spare terminal and it will tell you when the author pushes." You never poll for this yourself.
7. **Next time.** After the author pushes fixes, `kc review <url>` again (`kc rereview <url>` is the same command): it needs
   nothing from the last session, because the earlier rounds live on the PR. The sub-agent reads every earlier finding, the
   author's replies since (`review.discussion`: comments, line comments and review notes), and the new commits, then marks each
   finding fixed, still open, or withdrawn with a reason, and reviews only what changed. Any PR of the set works as the url:
   the siblings come along. The PR then reads
   top to bottom as: round 1 (what was found), round 2 (what was fixed, what is left, anything new), and so on.
## Rules
The comment is the only thing this verb ever writes to the PR. It never approves, requests changes, merges, pushes to
the branch or edits someone else's comment (it only ticks findings in comments you posted yourself); if the person wants the formal approval, they click it. Code from a fork is read,
never run. There is no score.
