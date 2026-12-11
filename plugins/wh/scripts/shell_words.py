"""The simple commands of a Bash command string, each as its list of words: the string read as a shell would split it.

    from shell_words import commands
    commands('a && b "c d"; e | f')   # [['a'], ['b', 'c d'], ['e'], ['f']]

Read with `shlex` (POSIX mode, punctuation characters, no comment characters): quotes are resolved and a quoted string
is one word, whatever it holds. A comment, an unquoted `#` that starts a word (line start, after whitespace or an
operator character), is dropped up to the end of its line, as the shell does; a `#` inside a word (`a#b`, a URL
fragment) or inside quotes is text. A command ends at an operator outside quotes (`;`, `&`, `&&`, `|`, `||`, `(`,
`)` and their runs, such as `);`) and at a newline outside quotes; a line ending in a backslash goes on in the next
line.
A redirection stays among its command's words (`2>&1` gives `2`, `>&`, `1`; `<<'EOF'` gives `<<`, `EOF`). After a
`<<` (or `<<-`) the heredoc body is skipped up to the line that holds only the delimiter (quotes around it removed;
`<<-` also accepts leading tabs); a here-string `<<<` is only a word. A `<<` inside an arithmetic, from a `((` (with
or without `$`) up to its matching `))`, is a shift, not a heredoc. A substitution `$(...)` is not parsed as one:
its parentheses are operators, so `x=$(a b)` gives `['x=$']` and `['a', 'b']`; a backquoted one stays inside its word.
An unbalanced quote: the text is cut at its first `<<` and read once more; still unbalanced, or no `<<`, the result is
`[]`. Empty commands are dropped; a non-string argument gives `[]`. Stdlib only; importing it has no effect.
"""
import shlex


class _Lexer(shlex.shlex):
    """shlex that also tells whether the token it returns is an operator: its first character, past the whitespace,
    is a punctuation character (a quoted word starts with its quote)."""

    def __init__(self, text):
        super().__init__(text, posix=True, punctuation_chars=True)
        self.whitespace_split = True
        self.commenters = ''
        self.operator = False

    def read_token(self):
        while True:
            c = self._pushback_chars.pop() if self._pushback_chars else self.instream.read(1)
            if not c or c not in self.whitespace:
                break
        if c:
            self._pushback_chars.append(c)
        self.operator = bool(c) and c in self.punctuation_chars
        return super().read_token()


def _scan(line, quote):
    """(the line without its comment, quote still open at its end, it ends in a backslash that continues it outside
    quotes). A comment is an unquoted `#` that starts a word (line start, after whitespace or an operator character)
    up to the end of the line; a `#` inside a word (`a#b`) or inside quotes is text."""
    i = 0
    while i < len(line):
        c = line[i]
        if quote == "'":
            if c == "'":
                quote = None
        elif c == '\\':
            if i == len(line) - 1 and quote is None:
                return line, None, True
            i += 1
        elif quote == '"':
            if c == '"':
                quote = None
        elif c in '\'"':
            quote = c
        elif c == '#' and (i == 0 or line[i - 1] in ' \t();<>|&'):
            return line[:i], None, False
        i += 1
    return line, quote, False


def _split(chunk, out):
    """Appends the commands of one logical line (no newline outside quotes) to `out`; returns its heredocs as
    [(delimiter, leading tabs allowed)] in order. Raises ValueError on an unbalanced quote."""
    lexer, words, heredocs, cmd = _Lexer(chunk), [], [], []
    while True:
        token = lexer.get_token()
        if token is None:
            break
        words.append((token, lexer.operator))
    i, depth, arith = 0, 0, None
    while i < len(words):
        token, operator = words[i]
        i += 1
        if operator:
            for k, c in enumerate(token):
                if c == '(':
                    depth += 1
                    if arith is None and k > 0 and token[k - 1] == '(':
                        arith = depth - 2
                elif c == ')':
                    depth -= 1
                    if arith is not None and depth <= arith:
                        arith = None
        if not operator or token[0] in '<>' or token.startswith('&>'):
            cmd.append(token)
            if operator and token == '<<' and arith is None and i < len(words) and not words[i][1]:
                delimiter = words[i][0]
                tabs = delimiter.startswith('-')
                if delimiter == '-' and i + 1 < len(words) and not words[i + 1][1]:
                    cmd.append(delimiter)
                    i += 1
                    delimiter = words[i][0]
                elif tabs:
                    delimiter = delimiter[1:]
                heredocs.append((delimiter, tabs))
            continue
        if cmd:
            out.append(cmd)
        cmd = []
    if cmd:
        out.append(cmd)
    return heredocs


def _commands(text):
    out, lines, i = [], text.split('\n'), 0
    while i < len(lines):
        chunk, quote = '', None
        while i < len(lines):
            line, quote, continued = _scan(lines[i], quote)
            i += 1
            if continued:
                chunk += line[:-1]
                continue
            chunk += line
            if quote is None:
                break
            chunk += '\n'
        for delimiter, tabs in _split(chunk, out):
            while i < len(lines):
                body = lines[i]
                i += 1
                if (body.lstrip('\t') if tabs else body) == delimiter:
                    break
    return out


def commands(text):
    """The simple commands of a Bash command string (module docstring): [[word, ...], ...]."""
    if not isinstance(text, str):
        return []
    try:
        return _commands(text)
    except ValueError:
        cut = text.find('<<')
        if cut < 0:
            return []
        try:
            return _commands(text[:cut])
        except ValueError:
            return []
