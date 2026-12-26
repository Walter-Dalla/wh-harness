#!/usr/bin/env python3
r"""Lists the files each lane of a plan owns, from the `Owns:` line of its header and the files git tracks.

    owns_check.py <root> <slug> [<lane>...]

Lane file = a top-level <root>/.impl/<slug>/*.md whose first line has ` · wave W<n>`; lane = its name without `.md`;
with lane arguments, only those. The tokens in backticks of the header lines that start with `Owns:`, `May touch` or
`Union:` are read as scope.sh does (`src/` = `src/*`, `*` crosses folders, `**/` accepts zero folders). Output, lanes
by name, per lane the files in path order, then the other tokens of `Owns:` in the order of the line:

    FILE: <lane> · <path> · <k> lines    a tracked file it owns (`— lines`: a symlink or non-regular file, never opened)
    NEW: <lane> · <token>                not tracked, no glob character, in a folder that has a tracked file
    UNKNOWN: <lane> · <token>            the same, in a folder with no tracked file
    EMPTY: <lane> · <token>              a glob that matches no tracked file, or a folder written without its final `/`

Then, for each name in backticks on a header line that starts with `Changes:` (what the lane renames, moves, removes or
changes the meaning of), each tracked file with that word (`git grep -w -F`) that `Owns:`, `May touch` and `Union:` do
not cover, by name in the order of the line, then by path:

    OUTSIDE: <lane> · <name> · <path>    a user the lane may not touch
    DOC: <lane> · <name> · <path>        the same, a `.md` file

Last line `OWNS CHECK: <f> file(s), <o> outside, <d> doc(s), <u> unknown` (over all lanes); exit 0 whenever it ran.
`OWNS_CHECK FAILED: <reason>`, exit 2: bad call, <root>/.impl/<slug>/ missing, not a git repository, an unknown lane, a
lane with no path in backticks on its `Owns:` line. The exit never depends on a write succeeding (stdout closed or
full). Read-only.
"""
import fnmatch
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from locations import Failed, Repo, read, say  # noqa: E402

TICK = re.compile(r'`([^`]+)`')      # as `globs` of lane_scope_lib.sh pairs them
WAVE = re.compile(r' · wave W[0-9]+')
SCOPE = ('Owns:', 'May touch', 'Union:')
GLOB = re.compile(r'[*?\[]')


def matches(path, tokens):
    """True when the path matches one of the tokens; must agree with `matches` of lane_scope_lib.sh."""
    for token in tokens:
        token += '*' if token.endswith('/') else ''
        if path == token:       # literal: a path with a glob character (`app/[id]/page.tsx`)
            return True
        glob = token.replace('[^', '[!')    # bash negates a set with both, fnmatch only with `!`
        if fnmatch.fnmatchcase(path, glob) or fnmatch.fnmatchcase(path, glob.replace('**/', '')):
            return True
    return False


def ticks(texts):
    """Tokens in backticks, each once, in order."""
    return list(dict.fromkeys(token for text in texts for token in TICK.findall(text)))


class Lane:
    """The scope tokens and changed names of a lane file's header (the lines before the first `## `)."""

    def __init__(self, name, lines):
        self.name = name
        header = lines[:1]
        for line in lines[1:]:
            if line.startswith('## '):
                break
            header.append(line)
        scope = [line for line in header if line.startswith(SCOPE)]
        self.owns = ticks(re.split(r'May touch|Union:', line)[0] for line in scope if line.startswith('Owns:'))
        self.may = ticks(line.split('May touch')[-1].split('Union:')[0] for line in scope if 'May touch' in line)
        self.union = ticks(line.split('Union:')[-1] for line in scope if 'Union:' in line)
        self.changes = ticks(line for line in header if line.startswith('Changes:'))    # grants no scope


def read_lanes(folder, wanted):
    """The lanes of a plan folder, by name; only the wanted ones when any is named."""
    lanes = {}
    for entry in sorted(os.listdir(folder)):
        path = os.path.join(folder, entry)
        if entry.startswith('.') or not entry.endswith('.md') or not os.path.isfile(path):
            continue
        lines = read(path).decode('utf-8', 'replace').split('\n')
        if WAVE.search(lines[0]):
            lanes[entry[:-3]] = lines
    for name in wanted:
        if name not in lanes:
            raise Failed('no lane %s in %s' % (name, folder))
    out = [Lane(name, lanes[name]) for name in sorted(lanes) if not wanted or name in wanted]
    for lane in out:
        if not lane.owns:
            raise Failed("no path in backticks on the 'Owns:' line of lane %s" % lane.name)
    return out


def file_lines(repo, lane):
    """The FILE, NEW, UNKNOWN and EMPTY lines of a lane."""
    out = ['FILE: %s · %s · %s' % (lane.name, path, repo.detail(path))
           for path in repo.tracked if matches(path, lane.owns)]
    for token in lane.owns:
        if any(matches(path, [token]) for path in repo.tracked):
            continue
        if GLOB.search(token) or token.endswith('/') or token in repo.folders:  # a folder needs its final slash
            kind = 'EMPTY'
        else:
            kind = 'NEW' if repo.folder_known(token) else 'UNKNOWN'
        out.append('%s: %s · %s' % (kind, lane.name, token))
    return out


def user_lines(repo, lane):
    """The OUTSIDE and DOC lines of a lane: users of the names it changes that its scope does not cover."""
    scope = lane.owns + lane.may + lane.union
    return ['%s: %s · %s · %s' % ('DOC' if path.endswith('.md') else 'OUTSIDE', lane.name, name, path)
            for name in lane.changes for path in repo.users(name) if not matches(path, scope)]


def main(argv):
    try:
        if len(argv) < 3 or not argv[1] or not argv[2]:
            raise Failed('usage: owns_check.py <root> <slug> [<lane>...]')
        folder = os.path.join(argv[1], '.impl', argv[2])
        if not os.path.isdir(folder):
            raise Failed('%s missing' % folder)
        repo = Repo(argv[1])
        out = []
        for lane in read_lanes(folder, argv[3:]):
            out += file_lines(repo, lane) + user_lines(repo, lane)
    except Failed as exc:
        say(['OWNS_CHECK FAILED: %s' % exc])
        return 2
    count = [sum(line.startswith(kind) for line in out) for kind in ('FILE: ', 'OUTSIDE: ', 'DOC: ', 'UNKNOWN: ')]
    say(out + ['OWNS CHECK: %d file(s), %d outside, %d doc(s), %d unknown' % tuple(count)])
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
