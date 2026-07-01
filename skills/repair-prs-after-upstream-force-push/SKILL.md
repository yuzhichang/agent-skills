---
name: repair-prs-after-upstream-force-push
description: When `upstream/main` is force-pushed (history rewrite / commit-title rewrite) and many open PRs end up carrying stale commits from the old `main` lineage, this skill walks you through mechanically scanning every open `base=main` PR, classifying each as CLEAN or AFFECTED via left-right commit-title dedup against current `upstream/main`, and rebuilding writable affected branches on top of fresh `upstream/main` via clean cherry-pick + `--force-with-lease`. Covers exhaustive GitHub REST scan (avoiding `gh pr list --limit` traps), per-PR serial execution to avoid worktree contamination, the keep/drop rule for `>`-side commits, the merge-commit exception path, and the four non-takeover outcome classes (REPAIRED/ALREADY CLEAN/AUTHOR-FOLLOW-UP/BLOCKED/AFFECTED-PAUSED). Use when PRs look "polluted" with duplicates after an upstream main rewrite, when `git log upstream/main...<branch>` shows commits that should not be there, or when you need a deterministic mechanical procedure to repair or hand off many PRs at once.
---

# Repair PRs After `upstream/main` History Rewrite

A mechanical, serial procedure for cleaning up many open PRs whose branches were polluted by an `upstream/main` history rewrite (force-push / commit-title rewrite). Designed for repositories that use **squash merges**, where duplicate commit titles across `upstream/main` and a PR branch are a reliable signal of old-lineage pollution.

## When to use

Use this skill when **all** of the following are true:

- `upstream/main` was force-pushed or its commit titles were rewritten, and many open PRs now look polluted.
- The repository uses squash merges (or any convention that gives every squash commit a stable, identifying title such as a PR number).
- You have push access to most of the affected PR source branches and can rebuild them on current `upstream/main`.
- You need a deterministic, mechanically-checkable procedure, not heuristics.

Do **not** use this skill if:

- The repo uses merge commits with non-identifying titles — duplicate-title detection will not work.
- You are not authorized to push to other contributors' PR branches.
- The pollution is a single PR (just cherry-pick what you need by hand).

## Core insight (the rule that makes everything else work)

```bash
git log --oneline --left-right upstream/main...<pr-branch>
```

Read the output:

- `<` commits = commits on `upstream/main` not on the PR branch
- `>` commits = commits on the PR branch not on `upstream/main`
- `=` would mean equal, never appears with three-dot syntax

**Mark the PR `AFFECTED` if and only if any commit title appears on both `<` and `>` sides.** Otherwise mark it `CLEAN`.

This works because:

- Squash merges produce stable, identifying commit titles (typically the PR number).
- After a force-push / title rewrite, old-lineage `main` commits reappear with the **same titles** under new SHAs.
- If a PR branch carries the same title as a current `main` commit, that title is a leftover from the old lineage, not new PR work.

Commit counts and merge-base are supporting context only. **Title duplication is the deciding signal.**

### False-positive guard for generic titles

The title-dedup rule is highly reliable when squash titles are identifying (for example, include PR numbers).
For very generic repeated titles such as `fix lint`, `update dependencies`, or `wip`, treat overlap as a
**manual-review checkpoint** before dropping:

1. Compare the candidate `>`-side commit diff to the matching `<`-side commit diff.
2. If the diffs are materially the same, keep the default behavior (drop as pollution).
3. If the diffs differ meaningfully, preserve the `>`-side commit and mark the PR for manual handling notes.

This guard prevents accidental removal of legitimate author work that happens to share a common title.

### Decision model: title first, content second

Use a two-layer model so the workflow stays mechanical at scale without giving up safety:

1. **Primary classifier (default):** title-dedup on `<` and `>` sides.
2. **Secondary verifier (targeted):** content-dedup only for ambiguous overlaps.

Apply content-dedup when at least one of these holds:

- Duplicated title is generic (`fix lint`, `wip`, `update dependencies`, etc.).
- The PR author explicitly claims meaningful new work under a repeated title.
- The overlap count is low but the business impact of a mistaken drop is high.

Keep the process deterministic by recording in notes whether the duplicated title was resolved by
`TITLE-ONLY` or `CONTENT-VERIFIED`.

### Content-dedup quick check (targeted)

For one duplicated title pair (`<sha_main>` vs `>sha_pr`), compare stable patch identity first:

```bash
left_patch_id="$(git show <sha_main> | git patch-id --stable | awk '{print $1}')"
right_patch_id="$(git show <sha_pr> | git patch-id --stable | awk '{print $1}')"

if [ "$left_patch_id" = "$right_patch_id" ]; then
	echo "same content -> safe to drop >-side commit"
else
	echo "different content -> keep >-side commit and mark CONTENT-VERIFIED"
fi
```

If patch IDs differ but you still suspect semantic equivalence (for example after heavy conflict
resolution), run a manual diff review before deciding.

## Global constraints (do not violate)

These apply to the entire workstream:

- Do **not** close PRs (ever).
- Do **not** run tests.
- Do **not** add labels.
- Do **not** use heuristics to skip scan coverage — every open `base=main` PR must be classified.
- Do **not** preserve polluted merge commits from the old `main` lineage in a repaired branch.
- If conflict resolution requires creating a **new** commit during repair, set that commit's author to the original PR author, not the repair operator.
- Do **not** start a push for one PR and switch branches before the push fully exits.

## Exhaustive scan (no shortcuts)

Use **paginated GitHub REST**, not `gh pr list --limit`:

```bash
gh api repos/<owner>/<repo>/pulls --paginate -X GET -f state=open
```

`gh pr list --limit 200` can silently miss lower-numbered open PRs in some repository states. The REST endpoint with `--paginate` is the only reliable inventory source.

For each returned PR:

1. Filter to `base.ref == "main"` (or whatever the rewritten branch is).
2. Run the left-right log against the PR's `head.ref` (and `head.repo.fork` URL if it is a fork).
3. Apply the title-dedup rule.
4. Record the result.

Do not stop at a PR-number threshold. Do not stop after sampling. Do not assume old PRs are safe.

### Optional automation for title overlap detection

Use this snippet during **Inspect** to reduce visual fatigue when many PRs must be classified:

```bash
# Usage: ./classify-by-title.sh <pr-branch>
#!/usr/bin/env bash
set -euo pipefail

branch="$1"
tmpdir="$(mktemp -d)"
trap 'rm -rf "$tmpdir"' EXIT

git log --oneline --left-right upstream/main..."$branch" \
	| sed -E 's/^[<>] //' \
	| tee "$tmpdir/all.txt" >/dev/null

git log --oneline --left-right upstream/main..."$branch" \
	| awk '/^</ {sub(/^< /, ""); sub(/^[0-9a-f]+ /, ""); print}' \
	| sort -u > "$tmpdir/left_titles.txt"

git log --oneline --left-right upstream/main..."$branch" \
	| awk '/^>/ {sub(/^> /, ""); sub(/^[0-9a-f]+ /, ""); print}' \
	| sort -u > "$tmpdir/right_titles.txt"

echo "== duplicated titles (possible AFFECTED signal) =="
comm -12 "$tmpdir/left_titles.txt" "$tmpdir/right_titles.txt" || true
```

If duplicated titles are only generic strings, apply the manual-review checkpoint above before dropping commits.

## Serial execution rule (worktree hygiene)

PR handling must be **strictly serial**. Never repair more than one PR at a time in the same worktree.

Lifecycle for each PR — finish all four steps before touching the next:

1. **Inspect** — fetch, produce left-right log, classify.
2. **Rebuild** — create clean branch from current `upstream/main`, cherry-pick kept commits.
3. **Push or confirm blocked** — `--force-with-lease` with the expected remote SHA.
4. **Record result** — append to the appendix table.

Treat any stale local cherry-pick / merge state as a blocker that must be cleared before the next PR begins.

## Mechanical repair procedure (per writable affected PR)

The keep / drop rule from the left-right log:

- **Drop** every `>`-side commit whose title also appears on the `<` side (these are old-lineage `main` pollution).
- **Drop** every `>`-side merge commit (these are polluted branch topology, not PR work).
- **Keep** the remaining `>`-side commits.
- Cherry-pick the kept commits, **in original order**, onto current `upstream/main`.
- Force-push the rebuilt linear branch back to the PR source branch.

### Suggested command shape

```bash
# 1. Fetch current upstream
git fetch upstream

# 2. Add the PR source fork as a named remote
git remote add pr-<number> <fork-url>

# 3. Fetch the PR branch locally from that remote
git fetch pr-<number> <headRefName>:<localRefName>

# 3a. Optional: derive remote inputs directly from API fields (no manual copy)
# fork-url := head.repo.ssh_url
# headRefName := head.ref
# localRefName := any disposable local ref name, for example refs/tmp/pr-<number>

# 3b. Optional: GitHub CLI shortcut (safe when running strictly serially)
gh pr checkout <number>

# 4. Inspect
git log --oneline --left-right upstream/main...<localRefName>

# 5. Rebuild — clean branch on top of current upstream/main
git switch -C repair-pr-<number> upstream/main
git cherry-pick <kept-commit-1> <kept-commit-2> ...

# 6. Force-push with lease back to the source branch on that remote (CRITICAL: pin expected remote SHA)
git push --force-with-lease=<headRefName>:<expected-remote-sha> pr-<number> HEAD:<headRefName>
```

Only after the push exits may the next PR begin.

### Why `--force-with-lease` and not `--force`

`--force-with-lease=<branch>:<expected-remote-sha>` fails loudly if someone else pushed to the branch since you fetched. This protects against stomping on concurrent work from the PR author or a co-maintainer. Always pin the exact SHA you observed before the rebuild — the bare `--force-with-lease` form uses HEAD and is weaker.

## Merge-commit exception path (rare)

If a meaningful change exists only inside a merge commit (i.e. the kept `>`-side set is empty but the old branch did real work), do **not** cherry-pick the merge commit itself:

1. Inspect the merge commit diff against its parents.
2. Identify the real content change.
3. Manually reconstruct or cherry-pick the underlying non-merge commits onto the clean branch.

This is an exception, not the default — most affected PRs have at least one non-merge commit that survives title dedup.

## Non-takeover cases (record, do not force)

If an affected PR cannot be directly repaired by us, classify it as one of:

| Status | Meaning |
|---|---|
| `ALREADY CLEAN` | Title dedup found no overlap. No action needed. |
| `REPAIRED / PUSHED` | Rebuilt branch pushed successfully. Record the new clean head SHA. |
| `AUTHOR-FOLLOW-UP` | Branch is not writable by us, or owner-responsibility by explicit instruction. |
| `BLOCKED` | Rebuilt branch exists locally, but GitHub permissions prevent restoring the source branch (most commonly: maintainer edit disabled by author on a fork PR). |
| `AFFECTED-PAUSED` | User explicitly paused handling. |

For all non-takeover cases:

- Do **not** close the PR.
- Do **not** run tests.
- Do **not** add labels.
- Do record the status in the appendix.
- Do comment only if no adequate author-facing explanation already exists.

## Output: appendix table

For every open `base=main` PR, record:

| PR | Author | Status | Writable by us | Current result | Notes |
|---|---|---|---|---|---|

- `Status` = current PR state (`OPEN` / `CLOSED`).
- `Writable by us` = `Yes` / `No` / `N/A` (N/A for `ALREADY CLEAN`).
- `Current result` = one of the five classes above.
- `Notes` = for `REPAIRED / PUSHED`, the new clean head SHA; for `BLOCKED`, the reason; etc.

## Success criteria

By the end of the workstream:

1. Every open `base=main` PR has been mechanically scanned.
2. Every affected PR is classified into exactly one of the five status classes.
3. Every writable affected PR has been rebuilt as a clean linear branch on current `upstream/main`.
4. The appendix table is complete and matches the actual GitHub state.

## Pitfalls / lessons learned (do not rediscover these)

- **`gh pr list --limit N` can miss low-numbered open PRs.** Use the paginated REST endpoint. (Discovered via inventory gaps on `infiniflow/ragflow`.)
- **Title dedup is the deciding signal, not commit count.** A branch with 30 `>`-side commits and 0 overlaps is CLEAN; a branch with 3 `>`-side commits and 1 overlap is AFFECTED.
- **Merge commits from the polluted branch must be dropped, not preserved.** They carry the polluted topology.
- **Always use `--force-with-lease=<branch>:<sha>`, not bare `--force`.** A co-maintainer or the PR author may have pushed in parallel.
- **Serial execution is mandatory.** A parallel second PR rebase will pick up the first PR's cherry-picks, contaminating the worktree.
- **Clear stale cherry-pick state between PRs.** A half-finished cherry-pick from the previous PR will silently corrupt the next one.
- **The `>`-side "kept" set can be empty.** That just means the PR's actual work was inside merge commits — fall back to the merge-commit exception path.
- **Do not close PRs, even blocked ones.** Closing a PR whose head has been force-pushed/recreated after the close makes it unreopenable (HTTP 422). Leave it; the author can open a new PR referencing the old number.

## Open questions / things still fuzzy

- **Detection on non-squash-merge repos.** The title-dedup rule relies on squash-merge titles being stable identifiers. For merge-commit repos, the rule needs an adaptation (e.g. dedup on `Merge pull request #N from ...` lines, or dedup on first-parent lineage). Not encoded here — confirm the repo's merge style before applying.
- **Author collaboration.** If the PR author is active and watching, a comment asking them to rebase may be faster than a takeover repair. Decision threshold is not formalized in this skill — pick based on responsiveness and PR age.
- **Co-authored-by / signed-off-by trailers.** Cherry-pick preserves them. If the original author was someone other than the rebuild operator, consider whether the trailers should be rewritten. Not handled here.

## Verification checklist (before declaring done)

- [ ] `gh api repos/<owner>/<repo>/pulls --paginate -X GET -f state=open` returns 0 results, then re-fetched and cross-checked.
- [ ] Every open `base=main` PR appears in the appendix.
- [ ] Every `REPAIRED / PUSHED` PR's new head SHA matches `git rev-parse` on the rebuilt local branch.
- [ ] Every `REPAIRED / PUSHED` PR's left-right log against current `upstream/main` shows zero title overlaps.
- [ ] Every ambiguous duplicated title is resolved with recorded evidence (`TITLE-ONLY` or `CONTENT-VERIFIED`).
- [ ] Every `BLOCKED` / `AUTHOR-FOLLOW-UP` / `AFFECTED-PAUSED` PR has a clear reason in the notes column.
- [ ] No PR was closed.
- [ ] No tests were run.
- [ ] No labels were added.
- [ ] Worktree has no leftover cherry-pick state (no unmerged `CHERRY_PICK_HEAD`, no staged files from the last PR).
