# Pull request template

The PR body for every PR this pipeline opens. It is the owner's `/to-pr` template: same six
sections, same headings, same checklist (only the example ticket link is generic). Fill every section from the real diff; never leave a bracketed
placeholder. `scripts/pr_lint.py` checks the title, the sections and the branch name, and Review re-checks it.

Rules (from `/to-pr`):
- Title: concise, imperative, under 70 characters (`<type>(<scope>): <summary>`).
- Branch: `-` as the separator, never `/`, and always ending in your initials (`python3 scripts/initials.py`), e.g.
  `feature-this-feature-jd` for Jane Doe.
- Affected Files / Areas comes from `git diff --stat`. Related lists the ticket (`Refs <ticket url>`; `Closes #n` only when the
  issue is in the same repo), the sibling PRs and the merge order.
- Tick a checklist item only when you can confirm it from the diff, the logs or the QA evidence. Leave
  the ones that need a person (UI matches the design, behaves as described) unticked until QA or the human confirms.
- Open as a draft: `gh pr create --draft --title "<title>" --body-file <file> --assignee @me`.

```markdown
## 📋 Summary
Briefly explain what this PR does and why the changes were made.

## 🧩 What Changed
- Added/Modified/Removed: [Component/File/Function]
- Updated logic in `[filename.js]` for [reason]
- Introduced new hook `[useExample]` for improved [state management/loading/etc.]

## 🧪 How to Test
Provide clear steps for testing changes:

1. Go to `/login`
2. Try logging in with an expired token
3. Confirm you are redirected to the login page

## 📂 Affected Files / Areas
List all key areas touched by this PR:

- `components/NavigationBar.jsx`
- `pages/home.jsx`
- `hooks/useAuth.js`

## 📍 Related Pull Request, Issues, or Tickets
- Related #[GitHub pull request number]
- Closes #[GitHub issue number]
- Linked to board ticket: [Ticket title](https://github.com/owner/repo/issues/123)

## ✅ Checklist

- [ ] PR description is clear and complete
- [ ] Code compiles and builds successfully
- [ ] Functionality behaves as described
- [ ] Unit/integration tests are included and passing
- [ ] Code is readable and well-structured
- [ ] Project conventions and linting rules are followed
- [ ] No sensitive data or secrets are committed
- [ ] Error handling is appropriate and tested
- [ ] No unnecessary debug logs or commented-out code
- [ ] UI changes match design specifications (if applicable)
- [ ] Documentation is updated if needed
```
