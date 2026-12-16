"""Tests for the CodeGraph guard (plugins/wh/scripts/codegraph_guard.py): the hook run on fabricated events against a
temporary repository whose `.codegraph/codegraph.db` holds a fabricated `files` table.

    python3 -m unittest tests.test_codegraph_guard
"""
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, 'plugins', 'wh', 'scripts', 'codegraph_guard.py')
EXPLORE = 'mcp__codegraph__codegraph_explore'
FILES = (('main.aa', 'alpha'), ('src/core/store.bb', 'beta'))  # the whole index: two made-up languages
DENY = ('CodeGraph first: %s. Query the index before reading it: the codegraph_explore tool, or codegraph explore -p %s '
        '"<symbols or question>". Reads of indexed code then pass for %d minutes.')


class GuardCase(unittest.TestCase):
    """A temporary repository with a profile and an index, and a cache folder of its own."""

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.repo = os.path.join(self.tmp, 'repo')
        self.cache = os.path.join(self.tmp, 'cache')
        self.db = os.path.join(self.repo, '.codegraph', 'codegraph.db')
        os.makedirs(os.path.join(self.repo, '.claude', 'profile'))
        for path in [f for f, _ in FILES] + ['notes/a.md', '.codegraph/codegraph.db']:
            self.write(path, '')
        con = sqlite3.connect(self.db)
        con.execute('CREATE TABLE files (path TEXT PRIMARY KEY, language TEXT NOT NULL)')
        con.executemany('INSERT INTO files VALUES (?, ?)', FILES)
        con.commit()
        con.close()
        self.env = {k: v for k, v in os.environ.items() if not k.startswith('WH_')}
        self.env['WH_CACHE_DIR'] = self.cache

    def write(self, path, text):
        full = os.path.join(self.repo, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, 'w', encoding='utf-8') as fh:
            fh.write(text)

    def event(self, tool, tool_input, **fields):
        return json.dumps(dict({'tool_name': tool, 'tool_input': tool_input, 'cwd': self.repo, 'session_id': 's-1'},
                               **fields))

    def run_guard(self, stdin, **env):
        return subprocess.run([sys.executable, '-I', SCRIPT], input=stdin, env=dict(self.env, **env), cwd=self.tmp,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, timeout=20)

    def assertPass(self, proc, stderr=''):
        self.assertEqual((proc.returncode, proc.stdout), (0, ''), proc.stderr)
        self.assertEqual(proc.stderr, stderr)

    def assertDeny(self, proc, what, minutes=10):
        self.assertEqual((proc.returncode, proc.stderr), (0, ''))
        self.assertEqual(json.loads(proc.stdout), {'hookSpecificOutput': {
            'hookEventName': 'PreToolUse', 'permissionDecision': 'deny',
            'permissionDecisionReason': DENY % (what, self.repo, minutes)}})


class GuardReadTest(GuardCase):
    def read(self, path, env=None, **fields):
        return self.run_guard(self.event('Read', {'file_path': path}, **fields), **(env or {}))

    def explore(self, **fields):
        return self.run_guard(self.event(EXPLORE, {'query': 'x'}, **fields))

    def test_indexed_read_is_denied_with_the_whole_text(self):
        self.assertDeny(self.read(os.path.join(self.repo, 'main.aa')), 'main.aa is indexed (alpha)')
        self.assertDeny(self.read(os.path.join(self.repo, 'src/core/store.bb')), 'src/core/store.bb is indexed (beta)')

    def test_the_root_is_found_from_a_subfolder(self):
        cwd = os.path.join(self.repo, 'src', 'core')
        self.assertDeny(self.read('store.bb', cwd=cwd), 'src/core/store.bb is indexed (beta)')

    def test_a_link_to_an_indexed_file_is_indexed(self):
        os.symlink(os.path.join(self.repo, 'main.aa'), os.path.join(self.tmp, 'link'))
        self.assertDeny(self.read(os.path.join(self.tmp, 'link')), 'main.aa is indexed (alpha)')

    def test_other_reads_pass(self):
        for path in (os.path.join(self.repo, 'notes', 'a.md'), os.path.join(self.tmp, 'main.aa'), 'missing.aa',
                     self.repo, 3, None):
            with self.subTest(path=path):
                self.assertPass(self.read(path))

    def test_a_query_unlocks_until_the_window_ends(self):
        self.assertPass(self.explore())
        stamp = os.path.join(self.cache, 'guard', 's-1')
        self.assertEqual((os.stat(stamp).st_mode & 0o777, os.path.getsize(stamp)), (0o600, 0))
        self.assertPass(self.read('main.aa'))
        self.assertDeny(self.read('main.aa', {'WH_CODEGRAPH_WINDOW': '0'}), 'main.aa is indexed (alpha)', 0)
        old = os.stat(stamp).st_mtime - 601
        os.utime(stamp, (old, old))
        self.assertDeny(self.read('main.aa'), 'main.aa is indexed (alpha)')
        self.assertPass(self.explore())
        self.assertPass(self.read('main.aa'))

    def test_a_window_that_is_no_number_is_the_default(self):
        for value in ('soon', 'nan', 'inf', ''):
            with self.subTest(value=value):
                self.assertDeny(self.read('main.aa', {'WH_CODEGRAPH_WINDOW': value}), 'main.aa is indexed (alpha)')

    def test_agents_do_not_share_a_stamp(self):
        self.assertPass(self.explore(agent_id='a1'))
        self.assertPass(self.read('main.aa', agent_id='a1'))
        self.assertDeny(self.read('main.aa', agent_id='a2'), 'main.aa is indexed (alpha)')
        self.assertDeny(self.read('main.aa'), 'main.aa is indexed (alpha)')

    def test_an_agent_id_never_leaves_the_stamp_folder(self):
        self.assertPass(self.explore(agent_id='../../out'))
        self.assertEqual(os.listdir(os.path.join(self.cache, 'guard')), ['______out'])

    def test_no_index_passes(self):
        shutil.rmtree(os.path.join(self.repo, '.codegraph'))
        self.assertPass(self.read('main.aa'))

    def test_an_index_that_cannot_be_read_passes(self):
        with open(self.db, 'w', encoding='utf-8') as fh:
            fh.write('not a database, but long enough to be read as the header of one. ' * 20)
        self.assertPass(self.read('main.aa'))

    def test_switched_off(self):
        self.assertPass(self.read('main.aa', {'WH_CODEGRAPH_GUARD': '0'}))

    def test_unexpected_input_is_silent(self):
        for stdin in ('', 'not json', '[1, 2]', '{}', json.dumps({'tool_name': 'Read'}),
                      json.dumps({'tool_name': 'Read', 'tool_input': 'main.aa'}),
                      self.event('Read', {'file_path': 'main.aa'}, cwd=3), self.event('Write', {'file_path': 'main.aa'})):
            with self.subTest(stdin=stdin):
                self.assertPass(self.run_guard(stdin))

    def test_an_error_of_the_guard_passes_with_one_line(self):
        self.assertPass(self.read('main\ud800.aa'),
                        'codegraph guard: error UnicodeEncodeError; the call was not checked\n')

    def assertUnwritable(self, cache, error):
        line = ('codegraph guard: the stamp %s is not writable (%s); the call was not checked\n'
                % (os.path.join(cache, 'guard', 's-1'), error))
        self.env['WH_CACHE_DIR'] = cache
        self.assertPass(self.explore(), line)
        self.assertPass(self.read('main.aa'), line)

    @unittest.skipIf(os.geteuid() == 0, 'root writes to a read-only folder')
    def test_a_read_only_cache_folder_passes(self):
        os.mkdir(self.cache, 0o500)
        self.assertUnwritable(self.cache, 'PermissionError')

    def test_a_cache_path_under_a_file_passes(self):
        self.assertUnwritable(os.path.join(self.repo, 'main.aa'), 'NotADirectoryError')


if __name__ == '__main__':
    unittest.main()
