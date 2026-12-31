#!/usr/bin/env python3
"""Decision-matrix tests for screen_merge_ready_prs.py. No network, no gh calls.

    python3 scripts/test_screen_merge_ready_prs.py
"""

import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import screen_common as common  # noqa: E402
import screen_merge_ready_prs as p2  # noqa: E402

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
        "id": 1,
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
        self.calls = []

    def api(self, path, paginate=False):
        self.calls.append(path)
        raw = path.split("?", 1)[0]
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
        return self.pr_data


results = []


def check(name, pr_data, reviews, expect, expect_reason=None, repo="o/r", **kw):
    ignore = re.compile(common.DEFAULT_IGNORE_CHECK)
    common.api = Stub(pr_data, reviews, **kw).api
    common.resolve_merge_base = lambda number, base_ref, base_sha, head_sha: "mb1"
    entry, skip_reason = p2.screen_pr(repo, 1, ME, ignore)
    ok = bool(entry) == expect
    if ok and expect_reason is not None:
        ok = (entry["reason"] if entry else skip_reason) == expect_reason
    detail = "" if ok else (
        f"  (got p2={bool(entry)} reason={(entry or {}).get('reason') or skip_reason})"
    )
    print(("PASS " if ok else "FAIL ") + name + detail)
    results.append(ok)


check("honest happy path", pr(), [review(ME, "APPROVED")], True)
check("without ci label", pr(labels=[]), [review(ME, "APPROVED")], False)
check("not approved by me", pr(), [review(ME, "COMMENTED")], False)
check("comment after approval does not revoke readiness", pr(), [
      review(ME, "APPROVED"),
      review(ME, "COMMENTED", at="2026-01-02T00:00:00Z"),
      ], True)
check("later changes-requested blocks after comment", pr(), [
      review(ME, "APPROVED"),
      review(ME, "COMMENTED", at="2026-01-02T00:00:00Z"),
      review(ME, "CHANGES_REQUESTED", at="2026-01-03T00:00:00Z"),
      ], False)
check("approval on older sha", pr(), [review(ME, "APPROVED", sha="old")], False,
      "no state-changing review on current head")
check("pending check blocks",
      pr(), [review(ME, "APPROVED")], False,
      runs=[run(status="in_progress", conclusion=None)])
check("superseded failure is not a gate",
      pr(), [review(ME, "APPROVED")], True,
      runs=[run(conclusion="failure"), run(conclusion="success", started="2026-01-02T00:00:00Z")])
check("latest failure blocks",
      pr(), [review(ME, "APPROVED")], False,
      runs=[run(conclusion="success"), run(conclusion="failure", started="2026-01-02T00:00:00Z")])
check("another human's changes-requested blocks",
      pr(), [review(ME, "APPROVED"), review("other", "CHANGES_REQUESTED")], False,
      "another reviewer requested changes: other")
check("other reviewer's later approval clears request", pr(), [
      review("other", "CHANGES_REQUESTED", at="2026-01-01T00:00:00Z"),
      review("other", "APPROVED", at="2026-01-02T00:00:00Z"),
      review(ME, "APPROVED", at="2026-01-03T00:00:00Z"),
      ], True)
check("enterprise merge_oss_ci label qualifies",
      pr(labels=[{"name": "merge_oss_ci"}]), [review(ME, "APPROVED")], True,
      repo="infiniflow-ai/ragflow_enterprise")
check("enterprise missing both labels blocks",
      pr(labels=[]), [review(ME, "APPROVED")], False,
      "missing ci/merge_oss_ci label", repo="infiniflow-ai/ragflow_enterprise")
check("ignores changes-requested on an older sha",
      pr(), [review(ME, "APPROVED"),
             review("other", "CHANGES_REQUESTED", sha="old", at="2026-01-01T00:00:00Z")],
      True)
check("ignores bot changes-requested",
      pr(), [review(ME, "APPROVED"), review("bot", "CHANGES_REQUESTED", bot=True)], True)
check("does not parse my review text for blockers",
      pr(), [review(ME, "APPROVED", body="### P1 - bug\nblocking findings")], True)
check("does not parse my inline comments for blockers",
      pr(), [review(ME, "APPROVED")], True,
      inline_comments=[comment(ME, "2026-01-02T00:00:00Z", "P0: data loss")])
check("clean text passes",
      pr(), [review(ME, "APPROVED", body="No blocking findings.")], True)
check("WIP title is not merge-ready",
      pr(title="WIP refactor(ingestion): consolidate helpers"), [review(ME, "APPROVED")],
      False)
check("wip title is case-insensitive",
      pr(title="wip: still drafting"), [review(ME, "APPROVED")], False)
check("title with wip inside a word is not WIP",
      pr(title="swipe gesture support"), [review(ME, "APPROVED")], True)
check("CE in title is skipped",
      pr(title="feat: add CE connector"), [review(ME, "APPROVED")], False,
      "title contains CE")
check("bracketed CE is skipped",
      pr(title="fix: parser [CE]"), [review(ME, "APPROVED")], False,
      "title contains CE")
check("EE in title is skipped",
      pr(title="feat: enterprise EE connector"), [review(ME, "APPROVED")], False,
      "title contains EE")
check("lowercase ce token is skipped",
      pr(title="fix: ce parser"), [review(ME, "APPROVED")], False,
      "title contains CE")
check("ce inside a word is not skipped",
      pr(title="fix: device source selection"), [review(ME, "APPROVED")], True)
check("ee inside a word is not skipped",
      pr(title="fix: employee settings"), [review(ME, "APPROVED")], True)
check("oss_changes_ci label is skipped",
      pr(labels=[{"name": "ci"}, {"name": "oss_changes_ci"}]),
      [review(ME, "APPROVED")], False, "labeled oss_changes_ci")
check("stacked-on is never a merge reminder",
      pr(body="Stacked on #20856. Until that merges, this diff includes it."),
      [review(ME, "APPROVED")], False,
      "stacked on #20856")
check("stack in the title alone does not block",
      pr(title="feat: add tool (stacked on #20856)", body="Adds the tool."),
      [review(ME, "APPROVED")], True)
check("skip draft", pr(draft=True), [review(ME, "APPROVED")], False)
check("skip conflict", pr(mergeable=False, mergeable_state="dirty"), [review(ME, "APPROVED")], False)
check("skip merged", pr(state="closed", merged_at="2026-01-01T00:00:00Z"),
      [review(ME, "APPROVED")], False)
check("ignore coderabbit status context",
      pr(), [review(ME, "APPROVED")], True,
      statuses=[{"context": "CodeRabbit", "state": "failure", "updated_at": "2026-01-02T00:00:00Z"}])
check("legacy status failure blocks",
      pr(), [review(ME, "APPROVED")], False,
      statuses=[{"context": "buildkite", "state": "failure", "updated_at": "2026-01-02T00:00:00Z"}])

# --- API call reductions ------------------------------------------------------
_ignore = re.compile(common.DEFAULT_IGNORE_CHECK)
_stub = Stub(pr(labels=[]), [review(ME, "APPROVED")])
common.api = _stub.api
p2.screen_pr("o/r", 1, ME, _ignore)
_lazy_ok = not any(
    "check-runs" in c or c.endswith("/status") or "/reviews" in c
    for c in _stub.calls
)
print(("PASS " if _lazy_ok else "FAIL ")
      + "missing ci label is rejected before review and check reads")
results.append(_lazy_ok)

_stub2 = Stub(pr(), [review("other", "CHANGES_REQUESTED")])
common.api = _stub2.api
p2.screen_pr("o/r", 1, ME, _ignore)
_lazy_ok2 = not any("check-runs" in c or c.endswith("/status") for c in _stub2.calls)
print(("PASS " if _lazy_ok2 else "FAIL ")
      + "review gate rejects before check reads")
results.append(_lazy_ok2)

_searches = []
_orig_gh = common.gh
common.gh = lambda args: (_searches.append(args), "[]")[1]
try:
    common.candidate_records("o/r", ME, ("reviewed-by",))
finally:
    common.gh = _orig_gh
_scope_ok = (
    len(_searches) == 1
    and "reviewed-by:me" in _searches[0]
    and not any("review-requested" in a for a in _searches[0])
)
print(("PASS " if _scope_ok else "FAIL ")
      + "Phase 2 candidate search uses reviewed-by only")
results.append(_scope_ok)

# --- Merge reminder size reporting -------------------------------------------
_stub = Stub(
    pr(changed_files=4, additions=12, deletions=3),
    [review(ME, "APPROVED")],
)
common.api = _stub.api
common.resolve_merge_base = lambda number, base_ref, base_sha, head_sha: "mb1"
_size_entry, _ = p2.screen_pr("o/r", 1, ME, re.compile(common.DEFAULT_IGNORE_CHECK))
_size_ok = bool(_size_entry) and (
    _size_entry.get("changed_files") == 4
    and _size_entry.get("additions") == 12
    and _size_entry.get("deletions") == 3
)
_size_text = p2.render_text({
    "repo": "o/r", "user": ME, "generated_at": "t",
    "prs": [_size_entry] if _size_entry else [],
})
_size_ok = _size_ok and "files 4" in _size_text and "lines +12 -3 (total 15)" in _size_text
print(("PASS " if _size_ok else "FAIL ") + "merge reminder reports changed files and line counts")
results.append(_size_ok)

print(f"\n{sum(results)}/{len(results)} passed")
sys.exit(0 if all(results) else 1)
