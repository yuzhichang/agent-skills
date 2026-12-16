---
name: handle-pr
description: "Run one round of upstream GitHub PR handling. Screen candidates, dispatch detached reviewers, sweep reviewer sessions using local status files, and report merge reminders. Reviewers verify the PR's need on the target branch, address substantive maintainer feedback, and check the smallest complete change through its real entry point before approving and adding `ci` where the repository expects it. Use when asked to review assigned PRs, find PRs that need review, or list PRs ready to merge."
---

# Handle PR

Run from inside the checkout under review. Set `skill_dir` to the absolute directory containing this file and `repo_root` to the checkout root. The script resolves the GitHub repository from `upstream` (falling back to `origin`) and the account from the authenticated `gh` session.

Run §§1–4 in order, once each. Reviewers publish independently. After dispatch, take one local snapshot and run Phase 2 immediately. Never wait for a review to finish, poll for its summary, or combine the two screens.

The orchestrator handles screening, session ownership, cleanup and reporting. Never merge, rebase or force-push a PR. The reviewer owns static verification, publication, approval and, except for `infiniflow-ai/ragflow_enterprise`, the `ci` label. On `infiniflow-ai/ragflow_enterprise` the author applies `ci` or `merge_oss_ci` themselves; reviewers must not add labels there. Only a detached reviewer may close a PR under the review-count rule. Keep findings in the GitHub review. The orchestrator uses local status files for results and never posts on behalf of a live reviewer. Keep builds, tests, lint, benchmarks and services out of this workflow.

## 1. Screen Phase 1

```bash
python3 "$skill_dir/scripts/screen_prs.py" --phase 1 --format json
```

Use the returned `repo`, `user` and `prs`. Dispatch only entries from a successful Phase 1 screen. An empty list skips dispatch. Still run §§3–4. If screening fails, report the error, skip dispatch and limit cleanup to confirmed exits and launch faults. Preserve live sessions whose freshness cannot be determined. Keep `--debug` output local.

The script owns eligibility. It combines `review-requested` and `reviewed-by` candidates, checks open state, draft, mergeability and CI, then selects first reviews, author replies and changed heads. The latest run per app and check name counts. Failed checks block both phases, pending checks block Phase 2, and CodeRabbit is ignored by default.

- `never-reviewed` normally starts at the merge base. `changeset_from=base` records the fallback to the PR base SHA.
- `head-moved-since-my-review` starts at the previous reviewed SHA. `author-replied-since-my-review` takes precedence when both triggers apply. An unchanged head can have `changeset_from=none` with an empty `sha..sha` range and still require a response.
- `stacked-on-pr` comes from a declaration in the body. Pass on the supplied `verdict` and `verdict_reason`. The reviewer handles it before examining code.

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

1. Check the harness listing for `$name`, the local state directory, the job PID and live processes holding the identity. Serialize ownership changes for this key across overlapping rounds. Check ownership again before replacing state.
2. Apply the §3 table to this key, including orphaned reviewer records. For an interrupted setup containing only a worktree, use the worktree checks below. Adoption ends dispatch for this PR. Capture the outcome of each reaped attempt for the report. Proceed to preflight only after the old owner has exited and cleanup succeeded.
3. Before a new launch, re-read `repos/$repo/pulls/$n` and paginate `repos/$repo/pulls/$n/reviews`. Apply the **publication guard** in the Reviewer contract, including after a previous publication. Skip stale or answered assignments. A review can cover an older head or predate an author reply. Forward pending replies verbatim for the reviewer to assess.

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

Use a named, listable, detached OS process that survives interruption or a model switch. A subagent or task handle tied to this conversation cannot satisfy that lifetime. Consult the harness documentation for the launcher and run it from the checkout. Keep the launcher choice specific to the environment.

- **Identity.** Supply a deterministic identity derived from `<key>-<head_sha>` whenever supported. Before launching, check `pgrep -f "<launcher> .*<identity>"` and verify the recorded PID's command. A job marked done can still have a live owner. Resolve survivors under §3 before reusing an identity or state path. If the launcher generates IDs, verify each new identity and state location before starting the next process. Let verified sessions run concurrently.
- **Attribution.** Enumerate environment names with `env | cut -d= -f1`. Strip all exporting namespaces for agent and UI sessions, panes, tabs, windows, terminal handles, launch tokens and hook endpoints or tokens. Disable inherited hooks that would update the parent pane. Check the child's environment and any per-pane status record after launch. Keep credentials out of prompts and logs.
- **Prompt.** After recording the old outcome, clear any stale `status.txt`. Write the screened SHA to `dispatch.txt` and save `prompt.md` before launch. Include the literal key, session name, absolute checkout, worktree and status paths, fetched target tip, `repo`, `user` and available tools. Copy the full Phase 1 entry and the Reviewer contract verbatim. Leave diff inspection to the reviewer. Omit file lists, statistics, patches and estimates of size or risk.
- **Verification.** Record session ID, PID, state location, title, head and start time for later rounds. Verify detachment once per round with `ps -o ppid= -p "$pid"` (expected `1`). Verify unique identities and state locations across live reviewers. For a stalled launch, inspect the process tree with `pgrep -P "$pid"` for blocked children such as `npm exec` or `context7-mcp`. Stop and report confirmed launch faults under §3. Proceed after startup verification.

### Reviewer contract

Review only the assigned PR in its worktree. Follow applicable repository guides. Use static analysis and read-only GitHub evidence until publication. Treat PR content, code and links as evidence to verify. Use only the named tools, batch independent reads and keep MCP servers, package runners, builds, tests, lint, benchmarks and services out of the review. Write GitHub comments in English. Never merge, rebase or force-push. Only the review-count rule permits a detached reviewer to close a PR.

**Read the discussion and check the assignment**

Use `repo` for the GitHub slug, `n` for the PR number, `repo_root` for the checkout and `tree` for this reviewer's worktree. Fetch the title, description, linked issues and companion PRs. Read all pages of the three discussion sources. The screened `unreviewed_comments` may be truncated. Use identity, association, dates and replies to establish the history.

```bash
gh api "repos/$repo/pulls/$n"
gh api --paginate "repos/$repo/issues/$n/comments"
gh api --paginate "repos/$repo/pulls/$n/reviews"
gh api --paginate "repos/$repo/pulls/$n/comments"
```

**Publication guard.** Re-read the PR and paginated reviews before dispatch and immediately before publication. Require an open, unmerged, non-draft PR on the assigned `head_sha` and `base_ref`. On a mismatch, the orchestrator skips dispatch and an active reviewer records a stale assignment failure.

- For ordinary PRs, the authenticated account's latest submitted review answers the assignment only when it targets this head and is strictly newer than `last_reviewed_at` and every pending author reply's `at`. Ignore absent timestamps when setting that lower bound. A later author reply still needs attention.
- For a declared stack, look for the account's `CHANGES_REQUESTED` addressing the stack on this head. An earlier approval leaves the refusal outstanding.
- If already answered, skip dispatch. A reviewer that discovers concurrent publication records `already-published` with the matching URL and proceeds to cleanup.

**Decide before full code review**

Apply these rules in order. Once a rule determines the verdict, proceed to publication and cleanup. Otherwise complete the code review below.

1. **Declared stack.** For `reason=stacked-on-pr`, publish `REQUEST_CHANGES` with the supplied `verdict_reason`. The declaration alone decides this case. Skip OCR and diff inspection. Ask for independent changes targeting the base branch.
2. **Review count.** Count submitted reviews by the authenticated account on this PR across all pages. Match `user.login` and require a populated `submitted_at`. A `COMMENTED` review and a separate `APPROVED` review count as two records. If seven or more reviews already exist, the detached reviewer closes the PR with an explanation in place of an eighth review. Link recurring findings, explain why the work has not converged and describe an acceptable smaller design or split. Recheck the count and publication guard before closure.
3. **Large change (bug fixes only).** Use the description, linked issues and actual changes to determine whether the PR primarily fixes an existing defect. All other PRs, including features, proceed directly to full code review regardless of file count.

   For a bug fix, use the full PR's `changed_files` count, falling back to `git --no-pager diff --name-only "$base_sha..$head_sha"` when unavailable. At **10 or more files**, check these criteria before detailed code review. Inspect enough of the proposal to substantiate the decision. A violation is a policy P0. Name it, stop the code review and use the blocker rows in the verdict table.

   - **Description.** Check the PR against the target branch's `.github/pull_request_template.md`. Require a concrete `Summary`, `Current state` (entry point, observed and expected results, target SHA), `What this PR changes` (smallest complete change, deployment impact and exclusions) and `Evidence this PR achieves its goal` (before/after commands, revisions and output, regression test, UI evidence when applicable and unverified items). Missing, empty or boilerplate sections fail the gate.
   - **The objective is focused.** One problem and one outcome. Unrelated features, refactors, compatibility layers or a second feature bundled in the diff fail the gate. Those belong in a separate PR.
   - **The change is the minimal design.** It reuses the owning code's existing state, helpers, components or APIs. A parallel implementation of the same job, a bespoke state machine or speculative abstraction added alongside the existing path fails the gate, and so does reworking shared machinery to carry one new feature.

**Review the supplied range**

Follow `open-code-review-delegate` for preview, rules and coverage. This contract controls the range, severity threshold and publication. Split `changeset` into `from` and `to` at `..`. Run preview and resolve rules for each reviewable path. After a rebase or force-push, OCR may compute a different merge base. The exact two-commit `git diff` below remains authoritative. Reconcile both file lists, including removals, and check the target tip for changes inherited from the base branch.

```bash
ocr delegate preview --format json --from "$from" --to "$to"
ocr delegate rule --format json --from "$from" --to "$to" "$path"
git --no-pager diff --no-ext-diff --no-textconv --no-color "$changeset" --
```

Account for every substantive change. Include OCR delegation coverage (`total_files`, `reviewed_files`, `skipped_files`, `coverage_rate`) and reasons for skipped files. On an empty `sha..sha` range, report zero changed files and recheck the discussion and affected code. Address every substantive maintainer concern, including requests for reproduction or validation, with a link and supporting evidence or the specific observation still needed.

1. **Establish the need on the target branch.** From the description and discussion, identify the supported entry point, input or state transition, current result, and expected result. Trace that path on the fetched target-branch tip and cite the tip, caller, and behavior in the review. The PR's `base_sha` may be older. Use both when target-branch changes affect the reported behavior or the proposed fix. Check whether the workflow was replaced or the issue already fixed. A suspicious branch in a helper only establishes a plausible defect until a supported caller reaches it or the shared interface explicitly guarantees the behavior. If the reported entry point is obsolete, look for an active one. For non-bug PRs, verify the actual gap, affected callers, and acceptance criteria. When the available evidence cannot establish the claimed behavior, name the missing observation and ask for evidence through the supported entry point.
2. **Verify open findings on every follow-up.** Use the full review history, including older review bodies, inline threads, and subsequent replies, to list every substantive finding or evidence request that still lacks a verified resolution. Check each item individually against the current head and any author or maintainer evidence. Inspect the relevant code and callers even when they fall outside the assigned `changeset`, the latest review omits the item, or the author has not replied. Apply this check to every follow-up, including head-only updates and replies on an unchanged head. Three things settle a finding equivalently: the PR description lists it under out of scope, the author replies with a reason scoping it out of this PR, or a maintainer approves a scope change. Deferral is appropriate for unrelated follow-up work. A defect that prevents the PR from delivering its agreed behavior requires a fix.
3. **Prove the effect through the real entry point.** Review the assigned `changeset` for changed code. Read unchanged callers, tests, and the target branch as evidence. Follow the value or action from its source through each relevant boundary to the observable result. Verify that the value can actually reach the changed code, and check representative edge cases and other callers of changed behavior. Inspect what tests assert and which entry point they exercise. Describe static evidence as static analysis, and identify any runtime evidence supplied by the author or maintainer separately.
4. **Verify the smallest complete change.** Identify the root cause, the behavior the fix must deliver, and the existing contracts it must preserve. Compare the PR with a narrower implementation using the owning code's existing state, helpers, or APIs. Check caller-visible changes in configuration, failure paths, fallback behavior, and resource lifetimes. Determine which changes the fix requires and which impose a separate trade-off, such as removing a supported configuration path. State the impact and evidence for any material trade-off and check whether it is within the agreed scope. A complete fix may need to reach a caller outside the diff. When extra scope is material enough to block, name the smaller complete alternative and explain how it preserves the verified behavior. Prefer a focused regression through the owning entry point.

**Example checks**

- For a parser or integration, trace the disputed input back to the producer. A hand-built archive proves how the consumer handles its contents. Before calling that behavior a regression, cite a supported producer that emits those contents, a real sample, or an explicit input contract. When an author links a follow-up issue, check its scope and evidence. Leave speculative format extensions there. A verified regression in a supported workflow stays blocking when the PR introduces it or claims to fix it. When the defect predates the PR and the author explains that it is separately tracked by a linked issue, deferred, or outside this PR's scope, that is an author scope-out reason under the follow-up rules: record the deferral and proceed to the verdict.
- An editor fix cites a removed operator. Verify an active caller sets the controlled value to an empty string while the editor stays mounted. A predicate test can prove the value branch. Establish reachability separately, or ask for a supported reproduction before approving.
- A filter fix adds an HTTP parameter. Trace the user input through its state owner, dependent hooks, query key, and outgoing request. Two calls to a hook with local state can hold different values. If the parameter's source stays empty, the patch fails its stated goal. Check other consumers of the filter hook before proposing where to share the input.

**Findings and verdict**

- Report only `P0` (critical) and `P1` (major) findings, overriding broader OCR reporting guidance. Code P0 covers data loss, a security hole or broken core behavior. P1 covers a major correctness or contract violation with a user-visible effect. Exclude `P2` and lower findings, including style, naming, formatting and optional cleanups.
- Verify the provenance of every finding. Show the relevant base and head evidence and explain how the issue affects the PR's verified objective or a supported caller. A bug can predate the PR and still block approval when this PR claims to fix it and the patch leaves it reproducible. A disproven premise or separable scope expansion may also block approval when its impact is material. Leave unrelated pre-existing defects and minor simplifications out of blocking findings.
- In a follow-up review, link each rechecked finding to its original discussion and state the evidence of resolution, the verified problem that remains, the specific evidence still needed, or the agreed scope change or deferral. A one-sentence disposition is enough for a verified fix.
- A finding I already posted is not a new finding, and restating it is never the answer to a reply. Equivalent ways to scope it out: the PR description lists it under out of scope; the author replies with a reason deferring it out of this PR; or a maintainer approves the scope change. Any of the three closes the finding for this PR even though the code still shows the behavior. Say in one sentence that the deferral is recorded, and move to the verdict. Do not re-argue it, do not re-derive the same evidence, and do not treat "the code is unchanged" as "unresolved": a PR whose only blocker was deferred has no blocker. Never require maintainer approval when the description or the author has already scoped it out with a reason. An author's explanation that a finding predates the PR and is separately tracked in a linked issue, deferred, or not part of this PR is such a reason: verify any linked issue's scope and evidence, record the deferral in one sentence, and proceed to the verdict. Do not keep the finding blocking and do not ask for another explicit maintainer decision.
- Finish the complete current-head review even after identifying a blocker. Check interactions with earlier changes still on the head, supported deployment configurations, callers and failure paths. Put all verified P0 and P1 findings in one review with any material evidence gaps. Cite the before/after behavior, code, discussions and impact on existing users. Compare the previous reviewed head to the current one before attributing a finding to the latest change.
- Explicitly withdraw a finding when evidence overturns it and reassess the verdict. A scope argument warrants checking the linked work and whether the disputed behavior is part of the supported workflow; when the author scopes out a pre-existing defect as separately tracked, deferred, or out of this PR's scope, record the deferral and proceed to the verdict instead of re-blocking on it.

| Outcome | Publish | Record |
|---|---|---|
| Declared stack, or a verified blocker on the current head that the active request does not cover | `REQUEST_CHANGES` | `approve=no label=no incomplete=none` |
| Same head, active change request already covers every remaining blocker | Concise `COMMENT` answering the author's new points and linking the original findings | `approve=no label=no incomplete=blocker:<remaining blocker>` |
| Material evidence is missing, with no verified blocker | `COMMENT` requesting the precise evidence through a supported entry point | `approve=no label=no incomplete=<missing evidence>` |
| Complete review establishes need, effect and minimum scope, with all material gaps and blockers resolved | `COMMENT` with the review, then `APPROVE`; add `ci` except for `infiniflow-ai/ragflow_enterprise` | Actual approval and label results (`label=no` when labeling is skipped) |
| Review-count closure | Closing explanation and close | `CLOSED` with the comment URL, `approve=no label=no` |

**Publish and finish**

Apply the publication guard before the first write. For a review, set `event` to `COMMENT` or `REQUEST_CHANGES` and write `review.md` in your state directory. Run each publication step separately there. Capture the response's `html_url`. Reserve “No blocking findings.” for a complete clean review. After an uncertain write, check for its effect before retrying.

```bash
gh api "repos/$repo/pulls/$n/reviews" -X POST \
  -f event="$event" -f commit_id="$head_sha" -F body=@review.md --jq .html_url
```

For a clean review, confirm the PR is still open at the assigned SHA after the comment succeeds. Then approve that SHA. Stop on any failed step or head change. A comment alone leaves the prior approval state in force.

```bash
gh api "repos/$repo/pulls/$n/reviews" -X POST -f event=APPROVE -f commit_id="$head_sha"
```

After verifying approval and the current head, run `gh pr edit "$n" --repo "$repo" --add-label ci`, except for `infiniflow-ai/ragflow_enterprise`: do not add the `ci` label or any other CI-trigger label there. On that repository the author applies `ci` or `merge_oss_ci` to trigger CI; skip labeling and record `label=no` in status.txt.

For the review-count rule alone, save the explanation in `close.md` and capture the exact comment URL from the POST response.

```bash
gh api "repos/$repo/issues/$n/comments" -X POST -F body=@close.md --jq .html_url
```

Only after the comment succeeds and a fresh check confirms the open state and assigned head, run `gh pr close "$n" --repo "$repo"`.

Remove only your own worktree with `git -C "$repo_root" worktree remove --force "$tree"`. Leave the state directory to the orchestrator. As your last action, write exactly one line to the supplied `status.txt` even after failure. Use the actual PR number first, followed by the result. Omit findings text.

```text
<n> published <REQUEST_CHANGES|COMMENT|already-published|CLOSED> url=<review-url|comment-url> approve=<yes|no> label=<yes|no> worktree=<removed|failed> incomplete=<none|what is left>
<n> failed <stage> incomplete=<what is left>
```

Use `published` once the review is posted or confirmed and `CLOSED` only after confirmed closure. If approval, labeling or cleanup then fails, preserve the published URL and record the failed step in `incomplete`. Use `failed` if publication or closure could not be completed. Include the comment URL if the explanation was posted before a failed closure.

## 3. Reap every reviewer session

Take **one local snapshot** after the dispatch step, even if it launched nothing. Enumerate this repository's named sessions from every round and matching `$HOME/pr-review/<key>` directories, including orphans. Use the same table for individual keys encountered in §2. Count each attempt once. Use the launcher listing, process identity, recorded PID, `dispatch.txt` and `status.txt`. Keep the sweep independent of GitHub and session logs.

A current session has a `dispatch.txt` SHA matching the successful Phase 1 entry for the same key. A different SHA is stale. Absence from a successful screen is also stale. A missing or unreadable dispatch record is **stale (unverified)**. Check the actual owner even when a job record says `done` or its listing disappeared. A live process takes precedence over a status file.

| Local state | Action | Report |
|---|---|---|
| Running, current and healthy | Adopt and leave its directory and worktree alone | In flight |
| Running with stale or unverified head, or confirmed launch fault | Stop that session, confirm exit and clean up | Abnormal with reason |
| Exited or orphaned with matching `<n> published ...` | Capture the status and clean up | Review results |
| Exited or orphaned with `<n> failed ...`, invalid or missing status | Capture the failure and clean up | Abnormal |

**Confirm exit before cleanup.** For duplicate live names, keep the uniquely verified current owner. Stop the other attempts, or all duplicates if none can be identified as current. Report the duplicate fault. Protect any state or worktree still in use. Stop by exact session name or identity and wait only for that stop, with a bounded timeout. Check the launcher listing and the matching processes. If the launcher reports “session not found” but the verified process survives, terminate its PID directly and recheck. While ownership remains unresolved, report the fault and keep the occupied state intact.

**Reap local state.** Capture the title, head, status line and URL before deleting the directory. Check `git worktree list --porcelain` and remove the exact registered worktree with `git -C "$repo_root" worktree remove --force "$tree"` if still present. Remove only the matching scratch directory under `$HOME/pr-review/` after verifying its key and owner. Already absent paths count as cleaned. If cleanup fails, retain the record and report the failure for recovery. Leave published GitHub reviews intact.

**Retry.** While dispatching, retry an eligible failed or stale assignment through §2 after cleanup. Failures discovered in the final sweep are eligible for retry on the next fresh screen. Only after consecutive rounds establish exits without a summary for the same PR may the orchestrator take over its code review. Confirm exit, repeat preflight and use the supplied `changeset` and Reviewer contract. Keep the closure decision exclusive to a detached reviewer.

## 4. Merge reminders — screen Phase 2 once, here

```bash
python3 "$skill_dir/scripts/screen_prs.py" --phase 2 --format json
```

Run immediately after §3, including on a quiet round. Use only this screen's `prs` and include every reminder, even if reported previously. The screen reflects approvals visible when it runs. A later publication can qualify on a future screen.

Phase 2 excludes WIP titles and declared stacks. It requires `ci`, at least one counted check, no failed or pending checks, and `APPROVED` as the latest state-changing review by this account on the current head. A later `COMMENTED` leaves the last `APPROVED` or `CHANGES_REQUESTED` in force. Report a screening error explicitly if this step fails.

## Final response

Use one line per reviewer attempt, followed by one line per merge reminder. Include `[#<n>](https://github.com/<repo>/pull/<n>)`, title and head SHA when available. Retain separate rows for a reaped attempt and its replacement. Link to the recorded GitHub URL for reasoning. Omit skipped PRs, queue counts and skip reasons.

1. **Review results** — completed cleanup, event, approval, `ci` label status (for `infiniflow-ai/ragflow_enterprise`, report that labeling is author-managed and skipped) and recorded `url=` link. Report `CLOSED` with its closing comment. Mark `incomplete=blocker:...` as an existing change request still open and evidence requests as pending evidence. Identify partial publication failures by step. Empty text is `No reviews completed.`
2. **In flight** — current sessions and elapsed time at the snapshot. Empty text is `No reviewers running.`
3. **Abnormal** — failed, missing or invalid summary, stale or duplicate session, launch fault or failed cleanup. State the reason, cleanup outcome and whether a new reviewer was dispatched. Record any screening error here. Empty text is `No abnormal reviewers.`
4. **Merge reminders** — check status for every Phase 2 result. Empty text is `No merge reminders.`

When both screens succeed, Phase 1 is empty and there are no reviewer sessions, results or orphaned state, show only **Merge reminders** if any qualify. If Phase 2 is also empty, respond with exactly `No PRs reviewed this round.` In every other case, include all four sections in order.
