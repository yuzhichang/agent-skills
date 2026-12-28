#!/usr/bin/env python3
"""Select currently CI-failing open PRs for the handle-pr loop.

Enumerates every open PR and reads the head commit's latest check runs through
GraphQL in pages. A PR is emitted when at least one current check failed:

  - For each (app, check name) only the newest check run counts; older attempts
    and superseded failures are ignored, matching the Phase 1/2 gates.
  - Legacy commit status contexts are counted the same way.
  - Checks whose name matches --ignore-check (CodeRabbit by default) are ignored.
  - A PR with any pending or in-progress check is skipped even when another
    check has already failed.
  - Checks are paginated: a PR whose check contexts exceed one page is read
    to completion, and one whose contexts cannot be read completely is listed
    under `inconclusive` instead of using partial results.

For every failed check the script records its job URL, workflow run id and job
id, then reads the workflow run's `run_attempt` and marks `retried` when the run
has already been attempted more than once. The script only selects; deciding
whether a failure is unrelated to the PR changes, rerunning failed jobs and
commenting stay with the caller.

The repository comes from the current working directory (its `upstream` remote,
else `origin`) and the account from the authenticated `gh` session. Run it from
inside the clone. Only `gh` (authenticated) and the Python standard library are
needed.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import re
import sys
import time

from screen_common import (
    DEFAULT_IGNORE_CHECK,
    DEFAULT_JOBS,
    OK_CONCLUSIONS,
    OK_STATUS_STATES,
    PENDING_STATUS_STATES,
    api,
    die,
    gh,
    resolve_repo,
    resolve_user,
)

PAGE_SIZE = 50
CONTEXTS_PER_PR = 100

QUERY_TEMPLATE = """
query($cursor: String) {
  repository(owner: "@@OWNER@@", name: "@@NAME@@") {
    pullRequests(states: OPEN, first: @@PAGE@@, after: $cursor,
                 orderBy: {field: CREATED_AT, direction: DESC}) {
      totalCount
      pageInfo { hasNextPage endCursor }
      nodes {
        number title url isDraft updatedAt
        author { login }
        headRefOid baseRefOid baseRefName
        statusCheckRollup {
          contexts(first: @@CONTEXTS@@) {
            totalCount
            pageInfo { hasNextPage endCursor }
            nodes {
              __typename
              ... on CheckRun {
                name conclusion detailsUrl completedAt startedAt status
                databaseId
                checkSuite { app { slug } }
              }
              ... on StatusContext { context state targetUrl updatedAt }
            }
          }
        }
      }
    }
  }
}
"""

CONTEXTS_QUERY_TEMPLATE = """
query($owner: String!, $name: String!, $number: Int!, $cursor: String) {
  repository(owner: $owner, name: $name) {
    pullRequest(number: $number) {
      statusCheckRollup {
        contexts(first: @@CONTEXTS@@, after: $cursor) {
          totalCount
          pageInfo { hasNextPage endCursor }
          nodes {
            __typename
            ... on CheckRun {
              name conclusion detailsUrl completedAt startedAt status
              databaseId
              checkSuite { app { slug } }
            }
            ... on StatusContext { context state targetUrl updatedAt }
          }
        }
      }
    }
  }
}
"""

RUN_REF = re.compile(r"/actions/runs/(\d+)/job/(\d+)")


def build_query(repo: str) -> str:
    owner, name = repo.split("/", 1)
    return (
        QUERY_TEMPLATE.replace("@@OWNER@@", owner)
        .replace("@@NAME@@", name)
        .replace("@@PAGE@@", str(PAGE_SIZE))
        .replace("@@CONTEXTS@@", str(CONTEXTS_PER_PR))
    )


def graphql(repo: str, cursor: str | None) -> dict:
    args = ["api", "graphql", "-f", f"query={build_query(repo)}"]
    if cursor:
        args += ["-F", f"cursor={cursor}"]
    data = json.loads(gh(args))
    if data.get("errors"):
        die(f"GraphQL error: {data['errors']}")
    return data["data"]["repository"]["pullRequests"]


def graphql_contexts(repo: str, number: int, cursor: str | None) -> dict:
    owner, name = repo.split("/", 1)
    query = CONTEXTS_QUERY_TEMPLATE.replace("@@CONTEXTS@@", str(CONTEXTS_PER_PR))
    args = [
        "api", "graphql",
        "-f", f"query={query}",
        "-F", f"owner={owner}",
        "-F", f"name={name}",
        "-F", f"number={number}",
    ]
    if cursor:
        args += ["-F", f"cursor={cursor}"]
    data = json.loads(gh(args))
    if data.get("errors"):
        raise ValueError(f"GraphQL error: {data['errors']}")
    rollup = (((data.get("data") or {}).get("repository") or {}).get("pullRequest") or {}).get(
        "statusCheckRollup"
    ) or {}
    return rollup.get("contexts") or {}


def complete_contexts(repo: str, pr: dict) -> tuple[list[dict] | None, str]:
    """Return all check-context nodes for a PR, or None when incomplete."""
    rollup = pr.get("statusCheckRollup") or {}
    contexts = rollup.get("contexts") or {}
    nodes = list(contexts.get("nodes") or [])
    total = contexts.get("totalCount")
    if not isinstance(total, int) or len(nodes) >= total:
        return nodes, ""
    page = contexts.get("pageInfo") or {}
    cursor = page.get("endCursor")
    seen_cursors = set()
    while len(nodes) < total:
        if not page.get("hasNextPage") or not cursor or cursor in seen_cursors:
            return None, "contexts truncated without a next page"
        seen_cursors.add(cursor)
        try:
            contexts = graphql_contexts(repo, pr.get("number"), cursor)
        except (SystemExit, ValueError, KeyError, TypeError) as exc:
            return None, f"context page read failed: {exc}"
        nodes.extend(contexts.get("nodes") or [])
        page = contexts.get("pageInfo") or {}
        cursor = page.get("endCursor")
        latest_total = contexts.get("totalCount")
        if isinstance(latest_total, int):
            total = latest_total
    return nodes, ""


def _check_record(node: dict) -> dict | None:
    kind = node.get("__typename")
    if kind == "CheckRun":
        name = node.get("name") or ""
        app = ((node.get("checkSuite") or {}).get("app") or {}).get("slug") or ""
        started = node.get("startedAt") or ""
        completed = node.get("completedAt") or ""
        status = (node.get("status") or "").lower()
        conclusion = (node.get("conclusion") or "").lower()
        if status != "completed":
            verdict = "pending"
        elif conclusion in OK_CONCLUSIONS:
            verdict = "passed"
        else:
            verdict = "failed"
        return {
            "key": (app, name),
            "name": name,
            "order": (started, completed, node.get("databaseId") or 0),
            "verdict": verdict,
            "conclusion": conclusion or status,
            "url": node.get("detailsUrl") or "",
            "completed_at": completed or started,
        }
    if kind == "StatusContext":
        name = node.get("context") or ""
        state = (node.get("state") or "").lower()
        if state in OK_STATUS_STATES:
            verdict = "passed"
        elif state in PENDING_STATUS_STATES:
            verdict = "pending"
        else:
            verdict = "failed"
        updated = node.get("updatedAt") or ""
        return {
            "key": ("status-context", name),
            "name": name,
            "order": (updated, "", 0),
            "verdict": verdict,
            "conclusion": state,
            "url": node.get("targetUrl") or "",
            "completed_at": updated,
        }
    return None


def summarize_checks(rollup: dict | None, ignore_re: "re.Pattern[str]") -> tuple[dict, list[dict]]:
    """Return (counts, failed_checks) for one PR's statusCheckRollup."""
    contexts = (rollup or {}).get("contexts") or {}
    nodes = contexts.get("nodes") or []
    latest: dict[tuple, dict] = {}
    for node in nodes:
        record = _check_record(node)
        if not record:
            continue
        name = record["name"]
        if not name or ignore_re.search(name):
            continue
        previous = latest.get(record["key"])
        if previous is None or record["order"] >= previous["order"]:
            latest[record["key"]] = record

    failed: list[dict] = []
    passed = pending = 0
    for record in latest.values():
        if record["verdict"] == "passed":
            passed += 1
        elif record["verdict"] == "pending":
            pending += 1
        else:
            failed.append(record)
    failed.sort(key=lambda r: (r["name"], r["url"]))
    counts = {
        "total": passed + len(failed) + pending,
        "passed": passed,
        "failed": len(failed),
        "pending": pending,
    }
    return counts, failed


def summarize_pr(pr: dict, ignore_re: "re.Pattern[str]") -> tuple[dict | None, str]:
    """Return (entry, skip_reason) for one open PR from GraphQL."""
    counts, failed = summarize_checks(pr.get("statusCheckRollup"), ignore_re)
    if counts["pending"]:
        return None, "pending check"
    if not failed:
        return None, "no failing check"
    failed_checks = []
    for item in failed:
        match = RUN_REF.search(item["url"] or "")
        run_id = int(match.group(1)) if match else None
        job_id = int(match.group(2)) if match else None
        failed_checks.append(
            {
                "name": item["name"],
                "conclusion": item["conclusion"],
                "url": item["url"],
                "kind": "check-run" if run_id is not None else "status-context",
                "run_id": run_id,
                "job_id": job_id,
                "completed_at": item.get("completed_at") or "",
                "run_attempt": None,
                "retried": None,
            }
        )
    return {
        "number": pr.get("number"),
        "title": pr.get("title") or "",
        "url": pr.get("url") or "",
        "author": ((pr.get("author") or {}).get("login")) or "",
        "head_sha": pr.get("headRefOid") or "",
        "base_ref": pr.get("baseRefName") or "",
        "base_sha": pr.get("baseRefOid") or "",
        "draft": bool(pr.get("isDraft")),
        "updated_at": pr.get("updatedAt") or "",
        "checks": counts,
        "failed_checks": failed_checks,
    }, ""


def fetch_failed_prs(
    repo: str, ignore_re: "re.Pattern[str]"
) -> tuple[int, list[dict], list[dict]]:
    cursor = None
    total = 0
    seen = 0
    entries: list[dict] = []
    inconclusive: list[dict] = []
    while True:
        page = graphql(repo, cursor)
        total = page.get("totalCount") or 0
        nodes = page.get("nodes") or []
        seen += len(nodes)
        for pr in nodes:
            full_nodes, reason = complete_contexts(repo, pr)
            if full_nodes is None:
                inconclusive.append({
                    "number": pr.get("number"),
                    "title": pr.get("title") or "",
                    "url": pr.get("url") or "",
                    "reason": reason,
                })
                continue
            complete_pr = {
                **pr,
                "statusCheckRollup": {
                    **(pr.get("statusCheckRollup") or {}),
                    "contexts": {
                        **((pr.get("statusCheckRollup") or {}).get("contexts") or {}),
                        "nodes": full_nodes,
                    },
                },
            }
            entry, _reason = summarize_pr(complete_pr, ignore_re)
            if entry:
                entries.append(entry)
        info = page.get("pageInfo") or {}
        if not info.get("hasNextPage"):
            break
        cursor = info.get("endCursor")
    entries.sort(key=lambda item: item["number"])
    inconclusive.sort(key=lambda item: item["number"])
    return total, entries, inconclusive


def enrich_run_attempts(repo: str, prs: list[dict], jobs: int) -> None:
    run_ids = sorted(
        {
            fc["run_id"]
            for pr in prs
            for fc in pr["failed_checks"]
            if fc.get("run_id") is not None
        }
    )
    if not run_ids:
        return

    def fetch(run_id: int) -> tuple[int, int | None]:
        try:
            run = api(f"repos/{repo}/actions/runs/{run_id}")
        except SystemExit:
            return run_id, None
        return run_id, run.get("run_attempt") if isinstance(run, dict) else None

    attempts: dict[int, int | None] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as pool:
        for run_id, attempt in pool.map(fetch, run_ids):
            attempts[run_id] = attempt
    for pr in prs:
        for fc in pr["failed_checks"]:
            run_id = fc.get("run_id")
            attempt = attempts.get(run_id) if run_id is not None else None
            fc["run_attempt"] = attempt
            fc["retried"] = (attempt > 1) if attempt is not None else None


def render_text(result: dict) -> str:
    entries = result.get("prs") or []
    lines = [
        f"repo {result['repo']}  user {result['user']}  CI-failing open PRs  {result['generated_at']}",
        f"open PRs: {result['open_prs']}  CI failing: {len(entries)}",
    ]
    for item in entries:
        checks = item["checks"]
        check_line = (
            f"checks {checks['passed']} ok / {checks['failed']} failed"
            f" / {checks['pending']} pending"
        )
        lines.append(f"  #{item['number']}  {item['title']}  [{item['author']}]")
        lines.append(f"    {item['url']}")
        lines.append(f"    head {item['head_sha'][:9]}  {check_line}")
        for fc in item["failed_checks"]:
            if fc.get("run_attempt") is not None:
                attempt = f"  attempt {fc['run_attempt']}"
            else:
                attempt = "  attempt unknown"
            lines.append(
                f"    - {fc['name']} ({fc['conclusion']})"
                f"{attempt}  {fc['url']}"
            )
    for item in result.get("inconclusive") or []:
        lines.append(
            f"  #{item['number']}  {item['title']}  [inconclusive: {item['reason']}]"
        )
    return "\n".join(lines).rstrip() + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--format", choices=("json", "text"), default="json")
    parser.add_argument(
        "--ignore-check",
        default=DEFAULT_IGNORE_CHECK,
        help="regex of check names/contexts that are not CI gates (default: %(default)s)",
    )
    parser.add_argument(
        "--jobs", type=int, default=DEFAULT_JOBS, help="concurrent run reads (default: %(default)s)"
    )
    args = parser.parse_args()
    if args.jobs < 1:
        die("--jobs must be >= 1")

    repo = resolve_repo()
    user = resolve_user()
    ignore_re = re.compile(args.ignore_check)
    total, prs, inconclusive = fetch_failed_prs(repo, ignore_re)
    enrich_run_attempts(repo, prs, args.jobs)
    result = {
        "repo": repo,
        "user": user,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "open_prs": total,
        "prs": prs,
        "inconclusive": inconclusive,
    }
    if args.format == "text":
        sys.stdout.write(render_text(result))
    else:
        print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
