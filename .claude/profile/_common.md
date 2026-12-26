# Common profile

## Clone
— (the current checkout, native Linux/WSL; worktrees under `.claude/worktrees/`) [owner]

## Toolchain
Python: `python3` (CI runs 3.11 and 3.13) [ci: ci.yml]. Shell: `bash`; `shellcheck` at `/usr/bin/shellcheck` (installed 2026-11-09) [owner]. Plugin validation: `claude plugin validate ./plugins/wh --strict` [ci: ci.yml].

## Git
Main branch: `main`. PR remote: `origin` (GitHub `Walter-Dalla/wh-harness`) [git remote]. Merge to `main` goes through PRs [git log].

## Ports
— (no service) [owner]

## Navigation
`.codegraph/` at the root indexes the Python scripts (`plugins/wh/scripts/`, `plugins/wh/skills/*/scripts/`, `tests/`): `codegraph explore "<symbols or question>"`; `codegraph sync .` after editing [~/.claude/CLAUDE.md]. Skills, agents and docs are Markdown: `grep`/`Read` [owner].
Agent and integration worktrees have no `.codegraph/` (gitignored): query the clone's index with `codegraph explore -p <root> "…"` (Python files equal at the base) [retro: enricher, scripts]; a file the branch changed shows its old source there: read it in the worktree [retro: qa-final-retest]
`grep -o` with a bounded context (`.{0,200}`) fails on the long lines of `docs/MANUAL.md` ("exceeds complexity limits"): `grep -n … | cut -c1-400` [retro: docs, orchestrator]

## Docs
`CLAUDE.md` — map and rules (English only; skill = procedure, profile = facts; version bump on skill/hook change) [CLAUDE.md]
`docs/MANUAL.md` — full map, mechanisms, source formats, extending, known limits [CLAUDE.md]
`README.md` — short overview [CLAUDE.md]
`pending/` — owner's open items, one file per item, gitignored (format: `plugins/wh/skills/implementation/PENDING.md`) [owner]
`retro/` — retros saved by `/wh:retro`, one timestamped file each, gitignored [owner]
`docs/test-drives/` — test-drive reports [owner]

## Secrets
— (the repository has no development secret: no service, no `.env`; tests build credential-shaped fixtures by concatenation) [inferred: no `.env`, no service in the tree]

## Limits
No agent touches `~/.claude/` (user config, hooks), files outside the repo and the scratchpad, or the `examples/demo` fixtures beyond what a test needs [owner].
Session transcripts (`~/.claude/projects/**/*.jsonl`) are private, other projects' included: no agent reads them, except `agent_cost.py` on the current session's own; a script that parses transcripts is designed and tested from fabricated lines [retro: orchestrator]
