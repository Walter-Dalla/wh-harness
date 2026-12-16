"""Tests for the adoption diagnostic (skills/adopt/scripts/check.py) against examples/demo and a bare directory.

    python3 -m unittest discover -s tests
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(ROOT, 'plugins', 'wh')
SCRIPT = os.path.join(PLUGIN, 'skills', 'adopt', 'scripts', 'check.py')
DEMO = os.path.join(ROOT, 'examples', 'demo')
SETTINGS = {'extraKnownMarketplaces': {'wh-harness': {'source': {'source': 'github', 'repo': 'Walter-Dalla/wh-harness'}}},
            'enabledPlugins': {'wh@wh-harness': True}}
ENV_IGNORE = '.env\n.env.*\n'  # required by check.py since pending-021-070-28


def run(root, *extra, env=None):
    # git answers from the repository alone: no global ignore of the machine (a test of one passes its own XDG_CONFIG_HOME)
    alone = {'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1', 'XDG_CONFIG_HOME': tempfile.mkdtemp()}
    # no plugin record of the machine the tests run on (a test of one passes its own CLAUDE_CODE_PLUGIN_CACHE_DIR)
    plugins = {'CLAUDE_CODE_PLUGIN_CACHE_DIR': tempfile.mkdtemp()}
    p = subprocess.run([sys.executable, '-I', SCRIPT, '--root', root, '--plugin-root', PLUGIN, '--json', *extra], capture_output=True,
                       text=True, env={**os.environ, 'WH_CACHE_DIR': tempfile.mkdtemp(), **alone, **plugins, **(env or {})})
    return p.returncode, {(it['item'], it['state']) for it in json.loads(p.stdout)}, json.loads(p.stdout)


class ChecarTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def write(self, root, rel, text):
        path = os.path.join(root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8') as fh:
            fh.write(text)

    def test_bare_directory_lists_every_required_piece_as_missing(self):
        code, pares, itens = run(self.tmp)
        self.assertEqual(code, 1)
        for item in ('repo map', 'profile _common', 'profile implementation', 'context.json', 'settings.json'):
            self.assertIn((item, 'MISSING'), pares, item)
        self.assertNotIn(('glossary', 'MISSING'), pares)  # without context.json the sources are not required

    def test_demo_profiles_and_sources_are_ok_and_graph_builds(self):
        code, pares, itens = run(DEMO)
        for item in ('profile _common', 'profile implementation', 'context.json', 'glossary', 'features', 'feature_index', 'graph'):
            self.assertIn((item, 'OK'), pares, item)
        self.assertIn(('repo map', 'MISSING'), pares)
        self.assertIn(('settings.json', 'MISSING'), pares)
        grafo = next(it for it in itens if it['item'] == 'graph')
        self.assertIn('3 features', grafo['detail'])
        self.assertTrue(any(it['item'] == 'profile _common' and '[inferred]' in it['detail'] for it in itens))

    def edit(self, root, rel, old, new):
        path = os.path.join(root, rel)
        with open(path, encoding='utf-8') as fh:
            text = fh.read()
        self.assertIn(old, text)
        with open(path, 'w', encoding='utf-8') as fh:
            fh.write(text.replace(old, new))

    def test_commands_block_missing_keys_and_pipe_are_reported(self):
        def commands(itens):
            return [(it['state'], it['detail']) for it in itens
                    if it['item'] == 'profile implementation' and it['detail'].startswith('Commands:')]
        _, _, itens = run(DEMO)
        self.assertEqual(commands(itens), [])
        repo = os.path.join(self.tmp, 'repo')
        shutil.copytree(DEMO, repo)
        rel = '.claude/profile/implementation.md'
        self.edit(repo, rel, 'health: `curl -sf localhost:<port>/health` [inferred]\n', '')
        self.edit(repo, rel, 'typecheck: `dotnet format --verify-no-changes`', 'typecheck: dotnet format --verify-no-changes')
        self.edit(repo, rel, 'suite: `dotnet test --nologo -v q`', 'suite: `dotnet test --nologo -v q | tail -5`')
        code, pares, itens = run(repo)
        self.assertEqual(code, 1)
        self.assertIn(('profile implementation', 'MISSING'), pares)
        self.assertIn(('MISSING', 'Commands: missing or malformed keys: typecheck, health'), commands(itens))
        self.assertIn(('WARN', 'Commands: suite has a pipe (the verdict is the exit code: no pipe, or set -o pipefail)'), commands(itens))
        self.edit(repo, rel, '| tail -5', '')
        _, _, itens = run(repo)
        self.assertNotIn('WARN', [s for s, _ in commands(itens)])
        # `—` is a valid value: a repo without that command
        self.edit(repo, rel, 'typecheck: dotnet format --verify-no-changes', 'typecheck: —')
        self.edit(repo, rel, 'service: `', 'health: — [inferred]\nservice: `')
        _, _, itens = run(repo)
        self.assertEqual(commands(itens), [])

    def test_old_perfil_folder_is_reported_with_the_rename(self):
        def folder(itens):
            return [it for it in itens if it['item'] == 'profile folder']
        old = os.path.join(self.tmp, 'old')
        self.write(old, '.claude/perfil/_comum.md', '# Perfil comum\n')
        code, pares, itens = run(old)
        self.assertEqual(code, 1)
        self.assertIn(('profile folder', 'MISSING'), pares)
        self.assertIn('git mv .claude/perfil .claude/profile', folder(itens)[0]['detail'])
        repo = os.path.join(self.tmp, 'repo')
        shutil.copytree(DEMO, repo)
        _, _, itens = run(repo)
        self.assertEqual(folder(itens), [])
        self.write(repo, '.claude/perfil/_comum.md', '# Perfil comum\n')
        _, pares, itens = run(repo)
        self.assertIn(('profile folder', 'WARN'), pares)
        self.assertEqual(len(folder(itens)), 1)

    def copy_agents(self, repo):
        tpl_dir = os.path.join(PLUGIN, 'skills', 'adopt', 'templates', 'agents')
        for name in os.listdir(tpl_dir):
            with open(os.path.join(tpl_dir, name), encoding='utf-8') as fh:
                self.write(repo, '.claude/agents/' + name, fh.read())

    def test_complete_repo_exits_zero_and_flags_missing_sections_and_shadow_skill(self):
        repo = os.path.join(self.tmp, 'repo')
        shutil.copytree(DEMO, repo)
        self.write(repo, 'CLAUDE.md', '# mapa\n')
        self.write(repo, '.claude/settings.json', json.dumps(SETTINGS))
        self.write(repo, '.gitignore', '.codegraph/\n/retro/\n/pending/\n' + ENV_IGNORE)
        self.copy_agents(repo)
        code, pares, _ = run(repo)
        self.assertEqual(code, 0, pares)
        self.assertIn(('settings.json', 'OK'), pares)
        self.assertIn(('.gitignore', 'OK'), pares)
        # a section short in the profile and an old skill shadowing
        common = os.path.join(repo, '.claude', 'profile', '_common.md')
        with open(common, encoding='utf-8') as fh:
            text = fh.read().replace('## Limits', '## Something else')
        with open(common, 'w', encoding='utf-8') as fh:
            fh.write(text)
        self.write(repo, '.claude/skills/implementation/SKILL.md', 'x')
        self.write(repo, '.claude/settings.json', json.dumps({'enabledPlugins': {}}))
        code, pares, itens = run(repo)
        self.assertEqual(code, 1)
        self.assertIn(('profile _common', 'MISSING'), pares)
        self.assertTrue(any(it['item'] == 'profile _common' and 'Limits' in it['detail'] for it in itens))
        self.assertIn(('old skill', 'WARN'), pares)
        self.assertTrue(any(it['item'] == 'settings.json' and 'extraKnownMarketplaces' in it['detail'] for it in itens))

    def test_gitignore_requires_retro_and_the_pending_folder(self):
        """`/retro/` and `/pending/` are local to the clone: absent from .gitignore, or still tracked = MISSING."""
        repo = os.path.join(self.tmp, 'repo')
        shutil.copytree(DEMO, repo)
        self.write(repo, 'CLAUDE.md', '# map\n')
        self.write(repo, '.claude/settings.json', json.dumps(SETTINGS))
        self.copy_agents(repo)

        def ignore(text):
            self.write(repo, '.gitignore', text)
            code, _, itens = run(repo)
            return code, sorted(it['detail'] for it in itens if it['item'] == '.gitignore' and it['state'] == 'MISSING')

        code, missing = ignore('.codegraph/\n' + ENV_IGNORE)
        self.assertEqual(code, 1)
        self.assertEqual(len(missing), 2, missing)
        self.assertTrue(missing[0].startswith('/pending/ not in .gitignore') and missing[1].startswith('/retro/ not in'), missing)
        self.assertEqual(ignore('.codegraph/\nretro\npending/\n' + ENV_IGNORE), (0, []))  # any spelling of the folder
        # ignored but still tracked: the files stay in every clone until `git rm --cached`
        subprocess.run(['git', 'init', '-q', repo], check=True)
        self.write(repo, 'pending/P-001-x.md', 'x\n')
        subprocess.run(['git', '-C', repo, 'add', '-f', 'pending/P-001-x.md'], check=True)
        code, missing = ignore('.codegraph/\n/retro/\n/pending/\n' + ENV_IGNORE)
        self.assertEqual(code, 1)
        self.assertIn('git rm -r --cached pending', missing[0])

    def test_gitignore_requires_env_and_warns_on_key_files(self):
        repo = os.path.join(self.tmp, 'repo')
        os.makedirs(repo)

        def ignore(text):
            self.write(repo, '.gitignore', '/retro/\n/pending/\n' + text)
            _, _, itens = run(repo)
            return sorted((it['state'], it['detail']) for it in itens
                          if it['item'] == '.gitignore' and ('.env' in it['detail'] or 'not ignored' in it['detail']))
        env_missing = ('MISSING', '.env not in .gitignore (development secrets: add .env and .env.*, keep .env.example tracked)')
        keys_all = ('WARN', 'not ignored: *.pem, *.key, .claude/settings.local.json')
        self.assertEqual(ignore(''), [env_missing, keys_all])
        self.assertEqual(ignore('.env\n'), [env_missing, keys_all])  # the variants too
        self.assertEqual(ignore('.env.*\n'), [env_missing, keys_all])
        self.assertEqual(ignore('/.env\n.env.*\n'), [('OK', '.env'), keys_all])
        self.assertEqual(ignore('.env*\n*.pem\n'), [('OK', '.env'), ('WARN', 'not ignored: *.key, .claude/settings.local.json')])
        self.assertEqual(ignore('.env\n/.env.*\n*.pem\n*.key\n.claude/settings.local.json\n'), [('OK', '.env')])

    def test_gitignore_asks_git_for_nested_covering_and_negated_rules(self):
        """In a git repository the answer is git's: a nested `.gitignore`, a covering pattern, a `!` pattern."""
        repo = os.path.join(self.tmp, 'repo')
        subprocess.run(['git', 'init', '-q', repo], check=True)

        def lines():
            _, _, itens = run(repo)
            return sorted((it['state'], it['detail']) for it in itens if it['item'] == '.gitignore')
        expected = [('OK', '.codegraph/'), ('OK', '.env'), ('OK', '/pending/'), ('OK', '/retro/'), ('WARN', 'not ignored: *.pem, *.key')]
        root = '.codegraph/\n/retro/\n/pending/\n.env*\n*.pem\n!*.pem\n'
        self.write(repo, '.gitignore', root)
        self.write(repo, '.claude/.gitignore', 'settings.local.json\n')
        self.assertEqual(lines(), expected)
        os.remove(os.path.join(repo, '.claude', '.gitignore'))
        self.write(repo, '.gitignore', root + '*.local.json\n')
        self.assertEqual(lines(), expected)

    def test_gitignore_names_a_rule_from_outside_the_repository(self):
        """The global ignore and `.git/info/exclude` hold in this clone only: the state stays, the detail names the file."""
        repo = os.path.join(self.tmp, 'repo')
        subprocess.run(['git', 'init', '-q', repo], check=True)
        self.write(repo, '.gitignore', '.codegraph/\n/pending/\n' + ENV_IGNORE)
        with open(os.path.join(repo, '.git', 'info', 'exclude'), 'a', encoding='utf-8') as fh:
            fh.write('/retro/\n.impl/\n')
        xdg = os.path.join(self.tmp, 'xdg')
        self.write(xdg, 'git/ignore', '.claude/settings.local.json\n')
        code, _, itens = run(repo, env={'XDG_CONFIG_HOME': xdg})
        self.assertEqual(code, 1)
        only = '(outside the repository: holds in this clone only)'
        self.assertEqual([it['detail'] for it in itens if it['item'] == '.gitignore' and it['state'] == 'MISSING'],
                         ['/retro/ not in .gitignore (retro folder, local to the clone: /wh:adopt plugin adds it); '
                          'ignored only by .git/info/exclude ' + only])
        self.assertEqual(sorted(it['detail'] for it in itens if it['item'] == '.gitignore' and it['state'] == 'WARN'),
                         ['.claude/settings.local.json ignored only by %s %s' % (os.path.join(xdg, 'git', 'ignore'), only),
                          'not ignored: *.pem, *.key'])
        self.assertFalse([it for it in itens if it['item'] == 'exclude'], itens)

    def test_secrets_scan_missing_clean_absent_and_never_prints_the_value(self):
        repo = os.path.join(self.tmp, 'repo')
        os.makedirs(os.path.join(repo, '.git'))
        marker = 'wh' + 'MARK' + '-' + '9f3q'  # stands for a credential: never in the output
        bin_dir = os.path.join(self.tmp, 'bin')
        empty_dir = os.path.join(self.tmp, 'empty')
        os.makedirs(empty_dir)

        def fake(report, code):
            """A `gitleaks` that copies `report` (None: writes nothing) to the --report-path value and exits `code`."""
            src = os.path.join(self.tmp, 'report.json')
            if report is not None:
                self.write(self.tmp, 'report.json', json.dumps(report))
            copy = 'cp "%s" "$2"; ' % src if report is not None else ''
            where = os.path.join(self.tmp, 'where')
            self.write(bin_dir, 'gitleaks', '#!/bin/sh\nwhile [ "$#" -gt 0 ]; do\n  if [ "$1" = --report-path ]; then echo "$2" > "%s"; %sfi\n'
                       '  shift\ndone\nexit %d\n' % (where, copy, code))
            os.chmod(os.path.join(bin_dir, 'gitleaks'), 0o755)
            got = secrets({'PATH': bin_dir + os.pathsep + os.environ.get('PATH', '')})
            if os.path.exists(where):
                with open(where, encoding='utf-8') as fh:
                    self.assertFalse(os.path.exists(fh.read().strip()))  # the temporary report is removed
                os.remove(where)
            return got

        def secrets(env):
            code, _, itens = run(repo, env=env)
            self.assertNotIn(marker, json.dumps(itens, ensure_ascii=False))
            return code, [(it['state'], it['detail']) for it in itens if it['item'] == 'secrets']

        leaks = [{'RuleID': 'generic-api-key', 'File': 'src/config.py', 'Secret': marker, 'Match': 'key=' + marker},
                 {'RuleID': 'aws-access-token', 'File': 'deploy/env.sh', 'Secret': marker, 'Match': marker}]
        code, lines = fake(leaks, 1)
        self.assertEqual(code, 1)
        self.assertEqual(lines, [('MISSING', "2 finding(s) in the history: generic-api-key src/config.py; aws-access-token deploy/env.sh "
                                             "(the owner's: rotate each one, then /wh:secrets-audit)")])
        self.assertEqual(fake([], 0)[1], [('OK', 'history scanned')])
        self.assertEqual(secrets({'PATH': empty_dir})[1], [('WARN', 'gitleaks absent: the history was not scanned')])
        self.assertEqual(fake(None, 2)[1], [('WARN', 'scan did not finish: gitleaks exit 2')])
        self.assertEqual(fake(None, 0)[1], [('WARN', 'scan did not finish: no report')])
        self.assertEqual(fake({'RuleID': 'x'}, 1)[1], [('WARN', 'scan did not finish: the report is not a list')])
        # more than five findings: five pairs, then the count of the rest
        many = [{'RuleID': 'r%d' % i, 'File': 'f%d' % i, 'Secret': marker} for i in range(7)]
        self.assertIn('r4 f4; … 2 more (the owner', fake(many, 1)[1][0][1])
        # not a git repository: no line
        shutil.rmtree(os.path.join(repo, '.git'))
        self.assertEqual(fake([], 0)[1], [])

    def test_agent_templates_missing_outdated_owner_and_ok(self):
        """Explore.md and Plan.md copied from skills/adopt/templates/agents/: MISSING, OUTDATED (older marker), WARN (no marker), OK."""
        repo = os.path.join(self.tmp, 'repo')
        shutil.copytree(DEMO, repo)
        self.write(repo, 'CLAUDE.md', '# map\n')
        self.write(repo, '.claude/settings.json', json.dumps(SETTINGS))
        self.write(repo, '.gitignore', '.codegraph/\n/retro/\n/pending/\n' + ENV_IGNORE)
        tpl_dir = os.path.join(PLUGIN, 'skills', 'adopt', 'templates', 'agents')
        self.assertEqual(sorted(os.listdir(tpl_dir)), ['Explore.md', 'Plan.md'])
        code, pares, itens = run(repo)
        self.assertEqual(code, 1)
        missing = [it['detail'] for it in itens if it['item'] == 'agents' and it['state'] == 'MISSING']
        self.assertEqual(len(missing), 2, itens)
        self.assertTrue(all('.claude/agents/' in d and '/wh:adopt agents' in d for d in missing), missing)
        # copies: OK, exit 0; an older marker: OUTDATED, exit 1; a file without marker: WARN, exit 0
        self.copy_agents(repo)
        code, pares, _ = run(repo)
        self.assertEqual(code, 0, pares)
        self.assertIn(('agents', 'OK'), pares)
        self.assertNotIn(('agents', 'MISSING'), pares)
        self.write(repo, '.claude/agents/Explore.md', '---\nname: Explore\n---\n<!-- wh-template: explore 0 -->\nold\n')
        code, pares, itens = run(repo)
        self.assertEqual(code, 1)
        self.assertTrue(any(it['item'] == 'agents' and it['state'] == 'OUTDATED' and 'Explore.md' in it['detail'] for it in itens), itens)
        self.write(repo, '.claude/agents/Explore.md', '---\nname: Explore\n---\nmine\n')
        code, pares, itens = run(repo)
        self.assertEqual(code, 0, pares)
        self.assertTrue(any(it['item'] == 'agents' and it['state'] == 'WARN' and "owner's" in it['detail'] for it in itens), itens)

    def test_links_warns_on_cited_paths_that_do_not_exist(self):
        repo = os.path.join(self.tmp, 'repo')
        shutil.copytree(DEMO, repo)
        self.write(repo, 'CLAUDE.md', 'Read `docs/GLOSSARY.md` and `docs/nope.md`; run `/wh:adopt`; glob `src/*`; url `https://x/y.md`.\n')
        code, pares, itens = run(repo)
        link = next(it for it in itens if it['item'] == 'links')
        self.assertEqual(link['state'], 'WARN')
        self.assertIn('CLAUDE.md → docs/nope.md', link['detail'])
        for ok in ('GLOSSARY', '/wh:adopt', 'src/*', 'https'):
            self.assertNotIn(ok, link['detail'])
        self.write(repo, 'CLAUDE.md', 'Read `docs/GLOSSARY.md`.\n')
        for name in ('_common.md', 'implementation.md'):
            path = os.path.join(repo, '.claude', 'profile', name)
            with open(path, encoding='utf-8') as fh:
                text = fh.read()
            with open(path, 'w', encoding='utf-8') as fh:
                # every path word inside a backticked span, a command's included (`git diff tests/__snapshots__`)
                fh.write(re.sub(r'`[^`\n]+`', lambda m: re.sub(r'[^`\s]*(?:/|\.md)[^`\s]*', 'x', m.group(0)), text))
        code, pares, itens = run(repo)
        self.assertIn(('links', 'OK'), pares, [it for it in itens if it['item'] == 'links'])

    def test_links_resolve_bare_names_by_basename(self):
        repo = os.path.join(self.tmp, 'repo')
        shutil.copytree(DEMO, repo)
        self.write(repo, 'src/tools/helper.sh', '#!/bin/sh\n')
        self.write(repo, 'CLAUDE.md', 'Run `helper.sh`, see `check.py`, never `~/.claude/`, and `nowhere.sh`.\n')
        code, pares, itens = run(repo)
        link = next(it for it in itens if it['item'] == 'links')
        self.assertIn('CLAUDE.md → nowhere.sh', link['detail'])
        for ok in ('helper.sh', 'check.py', '~/.claude/'):
            self.assertNotIn(ok, link['detail'])

    def test_links_warns_on_a_path_inside_a_command(self):
        repo = os.path.join(self.tmp, 'repo')
        shutil.copytree(DEMO, repo)
        self.write(repo, 'src/app.js', '//\n')
        self.write(repo, 'CLAUDE.md', '# map\n')
        path = os.path.join(repo, '.claude', 'profile', 'implementation.md')
        with open(path, 'a', encoding='utf-8') as fh:
            fh.write('Check: `node --check js/gone.js src/app.js 2> /dev/null && ls scripts/*.sh`\n')
        _, _, itens = run(repo)
        link = next(it for it in itens if it['item'] == 'links')
        self.assertEqual(link['state'], 'WARN')
        self.assertIn('.claude/profile/implementation.md → js/gone.js', link['detail'])
        for ok in ('src/app.js', '/dev/null', 'scripts/*.sh'):
            self.assertNotIn(ok, link['detail'])

    def test_links_strips_punctuation_glued_to_a_command_word(self):
        """A quote or a parenthesis glued to a word of a command is not part of a path."""
        repo = os.path.join(self.tmp, 'repo')
        shutil.copytree(DEMO, repo)
        self.write(repo, 'src/main/generated/x.txt', 'x\n')
        self.write(repo, 'CLAUDE.md', '# map\n')
        path = os.path.join(repo, '.claude', 'profile', 'implementation.md')
        with open(path, 'a', encoding='utf-8') as fh:
            fh.write("Item: `sed -n '/^## <id> /,/^## /p' <lane file>`\n"
                     'Clean: `test -z "$(git status --porcelain src/main/generated)"`\n'
                     'Gone: `test -z "$(ls src/gone.js)"`\n')
        _, _, itens = run(repo)
        link = next(it for it in itens if it['item'] == 'links')
        self.assertEqual(link['state'], 'WARN')
        self.assertIn('.claude/profile/implementation.md → src/gone.js', link['detail'])
        for ok in ("'/^##", '/,/^', 'generated', ')"', 'gone.js)'):
            self.assertNotIn(ok, link['detail'])

    def test_links_tell_a_path_from_a_slash_word(self):
        repo = os.path.join(self.tmp, 'repo')
        shutil.copytree(DEMO, repo)
        self.write(repo, 'src/x.py', '\n')
        self.write(repo, 'app/(auth)/login/page.tsx', '\n')
        self.write(repo, 'docs/here.md', '\n')

        def absent(line):
            self.write(repo, 'CLAUDE.md', line + '\n')
            _, _, itens = run(repo)
            link = next(it for it in itens if it['item'] == 'links')
            return sorted(p[len('CLAUDE.md → '):] for p in link['detail'].split(': ', 1)[-1].split('; ')
                          if p.startswith('CLAUDE.md → '))  # the demo profiles cite absent paths of their own
        self.assertEqual(absent('Answer `yes/no`, `and/or`, on `2026/12/15`, `3/4` done; see `src/x.py.`; '
                                'run `OUT=src/x.py make`; repo `Walter-Dalla/wh-harness`; `app/(auth)/login/page.tsx`.'), [])
        self.assertEqual(absent('`src/absent.py` `OUT=src/absent.py` `docs/absent` `app/(auth)/logout/page.tsx` `"src/absent.py"`'),
                         ['app/(auth)/logout/page.tsx', 'docs/absent', 'src/absent.py'])
        self.assertEqual(absent('`OUT=src/absent.py`'), ['src/absent.py'])
        self.assertEqual(absent('`"src/absent.py"`'), ['src/absent.py'])

    def test_links_extensions_come_from_the_repository(self):
        """A bare word is a file name when the repository or the plugin has a file of that extension, whatever it is."""
        repo = os.path.join(self.tmp, 'repo')
        shutil.copytree(DEMO, repo)
        self.write(repo, 'src/a.zz', 'x\n')
        self.write(repo, 'CLAUDE.md', 'See `a.zz`, `gone.zz`, `Thing.qq` and `process.env`.\n')
        self.write(repo, '.env', '')
        subprocess.run(['git', 'init', '-q', repo], check=True)
        subprocess.run(['git', '-C', repo, 'add', '-f', '.'], check=True)
        _, _, itens = run(repo)
        link = next(it for it in itens if it['item'] == 'links')
        self.assertEqual(link['state'], 'WARN')
        self.assertIn('CLAUDE.md → gone.zz', link['detail'])
        for ok in ('CLAUDE.md → a.zz', 'Thing.qq', 'process.env'):
            self.assertNotIn(ok, link['detail'])

    def test_old_skill_names_are_shadow_folders(self):
        repo = os.path.join(self.tmp, 'repo')
        for old in ('adotar', 'limpeza', 'perfil', 'brainstorm'):
            self.write(repo, '.claude/skills/%s/SKILL.md' % old, 'x\n')
        _, _, itens = run(repo)
        self.assertEqual(sorted(it['detail'] for it in itens if it['item'] == 'old skill' and it['state'] == 'WARN'), [
            '.claude/skills/adotar is the old name of /wh:adopt: facts into the profile, then git rm -r',
            '.claude/skills/limpeza is the old name of /wh:cleanup: facts into the profile, then git rm -r',
            '.claude/skills/perfil is the old name of /wh:profile: facts into the profile, then git rm -r'])

    def test_guardrail_warns_without_ci_or_pre_commit(self):
        def guardrail(root):
            code, _, itens = run(root)
            lines = [(it['state'], it['detail']) for it in itens if it['item'] == 'guardrail']
            self.assertEqual(len(lines), 1, lines)
            return code, lines[0]
        bare = os.path.join(self.tmp, 'bare')
        os.makedirs(bare)
        code, (state, detail) = guardrail(bare)
        self.assertEqual(state, 'WARN')
        self.assertIn('no CI workflow or pre-commit hook found', detail)
        ci = os.path.join(self.tmp, 'ci')
        self.write(ci, '.github/workflows/ci.yml', 'on: push\n')
        ci_code, (state, detail) = guardrail(ci)
        self.assertEqual((state, detail), ('OK', '.github/workflows/ci.yml'))
        hook = os.path.join(self.tmp, 'hook')
        self.write(hook, '.pre-commit-config.yaml', 'repos: []\n')
        hook_code, (state, detail) = guardrail(hook)
        self.assertEqual((state, detail), ('OK', '.pre-commit-config.yaml'))
        self.assertEqual({code, ci_code, hook_code}, {1})  # never MISSING: the exit code does not change

    def test_agent_templates_have_frontmatter_marker_and_no_project_fact(self):
        tpl_dir = os.path.join(PLUGIN, 'skills', 'adopt', 'templates', 'agents')
        for name in os.listdir(tpl_dir):
            with open(os.path.join(tpl_dir, name), encoding='utf-8') as fh:
                text = fh.read()
            self.assertTrue(text.startswith('---\nname: %s\n' % name[:-3]), name)
            self.assertRegex(text, r'(?m)^description: .+$', name)
            self.assertRegex(text, r'(?m)^model: \w+$', name)
            self.assertRegex(text, r'<!-- wh-template: %s \d+ -->' % name[:-3].lower(), name)
            self.assertIn('.claude/profile/_common.md', text, name)
            self.assertNotIn('CLAUDE_PLUGIN_ROOT', text, name)  # the copy lives in the project, no plugin path there

    def test_invalid_context_json_is_reported_not_raised(self):
        repo = os.path.join(self.tmp, 'repo')
        self.write(repo, '.claude/profile/context.json', '{nope')
        code, pares, itens = run(repo)
        self.assertEqual(code, 1)
        self.assertTrue(any(it['item'] == 'context.json' and 'invalid JSON' in it['detail'] for it in itens))

    def context(self, repo, cfg):
        self.write(repo, '.claude/profile/context.json', json.dumps(cfg))
        return run(repo)

    def test_deprecated_context_keys_warn(self):
        repo = os.path.join(self.tmp, 'repo')
        shutil.copytree(DEMO, repo)
        new = {'glossary': 'docs/GLOSSARY.md', 'feature_index': 'docs/features/README.md', 'language': 'en',
               'sections': {'pitfalls': ['Pitfalls']}}
        old = {'glossario': 'docs/GLOSSARY.md', 'indice_features': 'docs/features/README.md', 'idioma': 'en',
               'secoes': {'armadilhas': ['Pitfalls']}, 'class_name_globs': []}
        code, _, expected = self.context(repo, new)
        self.assertNotIn('deprecated', json.dumps(expected))
        old_code, _, itens = self.context(repo, old)
        self.assertEqual(old_code, code)
        line = {'state': 'WARN', 'item': 'context.json', 'detail': (
            'deprecated keys: class_name_globs → declarations (a list of {glob, regex}), glossario → glossary, '
            'idioma → language, indice_features → feature_index, secoes → sections, secoes.armadilhas → sections.pitfalls')}
        self.assertIn(line, itens)
        self.assertEqual([it for it in itens if it != line], expected)
        # the sources are read through the same mapping: an absent file under an old key is the new item, and a cited path
        old['glossario'] = 'docs/nope.md'
        _, pares, itens = self.context(repo, old)
        self.assertIn(('glossary', 'MISSING'), pares)
        self.assertIn('context.json → docs/nope.md', next(it['detail'] for it in itens if it['item'] == 'links'))

    def test_links_reads_the_old_context_keys(self):
        """`links` checks the paths of a context.json written only with old keys, present and absent ones."""
        repo = os.path.join(self.tmp, 'repo')
        shutil.copytree(DEMO, repo)
        self.write(repo, 'docs/terms.md', '# Terms\n')

        def cited(cfg):
            _, _, itens = self.context(repo, cfg)
            detail = next(it['detail'] for it in itens if it['item'] == 'links')
            return re.findall(r'context\.json → ([^;]+)', detail)
        self.assertEqual(cited({'glossario': 'docs/gone-terms.md', 'indice_features': 'docs/gone-map.md'}),
                         ['docs/gone-map.md', 'docs/gone-terms.md'])
        self.assertEqual(cited({'glossario': 'docs/terms.md', 'indice_features': 'docs/gone-map.md'}), ['docs/gone-map.md'])

    def test_unknown_key_and_invalid_declaration_warn(self):
        repo = os.path.join(self.tmp, 'repo')
        shutil.copytree(DEMO, repo)
        _, _, itens = self.context(repo, {'nope': 1, 'declarations': [{'glob': 'a/*.x', 'regex': '(a)'}, {'glob': 'a/*.x', 'regex': '('}]})
        self.assertEqual([(it['state'], it['detail']) for it in itens if it['item'] == 'context.json'],
                         [('WARN', 'unknown keys: nope'), ('WARN', 'declarations[1]: invalid regex'), ('OK', '')])

    def test_accepted_entry_with_an_old_item_name_matches_the_new_line(self):
        repo = os.path.join(self.tmp, 'repo')
        shutil.copytree(DEMO, repo)
        self.write(repo, '.claude/profile/check.json', json.dumps({'accepted': ['glossario', 'indice_features: docs/gone.md absent']}))
        _, pares, itens = self.context(repo, {'glossary': 'docs/gone.md', 'feature_index': 'docs/gone.md'})
        self.assertIn(('glossary', 'ACCEPTED'), pares)
        self.assertIn(('feature_index', 'ACCEPTED'), pares)
        self.assertEqual([it for it in itens if it['item'] == 'check.json'], [])

    def test_json_output_uses_state_and_detail(self):
        for root in (DEMO, self.tmp):
            _, _, itens = run(root)
            self.assertTrue(itens)
            for it in itens:
                self.assertEqual(set(it), {'state', 'item', 'detail'})

    def test_git_accepts_a_worktree_whose_dot_git_is_a_file(self):
        worktree = os.path.join(self.tmp, 'worktree')
        self.write(worktree, '.git', 'gitdir: /elsewhere/.git/worktrees/worktree\n')
        code, pares, itens = run(worktree)
        self.assertNotIn(('git', 'WARN'), pares)
        bare = os.path.join(self.tmp, 'bare')
        os.makedirs(bare)
        code, pares, itens = run(bare)
        self.assertIn(('git', 'WARN'), pares)

    def test_dash_with_a_reason_or_a_source_does_not_warn(self):
        repo = os.path.join(self.tmp, 'repo')
        self.write(repo, '.claude/profile/_common.md', '# Common\n\n## Alone\n—\n\n## Spaces\n—  \t\n\n## Blank\n\n—\n\n'
                   '## Reason\n— (no service) [owner]\n\n## Source\n— [owner]\n\n## Text\nSome fact [owner]\n')
        _, _, itens = run(repo)
        dashes = [it['detail'] for it in itens if it['item'] == 'profile _common' and it['detail'].startswith('sections —')]
        self.assertEqual(dashes, ['sections —: Alone, Spaces, Blank'])

    def test_profile_size_counts_characters_and_names_who_cites_each_section(self):
        plugin = os.path.join(self.tmp, 'plugin')
        self.write(plugin, 'skills/implementation/PROFILE.md', '```markdown\n## Tests\n```\n')
        self.write(plugin, 'skills/implementation/SKILL.md', 'Read profile § Notes.\n')
        self.write(plugin, 'skills/implementation/LANES.md', 'Run profile § Tests and § Checks.\n')
        self.write(plugin, 'skills/other/SKILL.md', 'Not this one: profile § Extra.\n')
        self.write(plugin, 'agents/impl-dev.md', 'The profile § Tests, then `_common` § Git.\n')
        repo = os.path.join(self.tmp, 'repo')

        def size(name):
            _, _, itens = run(repo, '--plugin-root', plugin)
            return [it['detail'] for it in itens if it['item'] == 'profile ' + name and 'characters' in it['detail']]
        self.write(repo, '.claude/profile/implementation.md', '## Tests\n' + 'x\n' * 70)
        self.assertEqual(size('implementation'), [])  # over 60 lines, under 4500 characters
        self.write(repo, '.claude/profile/implementation.md', '# Profile\n\n## Tests\n' + 't' * 1999 + '\n## Checks\n' + 'c' * 1499
                   + '\n## Build\n' + 'b' * 999 + '\n## Notes\n' + 'n' * 99 + '\n## Extra\n' + 'x' * 9 + '\n')
        self.write(repo, '.claude/profile/_common.md', '## Git\n' + 'g' * 3000 + '\n')
        self.assertEqual(size('implementation'), [
            '4667 characters (target ≤ 4500); largest sections: Tests 2009 (cited by impl-dev, implementation/LANES), '
            'Checks 1510 (cited by implementation/LANES), Build 1009 (cited by nobody); cited by no skill or agent: Build, Extra'])
        self.assertEqual(size('_common'), [
            '3008 characters (target ≤ 3000); largest sections: Git 3008 (cited by impl-dev); cited by no skill or agent: —'])

    def test_accepted_list_turns_warn_and_missing_into_accepted(self):
        repo = os.path.join(self.tmp, 'repo')
        shutil.copytree(DEMO, repo)
        self.write(repo, '.claude/settings.json', json.dumps(SETTINGS))
        self.write(repo, '.gitignore', '.codegraph/\n/retro/\n/pending/\n' + ENV_IGNORE)
        self.copy_agents(repo)

        def accept(value):
            self.write(repo, '.claude/profile/check.json', value if isinstance(value, str) else json.dumps(value))
            code, _, itens = run(repo)
            return code, itens

        def state(itens, item):
            return sorted({it['state'] for it in itens if it['item'] == item})

        def notes(itens):
            return [it['detail'] for it in itens if it['item'] == 'check.json']
        # without CLAUDE.md the only MISSING is the repo map: accepted, the exit is 0
        code, itens = accept({'accepted': ['repo map', 'guardrail: no CI workflow', 'guardrail: something else', 'nope', 1, {'a': 1}]})
        self.assertEqual(code, 0, itens)
        self.assertEqual(state(itens, 'repo map'), ['ACCEPTED'])
        self.assertEqual(state(itens, 'guardrail'), ['ACCEPTED'])
        self.assertEqual(notes(itens), ['accepted entry matches no line: guardrail: something else',
                                        'accepted entry matches no line: nope', 'accepted entry matches no line: 1',
                                        'accepted entry matches no line: {"a": 1}'])
        self.assertEqual(state(itens, 'check.json'), ['WARN'])
        # an OUTDATED line is never accepted
        self.write(repo, '.claude/agents/Explore.md', '---\nname: Explore\n---\n<!-- wh-template: explore 0 -->\nold\n')
        code, itens = accept({'accepted': ['repo map', 'agents']})
        self.assertEqual(code, 1)
        self.assertIn('OUTDATED', state(itens, 'agents'))
        self.assertNotIn('ACCEPTED', state(itens, 'agents'))
        self.copy_agents(repo)
        # the three bad shapes: nothing accepted, one warning
        bad = 'not an object with a list under "accepted": nothing accepted'
        for value in ('{nope', [1], {'accepted': 'repo map'}):
            code, itens = accept(value)
            self.assertEqual(code, 1, value)
            self.assertEqual(state(itens, 'repo map'), ['MISSING'])
            self.assertEqual(notes(itens), [bad])
        # absent file: no line; the text summary counts the accepted lines only when there are some
        os.remove(os.path.join(repo, '.claude', 'profile', 'check.json'))
        self.assertEqual(notes(run(repo)[2]), [])
        alone = {'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1', 'XDG_CONFIG_HOME': self.tmp,
                 'CLAUDE_CODE_PLUGIN_CACHE_DIR': os.path.join(self.tmp, 'no-plugins')}

        def summary():
            out = subprocess.run([sys.executable, '-I', SCRIPT, '--root', repo, '--plugin-root', PLUGIN],
                                 capture_output=True, text=True, env={**os.environ, **alone}).stdout
            return out.splitlines()[-1]
        self.assertNotIn('ACCEPTED', summary())
        self.write(repo, '.claude/profile/check.json', json.dumps({'accepted': ['repo map']}))
        self.assertRegex(summary(), r'^0 MISSING, 0 OUTDATED, \d+ WARN, 1 ACCEPTED$')

    def test_plugin_version_against_the_marketplace_record(self):
        import datetime
        plugin = os.path.join(self.tmp, 'plugin')
        self.write(plugin, '.claude-plugin/plugin.json', json.dumps({'name': 'wh', 'version': '0.9.1'}))
        market = os.path.join(self.tmp, 'market')
        self.write(market, '.claude-plugin/marketplace.json', json.dumps({'plugins': [{'name': 'wh', 'source': './plugins/wh'}]}))
        cache = os.path.join(self.tmp, 'cache')
        os.makedirs(cache)
        repo = os.path.join(self.tmp, 'repo')
        os.makedirs(repo)

        def lines(theirs, kind='directory', stamp='2026-01-01T10:00:00.000Z'):
            if theirs is not None:
                self.write(market, 'plugins/wh/.claude-plugin/plugin.json', json.dumps({'name': 'wh', 'version': theirs}))
                source = {'source': kind, 'repo' if kind == 'github' else 'path': 'x'}
                self.write(cache, 'known_marketplaces.json', json.dumps(
                    {'wh-harness': {'source': source, 'installLocation': market, 'lastUpdated': stamp}}))
            _, _, itens = run(repo, '--plugin-root', plugin, env={'CLAUDE_CODE_PLUGIN_CACHE_DIR': cache})
            return [(it['state'], it['item'], it['detail']) for it in itens if it['item'] in ('plugin', 'marketplace')]
        self.assertEqual(lines(None), [])  # no record: CI, a checkout run by hand
        self.assertEqual(lines('0.9.1'), [('OK', 'plugin', '0.9.1')])
        self.assertEqual(lines('0.10.0'), [('OUTDATED', 'plugin', '0.9.1 in use, the marketplace has 0.10.0: '
                                                                  'claude plugin update wh@wh-harness, then a new session')])
        today = datetime.date.today().isoformat()
        self.assertEqual(lines('0.9.1', 'github', today + 'T08:00:00.000Z'),
                         [('OK', 'plugin', '0.9.1 (marketplace copy of %s)' % today)])
        self.assertEqual(lines('0.9.0', 'github', '2000-01-02T08:00:00.000Z'), [
            ('OK', 'plugin', '0.9.1 (marketplace copy of 2000-01-02)'),
            ('WARN', 'plugin', 'marketplace copy last refreshed 2000-01-02: claude plugin marketplace update wh-harness')])
        self.write(repo, '.claude/settings.json', json.dumps(SETTINGS))  # declares github
        self.assertEqual(lines('0.9.1'), [('OK', 'plugin', '0.9.1'),
                                          ('WARN', 'marketplace', 'the project declares github, this machine reads directory')])
        self.write(market, '.claude-plugin/marketplace.json', '{nope')
        self.assertEqual(lines('0.9.1'), [])
        self.write(cache, 'known_marketplaces.json', '{nope')
        self.assertEqual(lines(None), [])


if __name__ == '__main__':
    unittest.main()
