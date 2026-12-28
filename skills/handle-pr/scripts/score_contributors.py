#!/usr/bin/env python3
"""Score RAGFlow CE PR contributors from PRs created in the last month.

The score is intentionally rule-based and deterministic:

  +1  a merged PR
  -1  a PR whose author did not promptly respond to a maintainer request to
      resolve conflicts or fix CI (including a PR closed for an unresolved
      conflict/CI failure, an unanswered request older than --response-days,
      or an open conflicting PR with no author activity for --conflict-days)
  -1  a duplicate PR for an issue that already had a smaller-numbered PR
      linked to the same issue (closing keyword / closingIssuesReferences)
  -1  each PR opened on a UTC day when the author opened more than
      --burst-threshold PRs

Only PRs created in [now - --days, now] are scored. Every PR is penalized at
most once per rule. `gh` (authenticated) and the Python standard library are
required. The cache has two parts: PR information and the contributor -> score
mapping (plus the detailed result used to render the table). Only completed
(closed or merged) PRs are stored in the PR cache. The score cache is valid for
one week; recomputation reuses cached completed PRs and fetches open or newly
created PRs. Pass --refresh to recompute the score cache early.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

DEFAULT_REPO = "infiniflow/ragflow"
DEFAULT_DAYS = 30
DEFAULT_RESPONSE_DAYS = 7
DEFAULT_CONFLICT_DAYS = 14
DEFAULT_BURST_THRESHOLD = 5
DEFAULT_CACHE_TTL = 7 * 24 * 3600
DEFAULT_JOBS = 6
DEFAULT_BATCH_SIZE = 20

SEARCH_FIELDS = """
number title url createdAt closedAt mergedAt state merged isDraft mergeable
mergeStateStatus reviewDecision author{login} authorAssociation
labels(first:20){nodes{name}} baseRefName headRefName body
closingIssuesReferences(first:20){nodes{number repository{nameWithOwner}}}
""".strip()

DETAIL_FIELDS = """
number title url state merged mergedAt closedAt createdAt updatedAt isDraft
mergeable mergeStateStatus reviewDecision author{login} baseRefName headRefName
body
labels(first:20){nodes{name}}
closingIssuesReferences(first:20){nodes{number repository{nameWithOwner}}}
comments(first:100){totalCount nodes{author{login} authorAssociation createdAt body}}
reviews(first:100){totalCount nodes{author{login} authorAssociation state submittedAt body}}
commits(last:100){totalCount nodes{commit{committedDate authoredDate author{name user{login}}}}}
""".strip()

CLOSING_ISSUE_RE = re.compile(
    r"(?i)\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s*:?\s*#(\d+)"
)

CONFLICT_REQUEST_RE = re.compile(
    r"(?i)(?:"
    r"(?:please|pls|would\s+you|could\s+you|can\s+you)[^.\n]{0,40}?"
    r"(?:resolve|fix|rebase|reconcile)[^.\n]{0,25}?conflicts?"
    r"|(?:please|pls)\s+(?:resolve|fix)\s+(?:the\s+|all\s+)?conflicts?\b"
    r"|(?:resolve|fix)\s+(?:the\s+|all\s+)?conflicts?\s+(?:promptly|please)\b"
    r")"
)

CI_REQUEST_RE = re.compile(
    r"(?i)(?:"
    r"(?:please|pls|would\s+you|could\s+you|can\s+you)[^.\n]{0,45}?"
    r"(?:fix|resolve)[^.\n]{0,25}?\b(?:ci|checks?|build|tests?|workflows?|gofmt|lint)\b"
    r"|\b(?:please|pls)[^.\n]{0,30}?\bgofmt\b"
    r"|\bfix\s+(?:the\s+)?ci(?:\s+error)?\b"
    r"|\bci\s+error\b"
    r"|\bfailing\s+(?:ci|checks?)\b"
    r")"
)

CLOSE_CONFLICT_RE = re.compile(r"(?i)resolve\s+the\s+conflicts\s+promptly")
CLOSE_CI_RE = re.compile(
    r"(?i)failing\s+ci\s+checks|failing\s+checks\s+on\s+its\s+current\s+head"
)
DUPLICATE_DECLARED_RE = re.compile(
    r"(?i)duplicat\w*\s+(?:with|of)\s*"
    r"(?:https?://github\.com/[^/\s]+/[^/\s]+/pull/|#)(\d+)"
)


def die(message: str) -> "NoReturn":
    print(f"score_contributors: {message}", file=sys.stderr)
    raise SystemExit(2)


def parse_time(value: str | None) -> dt.datetime | None:
    if not value:
        return None
    try:
        return dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def iso_z(value: dt.datetime) -> str:
    return value.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def run_gh(args: list[str], timeout: int = 180, retries: int = 4) -> str:
    transient = re.compile(r"HTTP 5\d\d|stream error|timed out|timeout|EOF")
    last = ""
    for attempt in range(retries):
        try:
            proc = subprocess.run(
                ["gh", *args], capture_output=True, text=True, timeout=timeout
            )
        except FileNotFoundError:
            die("gh CLI not found on PATH")
        except subprocess.TimeoutExpired:
            last = "timed out"
        else:
            if proc.returncode == 0:
                return proc.stdout
            last = (proc.stderr or proc.stdout).strip()
            if not transient.search(last):
                break
        if attempt + 1 < retries:
            time.sleep(attempt + 1)
    raise RuntimeError(f"gh {' '.join(args[:3])} failed: {last[:300]}")


def default_cache_path(repo: str) -> Path:
    root = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    return root / "handle-pr" / f"contributor_scores_{repo.replace('/', '_')}.json"


def closes_issue(body: str | None, issue: int) -> bool:
    return bool(
        re.search(
            rf"(?i)\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s*:?\s*#{issue}\b",
            body or "",
        )
    )


def linked_issues(pr: dict, repo: str) -> set[int]:
    issues: set[int] = set()
    for node in ((pr.get("closingIssuesReferences") or {}).get("nodes") or []):
        node_repo = ((node.get("repository") or {}).get("nameWithOwner") or "")
        number = node.get("number")
        if isinstance(number, int) and node_repo == repo:
            issues.add(number)
    for match in CLOSING_ISSUE_RE.finditer(pr.get("body") or ""):
        issues.add(int(match.group(1)))
    return issues


def search_window(repo: str, start: dt.date, end: dt.date) -> list[dict]:
    query = f"repo:{repo} is:pr created:{start.isoformat()}..{end.isoformat()}"
    prs: dict[int, dict] = {}
    cursor = None
    while True:
        after = f', after: "{cursor}"' if cursor else ""
        gql = (
            "query { search(query: "
            + json.dumps(query)
            + ", type: ISSUE, first: 100"
            + after
            + ") { issueCount pageInfo { hasNextPage endCursor } nodes { ... on PullRequest { "
            + SEARCH_FIELDS
            + " } } } }"
        )
        out = run_gh(["api", "graphql", "-f", f"query={gql}"])
        data = json.loads(out).get("data", {}).get("search") or {}
        for node in data.get("nodes") or []:
            if node and isinstance(node.get("number"), int):
                prs[node["number"]] = node
        page_info = data.get("pageInfo") or {}
        if not page_info.get("hasNextPage") or not page_info.get("endCursor"):
            break
        cursor = page_info["endCursor"]
    # GitHub search is capped at 1000 results per query. If a window hit the
    # cap, split it until every result is visible.
    if len(prs) >= 1000 and (end - start).days > 0:
        mid = start + dt.timedelta(days=(end - start).days // 2)
        left = search_window(repo, start, mid)
        right = search_window(repo, mid + dt.timedelta(days=1), end)
        for item in left + right:
            prs[item["number"]] = item
    return list(prs.values())


def search_prs(repo: str, cutoff: dt.datetime, until: dt.datetime) -> dict[int, dict]:
    start = cutoff.date()
    end = until.date()
    found: dict[int, dict] = {}
    cursor = start
    while cursor <= end:
        window_end = min(cursor + dt.timedelta(days=5), end)
        for item in search_window(repo, cursor, window_end):
            created = parse_time(item.get("createdAt"))
            if created and cutoff <= created <= until:
                found[item["number"]] = item
        cursor = window_end + dt.timedelta(days=1)
    return found


def fetch_detail_batch(repo: str, numbers: list[int]) -> dict[str, dict]:
    parts = [
        f"p{n}: pullRequest(number:{n}){{ {DETAIL_FIELDS} }}" for n in numbers
    ]
    gql = (
        f'query {{ repository(owner: "{repo.split("/")[0]}", name: "{repo.split("/")[1]}") {{ '
        + " ".join(parts)
        + " } }"
    )
    out = run_gh(["api", "graphql", "-f", f"query={gql}"], timeout=240)
    data = json.loads(out).get("data", {}).get("repository") or {}
    return {str(n): data[f"p{n}"] for n in numbers if data.get(f"p{n}")}


def fetch_details(repo: str, numbers: list[int], jobs: int, batch_size: int) -> dict[str, dict]:
    if not numbers:
        return {}
    batches = [numbers[i : i + batch_size] for i in range(0, len(numbers), batch_size)]
    result: dict[str, dict] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
        futures = [pool.submit(fetch_detail_batch, repo, batch) for batch in batches]
        for future in concurrent.futures.as_completed(futures):
            result.update(future.result())
    return result


def fetch_write_maintainers(repo: str) -> list[str]:
    try:
        proc = subprocess.run(
            [
                "gh",
                "api",
                f"repos/{repo}/collaborators?affiliation=all&per_page=100",
                "--paginate",
                "--slurp",
            ],
            capture_output=True,
            text=True,
            timeout=120,
        )
        if proc.returncode != 0:
            return []
        pages = json.loads(proc.stdout or "[]")
        maintainers = set()
        for page in pages:
            for user in page or []:
                permissions = user.get("permissions") or {}
                if (
                    permissions.get("admin")
                    or permissions.get("maintain")
                    or permissions.get("push")
                ):
                    login = user.get("login")
                    if login:
                        maintainers.add(login)
        return sorted(maintainers)
    except Exception:
        return []


def fetch_issue_timeline(repo: str, issue: int) -> tuple[int, list[dict]]:
    path = f"repos/{repo}/issues/{issue}/timeline?per_page=100"
    try:
        proc = subprocess.run(
            ["gh", "api", path, "--paginate", "--slurp"],
            capture_output=True,
            text=True,
            timeout=120,
        )
        if proc.returncode != 0:
            return issue, []
        pages = json.loads(proc.stdout or "[]")
    except Exception:
        return issue, []
    refs: dict[int, dict] = {}
    for page in pages:
        for event in page or []:
            if event.get("event") != "cross-referenced":
                continue
            source = (event.get("source") or {}).get("issue") or {}
            if not source.get("pull_request") or not isinstance(source.get("number"), int):
                continue
            number = source["number"]
            refs[number] = {
                "number": number,
                "createdAt": source.get("created_at") or "",
                "state": source.get("state") or "",
                "merged": bool((source.get("pull_request") or {}).get("merged_at")),
                "title": source.get("title") or "",
                "closes_issue": closes_issue(source.get("body"), issue),
            }
    return issue, list(refs.values())


def fetch_issue_refs(repo: str, issues: list[int], jobs: int) -> dict[str, list[dict]]:
    if not issues:
        return {}
    result: dict[str, list[dict]] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
        futures = [pool.submit(fetch_issue_timeline, repo, issue) for issue in issues]
        for future in concurrent.futures.as_completed(futures):
            issue, refs = future.result()
            result[str(issue)] = refs
    return result


def read_cache_file(cache_path: Path) -> dict | None:
    if not cache_path.exists():
        return None
    try:
        data = json.loads(cache_path.read_text())
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def write_cache_file(cache_path: Path, cache: dict) -> None:
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = cache_path.with_suffix(cache_path.suffix + ".tmp")
    tmp.write_text(json.dumps(cache, ensure_ascii=False))
    tmp.replace(cache_path)


def is_completed_pr(pr: dict) -> bool:
    """Closed or merged PRs are immutable enough to cache; open PRs are not."""
    if pr.get("merged") or pr.get("mergedAt"):
        return True
    return (pr.get("state") or "").upper() in {"CLOSED", "MERGED"}


def cached_completed_prs(cache: dict | None) -> dict[str, dict]:
    """Return only completed PRs from the `prs` cache part."""
    if not isinstance(cache, dict):
        return {}
    raw = cache.get("prs")
    if not isinstance(raw, dict):
        return {}
    return {
        str(key): value
        for key, value in raw.items()
        if isinstance(value, dict) and is_completed_pr(value)
    }


def filter_prs_window(
    prs: dict[str, dict], cutoff: dt.datetime, until: dt.datetime
) -> dict[str, dict]:
    result: dict[str, dict] = {}
    minimum = dt.datetime.min.replace(tzinfo=dt.timezone.utc)
    for key, pr in prs.items():
        created = parse_time(pr.get("createdAt")) or minimum
        if cutoff <= created <= until:
            result[str(key)] = pr
    return result


def scores_cache_usable(
    cache: dict | None, args, cutoff: dt.datetime, until: dt.datetime
) -> bool:
    if not cache or cache.get("repo") != args.repo:
        return False
    if not isinstance(cache.get("scores"), dict):
        return False
    if not isinstance(cache.get("contributors"), list):
        return False
    if cache.get("days") != args.days:
        return False
    rules = cache.get("rules") or {}
    if (
        rules.get("response_days") != args.response_days
        or rules.get("conflict_days") != args.conflict_days
        or rules.get("burst_threshold") != args.burst_threshold
    ):
        return False
    fetched = parse_time(cache.get("fetched_at"))
    window_start = parse_time(cache.get("window_start"))
    if fetched is None or window_start is None:
        return False
    return (
        (until - fetched).total_seconds() <= args.cache_ttl
        and window_start <= cutoff + dt.timedelta(seconds=1)
    )


def finish_result(
    result: dict,
    repo: str,
    cutoff: dt.datetime,
    until: dt.datetime,
    pr_count: int,
) -> dict:
    result["repo"] = repo
    result["window_start"] = iso_z(cutoff)
    result["window_end"] = iso_z(until)
    result["pr_count"] = pr_count
    result["contributor_count"] = len(result["contributors"])
    return result


def cached_result(cache: dict, args) -> dict:
    contributors = cache["contributors"]
    return {
        "repo": args.repo,
        "window_start": cache.get("window_start"),
        "window_end": cache.get("window_end"),
        "generated_at": cache.get("fetched_at"),
        "rules": cache.get("rules") or {},
        "scores": cache.get("scores") or {},
        "contributors": contributors,
        "pr_count": sum(int(item.get("prs") or 0) for item in contributors),
        "contributor_count": len(contributors),
    }


def recompute_with_cached_prs(
    args,
    cache_path: Path,
    existing: dict | None,
    cutoff: dt.datetime,
    until: dt.datetime,
) -> dict:
    """Recompute scores, reusing cached completed PRs and fetching open/new PRs."""
    repo = args.repo
    if existing and existing.get("repo") != repo:
        existing = None
    completed_pool = cached_completed_prs(existing)

    # Open PRs are never cached, and a PR that was open in the previous run may
    # now be closed/merged, so the full current window listing is refreshed.
    # Completed PR details reused from the cache are not fetched again.
    basic = search_prs(repo, cutoff, until)
    missing_numbers = sorted(
        number for number in basic if str(number) not in completed_pool
    )
    reused_in_window = len(filter_prs_window(completed_pool, cutoff, until))
    print(
        f"score_contributors: reusing {reused_in_window} cached completed PRs; "
        f"fetching {len(missing_numbers)} open/new PRs...",
        file=sys.stderr,
    )
    pool = dict(completed_pool)
    if missing_numbers:
        pool.update(fetch_details(repo, missing_numbers, args.jobs, args.batch_size))
    window_prs = filter_prs_window(pool, cutoff, until)

    cached_issue_refs = (existing or {}).get("issue_refs")
    if not isinstance(cached_issue_refs, dict):
        cached_issue_refs = {}
    linked: set[int] = set()
    for pr in window_prs.values():
        linked.update(linked_issues(pr, repo))
    issue_refs: dict[str, list[dict]] = {}
    for issue in sorted(linked):
        if str(issue) in cached_issue_refs:
            issue_refs[str(issue)] = cached_issue_refs[str(issue)]
    missing_issues = sorted(issue for issue in linked if str(issue) not in issue_refs)
    if missing_issues:
        print(
            f"score_contributors: fetching timelines for {len(missing_issues)} new linked issues...",
            file=sys.stderr,
        )
        issue_refs.update(fetch_issue_refs(repo, missing_issues, args.jobs))

    maintainers = (existing or {}).get("maintainers")
    if not isinstance(maintainers, list) or not maintainers:
        maintainers = fetch_write_maintainers(repo)

    result = finish_result(
        compute_scores(
            window_prs,
            issue_refs,
            maintainers,
            until,
            args.response_days,
            args.conflict_days,
            args.burst_threshold,
            repo=repo,
        ),
        repo,
        cutoff,
        until,
        len(window_prs),
    )
    completed_prs = {
        key: pr for key, pr in window_prs.items() if is_completed_pr(pr)
    }
    cache = {
        "repo": repo,
        "fetched_at": iso_z(until),
        "window_start": iso_z(cutoff),
        "window_end": iso_z(until),
        "days": args.days,
        "rules": result["rules"],
        "maintainers": maintainers,
        "issue_refs": issue_refs,
        "prs": completed_prs,
        "scores": result["scores"],
        "contributors": result["contributors"],
    }
    write_cache_file(cache_path, cache)
    return result


def load_or_refresh(args, cutoff: dt.datetime, until: dt.datetime) -> dict:
    cache_path = Path(args.cache).expanduser() if args.cache else default_cache_path(args.repo)
    cache = read_cache_file(cache_path)
    if cache and not args.refresh and scores_cache_usable(cache, args, cutoff, until):
        return cached_result(cache, args)
    return recompute_with_cached_prs(args, cache_path, cache, cutoff, until)


def is_maintainer(login: str | None, write_set: set[str]) -> bool:
    """A maintainer is a collaborator with write access, as returned by the
    collaborators permissions API. GitHub `authorAssociation` (for example
    MEMBER) reflects organization membership, not repository write access."""
    return bool(login) and login in write_set


def event_time(value: str | None) -> dt.datetime | None:
    return parse_time(value)


def unresponsive_evidence(
    pr: dict,
    author: str,
    write_set: set[str],
    now: dt.datetime,
    response_days: int,
    conflict_days: int,
) -> list[dict]:
    """Reasons the author failed to promptly address a CI/conflict request."""
    events: list[dict] = []
    for comment in ((pr.get("comments") or {}).get("nodes") or []):
        events.append(
            {
                "kind": "comment",
                "actor": (comment.get("author") or {}).get("login") or "",
                "association": comment.get("authorAssociation") or "",
                "at": comment.get("createdAt") or "",
                "body": " ".join((comment.get("body") or "").split()),
            }
        )
    for review in ((pr.get("reviews") or {}).get("nodes") or []):
        events.append(
            {
                "kind": "review",
                "actor": (review.get("author") or {}).get("login") or "",
                "association": review.get("authorAssociation") or "",
                "at": review.get("submittedAt") or "",
                "body": " ".join((review.get("body") or "").split()),
            }
        )

    author_times: list[dt.datetime] = []
    for event in events:
        when = event_time(event["at"])
        if event["actor"] == author and when is not None:
            author_times.append(when)
    for node in ((pr.get("commits") or {}).get("nodes") or []):
        commit = node.get("commit") or {}
        user = ((commit.get("author") or {}).get("user") or {}).get("login")
        if user and user != author:
            continue
        when = event_time(commit.get("committedDate") or commit.get("authoredDate"))
        if when is not None:
            author_times.append(when)
    author_times = sorted(set(author_times))

    evidence: list[dict] = []
    seen: set[tuple] = set()
    for event in events:
        actor = event["actor"]
        if not actor or actor == author or not event["at"]:
            continue
        if not is_maintainer(actor, write_set):
            continue
        body = event["body"]
        when = event_time(event["at"])
        if when is None:
            continue
        is_closure_conflict = bool(CLOSE_CONFLICT_RE.search(body))
        is_closure_ci = bool(CLOSE_CI_RE.search(body))
        if is_closure_conflict or is_closure_ci:
            key = ("closure", event["at"], event["kind"])
            if key not in seen:
                seen.add(key)
                evidence.append(
                    {
                        "type": "closed_for_unresolved_" + ("ci" if is_closure_ci else "conflict"),
                        "by": actor,
                        "at": event["at"],
                        "note": body[:240],
                    }
                )
            continue
        is_conflict_req = bool(CONFLICT_REQUEST_RE.search(body))
        is_ci_req = bool(CI_REQUEST_RE.search(body))
        if not (is_conflict_req or is_ci_req):
            continue
        after = [at for at in author_times if at > when]
        delay_days = (after[0] - when).total_seconds() / 86400 if after else None
        if delay_days is not None and delay_days <= response_days:
            continue
        age_days = (now - when).total_seconds() / 86400
        if delay_days is None and age_days <= response_days:
            # Still inside the response window; not late yet.
            continue
        key = ("request", event["at"], event["kind"])
        if key in seen:
            continue
        seen.add(key)
        evidence.append(
            {
                "type": "late_ci_or_conflict_response",
                "kind": "ci" if is_ci_req and not is_conflict_req else "conflict",
                "by": actor,
                "at": event["at"],
                "response_days": None if delay_days is None else round(delay_days, 2),
                "note": body[:240],
            }
        )

    if (
        not evidence
        and (pr.get("state") or "").upper() == "OPEN"
        and (pr.get("mergeable") or "").upper() == "CONFLICTING"
    ):
        last_action = author_times[-1] if author_times else event_time(pr.get("createdAt"))
        if last_action is not None:
            inactive_days = (now - last_action).total_seconds() / 86400
            if inactive_days > conflict_days:
                evidence.append(
                    {
                        "type": "unresolved_conflict",
                        "inactive_days": round(inactive_days, 1),
                    }
                )
    return evidence


def duplicate_evidence(
    pr: dict,
    issue_refs: dict[str, list[dict]],
    author: str,
    write_set: set[str],
    repo: str,
) -> list[dict]:
    number = pr.get("number")
    evidence: list[dict] = []
    current = event_time(pr.get("createdAt"))
    for issue in sorted(linked_issues(pr, repo)):
        for ref in issue_refs.get(str(issue), []):
            other = ref.get("number")
            if not isinstance(other, int) or other >= number:
                continue
            if not ref.get("closes_issue"):
                continue
            other_created = event_time(ref.get("createdAt"))
            if current and other_created and other_created > current:
                continue
            evidence.append(
                {
                    "type": "duplicate_issue_pr",
                    "issue": issue,
                    "smaller_pr": other,
                    "smaller_pr_state": ref.get("state") or "",
                    "smaller_pr_merged": bool(ref.get("merged")),
                }
            )
    # Maintainer-declared duplicate of a smaller PR is direct evidence too.
    for node in ((pr.get("comments") or {}).get("nodes") or []):
        actor = (node.get("author") or {}).get("login") or ""
        association = node.get("authorAssociation") or ""
        if actor == author or not is_maintainer(actor, write_set):
            continue
        body = " ".join((node.get("body") or "").split())
        match = DUPLICATE_DECLARED_RE.search(body)
        if match:
            referenced = int(match.group(1))
            if referenced < number:
                evidence.append(
                    {
                        "type": "duplicate_declared",
                        "smaller_pr": referenced,
                    }
                )
    # Deduplicate identical entries while preserving order.
    unique: list[dict] = []
    seen: set[tuple] = set()
    for item in evidence:
        key = (
            item["type"],
            item.get("issue"),
            item.get("smaller_pr"),
        )
        if key not in seen:
            seen.add(key)
            unique.append(item)
    return unique


def compute_scores(
    details: dict[str, dict],
    issue_refs: dict[str, list[dict]],
    maintainers: list[str],
    now: dt.datetime,
    response_days: int,
    conflict_days: int,
    burst_threshold: int,
    repo: str = DEFAULT_REPO,
) -> dict:
    write_set = set(maintainers)
    prs = [pr for pr in details.values() if isinstance(pr, dict) and pr.get("number")]
    prs.sort(key=lambda pr: pr["number"])

    by_author_day: dict[tuple[str, str], list[int]] = {}
    for pr in prs:
        author = ((pr.get("author") or {}).get("login")) or "ghost"
        day = (pr.get("createdAt") or "")[:10]
        if day:
            by_author_day.setdefault((author, day), []).append(pr["number"])

    burst_lookup: dict[int, tuple[str, int]] = {}
    for (author, day), numbers in by_author_day.items():
        if len(numbers) > burst_threshold:
            for number in numbers:
                burst_lookup[number] = (day, len(numbers))

    contributors: dict[str, dict] = {}
    for pr in prs:
        number = pr["number"]
        author = ((pr.get("author") or {}).get("login")) or "ghost"
        entry = contributors.setdefault(
            author,
            {
                "author": author,
                "score": 0,
                "prs": 0,
                "merged": 0,
                "deductions": {
                    "unresponsive": 0,
                    "duplicate": 0,
                    "burst": 0,
                },
                "maintainer": author in write_set,
                "pr_details": [],
            },
        )
        entry["prs"] += 1
        reasons: list[dict] = []
        score = 0
        merged = bool(pr.get("merged") or pr.get("mergedAt"))
        if merged:
            entry["merged"] += 1
            score += 1
        if number in burst_lookup:
            day, count = burst_lookup[number]
            entry["deductions"]["burst"] += 1
            score -= 1
            reasons.append(
                {"type": "burst", "day": day, "count": count}
            )
        duplicates = duplicate_evidence(pr, issue_refs, author, write_set, repo)
        if duplicates:
            entry["deductions"]["duplicate"] += 1
            score -= 1
            reasons.append({"type": "duplicate", "evidence": duplicates})
        unresponsive = unresponsive_evidence(
            pr, author, write_set, now, response_days, conflict_days
        )
        if unresponsive:
            entry["deductions"]["unresponsive"] += 1
            score -= 1
            reasons.append({"type": "unresponsive", "evidence": unresponsive})
        entry["score"] += score
        if reasons:
            entry["pr_details"].append(
                {
                    "number": number,
                    "title": pr.get("title") or "",
                    "url": pr.get("url") or "",
                    "state": pr.get("state") or "",
                    "merged": merged,
                    "score": score,
                    "reasons": reasons,
                }
            )
    ordered = sorted(
        contributors.values(),
        key=lambda item: (item["score"], -item["prs"], item["author"].lower()),
    )
    return {
        "repo": None,
        "window_start": None,
        "window_end": None,
        "generated_at": iso_z(now),
        "rules": {
            "merged": 1,
            "unresponsive": -1,
            "duplicate": -1,
            "burst": -1,
            "response_days": response_days,
            "conflict_days": conflict_days,
            "burst_threshold": burst_threshold,
        },
        "scores": {item["author"]: item["score"] for item in ordered},
        "contributors": ordered,
    }


def render_table(result: dict) -> str:
    contributors = result.get("contributors") or []
    rules = result.get("rules") or {}
    lines = [
        f"repo {result.get('repo')}  window {result.get('window_start')} .. {result.get('window_end')}",
        "rules: +1 merged; "
        f"-1 unresponsive CI/conflict (response>{rules.get('response_days')}d, "
        f"conflict>{rules.get('conflict_days')}d); "
        "-1 duplicate issue PR; "
        f"-1 burst >{rules.get('burst_threshold')} PRs/UTC-day",
        "",
    ]
    header = (
        f"{'Contributor':28} {'Score':>6} {'PRs':>4} {'Merged':>6} "
        f"{'Unresp':>6} {'Dup':>4} {'Burst':>5} {'Maint':>5}"
    )
    lines.append(header)
    lines.append("-" * len(header))
    for item in contributors:
        deductions = item.get("deductions") or {}
        lines.append(
            f"{item['author']:28} {item['score']:>6} {item['prs']:>4} "
            f"{item['merged']:>6} {deductions.get('unresponsive', 0):>6} "
            f"{deductions.get('duplicate', 0):>4} {deductions.get('burst', 0):>5} "
            f"{'yes' if item.get('maintainer') else 'no':>5}"
        )
    return "\n".join(lines).rstrip() + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo", default=DEFAULT_REPO, help="owner/name")
    parser.add_argument("--days", type=int, default=DEFAULT_DAYS)
    parser.add_argument("--response-days", type=int, default=DEFAULT_RESPONSE_DAYS)
    parser.add_argument("--conflict-days", type=int, default=DEFAULT_CONFLICT_DAYS)
    parser.add_argument("--burst-threshold", type=int, default=DEFAULT_BURST_THRESHOLD)
    parser.add_argument(
        "--cache",
        default=None,
        help="cache file (default: ~/.cache/handle-pr/contributor_scores_<owner>_<repo>.json)",
    )
    parser.add_argument(
        "--cache-ttl",
        type=int,
        default=DEFAULT_CACHE_TTL,
        help="cache validity in seconds (default: 1 week)",
    )
    parser.add_argument(
        "--refresh",
        action="store_true",
        help="recompute scores, reusing cached PR information",
    )
    parser.add_argument("--jobs", type=int, default=DEFAULT_JOBS)
    parser.add_argument("--batch-size", type=int, default=DEFAULT_BATCH_SIZE)
    parser.add_argument("--format", choices=("table", "json"), default="table")
    parser.add_argument(
        "--now",
        default=None,
        help="UTC timestamp used as now (default: current time; mainly for testing)",
    )
    args = parser.parse_args()

    if args.days < 1:
        die("--days must be >= 1")
    if args.response_days < 0 or args.conflict_days < 0 or args.burst_threshold < 0:
        die("thresholds must be >= 0")
    if args.jobs < 1 or args.batch_size < 1:
        die("--jobs and --batch-size must be >= 1")

    now = parse_time(args.now) if args.now else dt.datetime.now(dt.timezone.utc)
    if now is None:
        die("--now must be an ISO timestamp")
    if now.tzinfo is None:
        now = now.replace(tzinfo=dt.timezone.utc)
    cutoff = now - dt.timedelta(days=args.days)

    result = load_or_refresh(args, cutoff, now)

    if args.format == "json":
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        sys.stdout.write(render_table(result))


if __name__ == "__main__":
    main()
