---
name: handle-pr
description: "Run one round of upstream GitHub PR handling. Screen candidates, dispatch detached reviewers, sweep reviewer sessions and report merge reminders. Reviewers check scope and correctness for bug fixes and refactors, and assess features against user scenarios, technical design and product trade-offs. Use when asked to review assigned PRs, find PRs that need review, list PRs ready to merge, clean up stale PRs, or handle open PRs whose CI is failing."
---

# Handle PR

Run from inside the checkout under review. Set `skill_dir` to the absolute directory containing this file and `repo_root` to the checkout root. The script resolves the GitHub repository from `upstream` (falling back to `origin`) and the account from the authenticated `gh` session.

Pick the mode from the user's request before running anything:

- **Review round (`§§1–4`)** — review assigned PRs, find PRs that need review, or reply to author changes. Run §§1–4 in order, once each for a review round.
- **Merge-ready list only (`§4`)** — "list PRs ready to merge" / "merge reminders". Run only §4 and report its reminders; do not dispatch reviewers or modify PRs.
- **Stale/CI maintenance (`Tidy stale PRs and failing CI`)** — "清理过时PRs", "处理过期PRs", or "handle open PRs whose CI is failing". Run the standalone section below instead of §§1–4; a request only about failing CI skips its stale-PR tidy step.

Reviewers publish independently. After dispatch, take one local snapshot and run Phase 2 immediately. Never wait for a review to finish, poll for its summary, or combine the two screens.

The orchestrator handles screening, session ownership, cleanup and reporting. During a review round, never merge, rebase or force-push a PR; only the explicit stale-PR maintenance step below runs GitHub's Update with rebase. The reviewer owns static verification, publication, approval and, except for `infiniflow-ai/ragflow_enterprise`, the `ci` label. On `infiniflow-ai/ragflow_enterprise` the author applies `ci` or `merge_oss_ci` themselves; reviewers must not add labels there. Only a detached reviewer may close a PR under the review-count rule. Keep findings in the GitHub review. The orchestrator uses local status files for abnormal attempts and never posts on behalf of a live reviewer. Keep builds, tests, lint, benchmarks and services out of this workflow.

## Prerequisites

The skill needs `python3`, `git`, `gh` (authenticated), `jq`, `systemctl --user` / `systemd-run --user`, one of the CodeBuddy or Codex agent CLIs, `jscpd` 5.4.4 at `~/.local/bin/jscpd` (override with `HANDLE_PR_JSCPD`), and the `open-code-review-delegate` skill. Check them before a round:

```bash
python3 "$skill_dir/scripts/preflight_check.py"
```

Fix every `MISSING` item before dispatching; do not start a review round with a missing dependency.

## Tidy stale PRs and failing CI

When the user asks to clean up stale PRs, such as `清理过时PRs` or `处理过期PRs`, or to handle open PRs whose CI is currently failing, run these standalone steps in order instead of §§1–4.

1. Only when the request is to clean up stale PRs, tidy them:

```bash
python3 "$skill_dir/scripts/tidy_prs.py" --repo "$repo" --apply
```

The script closes PRs that are in conflict with no author comment or commit for 14 days and PRs in `CHANGES_REQUESTED` for 7 days when the author has neither commented nor committed since the latest `CHANGES_REQUESTED` review, reports PRs whose current head has failing CI checks and no author activity since the CI failure for 7 days as `ci_failed_candidates` for agent review (the agent checks whether the failure is related to the PR and closes the PR when the author has not fixed it in time; the script does not close these itself), then runs GitHub's "Update with rebase" on remaining open PRs whose latest commit is at least 14 days old. Skip this whole step when the request is only about failing CI, so unrelated PRs are not closed or rebased.

2. Screen open PRs with currently failing CI:

```bash
python3 "$skill_dir/scripts/screen_ci_failed.py" --format json
```

The script returns every open PR whose current head has at least one failed check and no pending check. For each failed check it reports the name, conclusion, URL, `kind` (`check-run` or `status-context`), `run_id`, `job_id` (both null for a status-context), `run_attempt` and `retried`: `true` when the run was attempted more than once, `false` when it was attempted once, `null` when the attempt count could not be read. It counts only the latest run per app and check name, ignores CodeRabbit by default, skips a PR that still has any pending check, and pages through check contexts completely. PRs whose contexts cannot be read completely are returned under `inconclusive`; do not classify them from partial data and report them as unresolved for manual review.

3. Handle each returned PR. Judge every failed check against the PR's changed files, discussion and failed job log. For `kind: check-run` use:

```bash
gh api "repos/$repo/pulls/$n/files" --paginate
gh run view "$run_id" --repo "$repo" --job "$job_id" --log-failed
```

A `status-context` has no workflow run or job id; inspect its `url` and the commit status context instead, and never rerun it automatically.

A failure is **unrelated** when it comes from runner or service infrastructure (no disk space, unhealthy container, network/table-creation timeout, upstream dependency) or from a file or test the PR does not touch, including a failure already present on the base branch. It is **related** when the failing test, lint, migration, build or file is part of the PR's diff or of the behavior the PR introduces. An author's or maintainer's verified explanation that a failure is unrelated is supporting evidence, not a substitute for checking the log and diff.

- **Unrelated and `retried` is false (`run_attempt` 1):** rerun the failed jobs once:
  ```bash
  gh api -X POST "repos/$repo/actions/runs/$run_id/rerun-failed-jobs"
  ```
  Rerun a workflow run only when every failed check in it is unrelated and `kind` is `check-run`. Keep writes serial and leave a short pause between them.
- **Unrelated and `retried` is true:** do not rerun again. The run has already been retried and failed; include it in the report.
- **Unrelated with `retried` null (unknown attempt) or `kind` status-context:** do not rerun automatically; report it as unresolved for manual handling.
- **Related:** post one comment on the PR mentioning the author (`@<author>`) asking them to resolve the CI failure promptly. Name the failing checks with the failing test, file or log evidence, link the failed run, write in English, and read existing comments first so the same request is not repeated for the same head and failure. Post serially with a short pause and record the comment URL:
  ```bash
  gh api "repos/$repo/issues/$n/comments" -X POST -F body=@comment.md --jq .html_url
  ```
  If the related failure is on the current head and the author has still not committed or commented for 7 days while an active `CHANGES_REQUESTED` review remains, close the PR with the failing check names and ask the author to fix them and reopen if the work is still necessary.
- **Inconclusive:** make no write; list the PR for manual review.

Report the script's stale-PR summary (closed PRs and rebase failures) and the CI handling results grouped as reruns triggered, unrelated failures still failing after a rerun, related failures with the `@author` comment links, and unresolved cases. Include PR links, failed check names and run links.

## 1. Screen Phase 1

```bash
python3 "$skill_dir/scripts/screen_review_prs.py" --format json
```

Use the returned `repo`, `user`, `prs` and `deferred`. Dispatch only entries in `prs` from a successful Phase 1 screen. An empty list skips dispatch. Still run §§3–4. If screening fails, report the error, skip dispatch and limit cleanup to confirmed exits and launch faults. Preserve live sessions whose freshness cannot be determined. Keep `--debug` output local.

The script owns eligibility. It combines `review-requested` and `reviewed-by` candidates, checks open state, draft or WIP title, mergeability and CI, then selects first reviews, author replies and changed heads. A PR whose title contains the word `WIP` is skipped like a draft in both phases. The latest run per app and check name counts. Failed checks block both phases, pending checks block Phase 2, and CodeRabbit is ignored by default. The Phase 2 script owns eligibility the same way and is run separately in §4.

Entries selected for review are deferred into `deferred` (not `prs`) while the cooldown applies: my last published review or comment on the PR is less than 1 hour old and the PR author has not explicitly `@mentioned` me after that comment. An author `@mention` after my last comment lifts the cooldown immediately. List every `deferred` entry under **Deferred** in the final response.

- `never-reviewed` normally starts at the merge base. `changeset_from=base` records the fallback to the PR base SHA.
- `head-moved-since-my-review` starts at the previous reviewed SHA. `author-replied-since-my-review` takes precedence when both triggers apply. An unchanged head can have `changeset_from=none` with an empty `sha..sha` range and still require a response.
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

Write `prompt.md` in the state directory first, then dispatch through `$skill_dir/scripts/reviewer_session.py`. It starts the reviewer as a user-level transient systemd unit (`systemd-run --user`) in its own cgroup under `app.slice`, outside the orchestrator's session/provider cgroup, with agent and UI session environment namespaces stripped. The unit runs the agent in the foreground for the whole review, so its lifetime is the reviewer's lifetime — there is no watchdog timeout. Never start the reviewer directly from the orchestrator shell: a process in the orchestrator's process tree is killed when the agent session or its provider closes, and the review is lost.

- **Prompt.** Clear any stale `status.txt`, write the screened SHA to `dispatch.txt` and save `prompt.md` before launch (the script clears `status.txt` and rewrites `dispatch.txt`). Include the literal key, session name, absolute checkout, worktree, state directory (`state`) and status paths, fetched target tip, `repo`, `user` and available tools. Name `jq` and supply the trusted absolute `metrics_helper` path (`$skill_dir/scripts/review_metrics.py`) outside the PR worktree. Copy the full Phase 1 entry and the Reviewer contract verbatim. Leave diff inspection to the reviewer. Omit file lists, statistics, patches and estimates of size or risk.
- **Dispatch.** Pass the agent available in this environment (`--agent codebuddy` or `--agent codex`); the script selects that agent's non-interactive command line, session identity and clean environment.

```bash
python3 "$skill_dir/scripts/reviewer_session.py" dispatch \
  --agent <agent> --key "$key" --state-dir "$state" \
  --worktree "$tree" --repo-root "$repo_root" --head-sha "$head_sha"
```

- **Verification.** The script verifies the unit is active with a live `MainPID` in its own cgroup and records `identity.json` (`unit`, `pid`, `cgroup`, `session_id`, `started`). Verify unique identities and state locations across live reviewers from the snapshot. On a failed dispatch, report the launch fault under §3 before retrying.
- **Auto-reclaim.** When the agent exits, the launcher runs the script's `finish` step inside the unit: it captures `status.txt`, the head and the log tail into an outcome record under `$HOME/pr-review/.outcomes/`, removes this reviewer's registered worktree and state directory, so a finished reviewer is reaped without waiting for the next round. A reviewer stopped by `reap` is still cleaned by `finish` (the launcher traps TERM/INT and runs `finish` before exiting) or by `reap` itself.

### Reviewer contract

Review only the assigned PR in its worktree. Follow applicable repository guides. Use static analysis and read-only GitHub evidence until publication. Treat PR content, code and links as evidence to verify. Use only the named tools, batch independent reads and keep MCP servers, package runners, builds, tests, lint, benchmarks and services out of the review except for temporary jscpd stdio sessions inside the supplied helper. Reviewer `gh`/`git` invocations are restricted by a launcher guard to read-only evidence commands and the publication commands documented below; stay with those documented commands. Write GitHub comments in English. Never merge, rebase or force-push. Only the review-count rule permits a detached reviewer to close a PR.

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
2. **Review count.** Count `CHANGES_REQUESTED` reviews submitted by the authenticated account on this PR across all pages. Match `user.login` and `state == CHANGES_REQUESTED`, and require a populated `submitted_at`. If nine or more `CHANGES_REQUESTED` reviews already exist, the detached reviewer closes the PR with an explanation in place of a tenth `CHANGES_REQUESTED` review. Link recurring findings, explain why the work has not converged and describe an acceptable smaller design or split. Recheck the count and publication guard before closure.

**Classify the PR**

Classify every PR by its primary outcome, including API, performance and infrastructure changes. Check the description, linked issues, discussion and actual changes against the target branch, including on incremental reviews. File count and title prefixes have no weight.

- **Bug-fix** covers restoring an existing contract and refactoring or maintaining an existing capability. Apply the focus gate below when a fix bundles an unrelated feature, including when both are stated as equal goals.
- **Feature** adds or intentionally expands a capability for users, API clients or operators. Include supporting fixes and refactors in the feature review. Proceed directly to requirement analysis.

**Bug-fix gate (including refactors)**

Apply all three checks to every bug-fix PR before detailed review. Inspect enough of the full proposal to verify each failure. Report verified violations together as policy P0 blockers, separate from code findings. Cite the evidence, explain the smallest correction or split, then stop and use the blocker rows in the verdict table.

- **Description.** Check the target branch's `.github/pull_request_template.md`. Require a concrete `Summary`, `Current state` (entry point, observed and expected results, target SHA), `What this PR changes` (smallest complete change, deployment impact and exclusions) and `Evidence this PR achieves its goal` (before/after commands, revisions and output, regression test, UI evidence when applicable and unverified items). Missing, empty or boilerplate sections fail the gate. For a behavior-preserving refactor, accept the design problem, invariants and before/after evidence of equivalent behavior in place of a failing reproduction.

  **Root cause explanation (independent requirement).** Require the PR description to explain why the reported defect occurs, not merely describe its symptoms or triggering conditions. The author must identify the underlying cause and provide supporting evidence. Verify the explanation against the relevant code paths, state transitions, data flow and failure conditions, and check three dimensions:
  - **Root cause validity.** Does the stated cause actually explain the observed failure, or is it only a symptom, correlation or contributing condition? Consider plausible alternatives (for example, an exception exit, acknowledgement ordering or connection loss) rather than checking only whether the patch matches the story.
  - **Causal evidence.** Do code paths, reproduction steps, logs or tests support the explanation?
  - **Fix alignment.** Does the actual change address the stated root cause rather than only suppressing its observable symptoms?

  Do not accept the author's root cause assertion without verification. If the explanation is inaccurate, incomplete or unsupported, identify the discrepancy and request clarification or evidence. Do not require the reviewer to independently perform the author's root cause investigation. A behavior-preserving refactor has no defect root cause; verify its stated design problem instead.
- **Focused objective and scope.** Require one problem and one outcome. Split off unrelated fixes, features, refactors or compatibility layers. Include changes across callers needed to deliver the outcome.
- **Minimal design.** Check reuse of the owning code's state, helpers, components and APIs, and run the semantic duplication check below across the wider codebase. Flag parallel implementations, bespoke state machines, speculative abstractions or shared rewrites when a smaller design delivers the same verified outcome. Identify that alternative and the contracts it preserves.

**Requirement analysis**

Identify the affected user or caller, supported entry point, input or state transition, current result and acceptance criteria. Trace that path on the fetched target tip and cite the tip, caller and behavior. Compare with `base_sha` when the target has moved in a relevant way. Check for a replacement workflow, an existing solution or a fix already on the target. A helper branch establishes a plausible defect until a supported caller reaches it or an interface guarantees it. For refactors, identify the design goal and behavior to preserve. For features, establish the unmet scenario and expected benefit from the PR, linked requirements and discussion. Ask a precise question about any consequential unknown. Avoid inferring product goals from the implementation.

**Technical review of the supplied range**

Follow `open-code-review-delegate` for preview, rules and coverage. This contract controls the range, severity threshold and publication. Split `changeset` into `from` and `to` at `..`. Run preview and resolve rules for each reviewable path. After a rebase or force-push, OCR may compute a different merge base. The exact two-commit `git diff` below remains authoritative. Reconcile both file lists, including removals, and check the target tip for changes inherited from the base branch.

```bash
ocr delegate preview --format json --from "$from" --to "$to"
ocr delegate rule --format json --from "$from" --to "$to" "$path"
git --no-pager diff --no-ext-diff --no-textconv --no-color "$changeset" --
```

Account for every substantive change. Include OCR delegation coverage (`total_files`, `reviewed_files`, `skipped_files`, `coverage_rate`) and reasons for skipped files. On an empty `sha..sha` range, report zero changed files and recheck the discussion and affected code. Address every substantive maintainer concern, including requests for reproduction or validation, with a link and supporting evidence or the specific observation still needed.

**Policy P1 for duplication, function complexity and dead code**

After verifying the worktree HEAD, pass the screened `changeset` (`$from..$to`) and `base_sha` to the trusted helper. The exact range determines which changes to review. The merge base of `base_sha` and `to` determines whether this PR introduced or worsened a finding, even when `from` is a previous review. Never execute project code, config or plugins.

```bash
"$metrics_helper" "$state" "$changeset" "$base_sha"
```

Use only this run's `metrics.jsonl`. Read `baseline`, `deltas`, `sections` and `gaps.json`. The helper compares changed functions and checks clones and dead code against both trees. It maps renames and shifted lines, counts unchanged or improved findings in the summary and omits them from the report. Apply clone checks only to source code. Exclude documentation, data and configuration, including Markdown code fences, JSON, YAML and XML.

- Report `confirmed` rows directly as policy P1s. These are new functions with `cc > ccLimit` (default 15), existing functions above that limit whose CC increased, or new or expanded exact token clones. A changed hunk on either side of a clone counts.
- For `needsReview`, verify the change against the baseline and the assigned diff. Require a new or worsened issue before reporting P1. Exclude artifacts, unrelated history and duplicate findings. Use `matchedPath` to locate the edit, which may remove the last caller of an unchanged target.

Query each section selectively by path. Keep large reports out of context.

```bash
jq -c --arg p "$path" 'select(.section == "confirmed" and .matchedPath == $p)' "$run/metrics.jsonl"
jq -c --arg p "$path" 'select(.section == "needsReview" and (.matchedPath == $p or .path == $p or .firstFile.name == $p or .secondFile.name == $p))' "$run/metrics.jsonl"
```

Use `reviewCase` to verify pending rows.

- **Structural similarity** requires `similarity > similarityLimit` (default 0.85) and a new pair, more matched tokens or a higher similarity. Compare both functions and actual control flow. Check for shorter copies previously reported as exact.
- **Type-2** requires new or expanded substantive duplication under consistent renaming. Compare matched tokens, with at least `type2MinLines` (default 15) per side. These pairs have no similarity score. Discard boilerplate, data tables, generated code and accidental matches across declarations. The helper filters tests, fixtures, mocks, self-overlap and pairs already covered by an over-limit match.
- **Dead code** applies only to Python and JS/TS variants including JSX, TSX and Vue, Svelte and Astro scripts. Verify newly unused files, imports, exports or symbols against entry points, aliases, conditional builds, dynamic loading, registration, tests, stubs and public APIs. Trace removals through the caller chain. Exclude Go.
- **Uncertain matches** require manual comparison. Check function bodies, nested callbacks, renamed or moved code and both clone ranges. In `full` mode, check `fallbackReason` and establish PR attribution manually. For `delta=unknown` or missing baseline evidence, prove a regression before blocking. Record analysis gaps, continue reviewing and apply the missing-evidence rule. Withhold a code verdict if required commits remain unavailable.

On both tracks, cite the baseline SHA, old and new values or evidence of a new finding, paths, lines, thresholds and an actionable fix. Publish `REQUEST_CHANGES` for any new blocker under the publication guard. Recheck earlier findings under this policy, including on an empty diff. For findings outside the latest range, rerun with the verified merge base as `from` and inspect their locations. Withdraw earlier metric blockers when comparison shows no regression. Link and answer pending replies.

1. **Verify open findings on every follow-up.** Use the full review history, including older review bodies, inline threads, and subsequent replies, to list every substantive finding or evidence request that still lacks a verified resolution. Check each item individually against the current head and any author or maintainer evidence. Inspect the relevant code and callers even when they fall outside the assigned `changeset`, the latest review omits the item, or the author has not replied. Apply this check to every follow-up, including head-only updates and replies on an unchanged head. Three things settle a finding equivalently: the PR description lists it under out of scope, the author replies with a reason scoping it out of this PR, or a maintainer approves a scope change. Deferral is appropriate for unrelated follow-up work. A defect that prevents the PR from delivering its agreed behavior requires a fix.
2. **Prove the effect through the real entry point.** Review the assigned `changeset` for changed code. Read unchanged callers, tests, and the target branch as evidence. Follow the value or action from its source through each relevant boundary to the observable result. Verify that the value can actually reach the changed code, and check representative edge cases and other callers of changed behavior. Inspect what tests assert and which entry point they exercise. Describe static evidence as static analysis, and identify any runtime evidence supplied by the author or maintainer separately.
3. **Check correctness and design quality.** Verify the acceptance criteria, security, data integrity, performance, failure paths, fallback behavior and resource lifetimes. Review API contracts, ownership, abstractions and extension points. Compare the change with a smaller complete solution using existing state, helpers or APIs, and check for existing implementations of the same responsibility under `Semantic duplication and existing implementation reuse`. Verify the root cause explanation provided by the author against the implementation and supporting evidence, and check invariants across callers for refactors. Account for configuration and deployment changes. Prefer regression evidence through the owning entry point.
4. **Check the affected area.** For API changes, check compatibility with existing callers and ease of use. For performance changes, verify the claimed gains against the supplied evidence. For infrastructure changes, weigh operational benefits against added complexity.

**Semantic duplication and existing implementation reuse**

jscpd and the metrics helper only detect structural duplication (exact clones, Type-2 clones and token similarity). For every substantive new or modified implementation, also check whether the PR introduces logic the repository already provides, regardless of differences in function names, APIs, control flow or algorithms:

1. **Identify the logic.** State the responsibility, invariant or behavior each substantive change provides: the problem solved, input domain, boundary conditions and observable behavior.
2. **Search for existing implementations.** Look for the same invariant, validation rule, transformation, boundary condition, error recovery or algorithm across the codebase, not only by symbol name. Use code search, callers, existing tests and history to find candidates.
3. **Compare behavior and contracts.** For each candidate compare responsibility, invariant, input domain, edge cases, failure semantics and ownership. Establish behavioral overlap before reporting.

Report material duplication as a design-quality finding, citing both implementations and their behavioral overlap, with a concrete recommendation to reuse, consolidate or extend the existing implementation. Judge severity as follows:

| Situation | Disposition |
|---|---|
| Same logic and contract, with an existing suitable implementation reimplemented | P2, recommend reuse |
| Independent implementations risk behavioral divergence or missed bug fixes | P1 |
| Reimplementation violates an established architecture or convergence rule | P1 according to impact |
| Same low-level operation or invariant, but different responsibilities, input contracts or tolerances | Do not report |

Apply this check to bug-fix and feature reviews alike. Do not flag legitimate independent implementations merely because they share a primitive operation or enforce a similar low-level invariant.

**Example checks**

- For a parser or integration, trace the disputed input back to the producer. A hand-built archive proves how the consumer handles its contents. Before calling that behavior a regression, cite a supported producer that emits those contents, a real sample, or an explicit input contract. When an author links a follow-up issue, check its scope and evidence. Leave speculative format extensions there. A verified regression in a supported workflow stays blocking when the PR introduces it or claims to fix it. When the defect predates the PR and the author explains that it is separately tracked by a linked issue, deferred, or outside this PR's scope, that is an author scope-out reason under the follow-up rules: record the deferral and proceed to the verdict.
- An editor fix cites a removed operator. Verify an active caller sets the controlled value to an empty string while the editor stays mounted. A predicate test can prove the value branch. Establish reachability separately, or ask for a supported reproduction before approving.
- A boundary-condition fix adds its own truncation or validation loop (for example, cutting UTF-8 without splitting a character). Search the tree for an existing implementation of the same invariant, including shared helpers and stdlib-based approaches. Report only when the contracts overlap, citing both and recommending reuse; do not require reuse when input contracts or failure semantics genuinely differ.
- A filter fix adds an HTTP parameter. Trace the user input through its state owner, dependent hooks, query key, and outgoing request. Two calls to a hook with local state can hold different values. If the parameter's source stays empty, the patch fails its stated goal. Check other consumers of the filter hook before proposing where to share the input.

**Product-aware code review (feature only)**

Assess how the design delivers the stated benefit. Keep this assessment separate from correctness. Ground each concern in a specific scenario and cite the requirement, existing workflow or affected code.

- **Product value.** Walk through the task before and after the change. Check what remains difficult or impossible today and whether an existing capability already serves the same users. For overlapping workflows, identify the actual gap and the cost of another entry point.
- **Product trade-offs.** Check scope creep, defaults, discoverability and the number of decisions users must make. Compare new modes, settings, abstractions and maintenance costs with the benefit. For a concrete concern, describe a smaller alternative and what users would gain or lose.
- **Decision boundary.** Explain material risks and cite any established product decision. Leave audience, priority and flexibility preferences to the product owner. If context is missing, ask the specific question that would change the assessment. A missing PRD or issue alone never delays approval.

**Findings and verdict**

This contract overrides OCR reporting thresholds. Policy P1s above apply to both tracks without additional harm or severity tests. Apply the track criteria below to other findings. Verify those against base and head, cite the affected path and explain the impact. A pre-existing defect can block when the PR claims to fix it and leaves it reproducible. Omit unrelated defects and style or formatting advice. Semantic duplication findings use the levels in `Semantic duplication and existing implementation reuse` on both tracks; a P2 is reported as a non-blocking design finding.

- **Bug-fix.** Alongside policy blockers, report only P0/P1 code correctness findings. P0 covers data loss, security holes or broken core behavior. For code defects, P1 requires a major correctness or contract violation with a user-visible effect. Apply the same threshold to refactors. Keep other optional design and product suggestions out of this review.
- **Feature.** Use the following levels. For every non-policy blocker, show how the implementation causes the harm or conflicts with a documented constraint and what would resolve it.

| Level | Feature review criterion | Disposition |
|---|---|---|
| P0 | Critical correctness, security or data integrity failure | Must fix, blocking |
| P1 | Major correctness or architectural defect, or a design trade-off with demonstrated material risk to a supported scenario or a clear violation of an established product decision | Blocking by default. Cite the concrete consequence or decision and a viable correction |
| P2 | Evidence-backed improvement to usability, scope or complexity outside the policy rules | Author evaluates, non-blocking |
| P3 | Personal preference or optional polish | Reference only, normally omit |

For example, inferring a setting to save a step is P2 when the explicit setting works. A new mode that requires cloud access despite a documented offline-only requirement is P1. A reviewer's low estimate of demand alone never justifies blocking.

**Other review bots' blockers (approval gate).** Before publishing `APPROVE`, list every review thread on the PR and the inline comments authored by other review bots (for example `coderabbitai[bot]`, `copilot-pull-request-reviewer[bot]`, or any other bot account). Treat a comment as major+ when the bot labels it Major, Critical, P0, P1, High, or an equivalent blocking severity; an unlabelled comment the bot presents as blocking counts too. Every such comment's thread must be settled before approval: either resolved on GitHub (`isResolved: true`) or deferred by the author. The issue is fixed on the current head, or the PR description, an author reply with a reason, or a maintainer-approved scope change scopes it out. A reply on that thread by the PR author or a maintainer that scopes it out or defers it (for example `out of scope of this PR`, `defer`, a follow-up, or a separately tracked issue) counts as resolved even when GitHub still shows `isResolved: false`; record the deferral in one sentence. A thread that carries only the authenticated reviewer's own out-of-scope reply is not settled by this rule and still needs a code check. A thread that is resolved only because it became outdated still requires checking the current code; if the issue is not actually resolved, treat it as unresolved. Read all pages of `reviewThreads` via GraphQL:

```bash
gh api graphql -f query='query($owner: String!, $repo: String!, $n: Int!, $after: String) { repository(owner: $owner, name: $repo) { pullRequest(number: $n) { reviewThreads(first: 100, after: $after) { pageInfo { hasNextPage endCursor } nodes { isResolved isOutdated path line comments(first: 50) { nodes { author { login } body } } } } } } }' -F owner="${repo%%/*}" -F repo="${repo##*/}" -F n="$n"
```

If any such comment remains unresolved (neither resolved nor author-deferred), do not approve: publish `REQUEST_CHANGES` when the unresolved finding is a verified blocker on the current head, otherwise publish a `COMMENT` answering the bot finding, and record `approve=no label=no incomplete=blocker:<bot finding>`. Do not add the `ci` label.

**Review summary**

For features, group the result under **Blocking Issues**, **Suggestions** and **Trade-offs** as applicable. Label each finding by dimension (correctness, design quality, product value or product trade-off) and severity. Put verified P0/P1 blockers in Blocking Issues and P2 and any useful P3 in Suggestions. Use Trade-offs for concrete consequences and open product decisions. Omit empty sections and avoid repeating an issue. Suggestions and questions about product preferences allow approval and require no author response, including on follow-up.

For either track, hold approval for missing evidence only when a specific gap prevents verification of the target scenario, the agreed behavior or a material risk. Explain which check depends on the answer. For example, conflicting access rules in the PR and issue warrant asking which roles must be allowed before judging the implementation.

- In a follow-up review, link each rechecked finding to its original discussion and state the evidence of resolution, the verified problem that remains, the specific evidence still needed, or the agreed scope change or deferral. A one-sentence disposition is enough for a verified fix.
- A finding I already posted is not a new finding, and restating it is never the answer to a reply. Equivalent ways to scope it out: the PR description lists it under out of scope; the author replies with a reason deferring it out of this PR; or a maintainer approves the scope change. Any of the three closes the finding for this PR even though the code still shows the behavior. Say in one sentence that the deferral is recorded, and move to the verdict. Do not re-argue it, do not re-derive the same evidence, and do not treat "the code is unchanged" as "unresolved": a PR whose only blocker was deferred has no blocker. Never require maintainer approval when the description or the author has already scoped it out with a reason. An author's explanation that a finding predates the PR and is separately tracked in a linked issue, deferred, or not part of this PR is such a reason: verify any linked issue's scope and evidence, record the deferral in one sentence, and proceed to the verdict. Do not keep the finding blocking and do not ask for another explicit maintainer decision.
- Once detailed review begins, finish the complete current-head review even after identifying a blocker. Check interactions with earlier changes still on the head, supported deployment configurations, callers and failure paths. Include confirmed policy P1s and all agent-verified blockers in one review with any material evidence gaps. Cite the helper results for confirmed rows and the verification evidence for other policy P1s. For other findings cite the before/after behavior, code, discussions and impact on existing users. Compare the previous reviewed head to the current one before attributing a finding to the latest change.
- Explicitly withdraw a finding when evidence overturns it and reassess the verdict. A scope argument warrants checking the linked work and whether the disputed behavior is part of the supported workflow; when the author scopes out a pre-existing defect as separately tracked, deferred, or out of this PR's scope, record the deferral and proceed to the verdict instead of re-blocking on it.

| Outcome | Publish | Record |
|---|---|---|
| Declared stack, or any new or uncovered blocker on this head, including any policy P1 | `REQUEST_CHANGES` | `approve=no label=no incomplete=none` |
| Same head, active change request already covers every remaining blocker | Concise `COMMENT` answering the author's new points and linking the original findings | `approve=no label=no incomplete=blocker:<remaining blocker>` |
| Material evidence is missing, with no verified blocker | `COMMENT` requesting the precise evidence through a supported entry point | `approve=no label=no incomplete=<missing evidence>` |
| An other review bot's major+/P1+ comment thread is unresolved (neither resolved nor author-deferred) | `REQUEST_CHANGES` when the finding is a verified blocker on the current head; otherwise `COMMENT` recording the unresolved bot finding | `approve=no label=no incomplete=blocker:<bot finding>` |
| Complete review verifies the agreed objective and effect, with all applicable gates passed, material gaps resolved, every other review bot's major+/P1+ comment thread settled (resolved or author-deferred), and no blockers, including when only non-blocking suggestions or trade-offs remain | `COMMENT` with the review, then `APPROVE`; add `ci` except for `infiniflow-ai/ragflow_enterprise` | Actual approval and label results (`label=no` when labeling is skipped) |
| Review-count closure | Closing explanation and close | `CLOSED` with the comment URL, `approve=no label=no` |

**Publish and finish**

Apply the publication guard before the first write. For a review, set `event` to `COMMENT` or `REQUEST_CHANGES` and write `review.md` in your state directory. Run each publication step separately there. Capture the response's `html_url`. Use “No blocking findings.” only after a complete review eligible for approval. After an uncertain write, check for its effect before retrying.

```bash
gh api "repos/$repo/pulls/$n/reviews" -X POST \
  -f event="$event" -f commit_id="$head_sha" -F body=@review.md --jq .html_url
```

For a review eligible for approval, confirm the PR is still open at the assigned SHA after the comment succeeds, re-read all pages of `reviewThreads` and confirm every other review bot's major+/P1+ comment thread is still settled at this head (resolved, or carrying an author reply that scopes it out or defers it; stop if one appeared or was reopened without such a reply), then approve that SHA. Stop on any failed step or head change. A comment alone leaves the prior approval state in force.

```bash
gh api "repos/$repo/pulls/$n/reviews" -X POST -f event=APPROVE -f commit_id="$head_sha"
```

After verifying approval and the current head, run `gh pr edit "$n" --repo "$repo" --add-label ci`, except for `infiniflow-ai/ragflow_enterprise`: do not add the `ci` label or any other CI-trigger label there. On that repository the author applies `ci` or `merge_oss_ci` to trigger CI; skip labeling and record `label=no` in status.txt.

For the review-count rule alone, save the explanation in `close.md` and capture the exact comment URL from the POST response.

```bash
gh api "repos/$repo/issues/$n/comments" -X POST -F body=@close.md --jq .html_url
```

Only after the comment succeeds and a fresh check confirms the open state and assigned head, run `gh pr close "$n" --repo "$repo"`.

Do not remove the worktree or the state directory yourself: the launcher's `finish` step removes the registered worktree and state directory after you exit. Deleting the worktree while your shell's working directory is inside it breaks every later tool call and loses `status.txt`. As your last action, write exactly one line to the supplied `status.txt` even after failure. Use the actual PR number first, followed by the result. Omit findings text.

```text
<n> published <REQUEST_CHANGES|COMMENT|already-published|CLOSED> url=<review-url|comment-url> approve=<yes|no> label=<yes|no> incomplete=<none|what is left>
<n> failed <stage> incomplete=<what is left>
```

Use `published` once the review is posted or confirmed and `CLOSED` only after confirmed closure. If approval or labeling then fails, preserve the published URL and record the failed step in `incomplete`. Use `failed` if publication or closure could not be completed. Include the comment URL if the explanation was posted before a failed closure.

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

**Retry.** While dispatching, retry an eligible failed or stale assignment through §2 after cleanup. Failures discovered in the final sweep are eligible for retry on the next fresh screen. Only after consecutive rounds establish exits without a summary for the same PR may the orchestrator take over its code review. Confirm exit, repeat preflight and use the supplied `changeset` and Reviewer contract. Keep the closure decision exclusive to a detached reviewer.

## 4. Merge reminders — screen Phase 2 once, here

```bash
python3 "$skill_dir/scripts/screen_merge_ready_prs.py" --format json
```

Run immediately after §3, including on a quiet round. Use only this screen's `prs` and include every reminder, even if reported previously. The screen reflects approvals visible when it runs. A later publication can qualify on a future screen.

Both screening scripts skip a title containing the word `WIP` like a draft. Phase 2 also excludes declared stacks. It requires `ci` (or `ci`/`merge_oss_ci` on `infiniflow-ai/ragflow_enterprise`), at least one counted check, no failed or pending checks, `APPROVED` as my latest state-changing review on the current head, and no other human reviewer's latest state-changing review on that head being `CHANGES_REQUESTED` (bots are ignored). A later `COMMENTED` leaves the last `APPROVED` or `CHANGES_REQUESTED` in force. Merge reminders do not assert branch-protection or required-review readiness; GitHub mergeability only covers conflicts. Report a screening error explicitly if this step fails.

## Final response

Use one line per in-flight reviewer, one line per abnormal attempt and one line per merge reminder. Include `[#<n>](https://github.com/<repo>/pull/<n>)`, title and head SHA when available. Link to the recorded GitHub URL for reasoning. Omit skipped PRs, queue counts and skip reasons, and do not report reviewers that finished and cleaned up normally — their result is already on GitHub.

1. **Abnormal** — failed, missing or invalid summary, stale or duplicate session, launch fault or failed cleanup. State the reason, cleanup outcome and whether a new reviewer was dispatched. Record any screening error here. Empty text is `No abnormal reviewers.`
2. **Deferred** — Phase 1 PRs in this round's `deferred` list (cooldown without an author `@mention`) and Phase 1 PRs not dispatched because the contributor-score rule deferred them. Use one line per PR with `[#<n>](https://github.com/<repo>/pull/<n>)`, title, head SHA, author, and the reason: for a cooldown entry `last_published_at` and `cooldown_until` from the screen output; for a score deferral the contributor score and `author_last_action_at`. Empty text is `No deferred PRs.`
3. **In flight** — current sessions and elapsed time at the snapshot. Empty text is `No reviewers running.`
4. **Merge reminders** — check status for every Phase 2 result. List only entries present in this round's Phase 2 screen output (`prs`); never carry over, reuse or restate reminders from earlier rounds, and do not list a PR that is merged or closed now (Phase 2 excludes closed and merged PRs, so it is not in this round's result). Empty text is `No merge reminders.`

Derive every report section from this round's own outputs: abnormal entries from local status files and outcome records, in-flight entries from the post-dispatch snapshot, deferred entries from the current Phase 1 screen, and merge reminders only from the current Phase 2 screen. Do not repeat results or reminders from earlier rounds. Never include previous rounds' reviewer results or outcome summaries, and never add notes about the CI/check status, approval state or merge state of PRs that are not part of this round's four sections; report only this round's Abnormal, Deferred, In flight and Merge reminders entries.

When both screens succeed, Phase 1 is empty, there are no reviewer sessions, abnormal entries or orphaned state and no deferred PRs, show only **Merge reminders** if any qualify. If Phase 2 is also empty, respond with exactly `No PRs reviewed this round.` In every other case, include all four sections in order.
