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
    ('OrderService', 'class', 'src/Orders/OrderService.cs', 12),
    ('OrderService', 'class', 'tests/Orders/OrderServiceTests.cs', 3),
    ('Order', 'class', 'src/Orders/Order.cs', 5),
    ('PickupSlot', 'struct', 'src/Orders/PickupSlot.cs', 1),
    ('BakeSchedule', 'class', 'src/Stock/BakeSchedule.cs', 20),
    ('Shelf', 'class', 'src/Stock/Shelf.cs', 8),
    ('StampCard', 'class', 'src/Loyalty/StampCard.cs', 4),
]

EXPECTED_SHOWCASE = '\n'.join([
    '[wh:prompt-graph] Deterministic context (glossary + features + CodeGraph); pointers only, verify before asserting.',
    'Avoid "showcase": the term is Shelf (finished goods for sale) (`Shelf`, `ShelfStock`)',
    'Terms: Order = `Order`, `OrderService`',
    'Read: docs/features/stock.md (Pantry, shelf and baking) · docs/features/orders.md (Orders and pickup)',
    'Symbols: Order src/Orders/Order.cs:5 · BakeSchedule src/Stock/BakeSchedule.cs:20'
    ' · OrderService src/Orders/OrderService.cs:12 · Shelf src/Stock/Shelf.cs:8 · PickupSlot src/Orders/PickupSlot.cs:1',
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
        self.assertEqual(pg.tokens('StampCards'), ['stampcard'])

    def test_stem_rules_follow_the_language(self):
        for plural, singular in (('tokens', 'token'), ('columns', 'column'), ('versions', 'version')):
            self.assertEqual(pg.key(plural), singular)
            self.assertEqual(pg.key(singular), singular)
        self.assertEqual(pg.key('opções', 'pt'), pg.key('opção', 'pt'))
        self.assertEqual(pg.key('tokens', 'xx'), 'token')  # an unknown language reads as English

    def test_business_names_split_on_the_connective_of_the_language(self):
        self.assertEqual(pg.business_aliases('Orders and Pickup'), ['Orders', 'Pickup'])
        self.assertEqual(pg.business_aliases('Pedido e Retirada'), ['Pedido e Retirada'])
        self.assertEqual(pg.business_aliases('Pedido e Retirada', 'pt'), ['Pedido', 'Retirada'])

    def test_default_labels_are_english(self):
        prompt = 'the pickup slot is wrong for late orders'
        self.config({})
        self.assertTrue(self.query(prompt).startswith('[wh:prompt-graph] ' + pg.LABELS['en']['head'] + '\n'))
        self.config({'language': 'pt'})
        self.assertTrue(self.query(prompt).startswith('[wh:prompt-graph] ' + pg.LABELS['pt']['head'] + '\n'))

    def test_the_configured_language_reaches_sources_and_prompt(self):
        path = os.path.join(self.repo, 'docs', 'features', 'README.md')
        with open(path, 'a', encoding='utf-8') as fh:
            fh.write('| [stock.md](stock.md) | Pantry | balcão |\n')
        self.config({'language': 'pt'})
        self.assertIn('docs/features/stock.md', self.query('os balcões da loja'))
        self.config({'language': 'en'})
        self.assertEqual(self.query('os balcões da loja'), '')

    def test_full_output_is_deterministic(self):
        prompt = 'the showcase shows a sold out croissant but the order still goes through'
        self.assertEqual(self.query(prompt), EXPECTED_SHOWCASE)
        self.assertEqual(self.query(prompt), EXPECTED_SHOWCASE)

    def test_avoided_synonym_points_to_the_term_and_its_feature(self):
        out = self.query('customers want a coupon after ten stamps')
        self.assertIn('Avoid "coupon": the term is Free item reward (`Reward`)', out)
        self.assertIn('Read: docs/features/loyalty.md (Loyalty stamps)', out)
        self.assertIn('StampCard src/Loyalty/StampCard.cs:4', out)

    def test_symbol_prefers_source_over_tests(self):
        self.assertIn('OrderService src/Orders/OrderService.cs:12', self.query('refactor OrderService'))

    def test_prompt_without_domain_words_injects_nothing(self):
        self.assertEqual(self.query('deploy the README changes and run the tests'), '')

    def test_hook_emits_additional_context(self):
        data = json.loads(self.hook('the pickup slot is wrong for late orders'))
        ctx = data['hookSpecificOutput']['additionalContext']
        self.assertEqual(data['hookSpecificOutput']['hookEventName'], 'UserPromptSubmit')
        self.assertIn('docs/features/orders.md', ctx)

    def test_hook_is_silent_without_config_short_prompt_or_opt_out(self):
        os.remove(os.path.join(self.repo, '.claude', 'profile', 'context.json'))
        self.assertEqual(self.hook('the pickup slot is wrong for late orders'), '')
        shutil.copytree(DEMO, self.repo, dirs_exist_ok=True)
        self.assertEqual(self.hook('orders'), '')
        self.assertEqual(self.hook('the pickup slot is wrong for late orders', WH_PROMPT_GRAPH='0'), '')

    def test_hook_is_silent_for_prompts_that_are_not_the_users_words(self):
        """A subagent hand-back, a message from another session and a task notification match words by accident."""
        text = 'the pickup slot is wrong for late orders'
        for frame in ('[Subagent hand-back] The text below is the final report of a subagent.\n  ' + text,
                      'Another Claude session sent a message:\n<agent-message from="a1">\n[Subagent hand-back] ' + text,
                      '<agent-message from="a1">' + text + '</agent-message>',
                      '<cross-session-message from="x">' + text + '</cross-session-message>',
                      '\n<task-notification>\n<summary>' + text + '</summary>\n</task-notification>'):
            self.assertEqual(self.hook(frame), '', frame[:40])
        self.assertIn('orders.md', self.hook('about the hand-back: ' + text))  # the user's own words still match

    def test_hook_finds_config_from_a_subdirectory(self):
        sub = os.path.join(self.repo, 'src', 'deep')
        os.makedirs(sub)
        self.assertIn('orders.md', self.hook('the pickup slot is wrong for late orders', cwd=sub))

    def test_hook_is_silent_with_invalid_config(self):
        with open(os.path.join(self.repo, '.claude', 'profile', 'context.json'), 'w', encoding='utf-8') as fh:
            fh.write('{nope')
        self.assertEqual(self.hook('the pickup slot is wrong for late orders'), '')

    def test_hook_works_without_a_writable_cache(self):
        blocker = os.path.join(self.tmp, 'arquivo')
        with open(blocker, 'w') as fh:
            fh.write('x')
        out = self.hook('the pickup slot is wrong for late orders', WH_CACHE_DIR=os.path.join(blocker, 'cache'))
        self.assertIn('docs/features/orders.md', json.loads(out)['hookSpecificOutput']['additionalContext'])

    def test_corrupted_cache_is_rebuilt(self):
        self.assertIn('orders.md', self.query('the pickup slot is wrong for late orders'))
        for name in os.listdir(pg.CACHE_DIR):
            with open(os.path.join(pg.CACHE_DIR, name), 'w') as fh:
                fh.write('{"sig": ')
        self.assertIn('orders.md', self.query('the pickup slot is wrong for late orders'))

    def test_cache_rebuilds_when_a_source_changes(self):
        self.assertEqual(self.query('a croissant recipe'), '')
        path = os.path.join(self.repo, 'docs', 'features', 'README.md')
        with open(path, 'a', encoding='utf-8') as fh:
            fh.write('| [stock.md](stock.md) | Pantry | croissant |\n')
        os.utime(path, ns=(1, 1))
        self.assertIn('docs/features/stock.md', self.query('a croissant recipe'))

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
        prompt = 'the showcase shows a sold out croissant and the order of a stamp card'
        self.config(new)
        cfg, out = pg.load_cfg(self.repo), self.query(prompt)
        for part in ('Contexto', 'docs/features/stock.md', 'Símbolos: '):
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
        full = pg.render(pg.load_graph(self.repo, cfg), cfg, 'the showcase shows a sold out croissant but the order still goes through')
        cfg['max_chars'] = len(full.split('\n')[0]) + 1 + len(full.split('\n')[1]) + 5
        out = pg.render(pg.load_graph(self.repo, cfg), cfg, 'the showcase shows a sold out croissant but the order still goes through')
        self.assertEqual(out.split('\n')[:2], full.split('\n')[:2])
        self.assertLessEqual(len(out), cfg['max_chars'])
        self.assertEqual(len(out.split('\n')), 2)  # the third line does not fit, so it is dropped, not cut mid-word

    def declare(self, declarations):
        """A widget file outside the index, cited by loyalty.md, with `declarations` in context.json."""
        path = os.path.join(self.repo, 'client', 'ui', 'stamp_card.widget')
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8') as fh:
            fh.write('# the card\nwidget StampCardView\n')
        with open(os.path.join(os.path.dirname(path), 'binary.widget'), 'wb') as fh:
            fh.write(b'\xff\xfe\x00')
        loyalty = os.path.join(self.repo, 'docs', 'features', 'loyalty.md')
        with open(loyalty, encoding='utf-8') as fh:
            text = fh.read()
        with open(loyalty, 'w', encoding='utf-8') as fh:
            fh.write(text.replace('## Entry symbols\n', '## Entry symbols\n\nClient: `StampCardView`.\n', 1))
        self.config({'declarations': declarations})
        cfg = pg.load_cfg(self.repo)
        return cfg, pg.load_graph(self.repo, cfg)

    def test_declarations_resolve_symbols_outside_the_index(self):
        cfg, graph = self.declare([{'glob': 'client/**/*.widget', 'regex': r'^widget\s+(\w+)'}])
        self.assertEqual(graph['symbols']['StampCardView'], 'client/ui/stamp_card.widget:1')
        self.assertIn('StampCardView client/ui/stamp_card.widget:1', pg.render(graph, cfg, 'the stamp card rewards a free item'))

    def test_invalid_declaration_is_skipped(self):
        good = {'glob': 'client/**/*.widget', 'regex': r'^widget\s+(\w+)'}
        bad = [{'glob': 'client/**/*.widget', 'regex': '('}, {'glob': 'client/**/*.widget', 'regex': 'widget'},
               {'glob': 'client/**/*.widget'}, {'glob': 1, 'regex': '(x)'}, 'client/**/*.widget', None]
        _, graph = self.declare(bad + [good])
        self.assertEqual(graph['symbols']['StampCardView'], 'client/ui/stamp_card.widget:1')
        _, graph = self.declare(good)  # an object, not a list: no declaration
        self.assertNotIn('StampCardView', graph['symbols'])
