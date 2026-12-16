# wh

A generic implementation harness for Claude Code. The plugin holds the procedures (skills, subagents, three hooks); each project holds only its facts (commands, ports, docs, limits, glossary) in `.claude/profile/`. A skill never names a project command: it cites a section of the project's profile.

## Install

```
claude plugin marketplace add Walter-Dalla/wh-harness
claude plugin install wh@wh-harness
```

Then run `/wh:adopt` at the root of a repository: it diagnoses what is missing and writes the profiles.

## Skills

| Command | What it does |
|---|---|
| `/wh:adopt` | onboards a repository: map, profiles, glossary, feature map, `context.json`, `settings.json`, project `Explore` and `Plan` agents |
| `/wh:profile` | writes or completes `.claude/profile/_common.md` and one profile per skill |
| `/wh:implementation` | a task from request to pull request: analysis and plan by an enricher subagent, parallel lanes in worktrees, code QA, final QA, retros, report |
| `/wh:pending` | capture mode: every message from the call on becomes a pending file in `pending/` (one per item, with locations); nothing is fixed, planned or committed |
| `/wh:plan` | consolidates pending files into an implementation plan (the planning half of `/wh:implementation`) and stops; `/wh:implementation` finds the plan and starts at the execution phase |
| `/wh:quick` | the light route: a label, a text or a one-line fix as one edit, one check, one commit and the PR, with no subagent; larger changes are sent to `/wh:implementation` |
| `/wh:cleanup` | post-run cleanup of executed plans, open items, stale docs and worktrees |
| `/wh:retro` | retrospective of a session: candidates to improve the agent's environment |
| `/wh:secrets-audit` | audits the history and the tree of a repository for secrets, reports by severity without values and prepares the rewrite; only the owner force-pushes |
| `/wh:start-app`, `/wh:qa-visual`, `/wh:feature-docs`, `/wh:deploy` | the rest of the lifecycle, each driven by its own profile |

Subagents: `wh:impl-structure`, `wh:impl-enrich`, `wh:impl-dev`, `wh:impl-qa`, spawned by `/wh:implementation`. `/wh:adopt agents` also copies project versions of Claude Code's `Explore` and `Plan` agents into `.claude/agents/`, so they follow the repo's navigation rules (CodeGraph, glossary, feature map, certainty marks).

## Hooks

`prompt-graph` (`UserPromptSubmit`): matches the prompt against the project's glossary, feature map and CodeGraph index and adds pointers to the context. Deterministic, no LLM, no network. It runs only in a project that has `.claude/profile/context.json`, and `WH_PROMPT_GRAPH=0` turns it off for a session. Requires `python3`.

The secrets guard (`PreToolUse` on `Bash`, `Write`, `Edit` and `Read`): this hook can deny a tool call. It scans a `git commit` or `git push` with gitleaks when gitleaks is installed (absent: one warning line, the call passes), refuses `--no-verify`, refuses a literal credential written to a file git would track, and refuses the read of a `.env` file. It denies only on a finding, never on its own error. It runs only in a project that has `.claude/profile/`; `WH_SECRETS_GUARD=0` turns it off for a session and `WH_ENV_READ=1` allows the `.env` read.

The CodeGraph guard (`codegraph_guard.py`, `PreToolUse` on `Read`, `Grep` and `Bash`): this hook can deny a tool call. It refuses a read of a file the CodeGraph index lists until the agent has queried the index (the `codegraph_explore` tool or `codegraph explore`); reads then pass for ten minutes (`WH_CODEGRAPH_WINDOW=<seconds>` changes it). It never denies on its own error. It runs only in a project that has `.claude/profile/` and a `.codegraph/` index; `WH_CODEGRAPH_GUARD=0` turns it off for a session.

## Requirements

`git`, `bash` and `python3`. Optional, used when installed: `gh` (pull requests), `rtk` (condensed shell output), `codegraph` (code navigation).

Skills, templates, agents and docs are written in English (since 0.7.0). Full manual and source: https://github.com/Walter-Dalla/wh-harness
