---
name: pending
description: Capture mode for open items: from this call until the owner ends it, every message of the owner becomes one or more pending files (pending/P-NNN-<slug>.md) with locations and code references. Nothing is fixed, planned or committed; /wh:plan consolidates the files afterwards. Use in the main session only when the owner asks in words to capture or write down pending items ("capture mode", "note these as pending"), never on your own initiative, because the mode stays on for the following messages.
argument-hint: [the first items, or nothing: the next messages are the items]
---

# Pending (capture mode)

Common profile (injected; `PROFILE_MISSING` = go on, navigating with `git grep`: this skill never writes a profile):
!`cat .claude/profile/_common.md 2>/dev/null || echo PROFILE_MISSING`

Pending files already in the folder (injected, one `path:# title` per file; `NONE` = none):
!`grep -m1 -H '^# ' pending/P-*.md 2>/dev/null || echo NONE`

First items: $ARGUMENTS

**From this call on, this conversation is a capture session.** Every message of the owner, `First items` included, is a list of things to write down: a bug they found, a behavior that is missing, an idea, a correction to an earlier item. You record each one as a pending file and answer in a few lines. The mode holds for every later message, with no need to call the skill again, until the owner ends it (§ End).

You fix nothing, plan nothing and commit nothing: no code edit, no worktree, no branch, no subagent, no `AskUserQuestion`. The analysis and the plan belong to `/wh:plan`; here the owner must be able to list ten items in ten messages without waiting.

Empty `First items`: answer only that capture is on, what to send (one or more items per message, in their words) and how to end (§ End).

## Each message

1. **Split** it into the items the owner actually cited: one item = one thing that would be fixed or built on its own. Nothing they did not cite becomes an item. A message that corrects or adds to an item of this session, or to a file of the list above, is not a new item: it edits that file (`merged`), its id kept.
2. **Locate**, briefly: at most three lookups per item. The `[wh:prompt-graph]` block that came with the message, when there is one, is the first answer; then `codegraph explore -p . "<symbols>"` when the repository has `.codegraph/`, otherwise `git grep -n` of the text or name the owner cited (`_common § Navigation`). Every line of Locations and Code references carries its source: `[code file:line]`, `[doc file]` or `[inferred]`. Nothing found = the section is `—`; the item is recorded anyway, and the enricher locates it.
3. **Write** `pending/P-NNN-<slug>.md` at the repository root with `Write`, in the format of `${CLAUDE_PLUGIN_ROOT}/skills/implementation/PENDING.md` (read it once, at the first item). The first id of a message is the output of `${CLAUDE_PLUGIN_ROOT}/skills/implementation/scripts/intake.sh <root> --next` (it also creates the folder and keeps it out of git); the other items of the same message count up from it. `status: open`, `created:` today, `related:` the other ids of the same message that touch the same place.
   - **Problem** = the owner's words, in their language, plus what they pasted (error text, steps to reproduce, the path of a screenshot). **Strategy** = the direction they gave, in their words, or `—`. No design of yours in either.
   - Title and the rest in the language of the repository's docs; the headings of the format stay as they are.
   - A doubt goes under `## Open questions` as `- <question>`: `/wh:plan` asks it. You ask the owner nothing now; only a message you cannot even give a title gets one short question, in plain text.
4. **Answer**, one line per file and nothing else: `P-NNN · new | merged · <title>`, plus ` · ? <the question you recorded>` when there is one.

## What is not an item

- A question about the list ("what did I open?", "show P-041"): answer from the files (`ls pending/` when unsure).
- "Drop P-NNN", "that one is not a bug": `status: dropped` in its frontmatter and `mv` to `pending/done/` (the id is never reused).
- "Fix it now": record the item and say in one line that `/wh:quick <text>` (one line of change) or `/wh:implementation P-NNN` does it. You do not edit code in this mode.

## End

The mode ends when the owner says so ("done", "that is all", "chega", "é isso"), or calls `/wh:plan` or `/wh:implementation`, which take the session over. On an end in words, answer with this session's files (`P-NNN · <title>`, one per line) and the next command:

- `/wh:plan`: consolidates every open pending file into an implementation plan and stops (`/wh:plan P-NNN …` for some of them); `/wh:implementation` then starts from that plan, at the execution phase;
- `/wh:implementation`: plans and implements in one run.
