---
name: handle-pr
description: "Run one round of upstream GitHub PR handling. Screen candidates, dispatch detached reviewers, sweep reviewer sessions using local status files, and report merge reminders. Reviewers verify the PR's need on the target branch, address substantive maintainer feedback, and check the smallest complete change through its real entry point before approving and adding `ci`. Use when asked to review assigned PRs, find PRs that need review, or list PRs ready to merge."
---

# Handle PR

Run from inside the repository you are reviewing. The repo comes from that working directory's `upstream` remote (falling back to `origin`) and the account from the authenticated `gh` session, so `screen_prs.py` has no `--repo` or `--user` flags. Phase 2 must not be combined with Phase 1 or run more than once — it reads the reviews and `ci` labels that Phase 1 produces.

## Round order — one screen per phase, in this order

Dispatch is fire-and-forget. A reviewer runs as its own detached process and publishes on its own schedule, so the round does not wait for it: the orchestrator screens, dispatches, sweeps, and moves on. Waiting on a handle is exactly the coupling that detached sessions exist to remove.

- §1 screen **Phase 1** (once, at round start).
- §2 dispatch one reviewer per Phase 1 PR; adopt a session that is still running on that PR's current head; stop and replace one whose recorded head is superseded. The reviewer verifies and publishes its verdict, approves and adds `ci` when the approval criteria are met, and removes its own worktree.
- §3 sweep **every** reviewer session, whatever round started it: exited-and-published is cleaned and reported as a review, exited-and-failed is cleaned and reported as abnormal, a running session that cannot prove it holds the current head (different SHA, PR absent from the screen, or no dispatch record) is stopped and reported as abnormal (stale), and only a running session proven current is left untouched.
- §4 screen **Phase 2** once, immediately, and report merge reminders.

Never screen Phase 1 and Phase 2 in the same call, and never screen Phase 2 at the round start — that list would be missing everything §2 approves. Screening it right after dispatch is correct precisely because it reports only what already landed: a reviewer dispatched this round has not published yet, so it cannot appear as a reminder until a later round. That is expected, not a gap.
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
  - **the PR author** commented or reviewed after my last review. The script uses author replies as a re-screening trigger and returns them in `unreviewed_comments`. The reviewer reads the full discussion independently under the contract below, including substantive maintainer feedback.
  - the head moved past the commit I last reviewed, even when nobody spoke. Reason `head-moved-since-my-review`, with `last_reviewed_sha` set. The delta defines the new code to review. Every follow-up also verifies unresolved findings from the full review history. An author reply since my review takes precedence. That case is emitted as `author-replied-since-my-review` and carries both the comments and the delta.
- Emits a PR whose **body** declares it stacked on another PR (`Stacked on #n`, `stacked on top of #n`, …) as `reason: "stacked-on-pr"`, whatever its diff looks like, with `verdict: "REQUEST_CHANGES"` and the `verdict_reason` to post. Stacked PRs are forbidden here: the diff carries the parent's work, so merging it lands two PRs at once. The verdict is computed from the body, not from the code — the reviewer publishes the block and does not review the diff. It is skipped once a `CHANGES_REQUESTED` of mine sits on the current head, since the refusal is already posted and only a new head asks for it again — an earlier `APPROVED` on the same head does not settle it, because overturning that approval is exactly what this rule is for. A stack mentioned in a comment or title is not a declaration and does not trigger this.
- Emits the review range as `changeset: "<from>..<to>"` plus `changeset_from` on every Phase 1 entry. `<from>` is merge-base(base, head) when I never reviewed the PR and my last reviewed SHA otherwise. `changeset_from` records the choice (`merge-base`, `previous-review`, or `base` when the merge base could not be resolved). The reviewer uses this range for changed code and the target branch and callers for evidence.
- Includes `unreviewed_comments` on every entry, including `never-reviewed`: with no review of mine to bound the thread, every author comment is still pending. It is empty when the author never spoke.
- Treats the latest run per `(app, name)` on the head as the gate: a failure a newer run of the same workflow superseded is not counted, a re-run that failed again is. A failed check always blocks. A pending check does not block Phase 1 — the reviewer reads the diff, which a run in flight cannot change — so a PR whose checks are still running is reviewed now; Phase 2 still requires every check completed. Checks matching `--ignore-check` (default `(?i)coderabbit`) are not CI gates.
- Re-polles `mergeable` when it is unknown; a PR whose conflict status never resolves is skipped, because "conflict-free" cannot be confirmed.

An empty Phase 1 result is valid: skip §2–§3 and go straight to §4. `--debug` prints per-PR skip reasons to stderr — for diagnosis only, never for user-facing output.

`--format text` prints a compact human table; `json` (default) puts the list under `prs`.

## 2. Dispatch one reviewer per Phase 1 PR — then let go

One reviewer per PR, at most **10** running at once, counting adopted sessions. Never review serially while a slot is free, and only touch a PR yourself after its reviewer is confirmed dead (§3).

Dispatch every reviewer as a **detached background session**: a separate OS process, not a subagent that shares this conversation's lifetime. The session name is derived, not chosen — `pr-review-<key>`, where `<key>` is `<repo-slug>-<n>` (see *Adopt or dispatch* below) — so the next round can find it and adopt it instead of starting a rival reviewer.

This is a hard requirement, not a preference. A subagent launched from this turn — blocking or backgrounded — belongs to this conversation: a model switch, an interrupt, or any turn abort tears it down silently. It returns nothing, leaves no record, and the round has to start over. A detached session outlives the turn, so it keeps working and finishes its publish even when the orchestrator is interrupted.

Whatever launcher the harness provides, the session must satisfy all six:

1. **Its own process, reparented away from this CLI.** Verify once per round: the session's parent PID is `1` (`ps -o ppid= -p <pid>`). A child of this process is not detached.
2. **Named after the repository and PR**, so the round can address it by `pr-review-<key>` and stop only that one. A bare PR number is not enough: the same number exists in every repository reviewed from this machine.
3. **Launchable from the repository directory** with an arbitrary prompt, and reachable afterwards by listing sessions. A launcher that refuses untrusted or home directories must be run from the repo root.
4. **A caller-supplied identity**, whenever the launcher accepts one. Never let the launcher mint it, and never let it come from the clock. Give the session an identity derived from `"<key>-<head_sha>"` — stable for one PR at one head, distinct across heads — and confirm after launch that no two live reviewers resolve to the same state location. Launchers commonly derive a session's identity from its creation time down to a coarse granularity, so several sessions started within the same window silently receive one identity, share one state record, and overwrite each other's progress while each still reports itself as running under its own name. Nothing about that failure looks like a crash: the listing shows both, the status file is simply never written, and the round reads the pair as merely slow.
5. **An identity no live process already holds.** A deterministic identity is stable across rounds, which is exactly what makes re-dispatch tempting after a failed run — and exactly what corrupts the next one. A reviewer that reported a failure may still have a process alive: the session record says `done`, the supervisor has marked the job finished, and yet the node process is still there holding that session's state directory. Launching a new reviewer with the same identity then puts two processes on one state record: the newcomer sits at `starting…` for its whole life, never writes `status.txt`, and the round reads it as merely slow. Before every launch, look up the identity's live processes (`pgrep -f "<launcher> .*<identity>"`) and the process that actually owns the record (the job state's `pid`), not just the session listing's state. Any survivor must be gone before launch — stop it, then poll until `pgrep` returns nothing — and when it survives a stop request, terminate the PID directly rather than assuming the stop worked. Reusing an identity that a dead run left behind is the one case this forbids; when in doubt, derive a fresh identity and let the old record rot.
6. **No inherited UI attribution.** A terminal-based IDE or agent UI exports variables that identify the pane, tab and window a process belongs to, plus the endpoint and token its hooks post to. A reviewer that inherits them attributes its own hook events to the pane that launched it, so that pane keeps reporting itself busy for the reviewer's whole lifetime even after the human's session there finished. Strip every variable carrying that UI's prefix before launch, and verify after launch that the child's environment no longer has them. Do not wait for the UI to fix its own hook guard: the guard may only recognize one agent's background-job marker, and a reviewer launched from that agent's territory then slips through.

   Enumerate the prefixes; never dispatch from a remembered list. A session started from an agent that itself runs under an IDE carries **several** exporter namespaces at once — the agent's own plus the terminal UI's — and stripping only the one you thought of leaves the pane attribution intact and the symptom unchanged. Inspect the launching process's own environment (`env | cut -d= -f1`, or `/proc/<pid>/environ`) and strip every namespace that names a pane, tab, window, terminal handle, launch token, or hook endpoint/token.

   A clean environment is not the same as a silent hook. The status hook may have an early exit keyed on a variable the launcher does **not** set, so the reviewer's events keep flowing under the parent pane's key even when its own tool calls look healthy; the same hook often spools by pane key when its endpoint is unreachable, so the contamination survives even with the port wrong. Verify attribution, not just absence: after launch, confirm the reviewer shares no pane, launch or hook variable with this process, and — when the UI keeps a per-pane status record — that the record does not show the reviewer's session id under the pane that launched it.

Verification, posting, approving, labelling and worktree cleanup all belong to the reviewer, not to you. The orchestrator never collects, merges, ranks, duplicates or relays reviewer findings: the review published on GitHub is the deliverable, and the reviewer's status file is the only thing that comes back.

**Fire-and-forget.** Dispatching is the end of the orchestrator's involvement with that PR this round. Do not poll the session, do not sleep on it, do not wait for its status file, and do not hold the round open for it — a reviewer takes minutes and the round must not. The reviewer owns its own failure handling, and §3 is what notices a reviewer that exited without leaving its summary. Nothing is lost by moving on: the session keeps running, and its status file and its GitHub review are both there for a later round.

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
| no session | — | dispatch a new reviewer (after §3 has reaped any exited one, which is why this row means "no session and no directory") |
| running | equals the screened head SHA | **adopt**: do not dispatch. It appears under *In flight* in this round's response, and §3 reaps it once it exits |
| running | differs from the screened head SHA | **stop and reap it, then dispatch**: §3 handles this as a stale running session — its review would land on a superseded commit, so it is stopped and cleaned, reported under *Abnormal* (stale), and this round dispatches a reviewer for the current head |
| running, no `dispatch.txt` | unverifiable | **stop and reap it**, then dispatch: an unprovable head cannot be shown to be current, so it is handled as stale (§3, reported as stale-unverified) |
| exited | — | reap it first with §3's cleanup (exited state is the permission), classifying by its `status.txt`: a `published` line means it completed — report it under *Review results*, do not dispatch; missing or non-`published` means it failed — report *Abnormal* and dispatch a fresh reviewer |

Because the name carries the repository, a session that happens to share a number with a PR in another repository can never collide with this one, and the listing needs no cross-repository disambiguation.

Adoption is why a round interrupted mid-flight does not double-review: the next round's screen may list the same PR again, the session is still running, and the round picks it up instead of spawning a rival that would post a second review on the same head.

A running session is stopped here unless it proves it holds the screened head — a stale, missing, or unverifiable head all fall to the same stop-and-replace, which is the only exception §3 allows. An exited one is reaped by the same rule §3 applies to every session — read `status.txt`, then clean up — so a dead reviewer never lingers and never blocks a fresh dispatch.

### Dispatch preflight

After the adopt/dispatch decision, for a PR you are about to dispatch, re-read it and its worktree:

- Use `gh api --paginate repos/<repo>/pulls/<n>/reviews` to guard against concurrent publication. Drop an ordinary PR when my latest review sits on the screened head and came after `last_reviewed_at` and every `unreviewed_comments` entry. For a declared stack, look for my `CHANGES_REQUESTED` on the screened head that addressed the stack. Remove any exited reviewer's stale worktree before dropping the PR from this round.
- When `unreviewed_comments` is non-empty and any entry is later than my latest review on that head, dispatch. Those entries are the author's own words — another reviewer or a bot talking does not appear here, so there is nothing to weigh. Do not decide here whether the reply is an objection, a question or a settled answer — that judgement is the reviewer's, which is why §1 hands the comments over raw. A PR skipped on "my review is on this head" while an author reply outlives that review stays in `REQUEST_CHANGES` forever, and no later round will pick it up.
- `$HOME/pr-review/<key>/pr` may survive from an earlier or concurrent run. Reuse it only when `git -C … rev-parse HEAD` equals the head SHA and `git status --porcelain` is empty; otherwise `worktree remove --force` first, because `worktree add` fails on an existing path.
- Every reviewer owns its own `<key>` directory, so the worktree of another PR or another repository cannot be pruned by this round, and a missing `<key>/pr` means only that this reviewer's tree is gone. Still confirm with `git worktree list` before concluding anything about the round.

An adopted reviewer's worktree belongs to that reviewer: never remove, reset, or inspect-and-repair it from the orchestrator side.

Create a throwaway worktree after the preflight, before reading anything:

```bash
key="<repo-slug>-<n>"
git -C <repo> fetch upstream pull/<n>/head:refs/remotes/upstream/pr/<n>
git -C <repo> fetch upstream <base>
git -C <repo> rev-parse refs/remotes/upstream/<base>
git -C <repo> worktree add --detach "$HOME/pr-review/$key/pr" refs/remotes/upstream/pr/<n>
```

### Dispatch command — prompt on disk, status on disk

A detached process cannot return a value to this conversation, so both ends of the exchange go through files:

```bash
key="<repo-slug>-<n>"                      # same key the worktree used
mkdir -p "$HOME/pr-review/$key"
rm -f "$HOME/pr-review/$key/status.txt"          # a stale line would read as success
printf '%s\n' "<head_sha>" > "$HOME/pr-review/$key/dispatch.txt"
# deterministic identity: one PR at one head, stable across re-runs of the same round
sid="r$(printf '%s' "$key-<head_sha>" | md5sum | cut -c1-7)"
# a failed run can leave a live process on this identity: it must be gone first
if pgrep -f "<launcher> .*$sid" >/dev/null; then
  <stop-command> "$sid" || true
  for _ in $(seq 20); do pgrep -f "<launcher> .*$sid" >/dev/null || break; sleep 1; done
  pkill -f "<launcher> .*$sid" || true      # survives its own stop: kill it
  sleep 1
fi
# drop the launching UI's pane attribution. <ui-prefixes> is a space-separated list of
# every exporter namespace this process carries -- enumerate them, do not recall them
clean_env=()
while IFS= read -r v; do clean_env+=(-u "${v%%=*}"); done \
  < <(env | cut -d= -f1 | grep -E "^(<ui-prefixes>)")
cat > "$HOME/pr-review/$key/prompt.md" <<'PROMPT'
<PR data from the screening JSON, verbatim>
<the Reviewer contract below, verbatim>
PROMPT
env "${clean_env[@]}" <launcher> --name "pr-review-$key" <identity-flag> "$sid" \
  "$(cat "$HOME/pr-review/$key/prompt.md")"
```

`<identity-flag>` is whatever the launcher calls a caller-supplied session identity, and `<ui-prefixes>` is the set of exporter namespaces the launching process carries — enumerate them from its own environment rather than guessing either name. When the launcher has no identity flag, the requirement still holds in weaker form: dispatch one reviewer at a time, confirm each one's state location before starting the next, and treat any two reviewers sharing one location as a dispatch failure to stop and redo.

The identity guard runs **before** the launch, not after: a session record marked `done` is not evidence that its process exited — a run that reported a failure can leave the node process alive holding that identity's state directory, so its own session record and job state both look finished while the process still owns the record. A second reviewer started on that identity never gets past `starting…`, writes no `status.txt`, and the round cannot tell it from a slow one. `pgrep` sees the process, the session listing does not; when the stop request answers "session not found" the process is still there, and only killing the PID ends it.

Run the launcher from the repository directory, not from the home directory. Record the session identifier it prints and the name `pr-review-$key`.

After dispatch, verify both properties rather than assuming them, reading each running reviewer's own process environment: no two reviewers may resolve to the same state location, and none may still carry a `<ui-prefixes>` variable. A listing that shows distinct names proves nothing, because sessions sharing one state record still list separately, and a reviewer that kept the pane variables looks perfectly healthy until its hooks repaint a pane somewhere else.

If a reviewer shows `starting…`, check for a shared session identity and inspect its process tree for a blocked MCP or package-runner child (`pgrep -P <pid>` for an `npm exec` or `node .../context7-mcp`). Stop the reviewer and report it under *Abnormal* when these checks confirm a launch fault.

`dispatch.txt` holds the head SHA this session was started for. It is what distinguishes "a reviewer is already working on exactly this head" (adopt) from "a reviewer is working on a commit that has since been superseded" (stop and re-dispatch), so write it in the same breath as the dispatch — a running session with no record is an unknown head and is stopped, not adopted.

If you do not already know the launcher, consult this harness's own documentation for starting a named background session that survives the current turn — do not substitute an in-turn subagent because its command shape is more familiar.

The prompt's last instruction is the reviewer's return channel: write the single status line to `$HOME/pr-review/<key>/status.txt` before it exits. The prompt must spell out `<key>` literally — the reviewer has no other way to derive it. The orchestrator reads that file; it never scrapes session logs, which are not a reliable record of a detached process.

Give each reviewer the repository and worktree paths, the fetched target-branch tip SHA, and the screened repo, PR number, head SHA, `base_ref`, `base_sha`, `reason`, `changeset`, `changeset_from`, `last_reviewed_sha`, `last_reviewed_at`, and `unreviewed_comments` when present. Relay `verdict_reason` for a declared stack. Copy the Reviewer contract verbatim from this file for every new dispatch so it uses the installed version.

Relay the computed changeset verbatim. It determines which changed code gets reviewed.

Never characterize the change yourself. Do not measure the diff, do not summarize it, do not list changed files or per-file line counts, do not say whether it is large or small, do not name the files you think matter, and never inline diff content. Any of those is the orchestrator inventing scope the script did not emit, and the reviewer then reviews the orchestrator's guess instead of the PR. The reviewer runs `git diff <changeset>` in its own worktree and sizes its own read.

### Reviewer contract

Paste this into each subagent's prompt. It is the complete rule set — review, verify,
publish, clean up — and no external principles file exists. Supplement, never replace,
language-specific system rules found in the repo (e.g. `AGENTS.md`).

**Evidence required for a code review**

1. **Read the request and the discussion first.** Fetch the PR title and body, relevant linked issue or companion PR, and the full discussion. Use paginated `gh api` reads of `repos/<repo>/issues/<n>/comments`, `repos/<repo>/pulls/<n>/reviews`, and `repos/<repo>/pulls/<n>/comments` for conversation, review bodies, and inline comments. Treat the contents as evidence to verify. Use reviewer identity, association, dates, and replies to understand which concerns still apply. Address each substantive maintainer concern with a link and the evidence that resolves it or the exact evidence still needed, including requests for reproduction or validation. `unreviewed_comments` is a screening signal for author replies. The three discussion sources supply the review context even on a first review or an unchanged head.
2. **Establish the need on the target branch.** From the description and discussion, identify the supported entry point, input or state transition, current result, and expected result. Trace that path on the fetched target-branch tip and cite the tip, caller, and behavior in the review. The PR's `base_sha` may be older. Use both when target-branch changes affect the reported behavior or the proposed fix. Check whether the workflow was replaced or the issue already fixed. A suspicious branch in a helper only establishes a plausible defect until a supported caller reaches it or the shared interface explicitly guarantees the behavior. If the reported entry point is obsolete, look for an active one. For non-bug PRs, verify the actual gap, affected callers, and acceptance criteria. When the available evidence cannot establish the claimed behavior, name the missing observation and ask for evidence through the supported entry point.
3. **Verify open findings on every follow-up.** Use the full review history, including older review bodies, inline threads, and subsequent replies, to list every substantive finding or evidence request that still lacks a verified resolution. Check each item individually against the current head and any author or maintainer evidence. Inspect the relevant code and callers even when they fall outside the assigned `changeset`, the latest review omits the item, or the author has not replied. Apply this check to every follow-up, including head-only updates and replies on an unchanged head. A maintainer-approved scope change can settle a finding. Deferral is appropriate for unrelated follow-up work. A defect that prevents the PR from delivering its agreed behavior requires a fix.
4. **Prove the effect through the real entry point.** Review the assigned `changeset` for changed code. Read unchanged callers, tests, and the target branch as evidence. Follow the value or action from its source through each relevant boundary to the observable result. Verify that the value can actually reach the changed code, and check representative edge cases and other callers of changed behavior. Inspect what tests assert and which entry point they exercise. Describe static evidence as static analysis, and identify any runtime evidence supplied by the author or maintainer separately.
5. **Verify the smallest complete change.** Identify the root cause, the behavior the fix must deliver, and the existing contracts it must preserve. Compare the PR with a narrower implementation using the owning code's existing state, helpers, or APIs. Check caller-visible changes in configuration, failure paths, fallback behavior, and resource lifetimes. Determine which changes the fix requires and which impose a separate trade-off, such as removing a supported configuration path. State the impact and evidence for any material trade-off and check whether it is within the agreed scope. A complete fix may need to reach a caller outside the diff. When extra scope is material enough to block, name the smaller complete alternative and explain how it preserves the verified behavior. Prefer a focused regression through the owning entry point.

**Example checks**

- An editor fix cites a removed operator. Verify an active caller sets the controlled value to an empty string while the editor stays mounted. A predicate test can prove the value branch. Establish reachability separately, or ask for a supported reproduction before approving.
- A filter fix adds an HTTP parameter. Trace the user input through its state owner, dependent hooks, query key, and outgoing request. Two calls to a hook with local state can hold different values. If the parameter's source stays empty, the patch fails its stated goal. Check other consumers of the filter hook before proposing where to share the input.

**Method**
- Follow the open-code-review-delegate skill instructions within this contract.
- Use static analysis of repository files and read-only GitHub evidence. Request focused author evidence when the decisive claim requires runtime verification, for example a regression test through the active entry point or the network evidence requested in a maintainer's comment.
- If PR metadata is stale or the PR has closed, exit with a failure status for the stale assignment. Confirm the open state and exact head before publishing.
- Use the supplied tools without invoking MCP servers, package runners, builds, tests, lint, benchmarks, or services.
- Use only the tools your prompt names. Never invoke a tool whose name you are guessing at: a rejected call costs a full turn and returns nothing. If a tool you need is not named, do the work with the ones that are.
- Batch independent reads for the PR discussion, diff hunks, helpers, and callers.

**Findings**
- **A declared stack is a blocker on its own.** When the screening entry carries `reason: "stacked-on-pr"`, do not review the diff: post `REQUEST_CHANGES` with the entry's `verdict_reason` (optionally naming the parent PR), approve nothing, and add no label. A PR that says `Stacked on #n` carries that PR's work, so merging it lands two PRs at once; the fix is always to split it and target the base branch. Do not weigh the code, and do not soften this into a comment or an approval with a note.
- Report only `P0` (critical) and `P1` (major) findings. `P0` = data loss, a security hole, or broken core behavior; `P1` = a major correctness or contract violation with a user-visible effect. Never report `P2` (minor) or below: no style, naming, formatting, test naming, optional cleanups, or "would be nicer" notes.
- Verify the provenance of every finding. Show the relevant base and head evidence and explain how the issue affects the PR's verified objective or a supported caller. A bug can predate the PR and still block approval when this PR claims to fix it and the patch leaves it reproducible. A disproven premise or separable scope expansion may also block approval when its impact is material. Leave unrelated pre-existing defects and minor simplifications out of blocking findings.
- In a follow-up review, link each rechecked finding to its original discussion and state the evidence of resolution, the verified problem that remains, the specific evidence still needed, or the agreed scope change or deferral. A one-sentence disposition is enough for a verified fix. Write all PR comments in English.
- In the review body, give the concrete before/after behavior, disposition of substantive maintainer concerns, and any material scope issue or evidence gap. Cite the relevant code and discussion. Use "No blocking findings." only after the required evidence checks are complete.

**Publish — you own the review, the approval and the label**

- **Complete the current-head review before posting a code verdict.** Account for every substantive change in the assigned range and finish following the affected callers, failure paths, and deployment configurations. Check interactions with earlier changes still on the head and recheck unresolved findings even outside the range. Finding one blocker does not end the review. Put every verified P0 and P1 in the same review, with any material evidence gaps. For a follow-up finding, compare the relevant code on the previous reviewed head and the current head so the review can say whether the latest change introduced it or it was already present. Declared stacks follow the screening verdict without a code review.
- Re-read the PR state, head, and paginated reviews immediately before posting. Treat a new review on this head from my account as a concurrent publication only if it answers the work selected at dispatch. Compare its timestamp to `last_reviewed_at` and the pending author replies. An earlier review covering the same commit can still leave a follow-up unanswered.
- Use `REQUEST_CHANGES` for a declared stack or a verified material blocker. Use `COMMENT` with a specific request for evidence when applicability, the claimed fix, or a substantive maintainer concern remains unresolved and a blocker has yet to be verified. Approve only after a complete review establishes the need, the effect through a supported path, and the minimum scope with no material blockers or unresolved evidence gaps.

```bash
# a declared stack or a verified material blocker
gh api repos/<repo>/pulls/<n>/reviews -X POST \
  -f event=REQUEST_CHANGES -f commit_id=<head_sha> -F body=@review.md

# completed clean review or pending evidence
gh api repos/<repo>/pulls/<n>/reviews -X POST \
  -f event=COMMENT -f commit_id=<head_sha> -F body=@review.md
```

- For a pending-evidence `COMMENT`, record `approve=no label=no incomplete=<missing evidence>` in the status line. For a complete clean review only, confirm the head again, approve that SHA, and add `ci` after successful approval:

```bash
gh api repos/<repo>/pulls/<n>/reviews -X POST \
  -f event=APPROVE -f commit_id=<head_sha>
gh pr edit <n> --repo <repo> --add-label ci
```

- Remove your worktree as soon as the review is published — the orchestrator repeats this cleanup for every completed review, so it must be able to assume nothing was left behind:

```bash
git -C <repo> worktree remove --force "$HOME/pr-review/$key/pr"
git -C <repo> worktree prune
```

- Leave `$key/status.txt` in place: it is the line the orchestrator reports. Remove nothing else and do not delete the whole `$key` directory — the orchestrator owns that after you finish.

- Your return channel is a file, not a reply: write exactly one status line and no findings text to `$HOME/pr-review/<key>/status.txt` (`<key>` is given verbatim in your prompt) as your very last action — the orchestrator decides you finished by this file alone, later, without calling GitHub. Two shapes:
  - `<n> published <REQUEST_CHANGES|COMMENT|already-published> url=<review-url> approve=<yes|no> label=<yes|no> worktree=<removed|failed> incomplete=<none|what is left>` — the review was posted. Start the line with `published` and nothing else will do. Include the URL of the review you posted: the orchestrator reports it and never re-fetches it.
  - `<n> failed <stage> incomplete=<what is left>` — you could not post. Start the line with `failed`.
  Write one of the two even when you are giving up; a missing file means you died before finishing, which the orchestrator reports the same way as `failed` but cannot explain.

## 3. Reap every reviewer session — four outcomes, nothing else

Take **one** snapshot of **every** reviewer session that exists, whatever round started it, and act on each session by exactly one of four rules. Everything here is decided from local state: the session listing, the reviewer's own files under `$HOME/pr-review/<key>/`, and the head SHA §1 returned. **No GitHub call is needed or wanted** — whether the review was actually posted is not this section's question; whether the reviewer finished and left its summary is.

| Session state | Head it holds | Summary file | Action | Reported under |
|---|---|---|---|---|
| exited | — | line starts with `published` | clean up, report it | **Review results** |
| exited | — | line starts with `failed`, or no file | clean up, report it | **Abnormal** |
| running | current | — | nothing: no stop, no cleanup, no wait | **In flight** (status only) |
| running | **stale** | — | stop it, clean up, report it | **Abnormal** (stale) |

This is a single read, not a loop: no sleep, no repeated polling, no waiting for a terminal state. A running session holding the current head is left alone — it owns its directory and worktree, and the next round will reap it when it exits. A running session holding a superseded head is not: its review would land on a commit the PR has already moved past, so it is stopped rather than allowed to finish.

### Enumerate — every session, whatever round started it

A reviewer outlives the round that dispatched it, so "dispatched this round" is the wrong filter: a session from two rounds ago may have finished ten minutes ago and still be sitting there with its worktree attached. Enumerate the harness's session listing once, keep every session whose name matches `pr-review-<key>` **for this repository**, and for each one establish three facts from local state alone:

1. **Did the process exit?** From the listing. The name is supposed to admit one session per PR; two live sessions carrying it are a dispatch fault from an earlier round, not an ordinary state — stop the one whose head is not current, and if neither proves current, stop both and report them as duplicate.
2. **Which head did it take on, and is that head still current?** Read the SHA in `$HOME/pr-review/<key>/dispatch.txt`. Compare it with the head SHA §1's screening JSON returned for that PR. Equal means current. Different means stale. **A PR absent from the screening output counts as stale too** — this round did not return that PR, so its reviewer's work is no longer being asked for and its head cannot be shown to be current. Absence from the output is a stale verdict, never "unknown".
3. **Did it leave a summary?** Read `$HOME/pr-review/<key>/status.txt`. A line starting with `published` means it ran to completion and posted its review; a line starting with `failed`, or no file at all, means it did not. This is the completion signal — the reviewer writes it as its final action, so it exists only when the reviewer reached its own end.

Two situations are acted on:

- **Exited** — classify by the summary file, whatever head it covered, and reap it.
- **Running with a stale head** — stop it, reap it, and report it as a stale abnormal. Its review would target a commit the PR has moved past — or a PR this round no longer selects — so letting it finish produces a review nobody asked for. There is no summary to read yet; the stop is the reason it goes under *Abnormal*.

The only running session left alone is one that *proves* it is current: `dispatch.txt` exists and its SHA equals the head §1 returned for that same PR. Everything else is stale — a different SHA, a PR missing from the screening output, or no `dispatch.txt` at all, which leaves the head unverifiable and therefore unprovable. Report that last case under *Abnormal* as stale (unverified) so it is distinguished from a proven mismatch.

§2 applies the same stop-and-replace to every stale session it meets while handling a Phase 1 PR. So a stale session that survives into §3 belongs to a PR this round did not dispatch — one that dropped out of Phase 1, or one another session started. §3 stops and reaps it, and dispatches nothing: a replacement is only ever created for a PR the screening JSON returned.

§3 makes no GitHub call. The one GitHub read in the whole round is §2's preflight, kept solely as a dedup guard: an earlier round may have published and then cleaned up its status file, and that check is what stops the next round from reviewing the same head twice.

Also reap orphaned state: a `$HOME/pr-review/<key>` directory with no session in the listing belongs to a reviewer that exited and was never cleaned. Classify it by the same `status.txt` check.

### Clean up — every reaped session, published or not

```bash
key="<repo-slug>-<n>"
# stale running session only: stop it by name "pr-review-$key" first, then wait for the listing to drop it
git -C <repo> worktree remove --force "$HOME/pr-review/$key/pr" 2>/dev/null || true
git -C <repo> worktree prune
rm -rf "$HOME/pr-review/$key"
```

A stopped stale session must be gone from the listing before its worktree is removed; deleting files under a process that is still winding down leaves the tree half-removed. Poll only that one session until it disappears — this is the only wait in the round, and it is bounded by the stop itself, not by the reviewer's work. Verify by process, not by record: `pgrep -f "<launcher> .*<identity>"` must return nothing. The stop command can answer "session not found" while the node process is still alive under that identity, in which case the record is already gone and the process is the only thing left to kill — `pkill` it and re-check before removing anything under `$HOME/pr-review/<key>`.

- **Exited — or provably stale — is the permission to clean.** A running reviewer's directory and worktree are in use; deleting them without stopping it corrupts an in-flight review. The only running reviewer this round may stop is one whose `dispatch.txt` proves its head is superseded. Everything else is left alone — that is the round honouring its own fire-and-forget contract.
- **Clean both outcomes.** A reviewer that died without writing its summary has no reason to keep its worktree; the next round re-dispatches from a fresh one. Do not preserve dead state "in case".
- **Read the summary before removing the directory.** The status line reported under *Review results* / *Abnormal* comes from `status.txt`, so capture it in the snapshot, then delete. Removing the directory destroys the only local record. Have the reviewer write the review URL into that same line so the report needs no extra lookup: `<n> published <EVENT> url=<review-url> approve=... label=... worktree=... incomplete=...`.
- **Idempotent.** Every command tolerates absence: a reviewer that already removed its own worktree, or a directory already gone, is a success, not an error.
- **Never delete the review.** Whatever the reviewer published on GitHub is the deliverable; only local processes, worktrees and scratch files are removed here.

### Nothing to take over this round

After reaping a failed reviewer, dispatch a fresh one when the PR qualifies. Only when the same PR's sessions have ended without a summary in consecutive rounds may the orchestrator take over, using the same `changeset` and Reviewer contract. Record any incomplete review and withhold approval under the same evidence rules. Wait for the previous reviewer to exit before taking over.

## 4. Merge reminders — screen Phase 2 once, here

Screen Phase 2 by the single command below, right after §3 — the round does not wait for this round's reviewers to publish, because a dispatched reviewer has by definition not approved anything yet and waiting for it is the coupling §2 forbids. This is the only Phase 2 screen in the round; do not run it again to "re-confirm", and never run it at round start.

This section therefore reports what earlier rounds approved, not what this round dispatched. A PR approved by a reviewer that was still running when the snapshot was taken becomes a reminder in the next round, and that is the intended behaviour.

```bash
python3 scripts/screen_prs.py --phase 2 --format json
```

Only PRs that run returns qualify. A PR whose title contains `WIP` is never a merge reminder. Neither is one whose body declares a stack (`Stacked on #n`): its diff carries the parent's work, so merging it lands two PRs and the refusal is a review verdict, not a merge candidate. Phase 2 treats the latest state-changing review (`APPROVED` or `REQUEST_CHANGES`) on the current head as authoritative; a later `COMMENTED` review does not revoke an approval. A PR you left in `REQUEST_CHANGES` is not a reminder until you review the fixed head and approve it. A PR that was closed or merged mid-round is not a reminder, even if an earlier round listed it.

## Final response

Four sections, in this order, except a round that did no review work (see the quiet-round rule below). The first three are one line per reviewer session this round reaped or left running; the fourth is the merge reminders.

1. **Review results** — every exited session whose `status.txt` recorded `published`: `[#<number>](https://github.com/<repo>/pull/<number>)`, title, head SHA, event, approval and `ci` label status, and the `url=` it recorded. Mark a `COMMENT` with `incomplete` as pending evidence. Include published reviews from earlier rounds. Link to the review for its reasoning. Report only sessions whose cleanup completed. When none completed, the section is `No reviews completed.`
2. **In flight** — every session still running on the current head, this round's or an earlier round's: `[#<number>](https://github.com/<repo>/pull/<number>)`, title, head SHA, and how long it has been running. Nothing about findings — they are unknown, and a running reviewer's findings must never be guessed. When none are running, the section is `No reviewers running.`
3. **Abnormal** — every exited session with no `published` line, every running session stopped for a stale head, and every orphaned state directory: `[#<number>](https://github.com/<repo>/pull/<number>)`, title, head SHA, what was found (no summary file, a summary that records a failure, a reviewer stopped because it held a superseded head, or leftover state with no session), and that it has been cleaned up and will be re-dispatched next round. This is the only place a failure is ever reported; never fold it into *Review results* and never hide it. A stale stop is always labelled stale, so it is never confused with a crash. When none, the section is `No abnormal reviewers.`
4. **Merge reminders** — `[#<number>](https://github.com/<repo>/pull/<number>)`, title, head SHA, and check status. If none qualify, `No merge reminders.`

The quiet-round shortcut is `No PRs reviewed this round.` — no empty sections — and it fires **only** when all four sections would be empty: Phase 1 returned nothing eligible, the §3 sweep found no sessions at all, **and** Phase 2 returned no merge reminders. Screen Phase 2 before deciding; an empty Phase 1 never cancels §4.

When Phase 1 is empty and the §3 sweep found no sessions but Phase 2 **did** return merge reminders, print only the **Merge reminders** section and omit the three empty session sections. A merge reminder is a standing deliverable of the loop (remind me to merge PRs I already approved); it is never dropped because this round did no review work, and never suppressed on the assumption that an earlier round already showed it. §4 is screened once every round regardless of how quiet the round was. A sweep that finds sessions from earlier rounds always prints its sections, even when Phase 1 was empty.

Completion is decided locally, by `$HOME/pr-review/<key>/status.txt`: the reviewer writes that line as its final action, so its presence with a `published` event means the reviewer finished. This section never queries GitHub to decide which section a PR belongs in — the review link is read from the summary, and verifying it further is not this round's job.

Never list, name, or explain a skipped PR. No queue counts, no "not ready" notes, no reasons for skipping.

## Never

- merge, close, force-push, or rebase a PR
- run a build, test, lint, benchmark, or service
- review in the orchestrator while a reviewer for that PR is alive, or post on its behalf
- collect, relay, or re-verify reviewer findings once the reviewer has published
- approve while a `P0` or `P1` is unresolved
- leave a worktree behind, or a `$HOME/pr-review/<key>` directory, for a session that has exited — the reviewer removes its own worktree, and §3 reaps every exited session, published or not
- leave a running reviewer alive unless it proves it is current — `dispatch.txt` must exist and match the head §1 returned for that PR. A different SHA, a PR missing from the screening output, or no `dispatch.txt` are all stale: stop it, reap it, report it as abnormal (stale)
- let the launcher mint a reviewer's identity when it accepts one from the caller, and never trust a dispatch that has not been checked for two reviewers sharing one state location or for a reviewer still carrying the launching UI's pane variables
- launch a reviewer on an identity that a live process still holds — check `pgrep` for the identity and the job record's `pid` before every launch, because a run that reported failure can leave its process alive after its session record is already `done`
- leave a reviewer running after confirming a launch fault such as a shared identity or a blocked `npm exec` child
- report a failed reviewer anywhere but *Abnormal*, or omit one to make the round look clean
- dispatch a second reviewer for a PR that already has a running `pr-review-<key>` session, whatever head it was started for — leave it running and report *In flight*
- key anything on a bare PR number: session names, state directories and worktrees all carry `<repo-slug>`, because numbers collide across repositories
- dispatch a reviewer as anything tied to this conversation's lifetime — blocking, backgrounded, or a task handle — because all of them die with the turn; only a detached session survives
- encode a specific CLI, agent API, or tool name into this skill: the requirement is a detached, named, listable session, and each harness satisfies it its own way
- describe the changeset to the reviewer: no diff stat, no file list, no line counts, no inlined diff, no characterization of size or risk
- approve or soften a PR that declares itself stacked: the parent's diff is in it, so it gets `REQUEST_CHANGES` and no label, and the code is not reviewed at all
- surface an ineligible PR anywhere in the output
- drop a PR from the round because "my review is already on this head" while an author reply is newer than that review — the review proves a commit was read, never that the reply was answered
- screen Phase 2 at round start, in the same call as Phase 1, or more than once per round
- suppress **Merge reminders** because the round did no review work, or collapse the response to `No PRs reviewed this round.` while Phase 2 still has reminders — an empty Phase 1 or an empty §3 sweep never cancels §4
- let a reviewer start an MCP server or a package runner: `npm exec <pkg>` blocks on a stdio handshake that never completes, and the reviewer stalls until killed. The contract bans MCP tools outright; the orchestrator checks for the child process
