#!/usr/bin/env python3
"""apply_review.py — what `kc apply review <pr url>` runs: collect the feedback left on YOUR PR, then start the agent that applies it.
  apply_review.py <pr> [--dry-run]            check the PR is yours, list the feedback, start the `cmdr-pr-apply` agent (--dry-run: print its first message)
  apply_review.py feedback <pr> [--out F]     the same check and list as JSON (saved to F, default in the PR's work folder)
  apply_review.py reply-render <pr> --file F|- validate the agent's replies, save them as the draft, print the preview and its digest
  apply_review.py reply-post <pr> --digest X   post exactly the previewed replies (refused if they changed since the preview)
Only a PR you authored, open, with its branch in the same repo, and found as a clone in your workspace. Feedback = open kc-review findings,
unresolved review threads (with their ```suggestion blocks), review summaries and conversation comments by other people. The agent works in its
own worktree on the PR's branch, shows a plan you approve, commits, and pushes without force. It never merges, never resolves a thread, and
replies only after you approve the preview here. stdlib only.
"""
from __future__ import annotations
import argparse
import json
import os
import re
import sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import pr_review as P  # noqa: E402
import pr_review_comment as C  # noqa: E402
SUGGESTION = re.compile(r"```suggestion[^\n]*\n(.*?)```", re.S)
THREADS = ("query($o:String!,$r:String!,$n:Int!){repository(owner:$o,name:$r){pullRequest(number:$n){reviewThreads(first:100){nodes{"
           "id isResolved isOutdated path line startLine comments(first:30){nodes{databaseId url body createdAt author{login}}}}}}}}")
MAX_REPLY = 2000
def suggestion(body: str) -> str | None:
    """The replacement text of the last ```suggestion block in a comment, or None."""
    found = SUGGESTION.findall(body or "")
    return found[-1] if found else None
def thread_items(nodes: list[dict], me: str) -> list[dict]:
    """Unresolved review threads whose last word is not mine."""
    out = []
    for t in nodes:
        cs = (t.get("comments") or {}).get("nodes") or []
        login = lambda c: (c.get("author") or {}).get("login") or "ghost"  # noqa: E731
        if t.get("isResolved") or not cs or login(cs[-1]) == me:
            continue
        others = [c for c in cs if login(c) != me]
        out.append({"kind": "thread", "by": login(others[-1]), "where": f"{t.get('path')}:{t.get('line') or t.get('startLine') or '?'}",
                    "path": t.get("path"), "line": t.get("line"), "start_line": t.get("startLine"), "outdated": bool(t.get("isOutdated")),
                    "root_comment_id": cs[0].get("databaseId"), "url": cs[0].get("url"),
                    "body": "\n\n".join(f"@{login(c)}: {c.get('body') or ''}" for c in cs)[:3000],
                    "suggestion": next((s for c in reversed(others) if (s := suggestion(c.get("body")))), None)})
    return out
def feedback(repo: str, n: str) -> dict:
    pr = P.view(repo, n)
    me = P.me()
    refusal = None
    if (pr.get("author") or {}).get("login") != me:
        refusal = f"this PR is by {(pr.get('author') or {}).get('login')}, not you ({me}): `kc apply review` only edits your own PRs"
    elif pr["state"] != "OPEN":
        refusal = f"the PR is {pr['state'].lower()}"
    elif pr["isCrossRepository"]:
        refusal = "the PR comes from a fork: its branch is not yours to push to"
    owner, name = repo.split("/")
    rows = P.comments(repo, n)
    items = [{"kind": "kc-review", "by": r.get("login"), "where": f["file"], "finding": f, "url": r.get("url")}
             for r in P.reviews(repo, n, rows)[-1:] for f in r["state"]["findings"] if f.get("status") == "open"]
    items = [{**i, "body": f"{i['finding'].get('id')} ({i['finding'].get('severity')}): {i['finding'].get('issue')}\n{i['finding'].get('why') or ''}\n"
              f"{i['finding'].get('suggestion') or ''}".strip(), "suggestion": None} for i in items]
    try:
        nodes = json.loads(P.gh("api", "graphql", "-f", f"query={THREADS}", "-f", f"o={owner}", "-f", f"r={name}", "-F", f"n={n}"))
        items += thread_items(nodes["data"]["repository"]["pullRequest"]["reviewThreads"]["nodes"], me)
    except (P.PrError, KeyError, ValueError) as e:
        refusal = refusal or f"could not read the review threads ({str(e)[:120]}); nothing was changed"
    jq = ".[] | {id, by: .user.login, at: .submitted_at, state, body, url: .html_url}"
    for r in P._objects(P.gh("api", "--paginate", f"repos/{repo}/pulls/{n}/reviews", "--jq", jq)):
        if r["by"] != me and (r.get("body") or "").strip() and r["state"] != "DISMISSED":
            items.append({"kind": "review", "by": r["by"], "where": f"review ({r['state'].lower()})", "url": r["url"], "body": r["body"][:3000],
                          "suggestion": None})
    items += [{"kind": "comment", "by": c["login"], "where": "conversation", "url": c["url"], "body": (c["body"] or "")[:3000], "suggestion": None}
              for c in rows if c["login"] != me and not C.parse(c["body"]) and not c["login"].endswith("[bot]") and (c["body"] or "").strip()]
    for i, it in enumerate(items, 1):
        it["id"] = f"F{i}"
    if not items and not refusal:
        refusal = "no feedback to apply: no open kc-review findings, no unresolved threads and no comments from others"
    import preflight
    import verify_detect
    clone = next((str(p) for s, p in verify_detect.workspace_repos(preflight.workspace_root(os.environ.get("KC_WORKSPACE"))) if s.lower() == repo.lower()), None)
    if not clone and not refusal:
        refusal = f"{repo} is not cloned in this workspace: run `kc apply review` from the folder that holds the clone"
    return {"repo": repo, "number": int(n), "url": pr["url"], "title": pr["title"], "me": me, "branch": pr["headRefName"], "base": pr["baseRefName"],
            "head": pr["headRefOid"], "draft": pr["isDraft"], "repo_path": clone, "refusal": refusal, "items": items,
            "commits": [{"sha": c["oid"][:9], "title": c["messageHeadline"]} for c in pr["commits"]][-30:], "work_dir": str(P.workdir(repo, n))}
def route(data: dict, replies: list[dict]) -> tuple[list[dict], str]:
    """Thread replies go on their own thread; everything else becomes one summary comment. Returns (thread replies, summary text)."""
    by_id = {i["id"]: i for i in data["items"]}
    threads, lines = [], []
    for r in replies:
        it = by_id.get(r.get("item"))
        body = (r.get("body") or "").strip()
        if not it:
            raise P.PrError(f"reply to {r.get('item')!r}: no such feedback item (use the F ids from the list)")
        if not body or len(body) > MAX_REPLY:
            raise P.PrError(f"reply to {it['id']}: 1 to {MAX_REPLY} characters")
        if it["kind"] == "thread":
            threads.append({"item": it["id"], "comment_id": it["root_comment_id"], "body": body})
        else:
            label = it["finding"]["id"] if it["kind"] == "kc-review" else f"@{it['by']}'s {it['kind']}"
            lines.append(f"- **{label}**: {body}")
    return threads, ("Applied your feedback:\n\n" + "\n".join(lines)) if lines else ""
def preview(threads: list[dict], summary: str) -> str:
    out = [f"### On thread {t['item']} (reply to comment {t['comment_id']})\n{t['body']}" for t in threads]
    return "\n\n".join(out + ([f"### One comment on the conversation\n{summary}"] if summary else [])) + "\n"
def reply_post(repo: str, n: str, data: dict, replies: list[dict], want: str) -> dict:
    threads, summary = route(data, replies)
    if P.digest(preview(threads, summary)) != want:
        raise P.PrError("the replies changed since the preview. Show the new preview and get a yes again")
    posted = []
    for t in threads:
        posted.append(json.loads(P.gh("api", "-X", "POST", f"repos/{repo}/pulls/{n}/comments/{t['comment_id']}/replies", "-f", f"body={t['body']}")).get("html_url"))
    if summary:
        posted.append(P.gh("pr", "comment", n, "--repo", repo, "--body-file", "-", stdin=summary).strip())
    return {"posted": posted}
def render_list(data: dict) -> str:
    lines = [f"\n{data['title']}  ({data['url']})", f"  branch {data['branch']} → {data['base']}, {len(data['items'])} piece(s) of feedback:\n"]
    for it in data["items"]:
        first = " ".join((it["body"] or "").split())[:90]
        lines.append(f"  {it['id']:>3}.  {it['kind']:<9} @{it['by']}  {it['where']}{'  (outdated)' if it.get('outdated') else ''}\n         {first}")
    return "\n".join(lines) + "\n"
def message(data: dict, path: Path) -> str:
    slim = {k: data[k] for k in ("repo", "number", "url", "branch", "base", "head", "repo_path", "me", "work_dir")}
    return ("kc apply review: apply the feedback on this PR. Follow your playbook from step 0.\n\n```json\n" + json.dumps(slim, indent=2) +
            f"\n```\n\nThe full feedback list is in {path}.\n")
def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("args", nargs="+")
    ap.add_argument("--out")
    ap.add_argument("--file")
    ap.add_argument("--digest")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    cmd = a.args[0] if a.args[0] in ("feedback", "reply-render", "reply-post") else "start"
    ref = a.args[-1]
    try:
        repo, n = P.parse(ref)
        work = P.workdir(repo, n)
        path = Path(a.out) if a.out else work / "feedback.json"
        if cmd in ("start", "feedback"):
            data = feedback(repo, n)
            path.write_text(json.dumps(data, indent=2))
            if cmd == "feedback":
                print(json.dumps(data, indent=2))
                return 2 if data["refusal"] else 0
            if data["refusal"]:
                print(f"apply review: {data['refusal']}", file=sys.stderr)
                return 2
            print(render_list(data))
            msg = message(data, path)
            if a.dry_run:
                print(msg)
                return 0
            os.execvp("kiro-cli", ["kiro-cli", "chat", "--v3", "--agent", "cmdr-pr-apply", msg])
        data = json.loads((work / "feedback.json").read_text())
        draft = work / "replies.json"
        if cmd == "reply-render":
            replies = json.loads(sys.stdin.read() if a.file == "-" else Path(a.file).read_text())
            threads, summary = route(data, replies)
            draft.write_text(json.dumps(replies))
            text = preview(threads, summary)
            sys.stdout.write(text)
            print(f"digest: {P.digest(text)}", file=sys.stderr)
            return 0
        if not a.digest:
            ap.error("reply-post needs --digest <the digest printed by reply-render>")
        out = reply_post(repo, n, data, json.loads(draft.read_text()), a.digest)
        draft.unlink(missing_ok=True)
        print(json.dumps(out, indent=2))
        return 0
    except P.PrError as e:
        print(f"apply review: {e}", file=sys.stderr)
        return 2
    except FileNotFoundError as e:
        print(f"apply review: {e.filename or e}: run `feedback` first" if cmd != "start" else "kiro-cli is not on your PATH. Install it or open a new terminal.", file=sys.stderr)
        return 1
if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
