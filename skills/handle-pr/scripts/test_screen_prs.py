#!/usr/bin/env python3
"""Decision-matrix tests for screen_prs.py. No network, no gh calls.

    python3 scripts/test_screen_prs.py
"""

import importlib.util
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("screen", os.path.join(HERE, "screen_prs.py"))
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

ME = "me"


def pr(**kw):
    data = {
        "number": 1,
        "title": "t",
        "html_url": "https://github.com/o/r/pull/1",
        "state": "open",
        "draft": False,
        "merged_at": None,
        "mergeable": True,
        "mergeable_state": "clean",
        "labels": [{"name": "ci"}],
        "requested_reviewers": [],
        "user": {"login": "author"},
        "head": {"sha": "h1"},
        "base": {"ref": "main", "sha": "b1"},
    }
    data.update(kw)
    return data


def review(login, state, sha="h1", at="2026-01-01T00:00:00Z", body="", bot=False):
    return {
        "user": {"login": login, "type": "Bot" if bot else "User"},
        "state": state,
        "commit_id": sha,
        "submitted_at": at,
        "body": body,
        "html_url": "rv",
    }


def comment(login, at, body="hi"):
    return {"user": {"login": login}, "created_at": at, "body": body, "html_url": "c", "path": "f.go"}


def run(status="completed", conclusion="success", name="ci", started="2026-01-01T00:00:00Z"):
    return {
        "name": name,
        "status": status,
        "conclusion": conclusion,
        "started_at": started,
        "app": {"slug": "github-actions"},
        "details_url": "d",
        "id": 1,
    }


class Stub:
    def __init__(self, pr_data, reviews, runs=None, statuses=None,
                 issue_comments=None, inline_comments=None):
        self.pr_data = pr_data
        self.reviews = reviews
        self.runs = [run()] if runs is None else runs
        self.statuses = statuses or []
        self.issue_comments = issue_comments or []
        self.inline_comments = inline_comments or []

    def api(self, path, paginate=False):
        if "/reviews" in path:
            return self.reviews
        if "/issues/" in path and path.endswith("/comments"):
            return self.issue_comments
        if path.endswith("/comments"):
            return self.inline_comments
        if "check-runs" in path:
            return self.runs
        if path.endswith("/status"):
            return {"statuses": self.statuses}
        return self.pr_data


results = []

# The merge base is a git object, not an API response; stub it so this file stays
# network-free. The real resolver is exercised by the integration path.
m.resolve_merge_base = lambda number, base_ref, base_sha, head_sha: "mb1"


def check(name, pr_data, reviews, expect_p1, expect_p2, expect_reason=None,
          expect_changeset=None, expect_comments=None, merge_base="mb1", **kw):
    ignore = re.compile(m.DEFAULT_IGNORE_CHECK)
    m.api = Stub(pr_data, reviews, **kw).api
    m.resolve_merge_base = lambda number, base_ref, base_sha, head_sha: merge_base
    # Each phase is screened by its own call; a single run cannot produce both.
    p1, r1 = m.screen_pr("o/r", 1, ME, ignore, "1")
    p2, _ = m.screen_pr("o/r", 1, ME, ignore, "2")
    ok = bool(p1) == expect_p1 and bool(p2) == expect_p2
    if ok and expect_reason is not None:
        ok = bool(p1) and p1["reason"] == expect_reason
    if ok and expect_changeset is not None:
        ok = bool(p1) and p1.get("changeset") == expect_changeset
    if ok and expect_comments is not None:
        ok = bool(p1) and len(p1.get("unreviewed_comments") or []) == expect_comments
    detail = "" if ok else (
        f"  (got p1={bool(p1)} reason={(p1 or {}).get('reason')}"
        f" changeset={(p1 or {}).get('changeset')} p2={bool(p2)})"
    )
    print(("PASS " if ok else "FAIL ") + name + detail)
    results.append(ok)


# --- Phase 1 triggers: never-reviewed, or the author speaking after my review -
# Only the author is collected, always — there is no mode that widens it.
check("p1 never-reviewed (requested)",
      pr(requested_reviewers=[{"login": ME}]), [], True, False, "never-reviewed",
      expect_changeset="mb1..h1")
# A never-reviewed PR has no review of mine to bound the conversation, so every
# thing the author said is still pending for this reviewer. Another reviewer's
# review is not the author speaking and does not arrive.
check("p1 never-reviewed still returns the author's comments",
      pr(requested_reviewers=[{"login": ME}]), [review("other", "COMMENTED")],
      True, False, "never-reviewed", expect_changeset="mb1..h1", expect_comments=1,
      issue_comments=[comment("author", "2026-02-01T00:00:00Z", "please also handle X")])
check("p1 never-reviewed excludes my own comments",
      pr(requested_reviewers=[{"login": ME}]), [],
      True, False, "never-reviewed", expect_comments=0,
      issue_comments=[comment(ME, "2026-02-01T00:00:00Z", "my note")])
check("p1 author comment after my review",
      pr(requested_reviewers=[{"login": ME}]), [review(ME, "COMMENTED")], True, False,
      "author-replied-since-my-review",
      issue_comments=[comment("author", "2026-02-01T00:00:00Z", "any note")])
check("p1 author inline comment after my review",
      pr(requested_reviewers=[{"login": ME}]), [review(ME, "APPROVED")], True, True,
      "author-replied-since-my-review",
      inline_comments=[comment("author", "2026-02-01T00:00:00Z")])
check("p1 author review after mine",
      pr(requested_reviewers=[{"login": ME}]),
      [review(ME, "COMMENTED"), review("author", "COMMENTED", at="2026-02-01T00:00:00Z")],
      True, False, "author-replied-since-my-review")
# Only the author can act on my finding, so another reviewer, a maintainer or a
# bot talking leaves the PR exactly as reviewable as it was: no re-review.
check("p1 another reviewer's comment alone does not re-trigger",
      pr(requested_reviewers=[{"login": ME}]), [review(ME, "COMMENTED")], False, False,
      issue_comments=[comment("other", "2026-02-01T00:00:00Z", "LGTM")])
check("p1 another human review after mine does not re-trigger",
      pr(requested_reviewers=[{"login": ME}]),
      [review(ME, "COMMENTED"), review("other", "CHANGES_REQUESTED", at="2026-02-01T00:00:00Z")],
      False, False)
check("p1 bot comment does not re-trigger",
      pr(requested_reviewers=[{"login": ME}]), [review(ME, "COMMENTED")], False, False,
      issue_comments=[comment("coderabbitai[bot]", "2026-02-01T00:00:00Z", "walkthrough")])
check("p1 maintainer comment does not re-trigger",
      pr(requested_reviewers=[{"login": ME}]), [review(ME, "CHANGES_REQUESTED")], False, False,
      issue_comments=[comment("maintainer", "2026-02-01T00:00:00Z", "looks fine to me")])
check("p1 mixed: author reply among others re-triggers on the author only",
      pr(requested_reviewers=[{"login": ME}]), [review(ME, "CHANGES_REQUESTED")],
      True, False, "author-replied-since-my-review", expect_comments=1,
      issue_comments=[comment("other", "2026-02-01T00:00:00Z", "LGTM"),
                      comment("author", "2026-02-02T00:00:00Z", "scoped to follow-up")])
check("p1 comment before my review -> skip",
      pr(requested_reviewers=[{"login": ME}]),
      [review(ME, "COMMENTED", at="2026-03-01T00:00:00Z")], False, False,
      issue_comments=[comment("author", "2026-02-01T00:00:00Z")])
check("p1 my own later comment does not re-trigger",
      pr(requested_reviewers=[{"login": ME}]), [review(ME, "COMMENTED")], False, False,
      issue_comments=[comment(ME, "2026-02-01T00:00:00Z")])
check("p1 head moved, nobody spoke -> re-review the delta",
      pr(requested_reviewers=[{"login": ME}]), [review(ME, "APPROVED", sha="old")],
      True, False, "head-moved-since-my-review",
      expect_changeset="old..h1")
check("p1 changeset falls back to base..head when no merge base",
      pr(requested_reviewers=[{"login": ME}]), [], True, False, "never-reviewed",
      expect_changeset="b1..h1", merge_base=None)
check("p1 author reply after my review carries the delta too",
      pr(requested_reviewers=[{"login": ME}]), [review(ME, "COMMENTED", sha="prev")],
      True, False, "author-replied-since-my-review",
      expect_changeset="prev..h1",
      issue_comments=[comment("author", "2026-02-01T00:00:00Z")])
check("p1 head moved + author reply -> reply reason wins (replies lead the delta)",
      pr(requested_reviewers=[{"login": ME}]), [review(ME, "CHANGES_REQUESTED", sha="old")],
      True, False, "author-replied-since-my-review",
      issue_comments=[comment("author", "2026-02-01T00:00:00Z")])
# The author's own review count as the author speaking; a non-author review does
# not, so an unchanged head with only outside voices stays out of the round.
check("p1 head unchanged, nobody spoke -> skip",
      pr(requested_reviewers=[{"login": ME}]), [review(ME, "CHANGES_REQUESTED")], False, False)

# --- Phase 2 -----------------------------------------------------------------
check("p2 happy path", pr(), [review(ME, "APPROVED")], False, True)
check("p2 without ci label", pr(labels=[]), [review(ME, "APPROVED")], False, False)
check("p2 not approved by me", pr(), [review(ME, "COMMENTED")], False, False)
check("p2 comment after approval does not revoke readiness", pr(), [
      review(ME, "APPROVED"),
      review(ME, "COMMENTED", at="2026-01-02T00:00:00Z"),
      ], False, True)
check("p2 later changes-requested blocks after comment", pr(), [
      review(ME, "APPROVED"),
      review(ME, "COMMENTED", at="2026-01-02T00:00:00Z"),
      review(ME, "CHANGES_REQUESTED", at="2026-01-03T00:00:00Z"),
      ], False, False)
check("p2 approval on older sha", pr(), [review(ME, "APPROVED", sha="old")], True, False,
      "head-moved-since-my-review")
check("p2 pending check blocks",
      pr(), [review(ME, "APPROVED")], False, False,
      runs=[run(status="in_progress", conclusion=None)])
check("p2 superseded failure is not a gate",
      pr(), [review(ME, "APPROVED")], False, True,
      runs=[run(conclusion="failure"), run(conclusion="success", started="2026-01-02T00:00:00Z")])
check("p2 latest failure blocks",
      pr(), [review(ME, "APPROVED")], False, False,
      runs=[run(conclusion="success"), run(conclusion="failure", started="2026-01-02T00:00:00Z")])
check("p2 ignores another human's changes-requested",
      pr(), [review(ME, "APPROVED"), review("other", "CHANGES_REQUESTED")], False, True)
check("p2 ignores changes-requested on an older sha",
      pr(), [review(ME, "APPROVED"),
             review("other", "CHANGES_REQUESTED", sha="old", at="2026-01-01T00:00:00Z")],
      False, True)
check("p2 ignores bot changes-requested",
      pr(), [review(ME, "APPROVED"), review("bot", "CHANGES_REQUESTED", bot=True)], False, True)
check("p2 does not parse my review text for blockers",
      pr(), [review(ME, "APPROVED", body="### P1 - bug\nblocking findings")], False, True)
check("p2 does not parse my inline comments for blockers",
      pr(), [review(ME, "APPROVED")], False, True,
      inline_comments=[comment(ME, "2026-01-02T00:00:00Z", "P0: data loss")])
check("p2 clean text passes",
      pr(), [review(ME, "APPROVED", body="No blocking findings.")], False, True)
# A work-in-progress title is skipped like a draft in both phases.
check("p1 WIP title is skipped like a draft",
      pr(title="WIP refactor(ingestion): consolidate helpers", requested_reviewers=[{"login": ME}]),
      [], False, False)
check("p1 wip title stays skipped after author reply",
      pr(title="wip: still drafting", requested_reviewers=[{"login": ME}]),
      [review(ME, "COMMENTED")], False, False,
      issue_comments=[comment("author", "2026-02-01T00:00:00Z", "ready")])
check("p2 WIP title is not merge-ready",
      pr(title="WIP refactor(ingestion): consolidate helpers"), [review(ME, "APPROVED")],
      False, False)
check("p2 wip title is case-insensitive",
      pr(title="wip: still drafting"), [review(ME, "APPROVED")], False, False)
check("title with wip inside a word is not WIP",
      pr(title="swipe gesture support", requested_reviewers=[{"login": ME}]),
      [review(ME, "APPROVED")], True, True, "author-replied-since-my-review",
      issue_comments=[comment("author", "2026-02-01T00:00:00Z", "done")])

# --- Stacked PRs: refused on the body, never merged --------------------------
# A PR declaring a stack carries its parent's diff. Phase 1 emits it so the
# reviewer can publish the refusal, and Phase 2 never treats it as merge-ready
# even when it is approved with green checks.
check("p1 stacked-on is emitted as a block",
      pr(requested_reviewers=[{"login": ME}],
         body="**Stacked on #20856.** The diff includes the search tools."),
      [], True, False, "stacked-on-pr", expect_changeset="mb1..h1")
check("p2 stacked-on is never a merge reminder",
      pr(body="Stacked on #20856. Until that merges, this diff includes it."),
      [review(ME, "APPROVED")], True, False, "stacked-on-pr")
check("p1 stacked on the line before the summary is detected",
      pr(requested_reviewers=[{"login": ME}],
         body="Stacked on #1.\n\n### Summary\n\nAdds the tool."),
      [], True, False, "stacked-on-pr")
check("p1 stacked at the end of a sentence is detected",
      pr(requested_reviewers=[{"login": ME}],
         body="This work is stacked on #12 and needs it first."),
      [], True, False, "stacked-on-pr")
check("p1 stacked on top of is detected",
      pr(requested_reviewers=[{"login": ME}], body="stacked on top of #7"),
      [], True, False, "stacked-on-pr")
# Once a block of mine sits on this head nothing is left to say; only a new head
# retries. An APPROVED review on the head does not settle it — correcting that
# approval is exactly what this rule exists for.
check("p1 stacked-on already blocked on this head -> skip",
      pr(requested_reviewers=[{"login": ME}], body="Stacked on #20856."),
      [review(ME, "CHANGES_REQUESTED")], False, False)
check("p1 stacked-on approved on this head is still blocked",
      pr(requested_reviewers=[{"login": ME}], body="Stacked on #20856."),
      [review(ME, "APPROVED")], True, False, "stacked-on-pr")
check("p1 stacked-on with a moved head -> block again",
      pr(requested_reviewers=[{"login": ME}], body="Stacked on #20856."),
      [review(ME, "CHANGES_REQUESTED", sha="old")], True, False, "stacked-on-pr")
# A comment about a stack describes history, not this PR's shape: never a gate.
check("stacked mentioned in a comment does not block",
      pr(requested_reviewers=[{"login": ME}], body="Adds the tool."),
      [], True, False, "never-reviewed",
      issue_comments=[comment("author", "2026-02-01T00:00:00Z", "this was stacked on #20856")])
check("stack in the title alone does not block",
      pr(title="feat: add tool (stacked on #20856)", body="Adds the tool."),
      [review(ME, "APPROVED")], False, True)

# --- Skips / CI gates --------------------------------------------------------
check("skip draft", pr(draft=True), [review(ME, "APPROVED")], False, False)
check("skip conflict", pr(mergeable=False, mergeable_state="dirty"), [], False, False)
check("skip merged", pr(state="closed", merged_at="2026-01-01T00:00:00Z"), [], False, False)
check("p1 failing check blocks review", pr(), [], False, False,
      runs=[run(conclusion="failure")])
# Phase 1 reviews the diff, so a run still in flight does not hold it back.
check("p1 pending check does not block review",
      pr(requested_reviewers=[{"login": ME}]), [], True, False, "never-reviewed")
check("p1 pending check still emits changeset",
      pr(requested_reviewers=[{"login": ME}]), [], True, False, "never-reviewed",
      expect_changeset="mb1..h1",
      runs=[run(status="in_progress", conclusion=None)])
check("ignore coderabbit status context",
      pr(), [review(ME, "APPROVED")], False, True,
      statuses=[{"context": "CodeRabbit", "state": "failure", "updated_at": "2026-01-02T00:00:00Z"}])
check("legacy status failure blocks",
      pr(), [review(ME, "APPROVED")], False, False,
      statuses=[{"context": "buildkite", "state": "failure", "updated_at": "2026-01-02T00:00:00Z"}])

print(f"\n{sum(results)}/{len(results)} passed")
sys.exit(0 if all(results) else 1)
