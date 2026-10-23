---
name: handle-pr
description: "One round of the upstream PR handling loop for a GitHub repo. Screen Phase 1 (needs review) with a deterministic Python script, delegate each review to a subagent, verify and post the findings, approve and label `ci` when no P1 remains; only after every Phase 1 review has posted, screen Phase 2 once (merge-ready) and report reminders. Use when asked to review assigned PRs, find PRs that need review, or list PRs ready to merge."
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
  - someone else commented or reviewed after my last review. Those comments are returned **raw** in `unreviewed_comments`; whether any is an objection or a question is the LLM's call, made during review — the script never classifies them. A head that simply moved, with nobody speaking, is **not** a trigger.
- Treats the latest run per `(app, name)` on the head as the gate: a failure a newer run of the same workflow superseded is not counted, a re-run that failed again is. Checks matching `--ignore-check` (default `(?i)coderabbit`) are not CI gates.
- Re-polles `mergeable` when it is unknown; a PR whose conflict status never resolves is skipped, because "conflict-free" cannot be confirmed.

An empty Phase 1 result is valid: skip §2–§3 and go straight to §4. `--debug` prints per-PR skip reasons to stderr — for diagnosis only, never for user-facing output.

`--format text` prints a compact human table; `json` (default) puts the list under `prs`.

## 2. Review each Phase 1 PR — delegation is mandatory

One reviewer subagent per PR, at most three running at once. Never review in the orchestrator, and never review serially while a slot is free.

Create a throwaway worktree before reading anything:

```bash
git -C <repo> fetch upstream pull/<n>/head:refs/remotes/upstream/pr/<n>
git -C <repo> fetch upstream <base>
git -C <repo> worktree add --detach "$HOME/pr-review/pr-<n>" refs/remotes/upstream/pr/<n>
```

Give each subagent: worktree path, PR number, head SHA, last-reviewed SHA from the screening JSON (or `none`), the `unreviewed_comments` list when the reason is `comments-since-my-review`, and the Reviewer contract below pasted verbatim into its prompt.

### Reviewer contract

Paste this into each subagent's prompt. It is the complete review rule set — no
external principles file exists. Supplement, never replace, language-specific
system rules found in the repo (e.g. `AGENTS.md`).

**Scope**
- Review `merge-base..head`, never `baseRefOid..head`; re-review only `last-reviewed-SHA..head`.
- Follow the call chain far enough to verify behavior; read changed tests and any test needed to judge them.
- **Base-first gate.** Before drafting a finding, read the owning code at the base SHA (`git show <base>:<path>`) and the exact `base..head` diff. Classify it as introduced, worsened, newly relied on, or pre-existing/unchanged.
- Drop pre-existing/unchanged behavior unless the PR adds a new reachable caller or contract that triggers it. A new endpoint, caller, or document that merely exposes or mentions old behavior is not in scope; report only the new artifact's concrete defect, if any.
- Do not promote unchanged interactions to `P1`. If the base already executes the same path, the finding is out of scope even when the PR adds an API around it.
- Account for every reviewable file; a skip needs a concrete reason.

**Minimal change**
- Every line traces to a stated requirement, bug, or explicit consistency fix. No drive-by refactors, single-use abstractions, shims, fallbacks, or dual paths. Fix the owning abstraction.

**Architecture**
- The target branch is authoritative. Respect layer boundaries and local conventions. Leave exactly one implementation path; never add a second one.

**Value**
- Name the user- or operator-visible outcome, or do not merge. Prefer a smaller blast radius; flag scope creep and dead code.
- Correctness, security, and data integrity are high value; behavior-free refactors are low value.

**Method**
- Static analysis only: no build, test, lint, format, benchmark, service, or ad-hoc probe. Report unresolved evidence as uncertainty.
- If the assigned metadata does not match what the worktree shows, return `metadata-stale` instead of refreshing PR metadata itself.

**Budget**
- 6 minutes and one agent per PR. Order: changed hunks, call chain, prior findings, unresolved threads. Stop once the verdict is sound.
- Confirm a prior fix with the smallest proving diff; never re-audit unchanged code.
- When the screening reason is `comments-since-my-review`, judge the raw `unreviewed_comments` yourself: re-review only the threads that are objections or questions to you; a comment that is not either is not work.

**Output**
- Report only `P1`/major and at most two high-confidence `P2` findings. Never report `P3`, style, naming, formatting, test naming, or optional cleanups.
- Every posted finding must show `Introduced by PR: yes/no`, base evidence, head evidence, and the new dependency or defect that makes it in scope. Missing any of these means do not post.
- Do not repeat fixed findings; state a fix in one sentence. Write all PR comments in English.
- The only blocker is an unresolved `P1`. With none, write "No blocking findings." and stop.

A reviewer returns findings only. It must not post, approve, label, push, or merge.

## 3. Verify, then post

Verify every finding's provenance against the base SHA yourself. A finding without base-vs-head evidence is dropped, and a subagent's confidence is not evidence.

Post the review body as a comment review, so findings are never buried inside an approval state:

```bash
gh api repos/<repo>/pulls/<n>/reviews -X POST -f event=COMMENT -f body="$(cat review.md)"
```

Inline comments are optional and must carry the same evidence.

When no unresolved `P1` remains, approve on the current head and add the `ci` label:

```bash
gh pr review <n> --repo <repo> --approve
gh pr edit <n> --repo <repo> --add-label ci
```

`P2` does not block either step. An unresolved `P1` blocks both.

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

Only PRs that run returns qualify. A PR that was closed or merged mid-round is not a reminder, even if an earlier round listed it.

## Final response

Exactly two sections, in this order:

1. **Review results** — only the PRs actually reviewed this round: `[#<number>](https://github.com/<repo>/pull/<number>)`, title, head SHA, verdict, and one line on the posted comment, with findings grouped by severity. If nothing was eligible, the entire response is `No PRs reviewed this round.`
2. **Merge reminders** — `[#<number>](https://github.com/<repo>/pull/<number>)`, title, head SHA, and check status. If none qualify, `No merge reminders.`

Never list, name, or explain a skipped PR. No queue counts, no "not ready" notes, no reasons for skipping.

## Never

- merge, close, force-push, or rebase a PR
- run a build, test, lint, benchmark, or service
- post a finding you have not verified against the base SHA
- approve while a `P1` is unresolved
- leave a worktree behind
- surface an ineligible PR anywhere in the output
- screen Phase 2 at round start, in the same pass as Phase 1, or more than once per round
