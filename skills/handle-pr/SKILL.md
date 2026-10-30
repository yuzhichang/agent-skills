---
name: handle-pr
description: "One round of the upstream PR handling loop for a GitHub repo. Screen Phase 1 (needs review) with a deterministic Python script, delegate each review to a subagent, verify the findings, post them as `REQUEST_CHANGES` when a P0/P1 survives or as a plain `COMMENT` when it does not, and approve plus label `ci` only when nothing blocks; only after every Phase 1 review has posted, screen Phase 2 once (merge-ready) and report reminders. Use when asked to review assigned PRs, find PRs that need review, or list PRs ready to merge."
---

# Handle PR

Run from inside the repository you are reviewing. The repo comes from that working directory's `upstream` remote (falling back to `origin`) and the account from the authenticated `gh` session, so `screen_prs.py` has no `--repo` or `--user` flags. Phase 2 must not be combined with Phase 1 or run more than once — it reads the reviews and `ci` labels that Phase 1 produces.

## Round order — one screen per phase, in this order

A Phase 1 review submits a review and may add the `ci` label — exactly the state
Phase 2 keys on. So each phase is screened by its own single call, and Phase 2
is screened only after all Phase 1 reviews are posted:

- §1 screen **Phase 1** (once, at round start).
- §2–§3 review and post every Phase 1 PR (delegate, verify, comment, approve, label `ci`).
- §4 screen **Phase 2** once, after §2–§3 finish, to get merge reminders — then report.

Never screen Phase 1 and Phase 2 in the same pass, and never screen Phase 2 at
the round start — that list would be missing everything §2–§3 just approved.
`--phase` is required (`1` or `2`); there is no combined mode.

## 1. Screen Phase 1 — never decide eligibility yourself

```bash
# at round start, from inside the repo working directory
python3 scripts/screen_prs.py --phase 1 --format json
```

Eligibility is a fixed set of rules, so it is computed, not judged. Do not decide eligibility yourself from a PR list, do not add a PR the script skipped, and do not carry a PR forward from an earlier round without a fresh run.

What this `--phase 1` run does:

- Builds a candidate set from `gh pr list --search` over two server-side filters — `review-requested:<user>` UNION `reviewed-by:<user>` — deduplicated by number. That set is an index only: a confirmed draft or conflict in the list row is dropped cheaply, and every other candidate is re-read from REST (`state`, `merged_at`, `draft`, `mergeable`, head SHA, reviews, checks, comments) before it can be emitted, so a stale list hit never leaks out.
- Returns each open, non-draft, conflict-free PR with no failing or pending check where either
  - I have never left a review on it (so I am only a requested reviewer), or
  - someone else commented or reviewed after my last review. Those comments are returned **raw** in `unreviewed_comments`; whether any is an objection or a question is the LLM's call, made during review — the script never classifies them.
  - the head moved past the commit I last reviewed, even when nobody spoke. Reason `head-moved-since-my-review`, with `last_reviewed_sha` set, so the review covers only that delta. A comment since my review outranks it: that case is emitted as `comments-since-my-review` and carries both the comments and the delta.
- Treats the latest run per `(app, name)` on the head as the gate: a failure a newer run of the same workflow superseded is not counted, a re-run that failed again is. Checks matching `--ignore-check` (default `(?i)coderabbit`) are not CI gates.
- Re-polles `mergeable` when it is unknown; a PR whose conflict status never resolves is skipped, because "conflict-free" cannot be confirmed.

An empty Phase 1 result is valid: skip §2–§3 and go straight to §4. `--debug` prints per-PR skip reasons to stderr — for diagnosis only, never for user-facing output.

`--format text` prints a compact human table; `json` (default) puts the list under `prs`.

## 2. Review each Phase 1 PR — delegation is mandatory

One reviewer subagent per PR, at most **five** running at once. Never review in the orchestrator, and never review serially while a slot is free.

Dispatch every reviewer as a background sub-agent and keep the handle it returns. A blocking dispatch hangs the current turn: one `/model` switch or one interrupt kills the reviewer silently — it returns nothing, leaves no handle, and no task list shows it, so the round has to start over from zero. Poll that handle every 20 seconds; never wait on a single blocking call for a verdict.

Log one line when a PR is dispatched (`<n> <head> dispatched`) and one when it finishes (`<n> done|timeout`), so a reviewer that dies without speaking is visible immediately instead of half an hour later.

### Dispatch preflight

Before creating anything, re-read the PR and the worktree:

- `gh api repos/<repo>/pulls/<n>/reviews` — if my latest review already sits on this head SHA, another round or session finished it; skip this PR instead of reviewing it twice.
- `~/pr-review/pr-<n>` may survive from an earlier or concurrent run. Reuse it only when `git -C … rev-parse HEAD` equals the head SHA and `git status --porcelain` is empty; otherwise `worktree remove --force` first, because `worktree add` fails on an existing path.
- A concurrent session pruning `$HOME/pr-review` can also delete the worktree mid-round. A read failing on a missing path means the worktree is gone, not that the reviewer stalled: run `git worktree list` and recreate it before drawing any conclusion about the round.

### Watchdog

A reviewer that exceeds **10 minutes** is stopped, not waited on. Use the narrowest stop the harness offers — one scoped to this conversation's sub-agents, never a general task kill that could reach another conversation's work. Re-dispatch once with the same prompt plus "finish within 4 minutes, changed hunks only"; if the replacement also stalls, stop it before taking over, drop the delegation, run the review yourself in §3, and state in the posted review that it was done under a reduced scope. Never review in parallel with a reviewer you have not stopped. A round never blocks on one reviewer.

Create a throwaway worktree after the preflight, before reading anything:

```bash
git -C <repo> fetch upstream pull/<n>/head:refs/remotes/upstream/pr/<n>
git -C <repo> fetch upstream <base>
git -C <repo> worktree add --detach "$HOME/pr-review/pr-<n>" refs/remotes/upstream/pr/<n>
```

Give each subagent: worktree path, PR number, head SHA, last-reviewed SHA from the screening JSON (or `none`), the `unreviewed_comments` list when the reason is `comments-since-my-review`, and the Reviewer contract below pasted verbatim into its prompt.

Scope the diff before dispatch: on a `size:XXL` PR, or one over roughly 20 changed files, also pass the production-hunk list and tell the reviewer to skip test-file internals, because the contract's budget cannot cover a full read of that diff.

### Reviewer contract

Paste this into each subagent's prompt. It is the complete review rule set — no
external principles file exists. Supplement, never replace, language-specific
system rules found in the repo (e.g. `AGENTS.md`).

**Scope**
- Review `merge-base..head`, never `baseRefOid..head`; re-review only `last-reviewed-SHA..head`.

**Minimal change** — the best code is the code never written.

- Scope = the task plus everything it must reach: callers, tests, fixtures, config, exports, and what it could break for users. Extra features are not scope.
- Smallest complete change: use the codebase's own helpers, patterns and conventions before adding abstractions, wrappers, options or boilerplate. Prefer stdlib or an installed dependency over a new one. Deletion beats addition. One clear line beats a clever one.
- Lazy about the solution, never about the change: the diff finishes every part the task needs, including the callers, tests and fixtures it breaks. A diff that skips them is unfinished, not minimal.
- Bug fix: grep every caller of the function the diff touches; the root cause must be fixed once, in the shared code. Moved or merged code keeps its error handling and validation.
- Equal-size options: take the one correct on edge cases. New non-trivial logic leaves one small test or assert self-check. A known shortcut is commented `shortcut: <limit>, <when to upgrade>`.
- Never cut: validation at trust boundaries, error handling that prevents data loss, security, accessibility, or anything the user asked for.

**Method**
- Follow open-code-review-delegate skill instrictions.
- Static analysis only: no build, test, lint, format, benchmark, service, or ad-hoc probe. Report unresolved evidence as uncertainty.
- If the assigned PR metadata does not match what the worktree shows, return `metadata-stale` instead of refreshing PR metadata itself.
- Do not use MCP tools: an MCP server cold-starts for tens of seconds (e.g. `npm exec @upstash/context7-mcp`). Read repository files only.

**Budget**
- 6 minutes and one agent per PR. Order: changed hunks, call chain, prior findings, unresolved threads. Stop once the verdict is sound.
- Hard stop at 8 minutes of tool use: if the review is not done, return the findings you have plus `incomplete: <what is left>`. A partial verdict beats silence.
- Read evidence in batches: one shell invocation per file group (`git diff` over several paths, `sed -n` ranges, one `grep` across the tree). One file per call spends the budget on round trips instead of analysis.
- Confirm a prior fix with the smallest proving diff; never re-audit unchanged code.
- When the screening reason is `comments-since-my-review`, judge the raw `unreviewed_comments` yourself: re-review only the threads that are objections or questions to you; a comment that is not either is not work.

**Output**
- Report only `P0` (critical) and `P1` (major) findings. `P0` = data loss, a security hole, or broken core behavior; `P1` = a major correctness or contract violation with a user-visible effect. Never report `P2` (minor) or below: no style, naming, formatting, test naming, optional cleanups, or "would be nicer" notes.
- Every posted finding must show `Introduced by PR: yes/no`, base evidence, head evidence, and the new dependency or defect that makes it in scope. Missing any of these means do not post.
- Do not repeat fixed findings; state a fix in one sentence. Write all PR comments in English.
- The only blockers are an unresolved `P0` or `P1`. With none, write "No blocking findings." and stop.

A reviewer returns findings only. It must not post, approve, label, push, or merge.

## 3. Verify, then post

Verify every finding's provenance against the base SHA yourself. A finding without base-vs-head evidence is dropped, and a subagent's confidence is not evidence.

Post once per head: re-read `gh api repos/<repo>/pulls/<n>/reviews` immediately before posting. If my review already exists on this head, a concurrent round posted it and nothing more is sent.

The review event is not a judgement call — it follows from the findings:

```bash
# any P0/P1 survived verification: the review body is also the block
gh api repos/<repo>/pulls/<n>/reviews -X POST \
  -f event=REQUEST_CHANGES -f body="$(cat review.md)"

# nothing blocking: plain comment
gh api repos/<repo>/pulls/<n>/reviews -X POST \
  -f event=COMMENT -f body="$(cat review.md)"
```

Never post a `P0` or `P1` with `COMMENT`: a comment leaves the PR neither blocked nor approved, so the merge button stays green and the next Phase 2 screen sees no state change. `COMMENT` is only for a review with nothing blocking.

Inline comments are optional and must carry the same evidence.

A clean review is not an approval by itself. Approve separately on the current head and add the `ci` label:

```bash
gh pr review <n> --repo <repo> --approve
gh pr edit <n> --repo <repo> --add-label ci
```

The approval alone is what makes the PR merge-ready; nothing re-reads the review text, so "no blocking findings" has to come from the approve marker too. An unresolved `P0` or `P1` blocks both steps.

Remove the worktree as soon as the review is posted:

```bash
git -C <repo> worktree remove --force "$HOME/pr-review/pr-<n>"
git -C <repo> worktree prune
```

## 4. Merge reminders — screen Phase 2 once, here

After every §2–§3 review is posted, screen Phase 2 by the single command below. This is the only Phase 2 screen in the round; do not run it again to "re-confirm", and never run it at round start. The result is already against the current head because every approval this round landed before it ran.

```bash
python3 scripts/screen_prs.py --phase 2 --format json
```

Only PRs that run returns qualify. Phase 2 treats the latest state-changing review (`APPROVED` or `REQUEST_CHANGES`) on the current head as authoritative; a later `COMMENTED` review does not revoke an approval. A PR you left in `REQUEST_CHANGES` is not a reminder until you review the fixed head and approve it. A PR that was closed or merged mid-round is not a reminder, even if an earlier round listed it.

## Final response

Exactly two sections, in this order:

1. **Review results** — only the PRs actually reviewed this round: `[#<number>](https://github.com/<repo>/pull/<number>)`, title, head SHA, verdict, and one line on the posted comment, with findings grouped by severity. If nothing was eligible, the entire response is `No PRs reviewed this round.`
2. **Merge reminders** — `[#<number>](https://github.com/<repo>/pull/<number>)`, title, head SHA, and check status. If none qualify, `No merge reminders.`

Never list, name, or explain a skipped PR. No queue counts, no "not ready" notes, no reasons for skipping.

## Never

- merge, close, force-push, or rebase a PR
- run a build, test, lint, benchmark, or service
- post a finding you have not verified against the base SHA
- post a `P0` or `P1` as a plain comment instead of `REQUEST_CHANGES`
- approve while a `P0` or `P1` is unresolved
- leave a worktree behind
- surface an ineligible PR anywhere in the output
- screen Phase 2 at round start, in the same pass as Phase 1, or more than once per round
