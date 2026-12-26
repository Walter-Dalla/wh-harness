"""Tests for owns_check.py against a temporary git repository, and its glob reading against lane_scope_lib.sh.

    python3 -m unittest tests.test_owns_check
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from tests.test_scripts import git, GIT_ENV, SCRIPTS

sys.path.insert(0, SCRIPTS)
from owns_check import matches  # noqa: E402

SCRIPT = os.path.join(SCRIPTS, 'owns_check.py')
LIB = os.path.join(SCRIPTS, 'lane_scope_lib.sh')

# (file, glob, expected)
AGREEMENT = [
    ('src/a.c', 'src/*', True),
    ('src/x/a.c', 'src/*', True),
    ('a/b.ext', 'a/**/*.ext', True),
    ('a/x/b.ext', 'a/**/*.ext', True),
    ('a/x/y/b.ext', 'a/**/*.ext', True),
    ('a/b.txt', 'a/**/*.ext', False),
    ('app/[id]/page.tsx', 'app/[id]/page.tsx', True),
    ('app/i/page.tsx', 'app/[id]/page.tsx', True),
    ('docs/a.md', 'docs/*', True),
    ('src/a.c', 'lib/*', False),
    ('src/a.c', 'src/?.c', True),
    ('src/ab.c', 'src/?.c', False),
    ('src/b.c', 'src/[!a].c', True),
    ('src/b.c', 'src/[^a].c', True),
    ('src/a.c', 'src/[^a].c', False),
    ('src/A.c', 'src/a.c', False),
    ('src/a.c.uid', 'src/*.c', False),
    ('src/a.c', 'src', False),
]


class LanesCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.repo = os.path.join(self.tmp, 'repo')
        os.makedirs(self.repo)
        git(self.repo, 'init', '-q', '-b', 'main', '.')
        self.write('src/a.py', 'one\ntwo\n')
        self.write('src/deep/b.py', 'one\n')
        self.write('docs/a.md', '')

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def write(self, rel, text):
        path = os.path.join(self.repo, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8') as fh:
            fh.write(text)

    def lane(self, name, header):
        self.write('.impl/demo/%s.md' % name, '# %s · demo · wave W1 · port —\n%s\n\n## demo-1 · item\n'
                   'Owns: `item/text`\nChanges: `item_text`\n' % (name, header))

    def script(self, *args, **kwargs):
        git(self.repo, 'add', '-A', '--', ':!.impl')
        return subprocess.run([sys.executable, '-I', SCRIPT, *args], cwd=self.tmp, env=GIT_ENV, text=True,
                              encoding='utf-8', **dict({'stdout': subprocess.PIPE}, **kwargs))

    def check(self, *lanes):
        """The output lines of a run that must exit 0."""
        p = self.script(self.repo, 'demo', *lanes)
        self.assertEqual(p.returncode, 0, p.stdout)
        return p.stdout.splitlines()


class FilesTest(LanesCase):
    def test_each_line_kind(self):
        self.lane('one', 'Owns: `src/*.py` `src/a.py` `new.txt` `src/new.py` `lib/x/new.py` `gone/*` `/abs.py`')
        self.assertEqual(self.check(), ['FILE: one · src/a.py · 2 lines', 'FILE: one · src/deep/b.py · 1 lines',
                                        'NEW: one · new.txt', 'NEW: one · src/new.py', 'UNKNOWN: one · lib/x/new.py',
                                        'EMPTY: one · gone/*', 'UNKNOWN: one · /abs.py',
                                        'OWNS CHECK: 2 file(s), 0 outside, 0 doc(s), 2 unknown'])

    def test_folder_token(self):
        self.lane('one', 'Owns: `src/` `gone/`')
        self.assertEqual(self.check(), ['FILE: one · src/a.py · 2 lines', 'FILE: one · src/deep/b.py · 1 lines',
                                        'EMPTY: one · gone/', 'OWNS CHECK: 2 file(s), 0 outside, 0 doc(s), 0 unknown'])

    def test_folder_without_its_final_slash_owns_nothing(self):
        self.lane('one', 'Owns: `src/deep` `src`')
        self.assertEqual(self.check(), ['EMPTY: one · src/deep', 'EMPTY: one · src',
                                        'OWNS CHECK: 0 file(s), 0 outside, 0 doc(s), 0 unknown'])

    def test_three_labels_on_one_line(self):
        self.lane('one', 'Owns: `src/a.py`. May touch the minimum of: `src/deep/b.py`. Union: `docs/a.md`.')
        self.assertEqual(self.check(), ['FILE: one · src/a.py · 2 lines',
                                        'OWNS CHECK: 1 file(s), 0 outside, 0 doc(s), 0 unknown'])

    def test_prose_grants_nothing(self):
        self.lane('one', 'Context: `docs/a.md`, and Owns: `src/deep/b.py`\nOwns: `src/a.py`\nPair: `docs/*`')
        self.assertEqual(self.check()[:-1], ['FILE: one · src/a.py · 2 lines'])

    def test_symlink_is_never_opened(self):
        os.symlink(os.path.join(self.tmp, 'nowhere'), os.path.join(self.repo, 'src', 'link'))
        self.lane('one', 'Owns: `src/link`')
        self.assertEqual(self.check()[0], 'FILE: one · src/link · — lines')

    def test_lanes_by_name_and_by_argument(self):
        self.lane('two', 'Owns: `src/a.py`')
        self.lane('one', 'Owns: `src/a.py`')
        self.write('.impl/demo/PLAN.md', '# Plan\nOwns: `docs/a.md`\n')
        both = ['FILE: one · src/a.py · 2 lines', 'FILE: two · src/a.py · 2 lines']
        self.assertEqual(self.check(), both + ['OWNS CHECK: 2 file(s), 0 outside, 0 doc(s), 0 unknown'])
        self.assertEqual(self.check('two')[:-1], both[1:])
        self.assertEqual(self.check('two', 'one')[:-1], both)

    def test_plan_without_lane_files(self):
        self.write('.impl/demo/PLAN.md', '# Plan\n')
        self.assertEqual(self.check(), ['OWNS CHECK: 0 file(s), 0 outside, 0 doc(s), 0 unknown'])

    def test_bad_call(self):
        self.lane('one', 'Owns: `src/a.py`')
        self.write('.impl/empty/one.md', '# one · wave W1\nOwns: src/a.py\nContext: `src/a.py`\n## x-1\nOwns: `a`\n')
        plain = os.path.join(self.tmp, 'plain')
        os.makedirs(os.path.join(plain, '.impl', 'demo'))
        for args in ((), (self.repo,), (self.repo, ''), ('', 'demo'), (self.repo, 'absent'), (plain, 'demo'),
                     (self.repo, 'demo', 'two'), (self.repo, 'empty')):
            with self.subTest(args=args):
                p = self.script(*args)
                self.assertEqual(p.returncode, 2)
                self.assertRegex(p.stdout, r'\AOWNS_CHECK FAILED: [^\n]+\n\Z')

    @unittest.skipUnless(os.path.exists('/dev/full'), 'no /dev/full')
    def test_exit_does_not_depend_on_the_write(self):
        self.lane('one', 'Owns: `src/a.py`')
        with open('/dev/full', 'w') as full:
            self.assertEqual(self.script(self.repo, 'demo', stdout=full).returncode, 0)

    def test_matches_agrees_with_the_shell_library(self):
        for path, glob, expected in AGREEMENT:
            with self.subTest(path=path, glob=glob):
                shell = subprocess.run(['bash', '-c', '. "$0"; matches "$1" "$2"', LIB, path, glob], env=GIT_ENV)
                self.assertEqual((shell.returncode == 0, matches(path, [glob])), (expected, expected))


class ChangesTest(LanesCase):
    def users(self, changes, scope='Owns: `src/a.py`'):
        """The OUTSIDE and DOC lines of a lane with this `Changes:` line."""
        self.lane('one', '%s\n%s' % (scope, changes))
        return [line for line in self.check() if line.startswith(('OUTSIDE', 'DOC'))]

    def test_whole_output(self):
        self.write('src/a.py', 'lane_head\n')
        self.write('src/deep/b.py', 'lane_head globs\n')
        self.write('docs/a.md', 'see `lane_head`\n')
        self.write('docs/ação.md', 'globs\n')
        self.lane('one', 'Owns: `src/a.py` `gone/*`\nChanges: `lane_head`, `globs`')
        self.lane('two', 'Owns: `docs/`\nChanges: `globs`')
        self.assertEqual(self.check(), [
            'FILE: one · src/a.py · 1 lines', 'EMPTY: one · gone/*',
            'DOC: one · lane_head · docs/a.md', 'OUTSIDE: one · lane_head · src/deep/b.py',
            'DOC: one · globs · docs/ação.md', 'OUTSIDE: one · globs · src/deep/b.py',
            'FILE: two · docs/a.md · 1 lines', 'FILE: two · docs/ação.md · 1 lines',
            'OUTSIDE: two · globs · src/deep/b.py', 'OWNS CHECK: 3 file(s), 3 outside, 2 doc(s), 0 unknown'])

    def test_user_inside_each_scope_label(self):
        self.write('src/deep/b.py', 'lane_head\n')
        outside = ['OUTSIDE: one · lane_head · src/deep/b.py']
        for scope, expected in (('Owns: `src/a.py`. May touch: —. Union: —.', outside),
                                ('Owns: `src/*`. May touch: —. Union: —.', []),
                                ('Owns: `src/a.py`. May touch the minimum of: `src/deep/`. Union: —.', []),
                                ('Owns: `src/a.py`. May touch: —. Union: `src/deep/b.py`.', []),
                                ('Owns: `src/a.py`\nMay touch: `src/deep/b.py`', []),
                                ('Owns: `src/a.py`\nUnion: `src/deep/b.py`', []),
                                ('Owns: `src/a.py`\nContext: `src/deep/b.py`', outside)):
            with self.subTest(scope=scope):
                self.assertEqual(self.users('Changes: `lane_head`', scope), expected)

    def test_changes_line_grants_no_scope(self):
        self.write('src/deep/b.py', 'src/deep/b.py\n')
        self.assertEqual(self.users('Changes: `src/deep/b.py`'), ['OUTSIDE: one · src/deep/b.py · src/deep/b.py'])

    def test_token_is_never_an_option_nor_a_pattern(self):
        self.write('src/deep/b.py', 'run --classify now\n')
        self.write('src/deep/c.py', 'a.b( 1)\n')
        self.write('src/deep/d.py', 'axb( 1)\n')
        self.assertEqual(self.users('Changes: `--classify` `a.b(`'),
                         ['OUTSIDE: one · --classify · src/deep/b.py', 'OUTSIDE: one · a.b( · src/deep/c.py'])

    def test_no_name_changed(self):
        self.write('src/deep/b.py', 'lane_head item_text —\n')
        for changes in ('Changes: —', '', 'Pair: `lane_head`'):
            with self.subTest(changes=changes):
                self.assertEqual(self.users(changes), [])

    def test_whole_word_only(self):
        self.write('src/deep/b.py', 'lane_header my_lane_head\n')
        self.assertEqual(self.users('Changes: `lane_head`'), [])


if __name__ == '__main__':
    unittest.main()
