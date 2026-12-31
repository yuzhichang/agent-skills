---
name: handle-pr
description: "Run one round of upstream GitHub PR handling. Screen candidates, dispatch detached reviewers, sweep reviewer sessions and report merge reminders. Reviewers check scope and correctness for bug fixes and refactors, and assess features against user scenarios, technical design and product trade-offs. Use when asked to review assigned PRs, find PRs that need review, list PRs ready to merge, or handle blocking PRs (conflicts or changes requested for 7 days, or failing CI for 3 days)."
---

# Handle PR

Run from inside the checkout under review. Set `skill_dir` to the absolute directory containing this file and `repo_root` to the checkout root. The script resolves the GitHub repository from `upstream` (falling back to `origin`) and the account from the authenticated `gh` session.

Pick the mode from the user's request before running anything:

- **Review round (`§§1–4`)** — review assigned PRs, find PRs that need review, or reply to author changes. Run §§1–4 in order, once each for a review round.
- **Merge-ready list only (`§4`)** — "list PRs ready to merge" / "merge reminders". Run only §4 and report its reminders; do not dispatch reviewers or modify PRs.
- **Blocking PR maintenance (`Handle blocking PRs`)** — "处理阻塞PRs", "blocking PRs", or "handle open PRs whose CI is failing". Run the standalone section below instead of §§1–4; a request only about failing CI skips its blocking-PR tidy step.

Reviewers publish independently. After dispatch, take one local snapshot and run Phase 2 immediately. Never wait for a review to finish, poll for its summary, or combine the two screens.

The orchestrator handles screening, session ownership, cleanup and reporting. During a review round, never merge, rebase or force-push a PR; only the explicit blocking-PR maintenance step below runs GitHub's Update with rebase. The reviewer owns static verification, publication, approval and, except for `infiniflow-ai/ragflow_enterprise`, the `ci` label. On `infiniflow-ai/ragflow_enterprise` the author applies `ci` or `merge_oss_ci` themselves; reviewers must not add labels there. Only a detached reviewer may close a PR under the review-count or stale-issue rule. Keep findings in the GitHub review. The orchestrator uses local status files for abnormal attempts and never posts on behalf of a live reviewer. Keep builds, tests, lint, benchmarks and services out of this workflow.

## Prerequisites

The skill needs `python3`, `git`, `gh` (authenticated), `jq`, `systemctl --user` / `systemd-run --user`, one of the CodeBuddy or Codex agent CLIs, `jscpd`, and the `open-code-review-delegate` skill. Check them before a round:

```bash
python3 "$skill_dir/scripts/preflight_check.py"
```

Fix every `MISSING` item before dispatching; do not start a review round with a missing dependency.

## Handle blocking PRs

When the user asks to handle blocking PRs, such as `处理阻塞PRs` or `blocking PRs`, or to handle open PRs whose CI is currently failing, read `references/blocking-prs.md` and follow its standalone steps instead of §§1–4.

## 1. Screen Phase 1

```bash
python3 "$skill_dir/scripts/screen_review_prs.py" --format json
```

Use the returned `repo`, `user`, `prs` and `deferred`. Dispatch only entries in `prs` from a successful Phase 1 screen. An empty list skips dispatch. Still run §§3–4. If screening fails, report the error, skip dispatch and limit cleanup to confirmed exits and launch faults. Preserve live sessions whose freshness cannot be determined. Keep `--debug` output local.

The script owns eligibility. It combines `review-requested` and `reviewed-by` candidates, checks open state, draft or WIP title, mergeability and CI, then selects first reviews, author replies and changed heads. A PR whose title contains the word `WIP` is skipped like a draft in both phases. The latest run per app and check name counts. Failed checks block both phases, pending checks block Phase 2, and CodeRabbit is ignored by default. The Phase 2 script owns eligibility the same way and is run separately in §4.

Entries selected for review are deferred into `deferred` (not `prs`) while the cooldown applies: my last published review or comment on the PR is less than 1 hour old and the PR author has not explicitly `@mentioned` me after that comment. An author `@mention` after my last comment lifts the cooldown immediately. List every `deferred` entry under **Deferred** in the final response.

- `never-reviewed` normally starts at the merge base. `changeset_from=base` records the fallback to the PR base SHA.
- `head-moved-since-my-review` starts at the previous reviewed SHA. `author-replied-since-my-review` takes precedence when both triggers apply. A head move caused only by GitHub's Update branch (merge or rebase of the base branch) with no net change to the PR's diff is not a trigger. An unchanged head can have `changeset_from=none` with an empty `sha..sha` range and still require a response.
- `stacked-on-pr` comes from a declaration in the body. Pass on the supplied `verdict` and `verdict_reason`. The reviewer handles it before examining code.

### Contributor scores and review timing

Every Phase 1 entry reports `author` (both JSON and text) and `author_last_action_at`. Generate the contributor score table for the repository before dispatch:

```bash
python3 "$skill_dir/scripts/score_contributors.py" --repo "$repo" --format json
```

The script scores authors of PRs created in the last 30 days: `+1` for a merged PR; `-1` for not promptly responding to a maintainer request to fix CI or conflicts (`--response-days` default 7, including PRs closed for unresolved conflicts/CI and stale open conflicts); `-1` for opening a duplicate PR for an issue that already had a smaller-numbered linked PR; and `-1` for each PR on a UTC day when the author opened more than 5 PRs. The cache has two parts: PR information and the contributor → score mapping. Only completed (closed or merged) PRs are stored in the PR cache. The score mapping is valid for one week; recomputing reuses cached completed PRs and fetches open or newly created PRs. Pass `--refresh` to recompute early. The JSON includes `scores` (author → score) and per-contributor evidence.

When deciding review timing in §2: if the author's score is negative and `author_last_action_at` is within 12 hours of now, do **not** dispatch a reviewer for that PR this round. Leave it for a fresh screen after 12 hours have passed since the author's last action. Dispatch normally when the score is non-negative, unknown, or `author_last_action_at` is older than 12 hours. If the score table cannot be generated, proceed with normal dispatch and report the error. List every PR deferred by this rule under **Deferred** in the final response.

The 1-hour cooldown is a separate timing gate already applied by the screen: entries in `deferred` were not emitted into `prs`, so do not dispatch them and do not apply the contributor-score rule to them again; report them under **Deferred** instead.

## 2. Dispatch one reviewer per Phase 1 PR — then let go

Use one live reviewer per PR, with at most **10** running at once, including adopted sessions. Count existing sessions before starting new ones. Fill free slots concurrently. Leave excess candidates for a fresh screen next round.

### Identify and claim the assignment

Derive the key from `repo` (`owner/repo`) and `n` (the PR number). This scopes every session and path to its repository.

```bash
slug=${repo//\//_}
key="$slug-$n"
name="pr-review-$key"
state="$HOME/pr-review/$key"
tree="$state/pr"
```

1. Take the local snapshot with `python3 "$skill_dir/scripts/reviewer_session.py" status --repo-slug "$slug" --format json` and read this key's state directory, recorded unit, live owner, `dispatch.txt` head and `status.txt`. Serialize ownership changes for this key across overlapping rounds. Check ownership again before replacing state.
2. Apply the §3 table to this key, including orphaned reviewer records. For an interrupted setup containing only a worktree, use the worktree checks below. Adoption ends dispatch for this PR. Capture the outcome of each reaped attempt for the report. Proceed to preflight only after the old owner has exited and cleanup succeeded.
3. Before a new launch, re-read `repos/$repo/pulls/$n` and paginate `repos/$repo/pulls/$n/reviews`. Apply the **publication guard** in `references/reviewer-contract.md` (the Reviewer contract), including after a previous publication. Skip stale or answered assignments. A review can cover an older head or predate an author reply. Forward pending replies verbatim for the reviewer to assess.

### Prepare the worktree

Use `remote` for the remote selected by the screen. Fetch the PR and target branch, including updates after a force-push. The leading `+` updates only the local tracking refs.

```bash
git -C "$repo_root" fetch --no-tags "$remote" \
  "+refs/pull/$n/head:refs/remotes/$remote/pr/$n" \
  "+refs/heads/$base_ref:refs/remotes/$remote/$base_ref"
git -C "$repo_root" rev-parse "refs/remotes/$remote/pr/$n"
git -C "$repo_root" rev-parse "refs/remotes/$remote/$base_ref"
git -C "$repo_root" worktree list --porcelain
```

Require a successful fetch and an exact `head_sha` match. Record the fetched target tip separately from `base_sha`. If the PR moved, leave it for a fresh screen. For code reviews, verify that the start commit in `changeset` is available and fetch it if necessary. If a required commit remains unavailable, report the failure and withhold a code verdict.

For an interrupted setup, verify the worktree belongs to this checkout and has no live owner. Reuse it only when `git -C "$tree" rev-parse HEAD` equals `head_sha` and `git -C "$tree" status --porcelain` is empty. Otherwise remove that registered worktree with `git -C "$repo_root" worktree remove --force "$tree"`. For a new tree, create `$state` and run `git -C "$repo_root" worktree add --detach "$tree" "$head_sha"`. Protect unrelated directories and other reviewers' worktrees.

### Launch and verify

Write `prompt.md` in the state directory first, then dispatch through `$skill_dir/scripts/reviewer_session.py`. It starts the reviewer as a user-level transient systemd unit (`systemd-run --user`) in its own cgroup under `app.slice`, outside the orchestrator's session/provider cgroup, with agent and UI session environment namespaces stripped. The unit runs the agent in the foreground for the whole review, so its lifetime is the reviewer's lifetime — there is no watchdog timeout. Never start the reviewer directly from the orchestrator shell: a process in the orchestrator's process tree is killed when the agent session or its provider closes, and the review is lost.

- **Prompt.** Clear any stale `status.txt`, write the screened SHA to `dispatch.txt` and save `prompt.md` before launch (the script clears `status.txt` and rewrites `dispatch.txt`). Include the literal key, session name, absolute checkout, worktree, state directory (`state`) and status paths, fetched target tip, `repo`, `user` and available tools. Name `jq` and supply the trusted absolute `metrics_helper` path (`$skill_dir/scripts/review_metrics.py`) outside the PR worktree. Copy the full Phase 1 entry and the full contents of `references/reviewer-contract.md` (the Reviewer contract) verbatim. Leave diff inspection to the reviewer. Omit file lists, statistics, patches and estimates of size or risk.
- **Dispatch.** Pass the agent available in this environment (`--agent codebuddy` or `--agent codex`); the script selects that agent's non-interactive command line, session identity and clean environment.

```bash
python3 "$skill_dir/scripts/reviewer_session.py" dispatch \
  --agent <agent> --key "$key" --state-dir "$state" \
  --worktree "$tree" --repo-root "$repo_root" --head-sha "$head_sha"
```

- **Verification.** The script verifies the unit is active with a live `MainPID` in its own cgroup and records `identity.json` (`unit`, `pid`, `cgroup`, `session_id`, `started`). Verify unique identities and state locations across live reviewers from the snapshot. On a failed dispatch, report the launch fault under §3 before retrying.
- **Auto-reclaim.** When the agent exits, the launcher runs the script's `finish` step inside the unit: it captures `status.txt`, the head and the log tail into an outcome record under `$HOME/pr-review/.outcomes/`, removes this reviewer's registered worktree and state directory, so a finished reviewer is reaped without waiting for the next round. A reviewer stopped by `reap` is still cleaned by `finish` (the launcher traps TERM/INT and runs `finish` before exiting) or by `reap` itself.

### Reviewer contract

The Reviewer contract is in `references/reviewer-contract.md`. Include its full contents verbatim in the reviewer prompt; see **Prompt** above.

## 3. Reap every reviewer session

Take **one local snapshot** after the dispatch step, even if it launched nothing:

```bash
python3 "$skill_dir/scripts/reviewer_session.py" status --repo-slug "$slug" --format json
```

It enumerates every matching state directory for this repository, including orphans, and reports the recorded unit, whether the session is live, `dispatch.txt` head and `status.txt`; it also lists **unreported outcomes** (`outcomes`) — records an exited reviewer wrote after cleaning itself up. A finished reviewer has already cleaned itself up and published on GitHub, so a successful outcome is not reported: delete it silently with `ack --outcome <path>`. Report only abnormal outcomes — read `status` (and `log_tail` when the status is missing or invalid) to state the failure. Already cleaned attempts are not live sessions. Use the same table for individual keys encountered in §2. Count each attempt once. Keep the sweep independent of GitHub and session logs.

A current session has a `dispatch.txt` SHA matching the successful Phase 1 entry for the same key. A different SHA is stale. Absence from a successful screen is also stale. A missing or unreadable dispatch record is **stale (unverified)**. Check the actual owner even when a job record says `done` or its listing disappeared. A live process takes precedence over a status file.

| Local state | Action | Report |
|---|---|---|
| Running, current and healthy | Adopt and leave its directory and worktree alone | In flight |
| Running with stale or unverified head, or confirmed launch fault | Stop that session, confirm exit and clean up | Abnormal with reason |
| Exited or orphaned with matching `<n> published ...` (in `status.txt` or an outcome record) | Clean up and ack the outcome | None (do not report) |
| Exited or orphaned with `<n> failed ...`, invalid or missing status (in `status.txt` or an outcome record) | Capture the failure and clean up | Abnormal |

**Confirm exit before cleanup.** Stop a session with `python3 "$skill_dir/scripts/reviewer_session.py" reap --state-dir "$state" --repo-root "$repo_root"`: it stops the exact unit, falls back to terminating the recorded PID, confirms the unit and process are gone, then removes the registered worktree and the state directory and prints the captured status line and cleanup result as JSON. For duplicate live units for the same key, keep the uniquely verified current owner and reap the others (or all if none can be identified as current); report the duplicate fault. Protect any state or worktree still in use. While ownership remains unresolved, report the fault and keep the occupied state intact.

**Reap local state.** Capture the title, head and status line before deleting the directory. `reap` stops a still-running unit, confirms exit, removes only the exact registered worktree for that key and only when it sits under `$HOME/pr-review/`, then deletes the matching state directory; it refuses to touch a worktree outside that root or the main checkout. If the unit runs `finish` while it stops, `reap` reports that outcome rather than duplicating it. Already absent paths count as cleaned. If cleanup fails, retain the record and report the failure for recovery. Leave published GitHub reviews intact. After reading an outcome from `status`/`reap` — reported when abnormal, silently acknowledged when published — remove its record with `ack --outcome <path>`.

**Retry.** While dispatching, retry an eligible failed or stale assignment through §2 after cleanup. Failures discovered in the final sweep are eligible for retry on the next fresh screen. Only after consecutive rounds establish exits without a summary for the same PR may the orchestrator take over its code review. Confirm exit, repeat preflight and use the supplied `changeset` and `references/reviewer-contract.md`. Keep the closure decision exclusive to a detached reviewer.

## 4. Merge reminders — screen Phase 2 once, here

```bash
python3 "$skill_dir/scripts/screen_merge_ready_prs.py" --format json
```

Run immediately after §3, including on a quiet round. Use only this screen's `prs` and include every reminder, even if reported previously. The screen reflects approvals visible when it runs. A later publication can qualify on a future screen.

Both screening scripts skip a title containing the word `WIP` like a draft. Phase 2 also excludes declared stacks, PRs labelled `oss_changes_ci`, and titles containing the words `CE`, `EE` or `WIP`. It requires `ci` (or `ci`/`merge_oss_ci` on `infiniflow-ai/ragflow_enterprise`), at least one counted check, no failed or pending checks, `APPROVED` as my latest state-changing review on the current head, and no other human reviewer's latest state-changing review on that head being `CHANGES_REQUESTED` (bots are ignored). A later `COMMENTED` leaves the last `APPROVED` or `CHANGES_REQUESTED` in force. Merge reminders do not assert branch-protection or required-review readiness; GitHub mergeability only covers conflicts. Report a screening error explicitly if this step fails.

## Final response

Use one line per in-flight reviewer, one line per abnormal attempt and one line per merge reminder. Include `[#<n>](https://github.com/<repo>/pull/<n>)`, title and head SHA when available. Link to the recorded GitHub URL for reasoning. Omit skipped PRs, queue counts and skip reasons, and do not report reviewers that finished and cleaned up normally — their result is already on GitHub.

1. **Abnormal** — failed, missing or invalid summary, stale or duplicate session, launch fault or failed cleanup. State the reason, cleanup outcome and whether a new reviewer was dispatched. Record any screening error here. Empty text is `No abnormal reviewers.`
2. **Deferred** — Phase 1 PRs in this round's `deferred` list (cooldown without an author `@mention`) and Phase 1 PRs not dispatched because the contributor-score rule deferred them. Use one line per PR with `[#<n>](https://github.com/<repo>/pull/<n>)`, title, head SHA, author, and the reason: for a cooldown entry `last_published_at` and `cooldown_until` from the screen output; for a score deferral the contributor score and `author_last_action_at`. Empty text is `No deferred PRs.`
3. **In flight** — current sessions and elapsed time at the snapshot. Empty text is `No reviewers running.`
4. **Merge reminders** — check status for every Phase 2 result. List only entries present in this round's Phase 2 screen output (`prs`); never carry over, reuse or restate reminders from earlier rounds, and do not list a PR that is merged or closed now (Phase 2 excludes closed and merged PRs, so it is not in this round's result). Include the PR's changed file count (`changed_files`) and line count (`additions + deletions`) from the screen output. Empty text is `No merge reminders.`

Derive every report section from this round's own outputs: abnormal entries from local status files and outcome records, in-flight entries from the post-dispatch snapshot, deferred entries from the current Phase 1 screen, and merge reminders only from the current Phase 2 screen. Do not repeat results or reminders from earlier rounds. Never include previous rounds' reviewer results or outcome summaries, and never add notes about the CI/check status, approval state or merge state of PRs that are not part of this round's four sections; report only this round's Abnormal, Deferred, In flight and Merge reminders entries.

When both screens succeed, Phase 1 is empty, there are no reviewer sessions, abnormal entries or orphaned state and no deferred PRs, show only **Merge reminders** if any qualify. If Phase 2 is also empty, respond with exactly `No PRs reviewed this round.` In every other case, include all four sections in order.
