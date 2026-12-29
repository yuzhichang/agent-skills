# Handle blocking PRs

A blocking PR is an open PR that cannot proceed until the author acts. There are three classes:

- **Conflicting for 7 days** — the PR is in conflict with its base and the author has neither commented nor committed for 7 days.
- **`CHANGES_REQUESTED` for 7 days** — the PR remains in `CHANGES_REQUESTED` and the author has neither commented nor committed since the latest `CHANGES_REQUESTED` review.
- **CI failure for 3 days** — the current head has a failed check and the author has neither commented nor committed since the failure.

When the user asks to handle blocking PRs, such as `处理阻塞PRs` or `blocking PRs`, or to handle open PRs whose CI is currently failing, run these standalone steps in order instead of §§1–4.

1. Only when the request includes closing blocking PRs, run:

```bash
python3 "$skill_dir/scripts/tidy_prs.py" --repo "$repo" --apply
```

The script closes PRs that are in conflict with no author comment or commit for 7 days and blocking PRs in `CHANGES_REQUESTED` for 7 days when the author has neither commented nor committed since the latest `CHANGES_REQUESTED` review, reports PRs whose current head has failing CI checks and no author activity since the CI failure for 3 days as `ci_failed_candidates` for agent review (the agent checks whether the failure is related to the PR and closes the PR when the author has not fixed it in time; the script does not close these itself), then runs GitHub's "Update with rebase" on remaining open PRs whose latest commit is at least 14 days old. Skip this whole step when the request is only about failing CI, so unrelated PRs are not closed or rebased.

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
- **Unrelated and `retried` is true:** do not rerun again. The run has already been retried and failed; analyze the root cause instead. Read the failed job log and the repository's CI configuration (workflow file, tooling, runner environment, dependency setup). If the cause lies in the repository and can be fixed there, reproduce it in the local working checkout (`repo_root`), fix it, verify the affected check passes locally, commit, and open a fix PR against the repository's default branch with the root-cause analysis and verification evidence. If the cause is external infrastructure (for example a runner disk or permission error, or an upstream outage) that the repository cannot fix, do not open a PR; report it. After the fix PR merges, rebase the affected open PRs with GitHub's Update with rebase, wait for their new CI runs, and report whether the failure is resolved. PRs whose rebase fails with a conflict are left to the author.
- **Unrelated with `retried` null (unknown attempt) or `kind` status-context:** do not rerun automatically; report it as unresolved for manual handling.
- **Related:** post one comment on the PR mentioning the author (`@<author>`) asking them to resolve the CI failure promptly. Name the failing checks with the failing test, file or log evidence, link the failed run, write in English, and read existing comments first so the same request is not repeated for the same head and failure. Post serially with a short pause and record the comment URL:
  ```bash
  gh api "repos/$repo/issues/$n/comments" -X POST -F body=@comment.md --jq .html_url
  ```
  If the related failure is on the current head and the author has still not committed or commented for 3 days while an active `CHANGES_REQUESTED` review remains, close the PR with the failing check names and ask the author to fix them and reopen if the work is still necessary.
- **Inconclusive:** make no write; list the PR for manual review.

Report the script's blocking-PR summary (closed PRs and rebase failures) and the CI handling results grouped as reruns triggered, unrelated failures still failing after a rerun (with root-cause analysis, fix PR links and rebase/verification outcomes when a fix was submitted), related failures with the `@author` comment links, and unresolved cases. Include PR links, failed check names and run links.
