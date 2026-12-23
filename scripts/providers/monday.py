#!/usr/bin/env python3
"""Monday.com board provider for kiro-commander — Python stdlib only, no pip deps.

Driven by scripts/board.py, which loads config.json and dispatches to this module's
five functions. Requires MONDAY_API_TOKEN in the environment (never printed/logged).

Provider contract (every board provider exposes these, returning plain data):
  list_ready(cfg)              -> list[ticket dict]
  get_card(cfg, item_id)       -> ticket dict (with "updates")
  comment(cfg, item_id, text)  -> {"ok": True, "ref": <update id>}
  set_status(cfg, item_id, lbl)-> {"ok": True, "item_id": ..., "status": lbl}
  check_approval(cfg, item_id) -> {"approved": bool, "scanned_updates": int}
  create_card(cfg, name, spec) -> {"ok": True, "item_id": ..., "url": ...}

A ticket dict is {item_id, name, status, spec, columns}. Raises ProviderError on any
failure so board.py owns the exit code.
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request

API_URL = "https://api.monday.com/v2"
API_VERSION = "2024-10"


class ProviderError(Exception):
    pass


def _token() -> str:
    tok = os.environ.get("MONDAY_API_TOKEN", "").strip()
    if not tok:
        raise ProviderError("MONDAY_API_TOKEN not set in environment — run `kiro-commander onboard`")
    return tok


def _gql(query: str, variables: dict | None = None) -> dict:
    body = json.dumps({"query": query, "variables": variables or {}}).encode("utf-8")
    req = urllib.request.Request(API_URL, data=body, method="POST")
    req.add_header("Content-Type", "application/json")
    req.add_header("Authorization", _token())
    req.add_header("API-Version", API_VERSION)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:500]  # never echo headers
        raise ProviderError(f"HTTP {exc.code} from Monday API: {detail}")
    except urllib.error.URLError as exc:
        raise ProviderError(f"network error reaching Monday API: {exc.reason}")
    if "errors" in payload:
        raise ProviderError(f"GraphQL error: {json.dumps(payload['errors'])[:500]}")
    return payload.get("data", {})


def _parse_columns(item: dict) -> dict:
    return {cv.get("id"): cv.get("text") for cv in item.get("column_values", [])}


def _spec_marker(cfg: dict) -> str:
    return (cfg.get("spec_marker") or "spec:").strip().lower()


def _spec_from_updates(updates: list, cfg: dict) -> str | None:
    """Newest update whose body starts with the marker (e.g. 'spec:'), marker stripped.
    Newest wins so an edited spec (posted as a new update) supersedes the original."""
    marker = _spec_marker(cfg)
    cands = []
    for u in updates:
        body = (u.get("body") or "").strip()
        # Monday update bodies are HTML; strip tags for the prefix test.
        plain = re.sub(r"<[^>]+>", "", body).strip()
        if plain.lower().startswith(marker):
            cands.append((u.get("created_at") or "", plain[len(marker):].strip()))
    if not cands:
        return None
    cands.sort(key=lambda c: c[0])  # created_at ascending → last is newest
    return cands[-1][1]


def _item_to_card(item: dict, cfg: dict) -> dict:
    cols = _parse_columns(item)
    if cfg.get("spec_source") == "updates":
        spec = _spec_from_updates(item.get("updates", []), cfg)
    else:
        spec = cols.get(cfg["columns"]["spec"])
    return {
        "item_id": item.get("id"),
        "name": item.get("name"),
        "status": cols.get(cfg["columns"]["status"]),
        "spec": spec,
        "columns": cols,
        "is_subitem": False,
        "board_id": str(cfg["board_id"]),
    }


def _subitem_to_card(sub: dict, parent: dict, cfg: dict) -> dict:
    """Map a subitem (its own item, on the subitem board) to a ticket using the
    subitem column ids. Carries its own board_id so set_status targets it correctly."""
    sub_cfg = cfg.get("subitems", {})
    sub_cols = sub_cfg.get("columns", {})
    cols = _parse_columns(sub)
    return {
        "item_id": sub.get("id"),
        "name": sub.get("name"),
        "status": cols.get(sub_cols.get("status", "status")),
        "spec": cols.get(sub_cols.get("spec", "")),
        "columns": cols,
        "is_subitem": True,
        "parent_id": parent.get("id"),
        "parent_name": parent.get("name"),
        "board_id": str(sub_cfg.get("board_id") or (sub.get("board") or {}).get("id") or ""),
    }


def _queue_label(cfg: dict) -> str:
    labels = cfg.get("labels", {})
    return labels.get("queue") or labels.get("ready", "Backlog")


def list_ready(cfg: dict) -> list:
    # Fetch items and filter by Status client-side. The server-side items_page
    # rule filter is brittle across Monday API versions (a status rule can match
    # nothing even when labels are correct), so we read the text and compare here.
    query = """
    query ($board: ID!, $cursor: String) {
      boards(ids: [$board]) {
        items_page(limit: 100, cursor: $cursor) {
          cursor
          items {
            id name column_values { id text } updates { id body created_at }
            subitems { id name board { id } column_values { id text } }
          }
        }
      }
    }"""
    want = (_queue_label(cfg) or "").strip().lower()
    status_col = cfg["columns"]["status"]
    sub_status_col = cfg.get("subitems", {}).get("columns", {}).get("status", "status")
    include_subitems = cfg.get("include_subitems", False)
    # A ticket is only buildable when it carries a spec. This lets the queue column
    # hold admin/non-dev tickets safely — they are skipped, not attempted — and only
    # tickets you deliberately write a spec on drain. Set require_spec:false to opt out.
    require_spec = cfg.get("require_spec", True)
    cards, cursor = [], None

    def _wants(card):
        return (card.get("status") or "").strip().lower() == want \
            and (not require_spec or (card.get("spec") or "").strip())

    while True:
        data = _gql(query, {"board": str(cfg["board_id"]), "cursor": cursor})
        boards = data.get("boards") or []
        if not boards:
            break
        page = boards[0]["items_page"]
        for it in page["items"]:
            card = _item_to_card(it, cfg)
            if _wants(card):
                cards.append(card)
            if include_subitems:
                for sub in (it.get("subitems") or []):
                    sc = _subitem_to_card(sub, it, cfg)
                    if _wants(sc):
                        cards.append(sc)
        cursor = page.get("cursor")
        if not cursor:
            break
    return cards


def _state_for(status_text: str, cfg: dict) -> str:
    """Map a Monday Status label to our human lane name for the snapshot.
    Unmatched labels fall into Backlog; a 'blocked' label (any case) → Blocked."""
    labels = cfg.get("labels", {})
    s = (status_text or "").strip().lower()
    if s == "blocked" or s == (labels.get("blocked") or "blocked").strip().lower():
        return "Blocked"
    table = {
        (labels.get("queue") or "Backlog").strip().lower(): "Backlog",
        (labels.get("in_progress") or "In Progress").strip().lower(): "In Progress",
        (labels.get("qa") or "QA").strip().lower(): "QA",
        (labels.get("security") or "Security").strip().lower(): "Security",
        (labels.get("in_review") or "In Review").strip().lower(): "In Review",
        (labels.get("human_review") or "Human Review").strip().lower(): "Human Review",
        (labels.get("done") or "Done").strip().lower(): "Done",
        "dev testing": "Done",  # the old name of Done
    }
    return table.get(s, "Backlog")


def list_all(cfg: dict) -> list:
    """Every top-level item (and subitem when include_subitems), tagged with a
    `state` lane name, for the status snapshot. Does NOT filter by spec — status
    shows the real board, not just the buildable queue."""
    query = """
    query ($board: ID!, $cursor: String) {
      boards(ids: [$board]) {
        items_page(limit: 100, cursor: $cursor) {
          cursor
          items {
            id name column_values { id text }
            subitems { id name board { id } column_values { id text } }
          }
        }
      }
    }"""
    include_subitems = cfg.get("include_subitems", False)
    cards, cursor = [], None
    while True:
        data = _gql(query, {"board": str(cfg["board_id"]), "cursor": cursor})
        boards = data.get("boards") or []
        if not boards:
            break
        page = boards[0]["items_page"]
        for it in page["items"]:
            card = _item_to_card(it, cfg)
            card["state"] = _state_for(card.get("status"), cfg)
            cards.append(card)
            if include_subitems:
                for sub in (it.get("subitems") or []):
                    sc = _subitem_to_card(sub, it, cfg)
                    sc["state"] = _state_for(sc.get("status"), cfg)
                    cards.append(sc)
        cursor = page.get("cursor")
        if not cursor:
            break
    return cards


def get_card(cfg: dict, item_id: str) -> dict:
    query = """
    query ($ids: [ID!]) {
      items(ids: $ids) { id name column_values { id text } updates { id body created_at } }
    }"""
    data = _gql(query, {"ids": [str(item_id)]})
    items = data.get("items") or []
    if not items:
        raise ProviderError(f"no ticket with item_id {item_id}")
    card = _item_to_card(items[0], cfg)
    card["updates"] = items[0].get("updates", [])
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
    query = "query ($ids: [ID!]) { items(ids: $ids) { updates { body created_at } } }"
    data = _gql(query, {"ids": [str(item_id)]})
    items = data.get("items") or []
    updates = items[0].get("updates", []) if items else []
    approved = any(_is_approval(u.get("body") or "", word) for u in updates)
    return {"approved": approved, "scanned_updates": len(updates)}


def comment(cfg: dict, item_id: str, text: str) -> dict:
    query = "mutation ($item: ID!, $body: String!) { create_update(item_id: $item, body: $body) { id } }"
    data = _gql(query, {"item": str(item_id), "body": text})
    return {"ok": True, "ref": (data.get("create_update") or {}).get("id")}


def set_status(cfg: dict, item_id: str, label: str) -> dict:
    # Resolve the item's own board, so this works for a top-level item AND a
    # subitem (which lives on its own board with its own status column id).
    look = _gql("query ($ids: [ID!]) { items(ids: $ids) { board { id } } }", {"ids": [str(item_id)]})
    items = look.get("items") or []
    item_board = str((items[0]["board"]["id"] if items else cfg["board_id"]))
    sub_board = str(cfg.get("subitems", {}).get("board_id") or "")
    if item_board == sub_board:
        status_col = cfg.get("subitems", {}).get("columns", {}).get("status", "status")
    else:
        status_col = cfg["columns"]["status"]
    query = """
    mutation ($board: ID!, $item: ID!, $col: String!, $val: JSON!) {
      change_column_value(board_id: $board, item_id: $item, column_id: $col, value: $val) { id }
    }"""
    value = json.dumps({"label": label})
    data = _gql(query, {"board": item_board, "item": str(item_id), "col": status_col, "val": value})
    return {"ok": True, "item_id": (data.get("change_column_value") or {}).get("id"), "status": label}


def create_card(cfg: dict, name: str, spec: str) -> dict:
    """File a new backlog ticket = create a top-level item with the spec in the spec
    column and the queue Status label set, so list_ready picks it up."""
    board = str(cfg["board_id"])
    col_vals = {
        cfg["columns"]["status"]: {"label": _queue_label(cfg)},
        cfg["columns"]["spec"]: spec or "",
    }
    query = """
    mutation ($board: ID!, $name: String!, $vals: JSON!) {
      create_item(board_id: $board, item_name: $name, column_values: $vals) { id }
    }"""
    data = _gql(query, {"board": board, "name": name, "vals": json.dumps(col_vals)})
    item_id = (data.get("create_item") or {}).get("id")
    return {"ok": True, "item_id": item_id,
            "url": f"https://view.monday.com/boards/{board}/pulses/{item_id}" if item_id else None}
