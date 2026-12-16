#!/usr/bin/env python3
"""UserPromptSubmit hook: enriches the prompt with pointers from the glossary, the feature map and CodeGraph.

Deterministic and offline. The project declares its sources in `.claude/profile/context.json`; without that file the
hook does nothing. The graph (term -> feature -> symbol) is cached in ~/.cache/wh-harness and only rebuilt when
a source changes.

Manual use:
  prompt_graph.py --query "text" [--root DIR] [--explain]    # shows what would be injected
  prompt_graph.py --build [--root DIR]                       # forces the cache rebuild
"""
import glob
import hashlib
import json
import os
import pathlib
import re
import sqlite3
import sys
import unicodedata

CONFIG = os.path.join('.claude', 'profile', 'context.json')
CACHE_DIR = os.environ.get('WH_CACHE_DIR') or os.path.join(os.path.expanduser('~'), '.cache', 'wh-harness')
GRAPH_VERSION = 3
# Frames the harness puts in front of a prompt that is not the user's words: a subagent's hand-back, a message from
# another session, a task notification. Their text matched glossary words by accident in every hand-back of two
# 2026-11 sessions and changed no decision, so the hook stays silent for them.
NOT_A_REQUEST = ('[Subagent hand-back]', 'Another Claude session sent a message:', '<agent-message',
                 '<cross-session-message', '<task-notification')
MAX_NGRAM = 5
DEFAULTS = {
    'glossary': 'docs/GLOSSARY.md',
    'features': 'docs/features',
    'feature_index': 'docs/features/README.md',
    'codegraph': '.codegraph/codegraph.db',
    'declarations': [],
    'max_features': 3,
    'max_terms': 4,
    'max_symbols': 5,
    'min_score': 1.2,
    'max_interactions': 6,
    'min_prompt': 12,
    'max_chars': 900,
    'language': 'en',
}
LABELS = {
    'pt': {'head': 'Contexto determinístico (glossário + features + CodeGraph); só ponteiros, confira antes de afirmar.',
           'avoid': 'Evite "%s": o termo é %s (%s)', 'terms': 'Termos', 'read': 'Ler', 'near': 'Interage com',
           'symbols': 'Símbolos'},
    'en': {'head': 'Deterministic context (glossary + features + CodeGraph); pointers only, verify before asserting.',
           'avoid': 'Avoid "%s": the term is %s (%s)', 'terms': 'Terms', 'read': 'Read', 'near': 'Interacts with',
           'symbols': 'Symbols'},
}
# Plural rules and the connective between two business names, per language; an unknown language reads as English.
LANG = {
    'pt': {'stem': (('oes', 'ao'), ('aes', 'ao'), ('ais', 'al'), ('eis', 'el'), ('ns', 'm')), 'and': 'e'},
    'en': {'stem': (), 'and': 'and'},
}
# Accepted section names (PT and EN); context.json may replace them.
SECTIONS = {
    'symbols': ['Símbolos de entrada', 'Entry symbols'],
    'interactions': ['Interações', 'Interactions'],
    'pitfalls': ['Armadilhas', 'Pitfalls'],
}
# Key names of before the English ones, still read: old -> new, at the top of context.json and inside `sections`.
LEGACY = {
    'top': {'glossario': 'glossary', 'indice_features': 'feature_index', 'max_termos': 'max_terms',
            'max_simbolos': 'max_symbols', 'max_interage': 'max_interactions', 'idioma': 'language',
            'secoes': 'sections'},
    'sections': {'simbolos': 'symbols', 'interacoes': 'interactions', 'armadilhas': 'pitfalls'},
}
LEGACY_GLOSSARY = 'docs/GLOSSARIO.md'  # the old default, used when no key names a glossary and the new default is absent
# Weight of each kind of alias -> feature edge.
W_KEYWORD, W_ALIAS, W_SYMBOL, W_GLOSS = 3.0, 3.0, 2.0, 1.0
KIND_RANK = {'class': 0, 'interface': 1, 'struct': 1, 'enum': 1, 'route': 2, 'method': 3, 'property': 4,
             'constant': 5, 'enum_member': 6, 'field': 6, 'function': 3}
BACKTICK = re.compile(r'`([^`]+)`')
# Test folder or file: tests/, spec/, __tests__/, *Tests.cs, *.test.ts, *_test.go…
TEST_PATH = re.compile(r'(^|/)(tests?|specs?|__tests__)(/|$)|(tests?|spec)\.[a-z]+$|_test\.[a-z]+$', re.I)
IDENT = re.compile(r'^[A-Za-z_][A-Za-z0-9_.]*$')


# ---------- normalization ----------

def _stem(tok, rules):
    for suf, rep in rules:
        if tok.endswith(suf) and len(tok) > len(suf) + 2:
            return tok[:-len(suf)] + rep
    if tok.endswith('s') and len(tok) > 3 and not tok.endswith('ss'):
        return tok[:-1]
    return tok


def tokens(text, lang='en'):
    rules = LANG.get(lang, LANG['en'])['stem']
    text = unicodedata.normalize('NFKD', text)
    text = ''.join(c for c in text if not unicodedata.combining(c)).lower()
    return [_stem(t, rules) for t in re.findall(r'[a-z0-9_]+', text)]


def key(text, lang='en'):
    return ' '.join(tokens(text, lang))


def clean_md(text):
    text = re.sub(r'\[([^\]]+)\]\([^)]*\)', r'\1', text)
    return re.sub(r'\*\*|__', '', text).strip()


# ---------- source parsing ----------

def split_row(line):
    cells, buf, tick = [], [], False
    for ch in line.strip().strip('|'):
        if ch == '`':
            tick = not tick
        if ch == '|' and not tick:
            cells.append(''.join(buf).strip())
            buf = []
        else:
            buf.append(ch)
    cells.append(''.join(buf).strip())
    return cells


def split_keywords(cell):
    """Splits on commas and parentheses, without cutting what is inside backticks."""
    parts, buf, tick = [], [], False
    for ch in cell:
        if ch == '`':
            tick = not tick
        if not tick and ch in ',()':
            parts.append(''.join(buf))
            buf = []
        else:
            buf.append(ch)
    parts.append(''.join(buf))
    return parts


def business_aliases(cell, lang='en'):
    outside = re.sub(r'\([^)]*\)', ' ', cell)
    outside = re.sub(r'`[^`]*`', ' ', outside)
    parts = re.split(r'\s*/\s*|,\s*|\s+%s\s+(?=[A-ZÀ-Ú])' % LANG.get(lang, LANG['en'])['and'], outside)
    return [p for p in (re.sub(r'[^\w\s\-áéíóúâêôãõçÁÉÍÓÚÂÊÔÃÕÇ]', '', x).strip() for x in parts) if len(p) >= 3]


def code_aliases(cell):
    out = []
    for raw in BACKTICK.findall(cell):
        raw = raw.strip()
        if len(raw) >= 3 and (IDENT.match(raw) or raw.startswith(('GET ', 'POST ', 'PUT ', 'DELETE '))):
            out.append(raw)
    return out


def parse_glossary(path, pitfalls, lang='en'):
    entries, section = [], ''
    with open(path, encoding='utf-8') as fh:
        lines = fh.read().splitlines()
    sep = re.compile(r'^\|\s*:?-')
    for n, line in enumerate(lines):
        if line.startswith('## '):
            section = line[3:].strip()
            continue
        if not line.startswith('|') or sep.match(line):
            continue
        if n + 1 < len(lines) and sep.match(lines[n + 1]):
            continue  # table header
        cells = split_row(line)
        if len(cells) < 2:
            continue
        if any(section.startswith(t) for t in pitfalls):
            entries.append({'term': clean_md(cells[1]), 'code': cells[0], 'avoid': '',
                            'aliases': [[key(a, lang), 'code'] for a in code_aliases(cells[0])]})
            continue
        avoid = cells[2] if len(cells) > 2 else ''
        aliases = [[key(a, lang), 'biz'] for a in business_aliases(cells[0], lang)]
        aliases += [[key(a, lang), 'code'] for a in code_aliases(cells[1])]
        aliases += [[key(a, lang), 'avoid'] for a in re.findall(r'"([^"]{3,40})"', avoid)]
        entries.append({'term': clean_md(cells[0]), 'code': cells[1], 'avoid': avoid,
                        'aliases': [a for a in aliases if a[0]]})
    return entries


def section(text, titles):
    for title in titles:
        m = re.search(r'^## ' + re.escape(title) + r'\s*$(.*?)(?=^## |\Z)', text, re.M | re.S)
        if m:
            return m.group(1)
    return ''


def parse_features(root, cfg):
    feat_dir = os.path.join(root, cfg['features'])
    feats = {}
    for path in sorted(glob.glob(os.path.join(feat_dir, '*.md'))):
        name = os.path.basename(path)
        if name.lower() == 'readme.md':
            continue
        with open(path, encoding='utf-8') as fh:
            text = fh.read()
        title = re.search(r'^# (.+)$', text, re.M)
        fm = re.search(r'^aliases:\s*\[(.*)\]\s*$', text, re.M)
        symbols = BACKTICK.findall(section(text, cfg['sections']['symbols']))
        links = re.findall(r'\]\(([\w\-]+\.md)\)', section(text, cfg['sections']['interactions']))
        feats[name] = {
            'path': os.path.relpath(path, root).replace(os.sep, '/'),
            'title': clean_md(title.group(1)) if title else name,
            'aliases': [a.strip() for a in fm.group(1).split(',')] if fm else [],
            'symbols': [s for s in symbols if IDENT.match(s)],
            'near': [l for l in dict.fromkeys(links) if l != name],
            'body': ' ' + key(text, cfg['language']) + ' ',
            'keywords': [],
        }
    idx = os.path.join(root, cfg['feature_index'])
    if os.path.exists(idx):
        with open(idx, encoding='utf-8') as fh:
            for line in fh:
                m = re.match(r'^\|\s*\[([\w\-]+\.md)\]', line)
                if not m or m.group(1) not in feats:
                    continue
                cells = split_row(line)
                kws = []
                for cell in cells[1:]:
                    kws += [clean_md(k).strip('`').strip() for k in split_keywords(cell)]
                feats[m.group(1)]['keywords'] = [k for k in kws if len(k) >= 3]
    return feats


def declarations(cfg):
    """(glob, compiled regex) of each valid entry of `declarations`; a malformed one is skipped."""
    entries = cfg['declarations'] if isinstance(cfg['declarations'], list) else []
    out = []
    for entry in entries:
        if not isinstance(entry, dict) or not all(isinstance(entry.get(k), str) for k in ('glob', 'regex')):
            continue
        try:
            pattern = re.compile(entry['regex'], re.M)
        except (re.error, OverflowError):
            continue
        if pattern.groups:
            out.append((entry['glob'], pattern))
    return out


def resolve_symbols(root, cfg, names):
    found = {}
    db = os.path.join(root, cfg['codegraph'])
    if names and os.path.exists(db):
        try:
            con = sqlite3.connect(pathlib.Path(db).resolve().as_uri() + '?mode=ro', uri=True, timeout=1)
            rows = con.execute('SELECT name, kind, file_path, start_line FROM nodes WHERE name IN (%s)'
                               % ','.join('?' * len(names)), list(names)).fetchall()
            con.close()
        except sqlite3.Error:
            rows = []
        for name, kind, path, line in sorted(rows, key=lambda r: (bool(TEST_PATH.search(r[2])), KIND_RANK.get(r[1], 9), len(r[2]))):
            found.setdefault(name, '%s:%d' % (path, line))
    for g, pattern in declarations(cfg):
        for path in glob.glob(os.path.join(root, g), recursive=True):
            try:
                with open(path, encoding='utf-8') as fh:
                    head = fh.read(4000)
            except (OSError, ValueError):  # unreadable, a folder, or not UTF-8
                continue
            m = pattern.search(head)
            if m and m.group(1) in names:
                found.setdefault(m.group(1), os.path.relpath(path, root).replace(os.sep, '/') + ':1')
    return found


# ---------- graph ----------

def build_graph(root, cfg):
    lang = cfg['language']
    gloss_path = os.path.join(root, cfg['glossary'])
    entries = parse_glossary(gloss_path, cfg['sections']['pitfalls'], lang) if os.path.exists(gloss_path) else []
    feats = parse_features(root, cfg)
    index = {}  # key -> [[type, id, weight]]

    def add(k, typ, ident, w):
        if k and len(k) >= 3:
            index.setdefault(k, []).append([typ, ident, w])

    for name, f in feats.items():
        for kw in f['keywords']:
            add(key(kw, lang), 'f', name, W_KEYWORD)
        for a in f['aliases'] + [f['title']]:
            add(key(a, lang), 'f', name, W_ALIAS)
        for s in f['symbols']:
            add(key(s, lang), 'f', name, W_SYMBOL)
    # An Avoid alias only counts when the word is not a proper term of another row.
    proper = {a[0] for e in entries for a in e['aliases'] if a[1] != 'avoid'}
    gloss2feat = []
    for i, e in enumerate(entries):
        for k, kind in e['aliases']:
            if kind == 'avoid' and k in proper:
                continue
            add(k, 'e' if kind == 'avoid' else 'g', i, 1.0)
        keys = [k for k, kind in e['aliases'] if kind != 'avoid']
        gloss2feat.append([n for n, f in feats.items() if any(' %s ' % k in f['body'] for k in keys)])
    symbols = {s for f in feats.values() for s in f['symbols']}
    symbols |= {a for e in entries for a in code_aliases(e['code']) if IDENT.match(a)}
    for f in feats.values():
        del f['body']
    return {
        'version': GRAPH_VERSION,
        'glossary': [{'term': e['term'], 'code': e['code'], 'avoid': e['avoid']} for e in entries],
        'gloss2feat': gloss2feat,
        'features': feats,
        'index': index,
        'symbols': resolve_symbols(root, cfg, symbols),
    }


def signature(root, cfg):
    paths = [os.path.join(root, CONFIG), os.path.join(root, cfg['glossary']), os.path.join(root, cfg['codegraph'])]
    paths += glob.glob(os.path.join(root, cfg['features'], '*.md'))
    parts = [str(GRAPH_VERSION), os.path.getmtime(__file__).__repr__()]
    for p in sorted(paths):
        try:
            st = os.stat(p)
            parts.append('%s:%d:%d' % (p, st.st_mtime_ns, st.st_size))
        except OSError:
            parts.append(p + ':-')
    return hashlib.sha1('|'.join(parts).encode()).hexdigest()


def load_graph(root, cfg, force=False):
    cache = os.path.join(CACHE_DIR, hashlib.sha1(root.encode()).hexdigest()[:16] + '.json')
    sig = signature(root, cfg)
    if not force and os.path.exists(cache):
        try:
            with open(cache, encoding='utf-8') as fh:
                data = json.load(fh)
            if data.get('sig') == sig:
                return data
        except (OSError, ValueError):
            pass
    data = build_graph(root, cfg)
    data['sig'] = sig
    try:
        os.makedirs(CACHE_DIR, exist_ok=True)
        tmp = cache + '.%d.tmp' % os.getpid()
        with open(tmp, 'w', encoding='utf-8') as fh:
            json.dump(data, fh, ensure_ascii=False, separators=(',', ':'))
        os.replace(tmp, cache)
    except OSError:
        pass  # cache not writable (read-only home, sandbox): the graph serves only this prompt
    return data


# ---------- query ----------

def match(graph, prompt, lang='en'):
    toks = tokens(prompt, lang)
    used = [False] * len(toks)
    hits = []
    for n in range(min(MAX_NGRAM, len(toks)), 0, -1):
        for i in range(len(toks) - n + 1):
            if any(used[i:i + n]):
                continue
            k = ' '.join(toks[i:i + n])
            if k in graph['index']:
                hits.append(k)
                for j in range(i, i + n):
                    used[j] = True
    return hits


def score(graph, hits):
    feats, terms, avoids = {}, {}, {}
    for k in hits:
        targets = graph['index'][k]
        nfeat = sum(1 for t in targets if t[0] == 'f') or 1
        for typ, ident, w in targets:
            if typ == 'f':
                feats[ident] = feats.get(ident, 0) + w / nfeat
            elif typ == 'g':
                terms[ident] = terms.get(ident, 0) + 1
            elif typ == 'e':
                avoids.setdefault(ident, k)
    for i in list(terms) + list(avoids):
        linked = graph['gloss2feat'][i]
        for f in linked:
            feats[f] = feats.get(f, 0) + W_GLOSS / max(len(linked), 1)
    return feats, terms, avoids


def short(text, n):
    text = re.sub(r'\s+', ' ', text).strip()
    return text if len(text) <= n else text[:n - 1].rstrip() + '…'


def render(graph, cfg, prompt, explain=False):
    hits = match(graph, prompt, cfg['language'])
    feats, terms, avoids = score(graph, hits)
    ranked = sorted(feats.items(), key=lambda kv: -kv[1])
    chosen = [f for f, s in ranked if s >= cfg['min_score']][:cfg['max_features']]
    gl = graph['glossary']
    lb = LABELS.get(cfg['language'], LABELS['en'])
    lines = []
    for i, k in list(avoids.items())[:2]:
        e = gl[i]
        lines.append(lb['avoid'] % (k, e['term'], short(e['code'], 60)))
    term_ids = sorted(terms, key=lambda i: -terms[i])[:cfg['max_terms']]
    if term_ids:
        lines.append(lb['terms'] + ': ' + ' · '.join('%s = %s' % (short(re.sub(r'\s*\([^)]*\)', '', gl[i]['term']), 40),
                                                       short(gl[i]['code'], 70))
                                             for i in term_ids))
    if chosen:
        fs = graph['features']
        lines.append(lb['read'] + ': ' + ' · '.join('%s (%s)' % (fs[f]['path'], short(fs[f]['title'], 45)) for f in chosen))
        near = [n for n in fs[chosen[0]]['near'] if n not in chosen]
        if near:
            lines.append(lb['near'] + ': ' + ', '.join(n[:-3] for n in near[:cfg['max_interactions']]))
    # Symbols cited in the prompt first, then the features' entry symbols, alternating between them.
    cited = [s for s in graph['symbols'] if key(s, cfg['language']) in hits]
    queues = [list(graph['features'][f]['symbols']) for f in chosen]
    order = cited + [q.pop(0) for _ in range(8) for q in queues if q]
    syms, seen = [], set()
    for s in order:
        if s in graph['symbols'] and s not in seen:
            seen.add(s)
            syms.append('%s %s' % (s, graph['symbols'][s]))
    if syms:
        lines.append(lb['symbols'] + ': ' + ' · '.join(syms[:cfg['max_symbols']]))
    if not lines:
        out = ''
    else:
        out = '[wh:prompt-graph] ' + lb['head']
        for line in lines:  # only whole lines within the cap; the first that does not fit is cut, the rest dropped
            if len(out) + 1 + len(line) <= cfg['max_chars']:
                out += '\n' + line
            else:
                room = cfg['max_chars'] - len(out) - 2
                if room >= 20:
                    out += '\n' + line[:room].rstrip() + '…'
                break
    if explain:
        sys.stderr.write('hits=%s\nfeatures=%s\n' % (hits, ranked[:8]))
    return out


# ---------- entry point ----------

def find_root(start):
    cur = os.path.abspath(start)
    while True:
        if os.path.exists(os.path.join(cur, CONFIG)):
            return cur
        parent = os.path.dirname(cur)
        if parent == cur:
            return None
        cur = parent


def rename_keys(data, table):
    """`data` with the old keys of `table` under their new names; the new key wins when both are present."""
    out = {k: v for k, v in data.items() if k not in table}
    for old, new in table.items():
        if old in data:
            out.setdefault(new, data[old])
    return out


def current_keys(project):
    """A project's `context.json` object with every `LEGACY` key under its current name."""
    out = rename_keys(project, LEGACY['top'])
    if isinstance(out.get('sections'), dict):
        out['sections'] = rename_keys(out['sections'], LEGACY['sections'])
    return out


def default_glossary(root):
    """The glossary of a project that names none: the old default when only that file exists."""
    if not os.path.exists(os.path.join(root, DEFAULTS['glossary'])) and os.path.exists(os.path.join(root, LEGACY_GLOSSARY)):
        return LEGACY_GLOSSARY
    return DEFAULTS['glossary']


def load_cfg(root):
    with open(os.path.join(root, CONFIG), encoding='utf-8') as fh:
        project = current_keys(json.load(fh))
    cfg = dict(DEFAULTS, glossary=default_glossary(root))
    cfg.update(project)
    cfg['sections'] = dict(SECTIONS, **project.get('sections', {}))
    if not isinstance(cfg['language'], str):
        cfg['language'] = 'en'
    return cfg


def main(argv):
    if '--build' in argv or '--query' in argv:
        rest = [a for a in argv[1:] if a not in ('--build', '--explain')]
        args = dict(zip(rest[0::2], rest[1::2]))
        root = find_root(args.get('--root', '.'))
        if not root:
            sys.exit('no %s' % CONFIG)
        cfg = load_cfg(root)
        graph = load_graph(root, cfg, force='--build' in argv)
        if '--build' in argv:
            print('graph: %d keys, %d features, %d terms, %d symbols' % (
                len(graph['index']), len(graph['features']), len(graph['glossary']), len(graph['symbols'])))
        if '--query' in args:
            print(render(graph, cfg, args['--query'], explain='--explain' in argv))
        return
    if os.environ.get('WH_PROMPT_GRAPH') == '0':
        return
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return
    prompt = event.get('prompt') or ''
    if prompt.lstrip().startswith(NOT_A_REQUEST):
        return
    root = find_root(event.get('cwd') or os.getcwd())
    if not root:
        return
    cfg = load_cfg(root)
    if len(prompt.strip()) < cfg['min_prompt']:
        return
    text = render(load_graph(root, cfg), cfg, prompt)
    if text:
        json.dump({'hookSpecificOutput': {'hookEventName': 'UserPromptSubmit', 'additionalContext': text}}, sys.stdout,
                  ensure_ascii=False)


if __name__ == '__main__':
    try:
        main(sys.argv)
    except Exception as exc:  # the hook never blocks the prompt
        if '--query' in sys.argv or '--build' in sys.argv:
            raise
        sys.stderr.write('prompt_graph: %s\n' % exc)
