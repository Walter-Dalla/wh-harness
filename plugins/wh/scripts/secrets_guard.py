"""Secrets guard: a `PreToolUse` hook that denies a tool call carrying a secret, and a range scan for the scripts.

Hook mode (no argument; `hooks.json` calls it only below a folder with `.claude/profile/`):

    python3 -I secrets_guard.py < <PreToolUse event JSON>

Reads the event (`tool_name`, `tool_input`, `cwd`) from stdin. A deny is one JSON object on stdout,
`{"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
"permissionDecisionReason": ...}}`, exit 0; a pass is no output, exit 0. Never `updatedInput`.
- `Bash`: every simple command (`shell_words.commands`) that is `git [options] commit|push`; repository = the last
  `-C` directory, else the event's `cwd`. Leading `NAME=value` words are skipped, as are the wrappers `env`,
  `sudo`, `timeout` (and its duration), `nice`, `command`, `exec`, `nohup` and `time` with their options, the
  reserved words `if`, `then`, `elif`, `else`, `do`, `while`, `until`, `!` and `{`, and `function` with its name; a
  `cd` earlier in the text is not followed (the repository stays the cwd); `bash -c`, `sh -c` and `eval` are read
  again on their inner text (the `bash` options that take an argument, `--rcfile`, `--init-file`, `-o`, `-O`, are
  stepped over before `-c`), as are the command substitutions the shell would run (backquotes, `$( … )` and
  `$(( … ))`, unquoted or double-quoted, and the process substitutions `<( … )` and `>( … )`; never inside single
  quotes, a comment or a heredoc with a quoted delimiter; a `)` inside quotes, a parameter expansion `${ … }`, a
  heredoc body, a comment or a `case` pattern does not close one), at most 3 levels deep.
  A text the parser cannot read (an empty word list for a non-empty text, or the depth limit) that holds `git` and
  later `commit` or `push` as whole words is scanned anyway in the event's `cwd` (a push: `HEAD --not --remotes`,
  every remote). `--no-verify` and its abbreviations from `--no-v` on (and `-n` on `commit`, also inside a cluster
  of short options, which `-u` and `-S` end with their attached value: `-uno` holds no `-n`) are denied, as is a
  `-c core.hooksPath=…` before the subcommand. `commit`
  scans what is staged when the hook runs (`gitleaks git --pre-commit --staged`): `commit -a` or
  `commit <paths>` stage at commit time and are not seen here; the push scan catches them. `push` scans the commits
  on no ref of the remote (`--log-opts="<ref> --not
  --remotes=<remote>"`). gitleaks exit 1 with a non-empty report = deny with `<RuleID> · <File>:<StartLine>` of at
  most 5 findings.
- `Write` (`content`) and `Edit` (`new_string`) on a file git would track (`git check-ignore` exits 1): the first
  line that looks like a credential (named patterns `password assignment`, `credentials in a URL` with or without a
  user before the `:`, `private key`) is denied, unless its value is a placeholder or the line holds `gitleaks:allow`.
  A password counts only as a literal: a quoted value, or a bare one in a connection string or, outside code files,
  on a `KEY=value` line (a Dockerfile `ENV`/`ARG` line too, its first pair only) or attached to a command option
  (`--password=<value>`); a name, an attribute, a call, a subscript, a `name: type` and the shell variables
  `PWD`/`OLDPWD` pass, as does a label that ends a string (`"Password: "`, the quote after it closing the string).
- `Read` of `.env` or `.env.<anything>` (but the example, sample, template and dist files) is denied;
  `WH_ENV_READ=1` turns this check off. It sees the `Read` tool only.
Silent pass: `WH_SECRETS_GUARD=0`; an event that is not a JSON object, has no object `tool_input` or a non-string
field; gitleaks not on `PATH` (one stderr line: `secrets guard: gitleaks is not installed, this commit was not
scanned`); a gitleaks run that fails, times out or leaves no list report (one stderr line); a scan that no longer
fits in the hook's budget (one stderr line: every scan of one call shares 25 s, 5 s under the hooks.json timeout;
`WH_SECRETS_GUARD_BUDGET=<seconds>` lowers it, for tests); any error of the guard itself (one stderr line). The
guard denies only on a finding. The value of a secret is never printed: only the rule, the file and the line.

Range mode, for the QA, the PR gate and cleanup:

    secrets_guard.py --range <a>..<b> [--repo <dir>]     (<dir> defaults to .)

Runs `gitleaks git --log-opts="<a>..<b>"` with the flags of the push scan and prints exactly one of:
`SECRETS CLEAN: <a>..<b>` (exit 0); one `SECRETS FOUND: <RuleID> · <File>:<StartLine>` line per finding (exit 1);
`SECRETS SKIPPED: gitleaks absent` (exit 0); `SECRETS_GUARD FAILED: <reason>` (exit 2: bad call, <dir> not a git
repository, a range git does not know, gitleaks failing or timing out after 120 s). The exit never depends on a
write succeeding (stdout closed or full). Stdlib only (and `shell_words.py` of this folder).
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from shell_words import commands  # noqa: E402

# The gitleaks arguments, before `--report-path <file> <repo>`: one edit when a gitleaks version needs other flags.
COMMIT_SCAN = ['git', '--pre-commit', '--staged', '--redact', '--no-banner', '--report-format', 'json']
LOG_SCAN = ['git', '--redact', '--no-banner', '--report-format', 'json']  # + --log-opts=<range>

HOOK_BUDGET = 25  # seconds for every scan of one hook run together, 5 s under the 30 s timeout of hooks.json
MIN_SCAN = 0.5  # a scan with less time left is not started
BUDGET_OVERRIDE = 'WH_SECRETS_GUARD_BUDGET'  # tests only: a smaller budget, in seconds
RANGE_TIMEOUT = 120
GIT_TIMEOUT = 5
MAX_DEPTH = 3
MAX_LISTED = 5

NO_VERIFY = 'secrets guard: --no-verify skips the checks of this repository; commit or push without it'
HOOKS_PATH = ('secrets guard: -c core.hooksPath skips the checks of this repository, as --no-verify does; commit or '
              'push without it')
FOUND = ('secrets guard: gitleaks found {n} secret(s): {items}. Remove the value from the change (a placeholder, '
         'or the variable name), then try again; a false positive gets a `gitleaks:allow` comment on its line.')
CREDENTIAL = ('secrets guard: line {n} of the new text looks like a credential ({name}). Keep the value outside '
              'tracked files (an ignored .env, user-secrets) and write a placeholder or the variable name here; a '
              'false positive gets a `gitleaks:allow` comment on its line.')
ENV_READ = ('secrets guard: reading {name} would put its secrets in the transcript. Read the variable names from the '
            'example file or from the Secrets section of the common profile; WH_ENV_READ=1 turns this check off. '
            'This check sees only the Read tool: a speed bump, not a wall.')

# Commands that run the rest of their words as a command, with their options that take a separate argument.
WRAPPERS = {
    'env': {'-u', '--unset', '-C', '--chdir', '-S', '--split-string'},
    'sudo': {'-u', '--user', '-g', '--group', '-C', '--close-from', '-D', '--chdir', '-h', '--host', '-p',
             '--prompt', '-r', '--role', '-t', '--type', '-T', '--command-timeout', '-U', '--other-user'},
    'timeout': {'-s', '--signal', '-k', '--kill-after'},  # then the duration
    'nice': {'-n', '--adjustment'},
    'command': set(), 'exec': {'-a'}, 'nohup': set(), 'time': {'-f', '--format', '-o', '--output'},
}
ASSIGN = re.compile(r'[A-Za-z_][A-Za-z0-9_]*=')
RESERVED = {'if', 'then', 'elif', 'else', 'do', 'while', 'until', '!', '{'}  # words before a command, skipped
SHELL_ARG_OPTIONS = {'--rcfile', '--init-file'}  # long options of `bash` whose argument follows them
GIT_ARG_OPTIONS = {'-C', '-c', '--git-dir', '--work-tree', '--namespace', '--super-prefix', '--config-env'}
PUSH_ARG_OPTIONS = {'--repo', '-o', '--push-option', '--receive-pack', '--exec'}
COMMIT_ARG_LETTERS = 'mFcCtU'  # short options of `git commit` whose argument follows them
COMMIT_VALUE_LETTERS = 'uS'  # short options of `git commit` that take only an attached value (`-uno`, `-S<key>`)
RAW_GIT = re.compile(r'\bgit\b')
NO_VERIFY_WORD = re.compile(r'(?<![\w-])--no-v[a-z]*')  # `--no-verify` or a word that may abbreviate it

_VALUE = r'''("[^"]*"|'[^']*'|<[^>\n]*>|\{\{.*?\}\}|\$\{[^}]*\}|[^\s;,'"&)\]}]*)'''
# Groups: the name, the separator, the value. The name stands alone (`db_password` yes, `OLDPWD` no).
PASSWORD = re.compile(r'(?i)(?<![a-z0-9])(password|passwd|pwd)(?![a-z0-9])["\']?\s*([:=])(?!=)\s*' + _VALUE)
URL = re.compile(r'(?i)\b[a-z][a-z0-9+.-]*://[^\s/:@]*:([^\s/@]+)@')
PRIVATE_KEY = re.compile('-----BEGIN[ A-Z0-9]*PRIVA' + 'TE KEY-----')
PLACEHOLDER_WORDS = {'changeme', 'example', 'password', 'secret'}
PLACEHOLDER = re.compile(r'<.*>|\$\{.*\}|\$[A-Za-z_][A-Za-z0-9_]*|%[A-Za-z_][A-Za-z0-9_]*%|\{\{.*\}\}|\{[^{}]*\}'
                         r'|[*xX]+|…|\.\.\.|(?i:your[-_].*)')
# A bare value in code is a name, not a literal: an identifier, an attribute (`args.pw`), a call or a subscript.
EXPRESSION = re.compile(r'[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)+|.*[(\[].*')
# What may precede the name on a `KEY=value` line: a YAML list dash (a compose `environment:` item), `export`, a
# Dockerfile `ENV` or `ARG` (its first pair only).
CONFIG_LINE = re.compile(r'\s*(-\s+)?((?:export|(?i:env|arg))\s+)?[\w.-]*')
# The text before the name ends in a command option (`--password=`, `--db-password=`, `-password=`).
OPTION = re.compile(r'(?:^|[\s"\'])--?[\w-]*$')
CODE_EXTENSIONS = {'.py', '.pyi', '.js', '.mjs', '.cjs', '.ts', '.tsx', '.jsx', '.go', '.rs', '.java', '.kt', '.kts',
                   '.cs', '.fs', '.vb', '.rb', '.php', '.swift', '.c', '.h', '.cc', '.cpp', '.hpp', '.m', '.scala',
                   '.lua', '.gd', '.dart', '.ex', '.exs', '.clj', '.groovy', '.r', '.jl'}
ENV_EXAMPLES = {'.env.example', '.env.sample', '.env.template', '.env.dist'}


# ---------- output that never decides the exit ----------

def _write(stream, text):
    out = getattr(sys, stream)
    if out is None:
        return
    try:
        out.write(text + '\n')
        out.flush()
    except (OSError, ValueError):
        try:
            setattr(sys, stream, open(os.devnull, 'w'))
        except OSError:
            setattr(sys, stream, None)


def say(text):
    _write('stdout', text)


def warn(text):
    _write('stderr', text)


# ---------- gitleaks ----------

def gitleaks(args, repo, timeout):
    """Runs gitleaks with `args` + `--report-path <temp> <repo>`. Returns ('absent', None), ('clean', None),
    ('found', [findings]) or ('error', reason). The temporary report is always removed."""
    binary = shutil.which('gitleaks')
    if not binary:
        return 'absent', None
    fd, report = tempfile.mkstemp(prefix='wh-gitleaks-', suffix='.json')
    os.close(fd)
    try:
        try:
            proc = subprocess.run([binary] + args + ['--report-path', report, repo], stdin=subprocess.DEVNULL,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=timeout)
        except subprocess.TimeoutExpired:
            return 'error', 'gitleaks timed out after %.0f s' % timeout
        if proc.returncode == 0:
            return 'clean', None
        if proc.returncode != 1:
            return 'error', 'gitleaks exited %d' % proc.returncode
        try:
            with open(report, encoding='utf-8') as fh:
                found = json.load(fh)
        except (OSError, ValueError):
            return 'error', 'gitleaks exited 1 with no readable report'
        if not isinstance(found, list) or not found:
            return 'error', 'gitleaks exited 1 with a report that is not a list of findings'
        return 'found', found
    finally:
        try:
            os.remove(report)
        except OSError:
            pass


def finding(item):
    """`<RuleID> · <File>:<StartLine>`, never the `Secret` nor the `Match`."""
    if not isinstance(item, dict):
        return '? · ?:?'
    return '%s · %s:%s' % (item.get('RuleID', '?'), item.get('File', '?'), item.get('StartLine', '?'))


def git(repo, *args):
    try:
        return subprocess.run(['git', '-C', repo] + list(args), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, timeout=GIT_TIMEOUT, universal_newlines=True)
    except (OSError, subprocess.TimeoutExpired):
        return None


# ---------- Bash: finding git commit and push ----------

def _skip_prefix(words):
    """Drops leading `NAME=value` words, reserved words (`if`, `do`, `!`, `{`…; `function` with its name) and the
    wrappers that run the rest (`env` with its options)."""
    i = 0
    while i < len(words):
        w = words[i]
        if ASSIGN.match(w) or w in RESERVED:
            i += 1
        elif w == 'function':
            i += 2
        elif os.path.basename(w) in WRAPPERS:
            takes_arg = WRAPPERS[os.path.basename(w)]
            i += 1
            while i < len(words) and words[i].startswith('-') and words[i] not in ('-', '--'):
                i += 2 if words[i] in takes_arg else 1
            if i < len(words) and words[i] == '--':
                i += 1
            if os.path.basename(w) == 'timeout':
                i += 1  # the duration
        else:
            break
    return words[i:]


def _shell_inner(words):
    """The inner text of `bash -c <word>` / `sh -c <word>` (other options before it, `-o <name>`, `-O <shopt>` and
    `--rcfile <file>` too), or None."""
    i, has_c = 1, False
    while i < len(words) and words[i][:1] in '-+' and words[i] not in ('--', '-', '+'):
        w = words[i]
        i += 1
        if w.startswith('--'):
            if w in SHELL_ARG_OPTIONS:
                i += 1
            continue
        has_c = has_c or 'c' in w[1:]
        if w[-1] in 'oO':
            i += 1  # `-o <name>`, `-euo <name>`, `-O <shopt>`
    return words[i] if has_c and i < len(words) else None


def _git_call(words, cwd):
    """('commit'|'push', words after the subcommand, repository, hooks overridden) for a `git` command, or None.
    Hooks overridden: a `-c core.hooksPath=…` (or `--config-env core.hooksPath=…`) before the subcommand, which skips
    the repository's hooks as `--no-verify` does."""
    repo, i, hooks = cwd, 1, False
    while i < len(words) and words[i].startswith('-'):
        w = words[i]
        value = None
        if w in GIT_ARG_OPTIONS:
            value = words[i + 1] if i + 1 < len(words) else ''
            if w == '-C':
                repo = os.path.join(repo, value)
            i += 2
        else:
            if w.startswith('-c') and len(w) > 2:
                value = w[2:]
            elif w.startswith('--config-env='):
                value = w[len('--config-env='):]
            i += 1
        if w != '-C' and value is not None and value.lower().startswith('core.hookspath'):
            hooks = True
    if i < len(words) and words[i] in ('commit', 'push'):
        return words[i], words[i + 1:], repo, hooks
    return None


HEREDOC = re.compile(r'<<(-?)\s*(?:\'([^\'\n]*)\'|"([^"\n]*)"|([^\s;&|<>()]+))')


def _heredoc_end(text, m):
    """The index after the body of the heredoc `m` (a `HEREDOC` match), past its delimiter line; `len(text)` when no
    newline follows the match or the body never closes. `<<-` accepts leading tabs before the delimiter."""
    delimiter = next(g for g in m.group(2, 3, 4) if g is not None)
    tabs, n = m.group(1) == '-', len(text)
    start = text.find('\n', m.end())
    if start < 0:
        return n
    offset = start + 1
    for line in text[start + 1:].split('\n'):
        offset += len(line) + 1
        if (line.lstrip('\t') if tabs else line) == delimiter:
            return min(offset, n)
    return n


WORD_EDGE = ' \t\n;&|()'  # what may stand before an unquoted word that starts a comment, a `case` or an `esac`


def _word(text, j, word):
    """`word` stands alone at `text[j]`: a word edge (or the text's start) before it and one (or the end) after it."""
    end = j + len(word)
    return (text.startswith(word, j) and (j == 0 or text[j - 1] in WORD_EDGE)
            and (end == len(text) or text[end] in WORD_EDGE))


def _brace_end(text, j):
    """The index after the `}` that closes the parameter expansion `${` at `text[j]`, or `len(text)`. A nested `${ … }`,
    a `$( … )`, a quoted string and a backslash-escaped character inside it are stepped over whole, so their `}`
    closes nothing."""
    n, k = len(text), j + 2
    while k < n:
        c = text[k]
        if c == '\\':
            k += 2
        elif c == "'":
            end = text.find("'", k + 1)
            k = n if end < 0 else end + 1
        elif c == '"':
            k += 1
            while k < n and text[k] != '"':
                if text[k] == '\\':
                    k += 2
                elif text.startswith('$(', k):
                    k = _dollar_paren(text, k)[0]
                elif text.startswith('${', k):
                    k = _brace_end(text, k)
                else:
                    k += 1
            k += 1
        elif text.startswith('$(', k):
            k = _dollar_paren(text, k)[0]
        elif text.startswith('${', k):
            k = _brace_end(text, k)
        elif c == '}':
            return k + 1
        else:
            k += 1
    return n


def _closing(text, j, arithmetic=False):
    """(index after the `)` that closes a substitution whose body starts at `j`, True), or (len(text), False).
    Parentheses inside quotes, inside a parameter expansion `${ … }` or inside a heredoc body do not count. Inside an
    arithmetic, from a `((` (with or without `$`) up to its matching `))`, or from a `$[` up to its matching `]`, a
    `<<` is a shift, not a heredoc; `arithmetic`: the body is one (`$(( … ))`). A here-string `<<<` is one token.
    Outside quotes and outside an arithmetic, a `#` that starts a word skips to the end of its line (a comment), and
    between an unquoted word `case` and its `esac` a `)` at the parenthesis level of that `case` ends a pattern, not
    the substitution (a stack, for nested `case` statements)."""
    n, level, double = len(text), 1, False
    arith = 0 if arithmetic else None  # the level at which the open arithmetic ends
    square = 0  # depth of brackets inside an open `$[ … ]`
    cases = []  # the parenthesis level of each open `case`, innermost last
    while j < n:
        c = text[j]
        if c == '\\':
            j += 2
        elif c == '"':
            double = not double
            j += 1
        elif text.startswith('$(', j):
            j = _dollar_paren(text, j)[0]  # a nested substitution, quoted or not, as one unit
        elif text.startswith('${', j):
            j = _brace_end(text, j)  # a parameter expansion, quoted or not, as one unit: its `)` closes nothing
        elif double:
            j += 1
        elif c == "'":
            end = text.find("'", j + 1)
            j = n if end < 0 else end + 1
        elif text.startswith('<<<', j):
            j += 3
        elif arith is None and not square and text.startswith('<<', j):
            m = HEREDOC.match(text, j)
            j = _heredoc_end(text, m) if m else j + 2
        elif arith is None and not square and c == '#' and (j == 0 or text[j - 1] in WORD_EDGE):
            end = text.find('\n', j)
            j = n if end < 0 else end
        elif arith is None and not square and _word(text, j, 'case'):
            cases.append(level)
            j += len('case')
        elif cases and cases[-1] == level and arith is None and not square and _word(text, j, 'esac'):
            cases.pop()
            j += len('esac')
        elif cases and cases[-1] == level and arith is None and not square and c == ')':
            j += 1  # the end of a pattern
        else:
            if arith is None and text.startswith('((', j):
                arith = level
            if c == '[' and (square or (j and text[j - 1] == '$')):
                square += 1
            elif c == ']' and square:
                square -= 1
            level += {'(': 1, ')': -1}.get(c, 0)
            j += 1
            if arith is not None and level <= arith:
                arith = None
            if not level:
                return j, True
    return n, False


def _dollar_paren(text, i):
    """(index after the `)` that closes the `$(` or `$((` at `text[i]`, True), or (len(text), False). A `$((` is an
    arithmetic when the `(` after `$(` closes right before the final `)` (`$((1 << 2))`, `$(( (1 + 2) * 3 ))`): read
    as one, a `<<` there is a shift. Otherwise bash runs it as a command substitution whose body starts with a
    subshell (`$((cd /tmp) ; …)`): read as commands, so the comment and `case` rules of `_closing` hold in it."""
    if text.startswith('$((', i):
        end, closed = _closing(text, i + 3, True)
        if closed and text.startswith(')', end):
            return end + 1, True
    return _closing(text, i + 2)


def _substitutions(text):
    """The command substitutions the shell would run in `text`: the text between backquotes and inside `$( … )` or
    `$(( … ))`, unquoted or inside double quotes, and inside an unquoted `<( … )` or `>( … )`. Single quotes, a
    comment and the body of a heredoc with a quoted delimiter are literal text: never read again (a commit message
    may quote a git command)."""
    out, i, n, double = [], 0, len(text), False
    while i < n:
        c = text[i]
        if c == '\\':
            i += 2
        elif c == '"':
            double = not double
            i += 1
        elif c == "'" and not double:
            end = text.find("'", i + 1)
            i = n if end < 0 else end + 1
        elif c == '`':
            end = text.find('`', i + 1)
            out.append(text[i + 1:] if end < 0 else text[i + 1:end])
            i = n if end < 0 else end + 1
        elif text.startswith('$(', i) or (not double and c in '<>' and text.startswith('(', i + 1)):
            # `$( … )`, `$(( … ))` (bash runs it as a command substitution when it is no arithmetic: the body is read
            # again either way, an arithmetic holds no call), `<( … )`, `>( … )`
            j, closed = _dollar_paren(text, i) if c == '$' else _closing(text, i + 2)
            out.append(text[i + 2:j - 1 if closed else j])
            i = j
        elif not double and c == '#' and (i == 0 or text[i - 1] in ' \t\n;&|()'):
            end = text.find('\n', i)
            i = n if end < 0 else end
        elif not double and text.startswith('<<<', i):
            i += 3  # a here-string, one token: its second `<` opens no heredoc
        elif not double and text.startswith('<<', i):
            m = HEREDOC.match(text, i)
            i = m.end() if m else i + 2
            if m and m.group(4) is None:  # quoted delimiter: skip the body up to its closing line
                i = _heredoc_end(text, m)
        else:
            i += 1
    return out


def find_calls(text, cwd, depth, calls, unknown):
    """Appends the git commit/push calls of `text` to `calls`; a text that could not be read goes to `unknown`."""
    if depth > MAX_DEPTH:
        unknown.append(text)
        return
    found = commands(text)
    if not found and text.strip():
        unknown.append(text)
        return
    for inner in _substitutions(text):
        find_calls(inner, cwd, depth + 1, calls, unknown)
    for words in found:
        words = _skip_prefix(words)
        if not words:
            continue
        name = os.path.basename(words[0])
        if name in ('bash', 'sh'):
            inner = _shell_inner(words)
            if inner is not None:
                find_calls(inner, cwd, depth + 1, calls, unknown)
        elif name == 'eval':
            find_calls(' '.join(words[1:]), cwd, depth + 1, calls, unknown)
        elif name == 'git':
            call = _git_call(words, cwd)
            if call:
                calls.append(call)


def _no_verify(word):
    """`word` is `--no-verify` or an abbreviation of it git may take, from `--no-v` on."""
    return len(word) >= len('--no-v') and '--no-verify'.startswith(word)


def skips_checks(sub, rest):
    """`--no-verify` (or an abbreviation) on commit or push; `-n` (also inside a short-option cluster) on commit
    only."""
    i = 0
    while i < len(rest):
        w = rest[i]
        i += 1
        if w == '--':
            break
        if _no_verify(w):
            return True
        if sub == 'commit' and w.startswith('-') and not w.startswith('--'):
            for k, letter in enumerate(w[1:]):
                if letter == 'n':
                    return True
                if letter in COMMIT_VALUE_LETTERS:
                    break  # the rest of the cluster is its value; the next word is read on its own
                if letter in COMMIT_ARG_LETTERS:
                    if k == len(w) - 2:
                        i += 1  # the argument is the next word
                    break
        elif sub == 'push' and w in PUSH_ARG_OPTIONS:
            i += 1
    return False


def push_scan(rest, repo):
    """The --log-opts of a push: `<ref> --not --remotes=<remote>`."""
    words, i = [], 0
    while i < len(rest):
        w = rest[i]
        i += 1
        if w in PUSH_ARG_OPTIONS:
            i += 1
        elif not w.startswith('-'):
            words.append(w)
    remote = 'origin'
    if words:
        listed = git(repo, 'remote')
        if listed is not None and listed.returncode == 0 and words[0] in listed.stdout.split():
            remote = words[0]
    ref = 'HEAD'
    if len(words) > 1:
        ref = words[1].lstrip('+').split(':', 1)[0] or 'HEAD'
    return '%s --not --remotes=%s' % (ref, remote)


def scan_bash(command, cwd, deadline):
    """The deny reason for a Bash command, or None. Every scan shares `deadline` (time.monotonic)."""
    calls, unknown = [], []
    find_calls(command, cwd, 0, calls, unknown)
    scans = []
    for sub, rest, repo, hooks in calls:
        if hooks:
            return HOOKS_PATH
        if skips_checks(sub, rest):
            return NO_VERIFY
        if sub == 'commit':
            scans.append(('commit', tuple(COMMIT_SCAN), repo))
        else:
            scans.append(('push', tuple(LOG_SCAN + ['--log-opts=' + push_scan(rest, repo)]), repo))
    for text in unknown:
        start = RAW_GIT.search(text)
        if not start:
            continue
        later = text[start.end():]
        subs = [s for s in ('commit', 'push') if re.search(r'\b%s\b' % s, later)]
        if not subs:
            continue
        if any(_no_verify(w) for w in NO_VERIFY_WORD.findall(text)):
            return NO_VERIFY
        if re.search(r'(?i)-c\s*core\.hookspath', text):
            return HOOKS_PATH
        for sub in subs:
            if sub == 'commit':
                scans.append(('commit', tuple(COMMIT_SCAN), cwd))
            else:
                scans.append(('push', tuple(LOG_SCAN + ['--log-opts=HEAD --not --remotes']), cwd))
    done = set()
    for sub, args, repo in scans:
        if (args, repo) in done:
            continue
        done.add((args, repo))
        left = deadline - time.monotonic()
        if left < MIN_SCAN:
            warn('secrets guard: no time left in the hook for another scan; this %s was not scanned' % sub)
            continue
        state, data = gitleaks(list(args), repo, left)
        if state == 'absent':
            warn('secrets guard: gitleaks is not installed, this %s was not scanned' % sub)
        elif state == 'error':
            warn('secrets guard: %s; this %s was not scanned' % (data, sub))
        elif state == 'found':
            items = '; '.join(finding(f) for f in data[:MAX_LISTED])
            if len(data) > MAX_LISTED:
                items += '; … %d more' % (len(data) - MAX_LISTED)
            return FOUND.format(n=len(data), items=items)
    return None


# ---------- Write, Edit and Read ----------

def _placeholder(value):
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in '"\'':
        value = value[1:-1].strip()
    return not value or value.lower() in PLACEHOLDER_WORDS or bool(PLACEHOLDER.fullmatch(value))


def _open_quote(line, end):
    """The quote character of the string still open at `line[end]`, or ''. A backslash skips the next character;
    inside a string only its own quote closes it; outside one, a quote opens a string only at the start of the line
    or after a character that is not alphanumeric (the apostrophe of `don't` opens nothing)."""
    quote, i = '', 0
    while i < end:
        c = line[i]
        if c == '\\':
            i += 2
            continue
        if quote:
            if c == quote:
                quote = ''
        elif c in '"\'' and (i == 0 or not line[i - 1].isalnum()):
            quote = c
        i += 1
    return quote


def _password_literal(line, m, code):
    """The `password` match holds a literal value. A quoted value is one (unless a placeholder, or its first quote
    closes the string the name sits in, as in a `"Password: "` label). A bare value is one only in a connection
    string (`…;Password=v;…`) or, outside code files, on a `KEY=value` config line (a Dockerfile `ENV`/`ARG` line
    too) or attached to a command option (`--password=v`), and never when it is a name, an attribute, a call or a
    subscript. A value that starts with `$`, bare or inside double quotes, is a shell expansion, never a literal.
    `name: value` with a bare value is a type annotation or YAML and passes. The shell variables `PWD` and `OLDPWD`
    are not names of a password."""
    name, sep, value = m.groups()
    before, after = line[:m.start()], line[m.end():]
    if name == 'PWD' and not before.endswith('_'):
        return False
    if _placeholder(value):
        return False
    if value.startswith('$') or value.startswith('"$'):
        return False  # an expansion ($1, $@, "${VAR}", $(cmd)): the value comes from elsewhere
    if value[0] in '"\'':
        # A label that ends a string (`"Password: "`): the quote that starts the "value" closes that string.
        return value[0] != _open_quote(line, m.start(3))
    if sep != '=' or EXPRESSION.fullmatch(value):
        return False
    if after.startswith(';') or before.rstrip().endswith(';'):
        return True
    if code:
        return False
    if OPTION.search(before):
        return True  # a value attached to a command option, whatever follows it
    return bool(CONFIG_LINE.fullmatch(before) and (not after.strip() or after.lstrip().startswith('#')))


def credential(text, path=''):
    """(line number, pattern name) of the first line that looks like a credential, or None. `path` tells a code
    file (by its extension) from a config file."""
    code = os.path.splitext(path)[1].lower() in CODE_EXTENSIONS
    for n, line in enumerate(text.split('\n'), 1):
        if 'gitleaks:allow' in line:
            continue
        if any(_password_literal(line, m, code) for m in PASSWORD.finditer(line)):
            return n, 'password assignment'
        if any(not _placeholder(m.group(1)) for m in URL.finditer(line)):
            return n, 'credentials in a URL'
        if PRIVATE_KEY.search(line):
            return n, 'private key'
    return None


def tracked(path):
    """Git would track `path`: `git check-ignore` exits 1 in the nearest existing folder of the file."""
    folder = os.path.dirname(path)
    while folder and not os.path.isdir(folder):
        parent = os.path.dirname(folder)
        if parent == folder:
            return False
        folder = parent
    if not folder:
        return False
    proc = git(folder, 'check-ignore', '-q', path)
    return proc is not None and proc.returncode == 1


def scan_file(path, text):
    if not path or not text or not tracked(path):
        return None
    hit = credential(text, path)
    return CREDENTIAL.format(n=hit[0], name=hit[1]) if hit else None


def scan_read(path):
    name = os.path.basename(path)
    if os.environ.get('WH_ENV_READ') == '1' or name in ENV_EXAMPLES:
        return None
    if name == '.env' or name.startswith('.env.'):
        return ENV_READ.format(name=name)
    return None


# ---------- modes ----------

def decide(event, deadline):
    """The deny reason for an event, or None."""
    if not isinstance(event, dict):
        return None
    tool, data, cwd = event.get('tool_name'), event.get('tool_input'), event.get('cwd', os.getcwd())
    if not isinstance(tool, str) or not isinstance(data, dict) or not isinstance(cwd, str):
        return None
    if tool == 'Bash':
        command = data.get('command')
        return scan_bash(command, cwd, deadline) if isinstance(command, str) else None
    if tool in ('Write', 'Edit'):
        path, text = data.get('file_path'), data.get('content' if tool == 'Write' else 'new_string')
        if isinstance(path, str) and isinstance(text, str):
            return scan_file(path, text)
        return None
    if tool == 'Read':
        path = data.get('file_path')
        return scan_read(path) if isinstance(path, str) else None
    return None


def hook():
    start = time.monotonic()
    if os.environ.get('WH_SECRETS_GUARD') == '0':
        return
    try:
        budget = float(os.environ.get(BUDGET_OVERRIDE) or HOOK_BUDGET)
    except ValueError:
        budget = HOOK_BUDGET
    try:
        event = json.loads(sys.stdin.read())
    except ValueError:
        return
    reason = decide(event, start + min(budget, HOOK_BUDGET))
    if reason:
        say(json.dumps({'hookSpecificOutput': {'hookEventName': 'PreToolUse', 'permissionDecision': 'deny',
                                               'permissionDecisionReason': reason}}, ensure_ascii=False))


def range_mode(argv):
    """Exit code of `--range <a>..<b> [--repo <dir>]`."""
    def failed(reason):
        say('SECRETS_GUARD FAILED: %s' % reason)
        return 2

    if len(argv) not in (2, 4) or argv[0] != '--range' or (len(argv) == 4 and argv[2] != '--repo'):
        return failed('usage: secrets_guard.py --range <a>..<b> [--repo <dir>]')
    span, repo = argv[1], argv[3] if len(argv) == 4 else '.'
    if '..' not in span or span.startswith('-') or not span.strip('.') or any(c.isspace() for c in span):
        return failed('%s is not a range <a>..<b>' % span)
    probe = git(repo, 'rev-parse', '--git-dir') if os.path.isdir(repo) else None
    if probe is None or probe.returncode != 0:
        return failed('%s is not a git repository' % repo)
    known = git(repo, 'rev-list', '--quiet', span, '--')
    if known is None or known.returncode != 0:
        return failed('git does not know the range %s' % span)
    state, data = gitleaks(LOG_SCAN + ['--log-opts=' + span], repo, RANGE_TIMEOUT)
    if state == 'absent':
        say('SECRETS SKIPPED: gitleaks absent')
        return 0
    if state == 'error':
        return failed(data)
    if state == 'clean':
        say('SECRETS CLEAN: %s' % span)
        return 0
    for item in data:
        say('SECRETS FOUND: %s' % finding(item))
    return 1


def main(argv):
    if argv:
        try:
            return range_mode(argv)
        except Exception as exc:  # noqa: BLE001 - the exit code must still say it failed
            say('SECRETS_GUARD FAILED: %s' % type(exc).__name__)
            return 2
    try:
        hook()
    except Exception as exc:  # noqa: BLE001 - the guard fails open on its own errors
        warn('secrets guard: error %s; the call was not checked' % type(exc).__name__)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
