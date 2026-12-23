#!/usr/bin/env python3
"""pr_review_comment.py — the review comment for someone else's PR: validate the reviewer's findings, carry them across
rounds, and render ONE readable markdown comment (no score). Pure functions; pr_review.py does the GitHub calls.

The reviewer hands over a payload (JSON):
  head        the PR head commit reviewed (the comment is refused later if the PR has moved on)
  summary     two or three sentences: what the PR does, whether it is mergeable, the biggest risk
  verification[]  {cmd, result: pass|fail|skipped, note?}    what was actually run
  findings[]  {severity: must|should|suggestion, file: "path:line", issue, why?, suggestion?, id?}   NEW findings only
              (id "R<n>" is optional: the pipeline's Review passes its ticket-wide ids so a PR comment and the handoff agree;
              without one the next free number is used)
  score       optional 1-5, shown on the first line; only the pipeline's Review sets it (reviews of other devs' PRs have none)
  kind        with a score: strapi|go|nextjs|storybook|library|other, and `playbook` (the ticket's): the checks below must then
  checks[]    cover every check review_checks.py lists for them: {id, result: pass|fail|n/a, evidence}. Evidence is the command
              and its result or the file:line for a pass, the finding id for a fail, the reason for an n/a. A 5 has no fail; a
              fail means a must/should finding and a score of 4 or less. They are shown on the comment as "Checks".
  questions[], looks_good[], not_checked[]                   plain strings
  previous[]  {id, status: fixed|open|withdrawn, note?}      round 2+: one entry for every finding still open from before
Finding ids (R1, R2, …) are given here and never reused, so "R3" means the same thing in every round.
The comment carries its own state (a folded JSON block), which is how the next round knows what was found and what is
fixed. stdlib only.
"""
from __future__ import annotations
import json
import re

MARKER = "kc-pr-review"
VERSION = 1
SEVERITIES = ("must", "should", "suggestion")
SEV_TITLE = {"must": "🔴 Must fix", "should": "🟡 Should fix", "suggestion": "🟢 Suggestions"}
SEV_ICON = {"must": "🔴", "should": "🟡", "suggestion": "🟢"}
STATUS_ICON = {"fixed": "✅ fixed", "open": "❌ still open", "withdrawn": "↩ withdrawn"}
RESULT_ICON = {"pass": "✅", "fail": "❌", "skipped": "⏭"}
MAX_CHARS = 60000  # GitHub refuses comments over 65536
FILE = re.compile(r"^[\w@./+-]+(:\d+(-\d+)?)?$")
ID = re.compile(r"R[1-9]\d{0,5}")
HEAD = re.compile(r"[0-9a-f]{7,40}")
STATE = re.compile(r"```json\s*(\{.*?\})\s*```", re.S)


class ReviewError(ValueError):
    pass


def _text(where: str, v, required: bool = True) -> str:
    if v is None or v == "":
        if required:
            raise ReviewError(f"{where} is required")
        return ""
    if not isinstance(v, str):
        raise ReviewError(f"{where} must be text")
    if MARKER in v or "<!--" in v:
        raise ReviewError(f"{where} may not contain '{MARKER}' or an HTML comment")
    return v.strip()


def _strings(where: str, v) -> list[str]:
    if v is None:
        return []
    if not isinstance(v, list):
        raise ReviewError(f"{where} must be a list of text")
    return [_text(f"{where}[{i}]", x) for i, x in enumerate(v)]


CHECK_ICON = {"pass": "✅ pass", "fail": "❌ fail", "n/a": "➖ n/a"}


def check_checks(p: dict, prior: dict | None) -> None:
    """A scored review reports every required check (review_checks.py), each with its evidence."""
    if p.get("score") is None:
        if p.get("checks") or p.get("kind"):
            raise ReviewError("checks and kind go with a score (the pipeline's Review lane)")
        return
    import review_checks
    try:
        need = {c["id"]: c for c in review_checks.required(str(p.get("kind")), p.get("playbook"))}
    except review_checks.ChecksError as e:
        raise ReviewError(f"a scored review needs kind (and the ticket's playbook): {e}")
    got = p.get("checks") or []
    if not isinstance(got, list):
        raise ReviewError("checks must be a list of {id, result, evidence}")
    seen = {}
    for i, c in enumerate(got):
        if not isinstance(c, dict) or c.get("id") not in need:
            raise ReviewError(f"checks[{i}].id {c.get('id') if isinstance(c, dict) else c!r} is not one of review_checks.py list --kind {p['kind']}")
        if c["id"] in seen:
            raise ReviewError(f"checks lists {c['id']} twice")
        if c.get("result") not in CHECK_ICON:
            raise ReviewError(f"checks[{i}].result must be one of {tuple(CHECK_ICON)}, got {c.get('result')!r}")
        _text(f"checks[{i}].evidence ({c['id']})", c.get("evidence"))
        seen[c["id"]] = c["result"]
    missing = [k for k in need if k not in seen]
    if missing:
        raise ReviewError(f"a scored review reports every check; missing {len(missing)}: {', '.join(missing[:8])}{' …' if len(missing) > 8 else ''}")
    failed = [k for k, r in seen.items() if r == "fail"]
    blocking = [f for f in p.get("findings") or [] if f.get("severity") in ("must", "should")] + \
               [r for r in p.get("previous") or [] if r.get("status") == "open"]
    if failed and (p["score"] >= 5 or not blocking):
        raise ReviewError(f"checks failed ({', '.join(failed)}): that is a must/should finding and a score of 4 or less")
    if p["score"] == 5 and blocking:
        raise ReviewError("a 5 has no open must/should finding")


def check(p: dict, prior: dict | None) -> None:
    """Raise ReviewError for anything the renderer or the next round could not rely on."""
    if not HEAD.fullmatch(str(p.get("head", ""))):
        raise ReviewError("head must be the reviewed commit sha (7-40 hex characters)")
    _text("summary", p.get("summary"))
    for i, f in enumerate(p.get("findings") or []):
        if f.get("severity") not in SEVERITIES:
            raise ReviewError(f"findings[{i}].severity must be one of {SEVERITIES}, got {f.get('severity')!r}")
        if not FILE.match(str(f.get("file", ""))):
            raise ReviewError(f"findings[{i}].file must look like path/to/file.ts:42, got {f.get('file')!r}")
        _text(f"findings[{i}].issue", f.get("issue"))
        if f.get("id") is not None and not ID.match(str(f["id"])):
            raise ReviewError(f"findings[{i}].id must look like R12, got {f['id']!r}")
        for k in ("why", "suggestion"):
            _text(f"findings[{i}].{k}", f.get(k), required=False)
    for i, v in enumerate(p.get("verification") or []):
        _text(f"verification[{i}].cmd", v.get("cmd"))
        if v.get("result") not in RESULT_ICON:
            raise ReviewError(f"verification[{i}].result must be one of {tuple(RESULT_ICON)}, got {v.get('result')!r}")
        _text(f"verification[{i}].note", v.get("note"), required=False)
    for k in ("questions", "looks_good", "not_checked"):
        _strings(k, p.get(k))
    score = p.get("score")
    if score is not None and (isinstance(score, bool) or not isinstance(score, int) or not 1 <= score <= 5):
        raise ReviewError(f"score must be a whole number 1-5, got {score!r}")
    given = [f["id"] for f in p.get("findings") or [] if f.get("id") is not None]
    used = {f["id"] for f in (prior or {}).get("findings", [])}
    if len(given) != len(set(given)) or used & set(given):
        raise ReviewError(f"finding ids must be new and unique; already used or repeated: {', '.join(sorted(used & set(given)) or sorted(set(g for g in given if given.count(g) > 1)))}")
    open_before = {f["id"] for f in (prior or {}).get("findings", []) if f.get("status") == "open"}
    prev = p.get("previous") or []
    if not prior and prev:
        raise ReviewError("previous is only for a re-review; this PR has no earlier review from you")
    seen = set()
    for i, r in enumerate(prev):
        if r.get("id") not in open_before:
            raise ReviewError(f"previous[{i}].id {r.get('id')!r} is not an open finding from the last round")
        if r["id"] in seen:
            raise ReviewError(f"previous lists {r['id']} twice")
        seen.add(r["id"])
        if r.get("status") not in STATUS_ICON:
            raise ReviewError(f"previous[{i}].status must be one of {tuple(STATUS_ICON)}, got {r.get('status')!r}")
        _text(f"previous[{i}].note", r.get("note"), required=r.get("status") == "withdrawn")
    if open_before - seen:
        raise ReviewError(f"previous must say what became of every open finding; missing: {', '.join(sorted(open_before - seen))}")
    check_checks(p, prior)


def merge(p: dict, prior: dict | None) -> dict:
    """The review's state after this round: every finding ever raised, with its latest status."""
    rnd = (prior or {}).get("round", 0) + 1
    found = [dict(f) for f in (prior or {}).get("findings", [])]
    notes = {r["id"]: r for r in p.get("previous") or []}
    for f in found:
        if f["id"] in notes:
            f["status"], f["note"] = notes[f["id"]]["status"], (notes[f["id"]].get("note") or "").strip()
            if f["status"] != "open":
                f["closed_in"] = rnd
    n = max([int(f["id"][1:]) for f in found] + [int(f["id"][1:]) for f in p.get("findings") or [] if f.get("id")] + [0])
    for f in p.get("findings") or []:
        if f.get("id"):
            fid = f["id"]
        else:
            n += 1
            fid = f"R{n}"
        found.append({"id": fid, "severity": f["severity"], "file": f["file"], "issue": f["issue"].strip(),
                      "why": (f.get("why") or "").strip(), "suggestion": (f.get("suggestion") or "").strip(),
                      "status": "open", "round": rnd})
    state = {"v": VERSION, "round": rnd, "head": p["head"], "findings": found}
    if p.get("score") is not None:
        state["score"] = p["score"]
    return state


def _where(f: dict, repo: str, head: str) -> str:
    path, _, line = f["file"].partition(":")
    anchor = f"#L{line.replace('-', '-L')}" if line else ""
    return f"[`{f['file']}`](https://github.com/{repo}/blob/{head}/{path}{anchor})"


def _item(f: dict, repo: str, head: str) -> str:
    lines = [f"- [ ] **{f['id']}** {_where(f, repo, head)}: {f['issue']}"]
    if f.get("why"):
        lines.append(f"  - **Why:** {f['why']}")
    if f.get("suggestion"):
        lines.append(f"  - **Suggestion:** {f['suggestion']}")
    return "\n".join(lines)


def _group(title: str, items: list[str]) -> list[str]:
    return [f"### {title}", "\n".join(items)] if items else []
def _cell(text: str) -> str:
    """Text for a table cell: a `|` or a newline would split the row, even inside backticks."""
    return " ".join(str(text).split()).replace("|", "\\|")


def _status_line(findings: list[dict]) -> str:
    blocking = [f for f in findings if f["status"] == "open" and f["severity"] in ("must", "should")]
    if not blocking:
        return "✅ **Nothing left to fix.** Anything under Suggestions is optional."
    must = sum(f["severity"] == "must" for f in blocking)
    return f"🔄 **{len(blocking)} item(s) still to fix** ({must} must, {len(blocking) - must} should)."


def render(p: dict, state: dict, ctx: dict) -> str:
    """The comment body. ctx: repo, base, changed_files, additions, deletions, and (round 2+) since={commits, files}."""
    repo, head, rnd = ctx["repo"], state["head"], state["round"]
    fresh = [f for f in state["findings"] if f["round"] == rnd]
    old = [f for f in state["findings"] if f["round"] < rnd]
    out = [f"<!-- {MARKER} -->", f"## 🔍 {'Review' if rnd == 1 else 'Re-review'} · round {rnd}", f"> {p['summary'].strip()}",
           f"**Reviewed:** [`{head[:7]}`](https://github.com/{repo}/commit/{head}) into `{ctx['base']}`"
           + (f" by @{ctx['by']}" if ctx.get("by") else "") + " · "
           f"{ctx['changed_files']} files, +{ctx['additions']} −{ctx['deletions']}"]
    if ctx.get("since"):
        s = ctx["since"]
        out.append(f"**Since round {rnd - 1}:** {s['commits']} new commit(s), {s['files']} file(s) touched.")
    if state.get("score") is not None:
        out.append(f"**Score:** {state['score']}/5")
    out.append(_status_line(state["findings"]))
    if old:
        rows = ["| | Finding | Where | Status |", "|---|---|---|---|"]
        for f in old:
            note = f" {f['note']}" if f.get("note") else ""
            rows.append(f"| {SEV_ICON[f['severity']]} | **{f['id']}** {_cell(f['issue'])} | {_where(f, repo, head)} | {STATUS_ICON[f['status']]} {_cell(note)} |")
        out += ["### Earlier findings", "\n".join(rows)]
    if p.get("verification"):
        rows = ["| Check | Result | Note |", "|---|---|---|"]
        rows += [f"| `{_cell(v['cmd'])}` | {RESULT_ICON[v['result']]} {v['result']} | {_cell(v.get('note') or '')} |" for v in p["verification"]]
        out += ["### Verification", "\n".join(rows)]
    if p.get("checks"):
        n = {k: sum(c["result"] == k for c in p["checks"]) for k in CHECK_ICON}
        rows = ["| Check | Result | Evidence |", "|---|---|---|"]
        import review_checks
        names = {c["id"]: c["check"] for c in review_checks.required(p["kind"], p.get("playbook"))}
        order = {"fail": 0, "pass": 1, "n/a": 2}
        rows += [f"| {_cell(names.get(c['id'], c['id']))} | {CHECK_ICON[c['result']]} | {_cell(c['evidence'])} |"
                 for c in sorted(p["checks"], key=lambda c: order[c["result"]])]
        out += [f"### {'✅' if not n['fail'] else '❌'} Checks · {n['pass']} passed · {n['n/a']} not applicable · {n['fail']} failed",
                "<details><summary>Every check from /self-review and the playbook, with its evidence</summary>\n\n" + "\n".join(rows) + "\n\n</details>"]
    for sev in SEVERITIES:
        out += _group(SEV_TITLE[sev] + (" (blocking)" if sev == "must" else ""), [_item(f, repo, head) for f in fresh if f["severity"] == sev])
    out += _group("❓ Questions for the author", [f"- {q}" for q in _strings("questions", p.get("questions"))])
    out += _group("👍 Looks good", [f"- {q}" for q in _strings("looks_good", p.get("looks_good"))])
    out += _group("Not checked", [f"- {q}" for q in _strings("not_checked", p.get("not_checked"))])
    js = json.dumps(state, indent=2, ensure_ascii=False).replace("`", "\\u0060")
    out += [f"<details><summary>Review state (read by the next round)</summary>\n\n```json\n{js}\n```\n\n</details>",
            f"<sub>{MARKER} v{VERSION} · round {rnd} · head {head[:7]} · reviewed with kiro-commander</sub>"]
    body = "\n\n".join(out) + "\n"
    if len(body) > MAX_CHARS:
        raise ReviewError(f"the comment is {len(body)} characters; GitHub's limit is 65536. Cut findings or shorten the text")
    return body


def parse(body: str | None) -> dict | None:
    """The state block of one of our comments, or None."""
    if not body or f"<!-- {MARKER} -->" not in body:
        return None
    for m in STATE.findall(body):
        try:
            st = json.loads(m)
        except json.JSONDecodeError:
            continue
        if isinstance(st, dict) and st.get("v") and isinstance(st.get("findings"), list) and st.get("round"):
            return st
    return None


def mark_updated(body: str, state: dict, url: str) -> str:
    """An earlier comment of ours, with the findings that are closed now ticked and a pointer to the newest round."""
    closed = {f["id"] for f in state["findings"] if f["status"] != "open"}
    body = re.sub(r"- \[ \] \*\*(R\d+)\*\*", lambda m: f"- [x] **{m.group(1)}**" if m.group(1) in closed else m.group(0), body)
    note = f"> ↪ Updated in [round {state['round']}]({url})"
    body = re.sub(r"^> ↪ Updated in .*\n\n?", "", body, flags=re.M)
    return re.sub(r"(^## 🔍[^\n]*\n)", lambda m: m.group(1) + note + "\n", body, count=1, flags=re.M) if "## 🔍" in body else note + "\n\n" + body
