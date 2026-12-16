---
name: cleanup
description: Cleans up the .md files after a run: deletes executed plans, moves open items to their home, updates docs that cite changed code, removes the run's worktrees. Use at the end of /wh:implementation or for "clean up the docs".
---

# Cleanup of the `.md` files

Project profile (injected; `PROFILE_MISSING` = `Skill(wh:profile, "cleanup")` and then `Read` both files, because the injection below ran before the profile existed):
!`cat .claude/profile/_common.md .claude/profile/cleanup.md 2>/dev/null || echo PROFILE_MISSING`

Input: a `slug` from `/wh:implementation` (scope = `<main>...impl/<slug>` and the plan folder of profile § Consumed), or a list of plan files/folders and a commit range. You work on the run's branch; everything becomes one commit in the format of profile § Commit.

Every **open finding has a home**, and only one: the table in profile § Homes; a to-do or owner decision with no row goes to the pending folder, `<clone root>/pending/`.

## 1. Inventory

With a `slug`, start from `python3 -I "${CLAUDE_PLUGIN_ROOT}/skills/cleanup/scripts/cleanup_inventory.py" <slug> --main <main>` (plus `--pending <dir>` when the pending folder is not `<clone root>/pending/`): `ITEMS` (plan id × commits, or `NO COMMIT`) gives the state of the plan (executed in full, in part, untouched), `OLD PATHS` and `OLD NAMES` the `.md` files to update in § 4, `CITED BY PENDING` the files of `.impl/<slug>/` an open pending file cites (§ 3). What it does not see (it reads identifiers and paths: routes, constants, keys) and a run without a slug keep the manual search below.

- **Consumed:** the `.md` files the run read as instructions (profile § Consumed: plan and lanes, prompts, debts, prompt cited in the request). For each: executed in full, in part, or untouched (by the ids in the commits: `git log <main>..HEAD --format=%s`).
- **Affected:** `git diff <main>...HEAD --name-status` and the symbols, files, routes, constants and keys the diff created, renamed or deleted. Each old name and each deleted path, searched in the repo's `.md` files: `git grep -n -e '<name>' -- '*.md'`.

**Done when every consumed `.md` has a state and every changed name/path has the list of `.md` files that cite it.**

## 2. Save what is open

In each consumed `.md`, what was **not** executed or remained as a finding (skipped item, partial, `HUMAN`, decision for later, "out of scope") goes to its home from profile § Homes, with the evidence in one line, if the home does not have it yet. A home in the pending folder = a new pending file there (format `${CLAUDE_PLUGIN_ROOT}/skills/implementation/PENDING.md`), with the id from `${CLAUDE_PLUGIN_ROOT}/skills/implementation/scripts/intake.sh <root> --next` (`<root>` = the clone root, never a worktree: the folder is gitignored and lives only there, so the file is written by absolute path and is not part of the commit of § 5). A status or open-item line the run resolved (check in the code) leaves.

**Done when every open item of the consumed files is in a home and no home lists something this run already resolved.**

## 3. Delete the executed

- Executed in full: `git rm` (or `rm -r` outside git, like the plan folder once the report exists). In part: only the done items leave; the file keeps the rest.
- A file of `.impl/<slug>/` listed under `CITED BY PENDING` (inventory of § 1) is not deleted before its cited passage is copied into the pending file that cites it.
- An empty folder leaves; an index that pointed at the file (README, `CLAUDE.md`, "on demand") loses the line.
- Pruning of the changelog and of the task reports by the rule of profile § Pruning.
- Always stays: the list of profile § Permanent.

**Done when no fully executed `.md` exists and no done item remains in a partial `.md`.**

## 4. Update what changed

For each affected `.md` from step 1: old name replaced by the new, the deleted one removed, the rule the diff changed adjusted by checking the code (`_common § Navigation`), never from the report. Feature map through the skill of profile § Homes. A code comment that cites a deleted `.md`: point at the commit (`git show <hash>:<file>`).

**Done when `git grep` of each old name and each deleted path finds nothing outside the changelog, the report and the history.**

## 5. Commit

`git add -A` of the touched `.md` files; commit in the format of profile § Commit, with the list of deleted files and of moved findings (home → item) in the body.

## 6. Worktrees

With `slug`, before removing anything: `python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/secrets_guard.py --range <main>..impl/<slug>`; `SECRETS FOUND` = stop and report, the worktrees stay.

With `slug`: `${CLAUDE_PLUGIN_ROOT}/skills/implementation/scripts/cleanup_worktrees.sh <root> <slug> --main <main>` (first with `--dry-run`, to list; then for real). It removes only the worktrees **of the run**: branch `impl/<slug>-*`, and `worktree-agent-*` whose HEAD is a commit of `<main>..impl/<slug>` (that branch goes with it, `git branch -D`); an uncommitted change becomes a commit `wip: <branch>` on the worktree's branch first (detached HEAD: branch `wt/<folder>`); locked worktrees are unlocked; `git worktree prune` at the end. Another worktree goes too when it is clean, unlocked, on a branch outside `impl/*`, `worktree-agent-*` and `quick/*`, and merged into `<main>` off its first-parent line: `REMOVED: <wt> (<branch>) · clean, merged into <main>`, its branch kept (the dry run shows them as `WOULD REMOVE` before anything goes). Every other worktree (owner, another session) is printed as `KEPT` with what it holds (local changes, commits in neither `<main>` nor a remote, pushed but not merged, or gitignored files the removal would delete) and goes in the answer. `--integration` also removes the `impl/<slug>` worktree: only when the branch is already pushed. The `impl/…` branches stay.

Without `slug`: by hand, the worktrees whose branch is already merged into `HEAD` (`git branch --merged HEAD`), each with the same steps: `git -C <wt> status --porcelain` with output = `git -C <wt> add -A` and a commit in the format of profile § Commit; `git worktree remove <wt>` (`--force` only for a change already saved in `<main>` or `origin/<branch>`); `git worktree prune`.

**Done when no worktree of the run remains in `git worktree list`, and every change of the removed ones is in a commit, in `<main>` or in `origin/<branch>`.**

Answer (≤ 8 lines): deleted, partial, moved findings, updated `.md` files, removed worktrees (branch and new commit, if any).
