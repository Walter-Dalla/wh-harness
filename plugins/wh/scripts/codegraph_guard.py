"""CodeGraph guard: a `PreToolUse` hook that refuses a read of indexed code until the CodeGraph index was queried.

`hooks.json` calls it only below a folder with `.claude/profile/`:

    python3 -I codegraph_guard.py < <PreToolUse event JSON>

Reads the event (`tool_name`, `tool_input`, `cwd`, `session_id`, `agent_id` inside a subagent) from stdin. A deny is
one JSON object on stdout, `{"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
"permissionDecisionReason": ...}}`, exit 0; a pass is no output, exit 0.
- Root: the nearest ancestor of `cwd` that holds `.codegraph/codegraph.db`; none = pass. A file is indexed when the
  index's own table `files` lists it: the guard knows no language and no extension.
- Unlock: a tool whose name holds `codegraph` (the MCP tool `mcp__codegraph__codegraph_explore`) touches the stamp
  `<cache>/guard/<agent_id, else session_id, else "session">` and passes. Reads of indexed code pass while the stamp is
  younger than the window. Each subagent has its own stamp: what one agent queried is not in another's context.
- Code reads: `Read` of an indexed file; `Grep` on one, or on a folder (no `path` = the cwd) that holds one, unless
  its `glob` matches no indexed file there; in `Bash` (`shell_words.commands`, so a heredoc body is never read), a
  reader (`READERS`, `rtk read`) with an indexed file among its operands, or a recursive grep (`-r`, `-R`, `rg`) with
  a folder that holds one, unless its `--include`/`-g` globs match none. `codegraph explore` in Bash unlocks too.
- Not an operand: an option and its value, the search pattern of a grep, the target of a redirection, a word with
  `$`, `*`, `?` or a backquote.
- A Bash command that equals a backticked span of a `.md` file in the root's `.claude/profile/` is the project's own
  check and passes.
Known limits, each one a pass: operands resolve against the event's `cwd` (a `cd` in the command is not followed); a
recursive grep with no path (`rg` in a pipe reads stdin, and one simple command cannot tell the two apart); a text
inside `bash -c`, `eval` or a double-quoted substitution; a file read through `<`. `Grep`'s `type` is not read: only
its `glob` narrows a folder.
Environment: `WH_CODEGRAPH_GUARD=0` turns the guard off; `WH_CODEGRAPH_WINDOW=<seconds>` (default 600);
`WH_CACHE_DIR` (default `~/.cache/wh-harness`).
The guard never blocks on its own error: an index that cannot be read passes; a stamp that cannot be written passes
with one stderr line (else no query could ever unlock); any other error passes with one stderr line. Stdlib only
(and `shell_words.py` of this folder).
"""
import fnmatch
import glob
import json
import math
import os
import pathlib
import re
import sqlite3
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from shell_words import commands  # noqa: E402

DATABASE = os.path.join('.codegraph', 'codegraph.db')
DEFAULT_WINDOW = 600  # seconds
DENY = ('CodeGraph first: {what}. Query the index before reading it: the codegraph_explore tool, or codegraph explore '
        '-p {root} "<symbols or question>". Reads of indexed code then pass for {minutes} minutes.')

GREPS = {'grep', 'egrep', 'fgrep', 'rg'}
READERS = GREPS | {'cat', 'head', 'tail', 'less', 'more', 'nl', 'sed', 'awk'}
LEADING = {'!', 'do', 'then', 'else', 'time'}  # words before a command, skipped
ASSIGN = re.compile(r'[A-Za-z_][A-Za-z0-9_]*=')
REDIRECTION = re.compile(r'[<>&|]*[<>][<>&|]*')
COMPUTED = re.compile(r'[$*?`]')  # the shell computes the word: its value is not known here
BRACES = re.compile(r'\{([^{}]*)\}')
SPAN = re.compile(r'(?<!`)(`+)(?!`)(.+?)(?<!`)\1(?!`)')
# Options of the greps whose value may be the next word.
GREP_LETTERS, RG_LETTERS = 'ABCmefdD', 'ABCmefdgtTjMEr'
PATTERN_OPTIONS = {'-e', '-f', '--regexp', '--file'}  # with one of them no operand is the pattern
GLOB_OPTIONS = {'-g', '--glob', '--iglob', '--include'}
LONG_VALUES = PATTERN_OPTIONS | GLOB_OPTIONS | {'--after-context', '--before-context', '--context', '--max-count'}
GREP_LONG = LONG_VALUES | {'--exclude', '--exclude-dir', '--exclude-from', '--directories', '--devices', '--label',
                           '--binary-files'}
RG_LONG = LONG_VALUES | {'--type', '--type-not', '--type-add', '--type-clear', '--max-depth', '--threads',
                         '--max-columns', '--max-filesize', '--encoding', '--replace', '--sort', '--sortr',
                         '--ignore-file', '--pre', '--pre-glob', '--engine', '--color', '--colors'}


def _write(fd, text):
    os.write(fd, (text + '\n').encode('utf-8', 'replace'))


def warn(text):
    try:
        _write(2, text)
    except OSError:
        pass


# ---------- globs ----------

def _variants(pattern):
    """The globs `fnmatch` needs for one glob of a search tool: braces expanded, `**/` also matching no folder."""
    m = BRACES.search(pattern)
    if m:
        return [v for part in m.group(1).split(',')
                for v in _variants(pattern[:m.start()] + part + pattern[m.end():])]
    pattern = pattern.lstrip('/')
    return [pattern, pattern.replace('**/', '')]


def _matches(names, pattern):
    return any(fnmatch.fnmatchcase(name, v) for v in _variants(pattern) for name in names)


def selected(path, folder, globs):
    """A search of `folder` narrowed by `globs` reads `path`: one glob matches its base name, its path from the root
    or its path from the folder, and no `!glob` does. No glob = every file."""
    names = (os.path.basename(path), path, path[len(folder):])
    wanted = [g for g in globs if not g.startswith('!')]
    return ((not wanted or any(_matches(names, g) for g in wanted))
            and not any(_matches(names, g[1:]) for g in globs if g.startswith('!')))


# ---------- the index ----------

def find_root(cwd):
    """The nearest folder from `cwd` up that holds an index, or None."""
    folder = os.path.abspath(cwd)
    while not os.path.isfile(os.path.join(folder, DATABASE)):
        parent = os.path.dirname(folder)
        if parent == folder:
            return None
        folder = parent
    return folder


class Index:
    """The `files` table of the index at `root`, opened read-only. Raises sqlite3.Error when it cannot be read."""

    def __init__(self, root, cwd):
        self.root, self.cwd = root, cwd
        uri = pathlib.Path(root, DATABASE).resolve().as_uri() + '?mode=ro'
        self.connection = sqlite3.connect(uri, uri=True, timeout=1)

    def relative(self, path):
        """`path` (against the event's cwd) relative to the root, as written and with its links resolved: the
        distinct ones inside the root, `.` for the root itself."""
        full = os.path.normpath(os.path.join(self.cwd, os.path.expanduser(path)))
        out = []
        for base, target in ((self.root, full), (os.path.realpath(self.root), os.path.realpath(full))):
            rel = os.path.relpath(target, base).replace(os.sep, '/')
            if rel != '..' and not rel.startswith('../') and rel not in out:
                out.append(rel)
        return out

    def file(self, path):
        """What the deny text says of an indexed file, or None."""
        for rel in self.relative(path):
            row = self.connection.execute('SELECT language FROM files WHERE path = ?', (rel,)).fetchone()
            if row:
                return '%s is indexed (%s)' % (rel, row[0])
        return None

    def folder(self, path, globs=()):
        """What the deny text says of a folder with an indexed file that `globs` let through, or None."""
        for rel in self.relative(path):
            prefix = '' if rel == '.' else rel + '/'
            # `0` is the character after `/`: every path below the folder, with no LIKE wildcard to escape.
            rows = self.connection.execute('SELECT path, language FROM files WHERE ? = \'\' OR (path > ? AND path < ?) '
                                           'ORDER BY path', (prefix, prefix, rel + '0'))
            for name, language in rows:
                if selected(name, prefix, globs):
                    return '%s/ holds indexed files (%s)' % (rel, language)
        return None


# ---------- the stamp ----------

class Stamp:
    """The empty file whose mtime is the last query of the index by this agent (or session)."""

    def __init__(self, event):
        who = next((event[k] for k in ('agent_id', 'session_id') if isinstance(event.get(k), str) and event[k]),
                   'session')
        cache = os.environ.get('WH_CACHE_DIR') or os.path.join(os.path.expanduser('~'), '.cache', 'wh-harness')
        self.folder = os.path.join(cache, 'guard')
        self.path = os.path.join(self.folder, re.sub(r'[^A-Za-z0-9_-]', '_', who)[:200])
        try:
            self.window = float(os.environ.get('WH_CODEGRAPH_WINDOW') or DEFAULT_WINDOW)
        except ValueError:
            self.window = DEFAULT_WINDOW
        if not math.isfinite(self.window) or self.window < 0:
            self.window = DEFAULT_WINDOW

    def touch(self):
        try:
            os.makedirs(self.folder, exist_ok=True)
            os.close(os.open(self.path, os.O_CREAT | os.O_WRONLY, 0o600))
            os.utime(self.path)
        except OSError as exc:
            self.unwritable(exc)

    def unwritable(self, exc):
        warn('codegraph guard: the stamp %s is not writable (%s); the call was not checked'
             % (self.path, type(exc).__name__))

    def fresh(self):
        try:
            return time.time() - os.stat(self.path).st_mtime < self.window
        except OSError:
            return False

    def writable(self):
        """A query could unlock the reads. When it could not, a deny would never end."""
        try:
            os.makedirs(self.folder, exist_ok=True)
            target = self.path if os.path.exists(self.path) else self.folder
            if not os.access(target, os.W_OK):
                raise PermissionError(target)
        except OSError as exc:
            self.unwritable(exc)
            return False
        return True


# ---------- the event ----------

def scan_read(data, index):
    path = data.get('file_path')
    return index.file(path) if isinstance(path, str) else None


def scan_grep(data, index):
    path, pattern = data.get('path') or '.', data.get('glob')
    if not isinstance(path, str):
        return None
    return index.file(path) or index.folder(path, [pattern] if isinstance(pattern, str) and pattern else [])


def _without_redirections(words):
    out, i = [], 0
    while i < len(words):
        if REDIRECTION.fullmatch(words[i]):
            i += 2  # the operator and its target
        elif words[i].isdigit() and i + 1 < len(words) and REDIRECTION.fullmatch(words[i + 1]):
            i += 1  # the descriptor of `2>`
        else:
            out.append(words[i])
            i += 1
    return out


def _grep_words(name, words):
    """(operands, globs, recursive) of the words after a grep: its pattern and the values of its options are no
    operands."""
    rg = name == 'rg'
    letters, long_values = (RG_LETTERS, RG_LONG) if rg else (GREP_LETTERS, GREP_LONG)
    operands, globs, recursive, pattern = [], [], rg, False
    rest = iter(words)
    for word in rest:
        if word == '--':
            operands += rest
        elif not word.startswith('-') or word == '-':
            operands.append(word)
        else:
            option, value = None, None
            if word.startswith('--'):
                option, equals, value = word.partition('=')
                if not equals and option in long_values:
                    value = next(rest, '')
                recursive = recursive or option in ('--recursive', '--dereference-recursive')
            else:
                for k, letter in enumerate(word[1:], 2):
                    if letter in letters:
                        option, value = '-' + letter, word[k:] or next(rest, '')
                        break
                    recursive = recursive or letter in 'rR'
            pattern = pattern or option in PATTERN_OPTIONS
            if option in GLOB_OPTIONS and value:
                globs.append(value)
    return (operands if pattern else operands[1:]), globs, recursive


def _command(words):
    """(name, words after it) of a simple command, past the words before it and an `rtk` prefix; `rtk read` is named
    so, since a bare `read` is the shell's own."""
    i = 0
    while i < len(words) and (words[i] in LEADING or ASSIGN.match(words[i])):
        i += 1
    rtk = words[i:i + 1] == ['rtk']
    if rtk:
        i += 1
        if words[i:i + 1] == ['proxy']:
            rtk = False
            i += 1
    if i >= len(words):
        return '', []
    name = os.path.basename(words[i])
    return ('rtk read' if rtk and name == 'read' else name), words[i + 1:]


def _scan_reader(name, words, index):
    words, globs, recursive = _without_redirections(words), [], False
    if name in GREPS:
        operands, globs, recursive = _grep_words(name, words)
    else:
        operands = [w for w in words if not w.startswith('-')]
    for path in operands:
        if path and not COMPUTED.search(path):
            what = index.file(path) or (index.folder(path, globs) if recursive else None)
            if what:
                return what
    return None


def _plain(command):
    text = ' '.join(command.split())
    return text[2:] if text.startswith('! ') else text


def _profile_check(command, root):
    """The command is a backticked span of the project's profile."""
    for path in sorted(glob.glob(os.path.join(glob.escape(root), '.claude', 'profile', '*.md'))):
        try:
            with open(path, encoding='utf-8', errors='replace') as fh:
                if any(_plain(m.group(2)) == _plain(command) for m in SPAN.finditer(fh.read())):
                    return True
        except OSError:
            continue
    return False


def scan_bash(data, index, stamp):
    command = data.get('command')
    for words in commands(command):
        name, rest = _command(words)
        if name == 'codegraph' and rest[:1] == ['explore']:
            stamp.touch()
            return None  # what follows in the command is unlocked
        if (name in READERS or name == 'rtk read') and not stamp.fresh():
            what = _scan_reader(name, rest, index)
            if what:
                return None if _profile_check(command, index.root) else what
    return None


def decide(event):
    """The deny reason for an event, or None."""
    if not isinstance(event, dict) or not isinstance(event.get('tool_name'), str):
        return None
    tool, data, cwd = event['tool_name'], event.get('tool_input'), event.get('cwd', os.getcwd())
    stamp = Stamp(event)
    if 'codegraph' in tool.lower():
        stamp.touch()
        return None
    if tool not in ('Read', 'Grep', 'Bash') or not isinstance(data, dict) or not isinstance(cwd, str):
        return None
    root = find_root(cwd)
    if root is None:
        return None
    try:
        index = Index(root, cwd)
        if tool == 'Bash':
            what = scan_bash(data, index, stamp)
        elif stamp.fresh():
            return None
        else:
            what = scan_read(data, index) if tool == 'Read' else scan_grep(data, index)
    except sqlite3.Error:
        return None
    if what is None or not stamp.writable():
        return None
    return DENY.format(what=what, root=root, minutes=math.ceil(stamp.window / 60))


def main():
    try:
        if os.environ.get('WH_CODEGRAPH_GUARD') == '0':
            return 0
        try:
            event = json.loads(sys.stdin.read())
        except ValueError:
            return 0
        reason = decide(event)
        if reason:
            _write(1, json.dumps({'hookSpecificOutput': {'hookEventName': 'PreToolUse', 'permissionDecision': 'deny',
                                                         'permissionDecisionReason': reason}}))
    except Exception as exc:  # noqa: BLE001 - the guard never blocks on its own error
        warn('codegraph guard: error %s; the call was not checked' % type(exc).__name__)
    return 0


if __name__ == '__main__':
    sys.exit(main())
