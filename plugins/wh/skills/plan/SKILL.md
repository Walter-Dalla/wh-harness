---
name: plan
description: Consolidates pending files into an implementation plan: the planning half of /wh:implementation (environment, enricher analysis, the owner's questions, PLAN.md), stopping before any code. /wh:implementation then starts from that plan, at the execution phase. Use in the main session when the owner asks to plan or consolidate pending files, or a request, without implementing it yet ("plan P-092 and P-093", "consolidate the pending files").
argument-hint: [P-NNN … | nothing = every open pending file | a request in words]
---

# Plan (consolidate pending files)

Project profile (injected; `PROFILE_MISSING` = phase 1 of the implementation skill writes it):
!`cat .claude/profile/_common.md .claude/profile/implementation.md 2>/dev/null || echo PROFILE_MISSING`

Arguments: $ARGUMENTS

A capture session (`/wh:pending`) ends here. You are the **orchestrator** of the planning half of a `/wh:implementation` task: you take the pending files to a checked plan and stop. No code edit, no lane, no QA, no PR, nothing pushed.

`Read` `${CLAUDE_PLUGIN_ROOT}/skills/implementation/SKILL.md` once and run its **phase 1** and **phase 2** as written, each to its "Done when"; phase 1 sends you to `INTAKE.md` in the same folder (`${CLAUDE_PLUGIN_ROOT}/skills/implementation/INTAKE.md`), read the same way. In that file the variable `CLAUDE_PLUGIN_ROOT` appears unresolved (the plugin root is `${CLAUDE_PLUGIN_ROOT}`), the profile injection at its top did not run (the profile is the one above), and "the arguments of `/wh:implementation`" are the `Arguments` of this call. Session id: `${CLAUDE_SESSION_ID}`. Scripts: `${CLAUDE_PLUGIN_ROOT}/skills/implementation/scripts/` (below, by name).

## Differences from `/wh:implementation`

- **No light route.** The offer of `/wh:quick` is skipped: the owner asked for a plan.
- **Intake ignores earlier plans:** `intake.sh <root> --no-plan <the arguments>` (`--no-plan` right after `--dir <folder>`, when the owner named a folder). No argument = every open pending file, whatever plan it was in; this call writes a new plan for them.
- **A run already under way:** `AHEAD` above zero in the facts of `impl_env.sh`, with a commit on `impl/<slug>` that is not the profile's (`git -C <INTWT> log --oneline <main>..`) = an implementation of these files already started: stop and tell the owner (`/wh:implementation` resumes it).
- **The old plan of the same slug leaves first:** right after `ENV OK`, `plan_state.sh clear <root> <slug>` (`PLAN CLEARED`): what an earlier consolidation of the same files left in `.impl/<slug>/` never mixes with the new plan.
- **Always pending files:** in raw mode, step 0 of phase 2 is never skipped, a single change included: the structurer writes the pending file, because a later `/wh:implementation` finds the plan through it.

## End (in place of phase 3)

When phase 2 is done:

1. **Mark**, only after the `plan_lint.sh` of phase 2, step 3 exited 0: `plan_state.sh mark <root> <slug> <every path of Pending:>`. Last line `PLAN MARKED`; `PLAN_STATE FAILED` = say the reason and fix it (a missing `PLAN.md` goes back to the enricher). Each `SUPERSEDED=<old slug>` line is an earlier plan that shared a pending file and no longer counts: `cleanup_worktrees.sh <root> <old slug> --main <main> --integration`, then delete `<root>/.impl/<old slug>/`.
2. **Cost:** write `<IMPL>/cost-plan.md`: first line `Session: ${CLAUDE_SESSION_ID}`, then the stdout of `python3 -I ${CLAUDE_PLUGIN_ROOT}/skills/implementation/scripts/agent_cost.py --session ${CLAUDE_SESSION_ID} --cwd <root>` (`AGENT_COST FAILED` = the line "not measured" and the reason). The report of the implementation run carries it.
3. **Answer to the owner** (≤ 12 lines): the size (small or large); the items (`<id> · <item> · <type>`); lanes per wave with the estimate, when large; the decisions, the ones taken without the owner first; the paths of `PLAN.md` and `ANALYSIS.md`; open pending files this plan left out; and the next command, `/wh:implementation` with no argument, which finds this plan and starts at phase 3.

What stays on disk, all local: `<root>/.impl/<slug>/` (analysis, plan, lane files, the marker `consolidated`), the integration worktree and its branch `impl/<slug>`, and the pending files, still `status: open`. The owner may read and edit the plan before running it. The enricher lives as long as this session: `/wh:implementation` called here resumes it by the id you kept.

**Done when `plan_state.sh` printed `PLAN MARKED` and the owner has the summary and the next command.**
