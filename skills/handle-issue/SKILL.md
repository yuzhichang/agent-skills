---
name: handle-issue
description: "Run one round of upstream GitHub issue handling. Scan and classify open issues, build confirmed close plans (old-version <1.0 issues, stale Feature Requests, stale-code bug reports whose cited files/symbols were removed or changed on main, unreproducible bugs), answer or request clarification on [Question] issues, fix grouped [Bug] issues in worktrees and open PRs, skip issues already linked to a PR, and reconcile issues referenced by PRs (close merged fixes, deduplicate competing PRs, take over PRs with no author activity for 7 days). Use when asked to triage or clean up open issues, close old-version or stale Feature Request issues, scan stale bug reports, answer [Question] issues, handle [Bug] issues, or process issues linked to PRs."
---

# Handle Issue

Run from inside the checkout under review. Set `skill_dir` to the absolute directory containing this file and `repo_root` to the checkout root. Create a working directory outside the repository (for example `/tmp/handle-issue-round`) for scan, plan and result files; never commit those files. The scripts resolve the GitHub repository from `upstream` (falling back to `origin`) and the account from the authenticated `gh` session; pass `--repo owner/repo` to override.

Pick the mode from the user's request before running anything:

- **Old-version cleanup** — close open issues whose reported RAGFlow version is below 1.0.
- **Stale Feature Request cleanup** — close Feature Request issues with no activity for 6 months as `not planned`.
- **Stale-code bug report scan** — find `[Bug]` reports whose cited files/symbols no longer exist or changed on current `main`, verify replacement behavior, and close verified stale reports.
- **Question round** — answer `[Question]` issues from current `main`.
- **Bug round** — filter, reproduce, group and fix `[Bug]` issues in worktrees and open PRs.
- **Linked-PR reconciliation** — handle issues referenced by PRs: close merged fixes, deduplicate competing PRs, take over kept PRs whose author has been inactive for 7 days.

The cross-cutting rules below apply to every mode.

## Prerequisites

The skill needs `python3` (3.8+), `git` and an authenticated `gh`. Check them before a round:

```bash
python3 "$skill_dir/scripts/preflight_check.py"
```

Fix every `MISSING` item before continuing. If this environment needs a proxy for GitHub, export the proxy variables before running any command. Use the narrowest scope that satisfies the request; do not run unrelated modes.

## 1. Scan open issues

```bash
python3 "$skill_dir/scripts/scan_issues.py" --inactive-months 6 --format json > "$work/scan.json"
```

The script fetches every open issue (paginated, PRs excluded) and emits one report ordered by issue number (oldest first) plus top-level `repo`, `now`, `cutoff`, `counts` and per-issue:

- `kind`: `bug` (`[Bug]` in title), `question` (`[Question]`), `feature` (title contains `Feature Request`, case-insensitive), otherwise `other`.
- `body`, `author`, `created_at`, `updated_at`, `url`, `labels`, `comments_count`, `reactions_total`.
- `version_field_values`, `version_mentions`, `reported_versions`, `has_under_1_version`: under-1.0 version tokens with the surrounding evidence context. Tokens come from structured version fields (`### RAGFlow version`, `**RAGFlow Version**: ...`) or from text with a version/deployment keyword. `version_mentions` keeps every mention with its context; `reported_versions` keeps the ones that look like the reporter's own version.
- `inactive`: `true` when `updated_at` is before `now` minus the calendar-month window (only with `--inactive-months`).

Use `--kind bug|question|feature|other` to restrict the output; pass `--now` only to reproduce a fixed cutoff.

## 2. Resolve linked PRs

```bash
python3 "$skill_dir/scripts/linked_prs.py" --issues 1234,5678 --format json > "$work/links.json"
```

`--issues-file FILE` accepts one issue number per line; `--format text` prints a compact summary. The script combines both reference sources for each issue:

- `closedByPullRequestsReferences` — PRs that claim to close the issue;
- timeline `CROSS_REFERENCED_EVENT` items whose source is a PullRequest — catches PRs that only say `Refs #N` or mention the issue.

Per issue it returns `prs` (deduplicated union with `number`, `state`, `merged`, `merged_at`, `title`, `url`, `body`, `author`, `head_ref`, `base_ref`, `repository`, `same_repo`, `sources`, `cross_ref_events`, `closes_issue`), `has_linked_pr`, `has_same_repo_pr` and `error`. `closes_issue` is true when the PR title/body contains a closing keyword for this issue (`Fixes/Closes/Resolves #N`). A non-zero exit code or an `error` means the link state is unknown: never treat a failed lookup as "no linked PR". Report unresolved issues explicitly.

**Linked-PR relevance rule.** Ignore invalid linked PRs: a PR that is closed without merging (even if it claimed to fix the issue) and a cross-referenced PR that does not claim to fix the issue (`closes_issue=false` and no explicit fix statement) are not active work and do not block stale-code, close or fix decisions. A **valid linked PR** is an open PR that explicitly fixes the issue (`closes_issue=true` or a clear fix statement) or a merged PR that does so. Before investigating, reproducing or opening a PR for an issue, check its valid linked PRs: if one exists, skip the issue for fix work and route it to **Linked-PR reconciliation** instead. If all linked PRs are invalid, ignore them, continue the stale-code/bug evaluation normally, and report why each linked PR was ignored. If you already opened a duplicate PR for an issue that has a valid linked PR, comment on your PR naming it and close your PR; do not try to merge it. Pure close-criterion rounds (old-version, stale Feature Request) still select by their own criterion unless the user says otherwise.

## 3. Close plan and confirmation gate

Build every batch close from a scan report; never close issues straight from the scan.

```bash
python3 "$skill_dir/scripts/plan_close.py" plan \
  --scan "$work/scan.json" \
  --criterion under-1 --reason completed \
  --comment-template "Closing as an old-version issue: reported on RAGFlow {version} (<1.0), which predates the current 1.0 main line." \
  --output "$work/close-plan.json" --markdown "$work/close-plan.md"
```

`plan` selects issues, renders one comment per issue, writes the plan JSON and prints a markdown plan grouped by version bucket with a plan digest. Selection options:

- `--criterion under-1` — issues with `has_under_1_version`.
- `--criterion stale-feature` — `kind=feature` and `inactive=true`; requires a scan created with `--inactive-months`.
- `--issues N,N,...` — restrict to explicit issue numbers; combined with a criterion it intersects the two sets. Unknown numbers fail without writing a plan.
- `--reason completed|not planned` — GitHub close reason.
- `--comment-template TEXT` — comment applied to every issue; placeholders `{number}`, `{title}`, `{version}`, `{url}`. Omit to close without a comment.
- `--comments-json FILE` — JSON object mapping `"<issue number>"` to a per-issue comment; overrides the template for those issues (use for answers and one-off explanations).

**Confirmation gate.** Present the complete printed plan (numbers, versions/titles, reason and any comment) to the user and wait for explicit confirmation before applying. Do not run `apply` in the same turn as the plan unless the user already confirmed that exact plan earlier in the conversation. If the user confirms only a subset or a bucket (for example `0.8–0.19`, `0.20–0.25`, `0.26.x`), rebuild the plan with `--issues` (and the criterion) and present/confirm that revised plan.

```bash
python3 "$skill_dir/scripts/plan_close.py" apply \
  --plan "$work/close-plan.json" --digest <digest-from-plan> \
  --results "$work/close-results.json"
```

`apply` refuses a digest that does not match the plan. It closes issues serially, confirms each issue's state before closing, skips already-closed issues without commenting again, retries transient failures with backoff, and verifies each issue is `CLOSED` afterwards. A non-zero exit or `failed` list means those issues remain open: inspect their errors, rebuild a plan for what remains, and obtain confirmation before retrying. Report closed, skipped and failed counts with any errors.

**Other batch writes** (commenting on or closing several PRs, posting several issue comments) follow the same write discipline: strictly serial, at least 2 seconds between writes, retry after a check shows the target is still open, and never high-concurrency writes. GitHub's secondary rate limit rejects concurrent comment/close writes with `was submitted too quickly (addComment)`.

## 4. Old-version cleanup

1. Scan all open issues; candidates are issues whose **reported RAGFlow version is below 1.0** (for example a `### RAGFlow version` field of `v0.17.2`, or text like `RAGFlow v0.27.2`).
2. Review `version_field_values` and `version_mentions` before planning. Include an issue only when an under-1.0 token is the reporter's own RAGFlow deployment/version. Exclude evidence that is only:
   - a historical comparison (`before 0.19`, `upgraded from 0.24`, a Python-backend release comparison);
   - another component's version (`infinity v0.7.3`, `pdf_oxide v0.3.78`, Ollama, vLLM, dependency versions);
   - a metric, probability or unrelated decimal.
   Exclude issues actually reported on v1.0 where 0.x is only contrast. Include mixed reports that list an under-1.0 version (for example `0.27.2 & v1.0.0rc1`) and record all reported under-1.0 tokens. The script keeps evidence context; the exclusion judgement is yours, and explicit `--issues` removes false positives.
3. Group by the buckets produced by the plan (`0.8–0.19`, `0.20–0.25`, `0.26.x`, `0.27.x`). Present the complete plan; the user may approve everything or selected buckets.
4. Default comment: `Closing as an old-version issue: reported on RAGFlow {version} (<1.0), which predates the current 1.0 main line.` If the user supplies a reason, use it verbatim. For `<1.0` bug reports where the policy is to accept only PRs, e.g.: `Closing as a <1.0 issue: for RAGFlow versions <1.0 we no longer accept bug reports, only PRs. If you have a fix, please submit a PR targeting the 0.27.x branch.` Do not add comments when the user asks for a silent close.
5. After confirmation apply the plan and report counts; verify the open count drops by the closed count.

## 5. Stale Feature Request cleanup

1. Scan with `--inactive-months 6`.
2. Select `--criterion stale-feature`: title contains `Feature Request` (case-insensitive) and `inactive=true` (`updated_at` older than 6 calendar months before now — no comments, commits, reactions or other activity).
3. Plan with `--reason "not planned"` and **no** `--comment-template` (silent close with reason `not planned`).
4. Present the full list (numbers and titles) and wait for confirmation, then apply. Report closed/skipped/failed counts and the resulting open count.

## 6. Stale-code bug report scan

Use when asked to find stale bug reports that are candidates for direct closing because their cited code was removed, moved or replaced after the report was filed.

1. Fetch the target branch and scan `[Bug]` issues:

```bash
git fetch upstream main
python3 "$skill_dir/scripts/scan_issues.py" --kind bug --format json > "$work/scan.json"
python3 "$skill_dir/scripts/scan_stale_refs.py" --scan "$work/scan.json" --format json > "$work/stale.json"
```

`scan_stale_refs.py` resolves the target ref from `upstream/main` (falling back to `origin/main`; pass `--ref` / `--repo-root` to override) and does not call GitHub. It extracts cited repo paths, CLI flags, environment variables and identifier-like symbols from each issue, then checks them against that ref:

- `paths[]`: `exists_on_main`, and for missing paths the latest deletion commit (`commit`, `date`, `subject`, `pr`, `pr_url`) plus `same_basename_paths` that still exist;
- `symbols[]`: `found_on_main`, matching `files`, `match_count`; flags are also matched without leading dashes so Go/Python flag declarations are found;
- `workspace_commit` / `image_version` from structured headings (reports often use a commit hash instead of a semver, so §4's version filter misses them);
- `signals` (`missing_path`, `deleted_path`, `missing_symbol`) and `candidate` (any cited path or symbol missing).

Use `--only-candidates` to keep only flagged issues; `--format text` prints a compact evidence summary. A failed script or ref lookup is an error, never evidence that the report is stale.

2. Review the raw evidence; do not close from the script alone. For each candidate, trace the reported behavior on current `main`:
   - Locate the replacement with `git grep -n` / `git log -S` using the extracted flags, env vars and symbols; inspect current implementation, tests and any later commit that tightened the behavior.
   - **Keep open** when a cited path only moved/renamed, the same logic still exists, or the reported defect still reproduces on current `main` or its replacement.
   - **Close as stale** only when the cited code is gone and the replacement/current code no longer exhibits the reported defect (removed feature, fixed behavior or redesigned contract). Cite the deletion commit/PR/date, current behavior with `file:line`, and later fix commits in the close comment.
   - **Needs input** when the fix is partial, or the report involves a side branch whose support is a maintainer policy decision; keep open or report the question instead of guessing.
3. Check any branch named in the report before deciding: query its head and last commit (`gh api repos/<repo>/branches/<branch>` or `git ls-remote`). A stale snapshot branch (old last commit, not maintained) does not keep a main-branch defect alive, but record the caveat and let the core team decide support; if the branch is actively maintained and still has the defect, do not close.
4. Report candidates in a table with issue number/title/date, reported version or commit, cited paths/symbols, existence/deletion commit/PR/date, replacement behavior, branch notes, linked PRs and verdict (`close-stale`, `keep-open`, `needs-core-team`, `ask-reporter`).
5. For verified `close-stale` issues, prepare a per-issue comment map (`$work/stale-comments.json`) and plan with explicit `--issues` and `--comments-json`, reason `completed` (or the policy reason the user specifies), then follow §3's confirmation gate and apply. Example: a report citing `api/ragflow_server.py` and `api/db/init_data.py` filed before the Python-to-Go removal shows both paths deleted by `(#20306)`; verify that the Go replacement no longer falls back to a public default password, note any stale `main_backup` branch, then close with the evidence.

## 7. Question round

1. Scan with `--kind question` and read each issue body.
2. Answer from the **current `main`** implementation, configuration and docs — never from an older release, removed legacy code, or memory. Cite concrete files/config/behavior when useful.
3. Decide per issue:
   - **Answer fully covers the question**: post the answer and close the issue (`completed`).
   - **Question is ambiguous or lacks required context** (version, deployment mode, exact error, configuration, reproduction): ask specific clarifying questions and keep the issue open. Do not guess or close.
4. Prepare a JSON map of issue number → answer comment in `$work/answers.json`, then build a plan with `--issues <confirmed or candidate numbers> --comments-json "$work/answers.json" --reason completed`.
5. If the user's request explicitly authorizes direct closing when the answer covers the question ("直接关闭"), apply the plan after presenting the outcome; otherwise present the close list and wait for confirmation first.
6. Apply with `plan_close.py apply`; report which issues were answered and closed, and which remain open awaiting clarification.

## 8. Bug round

Run these steps in order, once each:

1. **Old-version filter.** Scan `--kind bug`; select under-1.0 evidence using §4's rules. Present and close those issues via §4's confirmation gate.
2. **Insufficient information.** For each remaining bug, if the report lacks what is needed to start reproduction (repro steps or failing call, version/commit, logs/stack trace, relevant config), comment requesting those specific missing details and keep it open. Do not guess a fix or close it as unreproducible.
3. **Linked PR check.** Resolve linked PRs for the remaining issues (§2), ignoring invalid links (closed unmerged or non-fixing cross-references). Skip issues with a valid open linked fix PR. If a valid linked PR is already merged and explicitly fixes the issue, route to §9 to close it. If you opened a duplicate PR, comment referencing the existing valid linked PR(s) and close your PR. With only invalid linked PRs, continue reproduction and stale judgment normally.
4. **Reproduce on current `main` and verify the report's root cause.** Create a worktree from the latest `upstream/main` (`git fetch upstream main`; `git worktree add "$work/repro-<n>" upstream/main`), read the issue and trace the owning code path on current `main`, including middleware, request/response wrappers and configuration that own the affected state. Do not accept the report's causal claim at face value, and do not reject it because a library or the standard library appears to handle the case: application middleware can defeat library behavior (for example, replacing `c.Request` with a `WithContext` copy hides `MultipartForm` from `net/http`'s request-end cleanup). Run a focused test or minimal probe that mirrors the real chain (normal path vs wrapped path) and record commands and output.
   - If the reported premise is inaccurate but the defect still reproduces through another mechanism, treat it as real and document the corrected root cause in the fix and PR description/commit message.
   - **Cannot reproduce because current code no longer exhibits the bug** (code path removed/changed/fixed, or the claimed behavior does not occur on the real request path): comment explaining what was checked/observed and close with `reason=completed` via a per-issue comment plan.
   - **Cannot run the reproduction because of missing environment/information** (credentials, external service, private data): request the missing detail and keep open — do not claim the bug is gone.
   - Search every entry point and sibling handler for the same pattern (for example all `ParseMultipartForm` / `FormFile` call sites) so the fix covers the full affected surface.
5. **Group and rank reproduced bugs.** Cluster by root cause/description. Rank clusters by heat: `reactions_total` descending, then `comments_count` descending, then oldest issue number first. Create **one worktree per cluster** from latest `upstream/main` and fix all issues in that cluster together.
6. **Fix and open one PR per cluster.** Make the smallest fix on the owning code path, add a focused regression test, run the repository's standard targeted test command (in ragflow: `bash build.sh --test ./path/to/package/...`), format the changed files (e.g. `gofmt -w`), and verify the test fails before / passes after when feasible. Follow the repository PR template: summary, current state (entry point `file:line`, observed vs expected, root cause and target branch SHA), what changed, evidence (before/after commands and results, tests, anything not verified). Link every issue fixed (`Fixes #N`). Push the branch to your fork and open the PR against `main`; trigger CI per repository convention (ragflow uses the `ci` label). Do not merge in this mode; merging goes through §9/§10.

## 9. Linked-PR reconciliation

For issues referenced by PRs (from the current request or the bug round):

1. Query all linked PRs with `linked_prs.py` (use `--issues-file` for larger lists). Ignore invalid links (closed unmerged PRs and non-fixing cross-references) for reconciliation decisions; keep them in the report as ignored.
2. **Merged fix**: if a linked PR is merged and explicitly states it fixes the issue (closing keyword or clear statement in body/title), verify the current `main` contains the fix, then close the issue with a comment citing the merged PR and the changed behavior. If the merged PR only partially addresses the issue, comment what is fixed and what remains, and keep the issue open.
3. **Multiple PRs competing for one issue**: compare the open candidates and keep the best one; close the others with a comment explaining the duplicate and naming the kept PR. Do not close merged PRs. Quality bar, in priority order:
   - fixes the issue's root cause completely (not a partial workaround) with minimal, focused scope;
   - includes regression tests and reproducible evidence, and its description covers the repository PR template;
   - CI is green (or only infrastructure failures that rerun clean) and the PR is mergeable;
   - has passing review/approval state on the current head;
   - when still tied, prefer the smaller focused diff and the author who has been responsive.
   Close the losing PRs serially (2-second spacing, check open state first).
4. **Take over kept PRs with no author activity for 7 days.** For each kept open PR, compute the PR author's last activity across author commits (ignore committer-only branch updates/rebases), issue/PR comments by the author, and reviews submitted by the author. If none is within the 7 days before now (UTC), take over and advance:
   1. Inspect PR state first: current head, conflicts/mergeability, CI, unresolved review or bot blocker threads, `maintainerCanModify`, and the author fork branch. Verify the remote branch head before pushing.
   2. Create a worktree from `refs/pull/<n>/head` (fetch `upstream pull/<n>/head`) and update it onto the latest `upstream/main`. Prefer rebasing the PR commit(s) onto `upstream/main` when merging would drag thousands of unrelated upstream files through repository pre-commit hooks; resolve conflicts, format changed files, and never bypass hooks with `--no-verify`. When rewriting history, preserve the original author and add the maintainer as `Co-authored-by:`. Push to the author's fork branch only when permitted (`maintainerCanModify` is true or maintainer rights allow): `git push --force-with-lease=<branch>:<expected-old-sha> https://github.com/<author>/ragflow.git HEAD:refs/heads/<branch>`. If pushing is not permitted, report the blocker and keep the work local; do not open a duplicate PR for the same issue.
   3. Fix the code and tests so the root cause is accurate. Refactor before review when metrics would block: run the handle-pr `review_metrics.py` helper with the trusted `jscpd` 5.4.4 binary; avoid increasing cyclomatic complexity of existing large functions (extract a small helper instead of adding branches inside the handler), remove exact/structural test clones with shared helpers, and reuse or consolidate existing implementations instead of adding parallel ones. Confirm before/after behavior by running the focused regression tests with the production fix temporarily reverted in a separate worktree; run the full touched package tests and formatting.
   4. Update the PR description to the repository template: exact target base SHA, entry points (`file:line`), observed vs expected, corrected root cause (including middleware/request-copy mechanics when applicable), smallest complete change, deployment impact and out-of-scope items, and before/after evidence with revisions. Keep the commit message root cause accurate; validate the body with the repository PR quality script when available.
   5. Comment on the PR stating the takeover (author inactive for over 7 days) and summarizing the changes; add the `ci` label where CI is label-triggered (ragflow) and wait for CI. Rerun an unrelated infrastructure failure at most once; report unresolved failures.
   6. Before merging, satisfy the merge gate in §10 on the current head; re-run the review whenever the head changes. Respect the handle-pr review cooldown: avoid posting additional PR comments while waiting (your own recent comment defers detached review dispatch). After the cooldown, run the Phase 1 screen, prepare the reviewer state/prompt with the full contract, dispatch the detached reviewer with an explicit model, wait for its publication, and verify `APPROVED` on the exact current head.
   7. Squash-merge via the merge gate, verify the merge commit message is a single line, then close linked issues with a comment citing the merged PR (partial fixes: comment and keep open). GitHub may leave a linked issue open even when the PR body says `Fixes #N`; verify state and close it explicitly. Reap reviewer state/worktrees afterward.
   If the author was active within 7 days, leave the PR to the author and report it as active.
5. Report per issue: linked PRs and states, merged fixes closed, duplicates closed, active PRs left alone, takeovers pushed, review/CI state and merges.

## 10. Merge gate and cross-cutting rules

**Merge gate.** Never merge a PR unless the current head has passed a **handle-pr review-contract review** (the detached reviewer approved that head). Green CI or manually reading the diff does not substitute. After any push that changes the head, re-run the review contract on the new head. Use the `handle-pr` skill's review contract when it is installed.

Merge mechanics: use squash merge with the reviewed head as an explicit `sha` guard, `merge_method: squash`, an explicit single-line `commit_title` of the form `<PR title> (#<n>)`, and an empty `commit_message` body. Verify the resulting merge commit message is a single line via the API before closing issues. Do not add AI/tool attribution trailers.

**Linked-PR skip** applies whenever fix work or a new PR is considered (§2). **Confirmation gate** applies to every batch close (§3). **Batch writes** are serial with state checks, never parallel.

## Final report

Lead with what was done per mode: scanned counts, closed/skipped/failed counts and reason, issues left open with linked PRs or awaiting clarification. Include links/numbers for opened PRs, merges, takeovers and any unresolved lookup or apply errors. Never claim an issue was closed or a PR was updated unless the command verified the resulting state.
