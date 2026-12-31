#!/usr/bin/env python3
r"""Build and apply a confirmed batch close plan for GitHub issues.

    python3 scripts/plan_close.py plan --scan scan.json \\
        (--criterion under-1 | --criterion stale-feature | --issues 1,2,3) \\
        [--reason completed|"not planned"] [--comment-template TEMPLATE] \\
        --output plan.json [--markdown plan.md]

    python3 scripts/plan_close.py apply --plan plan.json --digest SHA256 \\
        [--results results.json] [--sleep 2] [--retry-sleep 5] [--max-attempts 3]

`plan` is read-only: it selects issues from a `scan_issues.py` report, renders
one comment per issue, writes the plan JSON and prints a grouped markdown plan
with a digest. Present that plan to the user and wait for explicit confirmation.

`apply` refuses to run without the digest printed by `plan`. It closes issues
serially, sleeps between writes, verifies each state before and after closing,
and retries transient failures with backoff. Issues already closed are skipped
(never commented twice).
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import re
import subprocess
import sys
import time
from typing import Any, Callable

from issue_common import format_time, version_bucket

BUCKET_ORDER = ("0.8–0.19", "0.20–0.25", "0.26.x", "0.27.x")
Runner = Callable[[list[str]], tuple[int, str, str]]


def parse_numbers(values: list[str]) -> list[int]:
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


def load_scan(path: str) -> dict[str, Any]:
    with open(path, encoding="utf-8") as handle:
        scan = json.load(handle)
    if not isinstance(scan, dict) or not isinstance(scan.get("issues"), list):
        raise ValueError("scan file is not a scan_issues.py JSON report")
    if not scan.get("repo"):
        raise ValueError("scan file is missing repo")
    return scan


def issue_versions(issue: dict[str, Any]) -> list[str]:
    versions = issue.get("reported_versions")
    if isinstance(versions, list) and versions:
        return [str(v) for v in versions]
    mentions = issue.get("version_mentions") or []
    tokens: list[str] = []
    for mention in mentions:
        if not isinstance(mention, dict) or not mention.get("under_1"):
            continue
        if not (mention.get("in_version_field") or mention.get("context_has_keyword")):
            continue
        token = str(mention.get("token") or "")
        if token and token not in tokens:
            tokens.append(token)
    return tokens


def select_issues(
    scan: dict[str, Any],
    criterion: str | None = None,
    numbers: list[int] | None = None,
) -> list[dict[str, Any]]:
    issues = scan.get("issues") or []
    if criterion is None and not numbers:
        raise ValueError("select issues with --criterion or --issues")
    by_number: dict[int, dict[str, Any]] = {}
    for issue in issues:
        try:
            by_number[int(issue["number"])] = issue
        except (KeyError, TypeError, ValueError):
            continue
    if criterion == "under-1":
        selected = [i for i in issues if i.get("has_under_1_version")]
    elif criterion == "stale-feature":
        if any(i.get("inactive") is None for i in issues):
            raise ValueError(
                "stale-feature requires a scan generated with --inactive-months"
            )
        selected = [i for i in issues if i.get("kind") == "feature" and i.get("inactive") is True]
    elif criterion is None:
        selected = list(issues)
    else:
        raise ValueError(f"unknown criterion: {criterion}")
    if numbers:
        missing = [n for n in numbers if n not in by_number]
        if missing:
            raise ValueError(f"issues not present in scan report: {missing}")
        wanted = set(numbers)
        selected = [i for i in selected if int(i["number"]) in wanted]
    selected.sort(key=lambda item: int(item["number"]))
    return selected


def load_comments(path: str) -> dict[int, str]:
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ValueError("comments file must be a JSON object mapping issue number to a comment")
    comments: dict[int, str] = {}
    for key, value in data.items():
        if not isinstance(value, str):
            raise ValueError(f"comment for issue {key} must be a string")
        try:
            comments[int(str(key).lstrip("#"))] = value
        except ValueError as exc:
            raise ValueError(f"invalid issue number in comments file: {key!r}") from exc
    return comments


def render_comment(template: str | None, issue: dict[str, Any], version: str) -> str:
    if not template:
        return ""
    text = template
    replacements = {
        "{number}": str(issue.get("number", "")),
        "{title}": str(issue.get("title", "")),
        "{version}": version,
        "{url}": str(issue.get("url", "")),
    }
    for key, value in replacements.items():
        text = text.replace(key, value)
    return text


def canonical_payload(repo: str, reason: str, issues: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "repo": repo,
        "reason": reason,
        "issues": [
            {"number": int(item["number"]), "comment": item.get("comment") or ""}
            for item in issues
        ],
    }


def plan_digest(repo: str, reason: str, issues: list[dict[str, Any]]) -> str:
    payload = canonical_payload(repo, reason, issues)
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def build_plan(
    scan: dict[str, Any],
    selected: list[dict[str, Any]],
    *,
    reason: str,
    comment_template: str | None = None,
    comments: dict[int, str] | None = None,
    criterion: str | None = None,
    now: dt.datetime | None = None,
) -> dict[str, Any]:
    if reason not in ("completed", "not planned"):
        raise ValueError(f"invalid close reason: {reason!r}")
    if not selected:
        raise ValueError("no issues matched the selection")
    now = now or dt.datetime.now(dt.timezone.utc)
    items: list[dict[str, Any]] = []
    for issue in selected:
        versions = issue_versions(issue)
        version = "/".join(versions) if versions else "0.x"
        number = int(issue["number"])
        if comments and number in comments:
            comment = comments[number]
        else:
            comment = render_comment(comment_template, issue, version)
        items.append({
            "number": number,
            "title": issue.get("title") or "",
            "url": issue.get("url") or "",
            "kind": issue.get("kind") or "other",
            "versions": versions,
            "version_bucket": version_bucket(versions[0]) if versions else "unknown",
            "comment": comment,
        })
    digest = plan_digest(scan["repo"], reason, items)
    return {
        "repo": scan["repo"],
        "created_at": format_time(now),
        "criterion": criterion or "",
        "reason": reason,
        "comment_template": comment_template or "",
        "issues": items,
        "digest": digest,
    }


def _bucket_sort_key(bucket: str) -> tuple[int, str]:
    if bucket in BUCKET_ORDER:
        return BUCKET_ORDER.index(bucket), bucket
    return len(BUCKET_ORDER), bucket


def render_markdown_plan(plan: dict[str, Any]) -> str:
    lines: list[str] = [
        "# Close plan",
        "",
        f"- Repository: `{plan['repo']}`",
        f"- Reason: `{plan['reason']}`",
        f"- Issues: {len(plan['issues'])}",
        f"- Plan digest: `{plan['digest']}`",
    ]
    if plan.get("comment_template"):
        lines.append(f"- Comment template: `{plan['comment_template']}`")
        if plan["issues"]:
            lines.append(f"- Example comment: {plan['issues'][0]['comment']}")
    elif any(item.get("comment") for item in plan["issues"]):
        lines.append("- Comments: per-issue (see plan JSON)")
    grouped: dict[str, list[dict[str, Any]]] = {}
    for item in plan["issues"]:
        grouped.setdefault(item.get("version_bucket") or "unknown", []).append(item)
    for bucket in sorted(grouped, key=_bucket_sort_key):
        items = grouped[bucket]
        lines += ["", f"## {bucket} ({len(items)})", ""]
        for item in items:
            version = "/".join(item.get("versions") or []) or "-"
            lines.append(f"- #{item['number']} [{version}] {item['title']}")
    return "\n".join(lines)


def default_runner(args: list[str]) -> tuple[int, str, str]:
    result = subprocess.run(["gh", *args], capture_output=True, text=True)
    return result.returncode, result.stdout, result.stderr


def _read_state(runner: Runner, repo: str, number: int) -> tuple[dict[str, Any] | None, str]:
    rc, out, err = runner([
        "issue", "view", str(number), "--repo", repo,
        "--json", "number,state,stateReason",
    ])
    if rc != 0:
        return None, (err or out or f"gh issue view exited {rc}").strip()[:400]
    try:
        state = json.loads(out)
    except json.JSONDecodeError as exc:
        return None, f"cannot parse gh issue view output: {exc}"
    return state, ""


def apply_plan(
    plan: dict[str, Any],
    expected_digest: str,
    *,
    runner: Runner = default_runner,
    sleep_fn: Callable[[float], None] = time.sleep,
    sleep: float = 2.0,
    retry_sleep: float = 5.0,
    max_attempts: int = 3,
) -> dict[str, Any]:
    repo = plan.get("repo")
    reason = plan.get("reason")
    issues = plan.get("issues") or []
    if not repo or not reason or not issues:
        raise ValueError("plan is missing repo, reason or issues")
    if reason not in ("completed", "not planned"):
        raise ValueError(f"invalid close reason: {reason!r}")
    recomputed = plan_digest(repo, reason, issues)
    if expected_digest != plan.get("digest") or recomputed != expected_digest:
        raise ValueError("plan digest mismatch: rebuild the plan and re-confirm before applying")
    if max_attempts < 1:
        raise ValueError("max_attempts must be positive")

    results: list[dict[str, Any]] = []
    for index, item in enumerate(issues):
        number = int(item["number"])
        comment = item.get("comment") or ""
        record: dict[str, Any] = {
            "number": number,
            "title": item.get("title") or "",
            "comment": comment,
            "status": "failed",
            "attempts": 0,
            "error": "",
        }
        state, error = _read_state(runner, repo, number)
        if state is None:
            record["error"] = f"state check failed: {error}"
            results.append(record)
            if index + 1 < len(issues):
                sleep_fn(sleep)
            continue
        if (state.get("state") or "").upper() == "CLOSED":
            record.update({
                "status": "skipped",
                "reason": "already closed",
                "state_reason": state.get("stateReason"),
            })
            results.append(record)
            if index + 1 < len(issues):
                sleep_fn(sleep)
            continue

        last_error = ""
        for attempt in range(1, max_attempts + 1):
            record["attempts"] = attempt
            cmd = [
                "issue", "close", str(number), "--repo", repo,
                "--reason", reason,
            ]
            if comment:
                cmd += ["--comment", comment]
            rc, out, err = runner(cmd)
            if rc == 0:
                after, verify_error = _read_state(runner, repo, number)
                if after is not None and (after.get("state") or "").upper() == "CLOSED":
                    record.update({
                        "status": "closed",
                        "state_reason": after.get("stateReason"),
                        "error": "",
                    })
                    last_error = ""
                    break
                last_error = (
                    f"close command succeeded but verification failed: {verify_error or after}"
                )[:400]
            else:
                last_error = (err or out or f"gh issue close exited {rc}").strip()[:400]
            record["error"] = last_error
            if attempt < max_attempts:
                sleep_fn(retry_sleep)
        if record["status"] != "closed":
            record["status"] = "failed"
            record["error"] = last_error
        results.append(record)
        if index + 1 < len(issues):
            sleep_fn(sleep)

    summary = {
        "repo": repo,
        "reason": reason,
        "digest": expected_digest,
        "closed": [r["number"] for r in results if r["status"] == "closed"],
        "skipped": [r["number"] for r in results if r["status"] == "skipped"],
        "failed": [r["number"] for r in results if r["status"] == "failed"],
        "results": results,
    }
    return summary


def cmd_plan(args: argparse.Namespace) -> int:
    try:
        scan = load_scan(args.scan)
        numbers = parse_numbers(args.issues) if args.issues else None
        selected = select_issues(scan, criterion=args.criterion, numbers=numbers)
        comments = load_comments(args.comments_json) if args.comments_json else None
        plan = build_plan(
            scan, selected,
            reason=args.reason,
            comment_template=args.comment_template,
            comments=comments,
            criterion=args.criterion,
        )
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"plan failed: {exc}", file=sys.stderr)
        return 2
    with open(args.output, "w", encoding="utf-8") as handle:
        json.dump(plan, handle, ensure_ascii=False, indent=2)
    markdown = render_markdown_plan(plan)
    if args.markdown:
        with open(args.markdown, "w", encoding="utf-8") as handle:
            handle.write(markdown + "\n")
    print(markdown)
    return 0


def cmd_apply(args: argparse.Namespace) -> int:
    try:
        with open(args.plan, encoding="utf-8") as handle:
            plan = json.load(handle)
    except (OSError, json.JSONDecodeError) as exc:
        print(f"cannot load plan: {exc}", file=sys.stderr)
        return 2
    try:
        summary = apply_plan(
            plan, args.digest,
            sleep=args.sleep,
            retry_sleep=args.retry_sleep,
            max_attempts=args.max_attempts,
        )
    except ValueError as exc:
        print(f"apply failed: {exc}", file=sys.stderr)
        return 2
    for record in summary["results"]:
        number = record["number"]
        if record["status"] == "closed":
            print(f"#{number} closed (state_reason={record.get('state_reason') or '?'})")
        elif record["status"] == "skipped":
            print(f"#{number} skipped ({record.get('reason')})")
        else:
            print(f"#{number} FAILED after {record['attempts']} attempt(s): {record['error']}")
    print(
        f"DONE closed={len(summary['closed'])} skipped={len(summary['skipped'])}"
        f" failed={len(summary['failed'])}"
    )
    if args.results:
        with open(args.results, "w", encoding="utf-8") as handle:
            json.dump(summary, handle, ensure_ascii=False, indent=2)
    return 1 if summary["failed"] else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    plan = sub.add_parser("plan", help="build a close plan from a scan report")
    plan.add_argument("--scan", required=True)
    plan.add_argument("--criterion", choices=("under-1", "stale-feature"))
    plan.add_argument("--issues", nargs="*", default=[], help="restrict to these issue numbers")
    plan.add_argument("--reason", choices=("completed", "not planned"), default="completed")
    plan.add_argument("--comment-template", default="",
                      help="comment template; supports {number}, {title}, {version}, {url}")
    plan.add_argument("--comments-json",
                      help="JSON object mapping issue number to a per-issue comment; overrides the template")
    plan.add_argument("--output", required=True, help="plan JSON path")
    plan.add_argument("--markdown", help="also write the markdown plan to this path")
    plan.set_defaults(func=cmd_plan)

    apply = sub.add_parser("apply", help="apply a confirmed close plan")
    apply.add_argument("--plan", required=True)
    apply.add_argument("--digest", required=True, help="digest printed by the plan command")
    apply.add_argument("--results", help="write per-issue results JSON here")
    apply.add_argument("--sleep", type=float, default=2.0)
    apply.add_argument("--retry-sleep", type=float, default=5.0)
    apply.add_argument("--max-attempts", type=int, default=3)
    apply.set_defaults(func=cmd_apply)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
