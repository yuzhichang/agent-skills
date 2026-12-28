#!/usr/bin/env python3
"""Unit tests for score_contributors.py rules (no network)."""

import datetime as dt
import json
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import score_contributors as sc  # noqa: E402

NOW = dt.datetime(2026, 12, 21, 12, 0, tzinfo=dt.timezone.utc)
MAINT = ["maint"]


def pr(number, author="alice", created="2026-12-20T00:00:00Z", **kw):
    data = {
        "number": number,
        "title": "t",
        "url": f"https://github.com/o/r/pull/{number}",
        "state": "OPEN",
        "merged": False,
        "mergedAt": None,
        "createdAt": created,
        "mergeable": "MERGEABLE",
        "author": {"login": author},
        "body": "",
        "closingIssuesReferences": {"nodes": []},
        "comments": {"nodes": []},
        "reviews": {"nodes": []},
        "commits": {"nodes": []},
    }
    data.update(kw)
    return data


def comment(actor, at, body="", assoc="MEMBER"):
    return {
        "author": {"login": actor},
        "authorAssociation": assoc,
        "createdAt": at,
        "body": body,
    }


def by_author(result, author):
    return next(c for c in result["contributors"] if c["author"] == author)


# merged +1
r = sc.compute_scores({"1": pr(1, merged=True, state="CLOSED")}, {}, MAINT, NOW, 7, 14, 5, "o/r")
assert by_author(r, "alice")["score"] == 1

# more than 5 PRs in one UTC day: every PR that day -1
details = {
    str(n): pr(n, created=f"2026-12-20T0{n}:00:00Z") for n in range(6, 12)
}
r = sc.compute_scores(details, {}, MAINT, NOW, 7, 14, 5, "o/r")
assert by_author(r, "alice")["score"] == -6
assert by_author(r, "alice")["deductions"]["burst"] == 6

# duplicate issue: current PR links #10, smaller PR 100 links #10
cur = pr(
    101,
    closingIssuesReferences={"nodes": [{"number": 10, "repository": {"nameWithOwner": "o/r"}}]},
    body="Fixes #10",
)
refs = {
    "10": [
        {"number": 100, "createdAt": "2026-12-01T00:00:00Z", "state": "MERGED", "merged": True, "closes_issue": True},
        {"number": 101, "createdAt": "2026-12-20T00:00:00Z", "state": "OPEN", "merged": False, "closes_issue": True},
    ]
}
r = sc.compute_scores({"101": cur}, refs, MAINT, NOW, 7, 14, 5, "o/r")
assert by_author(r, "alice")["score"] == -1
assert by_author(r, "alice")["deductions"]["duplicate"] == 1

# late conflict response: maintainer asks, author commits 8 days later -> -1
late = pr(
    201,
    comments={"nodes": [comment("maint", "2026-12-01T00:00:00Z", "Please resolve the conflicts promptly.")]},
    commits={"nodes": [{"commit": {"committedDate": "2026-12-09T00:00:00Z", "author": {"user": {"login": "alice"}}}}]},
)
r = sc.compute_scores({"201": late}, {}, MAINT, NOW, 7, 14, 5, "o/r")
assert by_author(r, "alice")["score"] == -1

# timely response within 7 days -> no penalty
timely = pr(
    202,
    comments={"nodes": [comment("maint", "2026-12-01T00:00:00Z", "@alice would you please fix the CI error?")]},
    commits={"nodes": [{"commit": {"committedDate": "2026-12-03T00:00:00Z", "author": {"user": {"login": "alice"}}}}]},
)
r = sc.compute_scores({"202": timely}, {}, MAINT, NOW, 7, 14, 5, "o/r")
assert by_author(r, "alice")["score"] == 0

# org member association without write permission is not a maintainer
org_only = pr(
    204,
    comments={"nodes": [comment("orgmember", "2026-12-01T00:00:00Z",
                                "Please fix the CI error promptly.", assoc="MEMBER")]},
    commits={"nodes": [{"commit": {"committedDate": "2026-12-12T00:00:00Z", "author": {"user": {"login": "alice"}}}}]},
)
r = sc.compute_scores({"204": org_only}, {}, MAINT, NOW, 7, 14, 5, "o/r")
assert by_author(r, "alice")["score"] == 0
assert not sc.is_maintainer("orgmember", set(MAINT))
assert sc.is_maintainer("maint", set(MAINT))

# open conflicting PR stale >14 days -> -1
stale = pr(203, mergeable="CONFLICTING", createdAt="2026-11-01T00:00:00Z")
r = sc.compute_scores({"203": stale}, {}, MAINT, NOW, 7, 14, 5, "o/r")
assert by_author(r, "alice")["score"] == -1

# --- cache structure: PR information + contributor -> score mapping -----------
with tempfile.TemporaryDirectory() as tmp:
    cache_path = Path(tmp) / "scores.json"
    now = dt.datetime(2026, 12, 21, 6, 0, tzinfo=dt.timezone.utc)
    cutoff = now - dt.timedelta(days=30)
    args = SimpleNamespace(
        repo="o/r", cache=str(cache_path), cache_ttl=7 * 24 * 3600, refresh=False,
        jobs=1, batch_size=20, response_days=7, conflict_days=14, burst_threshold=5,
        days=30,
    )
    cached_pr = pr(1, merged=True, state="CLOSED", created="2026-12-20T00:00:00Z")
    cached_scores = sc.compute_scores(
        {"1": cached_pr}, {}, [], now, 7, 14, 5, "o/r"
    )
    seeded = {
        "repo": "o/r",
        "fetched_at": "2026-12-21T00:00:00Z",
        "window_start": "2026-11-21T00:00:00Z",
        "window_end": "2026-12-21T00:00:00Z",
        "days": 30,
        "rules": cached_scores["rules"],
        "maintainers": [],
        "issue_refs": {},
        "prs": {"1": cached_pr},
        "scores": cached_scores["scores"],
        "contributors": cached_scores["contributors"],
    }
    cache_path.write_text(json.dumps(seeded))

    def boom(*_args, **_kwargs):
        raise AssertionError("fresh cache must not call GitHub fetchers")

    saved = (sc.search_prs, sc.fetch_details, sc.fetch_issue_refs, sc.fetch_write_maintainers)
    sc.search_prs = sc.fetch_details = sc.fetch_issue_refs = sc.fetch_write_maintainers = boom
    try:
        fresh = sc.load_or_refresh(args, cutoff, now)
        assert fresh["scores"] == {"alice": 1}
        assert fresh["contributors"] == cached_scores["contributors"]

        # Expired score cache: completed PR 1 is reused; open PR 2 and new
        # completed PR 3 are fetched. Only completed PRs go into the `prs` cache.
        seeded["fetched_at"] = "2026-12-01T00:00:00Z"
        seeded["window_start"] = "2026-11-01T00:00:00Z"
        seeded["window_end"] = "2026-12-10T00:00:00Z"
        seeded["scores"] = {}
        seeded["contributors"] = []
        cache_path.write_text(json.dumps(seeded))

        def fake_search(repo, start, end):
            calls["search"] = (start, end)
            return {
                1: {"number": 1},
                2: {"number": 2},
                3: {"number": 3},
            }

        calls = {}

        def fake_details(repo, numbers, jobs, batch_size):
            calls["details"] = list(numbers)
            return {
                "2": pr(2, author="bob", state="OPEN", created="2026-12-20T00:00:00Z"),
                "3": pr(3, author="carol", state="CLOSED", created="2026-12-19T00:00:00Z"),
            }

        sc.search_prs = fake_search
        sc.fetch_details = fake_details
        sc.fetch_issue_refs = lambda repo, issues, jobs: {}
        sc.fetch_write_maintainers = lambda repo: []
        recomputed = sc.load_or_refresh(args, cutoff, now)
        assert calls["search"] == (cutoff, now), calls
        assert calls["details"] == [2, 3], calls
        assert recomputed["scores"] == {"alice": 1, "bob": 0, "carol": 0}
        cache_after = json.loads(cache_path.read_text())
        assert set(cache_after["prs"]) == {"1", "3"}, cache_after["prs"].keys()
        assert cache_after["scores"] == recomputed["scores"]
        assert cache_after["contributors"] == recomputed["contributors"]
        assert cache_after["fetched_at"] == "2026-12-21T06:00:00Z"
        assert set(sc.cached_completed_prs({
            "prs": {
                "1": pr(1, state="OPEN"),
                "2": pr(2, state="CLOSED"),
            }
        })) == {"2"}
    finally:
        (sc.search_prs, sc.fetch_details, sc.fetch_issue_refs, sc.fetch_write_maintainers) = saved

print("PASS test_score_contributors")
