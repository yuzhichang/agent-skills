---
name: handle-pr
description: "One round of the upstream PR handling loop for a GitHub repo. Screen Phase 1 (needs review) with a deterministic Python script, then delegate each review to a detached background reviewer session that outlives the orchestrator's turn and verifies its own findings and publishes them itself (`REQUEST_CHANGES` when a P0/P1 survives, plain `COMMENT` otherwise, then `--approve` plus the `ci` label when nothing blocks), while the orchestrator only watches reviewer liveness; after every Phase 1 reviewer has finished, screen Phase 2 once (merge-ready) and report reminders. Use when asked to review assigned PRs, find PRs that need review, or list PRs ready to merge."
---

# Handle PR

Run from inside the repository you are reviewing. The repo comes from that working directory's `upstream` remote (falling back to `origin`) and the account from the authenticated `gh` session, so `screen_prs.py` has no `--repo` or `--user` flags. Phase 2 must not be combined with Phase 1 or run more than once — it reads the reviews and `ci` labels that Phase 1 produces.

## Round order — one screen per phase, in this order

A Phase 1 reviewer publishes the review, the approval and the `ci` label — exactly the
state Phase 2 keys on. So each phase is screened by its own single call, and Phase 2
is screened only after every Phase 1 reviewer has published:

- §1 screen **Phase 1** (once, at round start).
- §2–§3 dispatch one reviewer per Phase 1 PR and monitor liveness. The reviewer verifies,
  posts, approves, labels `ci`, and removes its own worktree.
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
- Returns each open, non-draft, conflict-free PR with no failing check where either
  - I have never left a review on it (so I am only a requested reviewer), or
  - someone else commented or reviewed after my last review. Those comments are returned **raw** in `unreviewed_comments`; whether any is an objection or a question is the LLM's call, made during review — the script never classifies them.
  - the head moved past the commit I last reviewed, even when nobody spoke. Reason `head-moved-since-my-review`, with `last_reviewed_sha` set, so the review covers only that delta. A comment since my review outranks it: that case is emitted as `comments-since-my-review` and carries both the comments and the delta.
- Emits the review range as `changeset: "<from>..<to>"` plus `changeset_from`, on every Phase 1 entry. `<from>` is merge-base(base, head) when I never reviewed the PR and my last reviewed SHA otherwise; `changeset_from` says which (`merge-base`, `previous-review`, or `base` when the merge base could not be resolved). This is the only scope the reviewer gets — the orchestrator relays it verbatim and adds nothing.
- Includes `unreviewed_comments` on every entry, including `never-reviewed`: with no review of mine to bound the thread, everything another participant said is still pending. It is empty only when nobody spoke.
- Treats the latest run per `(app, name)` on the head as the gate: a failure a newer run of the same workflow superseded is not counted, a re-run that failed again is. A failed check always blocks. A pending check does not block Phase 1 — the reviewer reads the diff, which a run in flight cannot change — so a PR whose checks are still running is reviewed now; Phase 2 still requires every check completed. Checks matching `--ignore-check` (default `(?i)coderabbit`) are not CI gates.
- Re-polles `mergeable` when it is unknown; a PR whose conflict status never resolves is skipped, because "conflict-free" cannot be confirmed.

An empty Phase 1 result is valid: skip §2–§3 and go straight to §4. `--debug` prints per-PR skip reasons to stderr — for diagnosis only, never for user-facing output.

`--format text` prints a compact human table; `json` (default) puts the list under `prs`.

## 2. Dispatch one reviewer per Phase 1 PR — the reviewer owns the whole tail

One reviewer per PR, at most **five** running at once, counting adopted sessions. Never review serially while a slot is free, and only touch a PR yourself after its reviewer is confirmed dead (§3).

Dispatch every reviewer as a **detached background session**: a separate OS process, not a subagent that shares this conversation's lifetime. The session name is derived, not chosen — `pr-review-<key>`, where `<key>` is `<repo-slug>-<n>` (see *Adopt or dispatch* below) — so the next round can find it and adopt it instead of starting a rival reviewer.

This is a hard requirement, not a preference. A subagent launched from this turn — blocking or backgrounded — belongs to this conversation: a model switch, an interrupt, or any turn abort tears it down silently. It returns nothing, leaves no record, and the round has to start over. A detached session outlives the turn, so it keeps working and finishes its publish even when the orchestrator is interrupted.

Whatever launcher the harness provides, the session must satisfy all three:

1. **Its own process, reparented away from this CLI.** Verify once per round: the session's parent PID is `1` (`ps -o ppid= -p <pid>`). A child of this process is not detached.
2. **Named after the repository and PR**, so the round can address it by `pr-review-<key>` and stop only that one. A bare PR number is not enough: the same number exists in every repository reviewed from this machine.
3. **Launchable from the repository directory** with an arbitrary prompt, and reachable afterwards by listing sessions. A launcher that refuses untrusted or home directories must be run from the repo root.

Verification, posting, approving, labelling and worktree cleanup all belong to the reviewer, not to you. The orchestrator never collects, merges, ranks, duplicates or relays reviewer findings: the review published on GitHub is the deliverable, and the reviewer's single status line is the only thing that comes back.

### Heartbeat — liveness only, every 30 seconds

While any reviewer is live — dispatched this round or adopted — poll every session every **30 seconds** and log one line per reviewer per beat: `<n> <head> dispatched` at dispatch, `<n> alive` on each beat, and `<n> published|dead|timeout` when it ends. Poll the sessions themselves, never a subagent or task handle — that handle does not exist for a detached process.

Read liveness from the harness's session listing, filtered to this repository and **including finished sessions**:

- **running / busy** — alive, no matter how long it has been working.
- **finished** — read the status file (next section). A finished session with no status file is a reviewer that died without publishing.
- **absent from the listing** on two consecutive beats — dead, not slow; go to §3.

Two traps: a listing that hides completed sessions makes a finished reviewer look dead, and a per-session log file is empty for a detached process, so neither log output nor a task registry is evidence of anything. Only the listing plus `$HOME/pr-review/<key>/status.txt` are.

A heartbeat is the orchestrator's only concurrent duty. Keep it inside the polling loop: never wait on one blocking call for a verdict, and never start collecting findings while other reviewers are still working.

### Adopt or dispatch — one live reviewer per PR

Two identifiers are derived, never invented:

    <key>        = <repo-slug>-<n>            # repo-slug = the screening JSON's repo with "/" -> "_"
    session name = pr-review-<key>            # e.g. pr-review-infiniflow_ragflow-22006
    state dir    = $HOME/pr-review/<key>/     # status.txt, dispatch.txt, prompt.md, pr/

PR numbers collide across repositories — `#1` exists everywhere — so the slug is part of every name a reviewer is addressed by and every path it writes. Nothing in the round keys on the bare number.

Each dispatch records the head SHA it was started for in `$HOME/pr-review/<key>/dispatch.txt`. The name plus that record make a live reviewer addressable, so a PR that already has one is never dispatched twice.

For each Phase 1 PR, before creating anything, look for the session named `pr-review-<key>` in the harness's session listing:

| Found | Recorded head | Action |
|---|---|---|
| no session | — | dispatch a new reviewer |
| running | equals the screened head SHA | **adopt**: do not dispatch. Add it to the heartbeat set and report it from `<key>/status.txt` like any other reviewer this round |
| running | differs from the screened head SHA | `stop` it by name, remove its worktree, then dispatch for the current head |
| running, no `dispatch.txt` | unknown | cannot prove which head it covers: `stop` it, clean up, dispatch |
| finished | any | read `<key>/status.txt`. A `published` line means the review already landed — do not dispatch, and confirm against the PR's reviews before reporting it. A missing file or a non-`published` line means no review landed: clean up and dispatch |

Because the name carries the repository, a session that happens to share a number with a PR in another repository can never collide with this one, and the listing needs no cross-repository disambiguation.

Adoption is why a round interrupted mid-flight does not double-review: the next round's screen may list the same PR again, the session name is already taken, and the round picks the reviewer up instead of spawning a rival that would post a second review on the same head.

### Dispatch preflight

After the adopt/dispatch decision, for a PR you are about to dispatch, re-read it and its worktree:

- `gh api repos/<repo>/pulls/<n>/reviews` — if my latest review already sits on this head SHA, another round or session finished it; do not dispatch, remove the stale worktree, and drop the PR from this round.
- `$HOME/pr-review/<key>/pr` may survive from an earlier or concurrent run. Reuse it only when `git -C … rev-parse HEAD` equals the head SHA and `git status --porcelain` is empty; otherwise `worktree remove --force` first, because `worktree add` fails on an existing path.
- Every reviewer owns its own `<key>` directory, so the worktree of another PR or another repository cannot be pruned by this round, and a missing `<key>/pr` means only that this reviewer's tree is gone. Still confirm with `git worktree list` before concluding anything about the round.

An adopted reviewer's worktree belongs to that reviewer: never remove, reset, or inspect-and-repair it from the orchestrator side.

Create a throwaway worktree after the preflight, before reading anything:

```bash
key="<repo-slug>-<n>"
git -C <repo> fetch upstream pull/<n>/head:refs/remotes/upstream/pr/<n>
git -C <repo> fetch upstream <base>
git -C <repo> worktree add --detach "$HOME/pr-review/$key/pr" refs/remotes/upstream/pr/<n>
```

### Dispatch command — prompt on disk, status on disk

A detached process cannot return a value to this conversation, so both ends of the exchange go through files:

```bash
key="<repo-slug>-<n>"                      # same key the worktree used
mkdir -p "$HOME/pr-review/$key"
rm -f "$HOME/pr-review/$key/status.txt"          # a stale line would read as success
printf '%s\n' "<head_sha>" > "$HOME/pr-review/$key/dispatch.txt"
cat > "$HOME/pr-review/$key/prompt.md" <<'PROMPT'
<PR data from the screening JSON, verbatim>
<the Reviewer contract below, verbatim>
PROMPT
<launcher> --name "pr-review-$key" "$(cat "$HOME/pr-review/$key/prompt.md")"
```

Run the launcher from the repository directory, not from the home directory. Record the session identifier it prints and the name `pr-review-$key`.

`dispatch.txt` holds the head SHA this session was started for. It is what distinguishes "a reviewer is already working on exactly this head" (adopt) from "a reviewer is working on a commit that has since been superseded" (stop and re-dispatch), so write it in the same breath as the dispatch — a running session with no record is an unknown head and is stopped, not adopted.

If you do not already know the launcher, consult this harness's own documentation for starting a named background session that survives the current turn — do not substitute an in-turn subagent because its command shape is more familiar.

The prompt's last instruction is the reviewer's return channel: write the single status line to `$HOME/pr-review/<key>/status.txt` before it exits. The prompt must spell out `<key>` literally — the reviewer has no other way to derive it. The orchestrator reads that file; it never scrapes session logs, which are not a reliable record of a detached process.

Give each reviewer only what the screening JSON supplies, copied verbatim: worktree path, repo, PR number, head SHA, `changeset`, `changeset_from`, `unreviewed_comments` when it is non-empty, and the Reviewer contract below pasted verbatim into its prompt.

The changeset is the whole scope, and the script computes it: `<from>..<to>`, where `<from>` is merge-base(base, head) for a never-reviewed PR and my last reviewed SHA otherwise. Relay that string and nothing else about the range.

Never characterize the change yourself. Do not measure the diff, do not summarize it, do not list changed files or per-file line counts, do not say whether it is large or small, do not name the files you think matter, and never inline diff content. Any of those is the orchestrator inventing scope the script did not emit, and the reviewer then reviews the orchestrator's guess instead of the PR. The reviewer runs `git diff <changeset>` in its own worktree and sizes its own read.

### Reviewer contract

Paste this into each subagent's prompt. It is the complete rule set — review, verify,
publish, clean up — and no external principles file exists. Supplement, never replace,
language-specific system rules found in the repo (e.g. `AGENTS.md`).

**Scope**
- The changeset in your prompt is your entire scope. Read it with `git -C <worktree> diff <changeset>`; never widen it to `baseRefOid..head`, and never add a file or a hunk the changeset does not contain.
- Size your own read from that diff. When it is large, prioritize production hunks and skip test-file internals; add a changed-file list only if you need one.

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
- If the assigned PR metadata does not match what the worktree shows, publish the verdict `metadata-stale` as a comment instead of refreshing PR metadata yourself.
- Do not use MCP tools: an MCP server cold-starts for tens of seconds (e.g. `npm exec @upstash/context7-mcp`). Read repository files only.
- Use only the tools your prompt names. Never invoke a tool whose name you are guessing at: a rejected call costs a full turn and returns nothing. If a tool you need is not named, do the work with the ones that are.

**Budget**
- 6 minutes and one agent per PR, posting included. Order: changed hunks, call chain, prior findings, unresolved threads. Stop once the verdict is sound.
- Hard stop at 8 minutes of tool use: if the review is not done, publish the findings you have plus `incomplete: <what is left>`, then return. A partial published review beats silence.
- Spend turns, not calls. Issue the reads you already know you need — the hunks, the helper bodies, the call-site greps, the PR and review API reads — together in a single turn when they are independent. A turn is expensive because every later turn re-reads the whole growing context before it can answer; a call is cheap. Reading a single file alone is correct when it is genuinely the only evidence needed, or when the next read depends on what this one returns — not when it is one of several reads you already know you need.
- Confirm a prior fix with the smallest proving diff; never re-audit unchanged code.
- When the screening reason is `comments-since-my-review`, judge the raw `unreviewed_comments` yourself: re-review only the threads that are objections or questions to you; a comment that is not either is not work. Those comments are the answer to them, not a description of the diff.

**Findings**
- Report only `P0` (critical) and `P1` (major) findings. `P0` = data loss, a security hole, or broken core behavior; `P1` = a major correctness or contract violation with a user-visible effect. Never report `P2` (minor) or below: no style, naming, formatting, test naming, optional cleanups, or "would be nicer" notes.
- Verify every finding's provenance against the base SHA before it reaches the review body: show `Introduced by PR: yes/no`, base evidence, head evidence, and the new dependency or defect that makes it in scope. Missing any of these means do not post it. Your own confidence is not evidence.
- Do not repeat fixed findings; state a fix in one sentence. Write all PR comments in English.
- The only blockers are an unresolved `P0` or `P1`. With none, write "No blocking findings." and stop.
- Never post a `P0` or `P1` as `COMMENT`: a comment leaves the PR neither blocked nor approved, so the merge button stays green and the next Phase 2 screen sees no state change.

**Publish — you own the review, the approval and the label**

- Re-read `gh api repos/<repo>/pulls/<n>/reviews` immediately before posting. If my account already has a review on this head SHA, a concurrent round posted it: post nothing, remove the worktree, and return `already-published`.
- The review event follows from the findings, never from taste:

```bash
# any P0/P1 survived verification: the review body is also the block
gh api repos/<repo>/pulls/<n>/reviews -X POST \
  -f event=REQUEST_CHANGES -f body="$(cat review.md)"

# nothing blocking: plain comment
gh api repos/<repo>/pulls/<n>/reviews -X POST \
  -f event=COMMENT -f body="$(cat review.md)"
```

- `COMMENT` is only for a review with nothing blocking.
- A clean review is not an approval by itself. When nothing blocks, approve on the current head and add the `ci` label — an unresolved `P0` or `P1` blocks both:

```bash
gh pr review <n> --repo <repo> --approve
gh pr edit <n> --repo <repo> --add-label ci
```

- Remove your worktree as soon as the review is published:

```bash
git -C <repo> worktree remove --force "$HOME/pr-review/$key/pr"
git -C <repo> worktree prune
```

- Your return channel is a file, not a reply: write exactly one status line and no findings text to `$HOME/pr-review/<key>/status.txt` (`<key>` is given verbatim in your prompt) as your final action — `<n> published <REQUEST_CHANGES|COMMENT|already-published> approve=<yes|no> label=<yes|no> worktree=<removed|failed> incomplete=<none|what is left>`. Write it even when posting failed, with `published` replaced by the failure and `incomplete=<what is left>`; a missing file is indistinguishable from a reviewer that died.

## 3. Watchdog and takeover

A reviewer that exceeds **10 minutes** without publishing is stopped, not waited on. Stop it by session name — `pr-review-<key>` — which reaches only that session, never a general kill that could take another conversation's work. Re-dispatch once under the same name `pr-review-<key>` — the stop frees it, and keeping it is what lets a later round adopt the replacement — with the same prompt plus "finish within 4 minutes, changed hunks only", keeping the publish duties above; if the replacement also stalls, stop it by name before taking over, then review, verify, and publish yourself (comment, approval, `ci` label, worktree removal), reviewing the same `changeset` the screening JSON gave the reviewer, and state in the posted review that it was done under a reduced scope. Never review in parallel with a reviewer you have not stopped. A round never blocks on one reviewer.

A detached reviewer survives an orchestrator interrupt, so a round interrupted mid-flight leaves live sessions behind. That is §2's *Adopt or dispatch* case, and it is the only reason a round may report a PR it did not dispatch itself: the session name and `dispatch.txt` identify it, the heartbeat covers it, and its status file supplies the line.

Takeover is the only path on which the orchestrator posts anything, and only for a PR whose reviewer is confirmed dead and whose session is stopped.

## 4. Merge reminders — screen Phase 2 once, here

After every §2–§3 reviewer has published, screen Phase 2 by the single command below. This is the only Phase 2 screen in the round; do not run it again to "re-confirm", and never run it at round start. The result is already against the current head because every approval this round landed before it ran.

```bash
python3 scripts/screen_prs.py --phase 2 --format json
```

Only PRs that run returns qualify. A PR whose title contains `WIP` is never a merge reminder. Phase 2 treats the latest state-changing review (`APPROVED` or `REQUEST_CHANGES`) on the current head as authoritative; a later `COMMENTED` review does not revoke an approval. A PR you left in `REQUEST_CHANGES` is not a reminder until you review the fixed head and approve it. A PR that was closed or merged mid-round is not a reminder, even if an earlier round listed it.

## Final response

Exactly two sections, in this order:

1. **Review results** — only the PRs actually reviewed this round, including ones adopted from an interrupted round: `[#<number>](https://github.com/<repo>/pull/<number>)`, title, head SHA, the published event, and a link to the posted review. Do not restate, summarize, group, or rank the findings: the review on GitHub is the deliverable, and the reviewers own it. If nothing was eligible, the entire response is `No PRs reviewed this round.`
2. **Merge reminders** — `[#<number>](https://github.com/<repo>/pull/<number>)`, title, head SHA, and check status. If none qualify, `No merge reminders.`

Every status line comes from `$HOME/pr-review/<key>/status.txt`, written by the reviewer. If a reviewer published but its file is missing, read the review it posted on GitHub and remove its worktree yourself rather than reporting from memory.

Never list, name, or explain a skipped PR. No queue counts, no "not ready" notes, no reasons for skipping.

## Never

- merge, close, force-push, or rebase a PR
- run a build, test, lint, benchmark, or service
- review in the orchestrator while a reviewer for that PR is alive, or post on its behalf
- collect, relay, or re-verify reviewer findings once the reviewer has published
- approve while a `P0` or `P1` is unresolved
- leave a worktree behind — the reviewer removes its own, and §3 cleans up after a dead one
- dispatch a second reviewer for a PR that already has a running `pr-review-<key>` session on the screened head — adopt it
- key anything on a bare PR number: session names, state directories and worktrees all carry `<repo-slug>`, because numbers collide across repositories
- dispatch a reviewer as anything tied to this conversation's lifetime — blocking, backgrounded, or a task handle — because all of them die with the turn; only a detached session survives
- encode a specific CLI, agent API, or tool name into this skill: the requirement is a detached, named, listable session, and each harness satisfies it its own way
- describe the changeset to the reviewer: no diff stat, no file list, no line counts, no inlined diff, no characterization of size or risk
- surface an ineligible PR anywhere in the output
- screen Phase 2 at round start, in the same pass as Phase 1, or more than once per round
