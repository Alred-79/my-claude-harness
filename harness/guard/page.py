#!/usr/bin/env python3
"""Turns Markdown into one page (docs/specs/chat-pages.md). No model call, no network.

A topic is new, built (a version exists, no link) or linked (its published address is saved). Building makes the next
version; --url moves a built or linked topic to linked. State: <state>/pages/<topic>/meta.json and index.html."""
import argparse, datetime, glob, html, json, os, re, sys

import invariants, reports, route

BIG = 8  # a table with more rows can be filtered and sorted
SELF = os.path.abspath(__file__)
HELP = f'''Makes one page from Markdown, keeps its versions, and you publish it privately and give back the link.

1. Source. A stored orchestrator report: --report <agent id>. Anything else: write the Markdown to a file in your
   scratch folder and use --file. Put the answer first; each "## " heading becomes a section.
2. Build:  python3 "{SELF}" "<topic>" --report <id> --out <folder inside your working folder>
   (or --file <some.md>). The topic names the page and is shared by every chat on this machine, so put the project in
   it. The same topic again makes the next version and needs --changed "what changed". Optional: --title.
   Before naming it, list the topics there are: ls "{os.path.join(route.STATE, "pages")}"
   For an update of one of them, use its name again.
   Versions and links are kept in {os.path.join(os.path.dirname(SELF), "state")} (or CLAUDE_GUARD_STATE). The
   publish tool may refuse a file there, so always pass --out.
3. Publish privately. The user's standing rule asks for this private page, so it needs no yes: it is not the "publish"
   step that waits for one. Never share it. No artifact tools: skip to step 5 and give the local file path.
   Content the user called sensitive stays a file: give the path.
   ToolSearch "select:mcp__claude-artifacts__guide,mcp__claude-artifacts__publish_files,mcp__claude-artifacts__get_artifact,mcp__claude-artifacts__read_artifact,mcp__claude-artifacts__list_files"
   Before your first publish, call guide and read its topic "pages".
   New page: publish_files(files=[{{as: "index.html", path: "<the File line>"}}], title="<the Title line>",
   icon="<one word, such as report>").
   A saved link: get_artifact on it (read_artifact or list_files too if the tools ask), then publish_files with the
   same arguments plus its slug and base_version, so the link stays the same.
   Already shared means get_artifact shows a read that is not "owner": do not pass shared_live, say so and stop.
   The tool refuses the path: python3 "{SELF}" "<topic>" --out <another folder inside your working folder>
   copies the page there without a new version. Publish that copy.
4. Save the link:  python3 "{SELF}" "<topic>" --url <url>
5. Your whole reply to your parent is the link (the file path with no artifact tools) and the topic name.'''


class Refused(Exception):
    pass


# ---- private text

WHOLE_KEY = re.compile(r'-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----.*?'
                       r'(?:-----END (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----|\Z)', re.S)
SECRETS = [WHOLE_KEY, *(pattern for _, pattern in invariants.SECRETS),
           re.compile(r'\bBearer\s+(?=[\w.~+/=-]*\d)[\w.~+/=-]{16,}'),
           re.compile(r'\beyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]{10,}'),
           re.compile(r'\b(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{16,}'),
           re.compile(r'\b(?:npm|hf)_[A-Za-z0-9]{30,}|\bglpat-[\w-]{20,}'),
           # in these the group `keep` stays and the rest of the match goes
           re.compile(r'(?P<keep>\b[a-z][\w+.-]{0,40}://[^\s/:@\'"`]*:)[^\s/\'"`?#]+(?=@)', re.I),
           re.compile(r'(?P<keep>\bAuthorization["\']?[ \t]*:[ \t]*["\']?(?:Basic|Token)[ \t]+)[\w+/=-]{8,}', re.I),
           # a secret sounding name, alone or inside a longer one ("author" is not one), a mark, then its value.
           # After ":" or "|" only a quoted value or one with a digit or symbol, so that "password: required" stays,
           # never a web address or file path, and after a plain "auth" only where its quote closes: "auth": "X".
           # A name ending in "_pass" is also a step or a count, so its bare value must look like a secret and not a
           # call or a ratio. "auth_key" and a quoted "auth" are not the plain "auth".
           re.compile(r'(?P<keep>(?:(?P<under>(?<=_)pass(?![a-z]))|(?<!\w )\bpass(?=["\']?[ \t]*:[ \t]*["\'])'
                      r'|password|passwd|pwd|passphrase|secret|token|credential|authori[sz]'
                      r'|auth(?:[ _-]?key|[_-]?(?:code|header|pass)|(?=["\'][ \t]*:))|(?P<auth>auth(?!or))'
                      r'|(?:api|access|private|encryption|account)[ _-]?key)[\w-]{0,40}[?*\\`"\'\]]{0,8}[ \t]*'
                      r'(?:(?::[ \t]*&?(?:\'\w+ )?[A-Za-z_][\w.]{0,40}(?:\[[\w.,| \[\]]{0,60}\])?'
                      r'(?:[ \t]*\|[ \t]*None)?[ \t]*)?(?:=>|:?=(?![=>]))[*_ \t]*(?:\\["\'])?'
                      r'|(?(auth)(?<=["\']))[:|](?![:=])[*_ \t]*(?:\\["\'])?'
                      r'(?!`?(?:https?://[^\s@`|]*|[\w./()\[\]-]*\.(?:tsx?|jsx?|py|md|json|sh|go|rs|ya?ml|toml))'
                      r'`?(?![^\s.,;:!?)|*]))'
                      r'(?=[brfu]{0,2}["\'`]|[^\s\'",;`]{0,80}?[^A-Za-z\s\'",;`.:!?)*|\\])))'
                      r'(?(under)(?=[brfu]{0,2}["\'`]|(?![\w.]*\()(?!\d+/\d+(?![^\s.,;)]))'
                      r'[^\s\'",;`]{0,80}?[^A-Za-z_.\s\'",;`:!?()\[\]*|\\]))'
                      # a number stays only where the token ends with it, or a next argument or a rate unit follows
                      r'(?!\$|<|\{|os\.|process\.env|None\b|null\b'
                      r'|[~<>+-]?\d[\d.,]*[%kKM]?(?=[.,;:!?)\]}|*`"\']*(?:\s|$)|[)\]}]+(?!\w)|,["\']'
                      r'|[,;][A-Za-z_][\w-]{0,40}=|/(?:s|sec|min|h|hr|hour|day|month|req|request)\b))'
                      r'(?:"(?!\s)(?:\\.|[^"\\\n])+(?:"|$)|\'(?!\s)[^\'\n]+\'|`(?!\s)[^`\n]+`'
                      r'|[^\s\'"`,;&\\]|\\(?!["\'])|&(?![\w.\[\]%-]*=))+', re.I | re.M),
           # the literal a program falls back to, beside a secret name
           re.compile(r'(?P<keep>(?:(?:secret|token|passw|pwd|_pass(?![a-z])|api_?key|credential)'
                      r'(?![\w-]{0,40}\.(?:type|kind)\b)[\w-]{0,40}[^\n]{0,80}?'  # "token.type" names a kind
                      # after "or" a backtick quotes a command in prose, not a literal
                      r'(?:\|\||\?\?|[\])][ \t]*\bor\b(?![ \t]*`)|(?:environ\.get|getenv)\([^,\n]{1,80},)'
                      r'|(?:environ\.get|getenv)\([ \t]*["\']\w{0,40}?(?:secret|token|passw|api_?key)\w{0,40}["\'][ \t]*,)'
                      r'[ \t]*["\'`])[^"\'`\n]+(?=["\'`])', re.I),
           # a flag, and the user:password of curl
           re.compile(r'(?P<keep>--(?:[\w-]{0,20}-)?(?:password|passwd|token|secret|api-?key)[ \t]+)(?!-|["\']?[$<])'
                      r'(?:"[^"\n]+"|\'[^\'\n]+\'|(?=[^\s"\'`]{0,80}?[\d!@#%^&*+=_-])[^\s"\'`]+)', re.I),
           re.compile(r'(?P<keep>\bcurl\b[^\n]{0,80}?[ \t](?:-u|--user)[ \t]+["\']?[^\s:"\']+:)(?!\$)[^\s"\'`]+'),
           re.compile(r'\bwhsec_[A-Za-z0-9+/=]{16,}|\bya29\.[\w-]{20,}'),
           re.compile(r'(?:https?://)?hooks\.slack\.com/services/[\w/-]+'),
           # an address, not the remote git@host:path, a package version or an image named icon@2x.png
           re.compile(r'(?<![\w.+-])(?<!ssh://)(?!git@[\w.-]+:[\w~./-])[\w.+-]+@(?=[\w-]*[A-Za-z])[\w-]+(?:\.[\w-]+)*'
                      r'\.(?!(?:png|jpe?g|gif|svg|webp)\b)[A-Za-z]{2,}')]


def scrub(text):
    for pattern in SECRETS:
        text = pattern.sub(lambda m: (m.groupdict().get('keep') or '') + '[removed]', text)
    return text


# ---- Markdown

INLINE = re.compile(
    r'(?P<tick>`+)(?P<code>.+?)(?P=tick)'
    r'|!?\[(?P<label>[^\]]*)\]\((?P<target><[^>]*>|(?:[^()\s]|\([^()]*\))+)(?:\s+"[^"]*")?\)'
    r'|(?P<url>https?://[^\s<>"`|]+)'
    r'|\*\*(?P<bold>.+?)\*\*'
    r'|(?<![\w*])\*(?P<em>[^*\s](?:[^*]*[^*\s])?)\*(?![\w*])'
    r'|(?<![\w/.@~-])(?P<path>(?:file|vscode|cursor)://[^\s<>"`]+'
    r'|(?:~|\.{1,2})/[\w.@+/-]+(?::\d+)*'
    r'|/[\w.@+-]+/[\w.@+/-]*(?::\d+)*'
    r'|(?:[\w.@+-]+/)+[\w.@+-]*\.[A-Za-z0-9]{1,6}(?::\d+)*)')
CODE_PATH = re.compile(r'(?:file|vscode|cursor)://\S.*|(?:~|\.{1,2})/.+|/[^/\s]+/.*'
                       r'|(?:[\w.@+-]+/)+(?:[\w.@+-]*\.[A-Za-z0-9]{1,6}(?::\d+)*)?')
FENCE = re.compile(r'\s*(```+|~~~+)')
HEADING = re.compile(r'(#{1,6})\s+(.*?)(?:\s+#+)?\s*$')
RULE = re.compile(r'\s*(?:-{3,}|\*{3,}|_{3,})\s*$')
BOLD_LINE = re.compile(r'\s{0,3}\*\*([^*]+?)\*\*:?\s*$')  # reports often head their parts this way
ITEM = re.compile(r'(\s*)([-*+]|\d{1,9}[.)])\s+(.*)$')
DIVIDER = re.compile(r'\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)*\|?\s*$')


def esc(text):
    return html.escape(text, quote=True)


def copyable(path):
    return (f'<span class="path"><code>{esc(path)}</code>'
            f'<button type="button" class="copy" data-copy="{esc(path)}">copy</button></span>')


def anchor(text):
    """The id of a heading, as GitHub words it, behind h- so it never takes a name the viewer keeps for itself."""
    return 'h-' + re.sub(r'\s', '-', re.sub(r'[^\w\s-]', '', plain(text).lower()).strip())


def plain(text):
    return re.sub(r'[*`]', '', re.sub(r'!?\[([^\]]*)\]\([^)]*\)', r'\1', text))


def trimmed(link):
    """A bare address or path without the punctuation that ends its sentence."""
    end = len(link)
    while end and (link[end - 1] in '.,;:!?\'' or link[end - 1] == ')' and link[:end].count('(') < link[:end].count(')')):
        end -= 1
    return link[:end], link[end:]


def inline(text):
    out, at = [], 0
    for m in INLINE.finditer(text):
        out.append(esc(text[at:m.start()]))
        at = m.end()
        if m['code'] is not None:
            code = m['code'].strip()
            out.append(copyable(code) if CODE_PATH.fullmatch(code) else f'<code>{esc(code)}</code>')
        elif m['target'] is not None:
            target, label = m['target'].strip('<>'), inline(m['label'])
            if re.match(r'https?://', target):
                out.append(f'<a href="{esc(target)}">{label or esc(target)}</a>')
            elif target.startswith('#'):
                out.append(f'<a href="#{esc(anchor(target[1:]))}">{label}</a>')
            else:
                named = m['label'] and m['label'] != target
                out.append(f'{label} ({copyable(target)})' if named else copyable(target))
        elif m['bold'] is not None:
            out.append(f'<strong>{inline(m["bold"])}</strong>')
        elif m['em'] is not None:
            out.append(f'<em>{inline(m["em"])}</em>')
        else:
            link, tail = trimmed(m['url'] or m['path'])
            out.append((f'<a href="{esc(link)}">{esc(link)}</a>' if m['url'] else copyable(link)) + esc(tail))
    out.append(esc(text[at:]))
    return ''.join(out)


def cells(line):
    line = re.sub(r'^\||(?<!\\)\|$', '', line.strip())
    return [c.strip().replace('\\|', '|') for c in re.split(r'(?<!\\)\|', line)]


def table(rows):
    head, body = cells(rows[0]), [cells(r) for r in rows[2:]]
    big = len(body) > BIG

    def th(cell):
        sort = f'<button type="button" class="sort" aria-label="Sort by {esc(plain(cell))}">&#8597;</button>'
        return f'<th>{inline(cell)}{sort if big else ""}</th>'

    got = '<table><thead><tr>' + ''.join(map(th, head)) + '</tr></thead><tbody>' + ''.join(
        '<tr>' + ''.join(f'<td>{inline(c)}</td>' for c in (row + [''] * len(head))[:len(head)]) + '</tr>'
        for row in body) + '</tbody></table>'
    search = '<input type="search" placeholder="Filter rows" aria-label="Filter rows">' if big else ''
    empty = '<p class="none" hidden>No row matches.</p>' if big else ''
    return f'<div class="table">{search}<div class="scroll">{got}</div>{empty}</div>'


def starts_table(lines, i):
    return '|' in lines[i] and i + 1 < len(lines) and '|' in lines[i + 1] and DIVIDER.match(lines[i + 1])


def starts_block(lines, i):
    line = lines[i]
    return bool(FENCE.match(line) or HEADING.match(line) or BOLD_LINE.match(line) or RULE.match(line)
                or ITEM.match(line) or line.lstrip().startswith('>') or starts_table(lines, i))


def indent(line):
    return len(line) - len(line.lstrip())


def blocks(lines):
    """[(heading level or 0, HTML, heading source)] of these lines."""
    found, i = [], 0
    while i < len(lines):
        line = lines[i]
        fence, heading, item = FENCE.match(line), HEADING.match(line), ITEM.match(line)
        bold = BOLD_LINE.match(line)
        if not line.strip():
            i += 1
        elif fence:
            end = i + 1
            while end < len(lines) and not lines[end].strip().startswith(fence[1]):
                end += 1
            code = '\n'.join(part[indent(line):] for part in lines[i + 1:end])
            found.append((0, f'<div class="scroll"><pre><code>{esc(code)}</code></pre></div>', ''))
            i = end + 1
        elif heading:
            found.append((len(heading[1]), inline(heading[2]), heading[2]))
            i += 1
        elif bold:  # the lowest level: a section of its own only where no # heading is
            name = bold[1].rstrip(':')
            found.append((6, inline(name), name))
            i += 1
        elif RULE.match(line):
            found.append((0, '<hr>', ''))
            i += 1
        elif starts_table(lines, i):
            end = i + 2
            while end < len(lines) and '|' in lines[end]:
                end += 1
            found.append((0, table(lines[i:end]), ''))
            i = end
        elif line.lstrip().startswith('>'):
            end = i
            while end < len(lines) and lines[end].lstrip().startswith('>'):
                end += 1
            quoted = [re.sub(r'^\s*> ?', '', part) for part in lines[i:end]]
            found.append((0, f'<blockquote>{joined(blocks(quoted))}</blockquote>', ''))
            i = end
        elif item:
            i, text = listed(lines, i)
            found.append((0, text, ''))
        else:
            end = i + 1
            while end < len(lines) and lines[end].strip() and not starts_block(lines, end):
                end += 1
            found.append((0, f'<p>{inline(chr(10).join(part.strip() for part in lines[i:end]))}</p>', ''))
            i = end
    return found


def listed(lines, i):
    """(the line after the list, its HTML). Each item is Markdown again, so nesting and fences work."""
    first = ITEM.match(lines[i])
    depth, ordered = len(first[1]), first[2][0].isdigit()
    items = []
    while i < len(lines):
        m = ITEM.match(lines[i])
        if m and len(m[1]) <= depth + 1 and len(m[1]) >= depth and m[2][0].isdigit() == ordered:
            items.append([m[3]])
        elif lines[i].strip() and indent(lines[i]) > depth:
            items[-1].append(lines[i][min(indent(lines[i]), len(first[0]) - len(first[3])):])
        elif not lines[i].strip() and i + 1 < len(lines) and (
                indent(lines[i + 1]) > depth or ITEM.match(lines[i + 1])):
            items[-1].append('')
        elif lines[i].strip() and not starts_block(lines, i) and lines[i - 1].strip():
            items[-1].append(lines[i])  # a wrapped line
        else:
            break
        i += 1
    tag = 'ol' if ordered else 'ul'
    start = f' start="{int(first[2][:-1])}"' if ordered and int(first[2][:-1]) != 1 else ''
    inner = (re.sub(r'^<p>(.*?)</p>', r'\1', joined(blocks(part)), flags=re.S) for part in items)
    return i, f'<{tag}{start}>' + ''.join(f'<li>{text}</li>' for text in inner) + f'</{tag}>'


def joined(found):
    return ''.join(f'<h{min(level + 1, 6)}>{text}</h{min(level + 1, 6)}>' if level else text
                   for level, text, _ in found)


def sections(found):
    """(the page's content, its section names): what comes before the first section is the answer and stays open to
    view; each section of the highest heading level can be closed."""
    top = min((level for level, _, _ in found if level), default=0)
    used, names, answer, out = {}, [], [], []
    for level, text, source in found:
        if level:
            ident = anchor(source)
            used[ident] = used.get(ident, 0) + 1
            if used[ident] > 1:
                ident += f'-{used[ident]}'
        if level and level == top:
            if out:
                out.append('</div></details>')
            names.append((ident, plain(source)))
            out.append(f'<details open id="{esc(ident)}"><summary><h2>{text}</h2></summary><div>')
        else:
            part = f'<h{min(level + 1, 6)} id="{esc(ident)}">{text}</h{min(level + 1, 6)}>' if level else text
            (out if out else answer).append(part)
    if out:
        out.append('</div></details>')
    toc = ''.join(f'<li><a href="#{esc(ident)}">{esc(name)}</a></li>' for ident, name in names)
    toc = f'<nav aria-label="Sections"><ol>{toc}</ol></nav>' if len(names) > 1 else ''
    return f'<div class="answer">{"".join(answer)}</div>{toc}{"".join(out)}', [name for _, name in names]


# ---- the page and its state

def bare(text):
    """The words of this HTML, without markup, local paths or a HANDOFF line."""
    text = re.sub(r'<span class="path">.*?</span>|<[^>]+>', '', text, flags=re.S)
    kept = (line for line in html.unescape(text).splitlines() if not re.match(r'\W*(?:HANDOFF|Handoff)\b', line))
    return re.sub(r' (?=[.,;:!?](?:\s|$))', '', ' '.join(' '.join(kept).replace('()', '').split()))


def summary(found, title, names):
    """The page's search description: the first two sentences of the first paragraph of 5 words or more, else the
    title and section names."""
    paragraphs = (bare(text) for level, text, _ in found if not level and text.startswith('<p>'))
    words = next((words for words in paragraphs if len(words.split()) >= 5), '')
    return ' '.join(re.split(r'(?<=[.!?])\s', words)[:2]) or bare(inline(f'{title}. {", ".join(names)}'))


def render(text, title, topic, versions):
    """(the page, the title the viewer's tab shows)"""
    lines = text.expandtabs(4).splitlines()
    first = next((i for i, line in enumerate(lines) if line.strip()), 0)
    heading = HEADING.match(lines[first])
    if heading and len(heading[1]) == 1:
        title = title or plain(heading[2])
        del lines[first]
    title = title or topic
    found = blocks(lines)
    content, names = sections(found)
    short = title.split()[:4]
    tab = ' '.join(short if len(short) > 1 else [*short, 'page'])
    about = summary(found, title, names)
    history = ''.join(f'<li><b>v{n}</b> <time>{esc(v["at"])}</time> <span>{inline(v["note"])}</span></li>'
                      for n, v in reversed(list(enumerate(versions, 1))))
    fields = {'TITLE': esc(tab), 'ABOUT': esc(about[:300]),
              'HEADING': esc(title), 'CONTENT': content, 'VERSION': str(len(versions)),
              'MADE': esc(versions[0]['at']), 'UPDATED': esc(versions[-1]['at']),
              'NOTE': inline(versions[-1]['note']), 'HISTORY': history}
    with open(os.path.join(os.path.dirname(SELF), 'page.html'), encoding='utf-8') as f:
        return re.sub(r'\{\{(\w+)\}\}', lambda m: fields[m[1]], f.read()), tab


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + '.tmp', 'w', encoding='utf-8', errors='replace') as f:
        f.write(text)
    os.replace(path + '.tmp', path)
    return path


def source(got):
    path = got.file
    if got.report:
        name = f'*--{reports.safe(got.report)}.md'
        found = glob.glob(os.path.join(glob.escape(reports.folder()), name))
        if not found:
            raise Refused(f'No stored report for agent {got.report}. Only orchestrator reports are stored: use --file.')
        path = max(found, key=os.path.getmtime)
    try:
        with open(path, encoding='utf-8', errors='replace') as f:
            text = f.read()
    except OSError as e:
        raise Refused(f'Cannot read {path}: {e.strerror}')
    if not text.strip():
        raise Refused(f'{path} is empty.')
    return text


def run(got):
    """What to print."""
    slug = re.sub(r'[^a-z0-9]+', '-', scrub(got.topic).lower()).strip('-')[:80]
    if not slug:
        raise Refused('The topic needs a letter or a digit.')
    home = os.path.join(route.STATE, 'pages', slug)
    record = os.path.join(home, 'meta.json')
    try:
        with open(record, encoding='utf-8') as f:
            meta = json.load(f)
    except FileNotFoundError:
        meta = {'title': '', 'url': '', 'versions': []}

    if got.url:
        if not meta['versions']:
            raise Refused(f'No page for "{got.topic}" yet: build it before saving its link.')
        if not got.url.startswith('https://'):
            raise Refused('The link must start with https://.')
        write(record, json.dumps({**meta, 'url': got.url}))
        return f'Saved the link of "{got.topic}". Reply with {got.url} and the topic "{got.topic}".'

    if not (got.file or got.report):
        if not (got.out and meta['versions']):
            raise Refused('Give --file, --report or --url. --out alone copies a page already built.')
        with open(os.path.join(home, 'index.html'), encoding='utf-8') as f:
            return f'File: {write(os.path.join(os.path.abspath(got.out), slug + ".html"), f.read())}'

    text = scrub(source(got))
    if meta['versions'] and not got.changed:
        raise Refused(f'"{got.topic}" has version {len(meta["versions"])}: say --changed "what changed".')
    now = datetime.datetime.now().astimezone().strftime('%Y-%m-%d %H:%M %Z (UTC%z)')
    meta['versions'].append({'at': now, 'note': scrub(got.changed or 'First version')})
    meta['title'] = scrub(got.title or meta['title'])
    page, tab = render(text, meta['title'], scrub(got.topic), meta['versions'])
    path = write(os.path.join(home, 'index.html'), page)
    if got.out:
        path = write(os.path.join(os.path.abspath(got.out), slug + '.html'), page)
    write(record, json.dumps(meta))
    link = (f'Saved link: {meta["url"]}\nPublish to that same page: get_artifact on it, then publish_files with its slug '
            'and base_version.' if meta['url'] else
            f'Publish it privately, then save the link: python3 "{SELF}" "{got.topic}" --url <url>')
    return (f'Version {len(meta["versions"])} of "{got.topic}"\nFile: {path}\nTitle: {tab}\n{link}\n'
            f'No artifact tools: reply with the file path. Steps: python3 "{SELF}" --help')


def main(argv=None):
    parser = argparse.ArgumentParser(description=HELP, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('topic', help='names the page; the same topic makes its next version')
    what = parser.add_mutually_exclusive_group()
    what.add_argument('--file', help='a Markdown file')
    what.add_argument('--report', metavar='AGENT_ID', help='a stored orchestrator report')
    what.add_argument('--url', help='save the published link of this topic')
    parser.add_argument('--changed', help='what changed, needed from version 2')
    parser.add_argument('--title', help="the page's title; else the file's first # line, else the topic")
    parser.add_argument('--out', help='also write <topic>.html into this folder')
    got = parser.parse_args(argv)
    try:
        print(run(got))
    except Refused as e:
        print(e, file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
