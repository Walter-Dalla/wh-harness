"""Tests for plan_state.sh and for the plan detection of intake.sh, against a temporary repository.

    python3 -m unittest tests.test_plan_state
"""
import os
import time
import unittest

import tests.test_scripts as ts
from tests.test_scripts import git, run

PLAN_STATE = os.path.join(ts.SCRIPTS, 'plan_state.sh')
INTAKE = os.path.join(ts.SCRIPTS, 'intake.sh')
OPEN = '---\nid: %s\nstatus: open\n---\n'


class PlanStateTest(unittest.TestCase):
    setUp_repo = ts.ScriptsTest.setUp
    tearDown = ts.ScriptsTest.tearDown
    write = ts.ScriptsTest.write
    commit_all = ts.ScriptsTest.commit_all

    def setUp(self):
        self.setUp_repo()
        self.root = os.path.realpath(self.repo)
        with open(os.path.join(self.repo, '.git', 'info', 'exclude'), 'a', encoding='utf-8') as fh:
            fh.write('.impl/\n/pending/\n')
        self.write('src/a.py')
        self.write('src/b.py')
        self.commit_all('code')
        self.pend = {}
        for pid, name in (('P-001', 'alpha'), ('P-002', 'beta'), ('P-003', 'gamma')):
            rel = 'pending/%s-%s.md' % (pid, name)
            self.write(rel, OPEN % pid)
            self.pend[pid] = os.path.join(self.root, rel)

    def plan(self, slug, *ids, text='| demo-1 | item | `src/a.py` (`f`) | internal | `true` |\n'):
        """What /wh:plan leaves: env, ANALYSIS.md, PLAN.md, then the marker."""
        self.write('.impl/%s/env' % slug, 'MAIN=main\nBASE=%s\n' % git(self.repo, 'rev-parse', 'main'))
        self.write('.impl/%s/ANALYSIS.md' % slug, 'analysis\n')
        self.write('.impl/%s/PLAN.md' % slug, text)
        return run(PLAN_STATE, self.tmp, 'mark', self.repo, slug, *[self.pend[i] for i in ids])

    def facts(self, *args):
        code, out = run(INTAKE, self.tmp, self.repo, *args)
        self.assertEqual((code, out.splitlines()[-1]), (0, 'INTAKE OK'), out)
        return dict(l.split('=', 1) for l in out.splitlines() if '=' in l)

    def marker(self, slug):
        return os.path.join(self.root, '.impl', slug, 'consolidated')

    # ---- plan_state.sh

    def test_mark_writes_the_marker_and_needs_the_plan(self):
        os.makedirs(os.path.join(self.repo, '.impl', 'demo'))
        code, out = run(PLAN_STATE, self.tmp, 'mark', self.repo, 'demo', self.pend['P-001'])
        self.assertEqual((code, 'PLAN_STATE FAILED: no ' in out), (1, True), out)  # no ANALYSIS.md yet
        code, out = self.plan('demo', 'P-002', 'P-001')
        self.assertEqual((code, out.splitlines()[-1]), (0, 'PLAN MARKED'), out)
        with open(self.marker('demo'), encoding='utf-8') as fh:
            env = dict(l.rstrip('\n').split('=', 1) for l in fh)
        self.assertEqual(env['SLUG'], 'demo')
        self.assertEqual(env['BASE'], git(self.repo, 'rev-parse', 'main'))
        self.assertEqual(env['PENDING_DIR'], os.path.join(self.root, 'pending'))
        self.assertEqual(env['PENDING'], '%s %s' % (self.pend['P-001'], self.pend['P-002']))  # sorted
        code, out = run(PLAN_STATE, self.tmp, 'mark', self.repo, 'demo', os.path.join(self.root, 'pending', 'P-404.md'))
        self.assertEqual((code, 'no pending file' in out), (1, True), out)
        self.assertEqual(run(PLAN_STATE, self.tmp, 'mark', self.repo, 'demo')[0], 2)  # no pending file named
        self.assertEqual(run(PLAN_STATE, self.tmp, 'mark', self.repo, 'missing', self.pend['P-001'])[0], 1)
        self.assertEqual(git(self.repo, 'status', '--porcelain'), '')  # nothing of it shows up in git

    def test_mark_supersedes_a_plan_that_shares_a_pending_file(self):
        self.plan('first', 'P-001', 'P-002')
        self.plan('apart', 'P-003')
        code, out = self.plan('second', 'P-002')
        self.assertEqual(code, 0, out)
        self.assertIn('SUPERSEDED=first\n', out)
        self.assertNotIn('SUPERSEDED=apart', out)
        self.assertFalse(os.path.exists(self.marker('first')))
        self.assertTrue(os.path.exists(self.marker('apart')))
        code, out = self.plan('second', 'P-002')  # marking again never supersedes itself
        self.assertEqual((code, 'SUPERSEDED' in out), (0, False), out)

    def test_clear_removes_the_old_plan_and_keeps_the_board(self):
        self.plan('demo', 'P-001')
        self.write('.impl/demo/api.md', 'lane\n')
        self.write('.impl/demo/BOARD.md', '')
        self.write('.impl/demo/qa/final.md', 'qa\n')
        self.assertEqual(run(PLAN_STATE, self.tmp, 'clear', self.repo, 'demo'), (0, 'PLAN CLEARED: 4 file(s)\n'))
        self.assertEqual(sorted(os.listdir(os.path.join(self.repo, '.impl', 'demo'))), ['BOARD.md', 'env', 'qa'])
        self.assertEqual(run(PLAN_STATE, self.tmp, 'clear', self.repo, 'demo'), (0, 'PLAN CLEARED: 0 file(s)\n'))

    def test_check_fresh_until_a_plan_file_or_a_pending_file_changes(self):
        self.plan('demo', 'P-001')
        code, out = run(PLAN_STATE, self.tmp, 'check', self.repo, 'demo')
        self.assertEqual((code, out.startswith('PLAN FRESH: base ')), (0, True), out)
        self.write('src/b.py', 'changed\n')  # a file the plan does not name
        self.commit_all('other')
        code, out = run(PLAN_STATE, self.tmp, 'check', self.repo, 'demo')
        self.assertEqual((code, 'PLAN FRESH: main moved 1 commit(s)' in out), (0, True), out)
        self.write('src/a.py', 'changed\n')  # the file of demo-1
        self.commit_all('same file')
        code, out = run(PLAN_STATE, self.tmp, 'check', self.repo, 'demo')
        self.assertEqual(code, 3, out)
        self.assertEqual(out.splitlines()[0], 'MOVED=src/a.py')
        self.assertIn('PLAN STALE: 0 pending file(s) edited after the plan, 1 file(s)', out)
        self.plan('demo', 'P-001')  # marked again after the refresh: the base is the new tip
        self.assertEqual(run(PLAN_STATE, self.tmp, 'check', self.repo, 'demo')[0], 0)
        later = time.time() + 5
        os.utime(self.pend['P-001'], (later, later))  # the owner added to the item after the plan
        code, out = run(PLAN_STATE, self.tmp, 'check', self.repo, 'demo')
        self.assertEqual((code, out.splitlines()[0]), (3, 'EDITED=' + self.pend['P-001']), out)

    def test_check_stale_on_an_unknown_base_and_failed_without_a_marker(self):
        self.plan('demo', 'P-001')
        with open(self.marker('demo'), encoding='utf-8') as fh:
            text = fh.read()
        with open(self.marker('demo'), 'w', encoding='utf-8') as fh:
            fh.write(text.replace(git(self.repo, 'rev-parse', 'main'), '0' * 40))
        code, out = run(PLAN_STATE, self.tmp, 'check', self.repo, 'demo')
        self.assertEqual((code, out), (3, 'PLAN STALE: base 0000000 is not in this clone\n'))
        os.remove(self.marker('demo'))
        code, out = run(PLAN_STATE, self.tmp, 'check', self.repo, 'demo')
        self.assertEqual((code, 'PLAN_STATE FAILED: no ' in out), (1, True), out)
        self.assertEqual(run(PLAN_STATE, self.tmp, 'check', self.repo, 'Bad Slug')[0], 1)
        self.assertEqual(run(PLAN_STATE, self.tmp, 'sync', self.repo, 'demo')[0], 2)

    # ---- intake.sh, plan detection

    def test_intake_without_a_plan_is_unchanged(self):
        env = self.facts()
        self.assertEqual((env['INTAKE'], env['SLUG']), ('file', 'pending-001-003'))
        self.assertNotIn('UNPLANNED', env)

    def test_intake_no_argument_takes_the_oldest_plan(self):
        self.plan('first', 'P-001', 'P-002')
        env = self.facts()
        self.assertEqual((env['INTAKE'], env['SLUG']), ('plan', 'first'))
        self.assertEqual(env['PENDING'], '%s %s' % (self.pend['P-001'], self.pend['P-002']))
        self.assertEqual((env['UNPLANNED'], env['OTHER_PLANS']), (self.pend['P-003'], ''))
        self.assertEqual(self.facts('todas', 'as', 'pendências')['INTAKE'], 'plan')  # "all" in words
        self.plan('second', 'P-003')
        with open(self.marker('second'), encoding='utf-8') as fh:
            text = fh.read()
        with open(self.marker('second'), 'w', encoding='utf-8') as fh:  # consolidated before `first`
            fh.write('\n'.join('DATE=2000-01-01T00:00:00Z' if l.startswith('DATE=') else l for l in text.splitlines()) + '\n')
        env = self.facts()
        self.assertEqual((env['SLUG'], env['PENDING']), ('second', self.pend['P-003']))
        self.assertEqual((env['UNPLANNED'], env['OTHER_PLANS']), ('', 'first'))

    def test_intake_with_ids_takes_only_the_plan_of_exactly_those_files(self):
        self.plan('first', 'P-001', 'P-002')
        env = self.facts('P-002', 'P-001')
        self.assertEqual((env['INTAKE'], env['SLUG'], env['UNPLANNED']), ('plan', 'first', ''))
        env = self.facts('P-001')  # a part of the plan is a new task
        self.assertEqual((env['INTAKE'], env['SLUG']), ('file', 'alpha'))
        env = self.facts('P-001', 'P-002', 'P-003')
        self.assertEqual((env['INTAKE'], env['SLUG']), ('file', 'pending-001-003'))
        env = self.facts('P-001', 'and', 'more')  # raw text never resumes a plan
        self.assertEqual(env['INTAKE'], 'raw')

    def test_intake_ignores_a_plan_on_request_or_when_it_no_longer_stands(self):
        self.plan('first', 'P-001', 'P-002')
        env = self.facts('--no-plan')
        self.assertEqual((env['INTAKE'], env['SLUG']), ('file', 'pending-001-003'))
        self.write('docs/backlog/P-001-alpha.md', OPEN % 'P-001')
        code, out = run(INTAKE, self.tmp, self.repo, '--dir', 'docs/backlog', '--no-plan', 'P-001')
        self.assertEqual((code, 'INTAKE=file' in out), (0, True), out)
        code, out = run(INTAKE, self.tmp, self.repo, '--dir', 'docs/backlog')  # the plan is of another folder
        self.assertEqual((code, 'INTAKE=file' in out), (0, True), out)
        done = os.path.join(self.root, 'pending', 'done')
        os.makedirs(done)
        os.rename(self.pend['P-002'], os.path.join(done, 'P-002-beta.md'))  # one of its files landed
        env = self.facts()
        self.assertEqual((env['INTAKE'], env['PENDING']), ('file', '%s %s' % (self.pend['P-001'], self.pend['P-003'])))
        self.plan('solo', 'P-003')
        os.remove(os.path.join(self.root, '.impl', 'solo', 'PLAN.md'))  # a marker without its plan
        self.assertEqual(self.facts()['INTAKE'], 'file')


if __name__ == '__main__':
    unittest.main()
