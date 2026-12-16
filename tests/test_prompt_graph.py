"""Tests for the prompt-graph hook, run against examples/demo with a fake CodeGraph database.

    python3 -m unittest discover -s tests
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
SCRIPT = os.path.join(ROOT, 'plugins', 'wh', 'scripts', 'prompt_graph.py')
DEMO = os.path.join(ROOT, 'examples', 'demo')
sys.path.insert(0, os.path.dirname(SCRIPT))
import prompt_graph as pg  # noqa: E402

NODES = [
    ('RentalService', 'class', 'src/rentals/rental_service.py', 12),
    ('RentalService', 'class', 'tests/rentals/test_rental_service.py', 3),
    ('Rental', 'class', 'src/rentals/rental.py', 5),
    ('PickupWindow', 'struct', 'src/rentals/pickup_window.py', 1),
    ('MaintenanceSchedule', 'class', 'src/inventory/maintenance_schedule.go', 20),
    ('Rack', 'class', 'src/inventory/rack.go', 8),
    ('MemberCard', 'class', 'src/membership/member_card.ts', 4),
]

EXPECTED_SHOWCASE = '\n'.join([
    '[wh:prompt-graph] Deterministic context (glossary + features + CodeGraph); pointers only, verify before asserting.',
    'Avoid "shelf": the term is Rack (tools ready to rent) (`Rack`, `RackSlot`)',
    'Terms: Rental = `Rental`, `RentalService`',
    'Read: docs/features/inventory.md (Tool rack and maintenance) · docs/features/rentals.md (Rentals, pickup and return)',
    'Symbols: Rental src/rentals/rental.py:5 · MaintenanceSchedule src/inventory/maintenance_schedule.go:20'
    ' · RentalService src/rentals/rental_service.py:12 · Rack src/inventory/rack.go:8'
    ' · PickupWindow src/rentals/pickup_window.py:1',
])


class PromptGraphTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.repo = os.path.join(self.tmp, 'repo')
        shutil.copytree(DEMO, self.repo)
        os.makedirs(os.path.join(self.repo, '.codegraph'))
        con = sqlite3.connect(os.path.join(self.repo, '.codegraph', 'codegraph.db'))
        con.execute('CREATE TABLE nodes (name TEXT, kind TEXT, file_path TEXT, start_line INTEGER)')
        con.executemany('INSERT INTO nodes VALUES (?, ?, ?, ?)', NODES)
        con.commit()
        con.close()
        self.env = dict(os.environ, WH_CACHE_DIR=os.path.join(self.tmp, 'cache'))
        pg.CACHE_DIR = self.env['WH_CACHE_DIR']

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def query(self, prompt):
        cfg = pg.load_cfg(self.repo)
        return pg.render(pg.load_graph(self.repo, cfg), cfg, prompt)

    def hook(self, prompt, cwd=None, **env):
        event = json.dumps({'prompt': prompt, 'cwd': cwd or self.repo})
        out = subprocess.run([sys.executable, '-I', SCRIPT], input=event, capture_output=True, text=True,
                             env=dict(self.env, **env), check=True)
        return out.stdout

    def test_normalization_folds_accents_case_and_plurals(self):
        self.assertEqual(pg.tokens('Balcões, Mesas e PORÇÕES', 'pt'), ['balcao', 'mesa', 'e', 'porcao'])
        self.assertEqual(pg.tokens('MemberCards'), ['membercard'])

    def test_stem_rules_follow_the_language(self):
        for plural, singular in (('tokens', 'token'), ('columns', 'column'), ('versions', 'version')):
            self.assertEqual(pg.key(plural), singular)
            self.assertEqual(pg.key(singular), singular)
        self.assertEqual(pg.key('opções', 'pt'), pg.key('opção', 'pt'))
        self.assertEqual(pg.key('tokens', 'xx'), 'token')  # an unknown language reads as English

    def test_business_names_split_on_the_connective_of_the_language(self):
        self.assertEqual(pg.business_aliases('Rentals and Pickup'), ['Rentals', 'Pickup'])
        self.assertEqual(pg.business_aliases('Pedido e Retirada'), ['Pedido e Retirada'])
        self.assertEqual(pg.business_aliases('Pedido e Retirada', 'pt'), ['Pedido', 'Retirada'])

    def test_default_labels_are_english(self):
        prompt = 'the pickup window is wrong for late rentals'
        self.config({})
        self.assertTrue(self.query(prompt).startswith('[wh:prompt-graph] ' + pg.LABELS['en']['head'] + '\n'))
        self.config({'language': 'pt'})
        self.assertTrue(self.query(prompt).startswith('[wh:prompt-graph] ' + pg.LABELS['pt']['head'] + '\n'))

    def test_the_configured_language_reaches_sources_and_prompt(self):
        path = os.path.join(self.repo, 'docs', 'features', 'README.md')
        with open(path, 'a', encoding='utf-8') as fh:
            fh.write('| [inventory.md](inventory.md) | Rack | balcão |\n')
        self.config({'language': 'pt'})
        self.assertIn('docs/features/inventory.md', self.query('os balcões da loja'))
        self.config({'language': 'en'})
        self.assertEqual(self.query('os balcões da loja'), '')

    def test_full_output_is_deterministic(self):
        prompt = 'the shelf shows a drill out of service but the rental still goes through'
        self.assertEqual(self.query(prompt), EXPECTED_SHOWCASE)
        self.assertEqual(self.query(prompt), EXPECTED_SHOWCASE)

    def test_avoided_synonym_points_to_the_term_and_its_feature(self):
        out = self.query('customers want a coupon after ten points')
        self.assertIn('Avoid "coupon": the term is Free rental day (`FreeDay`)', out)
        self.assertIn('Read: docs/features/membership.md (Member points)', out)
        self.assertIn('MemberCard src/membership/member_card.ts:4', out)

    def test_symbol_prefers_source_over_tests(self):
        self.assertIn('RentalService src/rentals/rental_service.py:12', self.query('refactor RentalService'))

    def test_prompt_without_domain_words_injects_nothing(self):
        self.assertEqual(self.query('deploy the README changes and run the tests'), '')

    def test_hook_emits_additional_context(self):
        data = json.loads(self.hook('the pickup window is wrong for late rentals'))
        ctx = data['hookSpecificOutput']['additionalContext']
        self.assertEqual(data['hookSpecificOutput']['hookEventName'], 'UserPromptSubmit')
        self.assertIn('docs/features/rentals.md', ctx)

    def test_hook_is_silent_without_config_short_prompt_or_opt_out(self):
        os.remove(os.path.join(self.repo, '.claude', 'profile', 'context.json'))
        self.assertEqual(self.hook('the pickup window is wrong for late rentals'), '')
        shutil.copytree(DEMO, self.repo, dirs_exist_ok=True)
        self.assertEqual(self.hook('rentals'), '')
        self.assertEqual(self.hook('the pickup window is wrong for late rentals', WH_PROMPT_GRAPH='0'), '')

    def test_hook_is_silent_for_prompts_that_are_not_the_users_words(self):
        """A subagent hand-back, a message from another session and a task notification match words by accident."""
        text = 'the pickup window is wrong for late rentals'
        for frame in ('[Subagent hand-back] The text below is the final report of a subagent.\n  ' + text,
                      'Another Claude session sent a message:\n<agent-message from="a1">\n[Subagent hand-back] ' + text,
                      '<agent-message from="a1">' + text + '</agent-message>',
                      '<cross-session-message from="x">' + text + '</cross-session-message>',
                      '\n<task-notification>\n<summary>' + text + '</summary>\n</task-notification>'):
            self.assertEqual(self.hook(frame), '', frame[:40])
        self.assertIn('rentals.md', self.hook('about the hand-back: ' + text))  # the user's own words still match

    def test_hook_finds_config_from_a_subdirectory(self):
        sub = os.path.join(self.repo, 'src', 'deep')
        os.makedirs(sub)
        self.assertIn('rentals.md', self.hook('the pickup window is wrong for late rentals', cwd=sub))

    def test_hook_is_silent_with_invalid_config(self):
        with open(os.path.join(self.repo, '.claude', 'profile', 'context.json'), 'w', encoding='utf-8') as fh:
            fh.write('{nope')
        self.assertEqual(self.hook('the pickup window is wrong for late rentals'), '')

    def test_hook_works_without_a_writable_cache(self):
        blocker = os.path.join(self.tmp, 'arquivo')
        with open(blocker, 'w') as fh:
            fh.write('x')
        out = self.hook('the pickup window is wrong for late rentals', WH_CACHE_DIR=os.path.join(blocker, 'cache'))
        self.assertIn('docs/features/rentals.md', json.loads(out)['hookSpecificOutput']['additionalContext'])

    def test_corrupted_cache_is_rebuilt(self):
        self.assertIn('rentals.md', self.query('the pickup window is wrong for late rentals'))
        for name in os.listdir(pg.CACHE_DIR):
            with open(os.path.join(pg.CACHE_DIR, name), 'w') as fh:
                fh.write('{"sig": ')
        self.assertIn('rentals.md', self.query('the pickup window is wrong for late rentals'))

    def test_cache_rebuilds_when_a_source_changes(self):
        self.assertEqual(self.query('a chainsaw manual'), '')
        path = os.path.join(self.repo, 'docs', 'features', 'README.md')
        with open(path, 'a', encoding='utf-8') as fh:
            fh.write('| [inventory.md](inventory.md) | Rack | chainsaw |\n')
        os.utime(path, ns=(1, 1))
        self.assertIn('docs/features/inventory.md', self.query('a chainsaw manual'))

    def config(self, cfg):
        with open(os.path.join(self.repo, '.claude', 'profile', 'context.json'), 'w', encoding='utf-8') as fh:
            json.dump(cfg, fh)

    def test_legacy_keys_still_read(self):
        docs = os.path.join(self.repo, 'docs')
        os.rename(os.path.join(docs, 'GLOSSARY.md'), os.path.join(docs, 'terms.md'))
        os.rename(os.path.join(docs, 'features', 'README.md'), os.path.join(docs, 'map.md'))
        for name in os.listdir(os.path.join(docs, 'features')):
            path = os.path.join(docs, 'features', name)
            with open(path, encoding='utf-8') as fh:
                text = fh.read()
            with open(path, 'w', encoding='utf-8') as fh:
                fh.write(text.replace('## Entry symbols', '## Code').replace('## Interactions', '## Links'))
        old = {'glossario': 'docs/terms.md', 'indice_features': 'docs/map.md', 'max_termos': 1, 'max_simbolos': 2,
               'max_interage': 1, 'idioma': 'pt',
               'secoes': {'simbolos': ['Code'], 'interacoes': ['Links'], 'armadilhas': ['Pitfalls']}}
        new = {'glossary': 'docs/terms.md', 'feature_index': 'docs/map.md', 'max_terms': 1, 'max_symbols': 2,
               'max_interactions': 1, 'language': 'pt',
               'sections': {'symbols': ['Code'], 'interactions': ['Links'], 'pitfalls': ['Pitfalls']}}
        prompt = 'the shelf shows a drill out of service and the rental of a member card'
        self.config(new)
        cfg, out = pg.load_cfg(self.repo), self.query(prompt)
        for part in ('Contexto', 'docs/features/inventory.md', 'Símbolos: '):
            self.assertIn(part, out)
        self.config(old)
        self.assertEqual(pg.load_cfg(self.repo), cfg)
        self.assertEqual(self.query(prompt), out)
        # both present: the new key wins, at the top and inside the sections
        stale = {'glossario': 'docs/gone.md', 'indice_features': 'docs/gone.md', 'max_termos': 9, 'max_simbolos': 9,
                 'max_interage': 9, 'idioma': 'en', 'secoes': {'simbolos': ['Gone']}}
        self.config(dict(stale, **new))
        self.assertEqual(pg.load_cfg(self.repo), cfg)
        self.config(dict(new, sections=dict(new['sections'], simbolos=['Gone'])))
        self.assertEqual(pg.load_cfg(self.repo), cfg)

    def test_old_default_glossary_is_used_when_the_new_one_is_absent(self):
        docs = os.path.join(self.repo, 'docs')
        self.config({})
        self.assertEqual(pg.load_cfg(self.repo)['glossary'], 'docs/GLOSSARY.md')
        shutil.copy(os.path.join(docs, 'GLOSSARY.md'), os.path.join(docs, 'GLOSSARIO.md'))
        self.assertEqual(pg.load_cfg(self.repo)['glossary'], 'docs/GLOSSARY.md')
        os.remove(os.path.join(docs, 'GLOSSARY.md'))
        self.assertEqual(pg.load_cfg(self.repo)['glossary'], 'docs/GLOSSARIO.md')
        self.config({'glossary': 'docs/GLOSSARY.md'})
        self.assertEqual(pg.load_cfg(self.repo)['glossary'], 'docs/GLOSSARY.md')

    def test_cache_dir_default_is_neutral(self):
        env = {k: v for k, v in os.environ.items() if k != 'WH_CACHE_DIR'}
        code = 'import sys; sys.path.insert(0, %r); import prompt_graph; print(prompt_graph.CACHE_DIR)' % os.path.dirname(SCRIPT)
        out = subprocess.run([sys.executable, '-I', '-c', code], capture_output=True, text=True, env=env, check=True).stdout
        self.assertEqual(os.path.basename(out.strip()), 'wh-harness')


if __name__ == '__main__':
    unittest.main()


class PromptGraphLimitsTest(PromptGraphTest):
    def test_max_chars_keeps_whole_lines(self):
        cfg = pg.load_cfg(self.repo)
        full = pg.render(pg.load_graph(self.repo, cfg), cfg, 'the shelf shows a drill out of service but the rental still goes through')
        cfg['max_chars'] = len(full.split('\n')[0]) + 1 + len(full.split('\n')[1]) + 5
        out = pg.render(pg.load_graph(self.repo, cfg), cfg, 'the shelf shows a drill out of service but the rental still goes through')
        self.assertEqual(out.split('\n')[:2], full.split('\n')[:2])
        self.assertLessEqual(len(out), cfg['max_chars'])
        self.assertEqual(len(out.split('\n')), 2)  # the third line does not fit, so it is dropped, not cut mid-word

    def declare(self, declarations):
        """A widget file outside the index, cited by membership.md, with `declarations` in context.json."""
        path = os.path.join(self.repo, 'client', 'ui', 'member_card.widget')
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8') as fh:
            fh.write('# the card\nwidget MemberCardView\n')
        with open(os.path.join(os.path.dirname(path), 'binary.widget'), 'wb') as fh:
            fh.write(b'\xff\xfe\x00')
        membership = os.path.join(self.repo, 'docs', 'features', 'membership.md')
        with open(membership, encoding='utf-8') as fh:
            text = fh.read()
        with open(membership, 'w', encoding='utf-8') as fh:
            fh.write(text.replace('## Entry symbols\n', '## Entry symbols\n\nClient: `MemberCardView`.\n', 1))
        self.config({'declarations': declarations})
        cfg = pg.load_cfg(self.repo)
        return cfg, pg.load_graph(self.repo, cfg)

    def test_declarations_resolve_symbols_outside_the_index(self):
        cfg, graph = self.declare([{'glob': 'client/**/*.widget', 'regex': r'^widget\s+(\w+)'}])
        self.assertEqual(graph['symbols']['MemberCardView'], 'client/ui/member_card.widget:1')
        self.assertIn('MemberCardView client/ui/member_card.widget:1', pg.render(graph, cfg, 'the member card earns a free rental day'))

    def test_invalid_declaration_is_skipped(self):
        good = {'glob': 'client/**/*.widget', 'regex': r'^widget\s+(\w+)'}
        bad = [{'glob': 'client/**/*.widget', 'regex': '('}, {'glob': 'client/**/*.widget', 'regex': 'widget'},
               {'glob': 'client/**/*.widget'}, {'glob': 1, 'regex': '(x)'}, 'client/**/*.widget', None]
        _, graph = self.declare(bad + [good])
        self.assertEqual(graph['symbols']['MemberCardView'], 'client/ui/member_card.widget:1')
        _, graph = self.declare(good)  # an object, not a list: no declaration
        self.assertNotIn('MemberCardView', graph['symbols'])
