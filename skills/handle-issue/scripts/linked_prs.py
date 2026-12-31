#!/usr/bin/env python3
"""Resolve every PR linked to each issue, from both GitHub reference sources.

    python3 scripts/linked_prs.py --issues 1234,5678 [--repo OWNER/REPO]
        [--format json|text] [--workers 6]
    python3 scripts/linked_prs.py --issues-file numbers.txt ...

Two sources are combined per issue:

  * `closedByPullRequestsReferences` (PRs that claim to close the issue);
  * issue timeline `CROSS_REFERENCED_EVENT` items whose source is a PullRequest
    (PR bodies using `Refs #N` or plain mentions never appear in the first).

A non-zero exit code or an `errors` entry means the link state of those issues
is unknown. Never treat a failed lookup as "no linked PR".
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from issue_common import resolve_repo, run_command

ISSUE_QUERY = """query($owner: String!, $name: String!, $number: Int!, $timelineAfter: String, $closedAfter: String) {
  repository(owner: $owner, name: $name) {
    issue(number: $number) {
      number
      state
      closedByPullRequestsReferences(first: 20, after: $closedAfter) {
        pageInfo { hasNextPage endCursor }
        nodes {
          number
          state
          merged
          mergedAt
          title
          url
          body
          author { login }
          headRefName
          baseRefName
          repository { nameWithOwner }
        }
      }
      timelineItems(itemTypes: [CROSS_REFERENCED_EVENT], first: 100, after: $timelineAfter) {
        pageInfo { hasNextPage endCursor }
        nodes {
          __typename
          ... on CrossReferencedEvent {
            createdAt
            actor { login }
            source {
              __typename
              ... on PullRequest {
                number
                state
                merged
                mergedAt
                title
                url
                body
                author { login }
                headRefName
                baseRefName
                repository { nameWithOwner }
              }
            }
          }
        }
      }
    }
  }
}"""


def closes_issue_re(issue_number: int) -> re.Pattern[str]:
    return re.compile(
        rf"(?i)\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s*:?\s*"
        rf"(?:[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)?#{issue_number}\b"
    )


def normalize_pr(node: dict[str, Any], repo: str) -> dict[str, Any]:
    pr_repo = ((node.get("repository") or {}).get("nameWithOwner") or "")
    author = (node.get("author") or {}).get("login") or ""
    state = (node.get("state") or "").lower()
    return {
        "number": node.get("number"),
        "state": state,
        "merged": bool(node.get("merged")) or state == "merged",
        "merged_at": node.get("mergedAt"),
        "title": node.get("title") or "",
        "url": node.get("url") or "",
        "body": node.get("body") or "",
        "author": author,
        "head_ref": node.get("headRefName") or "",
        "base_ref": node.get("baseRefName") or "",
        "repository": pr_repo,
        "same_repo": pr_repo == repo,
    }


def parse_issue_link(
    issue_number: int,
    closed_nodes: list[dict[str, Any]],
    timeline_nodes: list[dict[str, Any]],
    repo: str,
) -> dict[str, Any]:
    """Merge both reference sources into one deduplicated PR list."""
    merged_prs: dict[int, dict[str, Any]] = {}
    cross_events: list[dict[str, Any]] = []

    for node in closed_nodes:
        if not isinstance(node, dict) or node.get("number") is None:
            continue
        number = int(node["number"])
        pr = normalize_pr(node, repo)
        existing = merged_prs.get(number)
        if existing is None:
            pr["sources"] = ["closed_by"]
            pr["cross_ref_events"] = []
            merged_prs[number] = pr
        elif "closed_by" not in existing["sources"]:
            existing["sources"].append("closed_by")

    for node in timeline_nodes:
        if not isinstance(node, dict):
            continue
        source = node.get("source") or {}
        if source.get("__typename") != "PullRequest" or source.get("number") is None:
            continue
        number = int(source["number"])
        event = {
            "created_at": node.get("createdAt"),
            "actor": (node.get("actor") or {}).get("login") or "",
        }
        cross_events.append({"pr": number, **event})
        pr = normalize_pr(source, repo)
        if number not in merged_prs:
            pr["sources"] = ["cross_referenced"]
            pr["cross_ref_events"] = [event]
            merged_prs[number] = pr
        else:
            existing = merged_prs[number]
            if "cross_referenced" not in existing["sources"]:
                existing["sources"].append("cross_referenced")
            existing["cross_ref_events"].append(event)
            # Prefer a populated body/author if the other source omitted it.
            if not existing.get("body") and pr.get("body"):
                existing["body"] = pr["body"]
            if not existing.get("author") and pr.get("author"):
                existing["author"] = pr["author"]

    prs = [merged_prs[number] for number in sorted(merged_prs)]
    closing = closes_issue_re(issue_number)
    for pr in prs:
        text = f"{pr.get('title') or ''}\n{pr.get('body') or ''}"
        pr["closes_issue"] = bool(closing.search(text))
    return {
        "issue": issue_number,
        "prs": prs,
        "cross_ref_events": cross_events,
        "has_linked_pr": bool(prs),
        "has_same_repo_pr": any(pr.get("same_repo") for pr in prs),
        "error": None,
    }


def fetch_issue_links(repo: str, issue_number: int) -> dict[str, Any]:
    owner, name = repo.split("/", 1)
    closed_nodes: list[dict[str, Any]] = []
    timeline_nodes: list[dict[str, Any]] = []
    state: dict[str, Any] = {}
    closed_after: str | None = None
    timeline_after: str | None = None
    closed_done = False
    timeline_done = False
    first = True

    while first or not closed_done or not timeline_done:
        cmd = [
            "gh", "api", "graphql",
            "-f", f"query={ISSUE_QUERY}",
            "-f", f"owner={owner}",
            "-f", f"name={name}",
            "-F", f"number={issue_number}",
        ]
        if timeline_after:
            cmd += ["-f", f"timelineAfter={timeline_after}"]
        if closed_after:
            cmd += ["-f", f"closedAfter={closed_after}"]
        result = run_command(cmd)
        try:
            payload = json.loads(result.stdout or "{}")
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"cannot parse gh graphql output: {exc}") from exc
        if payload.get("errors"):
            messages = "; ".join(str(err.get("message", err)) for err in payload["errors"])
            raise RuntimeError(f"GitHub GraphQL errors: {messages}")
        issue = ((payload.get("data") or {}).get("repository") or {}).get("issue")
        if not issue:
            raise RuntimeError(f"issue #{issue_number} not found in {repo}")
        state = {"state": (issue.get("state") or "").lower()}

        if not closed_done:
            connection = issue.get("closedByPullRequestsReferences") or {}
            closed_nodes.extend(connection.get("nodes") or [])
            page_info = connection.get("pageInfo") or {}
            closed_done = not page_info.get("hasNextPage")
            closed_after = page_info.get("endCursor") or closed_after
        if not timeline_done:
            connection = issue.get("timelineItems") or {}
            timeline_nodes.extend(connection.get("nodes") or [])
            page_info = connection.get("pageInfo") or {}
            timeline_done = not page_info.get("hasNextPage")
            timeline_after = page_info.get("endCursor") or timeline_after
        first = False

    result = parse_issue_link(issue_number, closed_nodes, timeline_nodes, repo)
    result["state"] = state.get("state")
    return result


def fetch_all(repo: str, numbers: list[int], workers: int) -> dict[str, Any]:
    results: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []

    def run_one(number: int) -> dict[str, Any]:
        try:
            return fetch_issue_links(repo, number)
        except Exception as exc:  # noqa: BLE001 - report per-issue failure
            return {
                "issue": number,
                "prs": [],
                "cross_ref_events": [],
                "has_linked_pr": False,
                "has_same_repo_pr": False,
                "error": str(exc)[:500],
            }

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        for result in pool.map(run_one, numbers):
            results.append(result)
            if result.get("error"):
                errors.append({"issue": result["issue"], "error": result["error"]})
    return {"repo": repo, "issues": results, "errors": errors}


def render_text(report: dict[str, Any]) -> str:
    lines: list[str] = []
    for item in report["issues"]:
        if item.get("error"):
            lines.append(f"#{item['issue']} ERROR: {item['error']}")
            continue
        prs = item["prs"]
        if not prs:
            lines.append(f"#{item['issue']} no linked PRs")
            continue
        labels = []
        for pr in prs:
            state = "merged" if pr["merged"] else pr["state"]
            location = "" if pr["same_repo"] else f" ({pr['repository'] or 'unknown repo'})"
            closing = " closes=yes" if pr.get("closes_issue") else " closes=no"
            labels.append(
                f"#{pr['number']} {state} by {pr['author'] or '?'}"
                f" sources={','.join(pr['sources'])}{closing}{location}"
            )
        lines.append(f"#{item['issue']} linked={len(prs)}: " + "; ".join(labels))
    if report.get("errors"):
        lines.append(f"ERRORS: {len(report['errors'])} issue(s) could not be resolved")
    return "\n".join(lines)


def parse_issue_numbers(values: list[str]) -> list[int]:
    numbers: list[int] = []
    for value in values:
        for part in re.split(r"[\s,]+", value.strip()):
            part = part.lstrip("#")
            if not part:
                continue
            if not part.isdigit():
                raise ValueError(f"not an issue number: {part!r}")
            number = int(part)
            if number not in numbers:
                numbers.append(number)
    return numbers


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", help="GitHub repository (default: upstream, else origin)")
    parser.add_argument("--issues", nargs="*", default=[], help="issue numbers, comma or space separated")
    parser.add_argument("--issues-file", help="file with one issue number per line")
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--format", choices=("json", "text"), default="json")
    args = parser.parse_args(argv)

    raw_numbers = list(args.issues)
    if args.issues_file:
        try:
            with open(args.issues_file, encoding="utf-8") as handle:
                for line in handle:
                    line = line.strip()
                    if not line or line.startswith("#"):
                        continue
                    raw_numbers.append(line)
        except OSError as exc:
            print(f"cannot read --issues-file: {exc}", file=sys.stderr)
            return 2
    try:
        numbers = parse_issue_numbers(raw_numbers)
    except ValueError as exc:
        parser.error(str(exc))
    if not numbers:
        parser.error("provide --issues or --issues-file")
    repo = resolve_repo(args.repo)
    report = fetch_all(repo, numbers, args.workers)
    if args.format == "json":
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(render_text(report))
    return 1 if report["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
