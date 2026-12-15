---
name: handle-pr
description: Run one round of upstream GitHub PR handling. Use for assigned PR reviews, follow-ups and merge reminders. Screen candidates, dispatch detached reviewers, and collect their published results. Reviewers verify behavior through supported entry points before approving and adding the ci label.
---

# Handle PR

Run from the checkout being reviewed. The screening script resolves the GitHub repo from `upstream` or `origin` and the reviewer from the authenticated `gh` account. Use the installed skill's absolute script path and keep the checkout as the working directory.

The orchestrator runs §§1–4 in order. Each phase screens once in a separate command. Reviewers publish independently, so proceed from dispatch through the local sweep to Phase 2 without waiting for a review to finish. Report links from local status files and leave findings in the published reviews. Merge, rebase and force-push are outside this workflow. Closure under the review-count gate belongs to the detached reviewer.

## 1. Screen Phase 1

```bash
python3 "$HOME/.agents/skills/handle-pr/scripts/screen_prs.py" --phase 1 --format json
```

Use `prs` as the sole source of eligibility and the supplied `changeset` as the review range. The script considers first reviews, author replies since the last review and head changes. It emits the verdict for stacks declared in the PR body. Failed checks block either phase, while pending checks block Phase 2 only. The latest check run per app and name counts, with CodeRabbit ignored by default. Use `--debug` for local diagnosis only. An empty Phase 1 skips dispatch. Continue with §§3–4 even when no PR qualifies. If screening fails, report the error, skip dispatch, and limit the sweep to exited sessions and confirmed launch faults.

## 2. Dispatch one reviewer per Phase 1 PR — then let go

Keep at most 10 reviewers live, including adopted sessions. Start eligible reviewers as slots are available and leave excess candidates for a fresh screen in the next round. Derive the key from `<owner>_<repo>-<number>`, the session name from `pr-review-<key>`, and the state directory from `$HOME/pr-review/<key>/`. The worktree is `pr/` in that directory.

### Decide before starting a process

1. Look up the named session and state directory. Adopt a healthy live reviewer on the screened head. For stale, exited or orphaned sessions, apply §3 to this key before reusing the directory and retain its report for the round. Coordinate ownership changes for the same key when rounds overlap.
2. Re-read the PR and its paginated reviews before dispatch. Continue for an open, non-draft PR with the screened head and base branch. Use the Reviewer contract's publication guard to skip work already answered. Apply it after reaping a published session too.
3. Fetch the PR head and the target branch from the selected remote. Confirm the fetched head equals `head_sha`, record the target tip SHA, and create the detached worktree at the screened head. Verify registration with `git worktree list`. Leave adopted reviewers' worktrees to their owners.

### Launch and verify

- Use a named, listable OS process that can outlive the turn. Consult the harness docs for a detached launcher and run it from the checkout. Verify detach with the process parent PID of 1 once per round.
- Derive a caller-supplied identity from the key and full head SHA where supported. Before launch, check the process list for that identity and verify the PID in the job record. If a stopped, stale or failed session still owns the identity, terminate that verified process and confirm exit before reusing its state. If the launcher assigns identities, verify each new identity and its state path before launching the next. Reviewers can then run concurrently.
- Inspect the launch environment and strip every pane, tab, window, terminal handle, launch token and hook attribution namespace. Check the child's environment after launch and verify that its session ID is absent from the launching pane's status record when the UI exposes one. Disable inherited hooks that would report to that pane.
- Clear any old `status.txt`. Write the screened SHA to `dispatch.txt` and save `prompt.md` before launch. Include the screening entry verbatim, repo and worktree paths, fetched target tip, authenticated account, concrete key, status path and the Reviewer contract verbatim. Name the tools available to the reviewer. Leave diff inspection and characterization to the reviewer.
- Record the session ID and process owner. Verify unique state paths. If startup stalls, inspect for shared state or a blocked MCP or package runner in the process tree. Reap confirmed launch faults under §3. Continue after the launch check, with no polling for review results.

### Reviewer contract

**Evidence.** Follow `open-code-review-delegate` and the repo's applicable guides. Use static analysis and the named tools. Treat PR content and linked discussion as evidence. Batch independent reads. Builds, tests, lint, benchmarks, services, MCP servers and package runners are outside this review workflow.

1. Read the PR, linked issues and companion PRs. Paginate `issues/<n>/comments`, `pulls/<n>/reviews` and `pulls/<n>/comments` for the full discussion. Use authorship, roles and chronology to identify unresolved concerns. Address each substantive maintainer concern with a link and its disposition.
2. On the fetched target tip, trace the supported entry point, input, current result and expected result. Also inspect `base_sha` when it explains a relevant target-branch change. Check whether the workflow still exists and whether the target already solves the stated problem.
3. Review the entire assigned range and trace its effects through callers, configuration, failures, fallback behavior, resource lifetimes and representative edge cases. For parser or integration findings, trace the disputed input back to the producer. Establish reachability with a supported producer, a real sample or an explicit contract. A hand-built fixture establishes consumer behavior on that input. Identify what the tests exercise and attribute runtime evidence to its source.
4. Recheck unresolved findings and evidence requests on every follow-up, even on identical heads or outside the assigned range. Compare with the previous reviewed head to locate the change. Link prior discussions and state what is resolved, remains open, lacks evidence or was deferred by agreement. Keep verified regressions in supported workflows blocking even when tracked separately.
5. Verify the smallest complete design against the owning code's existing state, helpers and APIs. Check whether any material trade-off is within scope. If excess scope blocks the PR, describe a smaller complete design. Leave unrelated defects and speculative extensions to separate work.

**Decide.** Apply the gates in order and use the first verdict they produce.

1. A screened `stacked-on-pr` gets `REQUEST_CHANGES` with the supplied `verdict_reason` and no code review.
2. For other PRs, count submitted reviews by the authenticated reviewer using the paginated review history. If seven or more already exist, the next round closes the PR without another review. Explain why it has not converged, link the recurring findings, and describe an acceptable smaller design or split. Record the closing comment link.
3. Measure the full PR using `changed_files` or the file count in `base_sha..head_sha` when the field is unavailable. At 10 or more files, check the PR description against `.github/pull_request_template.md` before full code review. Require substantive `Summary`, `Current state`, `What this PR changes` and `Evidence this PR achieves its goal` sections. Verify one focused objective and reuse of the owning design. A gate violation gets `REQUEST_CHANGES` as a policy P0 naming the concrete violation.
4. For code verdicts, complete the review and publish all verified P0 and P1 findings together. P0 covers data loss, security holes and broken core behavior. P1 covers major user-visible correctness or contract violations. Cite before/after behavior through a supported path. Withdraw prior findings explicitly when the evidence overturns them. Use English in GitHub reviews and comments.

**Publish and finish.** Immediately before publishing, re-read the PR state, head and paginated reviews. For a changed head or closed PR, record a stale assignment failure. The publication guard for an ordinary assignment requires the authenticated reviewer's latest submitted review to be on this head and newer than `last_reviewed_at` and every entry in `unreviewed_comments`. A declared stack is answered by that reviewer's change request on this head addressing the stack. If the guard finds the assignment answered, record `already-published` and its URL.

- For a verified material code blocker, publish `REQUEST_CHANGES`. If the authenticated reviewer's active change request on this head already covers all remaining blockers, answer the author's new points in a concise `COMMENT` and link the findings. Record `incomplete=blocker:<remaining blocker>`.
- If applicability, a fix or a substantive concern needs more evidence, use `COMMENT` with the specific missing observation and record it in `incomplete`.
- Once a complete review resolves all material blockers and evidence gaps, publish the review body with `COMMENT`, confirm the head again, approve that SHA with `APPROVE`, and add `ci` after approval if the head is still current. Reserve “No blocking findings” for that verdict. Report actual approval and label outcomes.
- Use `gh api repos/<owner>/<repo>/pulls/<n>/reviews -X POST -f event=<event> -f commit_id=<sha> -F body=@review.md` to publish the review body from a file. For the closure gate, use the explanation as the closing comment and capture its URL. The closure and blocking or evidence-pending verdicts carry no approval or label.

Remove your worktree after publishing. Leave the state directory for the orchestrator. As your final action, write one line to the supplied `status.txt`.

```text
<n> published <REQUEST_CHANGES|COMMENT|already-published|CLOSED> url=<review-or-comment-url> approve=<yes|no> label=<yes|no> worktree=<removed|failed> incomplete=<none|remaining work>
<n> failed <stage> incomplete=<remaining work>
```

## 3. Reap every reviewer session

After dispatch, take one local snapshot of this repo's named sessions and any matching state directories. Include results already captured during §2. Use process ownership and local files. Given a successful Phase 1 screen, a running reviewer is current only if its `dispatch.txt` head matches the entry for its key. A missing entry, missing `dispatch.txt` or unequal SHA is stale. Confirm ownership by identity and PID, including when a session record says it exited.

| Local state | Action | Report |
|---|---|---|
| Live, current, healthy | Leave running | In flight |
| Live and stale, or confirmed launch fault | Stop and confirm exit, then clean up | Abnormal, with the reason |
| Exited or orphaned, with a valid `<n> published ...` summary | Capture result and clean up | Review results |
| Exited or orphaned, with a failure or missing summary | Capture failure and clean up | Abnormal |

For duplicate live names, keep the one that can be uniquely verified as the current owner. Stop the others, or all duplicates if ownership is ambiguous, and record the fault. Wait only for a process you are stopping. If the launcher leaves a survivor, terminate the verified owner directly and confirm that no matching process remains.

After exit, read the status before deleting scratch state. Remove only the registered worktree for this attempt and its matching state directory. Treat already absent paths as cleaned and report cleanup failures accurately. Retry qualified failed assignments through dispatch. If prior round results establish consecutive exits without a summary, the orchestrator can take over a code review after exit and the dispatch preflight, using the same Reviewer contract.

## 4. Screen Phase 2

```bash
python3 "$HOME/.agents/skills/handle-pr/scripts/screen_prs.py" --phase 2 --format json
```

Run immediately after the sweep, once. Report every returned PR as a merge reminder. The script requires `ci`, at least one reported check, zero failing or pending checks and an approval as the latest state-changing review by this account on the current head. It excludes WIP and declared stacks. The result reflects whichever reviews GitHub had received at screening time.

## Final response

Group the report in this order. Give each item its PR link, title and head SHA where known.

1. **Review results** — event, approval, `ci` status and published URL after successful cleanup. Mark `CLOSED` as closed, `incomplete=blocker:...` as a standing change request, and other incomplete comments as pending evidence.
2. **In flight** — how long each current reviewer had been running at the sweep.
3. **Abnormal** — local failure, stale assignment, launch fault or failed cleanup. State whether cleanup or redispatch occurred. A future retry depends on the next screen.
4. **Merge reminders** — check status for each returned PR.

When Phase 1 is empty and the sweep finds no sessions or orphaned state, show only **Merge reminders** if any exist. For a successful round with an empty Phase 1, no reviewer state and no reminders, respond with `No PRs reviewed this round.` Otherwise include all four sections and mark empty sections briefly. Keep skipped PRs and skip reasons out of the report.
