#!/usr/bin/env python3
"""Shared helpers for the handle-pr PR screening scripts.

The repository comes from the current working directory (its `upstream` remote,
else `origin`) and the account from the authenticated `gh` session, so the
scripts are always pointed at the repo you are standing in. Run them from
inside the clone. Only `gh` (authenticated) and the Python standard library are
needed.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import re
import subprocess
import sys
import time
from urllib.parse import quote

DEFAULT_JOBS = int(os.environ.get("JOBS", "8"))

# Check-run conclusions. Anything not in OK_CONCLUSIONS blocks; `stale` means
# the run was superseded and must not be read as a failure.
OK_CONCLUSIONS = {"success", "neutral", "skipped", "stale"}
# Legacy commit-status states (StatusContext entries).
OK_STATUS_STATES = {"success"}
PENDING_STATUS_STATES = {"pending", "expected"}

# A check name is only a gate when its latest run for the head failed. Older
# runs of the same (app, name) are reported as superseded, never as failures.
DEFAULT_IGNORE_CHECK = r"(?i)coderabbit"

# A work-in-progress PR is never a merge reminder, even if it is approved: the
# title says the author has not finished. Matched as a word so titles that merely
# contain the letters (e.g. "swipe") are not swept in.
WIP_TITLE = re.compile(r"(?i)\bwip\b")

# A PR that declares itself stacked on another PR carries that PR's diff. It is
# never merge-ready (merging it lands two PRs at once) and it is not reviewed as
# code: the declared dependency is a structural refusal, decided by the PR body
# so the verdict does not depend on how the diff looks. Matched on the body only
# -- a comment saying "stacked on #n" describes history, not this PR's shape.
STACKED_ON = re.compile(
    r"(?i)\bstacked\s+(?:on\s+top\s+of|atop|on|above)\s*:?\s*#(\d+)"
)

MAX_COMMENTS = 40
MAX_BODY_CHARS = 2000


def die(message: str) -> "NoReturn":
    print(f"screen: {message}", file=sys.stderr)
    raise SystemExit(2)


def gh(args: list[str], timeout: int = 120) -> str:
    # GitHub intermittently returns 5xx on the commit status / check-runs
    # endpoints. One transient failure must not abort the whole deterministic
    # screen, so retry only server errors; real errors still die immediately.
    transient_5xx = re.compile(r"HTTP [5][0-9][0-9]")
    attempts = 0
    while True:
        try:
            proc = subprocess.run(
                ["gh", *args], capture_output=True, text=True, timeout=timeout
            )
        except FileNotFoundError:
            die("gh CLI not found on PATH")
        except subprocess.TimeoutExpired:
            die(f"`gh {' '.join(args)}` timed out")
        if proc.returncode == 0:
            return proc.stdout
        err = proc.stderr.strip()
        if attempts < 5 and transient_5xx.search(err):
            attempts += 1
            time.sleep(attempts)
            continue
        die(f"`gh {' '.join(args)}` failed: {err}")


def git(args: list[str], timeout: int = 120) -> str | None:
    """Run git in the current working copy. None means "could not answer" — a
    screening failure here degrades the changeset, it never aborts the run."""
    try:
        proc = subprocess.run(
            ["git", *args], capture_output=True, text=True, timeout=timeout
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    return proc.stdout.strip() or None


def default_resolve_merge_base(number: int, base_ref: str, base_sha: str, head_sha: str) -> str | None:
    """merge-base(base, head) in the working copy, fetching the two refs if needed.

    Screening runs inside the clone, so both commits are usually already local.
    When they are not, fetch the same two refs a reviewer worktree would and
    retry once. Returns None when the merge base cannot be established.
    """
    found = git(["merge-base", base_sha, head_sha])
    if found:
        return found
    git(["fetch", "--no-tags", "upstream", f"+refs/pull/{number}/head:refs/remotes/upstream/pr/{number}"], timeout=300)
    if base_ref:
        git(["fetch", "--no-tags", "upstream", f"+refs/heads/{base_ref}:refs/remotes/upstream/{base_ref}"], timeout=300)
    return git(["merge-base", base_sha, head_sha])


resolve_merge_base = default_resolve_merge_base


def changeset(number: int, base_ref: str, base_sha: str, head_sha: str, last_reviewed_sha: str | None) -> tuple[str, str]:
    """The exact range the reviewer must read, as `<from>..<to>`.

    Never left to the orchestrator to derive: a hand-built range is how a
    review drifts onto code the PR did not touch.

    - I reviewed this head already -> only the delta since that review.
    - I reviewed an older head -> that review's SHA up to the new head.
    - I never reviewed it -> merge-base(base, head)..head, so commits that only
      landed on the base branch are excluded. If the merge base cannot be
      resolved, fall back to base..head and say so via the second return value.
    """
    if last_reviewed_sha:
        if last_reviewed_sha == head_sha:
            return f"{head_sha}..{head_sha}", "none"
        return f"{last_reviewed_sha}..{head_sha}", "previous-review"
    start = resolve_merge_base(number, base_ref, base_sha, head_sha)
    if start:
        return f"{start}..{head_sha}", "merge-base"
    return f"{base_sha}..{head_sha}", "base"


def _page_items(page) -> list:
    if isinstance(page, list):
        return page
    if isinstance(page, dict):
        for key in ("items", "check_runs", "statuses"):
            if isinstance(page.get(key), list):
                return page[key]
    return []


def api(path: str, paginate: bool = False):
    """GET a REST path. With paginate=True every page is flattened into one list."""
    out = gh(["api", path, *(["--paginate", "--slurp"] if paginate else [])])
    data = json.loads(out) if out.strip() else None
    if not paginate:
        return data
    flat: list = []
    for page in data or []:
        flat.extend(_page_items(page))
    return flat


def _cached(cache: dict | None, key: tuple, loader):
    if cache is not None and key in cache:
        return cache[key]
    value = loader()
    if cache is not None:
        cache[key] = value
    return value


def fetch_issue_comments(repo: str, number: int, cache: dict | None = None) -> list[dict]:
    return _cached(
        cache, (repo, number, "issue_comments"),
        lambda: api(f"repos/{repo}/issues/{number}/comments?per_page=100", paginate=True) or [],
    )


def fetch_review_comments(repo: str, number: int, cache: dict | None = None) -> list[dict]:
    return _cached(
        cache, (repo, number, "review_comments"),
        lambda: api(f"repos/{repo}/pulls/{number}/comments?per_page=100", paginate=True) or [],
    )


def fetch_reviews(repo: str, number: int) -> list[dict]:
    return api(f"repos/{repo}/pulls/{number}/reviews?per_page=100", paginate=True) or []


def mine_reviews(reviews: list[dict], me: str) -> list[dict]:
    return sorted(
        [r for r in reviews if (r.get("user") or {}).get("login") == me],
        key=lambda r: r.get("submitted_at") or "",
    )


def resolve_repo() -> str:
    """OWNER/REPO of the repo this working directory tracks.

    `upstream` is preferred, because this loop reviews the upstream project, not
    the fork you happen to have checked out; `origin` is the fallback for a clone
    that has no upstream of its own. The name is taken from the remote URL, never
    from the directory name — the directory may be renamed (e.g. `ragflow3`).
    """
    for remote in ("upstream", "origin"):
        proc = subprocess.run(
            ["git", "remote", "get-url", remote],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if proc.returncode == 0:
            url = proc.stdout.strip()
            if not url:
                continue
            # https://github.com/o/r.git | git@github.com:o/r.git | ssh://git@github.com/o/r.git
            match = re.search(r"github\.com[:/]([^/]+)/([^/]+?)(?:\.git)?/?$", url)
            if match:
                return f"{match.group(1)}/{match.group(2)}"
            die(f"remote {remote!r} is not a github.com URL: {url!r}")
    die("no upstream or origin remote here; run from inside the repo clone")


def resolve_user() -> str:
    login = gh(["api", "user", "--jq", ".login"]).strip()
    if not login:
        die("could not resolve the authenticated user; check `gh auth status`")
    return login


# Structured fields pulled per candidate so obvious drafts/conflicts can be
# dropped without a per-PR round-trip; the authoritative re-read still happens
# for anything that survives this filter.
LIST_JSON = "number,title,url,headRefOid,isDraft,mergeable,labels,reviewRequests"


CANDIDATE_KINDS = ("review-requested", "reviewed-by")


def candidate_records(
    repo: str, me: str, kinds: tuple[str, ...] = CANDIDATE_KINDS
) -> dict[int, dict]:
    """Union of the requested search qualifiers, deduplicated by number.

    Defaults to `review-requested:me` and `reviewed-by:me`. Uses `gh pr list
    --search`, which applies the qualifier server-side and returns structured
    fields. `gh pr list` is capped by `--limit` and does not paginate — the
    repo-wide pitfall of missing low-numbered PRs — but that only applies when
    enumerating *all* open PRs; a reviewer-filtered set is small and bounded, so
    a generous limit cannot truncate it. Anything that survives here is still
    re-read from REST before it can be emitted.
    """
    records: dict[int, dict] = {}
    for kind in kinds:
        qualifier = f"{kind}:{me}"
        out = gh(
            [
                "pr", "list", "--repo", repo, "--state", "open",
                "--search", qualifier, "--limit", "500", "--json", LIST_JSON,
            ]
        )
        for pr in json.loads(out or "[]"):
            number = pr.get("number")
            if isinstance(number, int):
                records.setdefault(number, pr)
    return records


def _run_order(run: dict) -> tuple:
    return (run.get("started_at") or "", run.get("completed_at") or "", run.get("id") or 0)


def collect_checks(repo: str, sha: str, ignore_re: "re.Pattern[str]") -> dict:
    """Latest check run per (app, name) plus legacy status contexts.

    GitHub keeps every attempt of a re-run check on the commit, so a failure
    that a newer run of the same workflow already superseded is still in the
    payload. Grouping by (app, name) and keeping the newest run is what makes
    the verdict deterministic.
    """
    runs = api(f"repos/{repo}/commits/{sha}/check-runs?per_page=100", paginate=True)
    latest: dict[tuple, dict] = {}
    attempts: dict[tuple, int] = {}
    for run in runs:
        name = run.get("name") or ""
        if not name or ignore_re.search(name):
            continue
        key = ((run.get("app") or {}).get("slug") or "", name)
        attempts[key] = attempts.get(key, 0) + 1
        if key not in latest or _run_order(run) >= _run_order(latest[key]):
            latest[key] = run

    status = api(f"repos/{repo}/commits/{sha}/status") or {}
    for entry in status.get("statuses") or []:
        name = entry.get("context") or ""
        if not name or ignore_re.search(name):
            continue
        key = ("status-context", name)
        attempts[key] = attempts.get(key, 0) + 1
        current = latest.get(key)
        if current is None or (entry.get("updated_at") or "") >= (
            current.get("updated_at") or ""
        ):
            latest[key] = entry

    passed, failed, pending = [], [], []
    for key, item in latest.items():
        name = key[1]
        if key[0] == "status-context":
            state = (item.get("state") or "").lower()
            verdict = (
                "passed"
                if state in OK_STATUS_STATES
                else "pending"
                if state in PENDING_STATUS_STATES
                else "failed"
            )
            conclusion = state
        else:
            verdict = (
                "pending"
                if (item.get("status") or "") != "completed"
                else "passed"
                if item.get("conclusion") in OK_CONCLUSIONS
                else "failed"
            )
            conclusion = item.get("conclusion") or item.get("status") or ""
        bucket = {"passed": passed, "failed": failed, "pending": pending}[verdict]
        record = {
            "name": name,
            "conclusion": conclusion,
            "url": item.get("details_url") or item.get("target_url") or "",
        }
        if attempts.get(key, 1) > 1:
            record["superseded_runs"] = attempts[key] - 1
        bucket.append(record)

    return {
        "total": len(passed) + len(failed) + len(pending),
        "passed": passed,
        "failed": failed,
        "pending": pending,
    }


def author_replies_since(
    repo: str, number: int, me: str, my_last_at: str, reviews: list[dict], author: str,
    cache: dict | None = None
) -> list[dict]:
    """What the PR author said after my last review — issue comments, inline
    review comments, and the author's own review. Returned raw; the LLM judges
    whether the reply settles my finding.

    Only the author is collected, always: the author is the one participant who
    can act on a review finding, so a maintainer, another reviewer or a bot
    talking leaves the PR exactly as reviewable as it was. That is a rule of the
    screen, not a knob — a round that also collected outside voices re-opens PRs
    whose author has said nothing and never closes them."""
    events: list[dict] = []
    for comment in fetch_issue_comments(repo, number, cache):
        if (comment.get("created_at") or "") > my_last_at:
            events.append(
                {
                    "kind": "issue-comment",
                    "author": (comment.get("user") or {}).get("login") or "",
                    "at": comment.get("created_at") or "",
                    "url": comment.get("html_url") or "",
                    "body": comment.get("body") or "",
                }
            )
    for comment in fetch_review_comments(repo, number, cache):
        if (comment.get("created_at") or "") > my_last_at:
            events.append(
                {
                    "kind": "inline-comment",
                    "author": (comment.get("user") or {}).get("login") or "",
                    "at": comment.get("created_at") or "",
                    "url": comment.get("html_url") or "",
                    "path": comment.get("path") or "",
                    "body": comment.get("body") or "",
                }
            )
    for review in reviews:
        if (review.get("submitted_at") or "") > my_last_at:
            events.append(
                {
                    "kind": "review",
                    "author": (review.get("user") or {}).get("login") or "",
                    "state": (review.get("state") or "").upper(),
                    "at": review.get("submitted_at") or "",
                    "url": review.get("html_url") or "",
                    "body": review.get("body") or "",
                }
            )

    events = [e for e in events if e["author"] == author and e["author"] != me]
    events.sort(key=lambda e: e["at"])
    for event in events[:MAX_COMMENTS]:
        if len(event["body"]) > MAX_BODY_CHARS:
            event["body"] = event["body"][:MAX_BODY_CHARS] + "…"
    return events[:MAX_COMMENTS]


def last_published_comment(
    repo: str, number: int, me: str, reviews: list[dict], cache: dict | None = None
) -> str | None:
    """Latest timestamp of a review or comment I published on this PR.

    Counts my submitted reviews, issue comments, and inline review comments.
    Used by the Phase 1 dispatch cooldown. Returns None when I have never
    published anything here.
    """
    latest = ""
    for review in reviews:
        if ((review.get("user") or {}).get("login")) == me:
            at = review.get("submitted_at") or ""
            if at > latest:
                latest = at
    for comment in fetch_issue_comments(repo, number, cache):
        if ((comment.get("user") or {}).get("login")) == me:
            at = comment.get("created_at") or ""
            if at > latest:
                latest = at
    for comment in fetch_review_comments(repo, number, cache):
        if ((comment.get("user") or {}).get("login")) == me:
            at = comment.get("created_at") or ""
            if at > latest:
                latest = at
    return latest or None


def mentions_user(body: str, login: str) -> bool:
    """Whether a comment body contains an explicit `@login` mention."""
    if not body or not login:
        return False
    pattern = r"(?i)(?<![\w-])@%s(?![\w-])" % re.escape(login)
    return re.search(pattern, body) is not None


def author_mention_since(
    repo: str, number: int, me: str, since: str, reviews: list[dict], author: str,
    cache: dict | None = None
) -> dict | None:
    """Earliest event by the PR author after `since` that explicitly mentions @me.

    Scans the author's issue comments, inline review comments, and review
    bodies without truncating the body (a mention far into a long reply still
    counts). Returns None when the author has not mentioned me since `since`.
    """
    events: list[dict] = []
    for comment in fetch_issue_comments(repo, number, cache):
        if (comment.get("created_at") or "") > since:
            events.append(_mention_event(
                "issue-comment", _user_login(comment), comment.get("created_at"),
                comment.get("html_url"), comment.get("body"),
            ))
    for comment in fetch_review_comments(repo, number, cache):
        if (comment.get("created_at") or "") > since:
            events.append(_mention_event(
                "inline-comment", _user_login(comment), comment.get("created_at"),
                comment.get("html_url"), comment.get("body"),
            ))
    for review in reviews:
        if (review.get("submitted_at") or "") > since:
            events.append(_mention_event(
                "review", _user_login(review), review.get("submitted_at"),
                review.get("html_url"), review.get("body"),
            ))

    hits = [
        e for e in events
        if e and e["author"] == author and e["author"] != me
        and mentions_user(e["body"], me)
    ]
    if not hits:
        return None
    hits.sort(key=lambda e: e["at"])
    first = hits[0]
    return {"kind": first["kind"], "at": first["at"], "url": first["url"]}


def _user_login(item: dict) -> str:
    return (item.get("user") or {}).get("login") or ""


def _mention_event(kind: str, author: str, at: str | None, url: str | None, body: str | None) -> dict:
    return {
        "kind": kind,
        "author": author,
        "at": at or "",
        "url": url or "",
        "body": body or "",
    }


GITHUB_COMMITTER_EMAIL = "noreply@github.com"
GITHUB_MERGE_UPDATE = re.compile(r"(?m)^Merge branch '[^']+' into ")


def pr_commits(repo: str, number: int, cache: dict | None = None) -> list[dict]:
    def load():
        commits = api(f"repos/{repo}/pulls/{number}/commits?per_page=100", paginate=True)
        return [c for c in commits or [] if isinstance(c, dict)]
    return _cached(cache, (repo, number, "commits"), load)


def commit_authored_at(commit: dict) -> str:
    """Original author timestamp. GitHub's Update with rebase preserves it while
    rewriting the committer and committer date, so it is the only field that
    tracks author work."""
    data = commit.get("commit") or {}
    return ((data.get("author") or {}).get("date")) or ""


def is_github_merge_update(commit: dict) -> bool:
    """A merge commit GitHub created for the "Update branch" button."""
    data = commit.get("commit") or {}
    if len(commit.get("parents") or []) < 2:
        return False
    committer = data.get("committer") or {}
    login = ((commit.get("committer") or {}).get("login")) or ""
    by_github = login == "web-flow" or (
        committer.get("name") == "GitHub"
        and committer.get("email") == GITHUB_COMMITTER_EMAIL
    )
    return by_github and bool(GITHUB_MERGE_UPDATE.search(data.get("message") or ""))


def _api_optional(path: str):
    try:
        proc = subprocess.run(
            ["gh", "api", path], capture_output=True, text=True, timeout=60
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    try:
        return json.loads(proc.stdout) if proc.stdout.strip() else None
    except json.JSONDecodeError:
        return None


def _pr_changes_signature(repo: str, base_ref: str, head_sha: str):
    """The PR's net change against the base branch, as comparable file patches.

    Both sides are computed from their own merge base with `base_ref`, so
    commits that only landed on the base branch drop out. Returns None when
    the comparison cannot be established reliably."""
    if not base_ref or not head_sha:
        return None
    data = _api_optional(
        f"repos/{repo}/compare/{quote(base_ref, safe='')}...{head_sha}"
    )
    if not isinstance(data, dict):
        return None
    files = data.get("files")
    if not isinstance(files, list):
        return None
    if (data.get("total_files") or len(files)) > len(files):
        return None
    def changed_lines(patch: str) -> tuple[str, ...]:
        return tuple(
            line for line in patch.splitlines()
            if line.startswith(("+", "-"))
            and not line.startswith(("+++", "---"))
        )

    return tuple(sorted(
        (
            f.get("filename") or "",
            f.get("status") or "",
            changed_lines(f.get("patch") or ""),
        )
        for f in files if isinstance(f, dict)
    ))


def head_moved_by_branch_update(
    repo: str, number: int, base_ref: str, last_reviewed_sha: str, head_sha: str,
    cache: dict | None = None
) -> bool:
    """Whether the head moved without new author work, because the author ran
    GitHub's Update branch (merge or rebase of the base branch).

    - Update with merge keeps the reviewed commit in the history and appends
      only GitHub-generated merge commits.
    - Update with rebase rewrites the commits (preserving authored dates); the
      PR's net change against the base branch stays identical, while any new
      author commit changes it. Compare the net change on both heads.
    """
    if not head_sha or not last_reviewed_sha:
        return False
    commits = pr_commits(repo, number, cache)
    shas = [c.get("sha") for c in commits]
    if head_sha not in shas:
        return False
    if last_reviewed_sha in shas:
        start = shas.index(last_reviewed_sha) + 1
        tail = commits[start:shas.index(head_sha) + 1]
        if tail and all(is_github_merge_update(c) for c in tail):
            return True
    old_sig = _pr_changes_signature(repo, base_ref, last_reviewed_sha)
    new_sig = _pr_changes_signature(repo, base_ref, head_sha)
    return old_sig is not None and old_sig == new_sig


def author_last_action(
    repo: str, number: int, author: str, reviews: list[dict], cache: dict | None = None
) -> str | None:
    """Latest timestamp of an action by the PR author on this PR.

    Actions include the author's reviews, issue comments, inline review
    comments, and authored commits. Commits count by their authored date:
    GitHub's Update with rebase/merge rewrites committer and committer date
    (or adds a merge commit) on the author's behalf, which is not author work.
    Used by the orchestrator to defer reviews of negative-score contributors
    until 12 hours after their last action. Returns None when no timestamp is
    available.
    """
    latest = ""
    for review in reviews:
        if ((review.get("user") or {}).get("login")) == author:
            at = review.get("submitted_at") or ""
            if at > latest:
                latest = at
    for comment in fetch_issue_comments(repo, number, cache):
        if ((comment.get("user") or {}).get("login")) == author:
            at = comment.get("created_at") or ""
            if at > latest:
                latest = at
    for comment in fetch_review_comments(repo, number, cache):
        if ((comment.get("user") or {}).get("login")) == author:
            at = comment.get("created_at") or ""
            if at > latest:
                latest = at
    for commit in pr_commits(repo, number, cache):
        login = ((commit.get("author") or {}).get("login")) or ""
        if login and login != author:
            continue
        if is_github_merge_update(commit):
            continue
        at = commit_authored_at(commit) or (
            ((commit.get("commit") or {}).get("committer") or {}).get("date")
        ) or ""
        if at > latest:
            latest = at
    return latest or None


def fetch_pr(repo: str, number: int) -> dict:
    pr = api(f"repos/{repo}/pulls/{number}")
    # GitHub computes mergeability lazily; the first read can return null.
    for _ in range(3):
        if pr.get("mergeable") is not None:
            break
        time.sleep(2)
        pr = api(f"repos/{repo}/pulls/{number}")
    return pr


def base_entry(pr: dict) -> dict:
    body = pr.get("body") or ""
    stacked = STACKED_ON.search(body)
    return {
        "number": pr.get("number"),
        "title": pr.get("title") or "",
        "url": pr.get("html_url") or "",
        "author": (pr.get("user") or {}).get("login") or "",
        "head_sha": ((pr.get("head") or {}).get("sha")) or "",
        "base_ref": ((pr.get("base") or {}).get("ref")) or "",
        "base_sha": ((pr.get("base") or {}).get("sha")) or "",
        "labels": [label.get("name") for label in pr.get("labels") or [] if label.get("name")],
        "stacked_on": int(stacked.group(1)) if stacked else None,
    }


def gate_reason(checks: dict, phase: str) -> str:
    """CI gate per phase. A failing check always blocks. A pending check only
    blocks Phase 2 (merge-ready): Phase 1 reviews the diff, which a run still in
    flight cannot change, so a pending check is not a reason to skip a review."""
    if checks["failed"]:
        return "failing check: " + ", ".join(c["name"] for c in checks["failed"])
    if phase == "2" and checks["pending"]:
        return "pending check: " + ", ".join(c["name"] for c in checks["pending"])
    return ""


def validate_candidate(
    repo: str, number: int, candidate: dict | None = None
) -> tuple[dict | None, str]:
    """Authoritative PR read and cheap eligibility checks.

    `candidate` is the row from `gh pr list`. A confirmed draft/WIP title or
    conflict there is cheap proof, so those PRs are dropped without any further
    call; anything else still needs the authoritative REST re-read before it can
    be emitted.
    """
    if candidate is not None:
        if candidate.get("isDraft") or WIP_TITLE.search(candidate.get("title") or ""):
            return None, "draft or WIP in title"
        if candidate.get("mergeable") == "CONFLICTING":
            return None, "conflicting"

    pr = fetch_pr(repo, number)

    state = (pr.get("state") or "").lower()
    if state != "open":
        return None, f"state={state}"
    if pr.get("merged_at"):
        return None, "merged"
    if pr.get("draft"):
        return None, "draft"
    if WIP_TITLE.search(pr.get("title") or ""):
        return None, "WIP in title"
    if pr.get("mergeable") is not True:
        return None, f"mergeable={pr.get('mergeable')}/{pr.get('mergeable_state')}"

    return {"pr": pr, "entry": base_entry(pr)}, ""


def prepare_candidate(
    repo: str, number: int, me: str, ignore_re: "re.Pattern[str]", candidate: dict | None,
    *, include_reviews: bool = True, include_checks: bool = True,
) -> tuple[dict | None, str]:
    """PR validation plus optional review and check reads.

    Screens can defer the review/check reads until after their cheaper gates
    reject the candidate, avoiding calls that would never be used.
    """
    data, reason = validate_candidate(repo, number, candidate)
    if not data:
        return None, reason
    if include_reviews:
        reviews = fetch_reviews(repo, number)
        data["reviews"] = reviews
        data["mine"] = mine_reviews(reviews, me)
    if include_checks:
        data["checks"] = collect_checks(repo, data["entry"]["head_sha"], ignore_re)
    return data, ""


def run_screen_cli(
    *, phase: str, description: str, screen_fn, render_fn,
    candidate_kinds: tuple[str, ...] = CANDIDATE_KINDS,
) -> None:
    """Run one screening script: parse flags, screen candidates, print result."""
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--format", choices=("json", "text"), default="json")
    parser.add_argument(
        "--ignore-check",
        default=DEFAULT_IGNORE_CHECK,
        help="regex of check names/contexts that are not CI gates (default: %(default)s)",
    )
    parser.add_argument(
        "--jobs", type=int, default=DEFAULT_JOBS, help="concurrent PR reads (default: %(default)s)"
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="print per-PR skip reasons to stderr (never include these in user-facing output)",
    )
    args = parser.parse_args()

    if args.jobs < 1:
        die("--jobs must be >= 1")

    repo = resolve_repo()
    me = resolve_user()
    ignore_re = re.compile(args.ignore_check)

    records = candidate_records(repo, me, candidate_kinds)
    numbers = sorted(records)
    results: dict[int, tuple[dict | None, str]] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
        futures = {
            pool.submit(
                screen_fn, repo, number, me, ignore_re, records[number]
            ): number
            for number in numbers
        }
        for future in concurrent.futures.as_completed(futures):
            results[futures[future]] = future.result()

    prs = []
    deferred = []
    for number in numbers:
        entry, reason = results.get(number, (None, "no result"))
        if args.debug and reason:
            print(f"#{number} skipped: {reason}", file=sys.stderr)
        if entry:
            if entry.get("deferred"):
                deferred.append(entry)
            else:
                prs.append(entry)

    result = {
        "repo": repo,
        "user": me,
        "phase": phase,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "candidates": len(numbers),
        "prs": prs,
        "deferred": deferred,
    }

    if args.format == "text":
        sys.stdout.write(render_fn(result))
    else:
        print(json.dumps(result, indent=2, ensure_ascii=False))
