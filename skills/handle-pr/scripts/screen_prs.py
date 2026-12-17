#!/usr/bin/env python3
"""Deterministic Phase 1 and Phase 2 screening for the handle-pr loop.

Selection algorithm (computed, not judged):

  candidates = (open AND review-requested:me) UNION (open AND reviewed-by:me)
  drop any candidate that is a draft, has "WIP" in the title (treated like a
  draft in both phases), conflicts, or has a failing check (Phase 2 additionally
  drops a candidate with a pending check)
  Phase 1 (review) keeps a candidate when either
      - I have never left a review on it, or
      - the PR author spoke after my last review. Only the author's own words
        count: another reviewer, a maintainer or a bot talking asks the author
        to do nothing, so it is not a reason to re-review. The replies are
        returned verbatim; whether the author's reply settles my finding is left
        to the LLM, not decided here.
  Phase 2 (merge-ready) keeps a candidate when
      - its body does not declare it stacked on another PR (`stacked_on` set):
        a stacked PR carries its parent's diff, so merging it lands two PRs at
        once. Phase 1 still emits it -- the reviewer blocks it outright, which
        is how the stack gets refused. The flag is computed here from the body
        so the verdict never depends on how the diff happens to look, and
      - label `ci`, my latest state-changing review is APPROVED on the current head, and every
        check is completed with none failed or pending. Readiness is taken from
        the approval marker alone; review bodies and other people's review states
        are never parsed for "blocking findings" text.

The two phases are screened separately and never in one pass: a Phase 1 review
submits a review and may add the `ci` label — exactly the state Phase 2 keys on
— so Phase 2 is only correct once screened after the Phase 1 round has posted.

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

import argparse
import concurrent.futures
import json
import os
import re
import subprocess
import sys
import time

DEFAULT_JOBS = int(os.environ.get("JOBS", "8"))

# Check-run conclusions. Anything not in OK_CONCLUSIONS blocks; `stale` means
# the run was superseded and must not be read as a failure.
OK_CONCLUSIONS = {"success", "neutral", "skipped", "stale"}
# Legacy commit-status states (StatusContext entries).
OK_STATUS_STATES = {"success"}
PENDING_STATUS_STATES = {"pending", "expected"}
FAILED_STATUS_STATES = {"failure", "error"}

# A check name is only a gate when its latest run for the head failed. Older
# runs of the same (app, name) are reported as superseded, never as failures.
DEFAULT_IGNORE_CHECK = r"(?i)coderabbit"

# A work-in-progress PR is never a merge reminder, even if it is approved: the
# title says the author has not finished. Matched as a word so titles that merely
# contain the letters (e.g. "swipe") are not swept in.
WIP_TITLE = re.compile(r"(?i)\bwip\b")

# A PR that declares itself stacked on another PR carries that PR's diff. It is
# never merge-ready (merging it lands two PRs at once) and it is not reviewed as
# code: the declared dependency is a structural refusal, decided by the PR body
# so the verdict does not depend on how the diff looks. Matched on the body only
# -- a comment saying "stacked on #n" describes history, not this PR's shape.
STACKED_ON = re.compile(
    r"(?i)\bstacked\s+(?:on\s+top\s+of|atop|on|above)\s*:?\s*#(\d+)"
)

MAX_COMMENTS = 40
MAX_BODY_CHARS = 2000


def die(message: str) -> "NoReturn":
    print(f"screen_prs: {message}", file=sys.stderr)
    raise SystemExit(2)


def gh(args: list[str], timeout: int = 120) -> str:
    # GitHub intermittently returns 5xx on the commit status / check-runs
    # endpoints. One transient failure must not abort the whole deterministic
    # screen, so retry only server errors; real errors still die immediately.
    transient_5xx = re.compile(r"HTTP [5][0-9][0-9]")
    attempts = 0
    while True:
        try:
            proc = subprocess.run(
                ["gh", *args], capture_output=True, text=True, timeout=timeout
            )
        except FileNotFoundError:
            die("gh CLI not found on PATH")
        except subprocess.TimeoutExpired:
            die(f"`gh {' '.join(args)}` timed out")
        if proc.returncode == 0:
            return proc.stdout
        err = proc.stderr.strip()
        if attempts < 5 and transient_5xx.search(err):
            attempts += 1
            time.sleep(attempts)
            continue
        die(f"`gh {' '.join(args)}` failed: {err}")


def git(args: list[str], timeout: int = 120) -> str | None:
    """Run git in the current working copy. None means "could not answer" — a
    screening failure here degrades the changeset, it never aborts the run."""
    try:
        proc = subprocess.run(
            ["git", *args], capture_output=True, text=True, timeout=timeout
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    return proc.stdout.strip() or None


def default_resolve_merge_base(number: int, base_ref: str, base_sha: str, head_sha: str) -> str | None:
    """merge-base(base, head) in the working copy, fetching the two refs if needed.

    Screening runs inside the clone, so both commits are usually already local.
    When they are not, fetch the same two refs a reviewer worktree would and
    retry once. Returns None when the merge base cannot be established.
    """
    found = git(["merge-base", base_sha, head_sha])
    if found:
        return found
    git(["fetch", "--no-tags", "upstream", f"+refs/pull/{number}/head:refs/remotes/upstream/pr/{number}"], timeout=300)
    if base_ref:
        git(["fetch", "--no-tags", "upstream", f"+refs/heads/{base_ref}:refs/remotes/upstream/{base_ref}"], timeout=300)
    return git(["merge-base", base_sha, head_sha])


resolve_merge_base = default_resolve_merge_base


def changeset(number: int, base_ref: str, base_sha: str, head_sha: str, last_reviewed_sha: str | None) -> tuple[str, str]:
    """The exact range the reviewer must read, as `<from>..<to>`.

    Never left to the orchestrator to derive: a hand-built range is how a
    review drifts onto code the PR did not touch.

    - I reviewed this head already -> only the delta since that review.
    - I reviewed an older head -> that review's SHA up to the new head.
    - I never reviewed it -> merge-base(base, head)..head, so commits that only
      landed on the base branch are excluded. If the merge base cannot be
      resolved, fall back to base..head and say so via the second return value.
    """
    if last_reviewed_sha:
        if last_reviewed_sha == head_sha:
            return f"{head_sha}..{head_sha}", "none"
        return f"{last_reviewed_sha}..{head_sha}", "previous-review"
    start = resolve_merge_base(number, base_ref, base_sha, head_sha)
    if start:
        return f"{start}..{head_sha}", "merge-base"
    return f"{base_sha}..{head_sha}", "base"


def _page_items(page) -> list:
    if isinstance(page, list):
        return page
    if isinstance(page, dict):
        for key in ("items", "check_runs", "statuses"):
            if isinstance(page.get(key), list):
                return page[key]
    return []


def api(path: str, paginate: bool = False):
    """GET a REST path. With paginate=True every page is flattened into one list."""
    out = gh(["api", path, *(["--paginate", "--slurp"] if paginate else [])])
    data = json.loads(out) if out.strip() else None
    if not paginate:
        return data
    flat: list = []
    for page in data or []:
        flat.extend(_page_items(page))
    return flat


def resolve_repo() -> str:
    """OWNER/REPO of the repo this working directory tracks.

    `upstream` is preferred, because this loop reviews the upstream project, not
    the fork you happen to have checked out; `origin` is the fallback for a clone
    that has no upstream of its own. The name is taken from the remote URL, never
    from the directory name — the directory may be renamed (e.g. `ragflow3`).
    """
    for remote in ("upstream", "origin"):
        proc = subprocess.run(
            ["git", "remote", "get-url", remote],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if proc.returncode == 0:
            url = proc.stdout.strip()
            if not url:
                continue
            # https://github.com/o/r.git | git@github.com:o/r.git | ssh://git@github.com/o/r.git
            match = re.search(r"github\.com[:/]([^/]+)/([^/]+?)(?:\.git)?/?$", url)
            if match:
                return f"{match.group(1)}/{match.group(2)}"
            die(f"remote {remote!r} is not a github.com URL: {url!r}")
    die("no upstream or origin remote here; run from inside the repo clone")


def resolve_user() -> str:
    login = gh(["api", "user", "--jq", ".login"]).strip()
    if not login:
        die("could not resolve the authenticated user; check `gh auth status`")
    return login


# Structured fields pulled per candidate so obvious drafts/conflicts can be
# dropped without a per-PR round-trip; the authoritative re-read still happens
# for anything that survives this filter.
LIST_JSON = "number,title,url,headRefOid,isDraft,mergeable,labels,reviewRequests"


def candidate_records(repo: str, me: str) -> dict[int, dict]:
    """Union of `review-requested:me` and `reviewed-by:me`, deduplicated by number.

    Uses `gh pr list --search`, which applies the qualifier server-side and
    returns structured fields. `gh pr list` is capped by `--limit` and does not
    paginate — the repo-wide pitfall of missing low-numbered PRs — but that only
    applies when enumerating *all* open PRs; a reviewer-filtered set is small and
    bounded, so a generous limit cannot truncate it. Anything that survives here
    is still re-read from REST by `screen_pr` before it can be emitted.
    """
    records: dict[int, dict] = {}
    for qualifier in (f"review-requested:{me}", f"reviewed-by:{me}"):
        out = gh(
            [
                "pr", "list", "--repo", repo, "--state", "open",
                "--search", qualifier, "--limit", "500", "--json", LIST_JSON,
            ]
        )
        for pr in json.loads(out or "[]"):
            number = pr.get("number")
            if isinstance(number, int):
                records.setdefault(number, pr)
    return records



def _run_order(run: dict) -> tuple:
    return (run.get("started_at") or "", run.get("completed_at") or "", run.get("id") or 0)


def collect_checks(repo: str, sha: str, ignore_re: "re.Pattern[str]") -> dict:
    """Latest check run per (app, name) plus legacy status contexts.

    GitHub keeps every attempt of a re-run check on the commit, so a failure
    that a newer run of the same workflow already superseded is still in the
    payload. Grouping by (app, name) and keeping the newest run is what makes
    the verdict deterministic.
    """
    runs = api(f"repos/{repo}/commits/{sha}/check-runs?per_page=100", paginate=True)
    latest: dict[tuple, dict] = {}
    attempts: dict[tuple, int] = {}
    for run in runs:
        name = run.get("name") or ""
        if not name or ignore_re.search(name):
            continue
        key = ((run.get("app") or {}).get("slug") or "", name)
        attempts[key] = attempts.get(key, 0) + 1
        if key not in latest or _run_order(run) >= _run_order(latest[key]):
            latest[key] = run

    status = api(f"repos/{repo}/commits/{sha}/status") or {}
    for entry in status.get("statuses") or []:
        name = entry.get("context") or ""
        if not name or ignore_re.search(name):
            continue
        key = ("status-context", name)
        attempts[key] = attempts.get(key, 0) + 1
        current = latest.get(key)
        if current is None or (entry.get("updated_at") or "") >= (
            current.get("updated_at") or ""
        ):
            latest[key] = entry

    passed, failed, pending = [], [], []
    for key, item in latest.items():
        name = key[1]
        if key[0] == "status-context":
            state = (item.get("state") or "").lower()
            verdict = (
                "passed"
                if state in OK_STATUS_STATES
                else "pending"
                if state in PENDING_STATUS_STATES
                else "failed"
            )
            conclusion = state
        else:
            verdict = (
                "pending"
                if (item.get("status") or "") != "completed"
                else "passed"
                if item.get("conclusion") in OK_CONCLUSIONS
                else "failed"
            )
            conclusion = item.get("conclusion") or item.get("status") or ""
        bucket = {"passed": passed, "failed": failed, "pending": pending}[verdict]
        record = {
            "name": name,
            "conclusion": conclusion,
            "url": item.get("details_url") or item.get("target_url") or "",
        }
        if attempts.get(key, 1) > 1:
            record["superseded_runs"] = attempts[key] - 1
        bucket.append(record)

    return {
        "total": len(passed) + len(failed) + len(pending),
        "passed": passed,
        "failed": failed,
        "pending": pending,
    }


def author_replies_since(
    repo: str, number: int, me: str, my_last_at: str, reviews: list[dict], author: str
) -> list[dict]:
    """What the PR author said after my last review — issue comments, inline
    review comments, and the author's own review. Returned raw; the LLM judges
    whether the reply settles my finding.

    Only the author is collected, always: the author is the one participant who
    can act on a review finding, so a maintainer, another reviewer or a bot
    talking leaves the PR exactly as reviewable as it was. That is a rule of the
    screen, not a knob — a round that also collected outside voices re-opens PRs
    whose author has said nothing and never closes them."""
    events: list[dict] = []
    for comment in api(f"repos/{repo}/issues/{number}/comments", paginate=True):
        if (comment.get("created_at") or "") > my_last_at:
            events.append(
                {
                    "kind": "issue-comment",
                    "author": (comment.get("user") or {}).get("login") or "",
                    "at": comment.get("created_at") or "",
                    "url": comment.get("html_url") or "",
                    "body": comment.get("body") or "",
                }
            )
    for comment in api(f"repos/{repo}/pulls/{number}/comments", paginate=True):
        if (comment.get("created_at") or "") > my_last_at:
            events.append(
                {
                    "kind": "inline-comment",
                    "author": (comment.get("user") or {}).get("login") or "",
                    "at": comment.get("created_at") or "",
                    "url": comment.get("html_url") or "",
                    "path": comment.get("path") or "",
                    "body": comment.get("body") or "",
                }
            )
    for review in reviews:
        if (review.get("submitted_at") or "") > my_last_at:
            events.append(
                {
                    "kind": "review",
                    "author": (review.get("user") or {}).get("login") or "",
                    "state": (review.get("state") or "").upper(),
                    "at": review.get("submitted_at") or "",
                    "url": review.get("html_url") or "",
                    "body": review.get("body") or "",
                }
            )

    events = [e for e in events if e["author"] == author and e["author"] != me]
    events.sort(key=lambda e: e["at"])
    for event in events[:MAX_COMMENTS]:
        if len(event["body"]) > MAX_BODY_CHARS:
            event["body"] = event["body"][:MAX_BODY_CHARS] + "…"
    return events[:MAX_COMMENTS]


def fetch_pr(repo: str, number: int) -> dict:
    pr = api(f"repos/{repo}/pulls/{number}")
    # GitHub computes mergeability lazily; the first read can return null.
    for _ in range(3):
        if pr.get("mergeable") is not None:
            break
        time.sleep(2)
        pr = api(f"repos/{repo}/pulls/{number}")
    return pr


def base_entry(pr: dict) -> dict:
    body = pr.get("body") or ""
    stacked = STACKED_ON.search(body)
    return {
        "number": pr.get("number"),
        "title": pr.get("title") or "",
        "url": pr.get("html_url") or "",
        "author": (pr.get("user") or {}).get("login") or "",
        "head_sha": ((pr.get("head") or {}).get("sha")) or "",
        "base_ref": ((pr.get("base") or {}).get("ref")) or "",
        "base_sha": ((pr.get("base") or {}).get("sha")) or "",
        "labels": [label.get("name") for label in pr.get("labels") or [] if label.get("name")],
        "stacked_on": int(stacked.group(1)) if stacked else None,
    }


def gate_reason(checks: dict, phase: str) -> str:
    """CI gate per phase. A failing check always blocks. A pending check only
    blocks Phase 2 (merge-ready): Phase 1 reviews the diff, which a run still in
    flight cannot change, so a pending check is not a reason to skip a review."""
    if checks["failed"]:
        return "failing check: " + ", ".join(c["name"] for c in checks["failed"])
    if phase == "2" and checks["pending"]:
        return "pending check: " + ", ".join(c["name"] for c in checks["pending"])
    return ""


def screen_pr(
    repo: str, number: int, me: str, ignore_re: "re.Pattern[str]", phase: str,
    candidate: dict | None = None,
) -> tuple[dict | None, str]:
    """Return (entry, skip_reason) for one candidate under the requested phase.

    `candidate` is the row from `gh pr list`. A confirmed draft/WIP title or
    conflict there is cheap proof, so those PRs are dropped without any further
    call; anything else still needs the authoritative REST re-read before it can
    be emitted.
    """
    if candidate is not None:
        if candidate.get("isDraft") or WIP_TITLE.search(candidate.get("title") or ""):
            return None, "draft or WIP in title"
        if candidate.get("mergeable") == "CONFLICTING":
            return None, "conflicting"

    pr = fetch_pr(repo, number)

    state = (pr.get("state") or "").lower()
    if state != "open":
        return None, f"state={state}"
    if pr.get("merged_at"):
        return None, "merged"
    if pr.get("draft"):
        return None, "draft"
    if WIP_TITLE.search(pr.get("title") or ""):
        return None, "WIP in title"
    if pr.get("mergeable") is not True:
        return None, f"mergeable={pr.get('mergeable')}/{pr.get('mergeable_state')}"

    entry = base_entry(pr)
    reviews = api(f"repos/{repo}/pulls/{number}/reviews", paginate=True)
    mine = sorted(
        [r for r in reviews if (r.get("user") or {}).get("login") == me],
        key=lambda r: r.get("submitted_at") or "",
    )
    checks = collect_checks(repo, entry["head_sha"], ignore_re)

    if phase == "1":
        return phase1_entry(repo, pr, entry, me, reviews, mine, checks)
    return phase2_entry(repo, pr, entry, me, reviews, mine, checks)


def phase1_entry(
    repo: str, pr: dict, entry: dict, me: str, reviews: list[dict], mine: list[dict], checks: dict
) -> tuple[dict | None, str]:
    reason = gate_reason(checks, "1")
    if reason:
        return None, reason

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
        return {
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
        }, ""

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
            repo, pr.get("number"), me, "", reviews, entry["author"]
        )
        return {
            **entry,
            "reason": "never-reviewed",
            "last_reviewed_sha": None,
            "last_reviewed_at": None,
            "changeset": review_range,
            "changeset_from": range_from,
            "unreviewed_comments": others,
            "checks": checks,
        }, ""

    last = mine[-1]
    my_last_at = last.get("submitted_at") or ""
    last_sha = last.get("commit_id")
    review_range, range_from = changeset(
        pr.get("number"), entry["base_ref"], entry["base_sha"], entry["head_sha"], last_sha
    )
    others = author_replies_since(
        repo, pr.get("number"), me, my_last_at, reviews, entry["author"]
    )
    if others:
        return {
            **entry,
            "reason": "author-replied-since-my-review",
            "last_reviewed_sha": last_sha,
            "last_reviewed_at": my_last_at,
            "last_review_state": last.get("state"),
            "changeset": review_range,
            "changeset_from": range_from,
            "unreviewed_comments": others,
            "checks": checks,
        }, ""

    # The head moved past the commit I reviewed: the author pushed something
    # new, so the delta needs a fresh review even if nobody spoke.
    if (last_sha or "") != entry["head_sha"]:
        return {
            **entry,
            "reason": "head-moved-since-my-review",
            "last_reviewed_sha": last_sha,
            "last_reviewed_at": my_last_at,
            "last_review_state": last.get("state"),
            "changeset": review_range,
            "changeset_from": range_from,
            "unreviewed_comments": [],
            "checks": checks,
        }, ""
    return None, "reviewed, nothing said since"


def phase2_entry(
    repo: str, pr: dict, entry: dict, me: str, reviews: list[dict], mine: list[dict], checks: dict
) -> tuple[dict | None, str]:
    """Merge-readiness is read from the approval marker alone.

    Review bodies are never parsed for "blocking findings" text — mine or anyone
    else's. COMMENTED reviews do not change approval state, so they are ignored
    when selecting the latest state-changing review. A later APPROVED or
    CHANGES_REQUESTED review on the current head determines readiness.
    """
    if entry.get("stacked_on"):
        return None, f"stacked on #{entry['stacked_on']}"
    if "ci" not in entry["labels"]:
        return None, "missing ci label"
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

    reason = gate_reason(checks, "2")
    if reason:
        return None, reason
    if checks["total"] == 0:
        return None, "no checks reported"

    return {**entry, "approved_at": last.get("submitted_at"), "checks": checks}, ""


PHASE_TITLES = {"1": "Phase 1 (review)", "2": "Phase 2 (merge-ready)"}


def render_text(result: dict) -> str:
    phase = result["phase"]
    entries = result.get("prs") or []
    title = PHASE_TITLES[phase]
    lines = [f"repo {result['repo']}  user {result['user']}  {title}  {result['generated_at']}",
             f"{title}: {len(entries)}"]
    for item in entries:
        checks = item["checks"]
        check_line = (
            f"checks {len(checks['passed'])} ok / {len(checks['failed'])} failed"
            f" / {len(checks['pending'])} pending"
        )
        if phase == "1":
            extra = {
                "author-replied-since-my-review": f"  author replies {len(item['unreviewed_comments'])}",
                "head-moved-since-my-review": f"  head moved since {str(item['last_reviewed_sha'])[:9]}",
                "never-reviewed": "  (never reviewed)",
            }[item["reason"]]
            lines.append(f"  #{item['number']}  {item['title']}  [{item['reason']}]{extra}")
            lines.append(f"    changeset {item['changeset']}  (from {item['changeset_from']})")
        else:
            lines.append(f"  #{item['number']}  {item['title']}  [approved {item['approved_at']}]")
        lines.append(f"    {item['url']}")
        lines.append(f"    head {item['head_sha'][:9]}  {check_line}")
    return "\n".join(lines).rstrip() + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Screen GitHub PRs into one phase list: 1 (review) or 2 (merge-ready). "
            "The repository comes from the working directory (upstream, else origin "
            "remote) and the account from the authenticated gh session."
        )
    )
    parser.add_argument(
        "--phase",
        choices=("1", "2"),
        required=True,
        help=(
            "1 = PRs needing review; 2 = merge-ready PRs. No combined run: a Phase 1 "
            "review changes the state Phase 2 reads, so screen each phase separately."
        ),
    )
    parser.add_argument("--format", choices=("json", "text"), default="json")
    parser.add_argument(
        "--ignore-check",
        default=DEFAULT_IGNORE_CHECK,
        help="regex of check names/contexts that are not CI gates (default: %(default)s)",
    )
    parser.add_argument(
        "--jobs", type=int, default=DEFAULT_JOBS, help="concurrent PR reads (default: %(default)s)"
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="print per-PR skip reasons to stderr (never include these in user-facing output)",
    )
    args = parser.parse_args()

    if args.jobs < 1:
        die("--jobs must be >= 1")

    repo = resolve_repo()
    me = resolve_user()
    ignore_re = re.compile(args.ignore_check)

    records = candidate_records(repo, me)
    numbers = sorted(records)
    results: dict[int, tuple[dict | None, str]] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
        futures = {
            pool.submit(
                screen_pr, repo, number, me, ignore_re, args.phase, records[number]
            ): number
            for number in numbers
        }
        for future in concurrent.futures.as_completed(futures):
            results[futures[future]] = future.result()

    prs = []
    for number in numbers:
        entry, reason = results.get(number, (None, "no result"))
        if args.debug and reason:
            print(f"#{number} skipped: {reason}", file=sys.stderr)
        if entry:
            prs.append(entry)

    result = {
        "repo": repo,
        "user": me,
        "phase": args.phase,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "candidates": len(numbers),
        "prs": prs,
    }

    if args.format == "text":
        sys.stdout.write(render_text(result))
    else:
        print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
