#!/usr/bin/env python3
"""Unit tests for score_contributors.py rules (no network)."""

import datetime as dt
import os
import sys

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

# open conflicting PR stale >14 days -> -1
stale = pr(203, mergeable="CONFLICTING", createdAt="2026-11-01T00:00:00Z")
r = sc.compute_scores({"203": stale}, {}, MAINT, NOW, 7, 14, 5, "o/r")
assert by_author(r, "alice")["score"] == -1

print("PASS test_score_contributors")
