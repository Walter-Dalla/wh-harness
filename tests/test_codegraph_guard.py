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
DENY = ('CodeGraph first: %s. Query the index before reading it: the codegraph_explore tool, or codegraph explore '
        '-p %s "<symbols or question>". Reads of indexed code then pass for %d minutes.')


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
        for value in ('soon', 'nan', 'inf', '-5', ''):
            with self.subTest(value=value):
                self.assertDeny(self.read('main.aa', {'WH_CODEGRAPH_WINDOW': value}), 'main.aa is indexed (alpha)')

    def test_a_window_under_a_minute_is_not_told_as_zero(self):
        self.assertDeny(self.read('main.aa', {'WH_CODEGRAPH_WINDOW': '30'}), 'main.aa is indexed (alpha)', 1)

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
                      self.event('Read', {'file_path': 'main.aa'}, cwd=3),
                      self.event('Write', {'file_path': 'main.aa'})):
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


class GuardGrepTest(GuardCase):
    def grep(self, **tool_input):
        return self.run_guard(self.event('Grep', dict({'pattern': 'foo'}, **tool_input)))

    def test_an_indexed_file_is_denied(self):
        self.assertDeny(self.grep(path=os.path.join(self.repo, 'main.aa')), 'main.aa is indexed (alpha)')

    def test_a_folder_with_indexed_files_is_denied(self):
        self.assertDeny(self.grep(path=os.path.join(self.repo, 'src')), 'src/ holds indexed files (beta)')
        self.assertDeny(self.grep(path='src/core/'), 'src/core/ holds indexed files (beta)')
        self.assertDeny(self.grep(), './ holds indexed files (alpha)')

    def test_a_glob_decides_by_the_indexed_files_it_matches(self):
        for pattern in ('*.md', 'docs/**/*.bb', '*.{md,txt}', '!*.bb'):
            with self.subTest(glob=pattern):
                self.assertPass(self.grep(path='src', glob=pattern))
        for pattern in ('*.bb', 'src/**/*.bb', 'src/core/**/*.bb', 'core/*.bb', '**/*.bb', '*.{aa,bb}', '!*.md'):
            with self.subTest(glob=pattern):
                self.assertDeny(self.grep(path='src', glob=pattern), 'src/ holds indexed files (beta)')
        self.assertDeny(self.grep(glob='*.bb'), './ holds indexed files (beta)')

    def test_other_folders_pass(self):
        self.write('src_other/x.bb', '')
        for path in ('notes', 'src_other', 'sr', 's_c', self.tmp, 'missing', 3):
            with self.subTest(path=path):
                self.assertPass(self.grep(path=path))

    def test_a_query_unlocks(self):
        self.run_guard(self.event(EXPLORE, {}))
        self.assertPass(self.grep())


class GuardBashTest(GuardCase):
    CHECK = "grep -rnIE 'foo|bar' src notes"

    def bash(self, command, **env):
        return self.run_guard(self.event('Bash', {'command': command}), **env)

    def assertPasses(self, *commands):
        for command in commands:
            with self.subTest(command=command):
                self.assertPass(self.bash(command))

    def assertDenies(self, what, *commands):
        for command in commands:
            with self.subTest(command=command):
                self.assertDeny(self.bash(command), what)

    def test_readers_of_an_indexed_file_are_denied(self):
        self.assertDenies('main.aa is indexed (alpha)', 'cat main.aa', 'sed -n 1,40p main.aa', 'rtk read main.aa',
                          'rtk proxy cat main.aa', 'rtk grep foo main.aa', 'LC_ALL=C time head -n 5 ./main.aa',
                          'ls && cat notes/a.md main.aa | wc -l', '/bin/cat %s/main.aa' % self.repo,
                          'for x in 1 2; do tail main.aa; done', 'cat main.aa 2>/dev/null',
                          'grep foo -- main.aa', 'grep -A 3 foo main.aa', 'grep "$p" main.aa')

    def test_the_first_denied_read_is_named(self):
        self.assertDenies('src/core/store.bb is indexed (beta)', 'cat notes/a.md src/core/store.bb main.aa')

    def test_a_recursive_grep_of_a_folder_is_denied(self):
        self.assertDenies('src/ holds indexed files (beta)', 'grep -rn foo src', 'rg foo src', 'egrep -R foo notes src',
                          'fgrep --recursive foo src/', 'rtk grep -r foo src', 'rg -t x foo src',
                          'grep -rn --include=*.bb foo src', "rg -g '*.md' -g '*.bb' foo src", "rg -g '!*.md' foo src")
        self.assertDenies('./ holds indexed files (alpha)', 'grep -rn foo .')

    def test_globs_that_match_no_indexed_file_pass(self):
        self.assertPasses('grep -rn --include=*.md foo src', "grep -rn --include '*.md' foo src",
                          "rg -g '*.md' foo src",
                          "rg -g'*.md' --glob='*.txt' foo src", "rg --glob '!*.bb' foo src")

    def test_the_pattern_of_a_grep_is_not_read(self):
        self.assertPasses('grep main.aa notes/a.md', 'grep -rn src notes', 'rg src notes', 'grep -rn -m 1 src notes',
                          'grep -e main.aa notes/a.md', 'grep --regexp main.aa notes/a.md', 'rg --files src')

    def test_a_pattern_option_leaves_every_word_an_operand(self):
        self.assertDenies('main.aa is indexed (alpha)', 'grep -e foo main.aa', 'grep -efoo main.aa',
                          'grep -ne foo main.aa', 'grep --regexp=foo main.aa', 'grep --regexp foo main.aa',
                          'grep -f notes/a.md main.aa', 'grep --file=notes/a.md main.aa')

    def test_commands_that_read_no_code_pass(self):
        self.assertPasses("cat > notes/a.md <<'EOF'\ngrep foo main.aa\nEOF\nwc -l notes/a.md",
                          'for f in scripts/*.sh; do bash -n "$f"; done', 'cat notes/a.md', 'echo x > main.aa',
                          'cat notes/a.md > main.aa', 'cat notes/a.md 2>> main.aa', 'cat "$f"', 'cat *.aa', 'cat `x`',
                          'cat src', 'grep foo src', 'read main.aa', 'echo cat main.aa', 'ls src', 'rtk', 'A=1',
                          'codegraph status', '', '   ', 'cat "main.aa')

    def test_known_limits_pass(self):
        self.assertPasses('cd src/core && cat store.bb', 'rg foo', 'grep -rn foo', 'cat < main.aa')

    def test_a_command_of_the_profile_passes(self):
        self.assertDenies('src/ holds indexed files (beta)', self.CHECK)
        self.write('.claude/profile/implementation.md', '# Checks\nRun `! %s` (final QA), then `ls`.\n' % self.CHECK)
        self.assertPasses(self.CHECK, '! ' + self.CHECK, self.CHECK.replace(' ', '  ', 1))
        self.assertDenies('src/ holds indexed files (beta)', self.CHECK + ' src/core')

    def test_codegraph_explore_unlocks(self):
        self.assertDenies('main.aa is indexed (alpha)', 'cat main.aa && codegraph explore -p . "x"', 'cat main.aa')
        self.assertPasses('codegraph explore -p . "x"', 'cat main.aa')

    def test_codegraph_explore_unlocks_the_rest_of_its_command(self):
        self.assertPasses('rtk codegraph explore -p . "x" && cat main.aa', 'rg foo src')

    def test_a_second_query_renews_the_stamp(self):
        self.assertPasses('codegraph explore x')
        stamp = os.path.join(self.cache, 'guard', 's-1')
        old = os.stat(stamp).st_mtime - 500
        os.utime(stamp, (old, old))
        self.assertPasses('codegraph explore y')
        self.assertGreater(os.stat(stamp).st_mtime, old + 400)

    def test_a_command_that_is_no_text_passes(self):
        self.assertPass(self.bash(['cat', 'main.aa']))


class GuardHooksTest(GuardCase):
    def test_hooks_json_calls_the_guard_only_below_a_profile(self):
        with open(os.path.join(ROOT, 'plugins', 'wh', 'hooks', 'hooks.json'), encoding='utf-8') as fh:
            entry = json.load(fh)['hooks']['PreToolUse'][1]
        self.assertEqual(entry['matcher'], 'Read|Grep|Bash|mcp__.*codegraph.*')
        self.assertRegex(EXPLORE, entry['matcher'])
        (hook,) = entry['hooks']
        self.assertEqual((hook['type'], hook['timeout']), ('command', 5))
        deep = os.path.join(self.repo, 'src', 'core')
        env = dict(self.env, CLAUDE_PLUGIN_ROOT=os.path.join(ROOT, 'plugins', 'wh'))

        def run():
            return subprocess.run(['bash', '-c', hook['command']], input=self.event('Read', {'file_path': 'main.aa'}),
                                  env=env, cwd=deep, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  universal_newlines=True, timeout=20)

        self.assertDeny(run(), 'main.aa is indexed (alpha)')
        shutil.rmtree(os.path.join(self.repo, '.claude'))
        self.assertPass(run())


if __name__ == '__main__':
    unittest.main()
