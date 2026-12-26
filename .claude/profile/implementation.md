# Profile of /wh:implementation

## Commands
build: — [owner]
suite: `python3 -m unittest discover -s tests -q` [CLAUDE.md]
typecheck: `shellcheck -S warning plugins/wh/skills/*/scripts/*.sh` [ci: ci.yml]
service: — [owner]
health: — [owner]

## Build
— (no build; Python and shell run as they are) [owner]

## Tests
Area: `python3 -m unittest tests.<module>` (e.g. `tests.test_scripts`, `tests.test_refs`) [CLAUDE.md]
Suite: `python3 -m unittest discover -s tests -q` [CLAUDE.md]
Acceptance of an item = an area test that only goes green with the item done; for a Markdown-only item (skill, agent, doc), `python3 -m unittest tests.test_refs` (section references) plus a `grep` that shows the new text [owner].
A change to a reader of the secrets guard adds its commands, with the expected verdict, to `tests/guard_corpus.json` [owner].

## Checks
`for f in plugins/wh/skills/*/scripts/*.sh; do bash -n "$f"; done` (per item touching a `.sh`) [ci: ci.yml]
`shellcheck -S warning plugins/wh/skills/*/scripts/*.sh` (per item touching a `.sh`, and final QA) [ci: ci.yml]
A variable set by a sourced library is initialized before the call: shellcheck does not follow the source (SC2154) [retro: kind]
`python3 -m json.tool plugins/wh/.claude-plugin/plugin.json > /dev/null` (per item touching a manifest) [ci: ci.yml]
`claude plugin validate ./plugins/wh --strict` (final QA) [ci: ci.yml]
`! grep -rnIE --exclude-dir=__pycache__ '/home/[a-z]+|C:\\Users' plugins examples tests docs site` (per item touching a test or a doc, over the whole tree, and final QA: no personal paths) [ci: ci.yml]

## Disposable service
— [owner]

## Contract
Profile templates (`plugins/wh/skills/*/PROFILE.md`, `plugins/wh/skills/profile/COMMON.md`): a section rename breaks existing profiles and `check.py`. The `KEY=VALUE` fact sheet of `impl_env.sh` and the agent prompt fields (`Stage:`, `Mode:`…) are read by the skill and agents. Producer and consumer change in the same plan; `tests/test_refs.py` checks section references [owner].

## Union files
`docs/MANUAL.md` `plugins/wh/.claude-plugin/plugin.json` `tests/test_scripts.py` [owner]

## Protected files
`CLAUDE.md`, `README.md`, `.claude/profile/*.md`, `docs/reports/*`, `plugins/wh/.claude-plugin/plugin.json` (version) [owner]

## Enricher reading
Always: `CLAUDE.md`, `docs/MANUAL.md`, `plugins/wh/skills/implementation/SKILL.md` [CLAUDE.md]. When the task touches it: the skill's `PROFILE.md`, `LANES.md`, `ENVIRONMENT.md`, `TRIAGE.md`, `REPORT.md`, the agents in `plugins/wh/agents/` [owner].

## Visual or e2e QA
— [owner]

## Closing docs
Changelog: — . Version: `plugins/wh/.claude-plugin/plugin.json` `version` bump + `docs/MANUAL.md` [CLAUDE.md]. Open items: `pending/` (gitignored) [owner]. Feature map: — . Cleanup: — (the repository has no cleanup profile) [owner]

## Report
`docs/reports/<date>-<slug>.md` [owner]

## Models
— [owner]

## Worktree commands
Any Bash argument naming a path with `git` in it (e.g. `.gitignore`) is refused: read it with `Read` [retro: templates]
`board.sh` text with `<`, `>`, `->`, backticks or `|` is refused: describe formats in words [retro: wiring, check]
The suite runs from the worktree root (`profile_run.sh suite <worktree>`, or `cd <worktree>` then the suite); `discover -s <absolute path>` fails "Start directory is not importable" [retro: runners, wiring, inventory, qa-final]
No shell variables in paths (`W=…; sed $W/…`) and no `;`/`for` chains: one simple command per call [retro: wiring, qa-final]
`git reset --hard <hash>` may be refused by the auto-mode classifier, even when HEAD differs (refused in the 2026-11 runs; it passed in its own call in 6 lanes of the 2026-12-11 run): check `git log --oneline -1` first and, when it differs, `git switch --detach <hash>` in the clean worktree; `cleanup_worktrees.sh` keeps a detached worktree, so the orchestrator removes that one with `git worktree remove` [retro: qa-final, orchestrator]
`git init` of a fixture repository outside the worktree and a heredoc that writes a script are refused: a fixture or timing script is saved with `Write` and run with `bash` [retro: qa-final]
`git -C <clone root>` from an agent worktree is refused, even for a read: a fact about the clone comes in the prompt or from the orchestrator [retro: qa-final]
To export a file of another revision, `git show <rev>:<file>` and copy the persisted output: `--output` does not apply to a blob (it writes an empty file) [retro: qa-final]
