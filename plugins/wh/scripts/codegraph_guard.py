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
- `Read` of an indexed file is a code read.
Environment: `WH_CODEGRAPH_GUARD=0` turns the guard off; `WH_CODEGRAPH_WINDOW=<seconds>` (default 600);
`WH_CACHE_DIR` (default `~/.cache/wh-harness`).
The guard never blocks on its own error: an index that cannot be read passes; a stamp that cannot be written passes
with one stderr line (else no query could ever unlock); any other error passes with one stderr line. Stdlib only.
"""
import json
import math
import os
import pathlib
import re
import sqlite3
import sys
import time

DATABASE = os.path.join('.codegraph', 'codegraph.db')
DEFAULT_WINDOW = 600  # seconds
DENY = ('CodeGraph first: {what}. Query the index before reading it: the codegraph_explore tool, or codegraph explore '
        '-p {root} "<symbols or question>". Reads of indexed code then pass for {minutes} minutes.')


def _write(fd, text):
    os.write(fd, (text + '\n').encode('utf-8', 'replace'))


def warn(text):
    try:
        _write(2, text)
    except OSError:
        pass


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
        if not math.isfinite(self.window):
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


def decide(event):
    """The deny reason for an event, or None."""
    if not isinstance(event, dict) or not isinstance(event.get('tool_name'), str):
        return None
    tool, data, cwd = event['tool_name'], event.get('tool_input'), event.get('cwd', os.getcwd())
    stamp = Stamp(event)
    if 'codegraph' in tool.lower():
        stamp.touch()
        return None
    if tool != 'Read' or not isinstance(data, dict) or not isinstance(cwd, str):
        return None
    root = find_root(cwd)
    if root is None or stamp.fresh():
        return None
    try:
        what = scan_read(data, Index(root, cwd))
    except sqlite3.Error:
        return None
    if what is None or not stamp.writable():
        return None
    return DENY.format(what=what, root=root, minutes=int(stamp.window // 60))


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
