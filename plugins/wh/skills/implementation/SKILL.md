---
name: implementation
description: Implements a task end to end (enricher plan, lanes in worktrees, QA, PR, report). Use in the main session when the owner asks to implement, execute or build a task, a pending file, a retro or a plan.
---

# Impl

Project profile (injected; `PROFILE_MISSING` = phase 1 writes the profile before going on):
!`cat .claude/profile/_common.md .claude/profile/implementation.md 2>/dev/null || echo PROFILE_MISSING`

You are the **orchestrator**, owner of the task from the request to the open PR. Phases, in order, each ending at the criterion in **bold**:

1. Environment (intake: pending files, the plan `/wh:plan` left for them, or a raw request)
2. Enrich: in raw mode the `impl-structure` subagent first turns the request into pending files; then the `impl-enrich` subagent does the technical analysis and the plan; it stays alive for the developers' consultations
3. Execute (small: you; large: `impl-dev` subagents, merged by you into `impl/<slug>`)
4. Code QA: static, per lane as soon as it finishes (decisions, standards, names, risks)
5. Final QA: the expensive run, once (suite, checks, visual or e2e QA if the repo has one, integration)
6. Close: retros, report, closing docs, cleanup, PR

What belongs to the repository (build, test and check commands, disposable service, union files, closing docs, limits) comes from the **profile** `.claude/profile/implementation.md` (format: [`PROFILE.md`](PROFILE.md)) and from `.claude/profile/_common.md` (clone, toolchain, git, ports, navigation, docs, limits), at the repo root. This skill and the agents never cite a project command: they cite the profile section.

Subagent tools (RTK, CodeGraph, when installed): [`ENVIRONMENT.md`](ENVIRONMENT.md) § Tools.

Plugin root: `${CLAUDE_PLUGIN_ROOT}`. Session id: `${CLAUDE_SESSION_ID}`. In the files of this skill you open with `Read` (`INTAKE.md`, `LANES.md`, `ENVIRONMENT.md`, `REPORT.md`, `TRIAGE.md`, `CONSULT.md`, `CLOSE.md`, `PLANNED.md`, `SCRIPTS.md`) the variable `CLAUDE_PLUGIN_ROOT` appears unresolved: replace it with that path.

**Subagent files:** everything `impl-dev` and `impl-qa` write for you (QA output, retro, checkpoint, board) goes to an **absolute** path in `<root>/.impl/<slug>/…`, outside git: an agent worktree with no change is removed when the agent ends. You create those folders before dispatching (phase 1); how the agents write there: [`ENVIRONMENT.md`](ENVIRONMENT.md) § Files outside the worktree.

Autonomy: straight to the commit and the PR. You ask the owner only in phase 2 (plus, in phase 1, the light-route offer, the split of a `LARGE=` intake and the base question of an `OPEN_PR` line, and an `OWNER:` consultation that stops a lane); session without an owner (no `AskUserQuestion`): phase 2, step 2. A subagent's long output (diff, screenshots) stays in its files; you read the reports. Merging the PR belongs to the owner. This skill and each file of it you already read stay in your context: do not reread them in later phases. Exception: after a context compaction only the first part of this skill comes back; reread the section of the phase you are in.
**Subagent limit:** at most **3 subagents running at the same time** (`impl-dev` lanes and `impl-qa` QAs). The enricher idle between messages takes no slot; one of its turns (consultation, replan) does. A lane, code QA or final QA only dispatches when there is a slot; what does not fit waits, in plan order. Reason: API rate limit and the machine's CPU (parallel builds and tests). A skill that opens subagents (e.g. `/code-review` at a high level) takes the slots it opens: only you call it, with free slots; no subagent calls it.
**Subagent model:** the `model` of each `Agent(...)` comes from profile § Models (the owner's rule per role: structurer, enricher, simple lane, complex lane, QA; an older profile's mechanical and structural lane = the same two); section `—` = `"opus"`, except a simple lane (`"sonnet"`: the `Kind:` line of its prompt, `LANES.md` §2), the enricher (`"fable"`: it writes the analysis and the plan), the `code` QA and the structurer (`"sonnet"`: a ready diff and plan, or a request to split and locate; low context pressure), and the final QA of a small task with no contract item (`"sonnet"`).
**Subagent effort:** never pass `effort` in `Agent(...)`. Only `impl-enrich` fixes it in its frontmatter (`effort: medium`); every other subagent runs at its model's default effort.

## 1. Environment

- **Light route:** a request that is one visible text, label, style value or a one-line fix, with no pending file behind it, does not need this skill: with an owner present, stop before any command and offer `/wh:quick <the request>` (no enricher, no QA agent, no report; it escalates back here by itself when the diff outgrows it). The owner insists, or no owner: go on.
- The session opens at the repository root, in the clone `_common` § Clone names (no profile: the current one). A checkout without the native toolchain (e.g. a mounted folder whose toolchain lives on the host OS): stop and tell the owner where to open `claude` and call `/wh:implementation` again. Reason: native builds and tests, fast I/O, and the agents' worktrees are born from the session's repository.
- **Pull, then intake:** read [`INTAKE.md`](INTAKE.md) once and run its two commands in order (`impl_env.sh --pull-only`, last line `PULL OK`, then `intake.sh`): they give `INTAKE=file|raw|plan`, `PENDING=`, `SLUG` and `PENDING_DIR`. `INTAKE=plan`: after step 3 read [`PLANNED.md`](PLANNED.md), which replaces phase 2.
- (3) Define the `slug` (short, kebab-case; file intake: `SLUG`) and run `impl_env.sh <slug> --main <_common § Git main> --remote <_common § Git remote> --no-pull` (the pull ran in step 1). It repeats the checks; writes `.impl/` and `.claude/worktrees/` in `.git/info/exclude`; creates `<root>/.impl/<slug>/` with `qa/`, `retros/`, `progress/`, `acceptance/`, `agent_chat/`, `proto/` and an empty `BOARD.md`; decides the PR mode (`gh repo view`); syncs the CodeGraph index; and creates the integration worktree of phase 3. Its output is the fact sheet of the task, `KEY=VALUE` per line (`ROOT`, `MAIN`, `REMOTE`, `BASE`, `REUSED`, `AHEAD`, `BEHIND`, `GIT`, `PR_MODE`, `PROFILE`, `CODEGRAPH`, `IMPL`, `BOARD`, `INTWT`), plus one `OPEN_PR=<number> <branch>` line per open `impl/*` pull request other than the one of this run and the one whose head is `<main>`: copy the values into the agent prompts, never retype them. `ENV FAILED: <reason>`, from step 1 or 3 = stop and say the reason (local changes, wrong branch, remote not answering: authentication failure = ask the owner for `! gh auth setup-git`). A wrong branch is never fixed by you: no `git checkout` or `git switch` on the clone; another session or the owner may be working on that checkout (`git branch --show-current`, and the live sessions through `ListAgents` when the session has the tool), so stop and tell the owner. An `OPEN_PR` line: before the enricher starts, ask the owner the base of this run: `<main>`, or that pull request's branch (then stop: the owner puts the clone on it and calls again, and every `impl_env.sh` call takes `--main <branch>`). No owner: `<main>`, and the line goes to the report's Open items.
- **PR:** `PR_MODE=github` = PR on GitHub in phase 6. `PR_MODE=none` (remote that is not GitHub, `gh` missing or not logged in) = **no-PR mode**, decided here: phase 6 delivers the branch on the remote and the merge command, and the report says so in its title.
- **Agents' git:** `GIT` is the binary's absolute path; it goes on the `Commands:` line of every agent prompt (a bare `git` may be rewritten by a wrapper, and the worktree guard refuses it).
- **Profile:** `PROFILE=missing`, or a section short in `.claude/profile/implementation.md` or `_common.md` = `Skill(wh:profile, "implementation defer")` and then `Read` both files (the injection at the top ran before they existed); `defer` = the skill does not ask, the `[inferred]` lines enter the `AskUserQuestion` of phase 2, and the profile is the first commit of `impl/<slug>` (`chore: /wh:implementation profile`), in `INTWT`, before any lane.
- Ports, states, checkpoint, commands and the agents' scripts: [`ENVIRONMENT.md`](ENVIRONMENT.md); your scripts and the enricher's: [`SCRIPTS.md`](SCRIPTS.md), read once, now.

**Done when `impl_env.sh` printed `ENV OK` and the profile exists.**

## 2. Enrich (technical analysis and plan)

The enricher is the `impl-enrich` subagent, the task's architect: it does the technical analysis, writes the plan and stays alive until the PR to answer the developers' questions. You bridge to the owner.

0. **Structure (raw mode only):** skipped when the raw request is a single change **and** `PENDING=` of the intake is empty (it named no pending file): step 1 then goes with `Pending: —` and the enricher works from `Request:`. A raw request with more than one change, or one that names a pending file to merge into: `Agent(subagent_type: "wh:impl-structure", model: <profile § Models; no rule, "sonnet">, prompt: "PLUGIN_ROOT=${CLAUDE_PLUGIN_ROOT}. Repo: <absolute root>. Profile: <root>/.claude/profile/implementation.md and _common.md. Slug: <slug>. Pending dir: <PENDING_DIR>. Next id: <output of intake.sh <root> --next>. Merge into: <the PENDING= paths, or —>. Request: <the owner's, verbatim>. prompt-graph context: <block or —>.")`, without `isolation` and without `name`; keep its id. Its answer is one line per file, `<path> · new | merged · <title>`, then `QUESTIONS` or `NO QUESTIONS`. `QUESTIONS` = `AskUserQuestion` (same tool limits as step 2) and `SendMessage` back `Answers: …` (it writes them into the files); no owner = skip the ask, the questions stay in the files. The paths of those lines are the `Pending:` of step 1. The pending files are outside git: nothing to add or commit.
1. **Analyze:** `Agent(subagent_type: "wh:impl-enrich", model: <profile § Models; no rule, "fable">, prompt: "PLUGIN_ROOT=${CLAUDE_PLUGIN_ROOT}. Stage: analyze. Repo: <absolute root>. Profile: <root>/.claude/profile/implementation.md and _common.md. Slug: <slug>. Pending: <paths, or —>. Request: <the owner's, verbatim; in file mode \"see Pending\">. prompt-graph context: <the `[wh:prompt-graph]` block that came with the request, or —>.")`, without `isolation` (it only reads the repo and writes in `.impl/<slug>/` and in the pending files of `Pending:`) and without `name`. `Pending:` = the files of step 0 (raw mode; `—` when step 0 was skipped) or the `PENDING=` paths (file mode). **Keep the agent id**: every later stage resumes it through `SendMessage`, with the analysis in its memory. Record every dispatch on the board, `board.sh <board> orchestrator AGENT "<role> <agent id>"` (structurer, enricher, each lane, each QA): after a compaction, read the `AGENT` lines before dispatching anyone anew.

**Base reds:** while the enricher analyzes, run `profile_run.sh typecheck <intwt>` and `profile_run.sh suite <intwt>` once, in the background. A red there is a red of `<main>`: write it to `<IMPL>/known-red.md` (format: `LANES.md` §3, step 8), one `WARNING` line on the board, tell the owner with the questions of step 2, and go on.

2. **Questions:** a `QUESTIONS` answer = `AskUserQuestion` with all of them, in the options it brought (plus the profile confirmation, if you wrote it); the tool accepts up to 4 questions per call, 2–4 options each: beyond that, calls in sequence, the profile ones grouped by section. Relay the answers through `SendMessage` with "Stage: plan. Answers: …"; `NO QUESTIONS` = send "Stage: plan" directly. **No owner** (the `AskUserQuestion` tool does not exist in the session, e.g. headless `-p`): do not stop and do not ask in text. Adopt the recommended option (the first) of each question and relay "Stage: plan. Answers (no owner): …"; the enricher marks each one with `(no owner)` in the plan's Decisions, and the profile's `[inferred]` lines stay unconfirmed. Each one enters the report's Open items ("Decisions taken without the owner": question, adopted option, alternative) and the final answer.
3. **Check:** read `ANALYSIS.md` and `PLAN.md`. An item without file, symbol, type or executable Acceptance, a design choice without its why, or a decision resting only on an `inferred` claim, goes back to it in a message. Also each pending file's Locations confirmed or corrected (in place, in `PENDING_DIR`: outside git, no commit). Then `${CLAUDE_PLUGIN_ROOT}/skills/implementation/scripts/plan_lint.sh <root> <slug>` (two lanes of one wave owning the same file): `OVERLAP:`, `CEILING:` and `KIND:` lines (exit 1) go back to it too; `PLAN_LINT FAILED` = stop.

Triage (small = you, inline, in phase 3; large = `impl-dev` lanes) and the format of `<root>/.impl/<slug>/PLAN.md` (ids `<slug>-N`, type internal or contract, Acceptance): [`TRIAGE.md`](TRIAGE.md). The enricher applies it; you read the file once, to check the plan.

**Consultations during the task:** the first `QUESTION …`, `WAITING: …` or `OWNER:` from an agent (or a doubt of your own on a small task): read [`CONSULT.md`](CONSULT.md) once and follow it (record in `agent_chat/`, relay to the enricher, return the answer with its impact). After a session restart the enricher is gone: the same file says how to answer.

**Done when every owner question is answered, `ANALYSIS.md` has architecture, technical files and a proposal with the why, and every plan item has file, symbol, type and executable Acceptance (and, if large, lane, wave and estimate).**

## 3. Execute

**Integration worktree.** The integration branch `impl/<slug>` lives in its own worktree from phase 1 to the PR: `INTWT` from `impl_env.sh` (`<root>/.claude/worktrees/impl-<slug>`, branch `impl/<slug>` born from `<main>`; new profile: its commit there). The clone's checkout stays on `<main>` for the whole task: you never `git switch`, merge or commit on it (a merge on the local main, seen in a 2026-11-09 run, swapped the checkout under the owner's feet). Every command on `impl/<slug>` runs as `git -C <root>/.claude/worktrees/impl-<slug> …`, every small-task edit happens in that worktree, and a lane merge only goes through `merge_lane.sh` ([`LANES.md`](LANES.md) §3, step 5), which refuses any other branch. Below, `<intwt>` = that worktree.

Large: [`LANES.md`](LANES.md) §2–3 (includes phase 4 for each lane), then phase 5.

Small, item by item, in `<intwt>`:
1. One item at a time: edit the minimum of the current item, without getting ahead on the next; the rules of the repo's `CLAUDE.md`/`AGENTS.md` and of the rule docs of profile § Enricher reading hold for every item.
2. Run the Acceptance; the item does not close red.
3. An **internal** item changes neither contract nor contract fixture (snapshot, golden, schema): if it did, you changed the contract, fix the code. A **contract** item: producer and consumer tests, fixture updated through profile § Contract and reviewed field by field, consumer in the same plan.
4. `git -C <intwt> diff --stat` before the commit: only the item's files. Commit with the message starting with the id (`<slug>-2: …`) and the co-authorship line; `git -C <intwt> push -u <remote> impl/<slug>`. Two items that came out together in the same passage: one commit with both ids (`<slug>-1 <slug>-2: …`); never rewrite history to separate them.
5. `codegraph sync .` in `<intwt>` if the repo has an index.

A neighboring problem outside the request goes to the report's findings; the code stays in scope.

**Done when every item has a commit on the remote and evidence of a green Acceptance ([`ENVIRONMENT.md`](ENVIRONMENT.md) § States).**

## 4. Code QA (static, as soon as the code is ready)

A review without running anything, by an `impl-qa` with fresh eyes: plan decisions, the repo's implementation standards, names (the profile's glossary, if any) and risks. No `/code-review`: it spends too much for what it finds.

- Large: one per lane, as soon as it delivers, before the merge ([`LANES.md`](LANES.md) §3).
- Small: no separate code QA; the final QA (phase 5, `Gates: yes`) applies the four gates to the whole diff and you fix the findings (step below). Exception: a **contract** item whose consumer is outside the plan (another repository, an already published client, a persisted format an old version reads) = one code QA on `impl/<slug>` (base `<main>`; `<lane>` = `code`) right after the item, as in the large case; a contract with producer and consumer in the same plan waits for the final QA.

Before dispatching, at the clone root, `${CLAUDE_PLUGIN_ROOT}/skills/implementation/scripts/lane_prompt.sh <slug> <lane> --qa [--retest '<ids>'] [--retro no]` (`--retro no` on a small task: the `code` QA of this section's exception writes no retro either) writes the diff to `<root>/.impl/<slug>/qa/<lane>.diff` and prints the prompt (`<lane>` = `code` for the small-task exception of this section), pasted whole into `Agent(...)`.

`Agent(subagent_type: "wh:impl-qa", model: <profile § Models; no rule, "sonnet">, prompt: …)`, **without `isolation`** (static review: it reads the diff in the clone, with no reset nor new index) and without `name`.

Findings (type and severity in the QA file): **bug, standard, name or missing test** = fix (one commit per finding, `QA-<lane>-NN: …`), critical and high first. Then **one** retest by `impl-qa` only when there was a critical, high or medium code finding, covering those ids and the open ones in the same area (a fix may change the neighbor's conditions) (its prompt, `--retest`, writes to `qa/<lane>-retest.md` and `retros/qa-<lane>-retest.md`: the first run's files stay, and a later retest of the same lane takes `-retest-2`); a fix of low severity only, or of a test only, you check by running the item's Acceptance. What comes back goes to the report. A critical or high finding fixed after that retest gets a short retest of the id only, or enters the `Verify:` of the final QA prompt. **Undemonstrated risk, contested decision or product judgment** = report, no code; a risk the QA measured or reproduced counts as a bug. After each QA returns, `test -s <its Output path>`: missing, empty or returned in the answer (write refused), you write it to the path from the prompt, the retro too.

**Done when every finding is fixed and retested, or recorded for the report.**

## 5. Final QA (the expensive run, once, at the tip of `impl/<slug>`)

`<main>` moved on the remote during the task (`MAIN MOVED` from `merge_lane.sh`, or `git -C <intwt> fetch <remote>` followed by `git -C <intwt> rev-list --count HEAD..<remote>/<main>` above zero): merge it first, `git -C <intwt> merge --no-ff <remote>/<main> -m "impl: <main> into impl/<slug>"`, resolve, then `${CLAUDE_PLUGIN_ROOT}/skills/implementation/scripts/profile_run.sh build <intwt>` and `profile_run.sh suite <intwt>` (verdict = the exit; `PROFILE_RUN FAILED` = profile § Build and § Tests by hand, [`LANES.md`](LANES.md) §3, step 8); the QA runs on what the PR will actually merge. Then push `impl/<slug>` and one `impl-qa` in mode `final`, its prompt the stdout of `lane_prompt.sh <slug> final --qa --areas '<touched areas>' [--retest '<ids>'] [--verify '<ids>'] [--gates yes] [--retro no]` (`--gates yes` on a small task: the four gates of mode `code` over the whole diff; `--verify` = the critical or high ids of phase 4 fixed without retest).

`Agent(subagent_type: "wh:impl-qa", isolation: "worktree", model: <profile § Models; no rule, "opus"; small task with no contract item, "sonnet">, prompt: …)`, without `name`. Small task: add `--retro no` to `lane_prompt.sh` (the prompt carries `Retro: —`; only your retro is written, phase 6.1).

It runs the profile's suite and checks, reviews the integration commits and the seams between lanes, and runs the profile's visual or e2e QA on the touched areas (only when what the user sees changed). In parallel you check what is cheap: the profile's build with no new warning (`profile_run.sh build <intwt>`), the profile's lint, `git status` with no received fixture nor junk.

Findings: the same triage as phase 4, retest included; a bug across many areas becomes a FIX `impl-dev` lane (`LANES.md` §2–3), its header with `Kind: complex · FIX lane`. After the fixes, **one** retest (`Retest: <ids>`); what comes back goes to the report. API quota near its end: retest only the critical and high findings, and visual/e2e QA only on the areas of contract items.

A final QA that ends `PARTIAL` (visual or e2e QA not run, or run in part) is not done: run the scenarios it left out yourself or dispatch it again for them, before the PR. A red listed in `<IMPL>/known-red.md` does not block: it goes to the report's Open items with its line.

**Done when the profile's suite and checks are green at the tip of `impl/<slug>` (known reds apart) and every finding is fixed and retested, or recorded for the report.**

## 6. Close

Read [`CLOSE.md`](CLOSE.md) now, once, and follow its six steps in order: 1 retros, 2 open items and report, 3 closing docs, 4 cleanup, 5 push and PR, 6 answer to the owner. "Phase 6.N" anywhere in this skill's files = step N of that file.

**Done when the PR is open (no PR: the branch is on the remote) and the owner received the link or the merge command.**
