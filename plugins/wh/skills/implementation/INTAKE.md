# Intake (phase 1 of /wh:implementation)

The orchestrator reads this file once, in phase 1; the variable `CLAUDE_PLUGIN_ROOT` appears unresolved in it: replace it with the plugin root.

**Pull, then intake:** two commands, in order (the third command of phase 1 is step 3, in `SKILL.md`).

(1) `${CLAUDE_PLUGIN_ROOT}/skills/implementation/scripts/impl_env.sh --pull-only --main <_common § Git main> --remote <_common § Git remote>`: it checks the root, the main branch, a clean `git status` and `git ls-remote`, runs `git pull --ff-only` and creates nothing; last line `PULL OK`.

(2) `${CLAUDE_PLUGIN_ROOT}/skills/implementation/scripts/intake.sh <root> <the arguments of /wh:implementation, verbatim>`: it reads `<root>/pending/` and only that folder (local to the clone, gitignored: pending files are never committed and no worktree has them) and prints `PENDING_DIR`, `INTAKE=file|raw|plan`, `PENDING=<paths>`, `SLUG` and, when an open file has a `blocked:` line, `BLOCKED=<paths>`.

- `INTAKE=file`: the slug is `SLUG` (shorten it if long) and the request is the files; no argument = every open pending file; `INTAKE FAILED: no open pending file` = stop and tell the owner. A `BLOCKED=` line: those files wait for the owner and stay out of the run; name them in the final answer (the owner unblocks one by removing its `blocked:` line, or names it by id). With `INTAKE=plan`, `PENDING=` is the plan's list, whatever its files say.
- A `LARGE=<n>` line (a no-argument intake above 15 files): with an owner present, ask before step 3 whether this run takes all of them or the ids the owner names, showing one line per file (id and title); the ids named = `intake.sh` again with them. No owner: all of them, and the count goes to the report's Open items.
- `INTAKE=plan`: `/wh:plan` already consolidated these files; the slug is `SLUG`, and after step 3 read [`PLANNED.md`](PLANNED.md), which replaces phase 2.
- `INTAKE=raw`: define the slug as below; `PENDING=` (if any) lists the files the raw request named, which the structurer merges into.

**Another folder:** only when the owner's words name a folder as the source of the pending items ("the items in `docs/backlog/`"): `intake.sh <root> --dir <that folder> <the rest of the arguments, without the words that named the folder>`; `PENDING_DIR` is then that folder for the whole run (structurer, enricher, close), and a folder git tracks is the owner's to commit. A sentence that describes a change is never a folder: it goes verbatim, as raw text.

**Free text to a script** (the owner's or an agent's words, here and in `agent_chat.sh`): each argument in single quotes, every `'` in it written as `'\''`, never inside double quotes; for `intake.sh`, one single-quoted argument per word the owner typed (rule: [`ENVIRONMENT.md`](ENVIRONMENT.md) § Scripts).
