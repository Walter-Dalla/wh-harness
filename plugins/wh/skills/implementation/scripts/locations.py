#!/usr/bin/env python3
r"""Checks every path a Markdown file cites in backticks against the files git tracks, in one call.

    locations.py <root> <file.md>...

A file with a `## Locations` or a `## Code references` heading (a pending file) is read only in those two sections;
any other file is read whole. Lines inside a ``` fence are skipped; on a `## Locations` line, the text after the first
` — ` is not read. Output, one line per path token (`path`, `path:a` or `path:a-b`), in file order:

    <file>:<line> · OK · <token> · <k> lines            tracked (`— lines`: a symlink or non-regular file, never opened)
    <file>:<line> · LINE · <token> · <k> lines          tracked, but a cited line is past the end
    <file>:<line> · DIR · <token> · folder              a folder that has a tracked file
    <file>:<line> · NEW · <token> · folder tracked      not tracked, on a line with `(new`; `folder unknown` when the
                                                        parent folder has no tracked file
    <file>:<line> · MISSING · <token> · not tracked     has a `/`, not tracked, no `(new` on the line

Under `## Code references`, each backticked bare identifier (`lane_head`, `plan_lint.sh`) followed on the same line by a
tracked path gets, after the line of that path, its first line there and the other tracked files with that word
(`git grep -w -F`; at most 8 listed, the count is whole):

    <file>:<line> · SYMBOL · <name> · <path>:<first line> · <k> other file(s): <paths>
    <file>:<line> · SYMBOL · <name> · ABSENT · <k> other file(s): <paths>

An identifier that is the file name of that path gets no SYMBOL line. A dotted name (`Check.git`) the file does not hold
whole is looked up by its last segment (`git`), line and users included; when that segment is also the extension of a tracked file (`Check.json`, `new.sh`),
only if the file holds the part before it (`Check`) too.

No line for a token with a space or one of `<>$*|`, one that starts with `[` or `:`, or one with no `/` that is not
tracked. Last line `LOCATIONS: <n> checked, <p> problem(s)` (n = lines printed above it; problems: LINE, MISSING,
`folder unknown`, ABSENT). Exit 0 with no problem, 1 with one, 2 with `LOCATIONS FAILED: <reason>` (bad call, a root
that is not a git repository, an unreadable file). The exit never depends on a write succeeding (stdout closed or full).
Read-only.
"""
import os
import re
import stat
import subprocess
import sys

SPAN = re.compile(r'(?<!`)(`+)(?!`)(.+?)(?<!`)\1(?!`)')  # closed by a run of as many backticks
RANGE = re.compile(r'(.+?):([0-9]{1,18})(?:-([0-9]{1,18}))?', re.S)
FENCE = re.compile(r'\s*(`{3,})([^`]*)$')
HEADING = re.compile(r'##? ')
IDENTIFIER = re.compile(r'[A-Za-z_][A-Za-z0-9_.]*')
SKIPPED = re.compile(r'[\[:]|.*[\s<>$*|]', re.S)
LOCATIONS, REFERENCES = '## Locations', '## Code references'


class Failed(Exception):
    pass


def say(lines):
    """Writes the lines to stdout in UTF-8; a closed or full stdout never changes the exit code."""
    if sys.stdout is None:      # closed by the caller: descriptor 1 may be another file by now
        return
    data = ''.join(line + '\n' for line in lines).encode('utf-8', 'surrogateescape')
    try:
        while data:
            data = data[os.write(1, data):]
    except OSError:
        pass


class Repo:
    """What git tracks under a root: `tracked` (paths, git order), `extensions` (theirs, no dot), `folders` (every folder
    with a tracked file)."""

    def __init__(self, root):
        self.root = root
        self.tracked = dict.fromkeys(self.git('ls-files', '-z').split('\0')[:-1])
        self.extensions = {os.path.splitext(path)[1][1:] for path in self.tracked}
        self.folders = set()
        for path in self.tracked:
            folder = os.path.dirname(path)
            while folder and folder not in self.folders:
                self.folders.add(folder)
                folder = os.path.dirname(folder)
        self._counts = {}
        self._users = {}

    def git(self, *args, ok=(0,)):
        try:
            p = subprocess.run(['git', '-C', self.root, *args], stdin=subprocess.DEVNULL, capture_output=True)
        except (OSError, ValueError) as exc:
            raise Failed('git: %s' % exc)
        if p.returncode not in ok:
            raise Failed('git %s: %s' % (args[0], p.stderr.decode('utf-8', 'replace').strip().split('\n')[0]))
        return p.stdout.decode('utf-8', 'surrogateescape')

    def count(self, path):
        """(newlines, last line) of a tracked file; None when it is not opened: a symlink, not regular, deleted."""
        if path not in self._counts:
            full = os.path.join(self.root, path)
            try:
                regular = stat.S_ISREG(os.lstat(full).st_mode)
            except OSError:
                regular = False
            data = read(full) if regular else None
            self._counts[path] = data if data is None else (
                data.count(b'\n'), data.count(b'\n') + (not data.endswith(b'\n') and data != b''))
        return self._counts[path]

    def detail(self, path):
        """`<k> lines` of a tracked file (k = newline count), `— lines` when it is not opened."""
        count = self.count(path)
        return '%s lines' % (count[0] if count else '—')

    def folder_known(self, path):
        """True when the parent folder of `path` (the root included) has a tracked file."""
        parent = os.path.dirname(path[:-1] if path.endswith('/') else path)
        return parent in self.folders or (not parent and not path.startswith('/') and bool(self.tracked))

    def users(self, name):
        """The tracked files where `name` appears as a word, in git order."""
        if name not in self._users:
            self._users[name] = self.git('grep', '--no-color', '-l', '-z', '-w', '-F', '-e', name,
                                         ok=(0, 1)).split('\0')[:-1]
        return self._users[name]

    def first_line(self, name, path):
        """Number of the first line of a tracked file where `name` appears as a word; None when it does not."""
        out = self.git('--literal-pathspecs', 'grep', '--no-color', '--no-column', '-a', '-h', '-n', '-w', '-F',
                       '-e', name, '--', path, ok=(0, 1))
        return out.split(':', 1)[0] if out else None


def read(path):
    try:
        with open(path, 'rb') as fh:
            return fh.read()
    except (OSError, ValueError) as exc:
        raise Failed('unreadable file: %s' % exc)


def cited_lines(text):
    """[(line number, section, text to read)] outside fences; section None = a file read whole."""
    outside, fence = [], None
    for n, line in enumerate(text.split('\n'), 1):
        m = FENCE.match(line)
        if fence:
            if m and len(m.group(1)) >= fence and not m.group(2).strip():
                fence = None
        elif m:
            fence = len(m.group(1))
        else:
            outside.append((n, line.rstrip()))
    if not any(line in (LOCATIONS, REFERENCES) for _, line in outside):
        return [(n, None, line) for n, line in outside]
    out, section = [], None
    for n, line in outside:
        if HEADING.match(line):
            section = line if line in (LOCATIONS, REFERENCES) else None
        elif section:
            out.append((n, section, line.split(' — ')[0] if section == LOCATIONS else line))
    return out


def tokens(line):
    """The backticked tokens of a line; a run of backticks with no equal run after it opens nothing."""
    return [text.strip('` ') if len(run) > 1 else text for run, text in SPAN.findall(line)]


def check_token(repo, token, line):
    """(state, detail, is a problem, tracked path or None) of a backticked token; None when it is not a path."""
    if SKIPPED.match(token):
        return None
    path, last = token, 0
    m = None if token in repo.tracked else RANGE.fullmatch(token)
    if m:
        path, last = m.group(1), max(int(m.group(2)), int(m.group(3) or 0))
    if path in repo.tracked:
        count = repo.count(path)
        past = count is not None and last > count[1]
        return ('LINE' if past else 'OK'), repo.detail(path), past, path
    if (path[:-1] if path.endswith('/') else path) in repo.folders:
        return 'DIR', 'folder', False, None
    if '/' not in path:
        return None
    if '(new' in line:
        known = repo.folder_known(path)
        return 'NEW', 'folder tracked' if known else 'folder unknown', not known, None
    return 'MISSING', 'not tracked', True, None


def symbol_detail(repo, symbol, path):
    """(text after `SYMBOL · `, is absent) of an identifier cited before a tracked path."""
    word, first = symbol, repo.first_line(symbol, path)
    segment = symbol.rsplit('.', 1)[-1]
    named = segment not in repo.extensions or repo.first_line(symbol[:-len(segment) - 1], path) is not None
    if first is None and segment not in ('', symbol) and named:  # `Class.method`, not `new.sh`
        first = repo.first_line(segment, path)
        word = symbol if first is None else segment
    others = [user for user in repo.users(word) if user != path]
    text = '%s · %s · %d other file(s):' % (symbol, 'ABSENT' if first is None else '%s:%s' % (path, first), len(others))
    return ' '.join([text] + others[:8]), first is None


def check_file(repo, name):
    """(output lines, number of problems) of one Markdown file."""
    out, problems = [], 0
    for n, section, line in cited_lines(read(name).decode('utf-8', 'replace')):
        symbols = []    # identifiers still waiting for the tracked path that follows them
        for token in tokens(line):
            found = check_token(repo, token, line)
            if not found:
                if section == REFERENCES and IDENTIFIER.fullmatch(token):
                    symbols.append(token)
                continue
            state, detail, problem, path = found
            out.append('%s:%d · %s · %s · %s' % (name, n, state, token, detail))
            problems += problem
            if path is None:
                continue
            for symbol in symbols:
                if symbol == os.path.basename(path):    # the name of the file itself, not a symbol in it
                    continue
                detail, absent = symbol_detail(repo, symbol, path)
                out.append('%s:%d · SYMBOL · %s' % (name, n, detail))
                problems += absent
            symbols = []
    return out, problems


def main(argv):
    try:
        if len(argv) < 3 or not argv[1]:
            raise Failed('usage: locations.py <root> <file.md>...')
        repo = Repo(argv[1])
        out, problems = [], 0
        for name in argv[2:]:
            lines, wrong = check_file(repo, name)
            out += lines
            problems += wrong
    except Failed as exc:
        say(['LOCATIONS FAILED: %s' % exc])
        return 2
    say(out + ['LOCATIONS: %d checked, %d problem(s)' % (len(out), problems)])
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
