# check-fixes · three false verdicts of the adoption diagnosis (P-087, P-088, P-089) · 2026-12-15 · impl/check-fixes · PR on GitHub
Three false verdicts of `/wh:adopt`'s diagnosis, seen in a real adoption: a "Done when" command git always refuses (P-087), words of a command reported as absent paths by `links` (P-088), and an ignore check that read the root `.gitignore` as text instead of asking git (P-089). Base of the run: `chore/actions-bumps` (the owner's choice; the clone was on it), so the pull request carries that branch's commit too.
Lanes: none (small task, inline). Items: check-fixes-1 (`80a4558`), check-fixes-2 (`fe49ef0`), check-fixes-3 (`cc71bda`), check-fixes-4 (`35485ab`), check-fixes-5 (`7ad3f01`), QA-final-03 (`f598191`). Version 0.15.0 to 0.15.1.

## Errors
None remaining: suite 279 tests OK (276 at the base, 3 new), typecheck exit 0, `claude plugin validate --strict` passed, no merge.
- During item 5, `tests.test_refs` went red: the sentence the plan fixed for `plugins/wh/skills/adopt/SKILL.md` put the file at 10028 bytes (cap 10000). The sentence was shortened (9987 bytes); see QA-final-01.
- The secrets scan did not run: `gitleaks` is absent on this machine.

## Open items
- No item skipped, no decision taken without the owner (Q1, Q2, Q3 answered on 2026-12-15: no marker for an external path; key files ignored only from outside stay `WARN`; required entries ignored only from outside keep their state, source in the detail).
- QA-final-02 and QA-final-04, low risks recorded and not fixed, and the two `WARN links` of this repository's own diagnosis → P-097.
- Contract: the detail texts of the `.gitignore` lines of `check.py` gained the suffix `ignored only by <source> (outside the repository: holds in this clone only)`; today's texts stay byte for byte. Consumers (`plugins/wh/skills/adopt/SKILL.md` § 5, `docs/MANUAL.md` step 5) changed in the same run.

## Consultations
— (no consultation)

## QA
| Id | Type | Severity | Where | Evidence | Fix |
|---|---|---|---|---|---|
| QA-final-01 | standard | low | plugins/wh/skills/adopt/SKILL.md:51 | PLAN/ANALYSIS § 7 fix T3 whole: "add it to `.gitignore` all the same (the global ignore and `.git/info/exclude` do not travel with the repository)"; the diff has "add it to `.gitignore` (such a rule does not travel with the repository)". The acceptance grep (prefix only) passes; no agent_chat or board note records the change. Meaning kept, the two named sources lost. | Restore the T3 sentence as fixed, or record the shorter wording as a decision. |
| QA-final-02 | risk | low | plugins/wh/skills/adopt/scripts/check.py:370 (Check.links) | New skip `re.search(r'[\'"()^]', tok)` after the strip also drops a real path holding a parenthesis in the middle, e.g. a Next.js route group `app/(auth)/login/page.tsx`: before it was tested and an absent one reported, now silent. Not demonstrated in a repo; follows from the code. | Skip only when a quote/caret remains or the parentheses are unbalanced; or accept and note it under known limits. |
| QA-final-03 | risk | low | check.py:206-217 (Check.ignore_git) | Reproduced (scratchpad fixture, `.claude` a symlink to a folder outside the repo): `git check-ignore --no-index ... --stdin` exits 128 "pathspec '.claude/settings.local.json' is beyond a symbolic link", so the whole table falls back to the text reading silently (nested/covering rules no longer count). MANUAL:241 says the text reading happens only "outside a git repository". | On exit 128 inside a repository, retry without the offending probe (or mark that probe `no`); or widen the MANUAL clause to "when git cannot answer". |
| QA-final-04 | risk | low | check.py:222 (repo/outside rule) | Reproduced: `core.excludesFile = conf/.gitignore` (relative, basename `.gitignore`) holding `/retro/` gives `OK /retro/`: the rule "relative source + basename .gitignore = repo" classes a per-clone config rule as the repository's. Contrived config; the `/retro/` line does not travel. | Accept (contrived) or compare the source against `git ls-files`/the nested `.gitignore` paths of the repo. |

Outcome: QA-final-01 recorded as a decision (the shorter wording stays: the file cap of `tests/test_refs.py` does not fit the fixed sentence; the manual names the two sources). QA-final-03 fixed in the manual (`f598191`: the text reading happens where git cannot answer, a probed path behind a symbolic link included); checked by `tests.test_refs` and `tests.test_site_refs`, no retest (low, doc only). QA-final-02 and QA-final-04 recorded (→ P-097). Deeper review, if the owner wants it: the command is in the final answer.

## Problems found
- `python3 -I plugins/wh/skills/adopt/scripts/check.py --root .` in this repository prints `WARN links` for `Walter-Dalla/wh-harness` (an `owner/repo` name in `.claude/profile/_common.md`) and `cleanup.md` (`.claude/profile/implementation.md`): false positives of another kind than command punctuation (→ P-097).
- The pending file of P-087 proposed `git check-ignore -q retro && git check-ignore -q pending`: it exits 1 while the folders do not exist (directory-only patterns); the enricher measured it and the run used the form with trailing slashes.

## Cost
| Agent | Model | Requests | Input | Cache write | Cache read | Output | Share |
|---|---|---|---|---|---|---|---|
| orchestrator (main session) | claude-fable-5-2 | 44 | 102 | 135653 | 4347628 | 37656 | 55% |
| wh:impl-enrich · Enrich check-fixes plan | claude-fable-5-2 | 17 | 36 | 109082 | 1177490 | 38967 | 33% |
| wh:impl-qa · Final QA check-fixes | claude-opus-5-5 | 16 | 32 | 58850 | 628062 | 11363 | 12% |
| Total | | 77 | 170 | 303585 | 6153180 | 87986 | 100% |

| Orchestrator phase | Requests | Input | Cache write | Cache read | Output | Share |
|---|---|---|---|---|---|---|
| before the run | 10 | 22 | 56439 | 548869 | 14655 | 15% |
| 1 Environment | 6 | 16 | 14500 | 495859 | 1370 | 5% |
| 2 Enrich | 11 | 28 | 25660 | 1055349 | 3704 | 11% |
| 3 Execute | 11 | 22 | 20540 | 1392445 | 11572 | 15% |
| 5 Final QA | 2 | 4 | 6822 | 272153 | 842 | 3% |
| 6 Close | 4 | 10 | 11692 | 582953 | 5513 | 7% |

Heaviest agent: the orchestrator (main session); heaviest phase: 3 Execute.

## Consolidated retro
| # | Severity | Category | Evidence (lanes) | Proposal | Who applies |
|---|---|---|---|---|---|
| 1 | medium | Automatic check | orchestrator: The plan fixed a sentence (T3) for `adopt/SKILL.md` that put the file at 10028 bytes; `tests.test_refs` (cap 10000) went red only at item 5, and the sentence was shortened by hand, away from the fixed text (QA-final-01). | `plugins/wh/agents/impl-enrich.md`: a text dictated for a `SKILL.md` or agent file is measured against the cap of `tests/test_refs.py` before the plan closes (file size in bytes beside the file in the plan row). | repo |
| 2 | medium | Steering doc | orchestrator: The skill's profile injection ran from the `pending/` folder (the shell's directory after a `cd`) and printed `PROFILE_MISSING` although the profile exists; the orchestrator had to `ls` to find out. | `plugins/wh/skills/implementation/SKILL.md` injection: resolve the root first (`git rev-parse --show-toplevel`) and `cat` from there. | repo |
| 3 | low | Steering doc | orchestrator: The orchestrator typed its own slug (`check-fixes`) in `impl_env.sh` although `intake.sh` had printed `SLUG=pending-087-089`; nothing refused it. | `impl_env.sh`: on a file intake, warn when the slug differs from the one `intake.sh` printed (or `SKILL.md` phase 1 says a chosen short slug is allowed). | repo |
| 4 | low | Code standard | orchestrator: An edit anchored on a line in the middle of a test split `test_gitignore_requires_env_and_warns_on_key_files` in two; the area suite caught it at once (`NameError`). | None in the repo: the suite is the check. Kept as evidence that inserting a test goes after the last line of the neighbor, read first. | repo |
| 5 | low | Automatic check | orchestrator: The secrets scan of the QA and of the diagnosis was skipped: `gitleaks` is not installed on this machine. | Install `gitleaks` (P-071 already tracks the real run). | owner, outside the repo |
