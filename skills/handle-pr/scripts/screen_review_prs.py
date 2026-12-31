#!/usr/bin/env python3
"""Deterministic Phase 1 (review) screening for the handle-pr loop.

Selection algorithm (computed, not judged):

  candidates = (open AND review-requested:me) UNION (open AND reviewed-by:me)
  drop any candidate that is a draft, has "WIP" in the title (treated like a
  draft), conflicts, or has a failing check (pending checks do not block)
  Phase 1 (review) keeps a candidate when either
      - I have never left a review on it, or
      - the PR author spoke after my last review. Only the author's own words
        count: another reviewer, a maintainer or a bot talking asks the author
        to do nothing, so it is not a reason to re-review. The replies are
        returned verbatim; whether the author's reply settles my finding is left
        to the LLM, not decided here.
      - or the PR head moved past the commit I last reviewed (`changeset` then
        starts at that SHA), unless the move is only GitHub's Update branch
        with merge or rebase of the base branch (no new author commits).
  An emitted candidate is deferred (returned under `deferred`, not `prs`) when
  my last published review or comment on the PR is less than 1 hour old, unless
  the PR author explicitly @mentions me after that comment.

Candidates come from `gh pr list --search` for `review-requested:me` and
`reviewed-by:me` (qualifiers applied server-side, deduplicated by number). That
index is never trusted: every candidate that survives the cheap draft/conflict
filter is re-read from the REST API (state, merged_at, draft, mergeable, head
SHA, reviews, checks, comments) before it can be emitted, so a stale list hit
never leaks into the output.

There are no `--repo` / `--user` flags: the repository comes from the current
working directory (its `upstream` remote, else `origin`) and the account from the
authenticated `gh` session, so the script is always pointed at the repo you are
standing in. Run it from inside the clone.

Screening is parallelised across candidates: each PR's reads are independent,
and the per-PR cost is a handful of `gh api` round-trips that otherwise wait in
sequence. Only `gh` (authenticated) and the Python standard library are needed.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from screen_common import (
    author_last_action,
    author_mention_since,
    author_replies_since,
    changeset,
    fetch_reviews,
    gate_reason,
    head_moved_by_branch_update,
    last_published_comment,
    mine_reviews,
    prepare_candidate,
    run_screen_cli,
)

DESCRIPTION = (
    "Screen GitHub PRs for Phase 1 (review): first reviews, author replies and "
    "changed heads. The repository comes from the working directory (upstream, "
    "else origin remote) and the account from the authenticated gh session."
)

COOLDOWN = timedelta(hours=1)


def _parse_utc(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=timezone.utc
        )
    except ValueError:
        return None


def _format_utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def cooldown_deferral(
    repo: str, number: int, me: str, author: str, reviews: list[dict], now: datetime,
    cache: dict | None = None
) -> dict | None:
    """Defer dispatch while my last published comment is fresh.

    Dispatch is allowed once more than one hour has passed since my latest
    published review or comment on the PR, or as soon as the author explicitly
    @mentions me after that comment. Returns the deferral fields or None.
    """
    last_at = last_published_comment(repo, number, me, reviews, cache)
    last_dt = _parse_utc(last_at)
    if last_dt is None:
        return None
    if now - last_dt >= COOLDOWN:
        return None
    if author_mention_since(repo, number, me, last_at, reviews, author, cache):
        return None
    return {
        "deferred": "cooldown",
        "last_published_at": last_at,
        "cooldown_until": _format_utc(last_dt + COOLDOWN),
    }


def screen_pr(repo: str, number: int, me: str, ignore_re, candidate: dict | None = None, now: datetime | None = None):
    """Return (entry, skip_reason) for one Phase 1 candidate."""
    data, reason = prepare_candidate(
        repo, number, me, ignore_re, candidate,
        include_reviews=False, include_checks=True,
    )
    if not data:
        return None, reason
    reason = gate_reason(data["checks"], "1")
    if reason:
        return None, reason
    reviews = fetch_reviews(repo, number)
    mine = mine_reviews(reviews, me)
    return phase1_entry(
        repo, data["pr"], data["entry"], me, reviews, mine, data["checks"],
        now=now, cache={},
    )


def phase1_entry(
    repo: str, pr: dict, entry: dict, me: str, reviews: list[dict], mine: list[dict], checks: dict,
    now: datetime | None = None, cache: dict | None = None,
) -> tuple[dict | None, str]:
    reason = gate_reason(checks, "1")
    if reason:
        return None, reason

    last_action: str | None = None
    last_action_loaded = False
    now = now or datetime.now(timezone.utc)

    def emit(data: dict) -> tuple[dict, str]:
        nonlocal last_action, last_action_loaded
        if not last_action_loaded:
            last_action = author_last_action(
                repo, pr.get("number"), entry["author"], reviews, cache
            )
            last_action_loaded = True
        out = {**data, "author_last_action_at": last_action}
        deferral = cooldown_deferral(
            repo, pr.get("number"), me, entry["author"], reviews, now, cache
        )
        if deferral:
            out.update(deferral)
        return out, ""

    # A declared stack is refused before the diff is read: the verdict follows
    # from the PR body, so it cannot depend on how good the stacked code looks.
    # Emitted like any other Phase 1 PR -- the reviewer's job is to publish the
    # block, not to judge the code. Only a block of mine already on this head
    # settles it; an earlier APPROVED review does not (that is the state this
    # rule exists to correct), and a new head asks for it again.
    if entry.get("stacked_on"):
        blocked = any(
            r.get("commit_id") == entry["head_sha"]
            and r.get("state") == "CHANGES_REQUESTED"
            for r in mine
        )
        if blocked:
            return None, "stacked on #%d, already blocked on this head" % entry["stacked_on"]
        review_range, range_from = changeset(
            pr.get("number"), entry["base_ref"], entry["base_sha"], entry["head_sha"], None
        )
        return emit({
            **entry,
            "reason": "stacked-on-pr",
            "verdict": "REQUEST_CHANGES",
            "verdict_reason": (
                f"PR declares itself stacked on #{entry['stacked_on']}. Stacked PRs are "
                "not accepted: split the work so this PR targets the base branch with a "
                "diff that stands on its own, and land the dependency first."
            ),
            "last_reviewed_sha": None,
            "last_reviewed_at": None,
            "changeset": review_range,
            "changeset_from": range_from,
            "unreviewed_comments": [],
            "checks": checks,
        })

    # I have never reviewed it: the candidate set means I am a requested reviewer.
    if not mine:
        review_range, range_from = changeset(
            pr.get("number"), entry["base_ref"], entry["base_sha"], entry["head_sha"], None
        )
        # No review of mine bounds the conversation, so everything the author
        # said is still unanswered for this reviewer. Returned raw for the same
        # reason as below: classifying it is the reviewer's job, not the
        # script's.
        others = author_replies_since(
            repo, pr.get("number"), me, "", reviews, entry["author"], cache
        )
        return emit({
            **entry,
            "reason": "never-reviewed",
            "last_reviewed_sha": None,
            "last_reviewed_at": None,
            "changeset": review_range,
            "changeset_from": range_from,
            "unreviewed_comments": others,
            "checks": checks,
        })

    last = mine[-1]
    my_last_at = last.get("submitted_at") or ""
    last_sha = last.get("commit_id")
    review_range, range_from = changeset(
        pr.get("number"), entry["base_ref"], entry["base_sha"], entry["head_sha"], last_sha
    )
    others = author_replies_since(
        repo, pr.get("number"), me, my_last_at, reviews, entry["author"], cache
    )
    if others:
        return emit({
            **entry,
            "reason": "author-replied-since-my-review",
            "last_reviewed_sha": last_sha,
            "last_reviewed_at": my_last_at,
            "last_review_state": last.get("state"),
            "changeset": review_range,
            "changeset_from": range_from,
            "unreviewed_comments": others,
            "checks": checks,
        })

    # The head moved past the commit I reviewed: the author pushed something
    # new, so the delta needs a fresh review even if nobody spoke. GitHub's
    # Update branch button (merge or rebase of the base branch) moves the head
    # without author work, so it does not trigger a review.
    if (last_sha or "") != entry["head_sha"]:
        if head_moved_by_branch_update(
            repo, pr.get("number"), entry["base_ref"], last_sha or "", entry["head_sha"],
            cache,
        ):
            return None, "head moved only by Update branch"
        return emit({
            **entry,
            "reason": "head-moved-since-my-review",
            "last_reviewed_sha": last_sha,
            "last_reviewed_at": my_last_at,
            "last_review_state": last.get("state"),
            "changeset": review_range,
            "changeset_from": range_from,
            "unreviewed_comments": [],
            "checks": checks,
        })
    return None, "reviewed, nothing said since"


def render_text(result: dict) -> str:
    entries = result.get("prs") or []
    lines = [
        f"repo {result['repo']}  user {result['user']}  Phase 1 (review)  {result['generated_at']}",
        f"Phase 1 (review): {len(entries)}",
    ]
    for item in entries:
        checks = item["checks"]
        check_line = (
            f"checks {len(checks['passed'])} ok / {len(checks['failed'])} failed"
            f" / {len(checks['pending'])} pending"
        )
        extra = {
            "author-replied-since-my-review": f"  author replies {len(item['unreviewed_comments'])}",
            "head-moved-since-my-review": f"  head moved since {str(item['last_reviewed_sha'])[:9]}",
            "never-reviewed": "  (never reviewed)",
        }[item["reason"]]
        lines.append(f"  #{item['number']}  {item['title']}  [{item['reason']}]{extra}")
        lines.append(
            f"    author @{item.get('author') or 'unknown'}  "
            f"last-author-action {item.get('author_last_action_at') or 'unknown'}"
        )
        if item.get("deferred"):
            lines.append(
                f"    deferred {item['deferred']} until {item.get('cooldown_until')}"
                f"  last-published {item.get('last_published_at')}"
            )
        lines.append(f"    changeset {item['changeset']}  (from {item['changeset_from']})")
        lines.append(f"    {item['url']}")
        lines.append(f"    head {item['head_sha'][:9]}  {check_line}")
    return "\n".join(lines).rstrip() + "\n"


def main() -> None:
    run_screen_cli(
        phase="1",
        description=DESCRIPTION,
        screen_fn=screen_pr,
        render_fn=render_text,
    )


if __name__ == "__main__":
    main()
