#!/usr/bin/env python3
"""Scan open GitHub issues for the handle-issue workflow.

    python3 scripts/scan_issues.py [--kind bug|question|feature|other|all]
        [--inactive-months N] [--now ISO] [--repo OWNER/REPO]
        [--format json|text]

The script fetches every open issue (paginated REST, PRs filtered out) and
attaches deterministic metadata: title kind, under-1.0 version mentions with
evidence context, structured version fields, activity flag (inactive relative
to the calendar-month cutoff), comment/reaction counts and the latest update
timestamp. Selection and interpretation of ambiguous version evidence stay with
the caller; this script never contacts GitHub's write APIs.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from typing import Any

from issue_common import (
    extract_version_fields,
    extract_versions,
    format_time,
    issue_kind,
    parse_time,
    reported_versions,
    resolve_repo,
    run_command,
    subtract_months,
)


def fetch_open_issues(repo: str) -> list[dict[str, Any]]:
    result = run_command([
        "gh", "api", "--paginate", "--slurp",
        f"repos/{repo}/issues?state=open&per_page=100",
    ])
    try:
        pages = json.loads(result.stdout or "[]")
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"cannot parse gh api output: {exc}") from exc
    issues: list[dict[str, Any]] = []
    for page in pages:
        if not isinstance(page, list):
            continue
        for item in page:
            if "pull_request" in item:
                continue
            issues.append(item)
    issues.sort(key=lambda item: item.get("number", 0))
    return issues


def normalize_issue(
    item: dict[str, Any],
    *,
    now: dt.datetime | None = None,
    inactive_months: int | None = None,
) -> dict[str, Any]:
    title = item.get("title") or ""
    body = item.get("body") or ""
    mentions = extract_versions(title, body)
    fields = extract_version_fields(body)
    versions = reported_versions(mentions)
    updated_at = item.get("updated_at") or item.get("updatedAt")
    updated = parse_time(updated_at)
    inactive: bool | None = None
    if inactive_months is not None and now is not None and updated is not None:
        inactive = updated < subtract_months(now, inactive_months)
    labels = [
        label.get("name") if isinstance(label, dict) else str(label)
        for label in (item.get("labels") or [])
    ]
    author = item.get("user") if isinstance(item.get("user"), dict) else item.get("author")
    login = (author or {}).get("login") if isinstance(author, dict) else None
    reactions = item.get("reactions") or {}
    if isinstance(reactions, dict):
        reactions_total = int(reactions.get("total_count") or 0)
    else:
        reactions_total = 0
    comments_count = item.get("comments")
    if isinstance(comments_count, list):
        comments_count = len(comments_count)
    return {
        "number": item.get("number"),
        "title": title,
        "kind": issue_kind(title),
        "state": (item.get("state") or "open").lower(),
        "author": login,
        "created_at": item.get("created_at") or item.get("createdAt"),
        "updated_at": updated_at,
        "url": item.get("html_url") or item.get("url"),
        "labels": labels,
        "comments_count": int(comments_count or 0),
        "reactions_total": reactions_total,
        "version_mentions": mentions,
        "version_field_values": fields,
        "reported_versions": versions,
        "has_under_1_version": bool(versions),
        "inactive": inactive,
        "body": body,
    }


def summarize(
    issues: list[dict[str, Any]],
    *,
    kind: str = "all",
) -> dict[str, Any]:
    counts: dict[str, int] = {"bug": 0, "question": 0, "feature": 0, "other": 0}
    for issue in issues:
        counts[issue["kind"]] = counts.get(issue["kind"], 0) + 1
    selected = issues if kind == "all" else [i for i in issues if i["kind"] == kind]
    return {"counts": counts, "issues": selected, "shown": len(selected), "total": len(issues)}


def render_text(report: dict[str, Any]) -> str:
    lines: list[str] = []
    meta = report
    header = (
        f"# {meta['repo']}: {meta['total']} open issues"
        f" (kinds: bug={meta['counts'].get('bug', 0)}"
        f" question={meta['counts'].get('question', 0)}"
        f" feature={meta['counts'].get('feature', 0)}"
        f" other={meta['counts'].get('other', 0)})"
    )
    lines.append(header)
    if meta.get("inactive_months") is not None:
        lines.append(
            f"# inactive cutoff: {meta['cutoff']} ({meta['inactive_months']} calendar months before {meta['now']})"
        )
    for issue in report["issues"]:
        version = "/".join(issue["reported_versions"]) or "-"
        inactive = issue.get("inactive")
        inactive_text = "yes" if inactive else ("no" if inactive is False else "-")
        lines.append(
            f"#{issue['number']} [{issue['kind']}]"
            f" updated={issue['updated_at']}"
            f" inactive={inactive_text}"
            f" versions={version}"
            f" comments={issue['comments_count']}"
            f" reactions={issue['reactions_total']}"
            f" {issue['title']}"
        )
    return "\n".join(lines)


def build_report(
    issues: list[dict[str, Any]],
    repo: str,
    *,
    kind: str = "all",
    now: dt.datetime | None = None,
    inactive_months: int | None = None,
) -> dict[str, Any]:
    now = now or dt.datetime.now(dt.timezone.utc)
    normalized = [
        normalize_issue(item, now=now, inactive_months=inactive_months)
        for item in issues
    ]
    summary = summarize(normalized, kind=kind)
    report: dict[str, Any] = {
        "repo": repo,
        "generated_at": format_time(now),
        "now": format_time(now),
        "inactive_months": inactive_months,
        "cutoff": format_time(subtract_months(now, inactive_months)) if inactive_months is not None else None,
        "total": summary["total"],
        "shown": summary["shown"],
        "counts": summary["counts"],
        "issues": summary["issues"],
    }
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", help="GitHub repository (default: upstream, else origin)")
    parser.add_argument("--kind", choices=("all", "bug", "question", "feature", "other"), default="all")
    parser.add_argument("--inactive-months", type=int, default=None,
                        help="mark issues inactive when updated before now minus N calendar months")
    parser.add_argument("--now", help="UTC timestamp to use as now (default: current time)")
    parser.add_argument("--format", choices=("json", "text"), default="json")
    args = parser.parse_args(argv)

    repo = resolve_repo(args.repo)
    if args.inactive_months is not None and args.inactive_months <= 0:
        parser.error("--inactive-months must be positive")
    now = parse_time(args.now) if args.now else dt.datetime.now(dt.timezone.utc)
    if now is None:
        parser.error(f"invalid --now timestamp: {args.now!r}")
    try:
        raw_issues = fetch_open_issues(repo)
    except RuntimeError as exc:
        print(f"scan failed: {exc}", file=sys.stderr)
        return 1
    report = build_report(
        raw_issues, repo, kind=args.kind, now=now, inactive_months=args.inactive_months,
    )
    if args.format == "json":
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(render_text(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
