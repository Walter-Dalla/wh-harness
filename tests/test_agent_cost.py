"""Tests for agent_cost.py against fabricated session transcripts.

    python3 -m unittest tests.test_agent_cost
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

import tests.test_scripts as ts

AGENT_COST = os.path.join(ts.SCRIPTS, 'agent_cost.py')


def assistant(msg_id, model, inp, write, read, out, long_write=0, tools=None):
    msg = {'id': msg_id, 'model': model, 'usage': {
        'input_tokens': inp, 'cache_creation_input_tokens': write, 'cache_read_input_tokens': read, 'output_tokens': out,
        'cache_creation': {'ephemeral_1h_input_tokens': long_write, 'ephemeral_5m_input_tokens': write - long_write},
        'service_tier': 'standard'}}
    if tools is not None:
        msg['content'] = tools
    return json.dumps({'type': 'assistant', 'message': msg})


def tool(name, **args):
    return {'type': 'tool_use', 'id': 't-' + name, 'name': name, 'input': args}


def agent(kind, prompt='x'):
    return tool('Agent', subagent_type=kind, prompt=prompt, description='d')


def bash(command):
    return tool('Bash', command=command)


def req(msg_id, inp, *tools):
    return assistant(msg_id, 'claude-opus-5-5', inp, 0, 0, 0, tools=list(tools))


START = json.dumps({'type': 'user', 'message': {
    'content': '<command-message>wh:implementation</command-message>\n<command-name>/wh:implementation</command-name>'}})
PHASE_HEADER = ['', '| Orchestrator phase | Requests | Input | Cache write | Cache read | Output | Share |',
                '|---|---|---|---|---|---|---|']


class AgentCostTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.cwd = os.path.join(self.tmp, 'my.repo')
        os.makedirs(self.cwd)
        self.projects = os.path.join(self.tmp, 'projects')
        self.folder = os.path.join(self.projects, re.sub(r'[^A-Za-z0-9]', '-', os.path.realpath(self.cwd)))
        os.makedirs(os.path.join(self.folder, 's-1', 'subagents'))

    def put(self, rel, lines):
        with open(os.path.join(self.folder, rel), 'w', encoding='utf-8') as fh:
            fh.write('\n'.join(lines) + '\n')

    def cost(self, *args):
        p = subprocess.run([sys.executable, '-I', AGENT_COST, *args], capture_output=True, text=True)
        return p.returncode, p.stdout

    def test_table_counts_each_message_once_and_ranks_by_weighted_tokens(self):
        self.put('s-1.jsonl', [
            json.dumps({'type': 'user', 'message': {'content': 'the word "usage" in a user line'}}),
            assistant('m1', 'claude-opus-5-5', 10, 100, 0, 5),
            assistant('m1', 'claude-opus-5-5', 10, 100, 0, 20),   # same message, later block: the last usage wins
            assistant('m2', 'claude-opus-5-5', 5, 0, 1000, 10),
            assistant('m3', '<synthetic>', 999, 999, 999, 999),
            'not json "usage"',
        ])
        self.put('s-1/subagents/agent-a1.jsonl', [assistant('x1', 'claude-sonnet-5-5', 1, 2000, 0, 400)])
        self.put('s-1/subagents/agent-a1.meta.json', [json.dumps({'agentType': 'wh:impl-qa', 'description': 'final | QA'})])
        self.put('s-1/subagents/agent-a2.jsonl', [json.dumps({'type': 'user'})])   # no request: no row
        code, out = self.cost('--session', 's-1', '--cwd', self.cwd, '--projects', self.projects)
        self.assertEqual(code, 0, out)
        rows = out.strip().splitlines()
        self.assertEqual(rows[0], '| Agent | Model | Requests | Input | Cache write | Cache read | Output | Share |')
        # qa: 1 + 2500 + 0 + 2000 = 4501; orchestrator: 15 + 125 + 100 + 150 = 390
        self.assertEqual(rows[2], '| wh:impl-qa · final / QA | claude-sonnet-5-5 | 1 | 1 | 2000 | 0 | 400 | 92% |')
        self.assertEqual(rows[3], '| orchestrator (main session) | claude-opus-5-5 | 2 | 15 | 100 | 1000 | 30 | 8% |')
        self.assertEqual(rows[4], '| Total | | 3 | 16 | 2100 | 1000 | 430 | 100% |')
        self.assertEqual(len(rows), 5)

    def test_a_one_hour_cache_write_weighs_double(self):
        self.put('s-1.jsonl', [assistant('m1', 'claude-opus-5-5', 0, 1000, 0, 0)])                  # 1250
        self.put('s-1/subagents/agent-a1.jsonl', [assistant('x1', 'claude-opus-5-5', 0, 1000, 0, 0, long_write=1000)])  # 2000
        code, out = self.cost('--session', 's-1', '--cwd', self.cwd, '--projects', self.projects)
        self.assertEqual(code, 0, out)
        rows = out.strip().splitlines()
        self.assertTrue(rows[2].startswith('| a1 |') and rows[2].endswith('| 62% |'), rows[2])
        self.assertTrue(rows[3].endswith('| 38% |'), rows[3])

    def test_failures(self):
        code, out = self.cost('--session', 'nope', '--cwd', self.cwd, '--projects', self.projects)
        self.assertEqual(code, 2)
        self.assertIn('AGENT_COST FAILED: no transcript at', out)
        code, out = self.cost('--cwd', self.cwd)
        self.assertEqual(code, 2)
        self.assertIn('AGENT_COST FAILED: --session', out)
        code, out = self.cost('--session', '../x', '--projects', self.projects)
        self.assertEqual(code, 2)

    def run_cost(self):
        code, out = self.cost('--session', 's-1', '--cwd', self.cwd, '--projects', self.projects)
        self.assertEqual(code, 0, out)
        return out.splitlines()

    def phase_rows(self, lines):
        """The second table's rows as (phase, requests), after checking its header."""
        at = lines.index('| Orchestrator phase | Requests | Input | Cache write | Cache read | Output | Share |')
        self.assertEqual(lines[at - 1:at + 2], PHASE_HEADER)
        return [(cells[1].strip(), int(cells[2])) for cells in (row.split('|') for row in lines[at + 2:])]

    def test_phase_table_of_a_run(self):
        self.put('s-1.jsonl', [
            req('b0', 100),
            START,
            req('p1', 200, bash('bash /p/scripts/impl_env.sh demo')),
            req('p2', 300, agent('wh:impl-enrich')),
            req('p3', 400, agent('wh:impl-dev')),
            req('p4', 500, agent('wh:impl-qa', 'Lane: a\nMode: code\n')),
            req('p5', 600, agent('wh:impl-qa', 'Mode: final\n')),
            req('p6', 700, bash('python3 -I /p/scripts/report_skeleton.py demo --out x')),
        ])
        self.put('s-1/subagents/agent-a1.jsonl', [assistant('x1', 'claude-sonnet-5-5', 2200, 0, 0, 0)])
        self.assertEqual(self.run_cost(), [
            '| Agent | Model | Requests | Input | Cache write | Cache read | Output | Share |',
            '|---|---|---|---|---|---|---|---|',
            '| orchestrator (main session) | claude-opus-5-5 | 7 | 2800 | 0 | 0 | 0 | 56% |',
            '| a1 | claude-sonnet-5-5 | 1 | 2200 | 0 | 0 | 0 | 44% |',
            '| Total | | 8 | 5000 | 0 | 0 | 0 | 100% |',
        ] + PHASE_HEADER + [
            '| before the run | 1 | 100 | 0 | 0 | 0 | 2% |',
            '| 1 Environment | 1 | 200 | 0 | 0 | 0 | 4% |',
            '| 2 Enrich | 1 | 300 | 0 | 0 | 0 | 6% |',
            '| 3 Execute | 1 | 400 | 0 | 0 | 0 | 8% |',
            '| 4 Code QA | 1 | 500 | 0 | 0 | 0 | 10% |',
            '| 5 Final QA | 1 | 600 | 0 | 0 | 0 | 12% |',
            '| 6 Close | 1 | 700 | 0 | 0 | 0 | 14% |',
        ])

    def test_start_through_the_skill_call(self):
        self.put('s-1.jsonl', [
            req('s', 10, tool('Skill', skill='wh:plan')),
            req('e', 10, tool('Task', subagent_type='wh:impl-structure', prompt='x')),
            req('c', 10, bash('/p/scripts/plan_state.sh check /r demo')),
        ])
        self.assertEqual(self.phase_rows(self.run_cost()), [('1 Environment', 1), ('2 Enrich', 2)])

    def test_markers_before_the_start_are_ignored(self):
        self.put('s-1.jsonl', [
            req('a', 10, agent('wh:impl-dev')),
            req('b', 10, bash('bash merge_lane.sh /w demo a origin')),
            req('c', 10, tool('Read', file_path='/p/skills/implementation/CLOSE.md')),
            req('d', 10, agent('wh:impl-qa', 'Mode: final')),
        ])
        lines = self.run_cost()
        self.assertEqual(len(lines), 4, lines)
        self.assertEqual(lines[2], '| orchestrator (main session) | claude-opus-5-5 | 4 | 40 | 0 | 0 | 0 | 100% |')

    def test_execute_and_code_qa_alternate(self):
        self.put('s-1.jsonl', [
            START,
            req('a', 10, agent('wh:impl-dev')),
            req('b', 10, agent('wh:impl-qa', 'Mode: code')),
            req('c', 10, agent('wh:impl-dev')),
            req('d', 10, bash('cd /r && bash /p/scripts/merge_lane.sh /w demo a origin')),
        ])
        self.assertEqual(self.phase_rows(self.run_cost()), [('3 Execute', 3), ('4 Code QA', 1)])

    def test_impl_dev_after_final_qa_stays_in_final_qa(self):
        self.put('s-1.jsonl', [
            START,
            req('a', 10, agent('wh:impl-qa', 'Mode: final')),
            req('b', 10, agent('wh:impl-dev')),
            req('c', 10, agent('wh:impl-qa', 'Mode: code')),
            req('d', 10, tool('Skill', skill='wh:retro')),
        ])
        self.assertEqual(self.phase_rows(self.run_cost()), [('5 Final QA', 3), ('6 Close', 1)])

    def test_final_qa_after_the_close_started_goes_back_to_final_qa(self):
        self.put('s-1.jsonl', [
            START,
            req('a', 10, agent('wh:impl-enrich'), tool('Skill', skill='wh:retro')),   # phase 2, then 6 Close
            req('b', 10, agent('wh:impl-qa', 'Mode: final')),
            req('c', 10),
        ])
        self.assertEqual(self.phase_rows(self.run_cost()), [('5 Final QA', 2), ('6 Close', 1)])

    def test_edit_or_commit_in_a_lane_worktree_leaves_enrich(self):
        self.put('s-1.jsonl', [
            START,
            req('a', 10, agent('wh:impl-enrich')),
            req('b', 10, tool('Edit', file_path='/r/.claude/worktrees/impl-demo/.claude/profile/x.md')),
            req('c', 10, tool('Write', file_path='/r/.claude/worktrees/impl-demo/src/a.py')),
            req('d', 10, tool('Read', file_path='/p/skills/implementation/CLOSE.md')),
        ])
        self.assertEqual(self.phase_rows(self.run_cost()), [('2 Enrich', 2), ('3 Execute', 1), ('6 Close', 1)])
        self.put('s-1.jsonl', [
            START,
            req('a', 10, agent('wh:impl-enrich')),
            req('b', 10, bash('git -C /r/.claude/worktrees/impl-demo commit -m x')),
        ])
        self.assertEqual(self.phase_rows(self.run_cost()), [('2 Enrich', 1), ('3 Execute', 1)])
        self.put('s-1.jsonl', [
            START,
            req('a', 10, agent('wh:impl-enrich')),
            req('b', 10, tool('NotebookEdit', notebook_path='/r/.claude/worktrees/impl-demo/n.ipynb', new_source='x')),
        ])
        self.assertEqual(self.phase_rows(self.run_cost()), [('2 Enrich', 1), ('3 Execute', 1)])

    def test_script_name_that_does_not_end_a_command_word_is_no_marker(self):
        self.put('s-1.jsonl', [
            START,
            req('a', 10, bash('cat /p/scripts/merge_lane.sh.orig')),
            req('b', 10, bash('grep -n base my_wave_prep.sh')),
            req('c', 10, bash('grep -rn x /p/scripts/wave_prep.sh:12')),
            req('d', 10, bash('/p/scripts/plan_state.sh mark /r demo p.md; echo check')),
            req('e', 10, bash('echo agent_cost.pyc report_skeleton.py-old')),
            req('f', 10, bash('cat notes about merge_lane.sh-ish')),
        ])
        self.assertEqual(self.phase_rows(self.run_cost()), [('1 Environment', 6)])

    def test_script_named_as_an_argument_is_no_marker(self):
        self.put('s-1.jsonl', [
            START,
            req('a', 10, agent('wh:impl-dev')),
            req('b', 10, bash('git diff a b -- plugins/wh/skills/implementation/scripts/agent_cost.py')),
            req('c', 10, bash('grep -n x plugins/wh/skills/implementation/scripts/wave_prep.sh | cut -c1-9')),
            req('d', 10, bash('bash -n scripts/merge_lane.sh')),
            req('e', 10, bash('sed -n 1,20p scripts/cleanup_worktrees.sh')),
            req('f', 10, bash('grep "a|merge_lane.sh" f')),
            req('g', 10, agent('wh:impl-qa', 'Mode: code')),
            req('h', 10, bash('grep -n x plugins/wh/skills/implementation/scripts/wave_prep.sh | cut -c1-9')),
        ])
        self.assertEqual(self.phase_rows(self.run_cost()), [('3 Execute', 6), ('4 Code QA', 2)])

    def test_script_named_inside_quotes_a_regex_or_a_heredoc_is_no_marker(self):
        self.put('s-1.jsonl', [
            START,
            req('a', 10, agent('wh:impl-dev')),
            req('b', 10, bash('git commit -m "fix the marker (agent_cost.py)"')),
            req('c', 10, bash("grep -nE 'wave_prep.sh|merge_lane.sh|x' f")),
            req('d', 10, bash("cat > f <<'EOF'\nreport_skeleton.py demo --out x\nmerge_lane.sh it's\nEOF")),
        ])
        self.assertEqual(self.phase_rows(self.run_cost()), [('3 Execute', 4)])

    def test_each_call_form_is_a_marker(self):
        forms = [   # each runs right after a wh:impl-enrich request (phase 2)
            ('/p/scripts/merge_lane.sh /w demo a origin', '3 Execute'),
            ('cd x && bash /p/scripts/wave_prep.sh demo W2 base a', '3 Execute'),
            ('"/r/plugins/wh/skills/implementation/scripts/merge_lane.sh" "/r/w" demo a origin main', '3 Execute'),
            ('python3 -I "${CLAUDE_PLUGIN_ROOT}"/skills/implementation/scripts/report_skeleton.py s', '6 Close'),
            ('out=$(bash /p/scripts/merge_lane.sh /w demo a origin)', '3 Execute'),
            ('echo first\n/p/scripts/cleanup_worktrees.sh /r demo', '6 Close'),
        ]
        for command, phase in forms:
            with self.subTest(command=command):
                self.put('s-1.jsonl', [START, req('e', 10, agent('wh:impl-enrich')), req('a', 10, bash(command))])
                self.assertEqual(self.phase_rows(self.run_cost()), [('2 Enrich', 1), (phase, 1)])
        self.put('s-1.jsonl', [START, req('a', 10, bash('bash scripts/plan_state.sh check r s'))])
        self.assertEqual(self.phase_rows(self.run_cost()), [('2 Enrich', 1)])

    def test_bash_option_cluster_with_o_takes_its_value(self):
        forms = [   # each runs right after a wh:impl-enrich request (phase 2)
            ('bash -eo pipefail /p/scripts/merge_lane.sh x', '3 Execute'),
            ('bash -euo pipefail /p/scripts/merge_lane.sh', '3 Execute'),
            ('sh -o errexit /p/scripts/merge_lane.sh', '3 Execute'),
            ('bash +o posix /p/scripts/merge_lane.sh', '3 Execute'),
            ('bash -no pipefail /p/scripts/merge_lane.sh', '2 Enrich'),   # n: checks the syntax, runs nothing
            ('bash -eo pipefail', '2 Enrich'),   # the value, then no script
            ('bash -eo merge_lane.sh', '2 Enrich'),   # the script name is the option's value
        ]
        for command, phase in forms:
            with self.subTest(command=command):
                self.put('s-1.jsonl', [START, req('e', 10, agent('wh:impl-enrich')), req('a', 10, bash(command))])
                rows = self.phase_rows(self.run_cost())
                self.assertEqual(rows, [('2 Enrich', 2)] if phase == '2 Enrich' else [('2 Enrich', 1), (phase, 1)])

    def test_malformed_blocks_are_ignored(self):
        self.put('s-1.jsonl', [
            json.dumps({'type': 'user', 'message': {'content': ['not a dict', {'type': 'text', 'text': 5}]}}),
            json.dumps([1, 'usage']),
            json.dumps({'type': 'user', 'message': {'content': [
                {'type': 'text', 'text': '<command-name>/wh:implementation</command-name>'}]}}),
            json.dumps({'type': 'assistant', 'message': {'id': 'a', 'model': 'claude-opus-5-5', 'content': 'a string',
                                                         'usage': {'input_tokens': 10}}}),
            req('b', 10, 'not a dict', 7, None),
            req('c', 10, {'type': 'tool_use', 'name': 'Agent'}),
            req('d', 10, {'type': 'tool_use', 'name': 'Agent', 'input': ['wh:impl-dev']}),
            req('e', 10, tool('Bash', command=['merge_lane.sh']), tool('Agent', subagent_type=3, prompt=None)),
            req('f', 10, tool('Agent', subagent_type='wh:impl-qa', prompt={'Mode': 'final'})),
            req('g', 10, tool('Read', file_path=None), tool('Skill', skill=['wh:retro']), tool('Edit')),
        ])
        self.assertEqual(self.phase_rows(self.run_cost()), [('1 Environment', 7)])


if __name__ == '__main__':
    unittest.main()
