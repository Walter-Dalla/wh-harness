# model-invocation · 2026-12-22 · impl/model-invocation · PR on GitHub
Lanes:
- small task, inline by the orchestrator: 2 of 2 items (4ecfb5f, 0c6ecd9)

## Errors
orchestrator: OPEN_PR 25 impl/pending-021-097: owner chose base main, version 0.17.1; owner scope: all five hidden skills become callable by the model
No red test, check or lint after the edits; no merge conflict in this run. Expected when PR #25 (0.17.0) merges first: the version line (resolve to 0.17.1) and possibly two lines of `docs/MANUAL.md` (§4.2 and the known limits).

## Open items
- QA-final-01 to 04 and the `impl_env.sh` slug check → P-109
- Not verified: a live session calling a released skill from a request in words (needs the plugin update and a new session)

## Consultations
— (no consultation)

## QA
| Id | Type | Severity | Where | Evidence | Fix |
|---|---|---|---|---|---|
| QA-final-01 | product judgment | medium | plugins/wh/skills/quick/SKILL.md:3 · "fix this typo" asked in words, in any repo where the plugin is on | the new trigger "asks in words for one change of that size" makes the session call quick, which commits, pushes and opens a PR (SKILL.md:41-43) without being asked to commit; without a profile it goes on with defaults (SKILL.md:11). Plan decision by the orchestrator, from the owner's "tudo pode" | owner chooses: keep, or narrow to "names the quick route or accepts the offer" (or only in a repo with .claude/profile/) |
| QA-final-02 | risk | low | plugins/wh/skills/pending/SKILL.md:15,21 · owner says "note these as pending: A, B" and the session calls the skill with no args | body was written for the typed command: "Empty First items: answer only that capture is on"; the items of the triggering message could be left unrecorded. Not demonstrated (no model session run) | one line in the body: with no arguments, the items in the message that led to this call are the first items |
| QA-final-03 | risk | low | plugins/wh/skills/secrets-audit/SKILL.md:3 and ENVIRONMENT.md:3 | the subagent rule lists secrets-audit, but its description has no "in the main session" (tests/test_refs.py:130 leaves it out). impl-enrich and impl-structure are told to read ENVIRONMENT.md § Tools only, and impl-qa mode code § Tools and § States: line 3 (intro) is outside them, so for secrets-audit they may see no guard at all | append "Use in the main session" to the description and add it to main_session in the test |
| QA-final-04 | risk | low | plugins/wh/skills/secrets-audit/SKILL.md:3 × plugins/wh/skills/adopt/SKILL.md:17 | "Use ... when check.py prints MISSING secrets" is now a live model trigger during /wh:adopt, which says that line is the owner's: "report it, create nothing". The audit never pushes | drop that clause, or make it "when the owner asks after check.py prints MISSING secrets" |
All four recorded, none fixed: one is the owner's decision and three are undemonstrated risks (→ P-109). Suite 280 OK, shellcheck, `claude plugin validate --strict` and the personal-path grep green at 0c6ecd9.

## Problems found
`impl_env.sh --help` creates an environment named `--help` (→ P-109; the one this run created was removed).

## Cost
Measured before the close ended.

| Agent | Model | Requests | Input | Cache write | Cache read | Output | Share |
|---|---|---|---|---|---|---|---|
| orchestrator (main session) | claude-opus-5-6 | 21 | 48 | 120209 | 1649584 | 14435 | 47% |
| wh:impl-enrich · Analyze skill invocation change | claude-fable-5-2 | 14 | 30 | 66718 | 700701 | 21127 | 30% |
| wh:impl-qa · Final QA model-invocation | claude-sonnet-5-6 | 11 | 22 | 94893 | 561232 | 12112 | 23% |
| Total | | 46 | 100 | 281820 | 2911517 | 47674 | 100% |

| Orchestrator phase | Requests | Input | Cache write | Cache read | Output | Share |
|---|---|---|---|---|---|---|
| before the run | 3 | 6 | 37051 | 57643 | 1091 | 8% |
| 1 Environment | 4 | 10 | 40733 | 225508 | 3815 | 12% |
| 2 Enrich | 10 | 22 | 33580 | 910701 | 6526 | 19% |
| 5 Final QA | 2 | 4 | 2625 | 225530 | 922 | 3% |
| 6 Close | 2 | 6 | 6220 | 230202 | 2081 | 4% |

## Consolidated retro
| # | Severity | Category | Evidence (lanes) | Proposal | Who applies |
|---|---|---|---|---|---|
| 1 | medium | Automatic check | orchestrator: `impl_env.sh --help` took `--help` as the slug and created branch `impl/--help`, a worktree and `.impl/--help/`; removed by hand | `impl_env.sh`: the kebab-case check accepts a leading hyphen; a slug that starts with one fails with `ENV FAILED` before anything is created | repo |
| 2 | low | Tool economy | orchestrator: a one-line frontmatter fix across several files passes the quick limit of 3 files, so it paid an enricher and a final QA (about 77k and 95k subagent tokens) | same subject as pending P-054 (small task): consider it there | owner |
