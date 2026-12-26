"""Tests for lane_prompt.sh against a temporary repository with a bare remote, plus the drift guard against the
lane prompt block of LANES.md and against the labels impl-qa reads in the two QA prompts.

    python3 -m unittest tests.test_lane_prompt
"""
import os
import re
import shutil
import unittest

import tests.test_scripts as ts
from tests.test_scripts import git, run

LANE_PROMPT = os.path.join(ts.SCRIPTS, 'lane_prompt.sh')
PLUGIN = os.path.dirname(os.path.dirname(os.path.dirname(ts.SCRIPTS)))
SKILL_DIR = os.path.join(ts.ROOT, 'plugins', 'wh', 'skills', 'implementation')
LANE = ts.LANE.replace('port —', 'port 5101')


def text_blocks(name):
    with open(os.path.join(SKILL_DIR, name), encoding='utf-8') as fh:
        return re.findall(r'```text\n(.*?)```', fh.read(), re.S)


def block_with(name, marker):
    found = [b for b in text_blocks(name) if marker in b]
    assert len(found) == 1, '%s: %d ```text blocks with %r' % (name, len(found), marker)
    return found[0]


def labels(text):
    return [re.split(r'[:=]', line, maxsplit=1)[0] for line in text.splitlines() if line.strip()]


class LanePromptTest(unittest.TestCase):
    setUp_repo = ts.ScriptsTest.setUp
    tearDown = ts.ScriptsTest.tearDown
    write = ts.ScriptsTest.write
    commit_all = ts.ScriptsTest.commit_all
    remote_with_lane = ts.ScriptsTest.remote_with_lane

    def setUp(self):
        self.setUp_repo()
        self.remote_with_lane()  # repo on impl/demo at the base; origin/impl/demo-f1 adds src/a.txt
        with open(os.path.join(self.repo, '.git', 'info', 'exclude'), 'a', encoding='utf-8') as fh:
            fh.write('.impl/\n')
        self.write('.impl/demo/f1.md', LANE)
        self.root = os.path.realpath(self.repo)
        self.impl = os.path.join(self.root, '.impl', 'demo')
        self.git = shutil.which('git')

    def prompt(self, *args):
        code, out = run(LANE_PROMPT, self.repo, 'demo', *args)
        self.assertEqual(code, 0, out)
        return out.splitlines()

    def test_lane_prompt(self):
        tip = git(self.repo, 'rev-parse', 'impl/demo')
        self.assertEqual(self.prompt('f1'), [
            'PLUGIN_ROOT=%s' % PLUGIN,
            'Lane: f1. File: %s/f1.md. Repo: %s. Profile: %s/.claude/profile/implementation.md and _common.md.'
            % (self.impl, self.root, self.root),
            'Branch: impl/demo-f1. Base: impl/demo @ %s. Remote: origin.' % tip,
            'Commands: profile § Worktree commands before the 1st command; git = %s -C <worktree> …, one command per call.'
            % self.git,
            'Port: 5101. Board: %s/BOARD.md.' % self.impl,
            'Kind: complex.',
            'Retro: %s/retros/f1.md. Checkpoint: %s/progress/f1.md.' % (self.impl, self.impl),
            'Known red: —.',
            'Continuation: from scratch.',
        ])

    def test_lane_prompt_known_red(self):
        self.write('.impl/demo/known-red.md', '')  # empty: nothing known
        self.assertEqual(self.prompt('f1')[7], 'Known red: —.')
        self.write('.impl/demo/known-red.md', '- tests.test_x red at the base\n')
        self.assertEqual(self.prompt('f1')[7], 'Known red: %s/known-red.md.' % self.impl)
        os.remove(os.path.join(self.impl, 'known-red.md'))
        self.assertEqual(self.prompt('f1')[7], 'Known red: —.')

    def test_lane_prompt_kind(self):
        self.assertEqual(self.prompt('f1')[5], 'Kind: complex.')  # the shared fixture has no Kind: line
        for line, expected in (('Kind: simple · x', 'Kind: simple.'), ('Kind: mechanical · x', 'Kind: simple.'),
                               ('Kind: complex · x', 'Kind: complex.'), ('Kind: structural · x', 'Kind: complex.'),
                               ('Kind: Simple · x', 'Kind: complex.'),
                               ('Kind: simple|complex · <reason>', 'Kind: complex.')):
            with self.subTest(line=line):
                self.write('.impl/demo/f1.md', LANE.replace('Pair: —.\n', 'Pair: —.\n%s\n' % line))
                self.assertEqual(self.prompt('f1')[4:6], ['Port: 5101. Board: %s/BOARD.md.' % self.impl, expected])

    def test_lane_prompt_port_dash_and_continuation(self):
        self.write('.impl/demo/f1.md', ts.LANE)
        out = self.prompt('f1', '--continuation', 'checkpoint at progress/f1.md')
        self.assertEqual(out[4], 'Port: —. Board: %s/BOARD.md.' % self.impl)
        self.assertEqual(out[8], 'Continuation: checkpoint at progress/f1.md.')

    def test_code_qa_of_a_lane_writes_the_diff(self):
        out = self.prompt('f1', '--qa')
        tip = git(self.repo, 'rev-parse', 'origin/impl/demo-f1')
        diff = os.path.join(self.impl, 'qa', 'f1.diff')
        self.assertEqual(out, [
            'PLUGIN_ROOT=%s' % PLUGIN,
            'Mode: code. Task: demo. Repo: %s. Profile: %s/.claude/profile/implementation.md and _common.md. '
            'Plan: %s/PLAN.md. Lane: %s/f1.md.' % (self.root, self.root, self.impl, self.impl),
            'Branch: impl/demo-f1 @ %s. Diff base: %s. Remote: origin. Diff: %s.' % (tip, self.base, diff),
            'Output: %s/qa/f1.md. Retro: %s/retros/qa-f1.md.' % (self.impl, self.impl),
            'Commands: git = %s -C %s …, one command per call.' % (self.git, self.root),
            'Retest: no.',
            'Known red: —.',
        ])
        with open(diff, encoding='utf-8') as fh:
            text = fh.read()
        self.assertEqual(re.findall(r'^diff --git .*$', text, re.M), ['diff --git a/src/a.txt b/src/a.txt'])
        self.assertIn('+lane', text)

    def test_code_qa_plan_field_gives_the_decisions_range(self):
        git(self.repo, 'push', '-q', 'origin', 'impl/demo')
        mode = ('Mode: %s. Task: demo. Repo: %s. Profile: %s/.claude/profile/implementation.md and _common.md. '
                'Plan: %s/PLAN.md%s.%s')
        for plan, found in (
                ('# Plan\n\nDecisions:\n' + '- d\n' * 7 + '| Wave | Lane |\n| W1 | f1 |\n', '3-10'),
                ('# Plan\n' + 'x\n' * 5 + '## Decisions\n' + '- d\n' * 39 + '## Items\nx\n## Next\n', '7-46'),
                ('# Plan\n## Decisions\n\n| # | Decision |\n|---|---|\n| 1 | d |\n\n## Items\n| Wave |\n', '2-7'),
                ('# Plan\n## Decisions\n| # | Decision |\n|---|---|\n| 1 | d |\n', '2-5'),
                ('# Plan\nDecisions:\n- d\n## Items\n| Wave |\n', '2-3'),
                ('# Plan\nDecisions: a\n', '2-2'),
                ('# Plan\nRequest: the Decisions: no\n', None),
                ('# Plan\n## Items\nx\n', None),
                ('', None)):
            with self.subTest(plan=plan):
                self.write('.impl/demo/PLAN.md', plan)
                field = ', Decisions at lines %s' % found if found else ''
                self.assertEqual(self.prompt('f1', '--qa')[1], mode % (
                    'code', self.root, self.root, self.impl, field, ' Lane: %s/f1.md.' % self.impl))
                self.assertEqual(self.prompt('code', '--qa')[1], mode % (
                    'code', self.root, self.root, self.impl, '', ' Lane: all.'))
                self.assertEqual(self.prompt('final', '--qa')[1], mode % (
                    'final', self.root, self.root, self.impl, '', ''))

    def test_code_qa_retest(self):
        out = self.prompt('f1', '--qa', '--retest', 'QA-f1-01, QA-f1-02')
        self.assertEqual(out[-2], 'Retest: QA-f1-01, QA-f1-02.')  # the last line is Known red

    def test_retest_writes_to_its_own_output_and_retro(self):
        git(self.repo, 'push', '-q', 'origin', 'impl/demo')
        self.assertEqual(self.prompt('f1', '--qa', '--retest', 'QA-f1-01')[3],
                         'Output: %s/qa/f1-retest.md. Retro: %s/retros/qa-f1-retest.md.' % (self.impl, self.impl))
        self.assertEqual(self.prompt('final', '--qa', '--retest', 'QA-final-01')[3],
                         'Output: %s/qa/final-retest.md. Retro: %s/retros/qa-final-retest.md.' % (self.impl, self.impl))
        self.assertEqual(self.prompt('final', '--qa', '--retest', 'QA-final-01', '--retro', 'no')[3],
                         'Output: %s/qa/final-retest.md. Retro: —.' % self.impl)
        self.assertEqual(self.prompt('f1', '--qa')[3],
                         'Output: %s/qa/f1.md. Retro: %s/retros/qa-f1.md.' % (self.impl, self.impl))
        self.assertEqual(self.prompt('final', '--qa')[3],
                         'Output: %s/qa/final.md. Retro: %s/retros/qa-final.md.' % (self.impl, self.impl))

    def test_later_retest_takes_a_numbered_name_and_qa_prompts_carry_known_red(self):
        git(self.repo, 'push', '-q', 'origin', 'impl/demo')
        for lane, ids in (('f1', 'QA-f1-01'), ('final', 'QA-final-01')):
            with self.subTest(lane=lane):
                expect = 'Output: %s/qa/%s%%s.md. Retro: %s/retros/qa-%s%%s.md.' % (self.impl, lane, self.impl, lane)
                self.assertEqual(self.prompt(lane, '--qa', '--retest', ids)[3], expect % ('-retest', '-retest'))
                self.write('.impl/demo/qa/%s-retest.md' % lane, 'first retest\n')
                self.write('.impl/demo/retros/qa-%s-retest-2.md' % lane, 'a retro alone\n')  # not looked at
                self.assertEqual(self.prompt(lane, '--qa', '--retest', ids)[3], expect % ('-retest-2', '-retest-2'))
                self.write('.impl/demo/qa/%s-retest-2.md' % lane, 'second retest\n')
                self.assertEqual(self.prompt(lane, '--qa', '--retest', ids)[3], expect % ('-retest-3', '-retest-3'))
                self.assertEqual(self.prompt(lane, '--qa')[3], expect % ('', ''))  # no retest: the first run's files
        for args in (('f1', '--qa'), ('final', '--qa'), ('code', '--qa')):
            with self.subTest(args=args):
                self.assertEqual(self.prompt(*args)[-1], 'Known red: —.')
                self.write('.impl/demo/known-red.md', '')  # empty: nothing known
                self.assertEqual(self.prompt(*args)[-1], 'Known red: —.')
                self.write('.impl/demo/known-red.md', '- tests.test_x red at the base\n')
                self.assertEqual(self.prompt(*args)[-1], 'Known red: %s/known-red.md.' % self.impl)
                os.remove(os.path.join(self.impl, 'known-red.md'))

    def test_code_qa_of_a_small_task(self):
        self.write('src/b.txt', 'small\n')
        self.commit_all('demo-1: b')
        git(self.repo, 'push', '-q', 'origin', 'impl/demo')
        tip = git(self.repo, 'rev-parse', 'HEAD')
        out = self.prompt('code', '--qa')
        diff = os.path.join(self.impl, 'qa', 'code.diff')
        self.assertEqual(out[1:4], [
            'Mode: code. Task: demo. Repo: %s. Profile: %s/.claude/profile/implementation.md and _common.md. '
            'Plan: %s/PLAN.md. Lane: all.' % (self.root, self.root, self.impl),
            'Branch: impl/demo @ %s. Diff base: %s. Remote: origin. Diff: %s.' % (tip, self.base, diff),
            'Output: %s/qa/code.md. Retro: %s/retros/qa-code.md.' % (self.impl, self.impl),
        ])
        with open(diff, encoding='utf-8') as fh:
            self.assertEqual(re.findall(r'^diff --git .*$', fh.read(), re.M), ['diff --git a/src/b.txt b/src/b.txt'])

    def test_remote_and_main_options(self):
        remote = os.path.join(self.tmp, 'remote.git')
        git(self.repo, 'remote', 'add', 'up', remote)
        git(self.repo, 'switch', '-q', '-c', 'trunk', self.base)
        self.write('t.txt', 'trunk\n')
        self.commit_all('trunk moved')
        trunk = git(self.repo, 'rev-parse', 'HEAD')
        git(self.repo, 'switch', '-q', 'impl/demo')
        git(self.repo, 'merge', '-q', '--ff-only', 'trunk')
        self.write('src/b.txt', 'small\n')
        self.commit_all('demo-1: b')
        git(self.repo, 'push', '-q', 'up', 'impl/demo')
        tip = git(self.repo, 'rev-parse', 'HEAD')
        diff = os.path.join(self.impl, 'qa', 'code.diff')
        out = self.prompt('code', '--qa', '--remote', 'up', '--main', 'trunk')
        self.assertEqual(out[2], 'Branch: impl/demo @ %s. Diff base: %s. Remote: up. Diff: %s.' % (tip, trunk, diff))
        with open(diff, encoding='utf-8') as fh:
            self.assertEqual(re.findall(r'^diff --git .*$', fh.read(), re.M), ['diff --git a/src/b.txt b/src/b.txt'])
        out = self.prompt('code', '--qa', '--remote', 'up')  # default main: the diff base is where main stands
        self.assertIn('Diff base: %s. Remote: up.' % self.base, out[2])
        out = self.prompt('final', '--qa', '--remote', 'up', '--main', 'trunk')
        self.assertEqual(out[2], 'Branch: impl/demo @ %s. Diff base: trunk. Remote: up. Touched areas: none.' % tip)
        self.assertEqual(self.prompt('f1', '--remote', 'up')[2],
                         'Branch: impl/demo-f1. Base: impl/demo @ %s. Remote: up.' % tip)
        code, out = run(LANE_PROMPT, self.repo, 'demo', 'code', '--qa', '--remote', 'up', '--main', 'nobranch')
        self.assertEqual(code, 1)
        self.assertIn('LANE_PROMPT FAILED: ref nobranch missing', out)

    def test_main_and_remote_default_to_the_runs_fact_sheet(self):
        """No flag: MAIN= and REMOTE= of .impl/<slug>/env (a run on another base branch); a flag still wins."""
        git(self.repo, 'remote', 'add', 'up', os.path.join(self.tmp, 'remote.git'))
        git(self.repo, 'branch', 'trunk', self.base)
        git(self.repo, 'push', '-q', 'up', 'impl/demo')
        self.write('.impl/demo/env', 'ROOT=x\nMAIN=trunk\nREMOTE=up\nBASE=y\n')
        tip = git(self.repo, 'rev-parse', 'impl/demo')
        self.assertEqual(self.prompt('final', '--qa')[2],
                         'Branch: impl/demo @ %s. Diff base: trunk. Remote: up. Touched areas: none.' % tip)
        self.assertEqual(self.prompt('f1')[2], 'Branch: impl/demo-f1. Base: impl/demo @ %s. Remote: up.' % tip)
        self.assertIn('Diff base: main. Remote: origin.', self.prompt('final', '--qa', '--main', 'main', '--remote', 'origin')[2])

    def test_profile_is_the_integration_worktrees_copy(self):
        intwt = os.path.join(self.root, '.claude', 'worktrees', 'impl-demo')
        self.assertIn('Profile: %s/.claude/profile/implementation.md' % self.root, self.prompt('f1')[1])
        self.write('.claude/worktrees/impl-demo/.claude/profile/implementation.md', '# Profile\n')
        for args in (('f1',), ('f1', '--qa')):
            self.assertIn('Repo: %s. Profile: %s/.claude/profile/implementation.md and _common.md.' % (self.root, intwt),
                          self.prompt(*args)[1], args)

    def test_final_qa(self):
        git(self.repo, 'push', '-q', 'origin', 'impl/demo')
        tip = git(self.repo, 'rev-parse', 'impl/demo')
        out = self.prompt('final', '--qa', '--areas', 'scripts', '--verify', 'QA-f1-01', '--gates', 'yes')
        self.assertEqual(out, [
            'PLUGIN_ROOT=%s' % PLUGIN,
            'Mode: final. Task: demo. Repo: %s. Profile: %s/.claude/profile/implementation.md and _common.md. '
            'Plan: %s/PLAN.md.' % (self.root, self.root, self.impl),
            'Branch: impl/demo @ %s. Diff base: main. Remote: origin. Touched areas: scripts.' % tip,
            'Output: %s/qa/final.md. Retro: %s/retros/qa-final.md.' % (self.impl, self.impl),
            'Commands: profile § Worktree commands before the 1st command; git = %s -C <worktree> …, one command per call.'
            % self.git,
            'Retest: no.',
            'Verify: QA-f1-01.',
            'Gates: yes.',
            'Known red: —.',
        ])
        self.assertFalse(os.path.exists(os.path.join(self.impl, 'qa', 'final.diff')))
        out = self.prompt('final', '--qa')
        self.assertEqual(out[2][-len('Touched areas: none.'):], 'Touched areas: none.')
        self.assertEqual(out[-3:], ['Verify: —.', 'Gates: no.', 'Known red: —.'])

    def test_failures(self):
        for args in (('f2',), ('f2', '--qa'), ('f1', '--gates', 'maybe'), ('f1', '--retest')):
            code, out = run(LANE_PROMPT, self.repo, 'demo', *args)
            self.assertEqual(code, 1, args)
            self.assertTrue(out.startswith('LANE_PROMPT FAILED:'), out)
        os.makedirs(os.path.join(self.repo, 'sub'))
        code, out = run(LANE_PROMPT, os.path.join(self.repo, 'sub'), 'demo', 'f1')
        self.assertEqual(code, 1)
        self.assertIn('repository root', out)
        code, out = run(LANE_PROMPT, self.repo, 'demo', 'code', '--qa')  # origin/impl/demo was never pushed
        self.assertEqual(code, 1)
        self.assertIn('LANE_PROMPT FAILED: ref origin/impl/demo missing', out)

    def test_retro_no_blanks_the_retro_field_of_a_qa_prompt(self):
        git(self.repo, 'push', '-q', 'origin', 'impl/demo')
        out = '\n'.join(self.prompt('final', '--qa', '--retro', 'no'))
        self.assertIn('Retro: —.', out)
        self.assertNotIn('retros/qa-final.md', out)
        self.assertIn('retros/qa-final.md', '\n'.join(self.prompt('final', '--qa')))
        code, out = run(LANE_PROMPT, self.repo, 'demo', 'final', '--qa', '--retro', 'maybe')
        self.assertEqual(code, 1)
        self.assertIn('--retro is yes or no', out)

    def test_drift_guard_against_the_templates(self):
        git(self.repo, 'push', '-q', 'origin', 'impl/demo')
        self.assertEqual(labels('\n'.join(self.prompt('f1'))), labels(block_with('LANES.md', '\nLane: <lane>')))
        code_qa = ['PLUGIN_ROOT', 'Mode', 'Branch', 'Output', 'Commands', 'Retest']
        for args, expected in ((('f1', '--qa'), code_qa + ['Known red']),
                               (('final', '--qa'), code_qa + ['Verify', 'Gates', 'Known red'])):
            with self.subTest(mode=args):
                self.assertEqual(labels('\n'.join(self.prompt(*args))), expected)


if __name__ == '__main__':
    unittest.main()
