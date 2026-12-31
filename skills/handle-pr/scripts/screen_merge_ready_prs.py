#!/usr/bin/env python3
"""Deterministic Phase 2 (merge-ready) screening for the handle-pr loop.

Selection algorithm (computed, not judged):

  candidates = (open AND review-requested:me) UNION (open AND reviewed-by:me)
  drop any candidate that is a draft, has "WIP" in the title (treated like a
  draft), conflicts, or has a failing or pending check
  Phase 2 (merge-ready) keeps a candidate when
      - it carries no `oss_changes_ci` label,
      - its title does not carry a `CE`, `EE` or `WIP` token,
      - its body does not declare it stacked on another PR (`stacked_on` set):
        a stacked PR carries its parent's diff, so merging it lands two PRs at
        once,
      - label `ci` is present,
      - my latest state-changing review is APPROVED on the current head, and
      - every check is completed with none failed or pending. Readiness is taken
        from the approval marker alone; review bodies and other people's review
        states are never parsed for "blocking findings" text.

Phase 2 is screened separately from Phase 1 and never in one pass: a Phase 1
review submits a review and may add the `ci` label — exactly the state Phase 2
keys on — so Phase 2 is only correct once screened after the Phase 1 round has
posted.

Candidates come from `gh pr list --search` for `review-requested:me` and
`reviewed-by:me` (qualifiers applied server-side, deduplicated by number). That
index is never trusted: every candidate that survives the cheap draft/conflict
filter is re-read from the REST API (state, merged_at, draft, mergeable, head
SHA, reviews, checks) before it can be emitted, so a stale list hit never leaks
into the output.

There are no `--repo` / `--user` flags: the repository comes from the current
working directory (its `upstream` remote, else `origin`) and the account from the
authenticated `gh` session, so the script is always pointed at the repo you are
standing in. Run it from inside the clone.

Screening is parallelised across candidates: each PR's reads are independent,
and the per-PR cost is a handful of `gh api` round-trips that otherwise wait in
sequence. Only `gh` (authenticated) and the Python standard library are needed.
"""

from __future__ import annotations

import re

from screen_common import (
    collect_checks,
    fetch_reviews,
    gate_reason,
    mine_reviews,
    run_screen_cli,
    validate_candidate,
)

ENTERPRISE_REPO = "infiniflow-ai/ragflow_enterprise"

# Merge reminders skip PRs labelled for OSS-change CI or marked for a
# different edition/state by a token in the title.
SKIP_LABEL = "oss_changes_ci"
SKIP_TITLE = re.compile(r"(?i)\b(?:CE|EE|WIP)\b")

DESCRIPTION = (
    "Screen GitHub PRs for Phase 2 (merge-ready): approved by me on the current "
    "head, labelled ci without oss_changes_ci, with no failing or pending "
    "checks and not stacked. The "
    "repository comes from the working directory (upstream, else origin remote) "
    "and the account from the authenticated gh session."
)


def screen_pr(repo: str, number: int, me: str, ignore_re, candidate: dict | None = None):
    """Return (entry, skip_reason) for one Phase 2 candidate."""
    data, reason = validate_candidate(repo, number, candidate)
    if not data:
        return None, reason
    pr = data["pr"]
    entry = {
        **data["entry"],
        "changed_files": pr.get("changed_files") or 0,
        "additions": pr.get("additions") or 0,
        "deletions": pr.get("deletions") or 0,
    }
    reason = phase2_static_reason(repo, entry)
    if reason:
        return None, reason
    reviews = fetch_reviews(repo, number)
    mine = mine_reviews(reviews, me)
    approval, reason = phase2_review_gate(entry, me, reviews, mine)
    if reason:
        return None, reason
    checks = collect_checks(repo, entry["head_sha"], ignore_re)
    return phase2_finish(entry, approval, checks)


def phase2_static_reason(repo: str, entry: dict) -> str:
    title_match = SKIP_TITLE.search(entry.get("title") or "")
    if title_match:
        return f"title contains {title_match.group(0).upper()}"
    labels = set(entry["labels"])
    if SKIP_LABEL in labels:
        return f"labeled {SKIP_LABEL}"
    if entry.get("stacked_on"):
        return f"stacked on #{entry['stacked_on']}"
    if repo == ENTERPRISE_REPO:
        if not ({"ci", "merge_oss_ci"} & labels):
            return "missing ci/merge_oss_ci label"
    elif "ci" not in labels:
        return "missing ci label"
    return ""


def phase2_review_gate(
    entry: dict, me: str, reviews: list[dict], mine: list[dict]
) -> tuple[dict | None, str]:
    if not mine:
        return None, "no review from me"
    head_reviews = [
        review for review in mine
        if review.get("commit_id") == entry["head_sha"]
        and review.get("state") in {"APPROVED", "CHANGES_REQUESTED"}
    ]
    if not head_reviews:
        return None, "no state-changing review on current head"
    last = max(
        head_reviews,
        key=lambda review: (review.get("submitted_at") or "", review.get("id") or 0),
    )
    if last.get("state") != "APPROVED":
        return None, f"my latest state-changing review is {last.get('state')}, not APPROVED"

    # Another human reviewer's latest state-changing review on this head can
    # still block the PR. Bots never block merge reminders.
    latest_by_reviewer: dict[str, dict] = {}
    for review in reviews:
        user = review.get("user") or {}
        login = user.get("login") or ""
        if not login or login == me:
            continue
        if (user.get("type") or "") == "Bot" or login.endswith("[bot]"):
            continue
        if review.get("commit_id") != entry["head_sha"]:
            continue
        if (review.get("state") or "").upper() not in {"APPROVED", "CHANGES_REQUESTED"}:
            continue
        previous = latest_by_reviewer.get(login)
        if previous is None or (
            review.get("submitted_at") or "", review.get("id") or 0
        ) >= (
            previous.get("submitted_at") or "", previous.get("id") or 0
        ):
            latest_by_reviewer[login] = review
    blocking = sorted(
        login for login, review in latest_by_reviewer.items()
        if (review.get("state") or "").upper() == "CHANGES_REQUESTED"
    )
    if blocking:
        return None, "another reviewer requested changes: " + ", ".join(blocking)
    return {"last": last}, ""


def phase2_finish(entry: dict, approval: dict, checks: dict) -> tuple[dict | None, str]:
    reason = gate_reason(checks, "2")
    if reason:
        return None, reason
    if checks["total"] == 0:
        return None, "no checks reported"
    return {
        **entry,
        "approved_at": approval["last"].get("submitted_at"),
        "checks": checks,
    }, ""


def render_text(result: dict) -> str:
    entries = result.get("prs") or []
    lines = [
        f"repo {result['repo']}  user {result['user']}  Phase 2 (merge-ready)  {result['generated_at']}",
        f"Phase 2 (merge-ready): {len(entries)}",
    ]
    for item in entries:
        checks = item["checks"]
        check_line = (
            f"checks {len(checks['passed'])} ok / {len(checks['failed'])} failed"
            f" / {len(checks['pending'])} pending"
        )
        lines.append(f"  #{item['number']}  {item['title']}  [approved {item['approved_at']}]")
        lines.append(f"    {item['url']}")
        lines.append(
            f"    head {item['head_sha'][:9]}  files {item.get('changed_files', 0)}"
            f"  lines +{item.get('additions', 0)} -{item.get('deletions', 0)}"
            f" (total {item.get('additions', 0) + item.get('deletions', 0)})  {check_line}"
        )
    return "\n".join(lines).rstrip() + "\n"


def main() -> None:
    run_screen_cli(
        phase="2",
        description=DESCRIPTION,
        screen_fn=screen_pr,
        render_fn=render_text,
        candidate_kinds=("reviewed-by",),
    )


if __name__ == "__main__":
    main()
