#!/usr/bin/env python3
"""Tokens per agent of one Claude Code session, read from its transcripts: who paid for a /wh:implementation run.

    agent_cost.py --session <id> [--cwd <dir>=.] [--projects <dir>=~/.claude/projects]

Reads `<projects>/<cwd, every non-alphanumeric character as ->/<id>.jsonl` (the main session: the orchestrator) and
`<id>/subagents/agent-*.jsonl` with their `.meta.json` (agent type and description). Read only. Each assistant message
counts once (the transcript repeats a message per content block; the last usage of a message id wins).
Prints a Markdown table, one row per agent, heaviest first:
`| Agent | Model | Requests | Input | Cache write | Cache read | Output | Share |`, then a `Total` row.
Share is the row's part of the weighted tokens (input ×1, cache write ×1.25, or ×2 for the part written with the
one-hour lifetime, cache read ×0.1, output ×5): the
price ratios inside one model. It is not dollars: models are priced differently, so read it beside the Model column.

When the main transcript holds a run's start, a blank line and a second table follow, the orchestrator's requests by
phase: `| Orchestrator phase | Requests | Input | Cache write | Cache read | Output | Share |`, rows `before the run`,
`1 Environment`, `2 Enrich`, `3 Execute`, `4 Code QA`, `5 Final QA`, `6 Close` (a phase with no request omitted),
Share over the same total as the first table. A state machine reads the main transcript in file order; a request takes
the phase in force after its last line. A start is a user entry with the `/wh:implementation` or `/wh:plan` command,
or a `Skill` call of either; the next phases start at their markers among the tool calls (`phase_of`): the
`wh:impl-structure`/`wh:impl-enrich`, `wh:impl-dev` and `wh:impl-qa` (`Mode: code`, `Mode: final`) agents, the
scripts each phase calls (`plan_state.sh check`, `merge_lane.sh`, `wave_prep.sh`, `report_skeleton.py`,
`cleanup_worktrees.sh`, `agent_cost.py`, when run: the first word of a command, read as a shell would (quotes,
operators, heredoc bodies: `shell_words.py`), alone or after `python3`, `bash` or `sh`; not when only named as an
argument), the first edit or commit in an `impl-`
worktree, the read of `CLOSE.md`, the `wh:retro`/`wh:cleanup` skills. Nothing counts before the first start.
On a large task 3 and 4 alternate by the last marker seen: those two rows are an estimate, their sum is not. A final
QA agent dispatched after the close started moves the run back to `5 Final QA`.
Limits: a session resumed into a new transcript file has no start (no second table).
Exit 0; `AGENT_COST FAILED: <reason>` and exit 2 on a bad call or a missing transcript.
"""
import glob
import json
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..', 'scripts'))
import shell_words  # noqa: E402

OPTIONS = ('--session', '--cwd', '--projects')
FIELDS = ('input_tokens', 'cache_creation_input_tokens', 'cache_read_input_tokens', 'output_tokens')
WEIGHTS = (1.0, 1.25, 0.1, 5.0)
LONG_WRITE_EXTRA = 0.75   # a one-hour cache write costs ×2, not ×1.25
PHASES = ('before the run', '1 Environment', '2 Enrich', '3 Execute', '4 Code QA', '5 Final QA', '6 Close')
STARTS = ('wh:implementation', 'wh:plan')
START_COMMANDS = tuple('<command-name>/%s</command-name>' % s for s in STARTS)


class Failed(Exception):
    pass


def script_word(words):
    """Index of the word a simple command runs: the first one, or the first after a runner (`python3`/`python` with
    its flags, `bash`/`sh` with theirs); None when the runner does not run a file (`python3 -m`/`-c`, `bash -c`) or
    only checks its syntax (`bash -n`). A `bash`/`sh` short-option cluster holding `o` (`-o`, `-eo`, `-euo`, `+o`)
    takes the next word as its value (`bash -eo pipefail x.sh`), after the `n` rule."""
    if not words:
        return None
    runner = os.path.basename(words[0])
    shell = runner in ('bash', 'sh')
    if not (re.fullmatch(r'python[0-9.]*', runner) or shell):
        return 0
    i = 1
    while i < len(words) and (words[i].startswith('-') or (shell and words[i].startswith('+'))) \
            and words[i] not in ('-', '+'):
        flag = words[i]
        short = shell and not flag.startswith('--')
        if flag in ('-c', '-m') or (short and 'n' in flag):
            return None
        i += 1 + ((runner.startswith('python') and flag in ('-W', '-X', '-Q'))   # flags that take a value
                  or (short and 'o' in flag))
    return i if i < len(words) else None


def calls(command, script):
    """The Bash command runs the script: in some simple command of `shell_words.commands(command)`, the word it runs
    (`script_word`) has `script` as its basename. A script only named as an argument (`git diff`, `grep`, `bash -n`,
    a quoted commit message, a heredoc body) is not a call. The words after the script in that command (maybe
    none), or None."""
    for words in shell_words.commands(command):
        at = script_word(words)
        if at is not None and os.path.basename(words[at]) == script:
            return words[at + 1:]
    return None


def phase_of(block, phase):
    """The phase index (into PHASES) after one content block of an assistant entry, given the current one."""
    if not isinstance(block, dict) or block.get('type') != 'tool_use':
        return phase
    name, args = block.get('name'), block.get('input')
    if not isinstance(args, dict):
        return phase

    def text(key):
        return args[key] if isinstance(args.get(key), str) else ''

    if name == 'Skill' and text('skill') in STARTS:
        return 1
    if phase == 0:
        return phase
    marks = []   # (new phase, lowest current phase, highest current phase)
    if name in ('Agent', 'Task'):
        kind = text('subagent_type')
        if kind in ('wh:impl-structure', 'wh:impl-enrich'):
            marks.append((2, 1, 2))
        elif kind == 'wh:impl-dev':
            marks.append((3, 1, 4))
        elif kind == 'wh:impl-qa' and 'Mode: code' in text('prompt'):
            marks.append((4, 1, 4))
        elif kind == 'wh:impl-qa' and 'Mode: final' in text('prompt'):
            marks.append((5, 1, 6))   # a final QA dispatched after the close started goes back to phase 5
    elif name == 'Bash':
        command = text('command')
        found = calls(command, 'plan_state.sh')
        if found is not None and 'check' in found:
            marks.append((2, 1, 2))
        if calls(command, 'merge_lane.sh') is not None or calls(command, 'wave_prep.sh') is not None:
            marks.append((3, 1, 4))
        if '/.claude/worktrees/impl-' in command and ' commit' in command:
            marks.append((3, 2, 2))
        if any(calls(command, s) is not None for s in ('report_skeleton.py', 'cleanup_worktrees.sh', 'agent_cost.py')):
            marks.append((6, 2, 6))
    elif name in ('Edit', 'Write', 'NotebookEdit'):
        path = text('file_path') or text('notebook_path')   # NotebookEdit carries notebook_path
        if '/.claude/worktrees/impl-' in path and '/.claude/profile/' not in path:
            marks.append((3, 2, 2))
    elif name == 'Read' and text('file_path').endswith('/skills/implementation/CLOSE.md'):
        marks.append((6, 2, 6))
    elif name == 'Skill' and text('skill') in ('wh:retro', 'wh:cleanup'):
        marks.append((6, 2, 6))
    for new, low, high in marks:
        if low <= phase <= high:
            return new
    return phase


def user_text(msg):
    content = msg.get('content')
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return '\n'.join(b['text'] for b in content if isinstance(b, dict) and isinstance(b.get('text'), str))
    return ''


def parse_args(argv):
    opts = {}
    i = 1
    while i < len(argv):
        if argv[i] not in OPTIONS or i + 1 >= len(argv):
            raise Failed('usage: ' + __doc__.strip().splitlines()[2].strip())
        opts[argv[i]] = argv[i + 1]
        i += 2
    if not re.fullmatch(r'[A-Za-z0-9-]+', opts.get('--session', '')):
        raise Failed('--session <id> is required (letters, digits and -)')
    return opts


def usage_of(path, phases=False):
    """(requests, [input, cache write, cache read, output, 1h part of the cache write], most used model), and with
    phases=True a fourth value, {phase key of PHASES: (requests, counts)} (the state machine of the docstring)."""
    seen, phase_at, phase = {}, {}, 0
    try:
        with open(path, encoding='utf-8', errors='replace') as fh:
            for line in fh:
                if not phases and '"usage"' not in line:
                    continue
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(entry, dict):
                    continue
                msg = entry.get('message')
                if phases and isinstance(msg, dict):
                    if entry.get('type') == 'user' and any(c in user_text(msg) for c in START_COMMANDS):
                        phase = 1
                    elif entry.get('type') == 'assistant' and isinstance(msg.get('content'), list):
                        for block in msg['content']:
                            phase = phase_of(block, phase)
                if entry.get('type') != 'assistant' or not isinstance(msg, dict) or not isinstance(msg.get('usage'), dict):
                    continue
                key = msg.get('id') or entry.get('requestId') or entry.get('uuid') or len(seen)
                usage = msg['usage']
                long_write = usage.get('cache_creation') if isinstance(usage.get('cache_creation'), dict) else {}
                seen[key] = (msg.get('model') or '?', [int(usage.get(f) or 0) for f in FIELDS]
                             + [int(long_write.get('ephemeral_1h_input_tokens') or 0)])
                phase_at[key] = phase
    except OSError as exc:
        raise Failed('cannot read %s: %s' % (path, exc))
    totals, models, per_phase = [0, 0, 0, 0, 0], {}, {}
    for key, (model, counts) in seen.items():
        if model == '<synthetic>':
            continue
        models[model] = models.get(model, 0) + 1
        totals = [a + b for a, b in zip(totals, counts)]
        requests, sums = per_phase.get(PHASES[phase_at[key]], (0, [0, 0, 0, 0, 0]))
        per_phase[PHASES[phase_at[key]]] = (requests + 1, [a + b for a, b in zip(sums, counts)])
    model = max(models, key=models.get) if models else '—'
    if phases:
        return sum(models.values()), totals, model, per_phase
    return sum(models.values()), totals, model


def label_of(path):
    meta = {}
    try:
        with open(re.sub(r'\.jsonl$', '.meta.json', path), encoding='utf-8') as fh:
            meta = json.load(fh)
    except (OSError, ValueError):
        pass
    kind = meta.get('agentType') or os.path.basename(path)[len('agent-'):-len('.jsonl')]
    desc = (meta.get('description') or '').replace('|', '/').strip()
    return '%s · %s' % (kind, desc) if desc else kind


def weighted(counts):
    return sum(c * w for c, w in zip(counts, WEIGHTS)) + counts[4] * LONG_WRITE_EXTRA


def table(rows):
    total = [0, 0, 0, 0, 0]
    for _, _, _, counts in rows:
        total = [a + b for a, b in zip(total, counts)]
    whole = weighted(total) or 1.0
    out = ['| Agent | Model | Requests | Input | Cache write | Cache read | Output | Share |', '|---|---|---|---|---|---|---|---|']
    for label, model, requests, counts in sorted(rows, key=lambda r: -weighted(r[3])):
        out.append('| %s | %s | %d | %d | %d | %d | %d | %d%% |' % (label, model, requests, *counts[:4], round(100 * weighted(counts) / whole)))
    out.append('| Total | | %d | %d | %d | %d | %d | 100%% |' % (sum(r[2] for r in rows), *total[:4]))
    return out


def phase_table(per_phase, whole):
    """The orchestrator's requests by phase, in the order of PHASES; Share over `whole`, the total of table()."""
    out = ['| Orchestrator phase | Requests | Input | Cache write | Cache read | Output | Share |', '|---|---|---|---|---|---|---|']
    for key in PHASES:
        if key in per_phase:
            requests, counts = per_phase[key]
            out.append('| %s | %d | %d | %d | %d | %d | %d%% |' % (key, requests, *counts[:4], round(100 * weighted(counts) / whole)))
    return out


def main(argv):
    try:
        opts = parse_args(argv)
        cwd = os.path.realpath(opts.get('--cwd', '.'))
        projects = os.path.expanduser(opts.get('--projects', os.path.join('~', '.claude', 'projects')))
        folder = os.path.join(projects, re.sub(r'[^A-Za-z0-9]', '-', cwd))
        main_path = os.path.join(folder, opts['--session'] + '.jsonl')
        if not os.path.isfile(main_path):
            raise Failed('no transcript at %s' % main_path)
        requests, counts, model, per_phase = usage_of(main_path, phases=True)
        rows = [('orchestrator (main session)', model, requests, counts)]
        for path in sorted(glob.glob(os.path.join(folder, opts['--session'], 'subagents', 'agent-*.jsonl'))):
            requests, counts, model = usage_of(path)
            if requests:
                rows.append((label_of(path), model, requests, counts))
    except Failed as exc:
        print('AGENT_COST FAILED: %s' % exc)
        return 2
    print('\n'.join(table(rows)))
    if any(key != PHASES[0] for key in per_phase):
        total = [0, 0, 0, 0, 0]
        for _, _, _, counts in rows:
            total = [a + b for a, b in zip(total, counts)]
        print()
        print('\n'.join(phase_table(per_phase, weighted(total) or 1.0)))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
