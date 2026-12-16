"""Tests for scope.sh and preflight.sh against a temporary git repository.

    python3 -m unittest discover -s tests
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, 'plugins', 'wh', 'skills', 'implementation', 'scripts')
SCOPE = os.path.join(SCRIPTS, 'scope.sh')
PREFLIGHT = os.path.join(SCRIPTS, 'preflight.sh')
MERGE = os.path.join(SCRIPTS, 'merge_lane.sh')
ENV = os.path.join(SCRIPTS, 'impl_env.sh')
BOARD = os.path.join(SCRIPTS, 'board.sh')
ACCEPT = os.path.join(SCRIPTS, 'acceptance.py')
CLEANUP = os.path.join(SCRIPTS, 'cleanup_worktrees.sh')
GIT_ENV = dict(os.environ, GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@t', GIT_COMMITTER_NAME='t',
               GIT_COMMITTER_EMAIL='t@t', HOME=tempfile.gettempdir())

LANE = """# f1 · demo · wave W1 · port — · ~100k tokens estimated
Context: x.
Owns: `src/*` (symbols apart). May touch the minimum of: `other/*`. Union: `union/*`.
Pair: —.
## demo-1 · item · internal
Item text that cites `junk.txt` and May touch `any/thing` without counting.
"""


def git(cwd, *args):
    return subprocess.run(['git', *args], cwd=cwd, env=GIT_ENV, capture_output=True, text=True, check=True).stdout.strip()


def run(script, cwd, *args, **env):
    p = subprocess.run(['bash', script, *args], cwd=cwd, env=dict(GIT_ENV, **env), capture_output=True, text=True)
    return p.returncode, p.stdout


class ScriptsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.repo = os.path.join(self.tmp, 'repo')
        os.makedirs(self.repo)
        git(self.repo, 'init', '-q', '-b', 'main', '.')
        git(self.repo, 'commit', '-q', '--allow-empty', '-m', 'base')
        self.base = git(self.repo, 'rev-parse', 'HEAD')

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def lane(self, text=LANE):
        path = os.path.join(self.tmp, 'faixa.md')  # outside the repo, like .impl/ (excluded from git)
        with open(path, 'w', encoding='utf-8') as fh:
            fh.write(text)
        return path

    def write(self, rel, text='x\n'):
        path = os.path.join(self.repo, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8') as fh:
            fh.write(text)

    def commit_all(self, msg='x'):
        git(self.repo, 'add', '-A')
        git(self.repo, 'commit', '-q', '-m', msg)

    # ---- scope.sh

    def test_scope_separates_owned_touchable_union_and_outside(self):
        for f in ('src/a.txt', 'other/b.txt', 'union/c.txt', 'junk.txt'):
            self.write(f)
        self.commit_all()
        code, out = run(SCOPE, self.repo, self.lane(), self.base)
        self.assertEqual(code, 1)
        self.assertIn('OUTSIDE: junk.txt', out)
        self.assertIn('WARNING expected: other/b.txt', out)
        self.assertNotIn('OUTSIDE: other/b.txt', out)
        self.assertNotIn('union/c.txt', out)
        self.assertNotIn('src/a.txt', out)

    def test_scope_classify_prints_one_label_per_file(self):
        for f in ('src/a.txt', 'other/b.txt', 'union/c.txt', 'junk.txt'):
            self.write(f)
        self.commit_all()
        code, out = run(SCOPE, self.repo, '--classify', self.lane(), self.base)
        self.assertEqual(code, 0, out)
        self.assertEqual(sorted(out.splitlines()),
                         ['MAY: other/b.txt', 'OUTSIDE: junk.txt', 'OWN: src/a.txt', 'UNION: union/c.txt'])
        code, out = run(SCOPE, self.repo, '--classify', self.lane('# f\nOwns: nothing in backticks\n'), self.base)
        self.assertEqual(code, 2)
        self.assertIn('SCOPE FAILED', out)

    def test_scope_ok_when_everything_is_owned(self):
        self.write('src/a.txt')
        self.write('src/deep/b.txt')
        self.commit_all()
        code, out = run(SCOPE, self.repo, self.lane(), self.base)
        self.assertEqual(code, 0, out)
        self.assertIn('SCOPE OK: 2 files', out)

    def test_scope_gives_no_owner_to_a_suffixed_sibling(self):
        self.write('src/a.txt')
        self.write('src/a.txt.uid')
        self.commit_all()
        code, out = run(SCOPE, self.repo, self.lane('# f\nOwns: `src/*.txt`\n'), self.base)
        self.assertEqual(code, 1, out)
        self.assertIn('OUTSIDE: src/a.txt.uid', out.splitlines())
        self.assertNotIn('OUTSIDE: src/a.txt', out.splitlines())

    def test_scope_fails_without_owned_paths(self):
        code, out = run(SCOPE, self.repo, self.lane('# f\nOwns: nothing in backticks\n'), self.base)
        self.assertEqual(code, 2)
        self.assertIn('SCOPE FAILED', out)

    # ---- preflight.sh

    def exclude_progress(self):
        with open(os.path.join(self.repo, '.git', 'info', 'exclude'), 'a', encoding='utf-8') as fh:
            fh.write('.impl/\n')

    def test_preflight_refuses_the_main_checkout(self):
        self.exclude_progress()
        code, out = run(PREFLIGHT, self.repo, '--base', self.base)
        self.assertEqual(code, 1)
        self.assertIn('main checkout', out)

    def test_preflight_ok_in_a_fresh_agent_worktree(self):
        self.exclude_progress()
        self.write('.impl/demo/faixa.md', LANE)
        self.write('.impl/demo/BOARD.md', '')
        wt = os.path.join(self.tmp, 'wt')
        git(self.repo, 'worktree', 'add', '-q', '-b', 'worktree-agent-abc', wt, 'main')
        code, out = run(PREFLIGHT, wt, '--base', self.base, '--branch', 'impl/demo-f1',
                        '--lane', os.path.join(self.repo, '.impl', 'demo', 'faixa.md'), '--protected', 'release/*')
        self.assertEqual(code, 0, out)
        self.assertIn('PREFLIGHT OK', out)

    def test_preflight_accepts_a_custom_agent_branch_prefix(self):
        self.exclude_progress()
        wt = os.path.join(self.tmp, 'wt')
        git(self.repo, 'worktree', 'add', '-q', '-b', 'agent-xyz', wt, 'main')
        code, out = run(PREFLIGHT, wt, '--base', self.base)
        self.assertEqual(code, 1)
        self.assertIn("is not worktree-agent-*", out)
        code, out = run(PREFLIGHT, wt, '--base', self.base, WH_AGENT_BRANCH_PREFIX='agent-')
        self.assertEqual(code, 0, out)

    def test_preflight_reports_each_problem(self):
        wt = os.path.join(self.tmp, 'wt')
        git(self.repo, 'worktree', 'add', '-q', '-b', 'worktree-agent-abc', wt, 'main')
        with open(os.path.join(wt, 'sujo.txt'), 'w') as fh:
            fh.write('x')
        code, out = run(PREFLIGHT, wt, '--base', 'deadbeef', '--branch', 'main',
                        '--lane', os.path.join(self.tmp, 'nao-existe.md'))
        self.assertEqual(code, 1)
        for msg in ('protected: main', 'local changes', 'base deadbeef does not exist', 'lane file unreadable',
                    '.impl/ is not ignored'):
            self.assertIn(msg, out)

    def agent_worktree(self, name='wt', branch='worktree-agent-abc'):
        wt = os.path.join(self.tmp, name)
        git(self.repo, 'worktree', 'add', '-q', '-b', branch, wt, 'main')
        return wt

    def test_preflight_accepts_impl_ignored_by_gitignore(self):
        self.write('.gitignore', '.impl/\n')
        self.commit_all()
        code, out = run(PREFLIGHT, self.agent_worktree(), '--base', self.base)
        self.assertEqual(code, 0, out)

    def test_preflight_reports_an_option_without_value(self):
        code, out = run(PREFLIGHT, self.repo, '--base')
        self.assertEqual(code, 2)
        self.assertIn('PREFLIGHT FAILED: --base without a value', out)

    def test_preflight_outside_a_git_repository(self):
        code, out = run(PREFLIGHT, self.tmp, '--base', self.base, GIT_CEILING_DIRECTORIES=os.path.dirname(self.tmp))
        self.assertEqual(code, 1)
        self.assertIn('outside a git repository', out)

    def test_preflight_port_dash_is_skipped_and_busy_port_fails(self):
        import socket
        self.exclude_progress()
        wt = self.agent_worktree()
        code, out = run(PREFLIGHT, wt, '--base', self.base, '--port', '—')
        self.assertEqual(code, 0, out)
        self.assertNotIn('busy', out)
        with socket.socket() as srv:
            srv.bind(('127.0.0.1', 0))
            srv.listen(1)
            port = str(srv.getsockname()[1])
            code, out = run(PREFLIGHT, wt, '--base', self.base, '--port', port)
        if 'PREFLIGHT WARNING' in out:  # machine without ss or lsof
            self.assertEqual(code, 0, out)
        else:
            self.assertEqual(code, 1, out)
            self.assertIn('port %s busy' % port, out)

    def test_continuation_agent_takes_the_lane_branch_after_the_old_worktree_is_released(self):
        """LANES.md §3.9: the old worktree holds the branch; once freed, the new agent passes the preflight and renames it."""
        self.exclude_progress()
        old = self.agent_worktree('old', 'worktree-agent-old')
        git(old, 'branch', '-m', 'impl/demo-f1')
        new = self.agent_worktree('new', 'worktree-agent-new')
        held = subprocess.run(['git', 'branch', '-m', 'impl/demo-f1'], cwd=new, env=GIT_ENV, capture_output=True, text=True)
        self.assertNotEqual(held.returncode, 0)
        git(self.repo, 'worktree', 'remove', '--force', old)
        git(self.repo, 'branch', '-D', 'impl/demo-f1')
        code, out = run(PREFLIGHT, new, '--base', self.base, '--branch', 'impl/demo-f1')
        self.assertEqual(code, 0, out)
        git(new, 'branch', '-m', 'impl/demo-f1')
        self.assertEqual(git(new, 'branch', '--show-current'), 'impl/demo-f1')

    # ---- merge_lane.sh

    def remote_with_lane(self):
        """Bare remote with main and impl/demo-f1 (one commit on src/a.txt); the repo on impl/demo at the base."""
        remote = os.path.join(self.tmp, 'remote.git')
        git(self.tmp, 'init', '-q', '--bare', '-b', 'main', remote)
        git(self.repo, 'remote', 'add', 'origin', remote)
        git(self.repo, 'push', '-q', 'origin', 'main')
        git(self.repo, 'switch', '-q', '-c', 'impl/demo-f1')
        self.write('src/a.txt', 'lane\n')
        self.commit_all('demo-1: a')
        git(self.repo, 'push', '-q', '-u', 'origin', 'impl/demo-f1')
        git(self.repo, 'switch', '-q', '-c', 'impl/demo', self.base)
        return remote

    def test_merge_lane_merges_only_on_the_integration_branch(self):
        self.remote_with_lane()
        git(self.repo, 'switch', '-q', 'main')
        code, out = run(MERGE, self.tmp, self.repo, 'demo', 'f1', 'origin')
        self.assertEqual(code, 1)
        self.assertIn("MERGE REFUSED: %s is on 'main', not impl/demo" % self.repo, out)
        self.assertEqual(git(self.repo, 'rev-parse', 'HEAD'), self.base)  # main untouched
        git(self.repo, 'switch', '-q', 'impl/demo')
        code, out = run(MERGE, self.tmp, self.repo, 'demo', 'f1', 'origin')
        self.assertEqual(code, 0, out)
        self.assertIn('MERGED: f1 -> ', out)
        self.assertNotIn('MAIN MOVED', out)
        self.assertEqual(git(self.repo, 'log', '-1', '--format=%s'), 'impl: f1')
        self.assertTrue(os.path.exists(os.path.join(self.repo, 'src', 'a.txt')))

    def test_merge_lane_refuses_missing_lane_branch_and_dirty_worktree(self):
        self.remote_with_lane()
        code, out = run(MERGE, self.tmp, self.repo, 'demo', 'f2', 'origin')
        self.assertEqual(code, 1)
        self.assertIn('origin/impl/demo-f2 does not exist', out)
        self.write('dirty.txt')
        git(self.repo, 'add', 'dirty.txt')
        code, out = run(MERGE, self.tmp, self.repo, 'demo', 'f1', 'origin')
        self.assertEqual(code, 1)
        self.assertIn('local changes', out)

    def test_merge_lane_warns_when_main_moved_on_the_remote(self):
        remote = self.remote_with_lane()
        other = os.path.join(self.tmp, 'other')
        git(self.tmp, 'clone', '-q', remote, other)
        with open(os.path.join(other, 'hotfix.txt'), 'w') as fh:
            fh.write('x')
        git(other, 'add', 'hotfix.txt')
        git(other, 'commit', '-q', '-m', 'hotfix on main')
        git(other, 'push', '-q', 'origin', 'main')
        code, out = run(MERGE, self.tmp, self.repo, 'demo', 'f1', 'origin')
        self.assertEqual(code, 0, out)
        self.assertIn('MERGED: f1', out)
        self.assertIn('MAIN MOVED: 1 commit(s) on origin/main not in impl/demo', out)
        self.assertIn('hotfix.txt', git(self.repo, 'diff', '--stat', 'HEAD...origin/main'))

    def test_merge_lane_conflict_exits_3_and_leaves_the_merge_in_progress(self):
        self.remote_with_lane()
        self.write('src/a.txt', 'integration\n')
        self.commit_all('other lane')
        code, out = run(MERGE, self.tmp, self.repo, 'demo', 'f1', 'origin')
        self.assertEqual(code, 3, out)
        self.assertIn('MERGE CONFLICT: src/a.txt', out)
        self.assertTrue(os.path.exists(os.path.join(self.repo, '.git', 'MERGE_HEAD')))

    # ---- impl_env.sh

    def bare_remote(self):
        remote = os.path.join(self.tmp, 'remote.git')
        git(self.tmp, 'init', '-q', '--bare', '-b', 'main', remote)
        git(self.repo, 'remote', 'add', 'origin', remote)
        git(self.repo, 'push', '-q', 'origin', 'main')
        return remote

    def test_impl_env_prepares_folders_exclude_and_integration_worktree(self):
        self.bare_remote()
        code, out = run(ENV, self.repo, 'demo', '--no-pull', PATH='/usr/bin:/bin')  # no gh on PATH: no-PR mode
        self.assertEqual(code, 0, out)
        env = dict(l.split('=', 1) for l in out.splitlines() if '=' in l)
        self.assertEqual(env['BASE'], self.base)
        self.assertEqual(env['PR_MODE'], 'none')
        self.assertEqual(env['PROFILE'], 'missing')
        self.assertEqual(env['INTWT'], os.path.join(os.path.realpath(self.repo), '.claude', 'worktrees', 'impl-demo'))
        self.assertEqual(git(env['INTWT'], 'branch', '--show-current'), 'impl/demo')
        for sub in ('qa', 'retros', 'progress', 'acceptance', 'agent_chat', 'proto'):
            self.assertTrue(os.path.isdir(os.path.join(self.repo, '.impl', 'demo', sub)), sub)
        self.assertTrue(os.path.isfile(env['BOARD']))
        with open(os.path.join(self.repo, '.git', 'info', 'exclude'), encoding='utf-8') as fh:
            lines = fh.read().splitlines()
        self.assertIn('.impl/', lines)
        self.assertIn('.claude/worktrees/', lines)
        self.assertEqual(git(self.repo, 'status', '--porcelain'), '')
        self.assertEqual(git(self.repo, 'branch', '--show-current'), 'main')
        code, out2 = run(ENV, self.repo, 'demo', '--no-pull', PATH='/usr/bin:/bin')  # idempotent
        self.assertEqual(code, 0, out2)
        with open(os.path.join(self.repo, '.git', 'info', 'exclude'), encoding='utf-8') as fh:
            self.assertEqual(lines, fh.read().splitlines())
        self.assertEqual((env['REUSED'], env['AHEAD'], env['BEHIND']), ('no', '0', '0'))
        with open(os.path.join(self.repo, '.impl', 'demo', 'env'), encoding='utf-8') as fh:
            self.assertEqual(fh.read(), out2.replace('ENV OK\n', ''))  # the fact sheet on disk, for lane_prompt.sh
        self.assertIn('REUSED=worktree\n', out2)

    def env_facts(self, *args):
        code, out = run(ENV, self.repo, *args, '--no-pull', PATH='/usr/bin:/bin')
        self.assertEqual(code, 0, out)
        return dict(l.split('=', 1) for l in out.splitlines() if '=' in l)

    def test_impl_env_brings_a_landed_leftover_branch_to_main(self):
        """impl/<slug> left by a run that landed (nothing ahead of main, main moved on): no stale base."""
        self.bare_remote()
        git(self.repo, 'branch', 'impl/demo')
        self.write('new.txt')
        self.commit_all('main moved')
        git(self.repo, 'push', '-q', 'origin', 'main')
        env = self.env_facts('demo')
        self.assertEqual((env['REUSED'], env['AHEAD'], env['BEHIND']), ('fast-forwarded', '0', '0'))
        self.assertEqual(git(env['INTWT'], 'rev-parse', 'HEAD'), git(self.repo, 'rev-parse', 'main'))
        self.write('newer.txt')  # the worktree is still there and main moves again: same answer
        self.commit_all('main moved again')
        git(self.repo, 'push', '-q', 'origin', 'main')
        env = self.env_facts('demo')
        self.assertEqual((env['REUSED'], env['BEHIND']), ('fast-forwarded', '0'))
        self.assertTrue(os.path.isfile(os.path.join(env['INTWT'], 'newer.txt')))

    def test_impl_env_resumes_a_branch_ahead_and_refuses_a_diverged_one(self):
        self.bare_remote()
        git(self.repo, 'switch', '-q', '-c', 'impl/demo')
        self.write('work.txt')
        self.commit_all('demo-1: work')
        git(self.repo, 'switch', '-q', 'main')
        env = self.env_facts('demo')  # ahead of main, not behind, no worktree: a run to resume
        self.assertEqual((env['REUSED'], env['AHEAD'], env['BEHIND']), ('branch', '1', '0'))
        self.write('new.txt')
        self.commit_all('main moved')
        git(self.repo, 'push', '-q', 'origin', 'main')
        env = self.env_facts('demo')  # the worktree is there: the run goes on, the counts say main moved
        self.assertEqual((env['REUSED'], env['AHEAD'], env['BEHIND']), ('worktree', '1', '1'))
        git(self.repo, 'worktree', 'remove', '--force', env['INTWT'])
        shutil.rmtree(os.path.join(self.repo, '.impl'))
        code, out = run(ENV, self.repo, 'demo', '--no-pull', PATH='/usr/bin:/bin')
        self.assertEqual(code, 1, out)
        self.assertIn('ENV FAILED: impl/demo already exists, 1 commit(s) ahead of main and 1 behind', out)
        self.assertFalse(os.path.exists(os.path.join(self.repo, '.impl')))  # refused before anything is written

    def test_impl_env_names_the_base_branch_option_and_a_base_missing_on_the_remote(self):
        self.bare_remote()
        git(self.repo, 'switch', '-q', '-c', 'feat/base')
        code, out = run(ENV, self.repo, 'demo', '--no-pull')
        self.assertEqual(code, 1)
        self.assertIn("pass --main feat/base", out)
        code, out = run(ENV, self.repo, 'demo', '--no-pull', '--main', 'feat/base')
        self.assertEqual(code, 1)
        self.assertIn('ENV FAILED: feat/base is not on origin', out)
        git(self.repo, 'push', '-q', 'origin', 'feat/base')
        env = self.env_facts('demo', '--main', 'feat/base')
        self.assertEqual(env['MAIN'], 'feat/base')

    def test_impl_env_refuses_dirty_clone_wrong_branch_and_bad_slug(self):
        self.bare_remote()
        code, out = run(ENV, self.repo, 'Bad_Slug')
        self.assertEqual(code, 1)
        self.assertIn('not kebab-case', out)
        self.write('dirty.txt')
        code, out = run(ENV, self.repo, 'demo', '--no-pull')
        self.assertEqual(code, 1)
        self.assertIn('local changes', out)
        os.remove(os.path.join(self.repo, 'dirty.txt'))
        git(self.repo, 'switch', '-q', '-c', 'other')
        code, out = run(ENV, self.repo, 'demo', '--no-pull')
        self.assertEqual(code, 1)
        self.assertIn("on 'other', not main", out)
        self.assertFalse(os.path.exists(os.path.join(self.repo, '.impl')))

    def test_impl_env_pull_only_pulls_and_creates_nothing(self):
        remote = self.bare_remote()
        other = os.path.join(self.tmp, 'other')
        git(self.tmp, 'clone', '-q', remote, other)
        os.makedirs(os.path.join(other, 'docs', 'pending'))
        with open(os.path.join(other, 'docs', 'pending', 'P-001-x.md'), 'w', encoding='utf-8') as fh:
            fh.write('---\nid: P-001\nstatus: open\n---\n')
        git(other, 'add', '-A')
        git(other, 'commit', '-q', '-m', 'pending')
        git(other, 'push', '-q', 'origin', 'main')
        pushed = git(other, 'rev-parse', 'HEAD')

        code, out = run(ENV, self.repo, '--pull-only', PATH='/usr/bin:/bin')
        self.assertEqual(code, 0, out)
        self.assertEqual(out.splitlines()[-1], 'PULL OK')
        env = dict(l.split('=', 1) for l in out.splitlines() if '=' in l)
        self.assertEqual(sorted(env), ['BASE', 'MAIN', 'REMOTE', 'ROOT'])
        self.assertEqual(env['BASE'], pushed)
        self.assertTrue(os.path.isfile(os.path.join(self.repo, 'docs', 'pending', 'P-001-x.md')))
        self.assertFalse(os.path.exists(os.path.join(self.repo, '.impl')))
        self.assertFalse(os.path.exists(os.path.join(self.repo, '.claude', 'worktrees')))

        code, out = run(ENV, self.repo, '--pull-only', '--no-pull')
        self.assertEqual(code, 1)
        self.assertIn('ENV FAILED: --pull-only with --no-pull', out)
        git(self.repo, 'switch', '-q', '-c', 'other')
        code, out = run(ENV, self.repo, '--pull-only')
        self.assertEqual(code, 1)
        self.assertIn('ENV FAILED: clone is on', out)

    # ---- board.sh

    def test_board_appends_a_timestamped_line(self):
        board = os.path.join(self.tmp, 'BOARD.md')
        code, out = run(BOARD, self.tmp, board, 'f1', 'start', 'abc123')
        self.assertEqual(code, 1)
        self.assertIn('does not exist', out)
        open(board, 'w').close()
        code, out = run(BOARD, self.tmp, board, 'f1', 'start', 'abc123')
        self.assertEqual(code, 0, out)
        code, out = run(BOARD, self.tmp, board, 'f1', 'CONTRACT', 'to=f2: GET /x: fields a, b')
        self.assertEqual(code, 0, out)
        with open(board, encoding='utf-8') as fh:
            lines = fh.read().splitlines()
        self.assertEqual(len(lines), 2)
        self.assertRegex(lines[0], r'^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ \| f1 \| START \| abc123$')
        self.assertRegex(lines[1], r'^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ \| f1 \| CONTRACT \| to=f2: GET /x: fields a, b$')

    # ---- acceptance.py

    def accept(self, *args):
        p = subprocess.run([sys.executable, '-I', ACCEPT, *args], capture_output=True, text=True)
        return p.returncode, p.stdout

    def test_acceptance_runs_lane_items_and_logs(self):
        lane = self.lane('# f1 · demo\nOwns: `src/*`.\n## demo-1 · a · internal\nText. Acceptance: `test -f src/a.txt`.\n'
                         '## demo-2 · b · internal\nNo command here.\n## demo-3 · c · contract\nAcceptance: `false`.\n')
        self.write('src/a.txt')
        logs = os.path.join(self.tmp, 'acceptance')
        code, out = self.accept(lane, self.repo, '--log', logs, '--lane', 'f1')
        self.assertEqual(code, 0, out)
        self.assertIn('demo-1 · exit 0 · test -f src/a.txt', out)
        self.assertIn('demo-2 · no Acceptance command', out)
        self.assertIn('demo-3 · exit 1 · false', out)
        self.assertIn('ACCEPTANCE: 1 green, 1 red, 1 without command', out)
        self.assertEqual(sorted(os.listdir(logs)), ['f1-demo-1.log', 'f1-demo-3.log'])
        with open(os.path.join(logs, 'f1-demo-3.log'), encoding='utf-8') as fh:
            self.assertIn('exit 1', fh.read())
        code, out = self.accept(lane, self.repo, '--only', 'demo-3')
        self.assertNotIn('demo-1', out)
        self.assertIn('ACCEPTANCE: 0 green, 1 red, 0 without command', out)

    def test_acceptance_reads_plan_table_rows(self):
        plan = self.lane('# t\n| Id | Item | Files (symbol) | Type | Acceptance (command) |\n|---|---|---|---|---|\n'
                         '| demo-1 | a | `src/a.txt` (`A`) | internal | `true` |\n| demo-2 | b | `src/b.txt` | contract | `exit 3` |\n')
        code, out = self.accept(plan, self.repo)
        self.assertEqual(code, 0, out)
        self.assertIn('demo-1 · exit 0 · true', out)
        self.assertIn('demo-2 · exit 3 · exit 3', out)
        code, out = self.accept(self.lane('# nothing\n'), self.repo)
        self.assertEqual(code, 2)
        self.assertIn('ACCEPTANCE FAILED: no item', out)

    def test_acceptance_skips_fenced_headings_and_compiles_without_warning(self):
        lane = self.lane('# f1 · demo\n## demo-1 · a · internal\nAcceptance: `true`.\n```markdown\n'
                         '## demo-9 · example · internal\nAcceptance: `false`.\n```\n')
        code, out = self.accept(lane, self.repo)
        self.assertEqual(code, 0, out)
        self.assertNotIn('demo-9', out)
        self.assertIn('ACCEPTANCE: 1 green, 0 red, 0 without command', out)
        code, out = self.accept(self.lane('# f1\n## demo-1 · a · internal\nAcceptance: `true`.\n```\n## demo-2 · b · internal\n'), self.repo)
        self.assertEqual(code, 2)
        self.assertIn('ACCEPTANCE FAILED: unclosed', out)

    def test_acceptance_reads_only_item_headings(self):
        """A `## Notes` heading in a plan or a lane is not an item, and its text is not the previous item's."""
        plan = self.lane('# t\n| Id | Item | Files | Type | Acceptance |\n|---|---|---|---|---|\n| demo-1 | a | `x` | internal | `true` |\n'
                         '## Notes for the docs\nAcceptance: `false`.\n## QA-final-02 · fix · internal\nAcceptance: `true`.\n'
                         '## demo-3 · no command · internal\n## Proof\nAcceptance: `false`.\n')
        code, out = self.accept(plan, self.repo)
        self.assertEqual(code, 0, out)
        self.assertEqual(out.splitlines(), ['demo-1 · exit 0 · true', 'QA-final-02 · exit 0 · true',
                                            'demo-3 · no Acceptance command', 'ACCEPTANCE: 2 green, 0 red, 1 without command'])

    def test_acceptance_warns_when_a_green_command_names_a_missing_test_file(self):
        self.write('tests/a.test.js')
        lane = self.lane('# f1\n## demo-1 · a · internal\nAcceptance: `true tests/a.test.js tests/new.test.js`.\n'
                         '## demo-2 · b · internal\nAcceptance: `test -f tests/new.test.js && true tests/new.test.js`.\n'
                         '## demo-3 · c · internal\nAcceptance: `! test -f tests/gone_test.py`.\n'
                         '## demo-4 · d · internal\nAcceptance: `true tests/a.test.js src/missing.js`.\n')
        code, out = self.accept(lane, self.repo)
        self.assertEqual(code, 0, out)
        self.assertEqual([l for l in out.splitlines() if 'WARNING' in l],
                         ['demo-1 · WARNING · test file tests/new.test.js does not exist: exit 0 may be the runner '
                          'skipping it (guard the command: test -f tests/new.test.js && …)'])
        self.assertNotIn(' · exit 0 · ', [l for l in out.splitlines() if 'WARNING' in l][0])  # wave_prep.sh counts those
        self.assertIn('demo-2 · exit 1 · ', out)
        self.assertIn('ACCEPTANCE: 3 green, 1 red, 0 without command', out)

    def test_acceptance_log_holds_the_command_its_output_and_the_exit(self):
        lane = self.lane('# f1\n## demo-1 · a · internal\nAcceptance: `echo out; echo err >&2; exit 4`.\n')
        logs = os.path.join(self.tmp, 'acceptance')
        self.accept(lane, self.repo, '--log', logs, '--lane', 'f1')
        with open(os.path.join(logs, 'f1-demo-1.log'), encoding='utf-8') as fh:
            self.assertEqual(fh.read(), '$ echo out; echo err >&2; exit 4\nout\nerr\n\nexit 4\n')

    def test_every_python_script_compiles_without_warning(self):
        import glob
        files = glob.glob(os.path.join(ROOT, 'plugins', 'wh', '**', '*.py'), recursive=True)
        self.assertTrue(files)
        for f in files:
            with open(f, encoding='utf-8') as fh:
                src = fh.read()
            p = subprocess.run([sys.executable, '-W', 'error', '-c', 'import sys; compile(sys.stdin.read(), sys.argv[1], "exec")', f],
                               input=src, capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, '%s: %s' % (f, p.stderr[-300:]))

    # ---- cleanup_worktrees.sh

    def test_cleanup_removes_only_the_run_worktrees_and_saves_changes(self):
        git(self.repo, 'branch', 'impl/demo')
        lane_wt = os.path.join(self.tmp, 'lane')
        git(self.repo, 'worktree', 'add', '-q', '-b', 'impl/demo-f1', lane_wt, 'impl/demo')
        with open(os.path.join(lane_wt, 'a.txt'), 'w') as fh:
            fh.write('x')
        git(lane_wt, 'add', 'a.txt')
        git(lane_wt, 'commit', '-q', '-m', 'demo-1: a')
        git(self.repo, 'switch', '-q', 'impl/demo')
        git(self.repo, 'merge', '-q', '--no-ff', 'impl/demo-f1', '-m', 'impl: f1')
        git(self.repo, 'switch', '-q', 'main')
        agent_wt = os.path.join(self.tmp, 'agent')
        git(self.repo, 'worktree', 'add', '-q', '-b', 'worktree-agent-1', agent_wt, 'impl/demo')
        with open(os.path.join(agent_wt, 'wip.txt'), 'w') as fh:
            fh.write('unsaved')
        other_wt = os.path.join(self.tmp, 'other')
        git(self.repo, 'worktree', 'add', '-q', '-b', 'worktree-agent-other', other_wt, 'main')  # HEAD on main: not the run's
        intwt = os.path.join(self.tmp, 'int')
        git(self.repo, 'worktree', 'add', '-q', intwt, 'impl/demo')
        code, out = run(CLEANUP, self.tmp, self.repo, 'demo', '--dry-run')
        self.assertEqual(code, 0, out)
        self.assertIn('WOULD REMOVE: %s' % lane_wt, out)
        self.assertTrue(os.path.isdir(agent_wt))
        code, out = run(CLEANUP, self.tmp, self.repo, 'demo')
        self.assertEqual(code, 0, out)
        self.assertIn('REMOVED: %s (impl/demo-f1)' % lane_wt, out)
        self.assertIn('SAVED: wip: worktree-agent-1', out)
        self.assertIn('REMOVED: %s (worktree-agent-1)' % agent_wt, out)
        self.assertIn('BRANCH DELETED: worktree-agent-1', out)
        self.assertIn('KEPT: %s (worktree-agent-other)' % other_wt, out)
        self.assertIn('KEPT: %s (impl/demo)' % intwt, out)
        self.assertIn('CLEANUP OK: 2 worktree(s) removed', out)
        self.assertFalse(os.path.exists(lane_wt))
        self.assertTrue(os.path.isdir(other_wt))
        self.assertTrue(os.path.isdir(intwt))
        self.assertIn('impl/demo-f1', git(self.repo, 'branch', '--list', 'impl/demo-f1'))  # impl/… branches stay
        self.assertEqual(git(self.repo, 'branch', '--list', 'worktree-agent-1'), '')
        code, out = run(CLEANUP, self.tmp, self.repo, 'demo', '--integration')
        self.assertIn('REMOVED: %s (impl/demo)' % intwt, out)
        self.assertFalse(os.path.exists(intwt))

    # ---- scope.sh: hard paths

    def test_scope_accepts_glob_characters_non_ascii_and_spaces(self):
        lane = self.lane('# f\nOwns: `app/[id]/page.tsx` `docs/revisão.md` `com espaço/*`. Union: —.\n## i\n')
        for f in ('app/[id]/page.tsx', 'docs/revisão.md', 'com espaço/a b.txt'):
            self.write(f)
        self.commit_all()
        code, out = run(SCOPE, self.repo, lane, self.base)
        self.assertEqual(code, 0, out)
        self.assertIn('SCOPE OK: 3 files', out)
        self.write('fora.txt')
        self.commit_all()
        code, out = run(SCOPE, self.repo, lane, self.base)
        self.assertEqual(code, 1)
        self.assertIn('OUTSIDE: fora.txt', out)

    def test_scope_without_union_or_touchable_lines(self):
        self.write('src/a.txt')
        self.write('union/c.txt')
        self.commit_all()
        code, out = run(SCOPE, self.repo, self.lane('# f\nOwns: `src/*`.\n## i\n'), self.base)
        self.assertEqual(code, 1)
        self.assertIn('OUTSIDE: union/c.txt', out)
        self.assertNotIn('src/a.txt', out)

    # ---- intake.sh

    def test_intake_resolves_ids_paths_no_argument_and_next(self):
        intake = os.path.join(SCRIPTS, 'intake.sh')

        def facts(*args):
            code, out = run(intake, self.tmp, self.repo, '--dir', 'docs/pending', *args)  # the owner's folder
            self.assertEqual(code, 0, out)
            self.assertEqual(out.splitlines()[-1], 'INTAKE OK')
            return dict(l.split('=', 1) for l in out.splitlines() if '=' in l)

        self.write('docs/pending/P-001-alpha.md', '---\nid: P-001\nstatus: open\n---\n')
        self.write('docs/pending/P-002-beta.md', '---\nid: P-002\nstatus: dropped\n---\n')
        self.write('docs/pending/P-003-gamma.md', '---\nid: P-003\nstatus: open\n---\n')
        pend = os.path.join(os.path.realpath(self.repo), 'docs', 'pending')
        alpha, gamma = os.path.join(pend, 'P-001-alpha.md'), os.path.join(pend, 'P-003-gamma.md')

        env = facts('P-001')
        self.assertEqual((env['PENDING_DIR'], env['INTAKE'], env['PENDING'], env['SLUG']), (pend, 'file', alpha, 'alpha'))
        env = facts('docs/pending/P-003-gamma.md', 'P-001')
        self.assertEqual((env['INTAKE'], env['PENDING'], env['SLUG']), ('file', f'{alpha} {gamma}', 'pending-001-003'))
        env = facts('P-001', 'fix', 'the', 'thing')
        self.assertEqual((env['INTAKE'], env['PENDING'], env['SLUG']), ('raw', alpha, '—'))
        env = facts('P-009', 'docs/pending/P-404.md')
        self.assertEqual((env['INTAKE'], env['PENDING'], env['SLUG']), ('raw', '', '—'))
        env = facts()
        self.assertEqual((env['INTAKE'], env['PENDING'], env['SLUG']), ('file', f'{alpha} {gamma}', 'pending-001-003'))
        self.assertEqual(run(intake, self.tmp, self.repo, '--dir', 'docs/pending', '--next'), (0, 'P-004\n'))
        code, out = run(intake, self.tmp, self.repo, '--dir', 'nowhere')
        self.assertEqual((code, 'INTAKE FAILED: no folder' in out), (1, True), out)
        self.assertFalse(os.path.exists(os.path.join(self.repo, 'pending')))  # a redirected call never creates pending/
        self.write('docs/pending/P-005-delta.md', '---\nid: P-005\nstatus: opened\n---\n')
        env = facts()
        self.assertEqual(env['PENDING'], f'{alpha} {gamma}')  # `status: opened` is not open
        env = facts('P-001.,', '(P-003)')
        self.assertEqual((env['INTAKE'], env['PENDING']), ('file', f'{alpha} {gamma}'))  # punctuation around an id
        env = facts('next')
        self.assertEqual(env['INTAKE'], 'raw')  # the word `next` typed by the owner is raw text
        for words in (('todas', 'as', 'pendencias'), ('all',), ('All', 'the', 'open', 'items.'), ('todas', 'as', 'pendências')):
            env = facts(*words)  # the owner asking for everything in words = no argument
            self.assertEqual((env['INTAKE'], env['PENDING']), ('file', f'{alpha} {gamma}'), words)
        self.assertEqual(facts('the', 'open', 'items')['INTAKE'], 'raw')  # no "all" word
        self.assertEqual(facts('all', 'buttons', 'blue')['INTAKE'], 'raw')  # a request that starts with "all"

        empty = os.path.join(self.tmp, 'empty')
        os.makedirs(empty)
        self.assertEqual(run(intake, self.tmp, empty, '--next'), (0, 'P-001\n'))
        self.assertTrue(os.path.isdir(os.path.join(empty, 'pending')))  # the default folder
        code, out = run(intake, self.tmp, empty)
        self.assertEqual(code, 1, out)
        self.assertIn('INTAKE FAILED: no open pending file', out)
        code, out = run(intake, self.tmp)
        self.assertEqual(code, 2, out)
        self.assertIn('INTAKE FAILED: usage:', out)
        code, out = run(intake, self.tmp, os.path.join(self.tmp, 'missing'))
        self.assertEqual(code, 2, out)

    def test_intake_next_counts_ids_removed_from_the_folder(self):
        intake = os.path.join(SCRIPTS, 'intake.sh')
        self.write('docs/pending/P-004-x.md', '---\nid: P-004\nstatus: open\n---\n')
        self.commit_all('add P-004')
        git(self.repo, 'rm', '-q', 'docs/pending/P-004-x.md')
        git(self.repo, 'commit', '-q', '-m', 'land P-004')
        self.assertEqual(run(intake, self.tmp, self.repo, '--next'), (0, 'P-005\n'))
        self.write('docs/pending/P-002-y.md', '---\nid: P-002\nstatus: open\n---\n')  # uncommitted, lower
        self.assertEqual(run(intake, self.tmp, self.repo, '--next'), (0, 'P-005\n'))

    def test_intake_default_folder_is_local_to_the_clone(self):
        """No `--dir`: `pending/`, excluded from git; a landed file in `done/` and one git once tracked elsewhere keep their ids."""
        intake = os.path.join(SCRIPTS, 'intake.sh')
        self.write('docs/pending/P-006-old.md', '---\nid: P-006\nstatus: open\n---\n')
        self.commit_all('tracked before the folder became local')
        git(self.repo, 'rm', '-q', 'docs/pending/P-006-old.md')
        git(self.repo, 'commit', '-q', '-m', 'untrack')
        self.write('pending/P-002-open.md', '---\nid: P-002\nstatus: open\n---\n')
        self.write('pending/done/P-009-landed.md', '---\nid: P-009\nstatus: done\n---\n')
        code, out = run(intake, self.tmp, self.repo)
        self.assertEqual(code, 0, out)
        pend = os.path.join(os.path.realpath(self.repo), 'pending')
        self.assertIn('PENDING_DIR=' + pend, out)
        self.assertIn('PENDING=' + os.path.join(pend, 'P-002-open.md') + '\n', out)  # done/ is not open
        self.assertEqual(run(intake, self.tmp, self.repo, '--next'), (0, 'P-010\n'))
        self.assertEqual(git(self.repo, 'status', '--porcelain'), '')  # never shows up in git
        with open(os.path.join(self.repo, '.git', 'info', 'exclude'), encoding='utf-8') as fh:
            self.assertEqual(fh.read().count('/pending/\n'), 1)  # written once, not once per call
        os.remove(os.path.join(pend, 'done', 'P-009-landed.md'))
        self.assertEqual(run(intake, self.tmp, self.repo, '--next'), (0, 'P-007\n'))  # the git history alone

    # ---- retro_path.sh

    def test_retro_path_is_timestamped_in_the_clone_and_ignored(self):
        retro = os.path.join(ROOT, 'plugins', 'wh', 'skills', 'retro', 'scripts', 'retro_path.sh')
        real = os.path.realpath(self.repo)
        code, out = run(retro, self.repo)
        self.assertEqual(code, 0, out)
        self.assertRegex(out, '^' + re.escape(real) + r'/retro/\d{4}-\d\d-\d\d-\d{6}\.md\n$')
        self.assertTrue(os.path.isdir(os.path.join(self.repo, 'retro')))
        open(out.strip(), 'w').close()
        self.assertEqual(git(self.repo, 'status', '--porcelain'), '')
        wt = os.path.join(self.tmp, 'wt')
        git(self.repo, 'worktree', 'add', '-q', wt, '-b', 'lane')
        code, out = run(retro, wt, 'demo-f1')  # an agent worktree resolves to its clone
        self.assertEqual(code, 0, out)
        self.assertRegex(out, '^' + re.escape(real) + r'/retro/\d{4}-\d\d-\d\d-\d{6}-demo-f1\.md\n$')
        with open(os.path.join(self.repo, '.git', 'info', 'exclude'), encoding='utf-8') as fh:
            self.assertEqual(fh.read().count('/retro/\n'), 1)
        code, out = run(retro, self.repo, 'a b')
        self.assertEqual(code, 1, out)
        self.assertIn('RETRO FAILED: label', out)
        plain = os.path.join(self.tmp, 'plain')  # outside git: the cwd
        os.makedirs(plain)
        code, out = run(retro, plain)
        self.assertEqual(code, 0, out)
        self.assertTrue(out.startswith(os.path.realpath(plain) + '/retro/'), out)

    # ---- agent_chat.sh

    def test_agent_chat_creates_numbered_files_and_appends_answers(self):
        chat_sh = os.path.join(SCRIPTS, 'agent_chat.sh')
        impl = os.path.join(self.tmp, 'impl')
        os.makedirs(impl)
        code, out = run(chat_sh, self.tmp, impl, 'ask', 'f1', 'demo-1', 'f1', 'which field?')
        self.assertEqual(code, 1, out)
        self.assertIn('AGENT_CHAT FAILED:', out)
        self.assertIn('does not exist (the orchestrator creates it in phase 1)', out)

        chat = os.path.join(os.path.realpath(impl), 'agent_chat')
        os.makedirs(chat)
        code, out = run(chat_sh, self.tmp, impl, 'ask', 'f1', 'demo-1', 'f1', 'which', 'field?')
        self.assertEqual((code, out), (0, os.path.join(chat, '01-f1-demo-1.md') + '\n'))
        code, out = run(chat_sh, self.tmp, impl, 'ask', 'f2', 'demo-3', 'qa', 'is this a bug?')
        self.assertEqual((code, out), (0, os.path.join(chat, '02-f2-demo-3.md') + '\n'))
        first = os.path.join(chat, '01-f1-demo-1.md')
        code, out = run(chat_sh, self.tmp, first, 'answer', 'enricher', 'other lanes: f2', 'use id, not name')
        self.assertEqual((code, out), (0, first + '\n'))

        date = r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ'
        with open(first, encoding='utf-8') as fh:
            lines = fh.read().splitlines()
        self.assertRegex(lines[0], rf'^# Chat 01 · f1 demo-1 · {date}$')
        self.assertEqual(lines[1:5], ['', '## Question (f1)', '', 'which field?'])
        self.assertEqual(lines[5], '')
        self.assertRegex(lines[6], rf'^## Answer \(enricher\) · impact: other lanes: f2 · {date}$')
        self.assertEqual(lines[7:], ['', 'use id, not name'])
        self.assertRegex(lines[0].rsplit(' · ', 1)[1], r'^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$')
        with open(os.path.join(chat, '02-f2-demo-3.md'), encoding='utf-8') as fh:
            self.assertRegex(fh.read(), rf'^# Chat 02 · f2 demo-3 · {date}\n\n## Question \(qa\)\n\nis this a bug\?\n$')

        code, out = run(chat_sh, self.tmp, os.path.join(chat, '09-x-y.md'), 'answer', 'enricher', 'item', 'ok')
        self.assertEqual(code, 1, out)
        self.assertIn('09-x-y.md does not exist', out)
        for args in ((), (impl,), (impl, 'ask', 'f1', 'demo-1', 'f1'), (first, 'answer', 'enricher', 'item'),
                     (impl, 'tell', 'f1', 'demo-1', 'f1', 'x')):
            code, out = run(chat_sh, self.tmp, *args)
            self.assertEqual(code, 2, args)
            self.assertIn('AGENT_CHAT FAILED: usage: agent_chat.sh', out)

    def test_agent_chat_parallel_asks_get_distinct_numbers_and_a_held_lock_fails(self):
        chat_sh = os.path.join(SCRIPTS, 'agent_chat.sh')
        impl = os.path.join(self.tmp, 'impl')
        chat = os.path.join(os.path.realpath(impl), 'agent_chat')
        os.makedirs(chat)
        procs = [subprocess.Popen(['bash', chat_sh, impl, 'ask', f'f{i}', f'demo-{i}', 'qa', 'q'], cwd=self.tmp,
                                  env=GIT_ENV, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
                 for i in range(1, 9)]
        for p in procs:
            out, _ = p.communicate()
            self.assertEqual(p.returncode, 0, out)
        self.assertEqual(sorted(name[:2] for name in os.listdir(chat)), [f'{i:02d}' for i in range(1, 9)])
        self.assertFalse(os.path.exists(os.path.join(chat, '.lock')))

        with open(os.path.join(chat, '.lock'), 'w', encoding='utf-8'):
            pass
        code, out = run(chat_sh, self.tmp, impl, 'ask', 'f9', 'demo-9', 'qa', 'q', WH_CHAT_LOCK_TRIES='2')
        self.assertEqual(code, 1, out)
        self.assertIn('AGENT_CHAT FAILED:', out)
        self.assertIn('.lock is held', out)
        self.assertEqual(len([n for n in os.listdir(chat) if n.endswith('.md')]), 8)
        self.assertTrue(os.path.isfile(os.path.join(chat, '.lock')))

    def test_retro_path_warns_when_check_ignore_fails(self):
        retro = os.path.join(ROOT, 'plugins', 'wh', 'skills', 'retro', 'scripts', 'retro_path.sh')
        real_git = shutil.which('git')
        bindir = os.path.join(self.tmp, 'bin')
        os.makedirs(bindir)
        fake = os.path.join(bindir, 'git')
        with open(fake, 'w', encoding='utf-8') as fh:  # exit 128 for check-ignore, the real git otherwise
            fh.write('#!/usr/bin/env bash\n'
                     'for a in "$@"; do [ "$a" = check-ignore ] && exit 128; done\n'
                     f'exec {real_git} "$@"\n')
        os.chmod(fake, 0o755)
        p = subprocess.run(['bash', retro], cwd=self.repo, capture_output=True, text=True,
                           env=dict(GIT_ENV, PATH=bindir + os.pathsep + os.environ.get('PATH', '')))
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        real = os.path.realpath(self.repo)
        self.assertRegex(p.stdout, '^' + re.escape(real) + r'/retro/\d{4}-\d\d-\d\d-\d{6}\.md\n$')
        self.assertIn('git check-ignore failed (exit 128)', p.stderr)
        exclude = os.path.join(self.repo, '.git', 'info', 'exclude')
        lines = []
        if os.path.exists(exclude):
            with open(exclude, encoding='utf-8') as fh:
                lines = fh.read().splitlines()
        self.assertNotIn('/retro/', lines)

    def test_impl_env_lists_open_impl_prs(self):
        self.bare_remote()
        bindir = os.path.join(self.tmp, 'bin')
        os.makedirs(bindir)
        fake = os.path.join(bindir, 'gh')
        calls = os.path.join(self.tmp, 'gh-calls')

        def fake_gh(pr_list):
            with open(fake, 'w', encoding='utf-8') as fh:
                fh.write('#!/usr/bin/env bash\n'
                         '[ "$1 $2" = "repo view" ] && exit 0\n'
                         f'if [ "$1 $2" = "pr list" ]; then printf \'%s\\n\' "$*" >> {calls}; {pr_list}; fi\n'
                         'exit 1\n')
            os.chmod(fake, 0o755)

        path = bindir + ':/usr/bin:/bin'
        fake_gh("printf '12 impl/site\\n15 impl/other\\n'; exit 0")  # what the real one prints after the jq filter
        code, out = run(ENV, self.repo, 'demo', '--no-pull', PATH=path)
        self.assertEqual(code, 0, out)
        lines = out.splitlines()
        i = lines.index('PR_MODE=github')
        self.assertEqual(lines[i + 1:i + 3], ['OPEN_PR=12 impl/site', 'OPEN_PR=15 impl/other'])
        self.assertEqual(len([l for l in lines if l.startswith('OPEN_PR=')]), 2)
        with open(os.path.join(self.repo, '.impl', 'demo', 'env'), encoding='utf-8') as fh:
            self.assertEqual(fh.read(), out.replace('ENV OK\n', ''))
        with open(calls, encoding='utf-8') as fh:
            call = fh.read()
        self.assertIn('--state open', call)
        self.assertIn('startswith("impl/")', call)  # the filter on impl/ heads is in the call

        fake_gh('exit 1')  # a failing gh pr list: no line, never ENV FAILED
        code, out = run(ENV, self.repo, 'demo', '--no-pull', PATH=path)
        self.assertEqual(code, 0, out)
        self.assertIn('PR_MODE=github\n', out)
        self.assertNotIn('OPEN_PR=', out)
        self.assertTrue(out.endswith('ENV OK\n'), out)

    def test_impl_env_leaves_out_the_pull_request_of_its_own_run(self):
        self.bare_remote()
        bindir = os.path.join(self.tmp, 'bin')
        os.makedirs(bindir)
        fake = os.path.join(bindir, 'gh')

        def fake_gh(pr_list):
            with open(fake, 'w', encoding='utf-8') as fh:
                fh.write('#!/usr/bin/env bash\n'
                         '[ "$1 $2" = "repo view" ] && exit 0\n'
                         f'if [ "$1 $2" = "pr list" ]; then {pr_list}; fi\n'
                         'exit 1\n')
            os.chmod(fake, 0o755)

        path = bindir + ':/usr/bin:/bin'
        fake_gh("printf '12 impl/demo\\n15 impl/other\\n'; exit 0")  # what the real one prints after the jq filter
        code, out = run(ENV, self.repo, 'demo', '--no-pull', PATH=path)
        self.assertEqual(code, 0, out)
        lines = out.splitlines()
        i = lines.index('PR_MODE=github')
        self.assertEqual(lines[i + 1], 'OPEN_PR=15 impl/other')
        self.assertEqual([l for l in lines if l.startswith('OPEN_PR=')], ['OPEN_PR=15 impl/other'])
        with open(os.path.join(self.repo, '.impl', 'demo', 'env'), encoding='utf-8') as fh:
            self.assertEqual(fh.read(), out.replace('ENV OK\n', ''))

        fake_gh("printf '12 impl/demo\\n'; exit 0")  # only the run's own pull request: no line
        code, out = run(ENV, self.repo, 'demo', '--no-pull', PATH=path)
        self.assertEqual(code, 0, out)
        self.assertIn('PR_MODE=github\n', out)
        self.assertNotIn('OPEN_PR=', out)
        self.assertTrue(out.endswith('ENV OK\n'), out)

    def test_scope_reads_labels_only_at_the_start_of_a_header_line(self):
        lane = self.lane('# f · demo · wave W1\n'
                         'Context: the rules, see Union: rules in `rules/a.md`.\n'
                         'Owns: `src/*`.\n'
                         'May touch the minimum of: `other/*`.\n'
                         'Pair: the May touch of `pair/b.md`.\n'
                         '## demo-1 · item · internal\n')
        for f in ('src/a.txt', 'rules/a.md', 'other/b.txt', 'pair/b.md'):
            self.write(f)
        self.commit_all()
        code, out = run(SCOPE, self.repo, '--classify', lane, self.base)
        self.assertEqual(code, 0, out)
        self.assertEqual(sorted(out.splitlines()),
                         ['MAY: other/b.txt', 'OUTSIDE: pair/b.md', 'OUTSIDE: rules/a.md', 'OWN: src/a.txt'])

    def test_scope_names_an_outside_path_cited_below_the_header(self):
        lane = self.lane('# f · demo · wave W1\n'
                         'Context: the rules of `rules/a.md`.\n'
                         'Owns: `src/*`.\n'
                         '## demo-1 · item · internal\n'
                         'Also edit `docs/guide.md`.\n'
                         '## Orchestrator note\n'
                         'And `notes/`.\n')
        for f in ('src/a.txt', 'docs/guide.md', 'notes/n.md', 'rules/a.md', 'stray.txt'):
            self.write(f)
        self.commit_all()
        code, out = run(SCOPE, self.repo, lane, self.base)
        self.assertEqual(code, 1, out)
        self.assertEqual(sorted(out.splitlines()), [
            'OUTSIDE: docs/guide.md (cited below the header: move it to the May touch line)',
            'OUTSIDE: notes/n.md (cited below the header: move it to the May touch line)',
            'OUTSIDE: rules/a.md',  # cited only in the header's prose
            'OUTSIDE: stray.txt'])
        code, out = run(SCOPE, self.repo, '--classify', lane, self.base)
        self.assertIn('OUTSIDE: docs/guide.md\n', out)  # --classify keeps its format

    def test_every_runnable_script_is_executable_in_the_index(self):
        try:
            p = subprocess.run(['git', 'ls-files', '-s', '--', 'plugins/wh/skills'], cwd=ROOT,
                               capture_output=True, text=True)
        except OSError:
            self.skipTest('git is not installed')
        if p.returncode != 0:
            self.skipTest('the tests do not run inside a git checkout')
        script = re.compile(r'^plugins/wh/skills/[^/]+/scripts/[^/]+\.sh$')
        modes = {}
        for line in p.stdout.splitlines():
            meta, path = line.split('\t', 1)
            if script.match(path) and not path.endswith('/lane_scope_lib.sh'):  # the lib is sourced, never run
                modes[path] = meta.split()[0]
        self.assertTrue(modes, p.stdout)
        self.assertEqual({path: mode for path, mode in modes.items() if mode != '100755'}, {})

    def test_scripts_that_need_bash_4_say_so(self):
        bash4 = re.compile(r'\b(mapfile|readarray)\b|\bdeclare\s+-[A-Za-z]*A'
                           r'|\$\{[#!]?[A-Za-z_][A-Za-z0-9_]*(\[[^]]*\])?(\^\^|,,|\^|,)')
        skills = os.path.join(ROOT, 'plugins', 'wh', 'skills')
        checked = 0
        for skill in sorted(os.listdir(skills)):
            folder = os.path.join(skills, skill, 'scripts')
            if not os.path.isdir(folder):
                continue
            for name in sorted(os.listdir(folder)):
                if not name.endswith('.sh'):
                    continue
                with open(os.path.join(folder, name), encoding='utf-8') as fh:
                    code = fh.read().splitlines()
                uses = [i for i, l in enumerate(code) if not l.lstrip().startswith('#') and bash4.search(l)]
                if not uses:
                    continue
                checked += 1
                checks = [i for i, l in enumerate(code) if 'BASH_VERSINFO' in l and not l.lstrip().startswith('#')]
                self.assertTrue(checks and checks[0] < uses[0],
                                '%s/%s: bash 4 feature on line %d with no BASH_VERSINFO check above it'
                                % (skill, name, uses[0] + 1))
        self.assertGreaterEqual(checked, 3)  # scope.sh, plan_lint.sh, intake.sh at least

    def test_intake_leaves_blocked_files_out_and_lists_them(self):
        intake = os.path.join(SCRIPTS, 'intake.sh')
        self.write('pending/P-001-alpha.md', '---\nid: P-001\nstatus: open\n---\n')
        self.write('pending/P-002-beta.md', '---\nid: P-002\nstatus: open\nblocked: the owner\'s API key\n---\n')
        self.write('pending/P-003-gamma.md', '---\nid: P-003\nstatus: open\nblocked:\n---\n')  # no text: not blocked
        pend = os.path.join(os.path.realpath(self.repo), 'pending')
        alpha, beta, gamma = (os.path.join(pend, n) for n in ('P-001-alpha.md', 'P-002-beta.md', 'P-003-gamma.md'))

        code, out = run(intake, self.tmp, self.repo)
        self.assertEqual(code, 0, out)
        lines = out.splitlines()
        self.assertIn('PENDING=%s %s' % (alpha, gamma), lines)
        i = lines.index('SLUG=pending-001-003')
        self.assertEqual(lines[i + 1], 'BLOCKED=' + beta)
        self.assertEqual(lines[-1], 'INTAKE OK')

        code, out = run(intake, self.tmp, self.repo, 'P-002')
        self.assertEqual(code, 0, out)
        self.assertIn('PENDING=%s\n' % beta, out)  # named, taken even when blocked
        self.assertNotIn('BLOCKED=', out)

        os.remove(alpha)
        os.remove(gamma)
        code, out = run(intake, self.tmp, self.repo)
        self.assertEqual(code, 1, out)
        self.assertEqual(out, 'INTAKE FAILED: no open pending file in %s that is not blocked\n' % pend)

    def test_intake_prints_large_above_fifteen_files(self):
        intake = os.path.join(SCRIPTS, 'intake.sh')
        for n in range(1, 16):
            self.write('pending/P-%03d-item.md' % n, '---\nid: P-%03d\nstatus: open\n---\n' % n)
        code, out = run(intake, self.tmp, self.repo)
        self.assertEqual(code, 0, out)
        self.assertNotIn('LARGE=', out)  # 15 files: not large

        self.write('pending/P-016-item.md', '---\nid: P-016\nstatus: open\n---\n')
        code, out = run(intake, self.tmp, self.repo)
        self.assertEqual(code, 0, out)
        lines = out.splitlines()
        self.assertEqual(lines[-2:], ['LARGE=16', 'INTAKE OK'])
        self.assertEqual(len([l for l in lines if l.startswith('PENDING=')][0].split()), 16)  # still every file

        code, out = run(intake, self.tmp, self.repo, 'all')  # an "all" word is the no-argument call
        self.assertIn('LARGE=16\n', out)

        code, out = run(intake, self.tmp, self.repo, *('P-%03d' % n for n in range(1, 17)))
        self.assertEqual(code, 0, out)
        self.assertIn('INTAKE=file\n', out)
        self.assertNotIn('LARGE=', out)  # named by id: no line

        for n in (17, 18):
            self.write('pending/P-%03d-item.md' % n, '---\nid: P-%03d\nstatus: open\nblocked: the owner\n---\n' % n)
        code, out = run(intake, self.tmp, self.repo)
        self.assertEqual(code, 0, out)
        lines = out.splitlines()
        self.assertTrue(lines[-3].startswith('BLOCKED='), out)
        self.assertEqual(lines[-2:], ['LARGE=16', 'INTAKE OK'])  # the taken files only

    def test_impl_env_names_the_changed_paths_and_drops_the_base_pull_request(self):
        self.bare_remote()
        for n in range(1, 13):
            self.write('dirty-%02d.txt' % n)
        code, out = run(ENV, self.repo, 'demo', '--no-pull', PATH='/usr/bin:/bin')
        self.assertEqual(code, 1, out)
        lines = out.splitlines()
        self.assertEqual(lines[0], 'ENV FAILED: clone has local changes (git status)')
        self.assertEqual(lines[1:11], ['?? dirty-%02d.txt' % n for n in range(1, 11)])
        self.assertEqual(lines[11:], ['… 2 more'])
        self.assertFalse(os.path.exists(os.path.join(self.repo, '.impl')))
        for n in range(1, 13):
            os.remove(os.path.join(self.repo, 'dirty-%02d.txt' % n))

        git(self.repo, 'switch', '-q', '-c', 'impl/base')
        git(self.repo, 'push', '-q', 'origin', 'impl/base')
        bindir = os.path.join(self.tmp, 'bin')
        os.makedirs(bindir)
        fake = os.path.join(bindir, 'gh')
        with open(fake, 'w', encoding='utf-8') as fh:
            fh.write('#!/usr/bin/env bash\n'
                     '[ "$1 $2" = "repo view" ] && exit 0\n'
                     'if [ "$1 $2" = "pr list" ]; then printf \'7 impl/base\\n9 impl/other\\n\'; exit 0; fi\n'
                     'exit 1\n')
        os.chmod(fake, 0o755)
        code, out = run(ENV, self.repo, 'demo', '--no-pull', '--main', 'impl/base', PATH=bindir + ':/usr/bin:/bin')
        self.assertEqual(code, 0, out)
        self.assertEqual([l for l in out.splitlines() if l.startswith('OPEN_PR=')], ['OPEN_PR=9 impl/other'])

    def test_cleanup_worktrees_says_what_a_kept_worktree_holds_and_removes_a_merged_one(self):
        def worktree(name, start='main'):
            path = os.path.join(self.tmp, name)
            git(self.repo, 'worktree', 'add', '-q', '-b', name, path, start)
            return path

        def commit_in(path, name):
            with open(os.path.join(path, name + '.txt'), 'w') as fh:
                fh.write(name)
            git(path, 'add', '-A')
            git(path, 'commit', '-q', '-m', name)

        merged = worktree('merged')  # side branch merged with --no-ff: removed
        commit_in(merged, 'merged')
        git(self.repo, 'merge', '-q', '--no-ff', 'merged', '-m', 'merge merged')
        locked = worktree('locked')  # the same, locked: kept
        commit_in(locked, 'locked')
        git(self.repo, 'merge', '-q', '--no-ff', 'locked', '-m', 'merge locked')
        git(self.repo, 'worktree', 'lock', locked)
        fresh = worktree('fresh')  # created from main with no commit, main moves on: kept
        ff = worktree('ff')  # merged by fast-forward: on the first-parent line, kept
        commit_in(ff, 'ff')
        git(self.repo, 'merge', '-q', '--ff-only', 'ff')
        local = worktree('local')  # a commit of its own, nowhere else: kept
        commit_in(local, 'local')
        untracked = worktree('untracked')  # merged, with an untracked file: kept
        commit_in(untracked, 'untracked')
        git(self.repo, 'merge', '-q', '--no-ff', 'untracked', '-m', 'merge untracked')
        with open(os.path.join(untracked, 'new.txt'), 'w') as fh:
            fh.write('x')
        ignored = worktree('ignored')  # merged, clean, holding a gitignored file: kept (remove would delete it)
        with open(os.path.join(ignored, '.gitignore'), 'w') as fh:
            fh.write('.env\n')
        commit_in(ignored, 'ignored')
        git(self.repo, 'merge', '-q', '--no-ff', 'ignored', '-m', 'merge ignored')
        with open(os.path.join(ignored, '.env'), 'w') as fh:
            fh.write('SECRET=local\n')
        remote = os.path.join(self.tmp, 'remote.git')  # pushed and not merged: kept
        git(self.tmp, 'init', '-q', '--bare', remote)
        git(self.repo, 'remote', 'add', 'origin', remote)
        pushed = worktree('pushed')
        commit_in(pushed, 'pushed')
        git(self.repo, 'push', '-q', 'origin', 'pushed')
        detached = os.path.join(self.tmp, 'detached')
        git(self.repo, 'worktree', 'add', '-q', '--detach', detached, 'merged')
        commit_in(self.repo, 'main-moves')  # main moves on past fresh

        kept = ['KEPT: %s (locked)' % locked,
                'KEPT: %s (fresh)' % fresh,
                'KEPT: %s (ff)' % ff,
                'KEPT: %s (local) · 1 commit(s) in neither main nor a remote' % local,
                'KEPT: %s (untracked) · local changes' % untracked,
                'KEPT: %s (ignored) · ignored files' % ignored,
                'KEPT: %s (pushed) · pushed, not merged into main' % pushed,
                'KEPT: %s (detached)' % detached]
        code, out = run(CLEANUP, self.tmp, self.repo, 'demo', '--dry-run')
        self.assertEqual(code, 0, out)
        lines = out.splitlines()
        self.assertIn('WOULD REMOVE: %s (merged) · clean, merged into main' % merged, lines)
        for line in kept:
            self.assertIn(line, lines)
        self.assertEqual(lines[-1], 'CLEANUP OK: 0 worktree(s) removed')
        self.assertTrue(os.path.isdir(merged))

        code, out = run(CLEANUP, self.tmp, self.repo, 'demo')
        self.assertEqual(code, 0, out)
        lines = out.splitlines()
        self.assertIn('REMOVED: %s (merged) · clean, merged into main' % merged, lines)
        for line in kept:
            self.assertIn(line, lines)
        self.assertEqual(lines[-1], 'CLEANUP OK: 1 worktree(s) removed')
        self.assertFalse(os.path.exists(merged))
        self.assertEqual(git(self.repo, 'branch', '--list', 'merged'), 'merged')  # the branch stays
        for path in (locked, fresh, ff, local, untracked, ignored, pushed, detached):
            self.assertTrue(os.path.isdir(path), path)
        self.assertTrue(os.path.isfile(os.path.join(ignored, '.env')))
        porcelain = git(self.repo, 'worktree', 'list', '--porcelain').splitlines()
        self.assertTrue([l for l in porcelain if l == 'locked' or l.startswith('locked ')], porcelain)  # never unlocked


if __name__ == '__main__':
    unittest.main()
