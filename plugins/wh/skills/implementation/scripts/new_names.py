#!/usr/bin/env python3
"""New identifiers of a diff that no glossary term covers: the candidate list of the code QA's name gate.

    new_names.py <diff file> <glossary | —>  |  new_names.py --range <base>...<ref> [--git <git path>] <glossary | —>

Rule: declared names only. New name: an identifier (3+ characters) DECLARED on an added line that appears on no
removed and no context line of the whole diff; first occurrence only, with the `+++ b/<path>` of its file and its
new-file line number. Declarations read: `def`/`class`/`fn`/`func` (also `func (r T) X`)/`function`/`const`/`let`
(`let mut`)/`var`/`interface`/`type`/`enum`/`struct`/`trait`/`record` followed by the name, after optional modifiers
(`export`, `public`, `pub`, `static`, `async`…); `X =`, `X: T =`, `self.X =`, `this.X =` and shell `X=` (also after
`local`/`export`/`readonly`/`declare`) at line start (`>=` only after a generic annotation: `x: M<K>= v`);
`a, b = …`/`(a, b) = …`/`a, b := …`; `const`/`let`/`var` `{ a, b: c } = …` (`a`, `c`) and `[x, y] = …`; shell
`X() {`. Last, by the file's extension, a member declared
by its type: `.ts`/`.tsx` `x: T;` (`private`, `readonly`, `?`/`!` allowed) and a method `x(a: T): R {`;
`.java`/`.cs`/`.kt` `T x;` (`= value` allowed) and `T x(…) {` after optional modifiers, `.cs` `T X { get…`, `.kt`
`val x`/`fun x`; `.go` an indented line of exactly a name and a type, maybe a backquoted tag; `.py` an indented
annotation with no value (`x: T`); never on a line whose first word is a statement keyword (`STATEMENT`), so a call
`f(a);`, `return err` or `throw new E(x);` is not one. Calls, keywords, builtins, parameters and words
inside strings are never names: a `x=value` with no space around `=` is a keyword argument when its line ends with
`,` or `)` or the previous code line ends with `(` or `,`; after such a line no annotated name, unpacking or typed
member is read either (a parameter). Comment
lines (`#`, `//`, `/*`, `*`), trailing `#`/`//` comments and triple-quoted text are not read for new names (a triple
quote inside a one-line '...' or "..." string opens nothing); `.md` files
and lockfiles (package-lock.json, yarn.lock, pnpm-lock.yaml, poetry.lock, Cargo.lock, go.sum) are skipped. `--range` runs
`<git> diff <base>...<ref>` in the current directory. Covered: the identifier's normalized form, or any contiguous
run of its words (split at `_` and at lower-to-upper camelCase boundaries), equals a business or code alias of the
glossary, parsed by the hook's own `prompt_graph.parse_glossary`; a match with an Avoid alias does not cover and
adds ` · avoid → <term>`. Output: `NEW NAMES: <n> without a glossary term (of <m>)` (or `NO GLOSSARY: <m> new names`
when the glossary is `—` or does not exist), then `<path>:<line> <name>` in diff order, at most 200, then
`… <k> more`. The list is input for the QA's judgment, never a verdict. Exit 0; `NEW_NAMES FAILED: <reason>` and
exit 2 on a bad call, an unreadable diff or a failing git.
"""
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', '..', '..', 'scripts'))
import prompt_graph as pg  # noqa: E402

IDENT = re.compile(r'(?<![A-Za-z0-9_])[A-Za-z_][A-Za-z0-9_]{2,}')
HUNK = re.compile(r'^@@ -\d+(?:,(\d+))? \+(\d+)(?:,(\d+))? @@')
COMMENT_LINE = re.compile(r'^\s*(#|//|/\*|\*/|\*\s|\*$)')
TRAILING_COMMENT = re.compile(r'\s(#|//)\s.*$')
TRIPLE = re.compile(r'"""|\'\'\'')
LOCKFILES = {'package-lock.json', 'yarn.lock', 'pnpm-lock.yaml', 'poetry.lock', 'Cargo.lock', 'go.sum'}
MODIFIERS = (r'(?:(?:export|default|public|private|protected|internal|static|sealed|abstract|final|partial|readonly|'
             r'declare|async|unsafe|pub(?:\([^)]*\))?)\s+)*')
KEYWORD_DECL = re.compile(r'^\s*' + MODIFIERS + r'(?:def|class|function\*?|const|let(?:\s+mut)?|var|interface|type|'
                          r'enum|struct|trait|record|fn|func(?:\s*\([^)]*\))?)\s+([A-Za-z_]\w*)')
# groups: name, space after it, type annotation, space before `=`; `>=` is an assignment only after an annotation
ASSIGN_DECL = re.compile(r'^\s*(?:(?:export|local|readonly|declare(?:\s+-\w+)?)\s+)?(?:self\.|this\.)?'
                         r'([A-Za-z_]\w*)(\s*)(:\s*[^=]+?)?(\s*)(?(3)(?<![-+*/%&|^<!])|(?<![-+*/%&|^<>!]))=(?!=)')
UNPACK = re.compile(r'^\s*\(?\s*([A-Za-z_]\w*(?:\s*,\s*[A-Za-z_]\w*)+)\s*,?\s*\)?\s*:?=(?!=)')
DESTRUCTURE = re.compile(r'^\s*(?:export\s+)?(?:const|let|var)\s+(?:\{([^{}]*)\}|\[([^\[\]]*)\])\s*(?::[^=]*)?=(?!=)')
BOUND = re.compile(r'^(?:\.\.\.)?\s*([A-Za-z_]\w*)\s*(?::\s*([A-Za-z_]\w*))?\s*(?:=.*)?$')
SHELL_FUNC = re.compile(r'^\s*([A-Za-z_]\w*)\s*\(\)\s*\{')
NOT_A_NAME = {'else', 'try', 'finally', 'lambda', 'return', 'elif', 'while', 'for', 'if'}
# Typed members, tried last and by extension: a line whose first word is a statement keyword is never one.
STATEMENT = NOT_A_NAME | {'throw', 'new', 'await', 'yield', 'case', 'default', 'package', 'import', 'using', 'go',
                          'defer', 'switch', 'catch', 'except', 'do', 'break', 'continue', 'goto', 'assert', 'delete',
                          'lock', 'pass', 'raise', 'del', 'constructor'}
FIRST_WORD = re.compile(r'\s*([A-Za-z_]\w*)')
TS_MODS = r'(?:(?:public|private|protected|readonly|static|declare|abstract|override|async|accessor)\s+)*'
TS_FIELD = re.compile(r'^\s*' + TS_MODS + r'([A-Za-z_$][\w$]*)[?!]?\s*:\s*(?:[^;=]|=>)+;\s*$')
TS_METHOD = re.compile(r'^\s*' + TS_MODS + r'(?:[gs]et\s+)?\*?([A-Za-z_$][\w$]*)\s*(?:<[^()]*>)?\s*\([^()]*\)\s*'
                       r'(?::\s*[^{;=()]+)?\{\s*$')
JVM_MODS = (r'(?:(?:public|private|protected|internal|static|readonly|final|abstract|sealed|virtual|override|const|'
            r'volatile|transient|synchronized|unsafe|extern|new|partial|async|open|lateinit)\s+)*')
JVM_TYPE = r'[A-Za-z_][\w.]*(?:<[^;=(){}]*>)?(?:\[[\d,\s]*\])*\??'
JVM_FIELD = re.compile(r'^\s*' + JVM_MODS + JVM_TYPE + r'\s+([A-Za-z_]\w*)\s*(?:=[^=;][^;]*)?;\s*$')
JVM_METHOD = re.compile(r'^\s*' + JVM_MODS + r'(?:<[^()]*>\s+)?' + JVM_TYPE + r'\s+([A-Za-z_]\w*)\s*\([^()]*\)\s*'
                        r'(?:throws\s+[\w.,\s]+)?[{;]?\s*$')
CS_PROPERTY = re.compile(r'^\s*' + JVM_MODS + JVM_TYPE + r'\s+([A-Za-z_]\w*)\s*\{\s*(?:get|set|init)\b')
KT_DECL = re.compile(r'^\s*' + JVM_MODS + r'(?:val|fun)\s+(?:<[^>]*>\s*)?([A-Za-z_]\w*)')
GO_FIELD = re.compile(r'^\s+([A-Za-z_]\w*)\s+(?:\*|\[\d*\]|map\[[^\]]*\])*[A-Za-z_][\w.]*\s*(?:`[^`]*`)?\s*$')
PY_TYPE = r'[A-Za-z_][\w.]*(?:\[[^=]*\])?'
PY_FIELD = re.compile(r'^\s+([A-Za-z_]\w*)\s*:\s*' + PY_TYPE + r'(?:\s*\|\s*' + PY_TYPE + r')*\s*$')
TYPED_MEMBERS = {
    '.ts': (TS_FIELD, TS_METHOD), '.tsx': (TS_FIELD, TS_METHOD),
    '.java': (JVM_FIELD, JVM_METHOD), '.cs': (JVM_FIELD, JVM_METHOD, CS_PROPERTY),
    '.kt': (KT_DECL, JVM_FIELD, JVM_METHOD), '.go': (GO_FIELD,), '.py': (PY_FIELD,),
}
LIMIT = 200
NO_GLOSSARY = ('—', '-')


class Failed(Exception):
    pass


def parse_args(argv):
    args, rng, git = argv[1:], None, 'git'
    rest = []
    i = 0
    while i < len(args):
        a = args[i]
        if a in ('--range', '--git'):
            if i + 1 >= len(args):
                raise Failed('%s without value' % a)
            if a == '--range':
                rng = args[i + 1]
            else:
                git = args[i + 1]
            i += 2
        elif a.startswith('--'):
            raise Failed('unknown option %s' % a)
        else:
            rest.append(a)
            i += 1
    if (rng is None and len(rest) != 2) or (rng is not None and len(rest) != 1):
        raise Failed('usage: ' + __doc__.strip().splitlines()[2].strip())
    return rng, git, rest


def find_triple(body, pos):
    """The first triple quote of `body` from `pos` that sits outside its one-line '...' and "..." literals (one
    inside a one-line string opens no docstring), as a match of TRIPLE, or None."""
    i, literal = pos, None
    while i < len(body):
        c = body[i]
        if c == '\\':
            i += 2
            continue
        if literal:
            if c == literal:
                literal = None
        else:
            m = TRIPLE.match(body, i)
            if m:
                return m
            if c in '\'"':
                literal = c
        i += 1
    return None


def code_part(body, quote):
    """(code text of a new-side line, triple quote still open after it): comment lines, trailing `#`/`//`
    comments and triple-quoted text are dropped, so prose words of comments and docstrings are not names."""
    if quote is None and COMMENT_LINE.match(body):
        return '', None
    parts, pos = [], 0
    while True:
        if quote:
            end = body.find(quote, pos)
            if end < 0:
                return ' '.join(parts), quote
            pos, quote = end + 3, None
            continue
        m = find_triple(body, pos)
        if not m:
            parts.append(TRAILING_COMMENT.sub('', body[pos:]))
            return ' '.join(parts), None
        parts.append(body[pos:m.start()])
        quote, pos = m.group(0), m.end()


def typed_member(code, path):
    """The member a line of the file at `path` declares by its type (TYPED_MEMBERS, by extension), or None."""
    first = FIRST_WORD.match(code)
    if first and first.group(1) in STATEMENT:
        return None
    for rule in TYPED_MEMBERS.get(os.path.splitext(path)[1], ()):
        m = rule.match(code)
        if m:
            return m.group(1)
    return None


def declared(code, path='', in_call=False):
    """Names declared on one line of code of the file at `path` (see the module rule); a keyword argument on a
    continuation line is not: a `name=value` with no space around `=` on a line that ends with `,` or `)`, or that
    follows a code line ending with `(` or `,` (`in_call`)."""
    m = KEYWORD_DECL.match(code) or SHELL_FUNC.match(code)
    if m:
        names = [m.group(1)]
    else:
        m = ASSIGN_DECL.match(code)
        if m:
            if m.group(1) in NOT_A_NAME:
                return []
            tight = not m.group(2) and not m.group(4)   # `x=v`: a keyword argument inside a call
            if (tight and not m.group(3) and code.rstrip().endswith((',', ')'))) or (in_call and (tight or m.group(3))):
                return []   # in a call or a parameter list, `x: T = v` is a parameter
            if code[m.end() - 2] == '>' and '<' not in m.group(3):   # `x: a >= b` compares, `x: M<K>= v` assigns
                return []
            names = [m.group(1)]
        elif DESTRUCTURE.match(code):
            m = DESTRUCTURE.match(code)
            bounds = [BOUND.match(part.strip()) for part in (m.group(1) or m.group(2)).split(',')]
            names = [b.group(2) or b.group(1) for b in bounds if b]
        elif UNPACK.match(code) and not in_call:
            names = re.split(r'\s*,\s*', UNPACK.match(code).group(1))
        else:   # a typed line inside a call or a parameter list is an argument or a parameter
            member = None if in_call else typed_member(code, path)
            names = [member] if member else []
    return [n for n in names if IDENT.fullmatch(n)]


def ignored(path):
    """Markdown files and lockfiles hold no code names."""
    return path.endswith('.md') or os.path.basename(path) in LOCKFILES


def new_names(diff):
    """[(path, line, name)] of the new identifiers, in diff order."""
    added, seen, old = [], set(), set()
    path, old_left, new_left, line_no, quote = '', 0, 0, 0, None
    old_path, skip, in_call = '', False, False   # in_call: the last new-side code line ends with `(` or `,`
    for line in diff.splitlines():
        if old_left > 0 or new_left > 0:
            tag, body = line[:1], line[1:]
            if skip:
                if tag == '+':
                    new_left -= 1
                elif tag == '-':
                    old_left -= 1
                elif tag != '\\':
                    old_left -= 1
                    new_left -= 1
                continue
            if tag == '+':
                code, quote = code_part(body, quote)
                for name in declared(code, path, in_call):
                    if name not in seen:
                        seen.add(name)
                        added.append((path, line_no, name))
                if code.strip():
                    in_call = code.rstrip().endswith(('(', ','))
                new_left -= 1
                line_no += 1
            elif tag == '-':
                old.update(IDENT.findall(body))
                old_left -= 1
            elif tag != '\\':
                code, quote = code_part(body, quote)
                if code.strip():
                    in_call = code.rstrip().endswith(('(', ','))
                old.update(IDENT.findall(body))
                old_left -= 1
                new_left -= 1
                line_no += 1
            continue
        if line.startswith('--- '):
            old_path = line[4:].strip()
            continue
        if line.startswith('+++ '):
            path = line[4:].strip()
            path = path[2:] if path.startswith('b/') else path
            quote, in_call = None, False
            skip = any(ignored(p) for p in (old_path, path) if p != '/dev/null')
            continue
        m = HUNK.match(line)
        if m:
            old_left = 1 if m.group(1) is None else int(m.group(1))
            new_left = 1 if m.group(3) is None else int(m.group(3))
            line_no = int(m.group(2))
            in_call = False
    return [a for a in added if a[2] not in old]


def words(name):
    return [w for w in re.sub(r'([a-z0-9])([A-Z])', r'\1 \2', name).replace('_', ' ').split() if w]


def language(glossary):
    """`language` of the context.json above the glossary file, `en` when there is none to read."""
    root = pg.find_root(os.path.dirname(os.path.abspath(glossary)))
    try:
        return pg.load_cfg(root)['language'] if root else 'en'
    except (OSError, ValueError, AttributeError, TypeError):
        return 'en'


def glossary_index(path, lang):
    """({covering alias key}, {avoid alias key: term})."""
    cover, avoid = set(), {}
    for entry in pg.parse_glossary(path, pg.SECTIONS['pitfalls'], lang):
        for alias, kind in entry['aliases']:
            if kind in ('biz', 'code'):
                cover.add(alias)
            elif kind == 'avoid':
                avoid.setdefault(alias, entry['term'])
    return cover, avoid


def keys(name, lang):
    ws = words(name)
    out = [pg.key(name, lang)]
    out += [pg.key(' '.join(ws[i:j]), lang) for i in range(len(ws)) for j in range(i + 1, len(ws) + 1)]
    return out


def main(argv):
    try:
        rng, git, rest = parse_args(argv)
        glossary = rest[-1]
        if rng is None:
            try:
                with open(rest[0], encoding='utf-8', errors='replace') as fh:
                    diff = fh.read()
            except OSError as exc:
                raise Failed('cannot read the diff: %s' % exc)
        else:
            try:
                p = subprocess.run([git, 'diff', '--no-color', '--no-ext-diff', '--src-prefix=a/', '--dst-prefix=b/', rng],
                                   capture_output=True)
            except OSError as exc:
                raise Failed('cannot run %s: %s' % (git, exc))
            if p.returncode != 0:
                raise Failed('%s diff %s: %s' % (git, rng, p.stderr.decode('utf-8', 'replace').strip()))
            diff = p.stdout.decode('utf-8', 'replace')
        names = new_names(diff)
        if glossary in NO_GLOSSARY or not os.path.isfile(glossary):
            head, listed = 'NO GLOSSARY: %d new names' % len(names), [(p, n, name, '') for p, n, name in names]
        else:
            lang = language(glossary)
            cover, avoid = glossary_index(glossary, lang)
            listed = []
            for p, n, name in names:
                ks = keys(name, lang)
                bad = next((avoid[k] for k in ks if k in avoid), None)
                if bad is not None:
                    listed.append((p, n, name, ' · avoid → %s' % bad))
                elif not any(k in cover for k in ks):
                    listed.append((p, n, name, ''))
            head = 'NEW NAMES: %d without a glossary term (of %d)' % (len(listed), len(names))
    except Failed as exc:
        print('NEW_NAMES FAILED: %s' % exc)
        return 2
    print(head)
    for p, n, name, suffix in listed[:LIMIT]:
        print('%s:%d %s%s' % (p, n, name, suffix))
    if len(listed) > LIMIT:
        print('… %d more' % (len(listed) - LIMIT))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
