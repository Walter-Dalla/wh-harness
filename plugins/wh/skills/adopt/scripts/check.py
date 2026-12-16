#!/usr/bin/env python3
"""Adoption diagnosis of the `wh` harness in a repository: what exists, what is missing, what is off the template.

Deterministic, stdlib only, never writes to the repo. One line per item: `OK | MISSING | OUTDATED | WARN | ACCEPTED  <item>  <detail>`
(ACCEPTED: a WARN or MISSING line the owner listed in `.claude/profile/check.json`).
Exits with 1 when there is any MISSING or OUTDATED, 0 otherwise.

Usage:
  check.py [--root DIR] [--plugin-root DIR] [--json]
"""
import datetime
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_PLUGIN = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
PROFILE_DIR = os.path.join('.claude', 'profile')
LIMIT_COMMON, LIMIT_SKILL = 3000, 4500  # characters
# a citation of a profile section, chained `§ A and § B` included (the reading of tests/test_refs.py)
CITE = re.compile(r'(profile|Profile|_common)`?\s+§\s+')
CHAIN = re.compile(r'(?:\s*\([^)]*\))?\s*(?:,|and|or)\s+§\s+')
MARKETPLACE, PLUGIN_ID = 'wh-harness', 'wh@wh-harness'
STALE_DAYS = 30  # a github or git marketplace copy older than this warns
CONTEXT_KEYS = {'glossary', 'features', 'feature_index', 'codegraph', 'declarations', 'max_features', 'max_terms',
                'max_symbols', 'max_interactions', 'min_score', 'min_prompt', 'max_chars', 'language', 'sections'}
REPLACED_KEYS = {'class_name_globs': 'declarations (a list of {glob, regex})'}  # known, but no longer read
OLD_ITEMS = {'glossario': 'glossary', 'indice_features': 'feature_index'}  # item names an accepted entry may still use
NO_PROFILE = {'profile', 'retro', 'adopt', 'quick', 'pending', 'plan', 'secrets-audit'}
OLD_SKILLS = {'adotar': 'adopt', 'limpeza': 'cleanup', 'perfil': 'profile'}
AGENTS_DIR = os.path.join('.claude', 'agents')
TEMPLATE_MARK = re.compile(r'<!--\s*wh-template:\s*(\S+)\s+(\d+)\s*-->')
COMMAND_KEYS = ('build', 'suite', 'typecheck', 'service', 'health')
COMMAND_LINE = re.compile(r'^(build|suite|typecheck|service|health):[ \t]+(`[^`]+`|—)')
KEY_FILES = ('*.pem', '*.key', '.claude/settings.local.json')
# one path per entry the diagnosis requires ignored, asked to git in a single call (a folder carries its slash)
PROBES = {'.codegraph': '.codegraph/', 'retro': 'retro/', 'pending': 'pending/', '.env': '.env', '.env.*': '.env.wh-probe',
          '*.pem': 'wh-probe.pem', '*.key': 'wh-probe.key', '.claude/settings.local.json': '.claude/settings.local.json',
          '.impl': '.impl/'}
OUTSIDE = 'ignored only by %s (outside the repository: holds in this clone only)'
EDGE = '\'"()[]{},;:'  # punctuation a command glues to a path


def headings(text):
    return [m.group(1).strip() for m in re.finditer(r'^## (.+)$', text, re.M)]


def read(path):
    try:
        with open(path, encoding='utf-8') as fh:
            return fh.read()
    except OSError:
        return None


def template(path):
    """`##` sections of the ```markdown block of a PROFILE.md/COMMON.md."""
    text = read(path) or ''
    m = re.search(r'```markdown\n(.*?)```', text, re.S)
    return headings(m.group(1) if m else text)


def load(path):
    """The JSON of a file, or None when it is absent, unreadable or not JSON."""
    try:
        text = read(path)
        return None if text is None else json.loads(text)
    except ValueError:
        return None


def version_of(path):
    """`version` of a plugin.json as a tuple of its integers, with its text; None when absent or of another shape."""
    cfg = load(path)
    ver = cfg.get('version') if isinstance(cfg, dict) else None
    if not isinstance(ver, str) or not re.search(r'\d', ver):
        return None
    return tuple(int(n) for n in re.findall(r'\d+', ver)), ver


def word(w):
    """The path candidate of a word of a backticked span: the punctuation glued to its ends and a sentence's period off,
    the value of a `NAME=value`."""
    w = w.strip(EDGE)
    if w.endswith('.'):
        w = w[:-1]
    m = re.match(r'[A-Za-z_][A-Za-z0-9_]*=(.*)$', w)
    return m.group(1).strip(EDGE) if m else w


def balanced(w):
    """True when the parentheses of `w` open and close in order (`app/(auth)/x.tsx`); none counts as balanced."""
    depth = 0
    for ch in w:
        depth += {'(': 1, ')': -1}.get(ch, 0)
        if depth < 0:
            return False
    return depth == 0


def sections(text):
    """(name, characters) of each `## ` section, from its heading line to the next one or the end."""
    marks = list(re.finditer(r'^## (.+)$', text, re.M))
    ends = [m.start() for m in marks[1:]] + [len(text)]
    return [(m.group(1).strip(), end - m.start()) for m, end in zip(marks, ends)]


def longest(rest, names):
    """The longest of `names` that `rest` starts with, in full (ending at a word boundary)."""
    best = None
    for name in names:
        if rest.lower().startswith(name.lower()) and not rest[len(name):len(name) + 1].isalnum():
            if best is None or len(name) > len(best):
                best = name
    return best


class Check:
    def __init__(self, root, plugin):
        self.root, self.plugin = root, plugin
        self.items = []
        self._names = None
        self._extensions = None
        self._readers = None

    def add(self, state, item, detail=''):
        self.items.append({'state': state, 'item': item, 'detail': detail})

    def p(self, *parts):
        return os.path.join(self.root, *parts)

    def skills(self):
        return sorted(os.path.basename(os.path.dirname(f)) for f in glob.glob(os.path.join(self.plugin, 'skills', '*', 'SKILL.md')))

    # ---- items ----

    def repo_map(self):
        for name in ('CLAUDE.md', 'AGENTS.md'):
            if os.path.isfile(self.p(name)):
                self.add('OK', 'repo map', name)
                return
        self.add('MISSING', 'repo map', 'CLAUDE.md or AGENTS.md at the root (first source of the profile skill)')

    def legacy(self):
        """A `.claude/perfil/` folder is the profile layout before 0.7.0: renamed files and Portuguese headings."""
        if not os.path.isdir(self.p('.claude', 'perfil')):
            return
        state = 'WARN' if os.path.isdir(self.p(PROFILE_DIR)) else 'MISSING'
        self.add(state, 'profile folder', '.claude/perfil/ is the layout before 0.7.0: git mv .claude/perfil .claude/profile, '
                 '_comum.md → _common.md, contexto.json → context.json, then /wh:profile (English headings)')

    def profile(self, path, tpl, limit, name):
        text = read(path)
        if text is None:
            self.add('MISSING', 'profile ' + name, path.replace(self.root + os.sep, ''))
            return
        missing = [s for s in template(tpl) if s not in headings(text)]
        if missing:
            self.add('MISSING', 'profile ' + name, 'missing sections: ' + ', '.join(missing))
        else:
            self.add('OK', 'profile ' + name)
        if name == 'implementation' and 'Commands' in headings(text):
            self.commands(text, name)
        if len(text) > limit:
            self.add('WARN', 'profile ' + name, self.size(text, limit, name))
        inferred = text.count('[inferred]')
        if inferred:
            self.add('WARN', 'profile ' + name, '%d [inferred] line(s) to confirm with the owner' % inferred)
        # only the dash alone: `— (no service) [owner]` is a decided absence, not an empty section
        empty = [s for s in headings(text) if re.search(r'^## %s\n+—[ \t]*$' % re.escape(s), text, re.M)]
        if empty:
            self.add('WARN', 'profile ' + name, 'sections —: ' + ', '.join(empty))

    def size(self, text, limit, name):
        """Detail of a profile over its size: the three largest sections with who cites each, then the sections nobody cites.
        Only who names a section: `impl-dev` and `impl-qa` read both profile files whole."""
        secs = sections(text)
        cited = self.cited(name, [s for s, _ in secs])
        largest = sorted(secs, key=lambda sec: -sec[1])[:3]
        parts = ['%s %d (cited by %s)' % (s, n, ', '.join(sorted(cited.get(s, ()))) or 'nobody') for s, n in largest]
        nobody = [s for s, _ in secs if not cited.get(s)]
        return '%d characters (target ≤ %d); largest sections: %s; cited by no skill or agent: %s' % (
            len(text), limit, ', '.join(parts), ', '.join(nobody) or '—')

    def readers(self):
        """(reader, skill, lines) of every `agents/*.md` and `skills/*/*.md` of the plugin but the templates, read once;
        skill = the folder under `skills/`, `implementation` for an agent (the agents are that skill's)."""
        if self._readers is None:
            self._readers = []
            paths = glob.glob(os.path.join(self.plugin, 'agents', '*.md')) + glob.glob(os.path.join(self.plugin, 'skills', '*', '*.md'))
            for path in sorted(paths):
                if os.path.basename(path) in ('PROFILE.md', 'COMMON.md'):
                    continue
                parts = os.path.relpath(path, self.plugin).replace(os.sep, '/')[:-len('.md')].split('/')
                try:
                    text = read(path)
                except ValueError:  # not UTF-8: no citation read from it
                    text = None
                if text is not None:
                    skill = 'implementation' if parts[0] == 'agents' else parts[1]
                    self._readers.append(('/'.join(parts[1:]), skill, text.splitlines()))
        return self._readers

    def cited(self, name, names):
        """{section: {reader}} of the profile `name` (`_common` or a skill): `_common § X` anywhere counts for `_common`,
        `profile § X` counts for the skill whose folder holds the citing file (and for implementation from an agent)."""
        out = {}
        for reader, skill, lines in self.readers():
            for line in lines:
                for m in CITE.finditer(line):
                    if (name != '_common') if m.group(1) == '_common' else (skill != name):
                        continue
                    pos = m.end()
                    while True:
                        sec = longest(line[pos:], names)
                        if sec is None:
                            break
                        out.setdefault(sec, set()).add(reader)
                        pos += len(sec)
                        chain = CHAIN.match(line, pos)
                        if not chain:
                            break
                        pos = chain.end()
        return out

    def commands(self, text, name):
        """§ Commands: one `<key>: `<command>`` (or `—`) line per key; build and suite judged by their exit code."""
        m = re.search(r'^## Commands[ \t]*\n(.*?)(?=^## |\Z)', text, re.M | re.S)
        found = {}
        for line in (m.group(1) if m else '').splitlines():
            km = COMMAND_LINE.match(line)
            if km:
                found.setdefault(km.group(1), km.group(2))
        bad = [k for k in COMMAND_KEYS if k not in found]
        if bad:
            self.add('MISSING', 'profile ' + name, 'Commands: missing or malformed keys: ' + ', '.join(bad))
        for key in ('build', 'suite'):
            cmd = found.get(key, '')
            if '|' in cmd and 'pipefail' not in cmd:
                self.add('WARN', 'profile ' + name, 'Commands: %s has a pipe (the verdict is the exit code: no pipe, or set -o pipefail)' % key)

    def profiles(self):
        self.profile(self.p(PROFILE_DIR, '_common.md'), os.path.join(self.plugin, 'skills', 'profile', 'COMMON.md'), LIMIT_COMMON, '_common')
        optional = []
        for skill in self.skills():
            if skill in NO_PROFILE:
                continue
            path = self.p(PROFILE_DIR, skill + '.md')
            tpl = os.path.join(self.plugin, 'skills', skill, 'PROFILE.md')
            if skill == 'implementation' or os.path.isfile(path):
                self.profile(path, tpl, LIMIT_SKILL, skill)
            else:
                optional.append(skill)
        if optional:
            self.add('WARN', 'optional profiles', 'absent (only if the repo uses the skill; /wh:profile <skill>): ' + ', '.join(optional))

    def shadow(self):
        for skill in self.skills():
            if os.path.isdir(self.p('.claude', 'skills', skill)):
                self.add('WARN', 'old skill', '.claude/skills/%s shadows /wh:%s: facts into the profile, then git rm -r' % (skill, skill))
        # the names before 0.7.0; `brainstorm` (removed, no successor) is left out: a project may own a skill of that name
        for old, new in OLD_SKILLS.items():
            if os.path.isdir(self.p('.claude', 'skills', old)):
                self.add('WARN', 'old skill', '.claude/skills/%s is the old name of /wh:%s: facts into the profile, then git rm -r' % (old, new))

    def hook(self):
        """The prompt-graph module of the plugin: the one reading of context.json, old keys included."""
        path = os.path.join(self.plugin, 'scripts')
        if path not in sys.path:
            sys.path.insert(0, path)
        import prompt_graph
        return prompt_graph

    def context(self):
        path = self.p(PROFILE_DIR, 'context.json')
        text = read(path)
        if text is None:
            self.add('MISSING', 'context.json', 'prompt-graph hook off in this repo')
            return
        try:
            cfg = json.loads(text)
        except ValueError as exc:
            self.add('MISSING', 'context.json', 'invalid JSON: %s' % exc)
            return
        try:
            pg = self.hook()
        except ImportError as exc:
            self.add('WARN', 'graph', 'did not build: %s' % exc)
            return
        old = dict(pg.LEGACY['top'], **REPLACED_KEYS)
        unknown = sorted(set(cfg) - CONTEXT_KEYS - set(old))
        if unknown:
            self.add('WARN', 'context.json', 'unknown keys: ' + ', '.join(unknown))
        deprecated = ['%s → %s' % (k, old[k]) for k in cfg if k in old]
        for name in ('secoes', 'sections'):
            if isinstance(cfg.get(name), dict):
                deprecated += ['%s.%s → sections.%s' % (name, k, new) for k, new in pg.LEGACY['sections'].items() if k in cfg[name]]
        if deprecated:
            self.add('WARN', 'context.json', 'deprecated keys: ' + ', '.join(sorted(deprecated)))
        cfg = pg.current_keys(cfg)
        self.declarations(cfg.get('declarations'))
        self.add('OK', 'context.json')
        defaults = dict(pg.DEFAULTS, glossary=pg.default_glossary(self.root))
        gives = {'glossary': 'terms', 'features': 'features', 'feature_index': 'index keywords', 'codegraph': 'file:line'}
        for key, what in gives.items():
            rel = cfg.get(key, defaults[key])
            if os.path.exists(self.p(rel)):
                self.add('OK', key, rel)
            else:
                level = 'WARN' if key == 'codegraph' else 'MISSING'
                self.add(level, key, '%s absent (without it the hook has no %s)' % (rel, what))
        self.graph(pg)

    def declarations(self, entries):
        """The hook skips a declaration whose regex does not compile: said here, where the owner reads it."""
        for i, entry in enumerate(entries if isinstance(entries, list) else []):
            if isinstance(entry, dict) and isinstance(entry.get('regex'), str):
                try:
                    re.compile(entry['regex'], re.M)
                except (re.error, OverflowError):
                    self.add('WARN', 'context.json', 'declarations[%d]: invalid regex' % i)

    def graph(self, pg):
        try:
            g = pg.build_graph(self.root, pg.load_cfg(self.root))
            self.add('OK' if g['index'] else 'WARN', 'graph', '%d keys, %d features, %d terms, %d symbols' % (
                len(g['index']), len(g['features']), len(g['glossary']), len(g['symbols'])))
        except Exception as exc:  # the diagnosis never aborts
            self.add('WARN', 'graph', 'did not build: %s' % exc)

    def settings(self):
        path = self.p('.claude', 'settings.json')
        text = read(path)
        if text is None:
            self.add('MISSING', 'settings.json', '.claude/settings.json without the plugin: whoever clones gets no offer')
            return
        try:
            cfg = json.loads(text)
        except ValueError as exc:
            self.add('MISSING', 'settings.json', 'invalid JSON: %s' % exc)
            return
        ok_mkt = MARKETPLACE in (cfg.get('extraKnownMarketplaces') or {})
        ok_plg = (cfg.get('enabledPlugins') or {}).get(PLUGIN_ID) is True
        if ok_mkt and ok_plg:
            self.add('OK', 'settings.json', 'plugin declared')
        else:
            self.add('MISSING', 'settings.json', 'missing: ' + ', '.join(n for n, ok in (('extraKnownMarketplaces.' + MARKETPLACE, ok_mkt), ('enabledPlugins.' + PLUGIN_ID, ok_plg)) if not ok))

    def plugin_record(self):
        """(kind, lastUpdated, marketplace version) of this machine's `wh-harness` record, or None (no record, a file
        unreadable or of another shape, a source that is not a relative path)."""
        base = os.environ.get('CLAUDE_CODE_PLUGIN_CACHE_DIR') or os.path.join(os.path.expanduser('~'), '.claude', 'plugins')
        known = load(os.path.join(base, 'known_marketplaces.json'))
        rec = known.get(MARKETPLACE) if isinstance(known, dict) else None
        if not isinstance(rec, dict) or not isinstance(rec.get('source'), dict) or not isinstance(rec.get('installLocation'), str):
            return None
        kind, where = rec['source'].get('source'), rec['installLocation']
        market = load(os.path.join(where, '.claude-plugin', 'marketplace.json'))
        plugins = market.get('plugins') if isinstance(market, dict) else None
        entry = next((p for p in plugins if isinstance(p, dict) and p.get('name') == 'wh'), None) if isinstance(plugins, list) else None
        src = entry.get('source') if entry else None
        if not isinstance(kind, str) or not isinstance(src, str) or os.path.isabs(src):
            return None
        theirs = version_of(os.path.join(where, src, '.claude-plugin', 'plugin.json'))
        stamp = rec.get('lastUpdated')
        return (kind, stamp if isinstance(stamp, str) else '', theirs) if theirs else None

    def plugin_version(self):
        """The plugin version in use against the marketplace copy this machine reads (no record = no line)."""
        mine, rec = version_of(os.path.join(self.plugin, '.claude-plugin', 'plugin.json')), self.plugin_record()
        if not mine or not rec:
            return
        kind, stamp, theirs = rec
        remote = kind in ('github', 'git')
        if mine[0] < theirs[0]:
            self.add('OUTDATED', 'plugin', '%s in use, the marketplace has %s: claude plugin update %s, then a new session' % (
                mine[1], theirs[1], PLUGIN_ID))
        elif remote and stamp:
            self.add('OK', 'plugin', '%s (marketplace copy of %s)' % (mine[1], stamp[:10]))
        else:
            self.add('OK', 'plugin', mine[1])
        try:
            day = datetime.date.fromisoformat(stamp[:10])
        except ValueError:
            day = None
        if remote and day and (datetime.date.today() - day).days > STALE_DAYS:
            self.add('WARN', 'plugin', 'marketplace copy last refreshed %s: claude plugin marketplace update %s' % (stamp[:10], MARKETPLACE))
        cfg = load(self.p('.claude', 'settings.json'))
        declared = cfg.get('extraKnownMarketplaces') if isinstance(cfg, dict) else None
        declared = declared.get(MARKETPLACE) if isinstance(declared, dict) else None
        declared = declared.get('source') if isinstance(declared, dict) else None
        declared = declared.get('source') if isinstance(declared, dict) else None
        if isinstance(declared, str) and declared != kind:
            self.add('WARN', 'marketplace', 'the project declares %s, this machine reads %s' % (declared, kind))

    def ignore_git(self):
        """What git says of each probe: {key: (state, source)}, state `repo` (a rule of a `.gitignore` of the repository),
        `outside` (the global ignore, `.git/info/exclude`: it holds in this clone only) or `no`. None when git cannot answer."""
        keys = list(PROBES)
        try:
            # --no-index: an ignored path that is still tracked answers as ignored
            proc = subprocess.run(['git', '-C', self.root, 'check-ignore', '--no-index', '-v', '-n', '-z', '--stdin'],
                                  input=''.join(PROBES[k] + '\0' for k in keys), capture_output=True, text=True)
        except (OSError, ValueError):
            return None
        fields = proc.stdout.split('\0')
        if proc.returncode not in (0, 1) or len(fields) < 4 * len(keys):
            return None
        table = {}
        for n, key in enumerate(keys):
            source, _, pattern = fields[4 * n:4 * n + 3]
            if not source or pattern.startswith('!'):
                table[key] = ('no', '')
            elif not os.path.isabs(source) and os.path.basename(source) == '.gitignore':
                table[key] = ('repo', source)
            else:
                table[key] = ('outside', source)
        return table

    def ignore_text(self):
        """The same table from the text of the root `.gitignore` (no git repository, or git absent)."""
        lines = {l.strip() for l in (read(self.p('.gitignore')) or '').splitlines()}
        ignored = {l.strip('/') for l in lines}
        rooted = {l[1:] if l.startswith('/') else l for l in lines}  # a leading `/` allowed
        exclude = {l.strip() for l in (read(self.p('.git', 'info', 'exclude')) or '').splitlines()}
        has = {'.codegraph': bool(lines & {'.codegraph/', '.codegraph'}), 'retro': 'retro' in ignored, 'pending': 'pending' in ignored,
               '.env': bool(rooted & {'.env', '.env*'}), '.env.*': bool(rooted & {'.env.*', '.env*'}),
               '.impl': '.impl/' in exclude or '.impl/' in lines}
        has.update((k, k in rooted) for k in KEY_FILES)
        return {k: ('repo' if has[k] else 'no', '') for k in PROBES}

    def gitignore(self):
        table = self.ignore_git() or self.ignore_text()

        def outside(*keys):
            sources = sorted({table[k][1] for k in keys if table[k][0] == 'outside'})
            return '; ' + OUTSIDE % ', '.join(sources) if sources else ''

        if table['.codegraph'][0] == 'repo':
            self.add('OK', '.gitignore', '.codegraph/')
        else:
            self.add('MISSING' if os.path.isdir(self.p('.codegraph')) else 'WARN', '.gitignore',
                     '.codegraph/ not in .gitignore' + outside('.codegraph'))
        for what, rel in (('retro', 'retro'), ('pending', 'pending')):
            if table[rel][0] != 'repo':
                self.add('MISSING', '.gitignore', '/%s/ not in .gitignore (%s folder, local to the clone: /wh:adopt plugin adds it)%s' % (
                    rel, what, outside(rel)))
                continue
            try:
                tracked = subprocess.run(['git', '-C', self.root, 'ls-files', '--', rel], capture_output=True, text=True).stdout.strip()
            except OSError:
                tracked = ''
            if tracked:
                self.add('MISSING', '.gitignore', '%s/ is ignored but still has tracked files: git rm -r --cached %s' % (rel, rel))
            else:
                self.add('OK', '.gitignore', '/%s/' % rel)
        if table['.env'][0] == table['.env.*'][0] == 'repo':
            self.add('OK', '.gitignore', '.env')
        else:
            self.add('MISSING', '.gitignore', '.env not in .gitignore (development secrets: add .env and .env.*, keep .env.example tracked)'
                     + outside('.env', '.env.*'))
        keys = [k for k in KEY_FILES if table[k][0] == 'no']
        if keys:
            self.add('WARN', '.gitignore', 'not ignored: ' + ', '.join(keys))
        for source in sorted({table[k][1] for k in KEY_FILES if table[k][0] == 'outside'}):
            self.add('WARN', '.gitignore', '%s %s' % (', '.join(k for k in KEY_FILES if table[k] == ('outside', source)), OUTSIDE % source))
        if table['.impl'][0] == 'no':
            self.add('WARN', 'exclude', '.impl/ not excluded yet (/wh:implementation does it once per clone)')

    def guardrail(self):
        """Any CI or pre-commit file counts; adopt writes none (the owner's)."""
        found = sorted(os.path.relpath(f, self.root) for ext in ('yml', 'yaml')
                       for f in glob.glob(self.p('.github', 'workflows', '*.' + ext)))
        found += [rel for rel in ('.gitlab-ci.yml', '.pre-commit-config.yaml', '.husky/', 'lefthook.yml')
                  if os.path.exists(self.p(rel.rstrip('/')))]
        if found:
            self.add('OK', 'guardrail', ', '.join(found))
        else:
            self.add('WARN', 'guardrail', "no CI workflow or pre-commit hook found (the owner's: a CI job that runs the suite "
                     "and the typecheck of the profile's Commands)")

    def secrets(self):
        """The history scanned by gitleaks; the detail names rule and file only, never the `Secret` or `Match` of the report."""
        if not os.path.exists(self.p('.git')):
            return
        exe = shutil.which('gitleaks')
        if not exe:
            self.add('WARN', 'secrets', 'gitleaks absent: the history was not scanned')
            return
        tmp = tempfile.mkdtemp(prefix='wh-gitleaks-')
        report = os.path.join(tmp, 'report.json')
        try:
            try:
                code = subprocess.run([exe, 'git', '--redact', '--no-banner', '--report-format', 'json', '--report-path', report, self.root],
                                      capture_output=True, text=True, timeout=60).returncode
            except subprocess.TimeoutExpired:
                return self.add('WARN', 'secrets', 'scan did not finish: timeout after 60 s')
            except OSError as exc:
                return self.add('WARN', 'secrets', 'scan did not finish: %s' % exc.strerror)
            if code not in (0, 1):
                return self.add('WARN', 'secrets', 'scan did not finish: gitleaks exit %d' % code)
            try:
                with open(report, encoding='utf-8') as fh:
                    found = json.load(fh)
            except OSError:
                return self.add('WARN', 'secrets', 'scan did not finish: no report')
            except ValueError:
                found = None
            if not isinstance(found, list):
                return self.add('WARN', 'secrets', 'scan did not finish: the report is not a list')
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        if not found:
            return self.add('OK', 'secrets', 'history scanned')
        pairs = ['%s %s' % (f.get('RuleID', '?'), f.get('File', '?')) if isinstance(f, dict) else '?' for f in found]
        more = '; … %d more' % (len(pairs) - 5) if len(pairs) > 5 else ''
        self.add('MISSING', 'secrets', "%d finding(s) in the history: %s%s (the owner's: rotate each one, then /wh:secrets-audit)" % (
            len(pairs), '; '.join(pairs[:5]), more))

    def codegraph(self):
        if os.path.isfile(self.p('.codegraph', 'codegraph.db')):
            self.add('OK', 'codegraph', '.codegraph/codegraph.db')
        elif shutil.which('codegraph'):
            self.add('WARN', 'codegraph', 'CLI present, index absent: `codegraph init -y .` is the owner\'s decision')
        else:
            self.add('WARN', 'codegraph', 'CLI absent: symbols come without file:line')

    def git(self):
        if not os.path.exists(self.p('.git')):  # a `git worktree` has a .git file, not a folder
            self.add('WARN', 'git', 'root is not a git repository (/wh:implementation worktrees need one)')

    def basenames(self):
        """File names of the repository (`git ls-files`, else a walk without `.git`) and of the plugin, built once."""
        if self._names is None:
            names = set()
            try:
                out = subprocess.run(['git', '-C', self.root, 'ls-files', '-z'], capture_output=True, text=True, check=True).stdout
                names.update(os.path.basename(f) for f in out.split('\0') if f)
            except (OSError, subprocess.CalledProcessError):
                for _, dirs, files in os.walk(self.root):
                    dirs[:] = [d for d in dirs if d != '.git']
                    names.update(files)
            for _, _, files in os.walk(self.plugin):
                names.update(files)
            self._names = names
        return self._names

    def extensions(self):
        """The extensions (`.py`) of those file names, built once; a dotfile (`.env`) has none."""
        if self._extensions is None:
            self._extensions = {os.path.splitext(name)[1] for name in self.basenames()} - {'', '.'}
        return self._extensions

    def links(self):
        """Every path cited in backticks by the map, the profiles and context.json exists (adopt § 6.3)."""
        files = [self.p(n) for n in ('CLAUDE.md', 'AGENTS.md')] + sorted(glob.glob(self.p(PROFILE_DIR, '*.md')))
        bad = []
        for path in files:
            text = read(path)
            if text is None:
                continue
            # a span with spaces (a command) is split: each word goes through the same filter as a single token,
            # without the punctuation glued to its ends (`"$(ls src/x)"` cites `src/x`)
            words = {word(w) for span in re.findall(r'`([^`\n]+)`', text) for w in span.split()}
            for tok in words:
                if not tok or re.search(r'[\'"^]', tok) or not balanced(tok):  # shell or regex text
                    continue
                ext = os.path.splitext(tok)[1] in self.extensions()
                if not re.search(r'[/\\]', tok) and not ext or re.search(r'[<>*$§{}|…]|^https?:|^[-./~]', tok):
                    continue
                # a slash word with no extension of a known file (`yes/no`, `3/4`, `owner/repo`) is a path only from a root entry
                if not ext and not os.path.exists(self.p(re.split(r'[/\\]', tok)[0])):
                    continue
                if tok.strip('/') in ('pending', 'retro'):  # local to the clone (gitignored): absent in a fresh one
                    continue
                bare = not re.search(r'[/\\]', tok)  # a bare file name may live anywhere in the repo or the plugin
                if not os.path.exists(self.p(tok.rstrip('/'))) and not (bare and tok in self.basenames()):
                    bad.append('%s → %s' % (os.path.relpath(path, self.root), tok))
        cfg_path = self.p(PROFILE_DIR, 'context.json')
        try:
            cfg = self.hook().current_keys(json.loads(read(cfg_path) or '{}'))
        except (ValueError, ImportError):
            cfg = {}
        for key in ('glossary', 'features', 'feature_index'):
            if key in cfg and not os.path.exists(self.p(cfg[key])):
                bad.append('context.json → %s' % cfg[key])
        if bad:
            self.add('WARN', 'links', 'cited paths absent: ' + '; '.join(sorted(bad)))
        elif any(os.path.isfile(f) for f in files):
            self.add('OK', 'links', 'every cited path exists')

    def agents(self):
        """Native agents the project overrides from the plugin templates (`<!-- wh-template: <name> <n> -->`)."""
        for tpl in sorted(glob.glob(os.path.join(self.plugin, 'skills', 'adopt', 'templates', 'agents', '*.md'))):
            name = os.path.basename(tpl)
            rel = os.path.join(AGENTS_DIR, name)
            want = TEMPLATE_MARK.search(read(tpl) or '')
            if not want:
                self.add('WARN', 'agents', 'template %s has no wh-template marker' % name)
                continue
            text = read(self.p(rel))
            if text is None:
                self.add('MISSING', 'agents', '%s (template %s %s; /wh:adopt agents copies it)' % (rel, want.group(1), want.group(2)))
                continue
            have = TEMPLATE_MARK.search(text)
            if not have:
                self.add('WARN', 'agents', "%s is the owner's (no wh-template marker): not overwritten" % rel)
            elif int(have.group(2)) < int(want.group(2)):
                self.add('OUTDATED', 'agents', '%s is at %s %s, template at %s (/wh:adopt agents recopies it)' % (
                    rel, have.group(1), have.group(2), want.group(2)))
            else:
                self.add('OK', 'agents', '%s (%s %s)' % (rel, have.group(1), have.group(2)))

    def run(self):
        self.git()
        self.repo_map()
        self.legacy()
        self.profiles()
        self.shadow()
        self.context()
        self.settings()
        self.plugin_version()  # `plugin()` in the plan: `self.plugin` is the plugin root
        self.gitignore()
        self.guardrail()
        self.secrets()
        self.codegraph()
        self.links()
        self.agents()
        self.accepted()
        return self.items

    def accepted(self):
        """`.claude/profile/check.json` `{"accepted": [...]}`: an entry `<item>` or `<item>: <start of the detail>` turns the
        `WARN` and `MISSING` lines it matches into `ACCEPTED` (the owner's decision); `OUTDATED` and `OK` stay."""
        try:
            text = read(self.p(PROFILE_DIR, 'check.json'))
        except ValueError:  # not UTF-8
            text = ''
        if text is None:
            return
        try:
            cfg = json.loads(text)
        except ValueError:
            cfg = None
        entries = cfg.get('accepted') if isinstance(cfg, dict) else None
        if not isinstance(entries, list):
            self.add('WARN', 'check.json', 'not an object with a list under "accepted": nothing accepted')
            return
        unmatched = []
        for entry in entries:
            # an ACCEPTED line still counts as matched: two entries may name the same line
            name, _, start = entry.partition(': ') if isinstance(entry, str) else (None, '', '')
            name = OLD_ITEMS.get(name, name)
            hits = [it for it in self.items if it['state'] in ('WARN', 'MISSING', 'ACCEPTED')
                    and it['item'] == name and it['detail'].startswith(start)]
            for it in hits:
                it['state'] = 'ACCEPTED'
            if not hits:
                unmatched.append(entry if isinstance(entry, str) else json.dumps(entry))
        for entry in unmatched:
            self.add('WARN', 'check.json', 'accepted entry matches no line: ' + entry)


def main(argv):
    rest = [a for a in argv[1:] if a != '--json']
    args = dict(zip(rest[0::2], rest[1::2]))
    root = os.path.abspath(args.get('--root', '.'))
    plugin = os.path.abspath(args.get('--plugin-root', DEFAULT_PLUGIN))
    items = Check(root, plugin).run()
    if '--json' in argv:
        json.dump(items, sys.stdout, ensure_ascii=False, indent=1)
    else:
        for it in items:
            print('%-8s  %-22s %s' % (it['state'], it['item'], it['detail']))
        count = lambda state: sum(1 for it in items if it['state'] == state)  # noqa: E731
        accepted = ', %d ACCEPTED' % count('ACCEPTED') if count('ACCEPTED') else ''
        print('%d MISSING, %d OUTDATED, %d WARN%s' % (count('MISSING'), count('OUTDATED'), count('WARN'), accepted))
    return 1 if any(it['state'] in ('MISSING', 'OUTDATED') for it in items) else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
