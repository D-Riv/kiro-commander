#!/usr/bin/env python3
"""pr_review.py — review someone else's GitHub PR with the `gh` CLI: read it, preview the comment, post it once you approve.
  pr_review.py parse    <pr>                       owner/repo and number from a PR url (or owner/repo#N)
  pr_review.py fetch    <pr> [--dir D]             JSON: title, description, author, commits, files, linked issues, your earlier
                                                   review (round, open findings, commits since); writes the diff to <D>/pr.diff
  pr_review.py checkout <pr> [--dir D]             a scratch clone at the PR head (never your own checkout); says whether it is
                                                   safe to run the PR's code (same-repo branches only)
  pr_review.py render   <pr> --file F|-            validate the reviewer's payload, save it as the draft, print the preview + its digest
  pr_review.py publish  <pr> --file F|-            render and post in one step, no preview (the pipeline's Review lane, on the PRs it scores)
  pr_review.py post     <pr> --digest X            post exactly the previewed draft (refused if its digest or the PR head changed);
                                                   on a re-review also ticks the fixed items in your earlier comments, and adds the PR
                                                   to the `kc watch` list (see pr_watch.py)
<pr> is https://github.com/<owner>/<repo>/pull/<n> or <owner>/<repo>#<n>. Payload and comment format: pr_review_comment.py.
It only ever comments. It never approves, requests changes, merges, pushes to the PR, or edits anyone else's comment. stdlib only.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pr_review_comment as C  # noqa: E402

HOME = Path(os.environ.get("KC_PR_REVIEWS_HOME") or Path.home() / ".kiro" / "kiro-commander" / "pr-reviews")
NAME = r"[A-Za-z0-9_.-]+"
URL = re.compile(rf"^https://github\.com/({NAME})/({NAME})/pull/(\d+)(?:[/?#].*)?$")
SHORT = re.compile(rf"^({NAME})/({NAME})#(\d+)$")
FIELDS = "number,title,body,author,baseRefName,headRefName,headRefOid,isDraft,state,isCrossRepository,commits,files,additions,deletions,changedFiles,closingIssuesReferences,labels,url"


class PrError(Exception):
    pass


def parse(ref: str) -> tuple[str, str]:
    """('owner/repo', 'N') from a PR url or owner/repo#N."""
    m = URL.match(ref.strip()) or SHORT.match(ref.strip())
    if not m or m.group(1) in (".", "..") or m.group(2) in (".", ".."):
        raise PrError(f"not a GitHub PR url: {ref!r}. Use https://github.com/<owner>/<repo>/pull/<n> or <owner>/<repo>#<n>")
    return f"{m.group(1)}/{m.group(2)}", m.group(3)


def gh(*args: str, stdin: str | None = None) -> str:
    try:
        p = subprocess.run(["gh", *args], input=stdin, capture_output=True, text=True, timeout=180)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise PrError(f"gh failed to run: {e}")
    if p.returncode != 0:
        raise PrError(f"gh {' '.join(args[:3])}: {p.stderr.strip() or p.stdout.strip() or 'failed'}")
    return p.stdout


def _objects(text: str) -> list[dict]:
    """The JSON objects in `gh api --paginate --jq '.[]'` output (one per line, but don't rely on it)."""
    out, dec, i = [], json.JSONDecoder(), 0
    while i < len(text):
        if text[i].isspace():
            i += 1
            continue
        obj, i = dec.raw_decode(text, i)
        out.append(obj)
    return out


def view(repo: str, n: str) -> dict:
    return json.loads(gh("pr", "view", n, "--repo", repo, "--json", FIELDS))


def me() -> str:
    return gh("api", "user", "--jq", ".login").strip()


def my_reviews(repo: str, n: str) -> list[dict]:
    """My earlier review comments on this PR, oldest first: {id, url, body, state}."""
    login = me()
    jq = ".[] | {id, url: .html_url, body, login: .user.login}"
    rows = _objects(gh("api", "--paginate", f"repos/{repo}/issues/{n}/comments", "--jq", jq))
    return [{**r, "state": C.parse(r["body"])} for r in rows if r.get("login") == login and C.parse(r["body"])]


def since(repo: str, old: str, new: str) -> dict | None:
    """What changed between the reviewed head and now; None when the old commit is gone (force-push)."""
    if old == new:
        return {"commits": 0, "files": 0, "messages": [], "changed": []}
    try:
        c = json.loads(gh("api", f"repos/{repo}/compare/{old}...{new}"))
    except PrError:
        return None
    return {"commits": len(c.get("commits", [])), "files": len(c.get("files", [])),
            "messages": [x["commit"]["message"].splitlines()[0] for x in c.get("commits", [])][:30],
            "changed": [f["filename"] for f in c.get("files", [])][:100]}


def prior_state(repo: str, n: str, head: str) -> dict:
    mine = my_reviews(repo, n)
    if not mine:
        return {"reviewed": False}
    st = mine[-1]["state"]
    delta = since(repo, st["head"], head)
    return {"reviewed": True, "round": st["round"], "head": st["head"], "comment": mine[-1]["url"],
            "open": [f for f in st["findings"] if f["status"] == "open"], "since": delta,
            "history_rewritten": delta is None, "up_to_date": st["head"] == head}


def cmd_fetch(repo: str, n: str, a) -> dict:
    pr = view(repo, n)
    d = workdir(repo, n, a)
    (d / "pr.diff").write_text(gh("pr", "diff", n, "--repo", repo))
    issues = [{"number": i.get("number"), "title": i.get("title"), "body": ""} for i in pr.get("closingIssuesReferences") or []]
    for i in issues:
        try:
            i["body"] = json.loads(gh("issue", "view", str(i["number"]), "--repo", repo, "--json", "body"))["body"]
        except (PrError, ValueError):
            pass
    return {"repo": repo, "number": int(n), "url": pr["url"], "title": pr["title"], "description": pr["body"], "author": (pr["author"] or {}).get("login"),
            "state": pr["state"], "draft": pr["isDraft"], "base": pr["baseRefName"], "branch": pr["headRefName"], "head": pr["headRefOid"],
            "from_fork": pr["isCrossRepository"], "labels": [x["name"] for x in pr["labels"]],
            "stats": {"files": pr["changedFiles"], "additions": pr["additions"], "deletions": pr["deletions"]},
            "commits": [{"sha": c["oid"][:9], "title": c["messageHeadline"], "body": c.get("messageBody", "")} for c in pr["commits"]],
            "files": [{"path": f["path"], "additions": f["additions"], "deletions": f["deletions"]} for f in pr["files"]],
            "linked_issues": issues, "diff_file": str(d / "pr.diff"), "review": prior_state(repo, n, pr["headRefOid"])}


def cmd_checkout(repo: str, n: str, a) -> dict:
    pr = view(repo, n)
    d = Path(a.dir).expanduser() if a.dir else HOME / f"{repo.replace('/', '-')}-{n}" / "repo"
    git = lambda *x: subprocess.run(["git", "-C", str(d), *x], capture_output=True, text=True)
    if not (d / ".git").exists():
        d.parent.mkdir(parents=True, exist_ok=True)
        gh("repo", "clone", repo, str(d), "--", "--filter=blob:none", "--no-checkout")
    for step in (("fetch", "-q", "origin", f"pull/{n}/head"), ("checkout", "-q", "--detach", "FETCH_HEAD"), ("fetch", "-q", "origin", pr["baseRefName"])):
        r = git(*step)
        if r.returncode != 0:
            raise PrError(f"git {' '.join(step[:2])}: {r.stderr.strip()}")
    return {"dir": str(d), "head": git("rev-parse", "HEAD").stdout.strip(), "base_ref": f"origin/{pr['baseRefName']}",
            "safe_to_run_code": not pr["isCrossRepository"],
            "why": "a branch in this repo" if not pr["isCrossRepository"] else "from a fork: read it, but do not run its scripts or install its dependencies without the person's say-so"}


def build(repo: str, n: str, payload: dict) -> tuple[str, dict, dict]:
    """(comment body, state, earlier reviews) for a payload, checked against the PR as it is now."""
    pr = view(repo, n)
    if pr["state"] != "OPEN":
        raise PrError(f"the PR is {pr['state']}, not open")
    if not C.HEAD.fullmatch(str(payload.get("head", ""))):
        raise PrError("head must be the reviewed commit sha (7-40 hex characters)")
    if not pr["headRefOid"].startswith(payload["head"]):
        raise PrError(f"the PR head is now {pr['headRefOid'][:9]} but this review is of {payload.get('head')}: new commits arrived. Fetch and review again")
    earlier = my_reviews(repo, n)
    prior = earlier[-1]["state"] if earlier else None
    try:
        C.check(payload, prior)
        state = C.merge({**payload, "head": pr["headRefOid"]}, prior)
        delta = since(repo, prior["head"], pr["headRefOid"]) if prior else None
        ctx = {"repo": repo, "base": pr["baseRefName"], "changed_files": pr["changedFiles"], "additions": pr["additions"],
               "deletions": pr["deletions"], "since": delta if prior and delta else None}
        return C.render(payload, state, ctx), state, earlier
    except C.ReviewError as e:
        raise PrError(str(e))


def workdir(repo: str, n: str, a=None) -> Path:
    d = Path(a.dir).expanduser() if a is not None and a.dir else HOME / f"{repo.replace('/', '-')}-{n}"
    d.mkdir(parents=True, exist_ok=True)
    return d


def digest(body: str) -> str:
    return hashlib.sha256(body.encode()).hexdigest()[:12]


def cmd_post(repo: str, n: str, payload: dict, want: str | None) -> dict:
    """want=None is `publish`: no human preview. Only the pipeline's own Review lane uses it, on PRs it is scoring."""
    body, state, earlier = build(repo, n, payload)
    if want is not None and digest(body) != want:
        raise PrError(f"the comment changed since the preview (digest {digest(body)}, approved {want}). Show the new preview and get a yes again")
    url = gh("pr", "comment", n, "--repo", repo, "--body-file", "-", stdin=body).strip()
    warn = []
    for e in earlier:
        try:
            gh("api", "-X", "PATCH", f"repos/{repo}/issues/comments/{e['id']}", "--input", "-",
               stdin=json.dumps({"body": C.mark_updated(e["body"], state, url)}))
        except PrError as err:
            warn.append(f"could not update your earlier comment {e['url']}: {err}")
    return {"posted": url, "round": state["round"], "head": state["head"], "open": sum(f["status"] == "open" for f in state["findings"]), "warnings": warn}


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("cmd", choices=("parse", "fetch", "checkout", "render", "post", "publish"))
    ap.add_argument("pr")
    ap.add_argument("--dir")
    ap.add_argument("--file")
    ap.add_argument("--digest")
    a = ap.parse_args(argv)
    try:
        repo, n = parse(a.pr)
        if a.cmd == "parse":
            out = {"repo": repo, "number": int(n)}
        elif a.cmd in ("fetch", "checkout"):
            out = (cmd_fetch if a.cmd == "fetch" else cmd_checkout)(repo, n, a)
        else:
            draft = workdir(repo, n) / "draft.json"
            if a.cmd in ("render", "publish") and not a.file:
                ap.error(f"{a.cmd} needs --file <payload.json|->")
            try:
                payload = json.loads(sys.stdin.read() if a.file == "-" else Path(a.file or draft).read_text())
            except (OSError, json.JSONDecodeError) as e:
                raise PrError(f"cannot read the payload ({'no draft yet: run render first' if a.cmd == 'post' else e})")
            if a.cmd == "render":
                body, _, _ = build(repo, n, payload)
                draft.write_text(json.dumps(payload, indent=2))
                sys.stdout.write(body)
                print(f"digest: {digest(body)}", file=sys.stderr)
                return 0
            if a.cmd == "post" and not a.digest:
                ap.error("post needs --digest <the digest printed by render>")
            out = cmd_post(repo, n, payload, a.digest if a.cmd == "post" else None)
            draft.unlink(missing_ok=True)  # one preview, one post
            if a.cmd == "post":  # a review of someone else's PR: `kc watch` now tells you when they push (the pipeline's `publish` is not watched)
                try:
                    import pr_watch
                    pr_watch.record(repo, n, out["head"], out["round"])
                except Exception as err:  # never fail a posted review over the watch list
                    print(f"pr_review: review posted, but could not add it to the watch list: {err}", file=sys.stderr)
        print(json.dumps(out, indent=2))
        return 0
    except PrError as e:
        print(f"pr_review: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
