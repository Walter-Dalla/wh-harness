# wh-harness

`wh` plugin for Claude Code: generic procedures (skills, agents, hooks) that read each project's facts from `.claude/profile/`.

- Full map and mechanisms: `docs/MANUAL.md`. Short overview: `README.md`.
- Skills: `plugins/wh/skills/<skill>/SKILL.md` (+ `PROFILE.md`, the profile template). Agents: `plugins/wh/agents/`. Hooks: `plugins/wh/hooks/hooks.json` → `plugins/wh/scripts/prompt_graph.py` (`UserPromptSubmit`), `plugins/wh/scripts/secrets_guard.py` (`PreToolUse`) and `plugins/wh/scripts/codegraph_guard.py` (`PreToolUse`).
- Everything is written in English: skills, templates, agents, scripts, docs. A project's profile follows the `##` headings of the template.
- Rule: the skill has the procedure, the profile has the facts. No skill or agent cites a project command; it cites `profile § Section`.
- Tests: `python3 -m unittest discover -s tests` (hook against `examples/demo`, `scope.sh`, `preflight.sh`, `check.py`, section references). Shell scripts go through `bash -n` and `shellcheck -S warning` in CI.
- Changed a skill or a hook: bump `version` in `plugins/wh/.claude-plugin/plugin.json` and adjust the `MANUAL`.
- Local folders, both gitignored and never committed: `pending/` (the owner's open items, one file each) and `retro/` (retros saved by `/wh:retro`).
- Flow page: `site/flow.html` (one self-contained file, no build), published by `.github/workflows/pages.yml` at `https://walter-dalla.github.io/wh-harness/flow.html` (also at `/pt/` and `/en/`, copies made by the workflow) and embedded by the portfolio. Every text of the page is a `{pt, en}` pair: write both. A change to a skill, agent or script the page describes updates the page in the same PR; `tests/test_site_refs.py` checks the paths it cites.
