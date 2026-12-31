#!/usr/bin/env python3
"""Decision-matrix tests for screen_review_prs.py. No network, no gh calls.

    python3 scripts/test_screen_review_prs.py
"""

import datetime as dt
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import screen_common as common  # noqa: E402
import screen_review_prs as p1  # noqa: E402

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


def review(login, state, sha="h1", at="2026-01-01T00:00:00Z", body=""):
    return {
        "user": {"login": login, "type": "Bot" if login.endswith("[bot]") else "User"},
        "state": state,
        "commit_id": sha,
        "submitted_at": at,
        "body": body,
        "html_url": "rv",
        "id": 1,
    }


def comment(login, at, body="hi"):
    return {"user": {"login": login}, "created_at": at, "body": body, "html_url": "c", "path": "f.go"}


def commit(login, at, sha=None, committer_date=None, message="fix: change", parents=("p0",), github_committer=False):
    data = {
        "author": {"login": login},
        "commit": {
            "author": {"date": at},
            "committer": {
                "date": committer_date or at,
                **(
                    {"name": "GitHub", "email": "noreply@github.com"}
                    if github_committer
                    else {"name": login, "email": ""}
                ),
            },
            "message": message,
        },
        "parents": [{"sha": p} for p in parents],
    }
    if sha:
        data["sha"] = sha
    if github_committer:
        data["committer"] = {"login": "web-flow"}
    return data


def github_merge_update(login, at, sha, old_head, message="Merge branch 'main' into feat"):
    return commit(
        login, at, sha=sha, message=message, parents=(old_head, "base-tip"),
        github_committer=True,
    )


def rebased_commit(login, authored, rewritten, sha):
    return commit(login, authored, sha=sha, committer_date=rewritten,
                  github_committer=True)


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
                 issue_comments=None, inline_comments=None, commits=None,
                 compares=None):
        self.pr_data = pr_data
        self.reviews = reviews
        self.runs = [run()] if runs is None else runs
        self.statuses = statuses or []
        self.issue_comments = issue_comments or []
        self.inline_comments = inline_comments or []
        self.commits = commits or []
        self.compares = compares or {}
        self.calls = []

    def api(self, path, paginate=False):
        self.calls.append(path)
        raw = path.split("?", 1)[0]
        if "/compare/" in raw:
            sha = raw.rsplit("...", 1)[-1]
            return self.compares.get(sha)
        if "/reviews" in raw:
            return self.reviews
        if "/issues/" in raw and raw.endswith("/comments"):
            return self.issue_comments
        if raw.endswith("/comments"):
            return self.inline_comments
        if "check-runs" in raw:
            return self.runs
        if raw.endswith("/status"):
            return {"statuses": self.statuses}
        if "/commits" in raw:
            return self.commits
        return self.pr_data


results = []


def utc(ts):
    return dt.datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)


def check(name, pr_data, reviews, expect, expect_reason=None,
          expect_changeset=None, expect_comments=None, expect_author_last_action=None,
          expect_deferred=None, now=None, merge_base="mb1", **kw):
    ignore = re.compile(common.DEFAULT_IGNORE_CHECK)
    stub = Stub(pr_data, reviews, **kw)
    common.api = stub.api
    common._api_optional = lambda path: stub.api(path) if "/compare/" in path else None
    common.resolve_merge_base = lambda number, base_ref, base_sha, head_sha: merge_base
    entry, _reason = p1.screen_pr("o/r", 1, ME, ignore, now=now)
    ok = bool(entry) == expect
    if ok and expect_reason is not None:
        ok = bool(entry) and entry["reason"] == expect_reason
    if ok and expect_changeset is not None:
        ok = bool(entry) and entry.get("changeset") == expect_changeset
    if ok and expect_comments is not None:
        ok = bool(entry) and len(entry.get("unreviewed_comments") or []) == expect_comments
    if ok and expect_author_last_action is not None:
        ok = bool(entry) and entry.get("author_last_action_at") == expect_author_last_action
    if ok and expect_deferred is not None:
        ok = bool(entry) and (entry.get("deferred") or None) == expect_deferred
    if ok and entry:
        ok = entry.get("author") == "author"
    detail = "" if ok else (
        f"  (got p1={bool(entry)} reason={(entry or {}).get('reason')}"
        f" changeset={(entry or {}).get('changeset')}"
        f" author={(entry or {}).get('author')}"
        f" deferred={(entry or {}).get('deferred')}"
        f" last_action={(entry or {}).get('author_last_action_at')})"
    )
    print(("PASS " if ok else "FAIL ") + name + detail)
    results.append(ok)


# --- Phase 1 triggers: never-reviewed, or the author speaking after my review -
# Only the author is collected, always — there is no mode that widens it.
check("never-reviewed (requested)",
      pr(requested_reviewers=[{"login": ME}]), [], True, "never-reviewed",
      expect_changeset="mb1..h1")
# A never-reviewed PR has no review of mine to bound the conversation, so every
# thing the author said is still pending for this reviewer. Another reviewer's
# review is not the author speaking and does not arrive.
check("never-reviewed still returns the author's comments",
      pr(requested_reviewers=[{"login": ME}]), [review("other", "COMMENTED")],
      True, "never-reviewed", expect_changeset="mb1..h1", expect_comments=1,
      issue_comments=[comment("author", "2026-02-01T00:00:00Z", "please also handle X")])
check("never-reviewed excludes my own comments",
      pr(requested_reviewers=[{"login": ME}]), [],
      True, "never-reviewed", expect_comments=0,
      issue_comments=[comment(ME, "2026-02-01T00:00:00Z", "my note")])
check("author comment after my review",
      pr(requested_reviewers=[{"login": ME}]), [review(ME, "COMMENTED")], True,
      "author-replied-since-my-review",
      issue_comments=[comment("author", "2026-02-01T00:00:00Z", "any note")])
check("author inline comment after my review",
      pr(requested_reviewers=[{"login": ME}]), [review(ME, "APPROVED")], True,
      "author-replied-since-my-review",
      inline_comments=[comment("author", "2026-02-01T00:00:00Z")])
check("author review after mine",
      pr(requested_reviewers=[{"login": ME}]),
      [review(ME, "COMMENTED"), review("author", "COMMENTED", at="2026-02-01T00:00:00Z")],
      True, "author-replied-since-my-review")
# Only the author can act on my finding, so another reviewer, a maintainer or a
# bot talking leaves the PR exactly as reviewable as it was: no re-review.
check("another reviewer's comment alone does not re-trigger",
      pr(requested_reviewers=[{"login": ME}]), [review(ME, "COMMENTED")], False,
      issue_comments=[comment("other", "2026-02-01T00:00:00Z", "LGTM")])
check("another human review after mine does not re-trigger",
      pr(requested_reviewers=[{"login": ME}]),
      [review(ME, "COMMENTED"), review("other", "CHANGES_REQUESTED", at="2026-02-01T00:00:00Z")],
      False)
check("bot comment does not re-trigger",
      pr(requested_reviewers=[{"login": ME}]), [review(ME, "COMMENTED")], False,
      issue_comments=[comment("coderabbitai[bot]", "2026-02-01T00:00:00Z", "walkthrough")])
check("maintainer comment does not re-trigger",
      pr(requested_reviewers=[{"login": ME}]), [review(ME, "CHANGES_REQUESTED")], False,
      issue_comments=[comment("maintainer", "2026-02-01T00:00:00Z", "looks fine to me")])
check("mixed: author reply among others re-triggers on the author only",
      pr(requested_reviewers=[{"login": ME}]), [review(ME, "CHANGES_REQUESTED")],
      True, "author-replied-since-my-review", expect_comments=1,
      issue_comments=[comment("other", "2026-02-01T00:00:00Z", "LGTM"),
                      comment("author", "2026-02-02T00:00:00Z", "scoped to follow-up")])
check("comment before my review -> skip",
      pr(requested_reviewers=[{"login": ME}]),
      [review(ME, "COMMENTED", at="2026-03-01T00:00:00Z")], False,
      issue_comments=[comment("author", "2026-02-01T00:00:00Z")])
check("my own later comment does not re-trigger",
      pr(requested_reviewers=[{"login": ME}]), [review(ME, "COMMENTED")], False,
      issue_comments=[comment(ME, "2026-02-01T00:00:00Z")])
check("head moved, nobody spoke -> re-review the delta",
      pr(requested_reviewers=[{"login": ME}]), [review(ME, "APPROVED", sha="old")],
      True, "head-moved-since-my-review",
      expect_changeset="old..h1")
# GitHub's Update branch (merge or rebase of the base) moves the head without
# author work: it must not trigger a review on its own.
check("head moved only by GitHub merge update -> skip",
      pr(requested_reviewers=[{"login": ME}]), [review(ME, "APPROVED", sha="old")], False,
      commits=[commit("author", "2026-01-01T00:00:00Z", sha="old"),
               github_merge_update("author", "2026-02-01T00:00:00Z", "h1", "old")])
check("head moved by merge update with a new author commit -> re-review",
      pr(requested_reviewers=[{"login": ME}]), [review(ME, "APPROVED", sha="old")],
      True, "head-moved-since-my-review", expect_changeset="old..h1",
      commits=[commit("author", "2026-01-01T00:00:00Z", sha="old"),
               commit("author", "2026-01-20T00:00:00Z", sha="new"),
               github_merge_update("author", "2026-02-01T00:00:00Z", "h1", "new")])
check("head moved only by GitHub rebase update -> skip",
      pr(requested_reviewers=[{"login": ME}]),
      [review(ME, "APPROVED", sha="old", at="2026-01-15T00:00:00Z")], False,
      commits=[rebased_commit("author", "2026-01-01T00:00:00Z",
                              "2026-02-01T00:00:00Z", "h1")],
      compares={"old": {"total_files": 1, "files": [
                    {"filename": "a.go", "status": "modified", "patch": "+x"}]},
                "h1": {"total_files": 1, "files": [
                    {"filename": "a.go", "status": "modified", "patch": "+x"}]}})
check("head moved by rebase update with new content -> re-review",
      pr(requested_reviewers=[{"login": ME}]),
      [review(ME, "APPROVED", sha="old", at="2026-01-15T00:00:00Z")],
      True, "head-moved-since-my-review", expect_changeset="old..h1",
      commits=[rebased_commit("author", "2026-01-01T00:00:00Z",
                              "2026-02-01T00:00:00Z", "h1")],
      compares={"old": {"total_files": 1, "files": [
                    {"filename": "a.go", "status": "modified", "patch": "+x"}]},
                "h1": {"total_files": 1, "files": [
                    {"filename": "a.go", "status": "modified", "patch": "+y"}]}})
check("head moved by author force-push (own committer) -> re-review",
      pr(requested_reviewers=[{"login": ME}]),
      [review(ME, "APPROVED", sha="old", at="2026-01-15T00:00:00Z")],
      True, "head-moved-since-my-review",
      commits=[commit("author", "2026-01-01T00:00:00Z", sha="h1", parents=("p0",))],
      compares={"old": {"total_files": 1, "files": [
                    {"filename": "a.go", "status": "modified", "patch": "+x"}]},
                "h1": {"total_files": 1, "files": [
                    {"filename": "a.go", "status": "modified", "patch": "+z"}]}})
# Rebase/merge updates must not bump the author's last-action time.
check("GitHub merge update commit is not author action",
      pr(requested_reviewers=[{"login": ME}]), [],
      True, "never-reviewed", expect_author_last_action=None,
      commits=[github_merge_update("author", "2026-02-03T00:00:00Z", "h1", "old")])
check("rebase rewrite uses authored date, not committer date",
      pr(requested_reviewers=[{"login": ME}]), [],
      True, "never-reviewed",
      expect_author_last_action="2026-02-03T00:00:00Z",
      commits=[rebased_commit("author", "2026-02-03T00:00:00Z",
                              "2026-02-10T00:00:00Z", "h1")])
check("changeset falls back to base..head when no merge base",
      pr(requested_reviewers=[{"login": ME}]), [], True, "never-reviewed",
      expect_changeset="b1..h1", merge_base=None)
check("author reply after my review carries the delta too",
      pr(requested_reviewers=[{"login": ME}]), [review(ME, "COMMENTED", sha="prev")],
      True, "author-replied-since-my-review",
      expect_changeset="prev..h1",
      issue_comments=[comment("author", "2026-02-01T00:00:00Z")])
check("head moved + author reply -> reply reason wins (replies lead the delta)",
      pr(requested_reviewers=[{"login": ME}]), [review(ME, "CHANGES_REQUESTED", sha="old")],
      True, "author-replied-since-my-review",
      issue_comments=[comment("author", "2026-02-01T00:00:00Z")])
check("head unchanged, nobody spoke -> skip",
      pr(requested_reviewers=[{"login": ME}]), [review(ME, "CHANGES_REQUESTED")], False)

# --- WIP title is skipped like a draft ---------------------------------------
check("WIP title is skipped like a draft",
      pr(title="WIP refactor(ingestion): consolidate helpers", requested_reviewers=[{"login": ME}]),
      [], False)
check("wip title stays skipped after author reply",
      pr(title="wip: still drafting", requested_reviewers=[{"login": ME}]),
      [review(ME, "COMMENTED")], False,
      issue_comments=[comment("author", "2026-02-01T00:00:00Z", "ready")])
check("title with wip inside a word is not WIP",
      pr(title="swipe gesture support", requested_reviewers=[{"login": ME}]),
      [review(ME, "APPROVED")], True, "author-replied-since-my-review",
      issue_comments=[comment("author", "2026-02-01T00:00:00Z", "done")])

# --- Stacked PRs: refused on the body, never merged --------------------------
check("stacked-on is emitted as a block",
      pr(requested_reviewers=[{"login": ME}],
         body="**Stacked on #20856.** The diff includes the search tools."),
      [], True, "stacked-on-pr", expect_changeset="mb1..h1")
check("stacked on the line before the summary is detected",
      pr(requested_reviewers=[{"login": ME}],
         body="Stacked on #1.\n\n### Summary\n\nAdds the tool."),
      [], True, "stacked-on-pr")
check("stacked at the end of a sentence is detected",
      pr(requested_reviewers=[{"login": ME}],
         body="This work is stacked on #12 and needs it first."),
      [], True, "stacked-on-pr")
check("stacked on top of is detected",
      pr(requested_reviewers=[{"login": ME}], body="stacked on top of #7"),
      [], True, "stacked-on-pr")
check("stacked-on already blocked on this head -> skip",
      pr(requested_reviewers=[{"login": ME}], body="Stacked on #20856."),
      [review(ME, "CHANGES_REQUESTED")], False)
check("stacked-on approved on this head is still blocked",
      pr(requested_reviewers=[{"login": ME}], body="Stacked on #20856."),
      [review(ME, "APPROVED")], True, "stacked-on-pr")
check("stacked-on with a moved head -> block again",
      pr(requested_reviewers=[{"login": ME}], body="Stacked on #20856."),
      [review(ME, "CHANGES_REQUESTED", sha="old")], True, "stacked-on-pr")
check("stacked mentioned in a comment does not block",
      pr(requested_reviewers=[{"login": ME}], body="Adds the tool."),
      [], True, "never-reviewed",
      issue_comments=[comment("author", "2026-02-01T00:00:00Z", "this was stacked on #20856")])

# --- Skips / CI gates --------------------------------------------------------
check("skip draft", pr(draft=True), [review(ME, "APPROVED")], False)
check("skip conflict", pr(mergeable=False, mergeable_state="dirty"), [], False)
check("skip merged", pr(state="closed", merged_at="2026-01-01T00:00:00Z"), [], False)
check("failing check blocks review", pr(), [], False,
      runs=[run(conclusion="failure")])
# Phase 1 reviews the diff, so a run still in flight does not hold it back.
check("pending check does not block review",
      pr(requested_reviewers=[{"login": ME}]), [], True, "never-reviewed")
check("pending check still emits changeset",
      pr(requested_reviewers=[{"login": ME}]), [], True, "never-reviewed",
      expect_changeset="mb1..h1",
      runs=[run(status="in_progress", conclusion=None)])
check("legacy status failure blocks",
      pr(), [review(ME, "APPROVED")], False,
      statuses=[{"context": "buildkite", "state": "failure", "updated_at": "2026-01-02T00:00:00Z"}])

check("author last action takes the latest author commit/comment",
      pr(requested_reviewers=[{"login": ME}]), [],
      True, "never-reviewed",
      issue_comments=[comment("author", "2026-02-01T00:00:00Z")],
      commits=[commit("author", "2026-02-03T00:00:00Z")],
      expect_author_last_action="2026-02-03T00:00:00Z")
check("another user's commit does not count as author action",
      pr(requested_reviewers=[{"login": ME}]), [],
      True, "never-reviewed",
      commits=[commit("other", "2026-02-03T00:00:00Z")],
      expect_author_last_action=None)

# --- Dispatch cooldown: defer within 1 hour of my last published comment ---
check("cooldown defers within 1 hour of my last review",
      pr(requested_reviewers=[{"login": ME}]), [review(ME, "CHANGES_REQUESTED")],
      True, "author-replied-since-my-review", expect_deferred="cooldown",
      now=utc("2026-01-01T00:30:00Z"),
      issue_comments=[comment("author", "2026-01-01T00:10:00Z", "fixed")])
check("cooldown allows dispatch at exactly 1 hour",
      pr(requested_reviewers=[{"login": ME}]), [review(ME, "CHANGES_REQUESTED")],
      True, "author-replied-since-my-review", expect_deferred=None,
      now=utc("2026-01-01T01:00:00Z"),
      issue_comments=[comment("author", "2026-01-01T00:10:00Z", "fixed")])
check("cooldown allows dispatch after more than 1 hour",
      pr(requested_reviewers=[{"login": ME}]), [review(ME, "CHANGES_REQUESTED", sha="old")],
      True, "head-moved-since-my-review", expect_deferred=None,
      now=utc("2026-01-01T01:01:00Z"))
check("author @mention within cooldown allows dispatch",
      pr(requested_reviewers=[{"login": ME}]), [review(ME, "CHANGES_REQUESTED")],
      True, "author-replied-since-my-review", expect_deferred=None,
      now=utc("2026-01-01T00:30:00Z"),
      issue_comments=[comment("author", "2026-01-01T00:10:00Z", "@me please resume")])
check("author @mention after review but before my later comment does not count",
      pr(requested_reviewers=[{"login": ME}]), [review(ME, "CHANGES_REQUESTED", sha="old")],
      True, "head-moved-since-my-review", expect_deferred="cooldown",
      now=utc("2026-01-01T00:30:00Z"),
      issue_comments=[comment("author", "2025-12-31T23:00:00Z", "@me please resume"),
                      comment(ME, "2026-01-01T00:00:00Z", "re-review note")])
check("mention of a longer login does not match",
      pr(requested_reviewers=[{"login": ME}]), [review(ME, "CHANGES_REQUESTED")],
      True, "author-replied-since-my-review", expect_deferred="cooldown",
      now=utc("2026-01-01T00:30:00Z"),
      issue_comments=[comment("author", "2026-01-08T00:10:00Z", "@me2 please resume")])
check("author inline @mention allows dispatch",
      pr(requested_reviewers=[{"login": ME}]), [review(ME, "CHANGES_REQUESTED")],
      True, "author-replied-since-my-review", expect_deferred=None,
      now=utc("2026-01-01T00:30:00Z"),
      inline_comments=[comment("author", "2026-01-01T00:10:00Z", "@me done")])
check("cooldown counts my issue comment as last published comment",
      pr(requested_reviewers=[{"login": ME}]), [review(ME, "APPROVED", sha="old")],
      True, "head-moved-since-my-review", expect_deferred="cooldown",
      now=utc("2026-01-01T02:30:00Z"),
      issue_comments=[comment(ME, "2026-01-01T02:00:00Z", "my note")])
check("never-reviewed with no published comment is not in cooldown",
      pr(requested_reviewers=[{"login": ME}]), [],
      True, "never-reviewed", expect_deferred=None,
      now=utc("2026-01-01T00:00:30Z"))

# Phase 1 text output reports the author and its last action so the
# orchestrator can apply the contributor-score deferral rule.
_ignore = re.compile(common.DEFAULT_IGNORE_CHECK)
common.api = Stub(pr(requested_reviewers=[{"login": ME}]), []).api
common._api_optional = lambda path: None
common.resolve_merge_base = lambda number, base_ref, base_sha, head_sha: "mb1"
_entry, _ = p1.screen_pr("o/r", 1, ME, _ignore)
_text = p1.render_text({"repo": "o/r", "user": ME, "generated_at": "t", "prs": [_entry]})
_render_ok = "author @author" in _text and "last-author-action" in _text
print(("PASS " if _render_ok else "FAIL ") + "Phase 1 text reports author and last action")
results.append(_render_ok)

# --- @mention parsing and cooldown display -----------------------------------
_mention_ok = (
    common.mentions_user("@me hello", ME)
    and common.mentions_user("thanks @ME!", ME)
    and common.mentions_user("@me, please", ME)
    and not common.mentions_user("@me2 hello", ME)
    and not common.mentions_user("email@me.com", ME)
    and not common.mentions_user("a@me-x", ME)
    and not common.mentions_user("no mention", ME)
)
print(("PASS " if _mention_ok else "FAIL ") + "@mention parsing is exact on the login")
results.append(_mention_ok)

common.api = Stub(
    pr(requested_reviewers=[{"login": ME}]), [review(ME, "CHANGES_REQUESTED")],
    issue_comments=[comment("author", "2026-01-01T00:10:00Z", "fixed")],
).api
common.resolve_merge_base = lambda number, base_ref, base_sha, head_sha: "mb1"
_deferred_entry, _ = p1.screen_pr(
    "o/r", 1, ME, _ignore, now=utc("2026-01-01T00:30:00Z"),
)
_deferred_text = p1.render_text(
    {"repo": "o/r", "user": ME, "generated_at": "t", "prs": [_deferred_entry]}
)
_deferred_ok = (
    _deferred_entry.get("deferred") == "cooldown"
    and _deferred_entry.get("last_published_at") == "2026-01-01T00:00:00Z"
    and _deferred_entry.get("cooldown_until") == "2026-01-01T01:00:00Z"
    and "deferred cooldown until 2026-01-01T01:00:00Z" in _deferred_text
)
print(("PASS " if _deferred_ok else "FAIL ") + "cooldown deferral carries last-published and until fields")
results.append(_deferred_ok)

# --- API call dedup and lazy reads -------------------------------------------
_ignore = re.compile(common.DEFAULT_IGNORE_CHECK)
_stub = Stub(
    pr(requested_reviewers=[{"login": ME}]), [],
    issue_comments=[comment("author", "2026-02-01T00:00:00Z", "@me fixed")],
    inline_comments=[comment("author", "2026-02-01T00:01:00Z", "inline")],
    commits=[commit("author", "2026-02-02T00:00:00Z", sha="h1")],
)
common.api = _stub.api
common._api_optional = lambda path: None
common.resolve_merge_base = lambda number, base_ref, base_sha, head_sha: "mb1"
p1.screen_pr("o/r", 1, ME, _ignore)
_issue_calls = sum(1 for c in _stub.calls if "/issues/" in c and "/comments" in c)
_inline_calls = sum(1 for c in _stub.calls if "/pulls/1/comments" in c)
_commit_calls = sum(1 for c in _stub.calls if "/pulls/1/commits" in c)
_dedup_ok = _issue_calls == 1 and _inline_calls == 1 and _commit_calls == 1
print(("PASS " if _dedup_ok else "FAIL ")
      + f"comments and commits are fetched once per screened PR (issue={_issue_calls} inline={_inline_calls} commits={_commit_calls})")
results.append(_dedup_ok)

_stub2 = Stub(
    pr(requested_reviewers=[{"login": ME}]), [],
    runs=[run(conclusion="failure")],
)
common.api = _stub2.api
p1.screen_pr("o/r", 1, ME, _ignore)
_lazy_ok = not any("/reviews" in c for c in _stub2.calls)
print(("PASS " if _lazy_ok else "FAIL ")
      + "failing check is rejected before reviews are fetched")
results.append(_lazy_ok)

print(f"\n{sum(results)}/{len(results)} passed")
sys.exit(0 if all(results) else 1)
