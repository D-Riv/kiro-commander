#!/usr/bin/env python3
"""handoff.py — the structured note one lane leaves for the next, stored on the ticket.

Lanes run as separate agents with no shared memory, so everything the next lane needs
is written to the ticket as ONE comment: a readable header line plus a fenced JSON block.
It lives on the board, not in a worktree, so it survives stop/run, worktree cleanup and
a different machine, and you can read it on the issue.

  handoff.py [--config-name N | --config P] write <item_id> (--file <path|-> | --json '<obj>')
  handoff.py [--config-name N | --config P] read  <item_id> [--from build|qa|review] [--to <lane>]

write validates the payload for its lane (exit 2 on a missing field, nothing posted),
stamps `v`, `item_id` and `at`, and posts it through board.py. read prints the NEWEST
matching handoff as JSON (exit 3 when there is none). Parsing tolerates Monday, whose
updates come back as HTML. stdlib only.
"""
from __future__ import annotations

import argparse
import datetime
import html
import json
import re
import subprocess
import sys
from pathlib import Path

BOARD = Path(__file__).resolve().parent / "board.py"
MARKER = "kc-handoff"
VERSION = 1
LANES = ("build", "qa", "review")
TARGETS = ("qa", "review", "build", "human", "done")

# What each lane MUST tell the next one. Everything else in the payload is kept as-is.
REQUIRED = {
    "build": {"top": ["repos", "gates"], "repos": ["repo", "role", "branch", "worktree", "pr"]},
    "qa": {"top": ["result", "acs"], "acs": ["ac", "result"]},
    "review": {"top": ["result"]},
}
RESULTS = {"qa": ("pass", "fail"), "review": ("approved", "merged", "bounced", "human-gated", "blocked")}
# The flow: Build -> Review (code, scored) -> QA (end to end) -> the person. Anything below a 5 or a failure goes back to Build.
FLOW = {"build": ("review",), "review": ("qa", "build", "human", "done"), "qa": ("human", "build")}
SEVERITIES = ("must", "should", "suggestion")  # Must Fix / Should Fix / Suggestion; only must and should block a 5/5


STORY_CHECKS = {"met": "✅ met", "gap": "⚠ not met", "none": "this ticket has no user story"}  # a review's verdict on the ticket's story
class HandoffError(Exception):
    pass


def validate_review(p: dict, need) -> None:
    """Review handoffs carry a 1-5 score. 5 = nothing left to fix (only suggestions allowed) and is the only
    way to reach the human's final approval; any must/should finding means a score of 4 or less and a rebuild."""
    result, findings = p["result"], p.get("findings") or []
    if result == "bounced":
        need(p, ["findings"], "review bounce handoff")
    for i, f in enumerate(findings):
        need(f, ["severity", "file", "issue"], f"findings[{i}]")
        if f["severity"] not in SEVERITIES:
            raise HandoffError(f"findings[{i}].severity must be one of {SEVERITIES}, got {f['severity']!r}")
    blocking = [f for f in findings if f["severity"] in ("must", "should")]
    story = p.get("story")
    if story is not None and story not in STORY_CHECKS:
        raise HandoffError(f"story must be one of {tuple(STORY_CHECKS)}, got {story!r}")
    if story == "gap" and result in ("approved", "merged"):
        raise HandoffError("a result that misses the user story is at least a should finding: bounce it")
    scores = p.get("repo_scores")
    if scores is not None:
        for i, r in enumerate(scores):
            need(r, ["repo", "score"], f"repo_scores[{i}]")
            if isinstance(r["score"], bool) or not isinstance(r["score"], int) or not 1 <= r["score"] <= 5:
                raise HandoffError(f"repo_scores[{i}].score must be an integer 1-5, got {r['score']!r}")
        if scores and p.get("score") != min(r["score"] for r in scores):
            raise HandoffError("score must be the lowest repo score (each repo is reviewed separately; the ticket is as good as its weakest repo)")
    if result in ("approved", "bounced", "merged"):
        score = p.get("score")
        if isinstance(score, bool) or not isinstance(score, int) or not 1 <= score <= 5:
            raise HandoffError(f"review {result} handoff needs score: an integer 1-5, got {score!r}")
        if result == "bounced" and (score == 5 or not blocking):
            raise HandoffError("a bounce needs at least one must/should finding and a score of 4 or less")
        if result in ("approved", "merged") and (score != 5 or blocking):
            raise HandoffError(f"review {result} needs score 5 and no must/should findings")
    if result == "approved":
        need(p, ["repos"], "review approved handoff")  # the reviewed heads: merge mode refuses code that changed after this
        for i, r in enumerate(p["repos"]):
            need(r, ["repo", "pr", "head"], f"repos[{i}]")


def variants_gaps(p: dict) -> list[str]:
    """The fields whose enum values or toggle states were not all tested. `variants` is enum_matrix.py coverage --json (optional)."""
    v = p.get("variants")
    if v is None:
        return []
    fields = v.get("fields") if isinstance(v, dict) else None
    if not isinstance(fields, list) or any(not isinstance(f, dict) or not isinstance(f.get("field"), str) or not isinstance(f.get("values"), list)
                                           or not isinstance(f.get("missing"), list) for f in fields):
        raise HandoffError("variants must be the output of enum_matrix.py coverage --json: {fields: [{field, values, missing, ...}]}")
    return [f["field"] for f in fields if f["missing"] or not (f.get("admin_shot") or set(f.get("waived") or {}) == set(f["values"]))]
def validate(p: dict) -> None:
    def need(obj, keys, where):
        missing = [k for k in keys if obj.get(k) in (None, "", [])]
        if missing:
            raise HandoffError(f"{where} is missing: {', '.join(missing)}")

    need(p, ["from", "to", "summary"], "handoff")
    if p["from"] not in LANES:
        raise HandoffError(f"from must be one of {LANES}, got {p['from']!r}")
    if p["to"] not in TARGETS:
        raise HandoffError(f"to must be one of {TARGETS}, got {p['to']!r}")
    lane = p["from"]
    if p["to"] not in FLOW[lane]:
        raise HandoffError(f"a {lane} handoff goes to {' or '.join(FLOW[lane])}, not {p['to']!r}")
    rules = REQUIRED[lane]
    need(p, [k for k in rules["top"] if k != "gates"], f"{lane} handoff")
    if lane == "build":
        if not isinstance(p.get("gates"), list):
            raise HandoffError("build handoff needs gates: a list of {cmd, result} (empty only if none ran)")
        for i, r in enumerate(p["repos"]):
            need(r, rules["repos"], f"repos[{i}]")
    if lane == "review" and p.get("result") in RESULTS["review"]:
        want = {"approved": "qa", "bounced": "build", "merged": "done"}.get(p["result"])
        if want and p["to"] != want:
            raise HandoffError(f"a review {p['result']} goes to {want}, not {p['to']!r}")
    if lane in RESULTS and p["result"] not in RESULTS[lane]:
        raise HandoffError(f"{lane} result must be one of {RESULTS[lane]}, got {p['result']!r}")
    if lane == "qa":
        for i, a in enumerate(p["acs"]):
            need(a, rules["acs"], f"acs[{i}]")
        if p["result"] == "pass":
            need(p, ["local_tests", "repos"], "qa pass handoff")
            if variants_gaps(p):
                raise HandoffError(f"variant coverage is incomplete for: {', '.join(variants_gaps(p))}; test every value (or waive it with a reason)")
            if p["to"] != "human" or any(a["result"] != "pass" for a in p["acs"]):
                raise HandoffError("a qa pass goes to the person and every acceptance criterion must pass")
        elif p["to"] != "build":
            raise HandoffError("a qa fail goes back to build")
        else:
            variants_gaps(p)  # shape only: a failing run may report an incomplete matrix
    if lane == "review":
        validate_review(p, need)
    e2e = p.get("e2e_pr")
    if e2e is not None:
        if lane != "qa" or not isinstance(e2e, dict):
            raise HandoffError("e2e_pr is for a qa handoff: {repo, pr, branch}")
        need(e2e, ["repo", "pr", "branch"], "e2e_pr")
        if isinstance(e2e["pr"], bool) or not isinstance(e2e["pr"], int):
            raise HandoffError("e2e_pr.pr must be the PR number")


LANE_ICON = {"build": "🔨", "qa": "🧪", "review": "🔍"}
RESULT_ICON = {"pass": "✅", "fail": "❌", "approved": "✅", "merged": "🎉", "bounced": "↩️", "human-gated": "🛑", "blocked": "⛔", "skipped": "⏭️"}
NEXT = {"qa": "QA starts an isolated stack from these branches and tests the whole flow end to end.",
        "review": "Review reads every PR (your /self-review, one repo at a time) and scores it before QA spends a stack on it.",
        "build": "Build picks the ticket up again and fixes the items above; Review then scores it again, and QA tests it once it is a 5.",
        "done": "Nothing left to do."}
HUMAN_NEXT = {"pass": "**Your turn.** Code review scored 5/5 and the end-to-end test passed. Read the PRs, then reply `approved` on this "
                      "issue to merge them (Strapi, then BFF, then Frontend), or `not approved: <what to change>` to send it back."}


def next_step(p: dict) -> str:
    if p["from"] == "qa" and p["to"] == "human" and p.get("result") in HUMAN_NEXT:
        return HUMAN_NEXT[p["result"]]
    return NEXT.get(p["to"], "A person needs to act: see the summary above.")


def stars(score) -> str:
    return "★" * score + "☆" * (5 - score) if isinstance(score, int) and 1 <= score <= 5 else ""


SEV_ICON = {"must": "🔴 Must fix", "should": "🟡 Should fix", "suggestion": "🟢 Suggestion"}
RESULT_WORD = {"pass": "passed", "fail": "failed", "approved": "approved", "bounced": "sent back", "merged": "merged", "human-gated": "needs you", "blocked": "blocked"}


def _cell(v) -> str:
    return str(v if v not in (None, "") else "—").replace("|", "\\|").replace("\n", " ")


def _table(head: list[str], rows: list[list]) -> str:
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    return "\n".join(out + ["| " + " | ".join(_cell(c) for c in r) + " |" for r in rows])


def _pr(r: dict) -> str:
    repo, pr = str(r.get("repo", "")), r.get("pr")
    if re.fullmatch(r"[\w.-]+/[\w.-]+", repo) and isinstance(pr, int):
        return f"[{repo.split('/')[1]}#{pr}](https://github.com/{repo}/pull/{pr})"
    return f"{repo}#{pr}"


def _when(iso: str) -> str:
    m = re.match(r"(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})", str(iso))
    return f"{m.group(1)} {m.group(2)} UTC" if m else str(iso)
def _short(repo) -> str:
    return str(repo).split("/")[-1]
def _findings(findings: list[dict], approved: bool) -> list[str]:
    """Findings as a list a person can scan, grouped by how much each matters: the id, where, what, why, how to fix."""
    out = []
    for sev, title in (("must", "🔴 Must fix"), ("should", "🟡 Should fix"), ("suggestion", "🟢 Suggestions" if not approved else "Notes for you (not blocking)")):
        mine = [f for f in findings if f.get("severity") == sev]
        if not mine:
            continue
        items = []
        for f in mine:
            head = f"- {'**' + str(f['id']) + '** ' if f.get('id') else ''}`{f.get('file')}`: {f.get('issue')}"
            sub = [f"  - **Why:** {f['why']}" for _ in [0] if f.get("why")] + [f"  - **Fix:** {f['fix']}" for _ in [0] if f.get("fix")]
            items.append("\n".join([head] + sub))
        out += [f"### {title}", "\n".join(items)]
    return out
def _failed(acs: list[dict]) -> list[str]:
    bad = [a for a in acs if a.get("result") != "pass"]
    if not bad:
        return []
    items = []
    for a in bad:
        sub = [f"  - **{k}:** {a[v]}" for k, v in (("Expected", "expected"), ("Actual", "actual"), ("Repro", "repro")) if a.get(v)]
        items.append("\n".join([f"- **{a.get('ac')}**"] + sub))
    return ["### ❌ What failed", "\n".join(items)]
def _evidence(items) -> str:
    return "<br>".join(f"[{Path(str(e)).name}]({e})" if str(e).startswith("https://") else f"`{e}`" for e in items or [])


def render(p: dict) -> str:
    """A readable markdown comment (headline, tables, next step) with the exact JSON the next
    lane parses folded under <details>. Everything the parser needs stays in the JSON block."""
    lane, to = p["from"], p["to"]
    badge = RESULT_ICON.get(p.get("result", ""), "")
    word = RESULT_WORD.get(p.get("result", ""), "")
    out = [f"## {LANE_ICON[lane]} {lane.title() if lane != 'qa' else 'QA'} → {to.title() if to != 'qa' else 'QA'} {badge} {word}".rstrip(),
           f"> {p['summary']}"]
    if isinstance(p.get("score"), int):
        out.append(f"**Review score:** {p['score']}/5 {stars(p['score'])}")
    if p.get("story") in STORY_CHECKS:
        out.append(f"**User story:** {STORY_CHECKS[p['story']]}")
    if p.get("repo_scores"):
        prs = {r.get("repo"): _pr(r) for r in p.get("repos") or []}
        out += ["### Score per repo", _table(["Repo", "Score"], [[prs.get(r.get("repo")) or _short(r.get("repo")), f"{r['score']}/5 {stars(r['score'])}"] for r in p["repo_scores"]])]
    if p.get("tenant") and p["tenant"] != "-":
        out.append(f"**Tenant:** `{p['tenant']}`")
    if p.get("repos"):
        out += ["### Pull requests", _table(["Layer", "PR", "Branch", "Head"],
                [[r.get("role"), _pr(r), f"`{r.get('branch')}`", f"`{str(r.get('head', ''))[:9]}`" if r.get("head") else ""] for r in p["repos"]])]
    if p.get("gates"):
        out += ["### Checks", _table(["Check", "Result", "Note"],
                [[f"`{g.get('cmd')}`", f"{RESULT_ICON.get(g.get('result'), '')} {g.get('result')}", g.get("note")] for g in p["gates"]])]
    if p.get("acs"):
        out += ["### Acceptance criteria", _table(["", "Criterion", "Evidence"],
                [[RESULT_ICON.get(a.get("result"), a.get("result")), a.get("ac"), _evidence(a.get("evidence"))] for a in p["acs"]])]
        out += _failed(p["acs"])
    if isinstance(p.get("variants"), dict) and p["variants"].get("fields"):
        out += ["### Variant coverage", _table(["Field", "Values tested", "Not tested"],
                [[f"`{f['field']}`", ", ".join(str(x) for x in f["values"] if x not in f["missing"] and x not in (f.get("waived") or {})) or "none",
                  "<br>".join([f"{m}: missing" for m in f["missing"]] + [f"{k}: waived, {r}" for k, r in (f.get("waived") or {}).items()]) or "-"]
                 for f in p["variants"]["fields"]])]
    if p.get("findings"):
        out += _findings(p["findings"], p.get("result") == "approved")
    if isinstance(p.get("e2e_pr"), dict):
        out.append(f"**E2E spec (its own draft PR, not part of the reviewed code):** {_pr(p['e2e_pr'])}. Read it with the others; merge it after them if you want the spec kept.")
    if p.get("local_tests"):
        out.append(f"**Re-run locally:** `{p['local_tests']}`")
    if p.get("unverified"):
        out += ["### ⚠️ Not verified"] + [f"- {u}" for u in p["unverified"]]
    out.append(f"**Next:** {next_step(p)}")
    js = json.dumps(p, indent=2, ensure_ascii=False)
    out.append(f"<details><summary>Machine-readable handoff (read by the next lane)</summary>\n\n```json\n{js}\n```\n\n</details>")
    out.append(f"<sub>{MARKER} v{p.get('v', VERSION)} · ticket #{p.get('item_id', '?')} · {_when(p.get('at', ''))}</sub>")
    return "\n\n".join(out) + "\n"
def _plain(body: str) -> str:
    """Monday returns HTML; GitHub returns markdown. Reduce both to plain text."""
    t = re.sub(r"(?i)<br\s*/?>|</(p|div|li|pre)>", "\n", body or "")
    t = re.sub(r"<[^>]+>", "", t)
    return html.unescape(t)


FENCE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.S)


def parse(body: str) -> dict | None:
    text = _plain(body)
    if MARKER not in text:
        return None
    for block in FENCE.findall(text):
        try:
            data = json.loads(block)
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict) and data.get("v") and data.get("from") in LANES:
            return data
    return None


def _board(cfg_args: list[str], args: list[str]) -> str:
    proc = subprocess.run([sys.executable, str(BOARD), *cfg_args, *args], capture_output=True, text=True)
    if proc.returncode != 0:
        sys.stderr.write(proc.stderr)
        sys.exit(proc.returncode or 1)
    return proc.stdout


def check_tested_heads(cfg_args, item_id, payload: dict) -> None:
    """QA passes only code Review approved: its repos must be the very commits Review scored 5 (merge refuses anything else)."""
    if payload.get("from") != "qa" or payload.get("result") != "pass":
        return
    newest = read(cfg_args, item_id, "review")  # the 5/5 that let QA run is the newest review handoff
    if not newest or newest.get("result") != "approved":
        return
    reviewed = {r["repo"]: str(r.get("head", "")) for r in newest.get("repos") or []}
    tested = {r["repo"]: str(r.get("head", "")) for r in payload.get("repos") or []}
    missing = sorted(set(reviewed) - set(tested))
    if missing:
        raise HandoffError(f"repos is missing {', '.join(missing)}: Review approved it, so QA must have tested it")
    for repo, sha in tested.items():
        want = reviewed.get(repo)
        if want and sha and not (want.startswith(sha) or sha.startswith(want)):
            raise HandoffError(f"{repo}: QA tested {sha[:9]} but Review approved {want[:9]}. The PR head moved after review (did something get pushed to a "
                               "reviewed branch?). Send it back to Review instead of passing it")
def write(cfg_args, item_id, payload: dict) -> dict:
    payload = dict(payload)
    payload.update(v=VERSION, item_id=str(item_id),
                   at=datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"))
    validate(payload)
    check_tested_heads(cfg_args, item_id, payload)
    _board(cfg_args, ["comment", str(item_id), render(payload)])
    return payload


def read(cfg_args, item_id, frm=None, to=None) -> dict | None:
    card = json.loads(_board(cfg_args, ["get-card", str(item_id)]) or "{}")
    found = []
    for i, u in enumerate(card.get("updates") or []):
        h = parse(u.get("body") or "")
        if h and (not frm or h["from"] == frm) and (not to or h["to"] == to):
            found.append((u.get("created_at") or u.get("createdAt") or "", i, h))
    return sorted(found, key=lambda x: (x[0], x[1]))[-1][2] if found else None


def count(cfg_args, item_id, frm=None, result=None) -> int:
    """How many handoffs on the ticket match (e.g. build handoffs = how many times it has been built)."""
    card = json.loads(_board(cfg_args, ["get-card", str(item_id)]) or "{}")
    hits = (parse(u.get("body") or "") for u in card.get("updates") or [])
    return sum(1 for h in hits if h and (not frm or h["from"] == frm) and (not result or h.get("result") == result))


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="Write or read the structured lane handoff on a ticket.")
    ap.add_argument("--config-name")
    ap.add_argument("--config")
    sub = ap.add_subparsers(dest="cmd", required=True)
    w = sub.add_parser("write")
    w.add_argument("item_id")
    src = w.add_mutually_exclusive_group(required=True)
    src.add_argument("--file", help="JSON payload file, or - for stdin")
    src.add_argument("--json", help="JSON payload inline")
    r = sub.add_parser("read")
    r.add_argument("item_id")
    r.add_argument("--from", dest="frm", choices=LANES)
    r.add_argument("--to", choices=TARGETS)
    c = sub.add_parser("count")
    c.add_argument("item_id")
    c.add_argument("--from", dest="frm", choices=LANES)
    c.add_argument("--result")
    a = ap.parse_args(argv)
    cfg_args = (["--config", a.config] if a.config else []) + (["--config-name", a.config_name] if a.config_name else [])

    if a.cmd == "count":
        print(count(cfg_args, a.item_id, a.frm, a.result))
        return 0
    if a.cmd == "write":
        raw = a.json if a.json is not None else (sys.stdin.read() if a.file == "-" else Path(a.file).read_text())
        try:
            payload = json.loads(raw)
            if not isinstance(payload, dict):
                raise HandoffError("payload must be a JSON object")
            out = write(cfg_args, a.item_id, payload)
        except (json.JSONDecodeError, HandoffError) as e:
            print(f"handoff: {e}", file=sys.stderr)
            return 2
        print(json.dumps({"ok": True, "from": out["from"], "to": out["to"], "at": out["at"]}))
        return 0

    h = read(cfg_args, a.item_id, a.frm, a.to)
    if not h:
        print("handoff: no matching handoff on this ticket", file=sys.stderr)
        return 3
    print(json.dumps(h, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
