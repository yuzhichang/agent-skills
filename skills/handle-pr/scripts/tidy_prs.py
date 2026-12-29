#!/usr/bin/env python3
"""Tidy open pull requests in a GitHub repository.

Closes conflicted PRs whose author has had no comment or commit for 7 days,
closes PRs continuously in CHANGES_REQUESTED for 7 days when the author has
neither commented nor committed since the latest CHANGES_REQUESTED review,
reports PRs whose current head has failing checks and no author activity since
the CI failure for 3 days as candidates for agent review (the agent decides
whether the failure is related to the PR and closes when the author has not
fixed it), and runs GitHub's "Update with rebase" on remaining
open PRs whose latest commit is at least 14 days old.

The default mode is a dry-run; pass --apply to perform writes. `--repo
OWNER/NAME` selects the repository and otherwise resolves it from the current
`gh` repository context. Mutating calls are serial and rate-limited.

PR activity details (reviews, comments, commits and timelines) are cached in
`$XDG_CACHE_HOME/handle-pr/tidy_prs_cache.json` (default:
`~/.cache/handle-pr/tidy_prs_cache.json`) and reused while the PR's `updatedAt`
and head SHA are unchanged.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))
from screen_ci_failed import fetch_failed_prs  # noqa: E402
from screen_common import DEFAULT_IGNORE_CHECK  # noqa: E402

REPO = ""
OWNER = ""
NAME = ""

CONFLICT_REASON = (
    "Please resolve the conflicts promptly. "
    "Please reopen the PR if you believe the relevant work is necessary."
)
CHANGES_REASON = (
    "Please address the maintainer's comments promptly. "
    "Please reopen the PR if you believe the relevant work is necessary."
)

NOW = dt.datetime.now(dt.timezone.utc)
CUTOFF_14D = NOW - dt.timedelta(days=14)
CUTOFF_7D = NOW - dt.timedelta(days=7)
CUTOFF_3D = NOW - dt.timedelta(days=3)

TRANSIENT_MARKERS = (
    "HTTP 502",
    "HTTP 503",
    "HTTP 504",
    "HTTP 429",
    "TLS handshake timeout",
    "i/o timeout",
    "connection reset",
    "EOF",
    "Bad Gateway",
    "Server Error",
)


def log(msg: str) -> None:
    print(msg, flush=True)


def set_repo(repo: str) -> None:
    global REPO, OWNER, NAME
    pieces = repo.strip().split("/")
    if len(pieces) != 2 or not all(pieces):
        raise ValueError(f"invalid repository {repo!r}; expected OWNER/NAME")
    OWNER, NAME = pieces
    REPO = f"{OWNER}/{NAME}"


def parse_time(value: str) -> dt.datetime:
    return dt.datetime.fromisoformat(value.replace("Z", "+00:00"))


def run_gh(args: list[str], *, retries: int = 5, retry: bool = True) -> str:
    """Run gh, retrying transient network/API failures."""
    last = None
    for attempt in range(1, retries + 1):
        proc = subprocess.run(["gh", *args], capture_output=True, text=True)
        if proc.returncode == 0:
            return proc.stdout
        last = proc
        err = (proc.stderr or proc.stdout or "").strip()
        if not retry or attempt == retries:
            break
        if not any(marker in err for marker in TRANSIENT_MARKERS):
            break
        log(f"  retry {attempt}/{retries}: {err.splitlines()[0][:160]}")
        time.sleep(min(10, 2 * attempt))
    assert last is not None
    err = (last.stderr or last.stdout or "").strip()
    raise RuntimeError(f"gh {' '.join(args[:4])} failed: {err[:500]}")


def gh_json(args: list[str]) -> object:
    return json.loads(run_gh(args))


def graphql(query: str, **variables: object) -> dict:
    args = ["api", "graphql", "-f", f"query={query}"]
    for key, value in variables.items():
        args += ["-F", f"{key}={value}"]
    data = json.loads(run_gh(args))
    if data.get("errors"):
        raise RuntimeError(f"GraphQL error: {data['errors']}")
    return data["data"]


def fetch_open_prs() -> list[dict]:
    query = """
    query($cursor: String) {
      repository(owner: "%s", name: "%s") {
        pullRequests(states: OPEN, first: 50, after: $cursor,
                     orderBy: {field: CREATED_AT, direction: DESC}) {
          totalCount
          pageInfo { hasNextPage endCursor }
          nodes {
            number title url createdAt updatedAt isDraft
            author { login }
            baseRefName headRefName headRefOid
            maintainerCanModify mergeable mergeStateStatus reviewDecision
            commits(last: 1) { nodes { commit { committedDate oid } } }
          }
        }
      }
    }
    """ % (OWNER, NAME)
    cursor = None
    nodes: list[dict] = []
    total = None
    while True:
        variables = {"cursor": cursor} if cursor else {}
        repo = graphql(query, **variables)["repository"]
        prs = repo["pullRequests"]
        total = prs["totalCount"]
        nodes.extend(prs["nodes"])
        log(f"fetched {len(nodes)}/{total} open PRs")
        if not prs["pageInfo"]["hasNextPage"]:
            break
        cursor = prs["pageInfo"]["endCursor"]
    if total != len(nodes):
        log(
            f"warning: open PR total changed during pagination "
            f"({total} reported, {len(nodes)} fetched); continuing"
        )
    return nodes


def resolve_mergeability(prs: list[dict]) -> None:
    """Fill in lazy/unknown GraphQL mergeable values."""
    counts: dict[str, int] = {}
    for pr in prs:
        counts[str(pr.get("mergeable"))] = counts.get(str(pr.get("mergeable")), 0) + 1
    log(f"mergeable counts: {counts}")
    for attempt in range(1, 4):
        unknown = [p["number"] for p in prs if p.get("mergeable") not in ("MERGEABLE", "CONFLICTING")]
        if not unknown:
            return
        log(f"resolving mergeability for {len(unknown)} PRs (attempt {attempt})")
        for start in range(0, len(unknown), 20):
            batch = unknown[start : start + 20]
            aliases = " ".join(
                f"p{n}: pullRequest(number: {n}) {{ number mergeable mergeStateStatus }}"
                for n in batch
            )
            repo = graphql(
                '{ repository(owner: "%s", name: "%s") { %s } }'
                % (OWNER, NAME, aliases)
            )["repository"]
            by_number = {p["number"]: p for p in prs}
            for n in batch:
                node = repo[f"p{n}"]
                by_number[n]["mergeable"] = node["mergeable"]
                by_number[n]["mergeStateStatus"] = node["mergeStateStatus"]
        time.sleep(2 * attempt)
    remaining = [p["number"] for p in prs if p.get("mergeable") not in ("MERGEABLE", "CONFLICTING")]
    if remaining:
        log(f"warning: mergeability still unknown for {remaining}")


def last_commit_time(pr: dict) -> dt.datetime:
    commits = (pr.get("commits") or {}).get("nodes") or []
    if not commits:
        return parse_time(pr["createdAt"])
    return parse_time(commits[-1]["commit"]["committedDate"])


def rest_paginated(path: str, per_page: int = 100) -> list[dict]:
    page = 1
    out: list[dict] = []
    while True:
        sep = "&" if "?" in path else "?"
        chunk = gh_json(
            ["api", f"{path}{sep}per_page={per_page}&page={page}"]
        )
        if not isinstance(chunk, list):
            raise RuntimeError(f"expected list from {path}, got {type(chunk)}")
        out.extend(chunk)
        if len(chunk) < per_page:
            break
        page += 1
    return out


def fetch_pr_activity_details(
    pr_numbers: list[int],
    pr_meta: dict[int, dict] | None = None,
    cached_details: dict[str, dict] | None = None,
) -> dict[int, dict]:
    """Fetch reviews, dismissals, comments, commits and review comments.

    Entries in `cached_details` whose `updatedAt` and `headRefOid` match the
    current PR metadata are reused without an API call.
    """
    details: dict[int, dict] = {}
    pending: list[int] = []
    reused = 0
    for n in pr_numbers:
        meta = (pr_meta or {}).get(n) or {}
        cached = (cached_details or {}).get(str(n))
        if (
            isinstance(cached, dict)
            and cached.get("updatedAt") == meta.get("updatedAt")
            and cached.get("headRefOid") == meta.get("headRefOid")
            and isinstance(cached.get("detail"), dict)
        ):
            details[n] = cached["detail"]
            reused += 1
        else:
            pending.append(n)
    if pr_numbers:
        log(f"PR activity cache: reusing {reused}, fetching {len(pending)}")
    pr_numbers = pending
    if not pr_numbers:
        return details
    fields = """
      number
      reviews(last: 100) {
        totalCount
        nodes { author { login } state submittedAt }
      }
      timelineItems(last: 100, itemTypes: [REVIEW_DISMISSED_EVENT]) {
        nodes {
          ... on ReviewDismissedEvent { createdAt review { author { login } } }
        }
      }
      comments(last: 100) {
        totalCount
        nodes { author { login } createdAt }
      }
      commits(last: 100) {
        totalCount
        nodes {
          commit {
            oid authoredDate committedDate
            author { name user { login } }
            committer { name user { login } }
          }
        }
      }
      reviewThreads(first: 100) {
        totalCount
        nodes {
          comments(first: 50) {
            totalCount
            nodes { author { login } createdAt }
          }
        }
      }
    """
    batch_size = 10
    for start in range(0, len(pr_numbers), batch_size):
        batch = pr_numbers[start : start + batch_size]
        aliases = "\n".join(
            f"p{n}: pullRequest(number: {n}) {{ {fields} }}" for n in batch
        )
        query = (
            '{ repository(owner: "%s", name: "%s") { %s } }'
            % (OWNER, NAME, aliases)
        )
        repo = graphql(query)["repository"]
        for n in batch:
            detail = repo[f"p{n}"]
            # Fetch rest pages only when the GraphQL batch truncated a list.
            reviews = detail["reviews"]
            if reviews["totalCount"] > len(reviews["nodes"]):
                raw_reviews = rest_paginated(
                    f"repos/{REPO}/pulls/{n}/reviews"
                )
                detail["reviews"] = {
                    "totalCount": len(raw_reviews),
                    "nodes": [
                        {
                            "author": r.get("user") or {},
                            "state": r.get("state"),
                            "submittedAt": r.get("submitted_at"),
                        }
                        for r in raw_reviews
                    ],
                }
            comments = detail["comments"]
            if comments["totalCount"] > len(comments["nodes"]):
                raw_comments = rest_paginated(
                    f"repos/{REPO}/issues/{n}/comments"
                )
                detail["comments"] = {
                    "totalCount": len(raw_comments),
                    "nodes": [
                        {
                            "author": c.get("user") or {},
                            "createdAt": c.get("created_at"),
                        }
                        for c in raw_comments
                    ],
                }
            commits_conn = detail["commits"]
            if commits_conn["totalCount"] > len(commits_conn["nodes"]):
                raw_commits = rest_paginated(
                    f"repos/{REPO}/pulls/{n}/commits"
                )
                detail["commits"] = {
                    "totalCount": len(raw_commits),
                    "nodes": [
                        {
                            "commit": {
                                "oid": c.get("sha"),
                                "authoredDate": ((c.get("commit") or {}).get("author") or {}).get("date"),
                                "committedDate": ((c.get("commit") or {}).get("committer") or {}).get("date"),
                                "author": {
                                    "name": ((c.get("commit") or {}).get("author") or {}).get("name"),
                                    "user": {"login": (c.get("author") or {}).get("login")},
                                },
                                "committer": {
                                    "name": ((c.get("commit") or {}).get("committer") or {}).get("name"),
                                    "user": {"login": (c.get("committer") or {}).get("login")},
                                },
                            }
                        }
                        for c in raw_commits
                    ],
                }
            threads = detail["reviewThreads"]
            truncated_threads = threads["totalCount"] > len(threads["nodes"]) or any(
                (t["comments"].get("totalCount") or 0)
                > len(t["comments"]["nodes"])
                for t in threads["nodes"]
            )
            if truncated_threads:
                raw_rc = rest_paginated(f"repos/{REPO}/pulls/{n}/comments")
                detail["inlineComments"] = [
                    {
                        "author": c.get("user") or {},
                        "createdAt": c.get("created_at"),
                    }
                    for c in raw_rc
                ]
            else:
                detail["inlineComments"] = [
                    c
                    for t in threads["nodes"]
                    for c in t["comments"]["nodes"]
                ]
            details[n] = detail
        log(
            f"fetched review details {min(start + batch_size, len(pr_numbers))}"
            f"/{len(pr_numbers)}"
        )
    return details


def changes_requested_since(detail: dict) -> dt.datetime | None:
    """Return when the latest CHANGES_REQUESTED review in the current state was submitted.

    A new CHANGES_REQUESTED review restarts the 7-day clock even while the PR
    remains in CHANGES_REQUESTED, so author activity after an earlier review
    does not mask a later review that the author has not answered.
    """
    events: list[tuple[dt.datetime, int, str, str]] = []
    for review in detail["reviews"]["nodes"]:
        state = review.get("state")
        user = ((review.get("author") or {}).get("login")) or ""
        if not user or not review.get("submittedAt"):
            continue
        if state in ("CHANGES_REQUESTED", "APPROVED"):
            events.append((parse_time(review["submittedAt"]), 1, user, state))
        # DISMISSED reviews are handled via dismissal timeline events.
    for item in detail["timelineItems"]["nodes"]:
        created = item.get("createdAt")
        review = item.get("review") or {}
        user = ((review.get("author") or {}).get("login")) or ""
        if created and user:
            events.append((parse_time(created), 0, user, "DISMISSED"))
    events.sort(key=lambda e: (e[0], e[1]))
    requested_at: dict[str, dt.datetime] = {}
    for ts, _order, user, state in events:
        if state == "CHANGES_REQUESTED":
            requested_at[user] = ts
        else:
            requested_at.pop(user, None)
    return max(requested_at.values()) if requested_at else None


def _matches_author(identity: dict | None, author: str) -> bool:
    if not identity:
        return False
    login = ((identity.get("user") or {}).get("login")) or ""
    name = identity.get("name") or ""
    author_folded = author.casefold()
    return login.casefold() == author_folded or (
        not login and name.casefold() == author_folded
    )


def author_activity_since(
    pr: dict, detail: dict, since: dt.datetime
) -> bool:
    """Whether the PR author committed or commented after `since`.

    Commits count by `authoredDate` only: a server-side "Update with rebase"
    keeps the original author and authoredDate but rewrites committer and
    committedDate to the account that ran it, so committedDate must not count
    as author activity.
    """
    author = ((pr.get("author") or {}).get("login")) or ""
    if not author:
        return False
    for node in detail["commits"]["nodes"]:
        commit = node["commit"]
        if _matches_author(commit.get("author"), author) and commit.get(
            "authoredDate"
        ):
            if parse_time(commit["authoredDate"]) > since:
                return True
    for comment in detail["comments"]["nodes"]:
        login = ((comment.get("author") or {}).get("login")) or ""
        if login == author and comment.get("createdAt"):
            if parse_time(comment["createdAt"]) > since:
                return True
    for comment in detail["inlineComments"]:
        login = ((comment.get("author") or {}).get("login")) or ""
        if login == author and comment.get("createdAt"):
            if parse_time(comment["createdAt"]) > since:
                return True
    for review in detail["reviews"]["nodes"]:
        login = ((review.get("author") or {}).get("login")) or ""
        if login == author and review.get("submittedAt"):
            if parse_time(review["submittedAt"]) > since:
                return True
    return False


def close_pr(number: int, reason: str, apply: bool) -> bool:
    log(f"close #{number}: {reason}")
    if not apply:
        return True
    try:
        out = run_gh(
            [
                "pr",
                "close",
                str(number),
                "--repo",
                REPO,
                "--comment",
                reason,
            ],
            retry=False,
        )
        log(f"  closed #{number}: {out.strip().splitlines()[-1] if out.strip() else 'ok'}")
        time.sleep(2)
        return True
    except Exception as exc:  # noqa: BLE001
        log(f"  FAILED to close #{number}: {exc}")
        return False


def update_with_rebase(number: int, apply: bool) -> str:
    log(f"update-with-rebase #{number}")
    if not apply:
        return "dry-run"
    args = [
        "api",
        "-X",
        "PUT",
        f"repos/{REPO}/pulls/{number}/update-branch",
        "-f",
        "update_method=rebase",
    ]
    for attempt in range(1, 4):
        proc = subprocess.run(["gh", *args], capture_output=True, text=True)
        if proc.returncode == 0:
            return "ok"
        err = (proc.stderr or proc.stdout or "").strip()
        if "RebaseConflictError" in err:
            return f"conflict: {err.splitlines()[-1][:160]}"
        if "HTTP 403" in err:
            return f"forbidden: {err.splitlines()[-1][:160]}"
        if "base changed" in err.lower() or any(
            marker in err for marker in TRANSIENT_MARKERS
        ):
            if attempt < 3:
                log(f"  retry update #{number} ({attempt}/3): {err.splitlines()[-1][:160]}")
                time.sleep(2 * attempt)
                continue
        return f"failed: {err.splitlines()[-1][:200] if err else 'unknown error'}"
    return "failed"


CACHE_VERSION = 1


def cache_file_path() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or os.path.join(
        os.path.expanduser("~"), ".cache"
    )
    return Path(base) / "handle-pr" / "tidy_prs_cache.json"


def load_detail_cache(path: Path, repo_key: str) -> dict[str, dict]:
    try:
        with path.open(encoding="utf-8") as handle:
            data = json.load(handle)
    except FileNotFoundError:
        return {}
    except (OSError, json.JSONDecodeError) as exc:
        log(f"warning: ignoring unreadable cache file {path}: {exc}")
        return {}
    if not isinstance(data, dict) or data.get("version") != CACHE_VERSION:
        return {}
    repos = data.get("repos")
    repo_cache = repos.get(repo_key) if isinstance(repos, dict) else None
    prs = repo_cache.get("prs") if isinstance(repo_cache, dict) else None
    if not isinstance(prs, dict):
        return {}
    return {str(k): v for k, v in prs.items() if isinstance(v, dict)}


def save_detail_cache(path: Path, repo_key: str, entries: dict[str, dict]) -> None:
    try:
        with path.open(encoding="utf-8") as handle:
            data = json.load(handle)
    except (FileNotFoundError, OSError, json.JSONDecodeError):
        data = {}
    if not isinstance(data, dict) or data.get("version") != CACHE_VERSION:
        data = {}
    repos = data.get("repos")
    if not isinstance(repos, dict):
        repos = {}
    repo_cache = repos.get(repo_key)
    if not isinstance(repo_cache, dict):
        repo_cache = {}
    repo_cache["prs"] = entries
    repos[repo_key] = repo_cache
    data = {"version": CACHE_VERSION, "repos": repos}
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.tmp.{os.getpid()}")
    tmp.write_text(json.dumps(data, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repo",
        help="GitHub repository OWNER/NAME (default: current gh repository)",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="perform closes and update-with-rebase operations (default: dry-run)",
    )
    args = parser.parse_args()
    repo = args.repo
    if not repo:
        repo = run_gh(
            ["repo", "view", "--json", "nameWithOwner", "--jq", ".nameWithOwner"]
        ).strip()
    set_repo(repo)
    apply = args.apply
    repo_key = REPO.lower()
    log(f"repo={REPO} mode={'APPLY' if apply else 'DRY-RUN'} now={NOW.isoformat()}")
    prs = fetch_open_prs()
    resolve_mergeability(prs)
    log(f"open PRs: {len(prs)}")
    pr_by_number = {p["number"]: p for p in prs}

    _, failing_entries, _ = fetch_failed_prs(REPO, re.compile(DEFAULT_IGNORE_CHECK))
    failing_by_number = {entry["number"]: entry for entry in failing_entries}
    log(f"CI-failing PRs: {len(failing_by_number)}")

    # --- Rule 1: conflicted PRs with no author activity for >= 2 weeks -----
    # GitHub only exposes current mergeability, not when the conflict began.
    # The PR author's last comment or commit older than 7 days is used as the
    # activity lower bound, ignoring maintainer edits such as close/reopen.
    cr_prs = [p for p in prs if p["reviewDecision"] == "CHANGES_REQUESTED"]
    conflict_prs = [p for p in prs if p["mergeable"] == "CONFLICTING"]
    detail_numbers = sorted(
        {p["number"] for p in cr_prs}
        | {p["number"] for p in conflict_prs}
        | set(failing_by_number)
    )
    cache_path = cache_file_path()
    cached_details = load_detail_cache(cache_path, repo_key)
    pr_meta = {
        n: {
            "updatedAt": pr_by_number.get(n, {}).get("updatedAt"),
            "headRefOid": pr_by_number.get(n, {}).get("headRefOid"),
        }
        for n in detail_numbers
    }
    details = (
        fetch_pr_activity_details(detail_numbers, pr_meta, cached_details)
        if detail_numbers
        else {}
    )
    if detail_numbers:
        cache_entries = {}
        for n in detail_numbers:
            detail = details.get(n)
            if not isinstance(detail, dict):
                continue
            cache_entries[str(n)] = {
                "updatedAt": pr_meta[n]["updatedAt"],
                "headRefOid": pr_meta[n]["headRefOid"],
                "detail": detail,
            }
        save_detail_cache(cache_path, repo_key, cache_entries)
    conflicted = [
        p
        for p in conflict_prs
        if not author_activity_since(p, details[p["number"]], CUTOFF_7D)
    ]
    log(f"\n[rule 1] conflicted PRs with author inactive >=7d: {len(conflicted)}")
    for pr in conflicted:
        log(
            f"  #{pr['number']} author={((pr.get('author') or {}).get('login'))} "
            f"{pr['title']}"
        )

    # --- Rule 2: CHANGES_REQUESTED >= 7d with no author activity since the latest CR ---
    stale_changes = []
    for pr in cr_prs:
        detail = details[pr["number"]]
        start = changes_requested_since(detail)
        if start is None:
            log(
                f"  warning: #{pr['number']} has CHANGES_REQUESTED decision "
                "but no simulated start"
            )
            continue
        if start > CUTOFF_7D:
            continue
        if author_activity_since(pr, detail, start):
            continue
        stale_changes.append((pr, start))
    log(f"\n[rule 2] unchanged CHANGES_REQUESTED >=7d: {len(stale_changes)}")
    for pr, start in stale_changes:
        log(
            f"  #{pr['number']} since={start.isoformat()} "
            f"author={((pr.get('author') or {}).get('login'))} {pr['title']}"
        )

    # --- Rule 3 candidates: failing CI + inactive author since the failure
    # These are reported for agent judgement, not closed by the script: the
    # agent checks whether the failure is related to the PR and whether the
    # author has failed to fix it in time. The clock starts at the CI failure
    # time (latest completed failing check); PRs closed by rules 1-2 are
    # excluded so the same PR is not both closed and reported as a candidate.
    scheduled_close = {p["number"] for p in conflicted} | {
        pr["number"] for pr, _ in stale_changes
    }
    ci_failed_candidates = []
    for number, entry in sorted(failing_by_number.items()):
        if number in scheduled_close:
            continue
        pr = pr_by_number.get(number)
        if pr is None:
            continue
        failure_times = [
            parse_time(check["completed_at"])
            for check in entry.get("failed_checks", [])
            if check.get("completed_at")
        ]
        if not failure_times:
            log(f"  warning: #{number} has failing CI but no completion time")
            continue
        start = max(failure_times)
        if start > CUTOFF_3D:
            continue
        detail = details[number]
        if author_activity_since(pr, detail, start):
            continue
        ci_failed_candidates.append((pr, entry, start))
    log(
        f"\n[rule 3 candidates] failing CI with author inactive since the failure "
        f">=3d (agent review, not auto-closed): {len(ci_failed_candidates)}"
    )
    for pr, entry, start in ci_failed_candidates:
        failed = ",".join(check.get("name", "") for check in entry.get("failed_checks", []))
        log(
            f"  #{pr['number']} since={start.isoformat()} failed={failed} "
            f"author={((pr.get('author') or {}).get('login'))} {pr['title']}"
        )

    # --- Apply closes, deduplicating overlaps in rule priority order ------
    closed_numbers: set[int] = set()
    log("\n[apply closes]")
    for pr in conflicted:
        n = pr["number"]
        if n in closed_numbers:
            continue
        if close_pr(n, CONFLICT_REASON, apply):
            closed_numbers.add(n)
    for pr, _start in stale_changes:
        n = pr["number"]
        if n in closed_numbers:
            continue
        if close_pr(n, CHANGES_REASON, apply):
            closed_numbers.add(n)

    # --- Rule 4: update-with-rebase for all still-open PRs with old commit -
    rebase_candidates = [
        p
        for p in prs
        if p["number"] not in closed_numbers
        and last_commit_time(p) <= CUTOFF_14D
    ]
    log(
        f"\n[rule 4] open PRs whose last commit is >=14d old: "
        f"{len(rebase_candidates)}"
    )
    results: dict[str, list[int]] = {}
    for pr in rebase_candidates:
        status = update_with_rebase(pr["number"], apply)
        results.setdefault(status.split(":", 1)[0], []).append(pr["number"])
        if status != "ok" and status != "dry-run":
            log(f"  #{pr['number']}: {status}")
        if apply:
            time.sleep(1)
    log("\n[rule 4 summary]")
    for status, numbers in sorted(results.items()):
        log(f"  {status}: {len(numbers)}")

    summary = {
        "repo": REPO,
        "mode": "apply" if apply else "dry-run",
        "open_prs": len(prs),
        "conflict_prs": [p["number"] for p in conflicted],
        "changes_requested_prs": [p["number"] for p, _ in stale_changes],
        "ci_failed_candidates": [p["number"] for p, _entry, _start in ci_failed_candidates],
        "rebase_candidates": [p["number"] for p in rebase_candidates],
        "rebase_results": results,
        "closed": sorted(closed_numbers),
    }
    log("\nRESULT_JSON=" + json.dumps(summary, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
