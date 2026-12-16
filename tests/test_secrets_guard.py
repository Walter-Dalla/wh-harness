"""Tests for the secrets guard (plugins/wh/scripts/secrets_guard.py): hook mode on Bash, Write, Edit and Read events,
and the --range mode. gitleaks is never the real one: a fake `gitleaks` first on PATH records its arguments, writes the
report it is told to and exits as told. No test holds a real credential: credential-shaped text is built by
concatenation, so no scanner flags this file.

    python3 -m unittest tests.test_secrets_guard
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, 'plugins', 'wh', 'scripts', 'secrets_guard.py')
CORPUS = os.path.join(ROOT, 'tests', 'guard_corpus.json')  # Bash commands with the verdict each must keep

FAKE = '''#!{python}
import json, os, sys
args = sys.argv[1:]
with open(os.environ['FAKE_GL_ARGS'], 'a') as fh:
    fh.write(json.dumps(args) + '\\n')
import time
time.sleep(float(os.environ.get('FAKE_GL_SLEEP', '0')))
report = os.environ.get('FAKE_GL_REPORT')
if report is not None and '--report-path' in args:
    with open(args[args.index('--report-path') + 1], 'w') as fh:
        fh.write(report)
sys.exit(int(os.environ.get('FAKE_GL_EXIT', '0')))
'''

SECRET = 'hunt' + 'er2-' + 'sekr' + 'et'
PW = 'pass' + 'word'


def leak(rule, path, line):
    return {'RuleID': rule, 'File': path, 'StartLine': line, 'Secret': SECRET, 'Match': PW + '=' + SECRET}


class GuardCase(unittest.TestCase):
    """A temporary git repository, a fake gitleaks folder and a PATH with git but no gitleaks."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.repo = os.path.join(self.tmp, 'repo')
        os.makedirs(self.repo)
        subprocess.run(['git', 'init', '-q', '-b', 'main', self.repo], check=True)
        self.git('config', 'user.email', 'guard@example.invalid')
        self.git('config', 'user.name', 'guard')
        self.git('config', 'commit.gpgsign', 'false')
        fake = os.path.join(self.tmp, 'fakebin')
        os.makedirs(fake)
        with open(os.path.join(fake, 'gitleaks'), 'w') as fh:
            fh.write(FAKE.format(python=sys.executable))
        os.chmod(os.path.join(fake, 'gitleaks'), 0o755)
        bare = os.path.join(self.tmp, 'gitonly')
        os.makedirs(bare)
        os.symlink(shutil.which('git'), os.path.join(bare, 'git'))
        os.symlink(sys.executable, os.path.join(bare, 'python3'))  # the hooks.json command calls python3
        self.args_file = os.path.join(self.tmp, 'args.jsonl')
        base = {k: v for k, v in os.environ.items() if not k.startswith(('WH_', 'FAKE_GL_', 'GIT_'))}
        self.env = dict(base, PATH=fake + os.pathsep + bare, FAKE_GL_ARGS=self.args_file)
        self.env_absent = dict(base, PATH=bare)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def git(self, *args):
        return subprocess.run(['git', '-C', self.repo] + list(args), check=True, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, universal_newlines=True).stdout

    def run_guard(self, stdin, env=None, args=(), **extra):
        env = dict(env if env is not None else self.env, **extra)
        return subprocess.run([sys.executable, '-I', SCRIPT] + list(args), input=stdin, env=env, cwd=self.tmp,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)

    def event(self, tool, cwd=None, **tool_input):
        return json.dumps({'tool_name': tool, 'tool_input': tool_input, 'cwd': cwd or self.repo})

    def calls(self):
        if not os.path.exists(self.args_file):
            return []
        with open(self.args_file) as fh:
            return [json.loads(line) for line in fh]

    def reason(self, proc):
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = json.loads(proc.stdout)['hookSpecificOutput']
        self.assertEqual(out['hookEventName'], 'PreToolUse')
        self.assertEqual(out['permissionDecision'], 'deny')
        self.assertNotIn('updatedInput', proc.stdout)
        return out['permissionDecisionReason']

    def assertPass(self, proc):
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, '')


class GuardBashTest(GuardCase):
    def bash(self, command, **extra):
        return self.run_guard(self.event('Bash', command=command), **extra)

    def found(self, *items):
        return {'FAKE_GL_EXIT': '1', 'FAKE_GL_REPORT': json.dumps(list(items))}

    def test_finding_on_commit_denies_with_rule_and_line_never_the_secret(self):
        proc = self.bash('git commit -m x', **self.found(leak('generic-api-key', 'app/config.py', 12)))
        reason = self.reason(proc)
        self.assertIn('generic-api-key', reason)
        self.assertIn('app/config.py:12', reason)
        self.assertIn('1 secret(s)', reason)
        self.assertNotIn(SECRET, proc.stdout + proc.stderr)
        call = self.calls()[0]
        self.assertEqual(call[:3], ['git', '--pre-commit', '--staged'])
        self.assertEqual(call[-1], self.repo)

    def test_more_than_five_findings_are_cut(self):
        items = [leak('rule-%d' % k, 'f.txt', k) for k in range(7)]
        reason = self.reason(self.bash('git commit -m x', **self.found(*items)))
        self.assertIn('7 secret(s)', reason)
        self.assertIn('rule-4', reason)
        self.assertNotIn('rule-5', reason)
        self.assertIn('… 2 more', reason)

    def test_clean_commit_is_silent(self):
        self.assertPass(self.bash('git commit -m x'))
        self.assertEqual(len(self.calls()), 1)

    def test_dash_C_scans_that_folder(self):
        other = os.path.join(self.tmp, 'other')
        self.assertPass(self.bash('git -C %s commit -m x' % other))
        self.assertEqual(self.calls()[0][-1], other)

    def test_push_after_another_command_is_seen(self):
        self.assertPass(self.bash('echo ok && git push origin main'))
        call = self.calls()[0]
        self.assertIn('--log-opts=main --not --remotes=origin', call)
        self.assertNotIn('--staged', call)

    def test_push_to_a_listed_remote(self):
        self.git('remote', 'add', 'up', 'https://example.invalid/r.git')
        self.assertPass(self.bash('git push -u up HEAD:refs/heads/x'))
        self.assertIn('--log-opts=HEAD --not --remotes=up', self.calls()[0])

    def test_push_with_no_refspec_scans_head(self):
        self.assertPass(self.bash('git push'))
        self.assertIn('--log-opts=HEAD --not --remotes=origin', self.calls()[0])

    def test_words_that_are_not_a_command_are_not_scanned(self):
        self.assertPass(self.bash('git commit -m "we push later"'))
        self.assertEqual([c[:2] for c in self.calls()], [['git', '--pre-commit']])
        os.remove(self.args_file)
        self.assertPass(self.bash('echo git commit'))
        self.assertPass(self.bash('echo hi # git commit'))
        self.assertPass(self.bash('git status && git log --oneline -1'))
        self.assertEqual(self.calls(), [])

    def test_no_verify_is_denied(self):
        for command in ('git commit --no-verify -m x', 'git commit -n -m x', 'git commit -anm x',
                        'git push --no-verify origin main'):
            with self.subTest(command=command):
                reason = self.reason(self.bash(command))
                self.assertIn('--no-verify skips the checks', reason)
        self.assertEqual(self.calls(), [])

    def test_hooks_path_override_is_denied(self):
        """QA-guard-04: `-c core.hooksPath=…` skips the repository's hooks like --no-verify."""
        for command in ('git -c core.hooksPath=/dev/null commit -m x', 'git -c CORE.HOOKSPATH= push origin main',
                        'git -ccore.hooksPath=/tmp/none commit -m x', 'git --config-env=core.hooksPath=H commit',
                        'git -C . -c user.name=a -c core.hookspath=x commit -m y'):
            with self.subTest(command=command):
                self.assertIn('core.hooksPath skips the checks', self.reason(self.bash(command)))
        self.assertEqual(self.calls(), [])
        self.assertPass(self.bash('git -c user.name=a commit -m "set core.hooksPath later"'))
        self.assertPass(self.bash('git config core.hooksPath .githooks'))
        self.assertEqual(len(self.calls()), 1)

    def test_dash_n_is_a_dry_run_on_push_and_a_message_on_commit(self):
        self.assertPass(self.bash('git push -n origin main'))
        self.assertPass(self.bash('git commit -m -n'))
        self.assertEqual(len(self.calls()), 2)

    def test_gitleaks_absent_warns_and_passes(self):
        proc = self.run_guard(self.event('Bash', command='git commit -m x'), env=self.env_absent)
        self.assertPass(proc)
        self.assertEqual(proc.stderr.strip(), 'secrets guard: gitleaks is not installed, this commit was not scanned')
        proc = self.run_guard(self.event('Bash', command='git push'), env=self.env_absent)
        self.assertEqual(proc.stderr.strip(), 'secrets guard: gitleaks is not installed, this push was not scanned')

    def test_gitleaks_failing_passes_with_a_warning(self):
        for extra in ({'FAKE_GL_EXIT': '2'}, {'FAKE_GL_EXIT': '1', 'FAKE_GL_REPORT': '{}'},
                      {'FAKE_GL_EXIT': '1', 'FAKE_GL_REPORT': 'not json'}, {'FAKE_GL_EXIT': '1'}):
            with self.subTest(extra=extra):
                proc = self.bash('git commit -m x', **extra)
                self.assertPass(proc)
                self.assertIn('this commit was not scanned', proc.stderr)
        leftovers = [n for n in os.listdir(tempfile.gettempdir()) if n.startswith('wh-gitleaks-')]
        self.assertEqual(leftovers, [])

    def test_unexpected_input_is_silent(self):
        for stdin in ('not json', '[1, 2]', json.dumps({'tool_name': 'Bash'}),
                      json.dumps({'tool_name': 'Bash', 'tool_input': 'git commit'}),
                      json.dumps({'tool_name': 'Bash', 'tool_input': {'command': ['git', 'commit']}}),
                      json.dumps({'tool_name': 'Bash', 'tool_input': {'command': 'git commit'}, 'cwd': 3})):
            with self.subTest(stdin=stdin):
                proc = self.run_guard(stdin)
                self.assertPass(proc)
                self.assertEqual(proc.stderr, '')
        self.assertEqual(self.calls(), [])

    def test_switched_off(self):
        proc = self.bash('git commit --no-verify -m x', WH_SECRETS_GUARD='0')
        self.assertPass(proc)
        self.assertEqual(proc.stderr, '')

    def test_wrapped_commands_are_scanned(self):
        for command in ('GIT_AUTHOR_NAME=x git commit -m y', 'env A=1 git commit -m y', 'bash -c "git commit -m y"',
                        'sh -euo pipefail -c "git commit -m y"', 'eval "git push origin main"',
                        'echo `git commit -m y`', 'x="$(git commit -m y)"', '/usr/bin/git commit -m y'):
            with self.subTest(command=command):
                os.path.exists(self.args_file) and os.remove(self.args_file)
                proc = self.bash(command, **self.found(leak('aws-access-token', 'k.txt', 1)))
                self.assertIn('aws-access-token', self.reason(proc))
                self.assertEqual(len(self.calls()), 1)

    def test_substitution_in_single_quotes_is_text(self):
        """QA-guard-03: the shell runs a substitution unquoted or in double quotes, never in single quotes."""
        quoted = 'docs: `git commit --no-verify` is refused'
        self.assertPass(self.bash("git commit -m '%s'" % quoted))
        self.assertEqual(len(self.calls()), 1)
        self.assertIn('--no-verify', self.reason(self.bash('git commit -m "%s"' % quoted)))
        os.remove(self.args_file)
        for command in ("echo '$(git push)'", "echo 'x `git commit -m y` z'", 'echo hi # `git commit -m y`',
                        "cat > f <<'EOF'\n`git commit --no-verify`\n$(git push)\nEOF"):
            with self.subTest(command=command):
                self.assertPass(self.bash(command))
        self.assertEqual(self.calls(), [])
        for command in ('echo "$(git push origin main)"', 'echo "a `git push` b"', 'x=$(echo "$(git push)")',
                        'cat > f <<EOF\n$(git push)\nEOF'):
            with self.subTest(command=command):
                os.path.exists(self.args_file) and os.remove(self.args_file)
                self.assertPass(self.bash(command))
                self.assertEqual(len(self.calls()), 1)
                self.assertIn('--not', self.calls()[0][-4])

    def test_each_wrapper_is_followed(self):
        """QA-guard-05 and 07: every wrapper, with options that take an argument, still shows the git call."""
        for command in ('env -u HOME A=1 git commit -m y', 'sudo -u deploy git commit -m y', 'sudo -E git push',
                        'timeout 30 git push', 'timeout -k 5 --signal=TERM 30s git push', 'nice git commit -m y',
                        'nice -n 10 git commit -m y', 'nice -5 git push', 'command git commit -m y',
                        'exec -a g git commit -m y', 'nohup git push', 'time -p git push',
                        'sudo -u a timeout 9 nice -n 1 A=b git commit -m y'):
            with self.subTest(command=command):
                os.path.exists(self.args_file) and os.remove(self.args_file)
                self.assertPass(self.bash(command))
                self.assertEqual(len(self.calls()), 1)
                self.assertIn(self.calls()[0][1], ('--pre-commit', '--redact'))
        self.assertIn('--no-verify', self.reason(self.bash('timeout 30 git push --no-verify')))

    def test_unreadable_text_falls_back_to_the_raw_text(self):
        proc = self.bash('git commit -m "it\'s', **self.found(leak('r', 'f', 2)))
        self.assertIn('r · f:2', self.reason(proc))
        self.assertEqual(self.calls()[0][:2], ['git', '--pre-commit'])
        self.assertEqual(self.calls()[0][-1], self.repo)
        os.remove(self.args_file)
        self.assertPass(self.bash('git push "unbalanced'))
        self.assertIn('--log-opts=HEAD --not --remotes', self.calls()[0])
        self.assertIn('--no-verify', self.reason(self.bash('git commit --no-verify -m "x')))
        self.assertIn('core.hooksPath', self.reason(self.bash('git -c core.hooksPath=/x commit -m "x')))

    def test_depth_limit_falls_back_to_the_raw_text(self):
        command = 'eval eval eval eval git commit -m y'
        self.assertPass(self.bash(command))
        self.assertEqual(len(self.calls()), 1)

    def test_hooks_json_calls_the_guard_only_below_a_profile(self):
        with open(os.path.join(ROOT, 'plugins', 'wh', 'hooks', 'hooks.json'), encoding='utf-8') as fh:
            hooks = json.load(fh)['hooks']
        self.assertIn('UserPromptSubmit', hooks)
        (entry,) = [e for e in hooks['PreToolUse'] if e['matcher'] == 'Bash|Write|Edit|Read']
        (hook,) = entry['hooks']
        self.assertEqual(hook['timeout'], 30)
        # PATH has git, python3 and the fake gitleaks only: the walk calls no external command (no dirname).
        env = dict(self.env, CLAUDE_PLUGIN_ROOT=os.path.join(ROOT, 'plugins', 'wh'), **self.found(leak('rule', 'f', 1)))
        stdin = self.event('Bash', command='git commit -m x')
        deep = os.path.join(self.repo, 'src', 'deep')
        os.makedirs(deep)
        bash = shutil.which('bash')
        proc = subprocess.run([bash, '-c', hook['command']], input=stdin, env=env, cwd=deep,
                              stdout=subprocess.PIPE, universal_newlines=True, timeout=20)
        self.assertEqual(proc.stdout, '')
        os.makedirs(os.path.join(self.repo, '.claude', 'profile'))
        proc = subprocess.run([bash, '-c', hook['command']], input=stdin, env=env, cwd=deep,
                              stdout=subprocess.PIPE, universal_newlines=True, timeout=20)
        self.assertIn('rule · f:1', self.reason(proc))

    def test_hooks_json_walks_end_at_once_without_dirname(self):
        with open(os.path.join(ROOT, 'plugins', 'wh', 'hooks', 'hooks.json'), encoding='utf-8') as fh:
            hooks = json.load(fh)['hooks']
        bash = shutil.which('bash')
        empty = os.path.join(self.tmp, 'emptybin')
        os.makedirs(empty)
        deep = os.path.join(self.tmp, 'a', 'b', 'c')
        os.makedirs(deep)
        self.assertLessEqual({'UserPromptSubmit', 'PreToolUse'}, set(hooks))
        for event, command in [(e, h['command']) for e in hooks for entry in hooks[e] for h in entry['hooks']]:
            self.assertNotIn('dirname', command)
            for cwd in (deep, '/'):
                with self.subTest(event=event, command=command, cwd=cwd):
                    proc = subprocess.run([bash, '-c', command], input='{}', cwd=cwd, timeout=5,
                                          env={'PATH': empty, 'CLAUDE_PLUGIN_ROOT': os.path.join(self.tmp, 'none')},
                                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
                    self.assertEqual((proc.returncode, proc.stdout), (0, ''), proc.stderr)

    def test_scans_share_one_deadline(self):
        """QA-guard-06: a slow first scan leaves no time for the second; both warn and the call passes."""
        began = time.monotonic()
        proc = self.bash('git commit -m a && git push origin main', FAKE_GL_SLEEP='5', WH_SECRETS_GUARD_BUDGET='1')
        self.assertLess(time.monotonic() - began, 4)
        self.assertPass(proc)
        lines = proc.stderr.strip().split('\n')
        self.assertEqual(len(lines), 2, proc.stderr)
        self.assertIn('gitleaks timed out', lines[0])
        self.assertIn('this commit was not scanned', lines[0])
        self.assertEqual(lines[1],
                         'secrets guard: no time left in the hook for another scan; this push was not scanned')

    def test_two_commands_one_scan_each(self):
        self.assertPass(self.bash('git add . && git commit -m a && git push origin main'))
        self.assertEqual(len(self.calls()), 2)

    def test_a_heredoc_body_inside_a_substitution_does_not_close_it(self):
        """A `)` in a commit message written through a heredoc does not end the `$( … )` around it."""
        body = 'fix (a) thing :) and `git commit --no-verify`\nEOF\n)"'
        msg = 'git commit -m "$(cat <<\'EOF\'\n' + body
        self.assertPass(self.bash(msg))
        self.assertEqual(len(self.calls()), 1)
        for command in (msg + ' --no-verify', msg + '\ngit push --no-verify', 'git commit -m "$(cat <<EOF\n' + body,
                        'echo "$(echo ")" ; git push --no-verify)"'):
            with self.subTest(command=command):
                self.assertIn('--no-verify', self.reason(self.bash(command)))

    def test_reserved_words_process_substitutions_and_shell_options_are_followed(self):
        for command in ('if true; then git push --no-verify; fi', 'if git commit --no-verify -m x; then :; fi',
                        'while ! git push --no-verify; do sleep 1; done', 'until git push --no-verify; do :; done',
                        'for x in a; do git push --no-verify; done', '{ git push --no-verify; }',
                        '! git push --no-verify',
                        'if x; then :; elif git push --no-verify; then :; else git commit -n -m x; fi',
                        'function f { git push --no-verify; }; f', 'diff <(git push --no-verify) x',
                        'tee >(git push --no-verify)', 'bash --rcfile x -c "git push --no-verify"',
                        'bash --init-file x -c "git push --no-verify"', 'bash -O extglob -c "git push --no-verify"',
                        'bash --norc -c "git push --no-verify"', 'bash -euo pipefail -c "git push --no-verify"'):
            with self.subTest(command=command):
                self.assertIn('--no-verify', self.reason(self.bash(command)))
        self.assertEqual(self.calls(), [])
        self.assertPass(self.bash('if true; then git commit -m x; fi'))
        self.assertEqual(len(self.calls()), 1)

    def test_abbreviations_of_no_verify_are_denied(self):
        for command in ('git commit --no-veri -m x', 'git commit --no-verif -m x', 'git push --no-ver',
                        'git push --no-v', 'git commit --no-veri -m "x'):
            with self.subTest(command=command):
                self.assertIn('--no-verify skips the checks', self.reason(self.bash(command)))
        self.assertEqual(self.calls(), [])
        for command in ('git commit --no-verbose -m x', 'git commit --no-edit -m x', 'git push --no-thin'):
            with self.subTest(command=command):
                self.assertPass(self.bash(command))
        self.assertEqual(len(self.calls()), 3)

    def test_values_attached_to_u_and_S_are_not_dash_n(self):
        for command in ('git commit -uno -m x', 'git commit -S1n2 -m x'):
            with self.subTest(command=command):
                os.path.exists(self.args_file) and os.remove(self.args_file)
                self.assertPass(self.bash(command))
                self.assertEqual(len(self.calls()), 1)
        os.path.exists(self.args_file) and os.remove(self.args_file)
        for command in ('git commit -an', 'git commit -u --no-verify', 'git commit -u -n'):
            with self.subTest(command=command):
                self.assertIn('--no-verify skips the checks', self.reason(self.bash(command)))
        self.assertEqual(self.calls(), [])

    def test_a_shift_or_a_here_string_inside_a_substitution_is_no_heredoc(self):
        for command in ('echo "$(echo $((1<<2)); git commit -n -m x)"',
                        'echo "$(echo $((1<<2)); git commit --no-verify -m x)"',
                        'x="$(echo $((1 << 2)); git commit -n -m y)"', 'echo "$(cat <<< "a"; git commit -n -m x)"',
                        'echo "$(echo "$((1<<2))"; git commit -n -m x)"', 'echo "$(echo $[1<<2]; git commit -n -m x)"'):
            with self.subTest(command=command):
                self.assertIn('--no-verify skips the checks', self.reason(self.bash(command)))
        self.assertEqual(self.calls(), [])

    def test_a_here_string_opens_no_heredoc(self):
        self.assertIn('--no-verify skips the checks',
                      self.reason(self.bash('cat <<< "(" ; echo "$(git commit -n -m x)"')))
        self.assertEqual(self.calls(), [])

    def test_case_pattern_and_comment_inside_a_substitution(self):
        """A `)` that ends a case pattern or sits in a comment does not close the `$( … )` around it."""
        for command in ('echo "$(case a in a) git commit --no-verify -m x;; esac)"',
                        'echo "$(case a in a|b) git commit --no-verify -m x;; esac)"',
                        'echo "$(case a in a) case b in b) git commit --no-verify -m x;; esac;; esac)"',
                        'echo "$(echo hi # a ) b\ngit commit --no-verify -m x)"',
                        'echo "$(echo hi;# a ) b\ngit commit --no-verify -m x)"'):
            with self.subTest(command=command):
                self.assertIn('--no-verify skips the checks', self.reason(self.bash(command)))
        for command in ('echo "$(echo a#b)"', 'echo "$(echo caser) git commit --no-verify -m x"',
                        'echo "$(echo in-case) git commit --no-verify -m x"',
                        'echo "$(echo esac) git commit --no-verify -m x"'):
            with self.subTest(command=command):
                self.assertPass(self.bash(command))
        self.assertEqual(self.calls(), [])

    def test_double_paren_substitution_is_read_again(self):
        """When `$((` is no arithmetic, bash runs it as a command substitution holding a subshell."""
        for command in ('echo "$((cd /tmp) ; git commit --no-verify -m x)"',
                        'echo $((cd /tmp) ; git commit --no-verify -m x)',
                        'echo "$(echo "$((cd /tmp) ; git commit --no-verify -m x)")"'):
            with self.subTest(command=command):
                self.assertIn('--no-verify skips the checks', self.reason(self.bash(command)))
        for command in ('echo "$((1 + 2))"', 'echo "$(( (1 + 2) * 3 ))"', 'echo $((1<<2))',
                        'echo $((1<<2)) && echo "$(echo ok)"'):
            with self.subTest(command=command):
                self.assertPass(self.bash(command))
        self.assertEqual(self.calls(), [])
        self.assertPass(self.bash('echo $((1<<2)) && git commit -m x'))
        self.assertEqual(len(self.calls()), 1)

    def test_corpus_verdicts(self):
        """Every command of tests/guard_corpus.json keeps its verdict: `deny` (the deny output), `scan` (no deny, the
        fake gitleaks ran) or `pass` (no output, no gitleaks run). A change to the Bash reader runs them all."""
        with open(CORPUS, encoding='utf-8') as fh:
            corpus = json.load(fh)
        self.assertGreaterEqual(len(corpus), 15)
        for entry in corpus:
            with self.subTest(entry['why'], command=entry['command']):
                os.path.exists(self.args_file) and os.remove(self.args_file)
                proc = self.bash(entry['command'])
                if entry['verdict'] == 'deny':
                    self.reason(proc)
                elif entry['verdict'] == 'scan':
                    self.assertPass(proc)
                    self.assertNotEqual(self.calls(), [])
                else:
                    self.assertEqual(entry['verdict'], 'pass')
                    self.assertPass(proc)
                    self.assertEqual(self.calls(), [])


class GuardFilesTest(GuardCase):
    def setUp(self):
        super().setUp()
        with open(os.path.join(self.repo, '.gitignore'), 'w') as fh:
            fh.write('.env\nsecret.cfg\n')
        self.outside = os.path.join(self.tmp, 'plain')
        os.makedirs(self.outside)

    def write(self, path, content, tool='Write', **extra):
        field = 'content' if tool == 'Write' else 'new_string'
        return self.run_guard(self.event(tool, file_path=path, **{field: content}), **extra)

    VALUE = 'Zq8' + 'vT3' + 'mK1p'
    CASES = [
        ('password assignment', 'db_' + PW + ' = "' + VALUE + '"'),
        ('password assignment', 'Server=db;User Id=app;' + PW.capitalize() + '=' + VALUE + ';'),
        ('password assignment', '"' + PW + '": "' + VALUE + '",'),
        ('password assignment', 'DB_PWD=' + VALUE),
        ('password assignment', 'export ' + PW.upper() + '=' + VALUE + '  # prod'),
        ('credentials in a URL', 'url = "postgres://app:' + VALUE + '@db.local:5432/x"'),
        ('private key', '-----BEGIN RSA PRIVA' + 'TE KEY-----'),
    ]

    def test_each_pattern_is_denied_in_a_tracked_file_without_its_value(self):
        path = os.path.join(self.repo, 'app', 'settings.txt')
        for name, line in self.CASES:
            with self.subTest(line=line):
                proc = self.write(path, 'first line\n' + line + '\n')
                reason = self.reason(proc)
                self.assertIn('line 2 of the new text', reason)
                self.assertIn('(%s)' % name, reason)
                self.assertNotIn(self.VALUE, proc.stdout + proc.stderr)

    def test_ignored_file_and_outside_a_repository_pass(self):
        for _, line in self.CASES:
            with self.subTest(line=line):
                self.assertPass(self.write(os.path.join(self.repo, 'secret.cfg'), line))
                self.assertPass(self.write(os.path.join(self.repo, '.env'), line))
                self.assertPass(self.write(os.path.join(self.outside, 'notes.txt'), line))

    def test_placeholders_pass(self):
        path = os.path.join(self.repo, 'settings.txt')
        for value in ('', '""', '<your password>', '${DB_PASS}', '$DB_PASS', '%DB_PASS%', '{{ db_pass }}', '****',
                      'xxxx', 'changeme', 'example', PW, 'secret', 'your-db-pass', '"<db pass>"'):
            with self.subTest(value=value):
                self.assertPass(self.write(path, PW + '=' + value))
        self.assertPass(self.write(path, 'url = "postgres://app:${DB_PASS}@db.local/x"'))
        self.assertPass(self.write(path, 'if ' + PW + ' == other:'))

    def test_names_expressions_and_annotations_pass(self):
        """QA-guard-02: a password name with no literal value is ordinary work, in code and in config."""
        env_var = 'os.environ["' + PW.upper() + '"]'
        cases = [
            ('run.sh', 'PWD=/srv/x'), ('run.sh', 'OLDPWD=/a'), ('run.sh', 'cd "$PWD"'), ('conf.yml', 'pwd: /srv'),
            ('app.py', 'def login(user, ' + PW + ': str):'), ('app.py', PW + '=' + env_var),
            ('app.py', PW + '=args.' + PW), ('app.py', PW + ' = os.getenv("DB_PASS")'),
            ('app.py', PW + ' = ' + 'pw_value'),
            ('app.py', 'self.' + PW + ' = ' + PW), ('README.md', 'Server=db;' + PW.capitalize() + '=…;'),
            ('README.md', 'set `' + PW.capitalize() + '=...;` in the connection string'),
            ('app.py', 'url = f"postgres://{user}:{pw}@db.local/x"'), ('settings.txt', PW + '_hash=abc'),
        ]
        for name, line in cases:
            with self.subTest(file=name, line=line):
                self.assertPass(self.write(os.path.join(self.repo, name), line))

    def test_shell_expansions_pass_in_every_file_type(self):
        """QA-guard-08: a value that starts with a dollar sign, bare or double-quoted, is an expansion."""
        key = PW.upper()
        for name in ('deploy.sh', 'app.py', 'settings.txt', 'conf.yml'):
            for value in ('$1', '$@', '"$1"', '${DB_PASS}', '"${DB_PASS:-}"', '$(cat /run/pw)', '"$(pass show db)"'):
                with self.subTest(file=name, value=value):
                    self.assertPass(self.write(os.path.join(self.repo, name), key + '=' + value))
        text = key + '="$1"\n' + key + '="' + self.VALUE + '"\n'
        proc = self.write(os.path.join(self.repo, 'deploy.sh'), text)
        self.assertIn('line 2 of the new text', self.reason(proc))
        self.assertNotIn(self.VALUE, proc.stdout)

    def test_literals_are_still_denied_in_code(self):
        cases = [
            ('app.py', PW + ' = "' + self.VALUE + '"'),
            ('app.py', 'connect(' + PW + "='" + self.VALUE + "')"),
            ('app.py', 'conn = "Server=db;' + PW.capitalize() + '=' + self.VALUE + ';"'),
            ('conf.yml', PW + ': "' + self.VALUE + '"'),
            ('deploy.sh', PW.upper() + '=' + self.VALUE),
            ('app.ini', PW + ' = ' + self.VALUE),
            ('compose.yml', '      - POSTGRES_' + PW.upper() + '=' + self.VALUE),
        ]
        for name, line in cases:
            with self.subTest(file=name, line=line):
                proc = self.write(os.path.join(self.repo, name), line)
                self.assertIn('(password assignment)', self.reason(proc))
                self.assertNotIn(self.VALUE, proc.stdout)

    def test_write_into_a_folder_that_does_not_exist_yet(self):
        """QA-guard-07: check-ignore runs from the nearest existing folder, so a new folder is still checked."""
        line = PW + ' = "' + self.VALUE + '"'
        new = os.path.join(self.repo, 'new', 'deeper', 'cfg.txt')
        self.assertFalse(os.path.exists(os.path.dirname(new)))
        self.assertIn('(password assignment)', self.reason(self.write(new, line)))
        with open(os.path.join(self.repo, '.gitignore'), 'a') as fh:
            fh.write('ignored-dir/\n')
        self.assertPass(self.write(os.path.join(self.repo, 'ignored-dir', 'sub', 'cfg.txt'), line))
        self.assertPass(self.write(os.path.join(self.outside, 'new', 'cfg.txt'), line))
        self.assertFalse(os.path.exists(os.path.join(self.repo, 'new')))

    def test_gitleaks_allow_passes(self):
        line = PW + '=' + self.VALUE + '  # gitleaks:allow'
        self.assertPass(self.write(os.path.join(self.repo, 'settings.txt'), line))

    def test_edit_reads_new_string(self):
        path = os.path.join(self.repo, 'settings.txt')
        reason = self.reason(self.write(path, PW + '=' + self.VALUE, tool='Edit'))
        self.assertIn('password assignment', reason)
        proc = self.run_guard(self.event('Edit', file_path=path, content=PW + '=' + self.VALUE, new_string='ok'))
        self.assertPass(proc)

    def test_read_of_env_files(self):
        for name in ('.env', '.env.local'):
            with self.subTest(name=name):
                reason = self.reason(self.run_guard(self.event('Read', file_path=os.path.join(self.repo, name))))
                self.assertIn('reading %s would put its secrets in the transcript' % name, reason)
                self.assertIn('WH_ENV_READ=1', reason)
                self.assertIn('Read tool', reason)
                self.assertPass(self.run_guard(self.event('Read', file_path=os.path.join(self.repo, name)),
                                               WH_ENV_READ='1'))
        for path in ('.env.example', '.env.sample', '.env.template', '.env.dist', 'src/env.py', 'a.env'):
            with self.subTest(path=path):
                self.assertPass(self.run_guard(self.event('Read', file_path=os.path.join(self.repo, path))))

    def test_a_url_with_an_empty_user_is_denied(self):
        path = os.path.join(self.repo, 'conf.yml')
        proc = self.write(path, 'redis://:' + self.VALUE + '@cache.local:6379')
        self.assertIn('(credentials in a URL)', self.reason(proc))
        self.assertNotIn(self.VALUE, proc.stdout + proc.stderr)
        for line in ('http://host:80/path', 'redis://:${REDIS_PW}@cache.local:6379', 'redis://:<value>@cache.local'):
            with self.subTest(line=line):
                self.assertPass(self.write(path, line))

    def test_dockerfile_lines_and_option_values_are_literals(self):
        key, v = PW.upper(), self.VALUE
        denied = [
            ('Dockerfile', 'ENV DB_' + key + '=' + v), ('Dockerfile', 'ARG ' + key + '=' + v),
            ('Dockerfile', 'env db_' + PW + '=' + v), ('run.sh', 'cmd --' + PW + '=' + v),
            ('run.sh', 'mysql --' + PW + '=' + v + ' -u root db'), ('run.sh', 'cmd --db-' + PW + '=' + v),
            ('run.sh', 'tool -' + PW + '=' + v + ' x'),
        ]
        for name, line in denied:
            with self.subTest(file=name, line=line):
                proc = self.write(os.path.join(self.repo, name), line)
                self.assertIn('(password assignment)', self.reason(proc))
                self.assertNotIn(v, proc.stdout + proc.stderr)
        passing = [
            ('Dockerfile', 'ENV DB_' + key + '=$DB_' + key), ('Dockerfile', 'ARG ' + key + '=changeme'),
            ('Dockerfile', 'ARG ' + key), ('run.sh', 'cmd --' + PW + '=$PW'), ('run.sh', 'cmd --' + PW + '="$PW"'),
            ('run.sh', 'cmd --' + PW + '=<' + PW + '>'), ('app.py', 'cmd = f"--' + PW + '={pw}"'),
        ]
        for name, line in passing:
            with self.subTest(file=name, line=line):
                self.assertPass(self.write(os.path.join(self.repo, name), line))

    def test_a_label_inside_a_string_is_not_an_assignment(self):
        label, v = PW.capitalize() + ': ', self.VALUE
        passing = [
            ('run.sh', 'read -sp "' + label + '" PASS; echo "$PASS"'),
            ('a.py', 'pw = getpass.getpass("' + label + '"); print("x")'),
            ('a.js', 'console.log("' + label + '" + pw + "!")'),
            ('a.js', "console.log('" + label + "' + pw + '!')"),
            ('a.py', 'p.add_argument("--pw", help="' + label + '", default="x")'),
            ('a.py', 'print("' + label + '", end="")'),
            ('a.py', 'print("' + PW + '=" + pw + ".")'),
        ]
        for name, line in passing:
            with self.subTest(file=name, line=line):
                self.assertPass(self.write(os.path.join(self.repo, name), line))
        denied = [
            ('conf.yml', PW + ': "' + v + '"'), ('app.json', '{"' + PW + '": "' + v + '"}'),
            ('app.py', "cfg = {'" + PW + "': '" + v + "'}"), ('app.py', 'q = "set ' + PW + "='" + v + "'\""),
            ('notes.md', "don't set " + PW + ": '" + v + "'"),
            ('app.cfg', 'Server=x;' + PW.capitalize() + '=' + v + ';'),
        ]
        for name, line in denied:
            with self.subTest(file=name, line=line):
                proc = self.write(os.path.join(self.repo, name), line)
                self.assertIn('(password assignment)', self.reason(proc))
                self.assertNotIn(v, proc.stdout + proc.stderr)

    def test_stray_quote_before_a_password_value_is_a_known_limit(self):
        """Known limit of docs/MANUAL.md § 3.6: a stray quote earlier on the line makes the value's first quote read
        as closing that string, as in a `"Password: "` label, so the line is not reported. The characters are a
        well-formed string and a bare word; a rule that reported them would report every such label."""
        path, v = os.path.join(self.repo, 'conf.yml'), self.VALUE
        # The known limit: a stray quote opened after a space, then the name and a value in the same quotes.
        for line in ('desc: say "hi, ' + PW + ': "' + v + '"', "desc: say 'hi, " + PW + ": '" + v + "'"):
            with self.subTest(line=line):
                self.assertPass(self.write(path, line))
        denied = [
            "desc: don't set " + PW + ": '" + v + "'",  # a stray apostrophe inside a word opens no string
            'desc: say "hi", ' + PW + ': "' + v + '"',  # a balanced string before
            PW + ': "' + v + '"',  # the plain line
        ]
        for line in denied:
            with self.subTest(line=line):
                proc = self.write(path, line)
                self.assertIn('(password assignment)', self.reason(proc))
                self.assertNotIn(v, proc.stdout + proc.stderr)


class GuardRangeTest(GuardCase):
    def setUp(self):
        super().setUp()
        for name in ('a', 'b'):
            with open(os.path.join(self.repo, name), 'w') as fh:
                fh.write(name)
            self.git('add', name)
            self.git('commit', '-q', '-m', name)
        self.span = 'HEAD~1..HEAD'

    def scan(self, *args, env=None, **extra):
        return self.run_guard('', env=env, args=('--range',) + args, **extra)

    def test_clean(self):
        proc = self.scan(self.span, '--repo', self.repo)
        self.assertEqual((proc.returncode, proc.stdout), (0, 'SECRETS CLEAN: HEAD~1..HEAD\n'))
        call = self.calls()[0]
        self.assertIn('--log-opts=HEAD~1..HEAD', call)
        self.assertIn('--redact', call)
        self.assertEqual(call[-1], self.repo)

    def test_found_lists_every_finding_and_no_secret(self):
        report = json.dumps([leak('rule-a', 'x.py', 3), leak('rule-b', 'y.py', 9)])
        proc = self.scan(self.span, '--repo', self.repo, FAKE_GL_EXIT='1', FAKE_GL_REPORT=report)
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(proc.stdout, 'SECRETS FOUND: rule-a · x.py:3\nSECRETS FOUND: rule-b · y.py:9\n')
        self.assertNotIn(SECRET, proc.stdout + proc.stderr)

    def test_absent(self):
        proc = self.scan(self.span, '--repo', self.repo, env=self.env_absent)
        self.assertEqual((proc.returncode, proc.stdout), (0, 'SECRETS SKIPPED: gitleaks absent\n'))

    def test_default_repo_is_the_current_folder(self):
        proc = subprocess.run([sys.executable, '-I', SCRIPT, '--range', self.span], env=self.env, cwd=self.repo,
                              stdout=subprocess.PIPE, universal_newlines=True)
        self.assertEqual((proc.returncode, proc.stdout), (0, 'SECRETS CLEAN: HEAD~1..HEAD\n'))

    def test_failures_exit_2(self):
        cases = [((self.span, '--repo', self.repo, 'extra'), 'usage'),
                 (('nothing', '--repo', self.repo), 'is not a range'),
                 (('HEAD~1..nope', '--repo', self.repo), 'git does not know the range'),
                 ((self.span, '--repo', self.outside_dir()), 'is not a git repository'),
                 ((self.span, '--repo', os.path.join(self.tmp, 'missing')), 'is not a git repository')]
        for args, text in cases:
            with self.subTest(args=args):
                proc = self.scan(*args)
                self.assertEqual(proc.returncode, 2)
                self.assertTrue(proc.stdout.startswith('SECRETS_GUARD FAILED: '), proc.stdout)
                self.assertIn(text, proc.stdout)
        for extra in ({'FAKE_GL_EXIT': '3'}, {'FAKE_GL_EXIT': '1', 'FAKE_GL_REPORT': '[]'}):
            with self.subTest(extra=extra):
                proc = self.scan(self.span, '--repo', self.repo, **extra)
                self.assertEqual(proc.returncode, 2)
                self.assertTrue(proc.stdout.startswith('SECRETS_GUARD FAILED: gitleaks'), proc.stdout)

    def outside_dir(self):
        path = os.path.join(self.tmp, 'plain')
        os.makedirs(path, exist_ok=True)
        return path

    def test_found_with_stdout_closed_still_exits_1(self):
        report = json.dumps([leak('rule-a', 'x.py', 3)])
        env = dict(self.env, FAKE_GL_EXIT='1', FAKE_GL_REPORT=report)
        command = '"$0" -I "$1" --range "$2" --repo "$3" >&-'
        proc = subprocess.run([shutil.which('bash'), '-c', command, sys.executable, SCRIPT, self.span, self.repo],
                              env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertEqual(proc.stderr, '')


if __name__ == '__main__':
    unittest.main()
