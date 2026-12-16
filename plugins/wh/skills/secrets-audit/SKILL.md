---
name: secrets-audit
description: Audits a repository for secrets in its files and history: scans, reports by severity without the values, prepares a history rewrite in a mirror clone and stops. Use for "audit the secrets", "is there a password in the history", or when check.py prints MISSING secrets.
argument-hint: [path of another repository; nothing = the current one]
disable-model-invocation: true
---

# Secrets audit

Common profile (injected; `PROFILE_MISSING` = the audit still runs, without § Secrets: say so in the report):
!`cat .claude/profile/_common.md 2>/dev/null || echo PROFILE_MISSING`

Argument: $ARGUMENTS

You find and report; you never print, copy, mask or commit a secret's value, in any output, file or command line (`_common § Secrets`). The fix of the history is prepared, never applied: rotating a credential and pushing a rewritten history are the owner's.

## 1. Scope

The current repository; another one only when the owner passes its path as the argument (`<dir>` below; with no argument, the repository root). Never a sweep of the home directory or of several repositories at once. `_common § Limits` of the current repository still holds, whatever `<dir>` is. **Criterion: one `<dir>`, named in the answer.**

## 2. Scan

1. **History**, per branch the owner names (default: every local branch, `git -C <dir> branch --format='%(refname:short)'`), one call each: `python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/secrets_guard.py --range <root commit>..<branch> --repo <dir>` (`HEAD` for the current branch; the root commits are `git -C <dir> rev-list --max-parents=0 <branch>`, which may print several: one call per root commit). It prints `SECRETS CLEAN: <range>` (exit 0), one `SECRETS FOUND: <RuleID> · <File>:<StartLine>` per finding (exit 1), `SECRETS SKIPPED: gitleaks absent` (exit 0) or `SECRETS_GUARD FAILED: <reason>` (exit 2: stop and report the reason). Each root commit itself is outside the range: the next bullet's second command covers it, once per root commit.
2. **Working tree**, for what gitleaks misses, the three patterns of the guard, read wide (any case, `=` or `:`, so `DB_PASSWORD=`, `passwd` and `password: "x"` are hits to judge): a password assignment, `user:password@host`, private key headers. `git -C <dir> grep -niIE -e '(password|passwd|pwd)[^[:alnum:][:space:]=:]?[[:space:]]*[=:][[:space:]]*[^[:space:];]+' -e '://[^/[:space:]:@]*:[^/[:space:]@]+@' -e '-----BEGIN [A-Z ]*PRIVATE KEY-----' | cut -d: -f1,2`: only `file:line` reaches the output, never the matched text. Each root commit: the same patterns with the commit after them, `git -C <dir> grep -niIE -e '(password|passwd|pwd)[^[:alnum:][:space:]=:]?[[:space:]]*[=:][[:space:]]*[^[:space:];]+' -e '://[^/[:space:]:@]*:[^/[:space:]@]+@' -e '-----BEGIN [A-Z ]*PRIVATE KEY-----' <root commit> | cut -d: -f1-3` (with a commit, git grep prints `rev:file:line:text`: fields 1 to 3 keep `rev:file:line`, never the text). To judge a hit, read the line yourself and describe it in words ("a non-empty value", "the placeholder `changeme`"), never quote it; a hit in a `.env` file the guard does not let you `Read` is reported as low, to confirm, with its file and line.
3. `SECRETS SKIPPED` = say in the report that gitleaks is missing (how to install it is the owner's) and go on with the patterns only.

**Criterion: every named branch has a guard line or a `SKIPPED`, and the working tree has a pattern pass.**

## 3. Report

To the path the owner gives, or in the answer. One line per finding, highest severity first: severity · rule (the guard's `RuleID`, or the pattern name) · file and line, or commit · where `_common § Secrets` says that secret should live (or "§ Secrets has no line for it").

| Severity | When |
|---|---|
| critical | a live-looking credential in the current tree |
| high | in the history of a branch that is on the remote (`git -C <dir> branch -r --contains <commit>` lists one) |
| medium | in local history only |
| low | a placeholder-like hit to confirm (`changeme`, `example`, an empty value) |

The commit of a history finding: `git -C <dir> log --oneline <range> -- <file>`. Never the value, not even masked in part. **Criterion: every guard and pattern hit is a line of the report, or the report says none.**

## 4. Prepare, never push

Only for history findings (critical in the current tree alone: the report and the commands of the last bullet are enough).

1. A mirror clone of the remote, in the scratchpad: `git clone --mirror <url> <scratchpad>/<name>.git`, `<url>` from `git -C <dir> remote get-url <remote>` (never a mirror of `<dir>`: it would hold the local-only branches, the remote-tracking refs and the stash). Before the rewrite, the list of refs: `git -C <scratchpad>/<name>.git for-each-ref --format='%(objectname) %(refname)' | sort > <scratchpad>/before`. A finding that is in local history only (severity medium) is not in that mirror: the report says so and the owner drops the local branch or re-clones.
2. The rewrite there, with `git filter-repo` when installed (`git filter-repo --version`): a file that is the secret (`.env`, a key file) leaves every commit with `git filter-repo --invert-paths --path <file>`; a value inside a tracked file needs `git filter-repo --replace-text <rules file>`, and that rules file holds the value: the owner writes it, you give its path and format only. Print each exact command you ran or that the owner must run. No `git filter-repo`: print the commands and stop here.
3. A second scan of the mirror: the step 2 guard call per branch with `--repo <scratchpad>/<name>.git`.
4. Stop. The answer lists, as commands for the owner: rotate each credential found (where: the service it belongs to; never the value); the same `for-each-ref` list, sorted the same way (`| sort`), into `<scratchpad>/after`; then, from the mirror, one `git push --force <url> <ref>:<ref>` per ref the rewrite changed (`comm -13 <scratchpad>/before <scratchpad>/after | cut -d' ' -f2`), by URL and never with `--mirror`; then every other clone re-clones.

**Criterion: the mirror's second scan is clean (or each line left says why), nothing pushed, and the owner's commands are in the answer.**
