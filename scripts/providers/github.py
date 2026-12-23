#!/usr/bin/env python3
"""GitHub Issues board provider for kiro-commander — uses the `gh` CLI, stdlib only.

The super-board-native backend, rebuilt behind the same provider contract as the
Monday provider so a ticket is a GitHub ISSUE and the pipeline status is a LABEL. Works
with plain GitHub Issues — no GitHub Projects board required. `gh` must be
authenticated (`gh auth status`); the repo comes from config.repo (owner/name) or the
current directory's default remote.

Status model: one label per pipeline state, namespaced `status:` by default
(`status:backlog`, `status:in-progress`, `status:qa`, `status:security`, `status:in-review`, `status:human-review`, `status:done`,
plus `status:blocked`).
set_status adds the target status label and removes any other status:* label. The
queue is the backlog label. The approval gate scans issue comments for the approval
word. The Task Spec is the issue body (or the text after an optional spec_marker).

config.json for provider=github:
  "provider": "github",
  "repo": "owner/name",
  "labels": { "queue": "status:backlog", "in_progress": "status:in-progress", "qa": "status:qa",
              "in_review": "status:in-review", "human_review": "status:human-review", "done": "status:done" },
  "spec_marker": "<!-- spec -->"

Provider contract matches providers/monday.py.
"""
from __future__ import annotations

import json
import re
import subprocess

STATUS_PREFIX = "status:"
# Issues a standalone agent files as reports (label kc:page-report). They are never pipeline tickets: listing skips them
# and set_status refuses them, even if someone adds a status label by hand.
PAGE_REPORT_LABEL = "kc:page-report"


def _is_page_report(names) -> bool:
    return PAGE_REPORT_LABEL in names


class ProviderError(Exception):
    pass


def _gh(args: list, cfg: dict) -> str:
    cmd = ["gh"] + list(args)
    repo = cfg.get("repo")
    if repo and args and args[0] == "issue":
        cmd += ["--repo", repo]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    except FileNotFoundError:
        raise ProviderError("gh CLI not found — install GitHub CLI and run `gh auth login`")
    except subprocess.TimeoutExpired:
        raise ProviderError(f"gh timed out: {' '.join(args)}")
    if out.returncode != 0:
        raise ProviderError(f"gh failed ({out.returncode}): {out.stderr.strip()[:400]}")
    return out.stdout


def _labels(cfg: dict) -> dict:
    labels = cfg.get("labels", {})
    return {
        "queue": labels.get("queue") or "status:backlog",
        "in_progress": labels.get("in_progress") or "status:in-progress",
        "qa": labels.get("qa") or "status:qa",
        "security": labels.get("security") or "status:security",
        "in_review": labels.get("in_review") or "status:in-review",
        "human_review": labels.get("human_review") or "status:human-review",
        "done": labels.get("done") or "status:done",
        "blocked": labels.get("blocked") or "status:blocked",
    }


def _spec_from_body(body: str, cfg: dict) -> str:
    marker = cfg.get("spec_marker")
    if marker and marker in body:
        return body.split(marker, 1)[1].strip()
    return body or ""


def _issue_to_card(issue: dict, cfg: dict) -> dict:
    names = [l.get("name", "") for l in issue.get("labels", [])]
    status = next((n for n in names if n.startswith(STATUS_PREFIX)), None)
    return {
        "item_id": str(issue.get("number")),
        "name": issue.get("title"),
        "status": status,
        "spec": _spec_from_body(issue.get("body") or "", cfg),
        "labels": names,
        "url": issue.get("url"),
    }


def list_ready(cfg: dict) -> list:
    queue = _labels(cfg)["queue"]
    out = _gh(["issue", "list", "--state", "open", "--label", queue,
               "--json", "number,title,body,labels,url", "--limit", "100"], cfg)
    cards = [_issue_to_card(i, cfg) for i in json.loads(out or "[]")]
    return [c for c in cards if not _is_page_report(c["labels"])]


def list_all(cfg: dict) -> list:
    """Every open issue in the pipeline — i.e. carrying a status:* label — grouped
    for the status snapshot. Each ticket gets a `state`: the human lane name (Backlog /
    In Progress / In Review / Security / QA / Human Review / Done / Blocked) from its status label. A ticket
    with NO status:* label is not ours and is skipped — so a repo's generic `blocked`
    or `enhancement` labels never leak into the board. Unlike list_ready this does
    NOT filter by spec: status shows the real board, not just the buildable queue."""
    labels = _labels(cfg)
    # The blocked state is a namespaced status label (status:blocked), so a repo's
    # bare `blocked` label can't be mistaken for a pipeline state.
    label_to_state = {
        labels["queue"]: "Backlog",
        labels["in_progress"]: "In Progress",
        labels["qa"]: "QA",
        labels["security"]: "Security",
        labels["in_review"]: "In Review",
        labels["human_review"]: "Human Review",
        labels["done"]: "Done",
        labels["blocked"]: "Blocked",
    }
    out = _gh(["issue", "list", "--state", "open",
               "--json", "number,title,body,labels,url", "--limit", "200"], cfg)
    cards = []
    for issue in json.loads(out or "[]"):
        card = _issue_to_card(issue, cfg)
        status_label = next((n for n in card["labels"] if n.startswith(STATUS_PREFIX)), None)
        if status_label is None or _is_page_report(card["labels"]):
            continue  # not a pipeline ticket
        card["state"] = label_to_state.get(status_label, "Backlog")
        cards.append(card)
    return cards


def get_card(cfg: dict, item_id: str) -> dict:
    out = _gh(["issue", "view", str(item_id),
               "--json", "number,title,body,labels,url,comments"], cfg)
    issue = json.loads(out)
    card = _issue_to_card(issue, cfg)
    card["updates"] = [{"body": c.get("body"), "created_at": c.get("createdAt")}
                       for c in issue.get("comments", [])]
    return card


def _is_approval(body: str, word: str) -> bool:
    """True when ANY line of the comment IS the approval word (after stripping
    HTML, markdown quote '>' prefixes, list markers and trailing punctuation).
    Matches a clean 'approved' and a quote-reply whose own line is 'approved',
    but not the bot's prose ('reply approved to proceed')."""
    text = re.sub(r"<[^>]+>", "", body or "")
    target = word.lower()
    for line in text.splitlines():
        clean = line.strip().lstrip(">").strip().lstrip("*-").strip().strip(".!").strip()
        if clean.lower() == target:
            return True
    return False


def check_approval(cfg: dict, item_id: str) -> dict:
    word = cfg.get("approval_reply", "approved")
    out = _gh(["issue", "view", str(item_id), "--json", "comments"], cfg)
    comments = json.loads(out).get("comments", [])
    approved = any(_is_approval(c.get("body") or "", word) for c in comments)
    return {"approved": approved, "scanned_updates": len(comments)}


def comment(cfg: dict, item_id: str, text: str) -> dict:
    _gh(["issue", "comment", str(item_id), "--body", text], cfg)
    return {"ok": True, "ref": None}


def set_status(cfg: dict, item_id: str, label: str) -> dict:
    """Add the target status label; remove any other status:* label."""
    labels = _labels(cfg)
    human = {"Backlog": labels["queue"], "In Progress": labels["in_progress"], "QA": labels["qa"],
             "Security": labels["security"], "In Review": labels["in_review"], "Human Review": labels["human_review"],
             "Done": labels["done"], "Dev Testing": labels["done"],  # "Dev Testing" = the old name of Done
             "Blocked": labels.get("blocked", "status:blocked")}
    target = human.get(label, label)
    out = _gh(["issue", "view", str(item_id), "--json", "labels"], cfg)
    names = [l["name"] for l in json.loads(out).get("labels", [])]
    if _is_page_report(names):
        raise ProviderError(f"#{item_id} is a page report ({PAGE_REPORT_LABEL}), not a pipeline ticket: its status is never changed")
    current = [n for n in names if n.startswith(STATUS_PREFIX)]
    if target == labels["security"] and target not in names:
        # boards onboarded before the Security lane have no such label yet; creating it is idempotent
        _gh(["label", "create", target, "--color", "b60205", "--force"], cfg)
    args = ["issue", "edit", str(item_id), "--add-label", target]
    for r in (c for c in current if c != target):
        args += ["--remove-label", r]
    _gh(args, cfg)
    return {"ok": True, "item_id": str(item_id), "status": target}


def create_card(cfg: dict, name: str, spec: str) -> dict:
    """File a new backlog ticket = create an issue with the spec in its body (after
    the spec_marker so list_ready parses it) and the queue label applied.
    `gh issue create` has no --json; it prints the new issue URL to stdout. The issue is assigned to whoever `gh` is
    logged in as (`--assignee @me`), the same as the PRs the lanes open, unless the config says `"assign_issues": false`."""
    queue = _labels(cfg)["queue"]
    marker = cfg.get("spec_marker", "")
    body = f"{marker}\n{spec}".strip() if marker else (spec or "")
    args = ["issue", "create", "--title", name, "--body", body, "--label", queue]
    if cfg.get("assign_issues", True):
        args += ["--assignee", "@me"]
    out = _gh(args, cfg)
    url = next((ln.strip() for ln in reversed(out.splitlines())
                if ln.strip().startswith("http")), out.strip())
    number = url.rstrip("/").split("/")[-1] if url else None
    return {"ok": True, "item_id": str(number) if number else None, "url": url}
