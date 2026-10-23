#!/usr/bin/env python3
"""Deterministic Phase 1 and Phase 2 screening for the handle-pr loop.

Selection algorithm (computed, not judged):

  candidates = (open AND review-requested:me) UNION (open AND reviewed-by:me)
  drop any candidate that is a draft, conflicts, or has a failing / pending check
  Phase 1 (review) keeps a candidate when either
      - I have never left a review on it, or
      - someone else commented after my last review. The raw comments are
        returned verbatim; whether they are an objection or a question is left
        to the LLM, not decided here.
  Phase 2 (merge-ready) keeps a candidate when
      - label `ci`, my latest review is APPROVED on the current head, no other
        human has CHANGES_REQUESTED on the current head (an older-commit
        objection is stale once the head moved and later approvals landed), my
        own text carries no blocker, and every check is completed with none
        failed or pending.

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

# Blockers in my own review text stop Phase 2; "No blocking findings." is clean.
BLOCKER_RE = re.compile(
    r"(?i)(?<![A-Za-z0-9])(?:P0|P1|critical|blocker)(?![A-Za-z0-9])"
    r"|severity[^A-Za-z0-9]{0,4}(?:high|major)"
)

MAX_COMMENTS = 40
MAX_BODY_CHARS = 2000


def die(message: str) -> "NoReturn":
    print(f"screen_prs: {message}", file=sys.stderr)
    raise SystemExit(2)


def gh(args: list[str], timeout: int = 120) -> str:
    try:
        proc = subprocess.run(
            ["gh", *args], capture_output=True, text=True, timeout=timeout
        )
    except FileNotFoundError:
        die("gh CLI not found on PATH")
    except subprocess.TimeoutExpired:
        die(f"`gh {' '.join(args)}` timed out")
    if proc.returncode != 0:
        die(f"`gh {' '.join(args)}` failed: {proc.stderr.strip()}")
    return proc.stdout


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


def latest_human_reviews(reviews: list[dict]) -> dict[str, dict]:
    """Per non-bot user, their most recent review state and the commit it targeted."""
    latest: dict[str, dict] = {}
    for review in sorted(reviews, key=lambda r: r.get("submitted_at") or ""):
        user = review.get("user") or {}
        login = user.get("login")
        if login and user.get("type") != "Bot":
            latest[login] = {
                "state": (review.get("state") or "").upper(),
                "commit_id": review.get("commit_id") or "",
            }
    return latest


def comments_since(
    repo: str, number: int, me: str, my_last_at: str, reviews: list[dict]
) -> list[dict]:
    """Everything anyone else said after my last review — issue comments, inline
    review comments, and other humans' reviews. Returned raw; the LLM judges
    whether any of it is an objection or a question."""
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
        login = (review.get("user") or {}).get("login") or ""
        if login != me and (review.get("submitted_at") or "") > my_last_at:
            events.append(
                {
                    "kind": "review",
                    "author": login,
                    "state": (review.get("state") or "").upper(),
                    "at": review.get("submitted_at") or "",
                    "url": review.get("html_url") or "",
                    "body": review.get("body") or "",
                }
            )

    events = [e for e in events if e["author"] != me]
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
    return {
        "number": pr.get("number"),
        "title": pr.get("title") or "",
        "url": pr.get("html_url") or "",
        "author": (pr.get("user") or {}).get("login") or "",
        "head_sha": ((pr.get("head") or {}).get("sha")) or "",
        "base_ref": ((pr.get("base") or {}).get("ref")) or "",
        "labels": [label.get("name") for label in pr.get("labels") or [] if label.get("name")],
    }


def gate_reason(checks: dict) -> str:
    """Shared CI gate for both phases: a failing or pending check blocks. Phase 1
    requires green checks too, so a run in flight is left for the next round."""
    if checks["failed"]:
        return "failing check: " + ", ".join(c["name"] for c in checks["failed"])
    if checks["pending"]:
        return "pending check: " + ", ".join(c["name"] for c in checks["pending"])
    return ""


def screen_pr(
    repo: str, number: int, me: str, ignore_re: "re.Pattern[str]", phase: str,
    candidate: dict | None = None,
) -> tuple[dict | None, str]:
    """Return (entry, skip_reason) for one candidate under the requested phase.

    `candidate` is the row from `gh pr list`. A confirmed draft/conflict there is
    cheap proof, so those PRs are dropped without any further call; anything else
    still needs the authoritative REST re-read before it can be emitted.
    """
    if candidate is not None:
        if candidate.get("isDraft"):
            return None, "draft"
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
    reason = gate_reason(checks)
    if reason:
        return None, reason

    # I have never reviewed it: the candidate set means I am a requested reviewer.
    if not mine:
        return {
            **entry,
            "reason": "never-reviewed",
            "last_reviewed_sha": None,
            "last_reviewed_at": None,
            "unreviewed_comments": [],
            "checks": checks,
        }, ""

    last = mine[-1]
    my_last_at = last.get("submitted_at") or ""
    others = comments_since(repo, pr.get("number"), me, my_last_at, reviews)
    if others:
        return {
            **entry,
            "reason": "comments-since-my-review",
            "last_reviewed_sha": last.get("commit_id"),
            "last_reviewed_at": my_last_at,
            "last_review_state": last.get("state"),
            "unreviewed_comments": others,
            "checks": checks,
        }, ""
    return None, "reviewed, nothing said since"


def phase2_entry(
    repo: str, pr: dict, entry: dict, me: str, reviews: list[dict], mine: list[dict], checks: dict
) -> tuple[dict | None, str]:
    if "ci" not in entry["labels"]:
        return None, "missing ci label"
    if not mine:
        return None, "no review from me"
    last = mine[-1]
    if last.get("state") != "APPROVED":
        return None, f"my latest review is {last.get('state')}, not APPROVED"
    if last.get("commit_id") != entry["head_sha"]:
        return None, f"approval on {last.get('commit_id')} != head"

    reason = gate_reason(checks)
    if reason:
        return None, reason
    if checks["total"] == 0:
        return None, "no checks reported"

    comments = api(f"repos/{repo}/pulls/{pr.get('number')}/comments", paginate=True)
    texts = [r.get("body") or "" for r in mine]
    texts += [c.get("body") or "" for c in comments if (c.get("user") or {}).get("login") == me]
    if any(BLOCKER_RE.search(text) for text in texts):
        return None, "my own review text still carries a blocker"

    # A changes-requested review only blocks while it targets the commit being
    # merged. Reviews against an older commit are stale once the head moves and
    # later approvals land — GitHub shows APPROVED/CLEAN in that case.
    blockers = [
        login
        for login, review in latest_human_reviews(reviews).items()
        if review["state"] == "CHANGES_REQUESTED"
        and review["commit_id"] == entry["head_sha"]
        and login != me
    ]
    if blockers:
        return None, "changes requested on head by " + ", ".join(blockers)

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
            extra = (
                f"  new comments {len(item['unreviewed_comments'])}"
                if item["reason"] == "comments-since-my-review"
                else "  (never reviewed)"
            )
            lines.append(f"  #{item['number']}  {item['title']}  [{item['reason']}]{extra}")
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
