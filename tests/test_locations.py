"""Tests for locations.py against a temporary git repository.

    python3 -m unittest tests.test_locations
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from tests.test_scripts import git, GIT_ENV, SCRIPTS

SCRIPT = os.path.join(SCRIPTS, 'locations.py')


class RepoCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.repo = os.path.join(self.tmp, 'repo')
        os.makedirs(self.repo)
        git(self.repo, 'init', '-q', '-b', 'main', '.')
        git(self.repo, 'config', 'color.ui', 'always')  # the output must not depend on user config
        self.write('src/a.py', 'def lane_head():\n    return 1\n\nlane_head()\n')
        self.write('README.md', 'one\n')

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def write(self, rel, text):
        path = os.path.join(self.repo, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8') as fh:
            fh.write(text)

    def script(self, *args, **kwargs):
        git(self.repo, 'add', '-A')
        return subprocess.run([sys.executable, '-I', SCRIPT, *args], cwd=self.tmp, env=GIT_ENV, text=True,
                              encoding='utf-8', **dict({'stdout': subprocess.PIPE}, **kwargs))

    def check(self, text):
        """(exit, output lines) of a file `doc.md` outside the repository with this text."""
        with open(os.path.join(self.tmp, 'doc.md'), 'w', encoding='utf-8') as fh:
            fh.write(text)
        p = self.script(self.repo, 'doc.md')
        return p.returncode, p.stdout.splitlines()

    def one(self, line, code, expected):
        """A one-line plain file gives this exit and this single line (None: no line)."""
        got, lines = self.check(line + '\n')
        self.assertEqual(lines[:-1], [] if expected is None else ['doc.md:1 · ' + expected])
        self.assertEqual(got, code)


class PathsTest(RepoCase):
    def test_tracked_path_and_range(self):
        self.one('`src/a.py`', 0, 'OK · src/a.py · 4 lines')
        self.one('`src/a.py:4`', 0, 'OK · src/a.py:4 · 4 lines')
        self.one('`src/a.py:2-4`', 0, 'OK · src/a.py:2-4 · 4 lines')
        self.one('`README.md`', 0, 'OK · README.md · 1 lines')
        self.one('`src/a.py:5`', 1, 'LINE · src/a.py:5 · 4 lines')
        self.one('`src/a.py:2-5`', 1, 'LINE · src/a.py:2-5 · 4 lines')
        self.one('`src/a.py:5-2`', 1, 'LINE · src/a.py:5-2 · 4 lines')

    def test_last_line_without_a_newline_is_not_past_the_end(self):
        self.write('src/open.txt', 'one\ntwo')
        self.write('src/empty.txt', '')
        self.one('`src/open.txt:2`', 0, 'OK · src/open.txt:2 · 1 lines')
        self.one('`src/open.txt:3`', 1, 'LINE · src/open.txt:3 · 1 lines')
        self.one('`src/empty.txt:1`', 1, 'LINE · src/empty.txt:1 · 0 lines')

    def test_symlink_is_never_opened(self):
        os.symlink(os.path.join(self.tmp, 'nowhere'), os.path.join(self.repo, 'src', 'link'))
        self.one('`src/link:9`', 0, 'OK · src/link:9 · — lines')

    def test_name_with_accent(self):
        self.write('src/ação.txt', 'x\n')
        self.one('`src/ação.txt`', 0, 'OK · src/ação.txt · 1 lines')

    def test_folder(self):
        self.one('`src/`', 0, 'DIR · src/ · folder')
        self.one('`src`', 0, 'DIR · src · folder')

    def test_new_path(self):
        self.one('`src/b.py` (new)', 0, 'NEW · src/b.py · folder tracked')
        self.one('`src/b.py` (new, from item 2)', 0, 'NEW · src/b.py · folder tracked')
        self.one('`lib/` (new)', 0, 'NEW · lib/ · folder tracked')
        self.one('`lib/b.py` (new)', 1, 'NEW · lib/b.py · folder unknown')
        self.one('`/b.py` (new)', 1, 'NEW · /b.py · folder unknown')

    def test_missing_path(self):
        self.one('`src/b.py`', 1, 'MISSING · src/b.py · not tracked')
        self.one('`../doc.md`', 1, 'MISSING · ../doc.md · not tracked')
        outside = os.path.join(self.tmp, 'doc.md')
        self.one('`%s`' % outside, 1, 'MISSING · %s · not tracked' % outside)

    def test_tokens_that_are_not_paths(self):
        for token in ('run src/a.py', '<root>/x', '$HOME/x', 'src/*', 'a/b|c', 'a/b>c', '[plan: src/x]', ':src/x',
                      'Owns:', 'opus', 'CONSULT.md', 'gone.py:3'):
            with self.subTest(token=token):
                self.one('`%s`' % token, 0, None)

    def test_unpaired_run_of_backticks_hides_no_path(self):
        self.one('a ``` fence, see `gone/x.py`', 1, 'MISSING · gone/x.py · not tracked')
        self.one('a `` run, see `src/a.py`', 0, 'OK · src/a.py · 4 lines')
        self.one('``src/a.py``', 0, 'OK · src/a.py · 4 lines')
        self.one('`` `src/a.py` ``', 0, 'OK · src/a.py · 4 lines')
        self.one('`` ` `` and `src/a.py`', 0, 'OK · src/a.py · 4 lines')

    def test_pending_file_reads_two_sections(self):
        code, lines = self.check(
            '# P-001\n\n`gone/0.py`\n\n## Locations\n- `src/a.py:2` (§ X) — unlike `gone/1.py`, (new)\n'
            '- `gone/2.py` — why (new)\n### Sub\n`src/`\n\n## Failure\n`gone/3.py`\n\n'
            '## Code references\n- `src/a.py:9` — like `README.md`\n\n# End\n`gone/4.py`\n')
        self.assertEqual(lines, ['doc.md:6 · OK · src/a.py:2 · 4 lines',
                                 'doc.md:7 · MISSING · gone/2.py · not tracked',
                                 'doc.md:9 · DIR · src/ · folder',
                                 'doc.md:15 · LINE · src/a.py:9 · 4 lines',
                                 'doc.md:15 · OK · README.md · 1 lines',
                                 'LOCATIONS: 5 checked, 2 problem(s)'])
        self.assertEqual(code, 1)

    def test_plain_file_is_read_whole(self):
        code, lines = self.check('# Doc\n`src/a.py` — and `README.md`\n## Other\n`src/`\n')
        self.assertEqual(lines, ['doc.md:2 · OK · src/a.py · 4 lines', 'doc.md:2 · OK · README.md · 1 lines',
                                 'doc.md:4 · DIR · src/ · folder', 'LOCATIONS: 3 checked, 0 problem(s)'])
        self.assertEqual(code, 0)

    def test_fence_is_skipped(self):
        code, lines = self.check('```\n## Locations\n`gone/1.py`\n```\n````md\n```\n`gone/2.py`\n```\n````\n`src/`\n')
        self.assertEqual(lines, ['doc.md:10 · DIR · src/ · folder', 'LOCATIONS: 1 checked, 0 problem(s)'])
        self.assertEqual(code, 0)

    def test_empty_file(self):
        self.assertEqual(self.check(''), (0, ['LOCATIONS: 0 checked, 0 problem(s)']))

    def test_several_files_in_one_call(self):
        for name in ('one.md', 'two.md'):
            with open(os.path.join(self.tmp, name), 'w', encoding='utf-8') as fh:
                fh.write('`gone/x`\n')
        p = self.script(self.repo, 'one.md', 'two.md')
        self.assertEqual(p.stdout, 'one.md:1 · MISSING · gone/x · not tracked\n'
                                   'two.md:1 · MISSING · gone/x · not tracked\nLOCATIONS: 2 checked, 2 problem(s)\n')
        self.assertEqual(p.returncode, 1)

    def test_bad_call(self):
        plain = os.path.join(self.tmp, 'plain')
        os.makedirs(plain)
        for args in ((), (self.repo,), ('', 'doc.md'), (plain, 'doc.md'), (self.repo, 'absent.md'), (self.repo, plain)):
            with self.subTest(args=args):
                p = self.script(*args)
                self.assertEqual(p.returncode, 2)
                self.assertRegex(p.stdout, r'\ALOCATIONS FAILED: [^\n]+\n\Z')

    @unittest.skipUnless(os.path.exists('/dev/full'), 'no /dev/full')
    def test_exit_does_not_depend_on_the_write(self):
        self.check('`gone/x`\n')
        with open('/dev/full', 'w') as full:
            self.assertEqual(self.script(self.repo, 'doc.md', stdout=full).returncode, 1)
        p = subprocess.run(['bash', '-c', '"$@" >&-', '_', sys.executable, '-I', SCRIPT, self.repo, 'doc.md'],
                           cwd=self.tmp, env=GIT_ENV)
        self.assertEqual(p.returncode, 1)


class SymbolsTest(RepoCase):
    def refs(self, line):
        """(exit, lines but the last) of a pending-shaped file with this line under Code references."""
        code, lines = self.check('## Code references\n%s\n' % line)
        return code, lines[:-1]

    def test_present_with_users(self):
        self.write('src/b.sh', 'x\nlane_head\n')
        self.write('docs/ação.md', 'lane_head\n')
        self.write('docs/other.md', 'lane_header my_lane_head\n')  # not the same word
        self.assertEqual(self.check('## Code references\n- `lane_head` `src/a.py:2` — role\n'),
                         (0, ['doc.md:2 · OK · src/a.py:2 · 4 lines',
                              'doc.md:2 · SYMBOL · lane_head · src/a.py:1 · 2 other file(s): docs/ação.md src/b.sh',
                              'LOCATIONS: 2 checked, 0 problem(s)']))

    def test_present_with_no_user(self):
        self.write('app/[id]/page.tsx', '\n\nexport Page\n')
        self.write('app/i/page.tsx', '\n')
        self.assertEqual(self.refs('`Page` `app/[id]/page.tsx`'),
                         (0, ['doc.md:2 · OK · app/[id]/page.tsx · 3 lines',
                              'doc.md:2 · SYMBOL · Page · app/[id]/page.tsx:3 · 0 other file(s):']))

    def test_absent(self):
        self.write('src/b.sh', '# see plan_lint.sh\n')
        self.assertEqual(self.check('## Code references\n`plan_lint.sh` `src/a.py`\n'),
                         (1, ['doc.md:2 · OK · src/a.py · 4 lines',
                              'doc.md:2 · SYMBOL · plan_lint.sh · ABSENT · 1 other file(s): src/b.sh',
                              'LOCATIONS: 2 checked, 1 problem(s)']))

    def test_two_symbols_before_one_path(self):
        self.assertEqual(self.refs('`return` and `lane_head` in `src/a.py`, `one` in `README.md`, `loose`'),
                         (0, ['doc.md:2 · OK · src/a.py · 4 lines',
                              'doc.md:2 · SYMBOL · return · src/a.py:2 · 0 other file(s):',
                              'doc.md:2 · SYMBOL · lane_head · src/a.py:1 · 0 other file(s):',
                              'doc.md:2 · OK · README.md · 1 lines',
                              'doc.md:2 · SYMBOL · one · README.md:1 · 0 other file(s):']))

    def test_symbol_needs_a_path_after_it_on_the_line(self):
        self.assertEqual(self.refs('`src/a.py` has `lane_head`\n`lane_head`\n`src/a.py`'),
                         (0, ['doc.md:2 · OK · src/a.py · 4 lines', 'doc.md:4 · OK · src/a.py · 4 lines']))

    def test_name_of_the_file_itself_is_not_a_symbol(self):
        self.write('src/run.sh', 'exec sh\n')
        self.assertEqual(self.check('## Code references\n`run.sh` `exec` `src/run.sh`\n'),
                         (0, ['doc.md:2 · OK · src/run.sh · 1 lines',
                              'doc.md:2 · SYMBOL · exec · src/run.sh:1 · 0 other file(s):',
                              'LOCATIONS: 2 checked, 0 problem(s)']))

    def test_dotted_name_falls_back_to_its_last_segment(self):
        self.write('src/check.py', 'class Check:\n    def git(self):\n        return self.out\n')
        self.write('src/b.sh', 'git status\n')
        self.write('src/plan_lint.sh', 'x\n')
        self.write('docs/a.md', 'Check.gone, run.sh, a sh script\n')
        self.write('src/c.py', 'class Check:\n    def sh(self):\n')
        self.assertEqual(self.refs('`Check.git` `self.out` `Check.gone` `Check.` `src/check.py`, '
                                   '`plan_lint.sh` `unborn.sh` `docs/a.md`, `Check.sh` `src/c.py`'),
                         (1, ['doc.md:2 · OK · src/check.py · 3 lines',
                              'doc.md:2 · SYMBOL · Check.git · src/check.py:2 · 1 other file(s): src/b.sh',
                              'doc.md:2 · SYMBOL · self.out · src/check.py:3 · 0 other file(s):',
                              'doc.md:2 · SYMBOL · Check.gone · ABSENT · 1 other file(s): docs/a.md',
                              'doc.md:2 · SYMBOL · Check. · ABSENT · 0 other file(s):',
                              'doc.md:2 · OK · docs/a.md · 1 lines',
                              'doc.md:2 · SYMBOL · plan_lint.sh · ABSENT · 0 other file(s):',
                              'doc.md:2 · SYMBOL · unborn.sh · ABSENT · 0 other file(s):',
                              'doc.md:2 · OK · src/c.py · 2 lines',
                              'doc.md:2 · SYMBOL · Check.sh · src/c.py:2 · 1 other file(s): docs/a.md']))

    def test_more_than_eight_users(self):
        for i in range(10):
            self.write('use/%d.txt' % i, 'lane_head\n')
        self.assertEqual(self.refs('`lane_head` `src/a.py`')[1][1],
                         'doc.md:2 · SYMBOL · lane_head · src/a.py:1 · 10 other file(s): '
                         + ' '.join('use/%d.txt' % i for i in range(8)))

    def test_identifier_under_locations_is_ignored(self):
        code, lines = self.check('## Locations\n- `lane_head` `src/a.py`\n')
        self.assertEqual(lines, ['doc.md:2 · OK · src/a.py · 4 lines', 'LOCATIONS: 1 checked, 0 problem(s)'])
        self.assertEqual(self.check('`lane_head` `src/a.py`\n')[1][1:], ['LOCATIONS: 1 checked, 0 problem(s)'])


if __name__ == '__main__':
    unittest.main()
