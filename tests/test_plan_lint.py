"""Tests for plan_lint.sh against a temporary repository with lane files in .impl/demo/.

    python3 -m unittest tests.test_plan_lint
"""
import os
import subprocess
import unittest

import tests.test_scripts as ts
from tests.test_scripts import git, run

PLAN_LINT = os.path.join(ts.SCRIPTS, 'plan_lint.sh')
LIB = os.path.join(ts.SCRIPTS, 'lane_scope_lib.sh')
KIND = 'Kind: simple · fixture.\n'

LANE = """# %s · demo · wave W%d · port — · 1 items · 1 files
Context: x.
Owns: %s. May touch the minimum of: %s. Union: %s.
Pair: —.
Kind: simple · fixture.
## demo-1 · item · internal
Item text that cites `src/a.c` without counting.
"""


class PlanLintTest(unittest.TestCase):
    setUp_repo = ts.ScriptsTest.setUp
    tearDown = ts.ScriptsTest.tearDown
    write = ts.ScriptsTest.write
    commit_all = ts.ScriptsTest.commit_all

    def setUp(self):
        self.setUp_repo()
        with open(os.path.join(self.repo, '.git', 'info', 'exclude'), 'a', encoding='utf-8') as fh:
            fh.write('.impl/\n')
        os.makedirs(os.path.join(self.repo, '.impl', 'demo'))

    def lane(self, name, owns, wave=1, may='—', union='—'):
        self.write('.impl/demo/%s.md' % name, LANE % (name, wave, owns, may, union))

    def track(self, *rels):
        for rel in rels:
            self.write(rel)
        self.commit_all()

    def lint(self):
        return run(PLAN_LINT, self.repo, self.repo, 'demo')

    def test_glob_against_tracked_file(self):
        self.track('src/a.c', 'other/b.c')
        self.lane('a', '`src/*`')
        self.lane('b', '`src/a.c`')
        code, out = self.lint()
        self.assertEqual(code, 1, out)
        self.assertEqual(out.splitlines(), ['OVERLAP: W1 · a · b · src/a.c', 'PLAN LINT FAILED: 1 overlap(s)'])

    def test_folder_against_file_unless_union_of_both(self):
        self.track('docs/MANUAL.md', 'docs/other.md')
        self.lane('a', '`docs/`')
        self.lane('b', '`docs/MANUAL.md`')
        code, out = self.lint()
        self.assertEqual(code, 1, out)
        self.assertEqual(out.splitlines(), ['OVERLAP: W1 · a · b · docs/MANUAL.md', 'PLAN LINT FAILED: 1 overlap(s)'])
        self.lane('a', '`docs/`', union='`docs/MANUAL.md`')
        self.lane('b', '`docs/MANUAL.md`', union='`docs/MANUAL.md`')
        code, out = self.lint()
        self.assertEqual(code, 0, out)
        self.assertEqual(out.splitlines(), ['PLAN LINT OK: 2 lane(s) in 1 wave(s)'])

    def test_union_of_one_lane_only_is_still_an_overlap(self):
        self.track('docs/MANUAL.md')
        self.lane('a', '`docs/`', union='`docs/MANUAL.md`')
        self.lane('b', '`docs/MANUAL.md`')
        code, out = self.lint()
        self.assertEqual(code, 1, out)

    def test_globs_with_nothing_tracked_list_the_token(self):
        self.track('src/a.c')
        self.lane('a', '`new/*`')
        self.lane('b', '`new/*.c`')
        code, out = self.lint()
        self.assertEqual(code, 1, out)
        self.assertEqual(out.splitlines(), ['OVERLAP: W1 · a · b · new/*.c', 'PLAN LINT FAILED: 1 overlap(s)'])

    def test_same_file_in_two_waves_is_no_overlap(self):
        self.track('src/a.c')
        self.lane('a', '`src/a.c`', wave=1)
        self.lane('b', '`src/a.c`', wave=2)
        code, out = self.lint()
        self.assertEqual(code, 0, out)
        self.assertEqual(out.splitlines(), ['PLAN LINT OK: 2 lane(s) in 2 wave(s)'])

    def test_same_literal_path_twice_in_one_wave(self):
        self.track('src/a.c')
        self.lane('b', '`lib/new.c` `src/x.c`')
        self.lane('a', '`lib/new.c`')
        self.lane('c', '`other/*`', wave=2)
        code, out = self.lint()
        self.assertEqual(code, 1, out)
        self.assertEqual(out.splitlines()[0], 'OVERLAP: W1 · a · b · lib/new.c')
        self.assertEqual(out.splitlines()[-1], 'PLAN LINT FAILED: 1 overlap(s)')
        self.assertEqual(len(out.splitlines()), 2, out)

    def test_shared_may_touch_is_not_compared(self):
        self.track('src/a.c', 'shared/x.c')
        self.lane('a', '`src/*`', may='`shared/x.c`')
        self.lane('b', '`lib/*`', may='`shared/x.c`')
        code, out = self.lint()
        self.assertEqual(code, 0, out)
        self.assertEqual(out.splitlines(), ['PLAN LINT OK: 2 lane(s) in 1 wave(s)'])

    def test_no_lane_file(self):
        self.write('.impl/demo/PLAN.md', '# Plan title · 2026-01-01\n\nLane a · wave W1 · owns `src/*`.\n')
        self.write('.impl/demo/BOARD.md', '2026-01-01T00:00:00Z | orchestrator | WAVE | W1 base x\n')
        self.write('.impl/demo/wave-W2.md', '# WAVE W2 · demo · base x · tip y\n')
        code, out = self.lint()
        self.assertEqual(code, 0, out)
        self.assertEqual(out, 'PLAN LINT OK: 0 lane(s) in 0 wave(s)\n')

    def test_lane_without_owns_path(self):
        self.lane('a', 'nothing in backticks')
        code, out = self.lint()
        self.assertEqual(code, 2, out)
        self.assertTrue(out.startswith('PLAN_LINT FAILED: '), out)
        self.assertIn("'Owns:'", out)

    def test_missing_folder(self):
        code, out = run(PLAN_LINT, self.repo, self.repo, 'other')
        self.assertEqual(code, 2, out)
        self.assertTrue(out.startswith('PLAN_LINT FAILED: '), out)

    def test_bad_call(self):
        code, out = run(PLAN_LINT, self.repo, self.repo)
        self.assertEqual(code, 2, out)
        self.assertTrue(out.startswith('PLAN_LINT FAILED: '), out)

    def test_not_a_git_repository(self):
        plain = os.path.join(self.tmp, 'plain')
        os.makedirs(os.path.join(plain, '.impl', 'demo'))
        code, out = run(PLAN_LINT, self.tmp, plain, 'demo')
        self.assertEqual(code, 2, out)
        self.assertTrue(out.startswith('PLAN_LINT FAILED: '), out)

    def test_cap_of_ten_lines_per_pair(self):
        self.track(*['src/f%02d.c' % i for i in range(11)])
        self.lane('a', '`src/*`')
        self.lane('b', '`src/*.c`')
        code, out = self.lint()
        self.assertEqual(code, 1, out)
        lines = out.splitlines()
        self.assertEqual(lines[:10], ['OVERLAP: W1 · a · b · src/f%02d.c' % i for i in range(10)])
        self.assertEqual(lines[10:], ['OVERLAP: W1 · a · b · … 1 more', 'PLAN LINT FAILED: 11 overlap(s)'])

    def big_lane(self, owns, items, exception='', kind=KIND):
        text = '# big · demo · wave W1 · port — · %d items\nContext: x.\n%sOwns: %s. Union: —.\n%s' % (
            items, exception, owns, kind)
        text += ''.join('## demo-%d · item · internal\nText.\n' % i for i in range(1, items + 1))
        text += '```\n## demo-99 · fenced, not an item\n```\n## demo-notes\n'
        self.write('.impl/demo/big.md', text)

    def test_ceiling_fails_without_an_exception_line(self):
        self.track(*['big/f%02d.c' % i for i in range(16)])
        self.big_lane('`src/new.c`', 6)
        code, out = self.lint()
        self.assertEqual((code, out), (0, 'PLAN LINT OK: 1 lane(s) in 1 wave(s)\n'))  # 6 items is the ceiling
        self.big_lane('`src/new.c`', 7)
        code, out = self.lint()
        self.assertEqual(code, 1, out)
        self.assertEqual(out.splitlines(), ['CEILING: W1 · big · 7 items, 1 files',
                                            'PLAN LINT FAILED: 0 overlap(s), 1 lane(s) above the ceiling'])
        self.big_lane('`big/`', 1)
        code, out = self.lint()
        self.assertEqual(code, 1, out)
        self.assertEqual(out.splitlines(), ['CEILING: W1 · big · 1 items, 16 files',
                                            'PLAN LINT FAILED: 0 overlap(s), 1 lane(s) above the ceiling'])
        os.remove(os.path.join(self.repo, 'big', 'f15.c'))
        self.commit_all()
        self.big_lane('`big/` `new/a.c` `new/b.c`', 1)  # 15 tracked + 2 new files
        self.lane('other', '`big/f00.c`')
        code, out = self.lint()
        self.assertEqual(code, 1, out)
        self.assertEqual(out.splitlines(), ['OVERLAP: W1 · big · other · big/f00.c',
                                            'CEILING: W1 · big · 1 items, 17 files',
                                            'PLAN LINT FAILED: 1 overlap(s), 1 lane(s) above the ceiling'])

    def test_exception_line_allows_a_lane_above_the_ceiling(self):
        self.track(*['big/f%02d.c' % i for i in range(16)])
        self.big_lane('`src/new.c`', 7, 'Exception: one invariant, cannot split\n')
        code, out = self.lint()
        self.assertEqual((code, out), (0, 'PLAN LINT OK: 1 lane(s) in 1 wave(s)\n'))
        self.big_lane('`big/`', 1, 'Exception: one invariant, cannot split\n')
        code, out = self.lint()
        self.assertEqual((code, out), (0, 'PLAN LINT OK: 1 lane(s) in 1 wave(s)\n'))
        self.big_lane('`big/`', 1, 'Exception:\n')  # the label with no text is no exception
        code, out = self.lint()
        self.assertEqual(code, 1, out)

    @unittest.skipUnless(os.path.exists('/dev/full'), 'needs /dev/full')
    def test_exit_does_not_depend_on_stdout(self):
        self.track('src/a.c')
        self.lane('a', '`src/*`')
        self.lane('b', '`src/a.c`')
        with open('/dev/full', 'w', encoding='utf-8') as full:
            p = subprocess.run(['bash', PLAN_LINT, self.repo, 'demo'], cwd=self.repo, env=ts.GIT_ENV,
                               stdout=full, stderr=subprocess.DEVNULL)
        self.assertEqual(p.returncode, 1)


class KindTest(unittest.TestCase):
    setUp_repo = PlanLintTest.setUp_repo
    setUp = PlanLintTest.setUp
    tearDown = PlanLintTest.tearDown
    write = PlanLintTest.write
    commit_all = PlanLintTest.commit_all
    track = PlanLintTest.track
    lint = PlanLintTest.lint
    big_lane = PlanLintTest.big_lane

    def lane(self, name, owns, kind, wave=1, below=''):
        text = LANE % (name, wave, owns, '—', '—')
        self.assertIn(KIND, text)
        self.write('.impl/demo/%s.md' % name, text.replace(KIND, kind) + below)

    def assert_lint(self, code, *lines):
        self.assertEqual(self.lint(), (code, ''.join(line + '\n' for line in lines)))

    def test_valid_kinds_pass(self):
        for kind in ('Kind: simple · copies the neighbor', 'Kind: complex · contract', 'Kind: mechanical · x',
                     'Kind: structural · x', 'Kind:simple - x', 'Kind: complex: x', 'Kind: simple — x'):
            with self.subTest(kind=kind):
                self.lane('a', '`src/a.c`', kind + '\n')
                self.assert_lint(0, 'PLAN LINT OK: 1 lane(s) in 1 wave(s)')

    def test_bad_kinds_fail(self):
        for kind, why in (('Kind: simpler · x\n', 'not simple or complex'),
                          ('Kind: Simple · x\n', 'not simple or complex'),
                          ('Kind: simple_x · x\n', 'not simple or complex'),
                          ('Kind:\n', 'not simple or complex'),
                          ('Kind: simple|complex · <reason>\n', 'not simple or complex'),  # the unfilled template
                          ('Kind: simple | complex · x\n', 'not simple or complex'),
                          ('Kind: simple · <reason>\n', 'no reason'),
                          ('Kind: complex · <reason> \n', 'no reason'),
                          ('Kind: big · x\nKind: simple · the first line counts\n', 'not simple or complex'),
                          ('kind: simple · x\n', 'no Kind: line'),
                          ('', 'no Kind: line'),
                          ('Kind: simple\n', 'no reason'),
                          ('Kind: mechanical\n', 'no reason'),
                          ('Kind: structural · — - : \n', 'no reason')):
            with self.subTest(kind=kind):
                self.lane('a', '`src/a.c`', kind)
                self.assert_lint(1, 'KIND: W1 · a · ' + why,
                                 'PLAN LINT FAILED: 0 overlap(s), 1 lane(s) without a valid Kind')

    def test_a_kind_line_below_an_item_heading_does_not_count(self):
        self.lane('a', '`src/a.c`', '', below='Kind: simple · x\n')
        self.assert_lint(1, 'KIND: W1 · a · no Kind: line',
                         'PLAN LINT FAILED: 0 overlap(s), 1 lane(s) without a valid Kind')

    def test_overlap_ceiling_and_kind_in_order_inside_each_wave(self):
        self.track('src/a.c')
        self.big_lane('`src/a.c`', 7, kind='Kind: hard · x\n')
        self.lane('other', '`src/*`', '')
        self.lane('fine', '`lib/x.c`', KIND)
        self.lane('later', '`src/a.c`', 'Kind: complex\n', wave=2)
        self.assert_lint(1, 'OVERLAP: W1 · big · other · src/a.c',
                         'CEILING: W1 · big · 7 items, 1 files',
                         'KIND: W1 · big · not simple or complex',
                         'KIND: W1 · other · no Kind: line',
                         'KIND: W2 · later · no reason',
                         'PLAN LINT FAILED: 1 overlap(s), 1 lane(s) above the ceiling, 3 lane(s) without a valid Kind')

    def test_lane_kind_variables(self):
        """What the lint does not print: the kind the older words read as and the text of the reason."""
        for line, expected in (('Kind: simple · copies the neighbor', 'simple|copies the neighbor|ok'),
                               ('Kind: mechanical', 'simple||ok'),
                               ('Kind: structural · x', 'complex|x|ok'),
                               ('Kind: complex — a: b - c', 'complex|a: b - c|ok'),
                               ('Kind: simple · <reason> given | here', 'simple|<reason> given | here|ok'),
                               ('Kind: simple|complex · <reason>', '||bad'),
                               ('Kind: simpler · x', '||bad'),
                               ('kind: simple · x', '||none')):
            with self.subTest(line=line):
                self.lane('a', '`src/a.c`', line + '\n')
                p = subprocess.run(['bash', '-uc', '. "$1"; lane_kind "$2"; echo "$kind|$kind_reason|$kind_raw"', 'bash',
                                    LIB, os.path.join(self.repo, '.impl', 'demo', 'a.md')],
                                   env=ts.GIT_ENV, capture_output=True, text=True)
                self.assertEqual((p.stdout, p.stderr), (expected + '\n', ''))


if __name__ == '__main__':
    unittest.main()
