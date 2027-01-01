#!/usr/bin/env python3
"""Offline tests for page.py (docs/specs/chat-pages.md): python3 <this folder>/test_page.py"""
import contextlib, glob, io, json, os, tempfile, time, unittest

from testkit import TMP, own_state, pre, route

import invariants, page

HERE = os.path.dirname(os.path.abspath(__file__))
RULES = os.path.join(os.path.dirname(HERE), 'rules')
AGENTS = os.path.join(os.path.dirname(os.path.dirname(HERE)), 'agents')
URL = 'https://example.invalid/artifact/abc123'


def read(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


class Case(unittest.TestCase):
    def setUp(self):
        self.state = own_state(self)
        self.work = tempfile.mkdtemp(dir=TMP)

    def run_page(self, *argv):
        """(exit code, stdout and stderr) of one run, as the command line gives them."""
        said = io.StringIO()
        with contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
            try:
                code = page.main(list(argv))
            except SystemExit as e:
                code = e.code
        return code, said.getvalue()

    def source(self, text, name='in.md'):
        path = os.path.join(self.work, name)
        with open(path, 'w', encoding='utf-8') as f:
            f.write(text)
        return path

    def make(self, text, *more, topic='demo'):
        """The page's HTML after a run that must work."""
        code, said = self.run_page(topic, '--file', self.source(text), '--out', self.work, *more)
        self.assertEqual(code, 0, said)
        return read(os.path.join(self.work, topic + '.html'))

    def body(self, text):
        """Only the converted content, without the template's own style and script."""
        return self.make(text).split('<main>')[1].split('</main>')[0]


class Script(Case):
    def test_r3_markdown_becomes_one_page_from_the_template(self):
        got = self.make('# Audit of the thing\n\nAll **good** and *fine*.\n\n- one\n  - two\n\n```\nx = 1\n```\n\n> said\n')
        self.assertTrue(got.startswith('<!DOCTYPE html>'))
        self.assertRegex(got, r'<title>Audit of the thing</title>\s*<meta name="claude:search" content="[^"]{1,599}">')
        for part in ('<strong>good</strong>', '<em>fine</em>', '<li>one<ul>', '<li>two</li>', '<pre><code>x = 1',
                     '<blockquote>'):
            self.assertIn(part, got)
        self.assertNotIn('{{', got)
        self.assertNotRegex(got, r'(?:src|href)="(?:https?:)?//')   # nothing is loaded from outside
        self.assertTrue(os.path.exists(os.path.join(self.state, 'pages', 'demo', 'index.html')))

    def test_r3_a_stored_report_is_found_by_its_agent_id(self):
        os.makedirs(os.path.join(self.state, 'reports'))
        with open(os.path.join(self.state, 'reports', 'sess-1--a1b2.md'), 'w') as f:
            f.write('The stored report.\n')
        code, said = self.run_page('rep', '--report', 'a1b2', '--out', self.work)
        self.assertEqual(code, 0, said)
        self.assertIn('The stored report.', read(os.path.join(self.work, 'rep.html')))

    def test_r3_html_in_the_content_is_escaped(self):
        got = self.body('# <script>a</script>\n\n<img src=x onerror=y> and `<b>`\n\n| <i> |\n|---|\n| "q" |\n\n'
                        '[x](https://a.example/"onmouseover="z)\n')
        for bad in ('<script', '<img', '<b>', '<i>', '"onmouseover='):
            self.assertNotIn(bad, got)
        self.assertIn('&lt;img src=x onerror=y&gt;', got)

    def test_r3_text_that_looks_like_a_template_field_stays_as_written(self):
        self.assertIn('{{TITLE}} {{HARNESS}}', self.body('{{TITLE}} {{HARNESS}}\n'))

    def test_r3_a_failed_run_makes_no_version(self):
        self.make('first\n')
        for argv in (['demo', '--file', os.path.join(self.work, 'none.md'), '--changed', 'x'],
                     ['demo', '--file', self.source('  \n', 'empty.md'), '--changed', 'x'],
                     ['demo', '--report', 'nothing', '--changed', 'x'],
                     ['!!!', '--file', self.source('a\n')],
                     ['demo'], ['demo', '--file', 'a', '--report', 'b']):
            code, said = self.run_page(*argv)
            self.assertNotEqual(code, 0, (argv, said))
        self.assertEqual(len(self.meta()['versions']), 1)

    def meta(self, topic='demo'):
        return json.loads(read(os.path.join(self.state, 'pages', topic, 'meta.json')))


class Versions(Case):
    def test_r4_a_second_run_is_version_2_with_both_notes_newest_first(self):
        first = self.make('one\n')
        self.assertIn('Version 1', first)
        got = self.make('two\n', '--changed', 'added the second part')
        self.assertIn('Version 2', got)
        self.assertLess(got.index('added the second part'), got.index('First version'))
        self.assertRegex(got, r'Made \d{4}-\d\d-\d\d \d\d:\d\d \S+ \(UTC[+-]\d{4}\)')
        self.assertRegex(got, r'Updated \d{4}-\d\d-\d\d \d\d:\d\d \S+ \(UTC[+-]\d{4}\)')

    def test_r4_a_later_version_needs_a_change_note(self):
        self.make('one\n')
        code, said = self.run_page('demo', '--file', self.source('two\n'))
        self.assertNotEqual(code, 0)
        self.assertIn('--changed', said)

    def test_r4_the_link_is_remembered_for_the_next_run(self):
        self.make('one\n')
        code, said = self.run_page('demo', '--url', URL)
        self.assertEqual(code, 0, said)
        code, said = self.run_page('demo', '--file', self.source('two\n'), '--changed', 'more')
        self.assertEqual(code, 0, said)
        self.assertIn(URL, said)
        self.assertIn('base_version', said)

    def test_r4_out_alone_copies_the_page_without_a_new_version(self):
        self.assertNotEqual(self.run_page('demo', '--out', self.work)[0], 0)
        first = self.make('one\n')
        other = tempfile.mkdtemp(dir=TMP)
        code, said = self.run_page('demo', '--out', other)
        self.assertEqual(code, 0, said)
        self.assertEqual(read(os.path.join(other, 'demo.html')), first)
        self.assertIn('Version 1', first)
        self.assertEqual(len(json.loads(read(os.path.join(self.state, 'pages', 'demo', 'meta.json')))['versions']), 1)

    def test_r4_a_link_needs_a_page_and_https(self):
        self.assertNotEqual(self.run_page('demo', '--url', URL)[0], 0)
        self.make('one\n')
        self.assertNotEqual(self.run_page('demo', '--url', 'file:///tmp/x.html')[0], 0)
        self.assertNotEqual(self.run_page('demo', '--url', URL, '--file', self.source('a\n'))[0], 0)


class Layout(Case):
    def test_r5_the_answer_comes_first_then_open_sections(self):
        got = self.body('# Title\n\nThe answer.\n\n## First part\n\ntext\n\n### Inner\n\n## Settings\n\nmore\n')
        self.assertLess(got.index('The answer.'), got.index('<details'))
        self.assertEqual(got.count('<details open'), 2)
        self.assertIn('id="h-settings"', got)   # never an id the viewer keeps for itself
        self.assertIn('<a href="#h-first-part">First part</a>', got)

    def test_r5_only_a_table_over_8_rows_can_be_filtered_and_sorted(self):
        table = lambda rows: '| a | b |\n|---|--:|\n' + ''.join(f'| r{n} | {n} |\n' for n in range(rows))
        self.assertNotIn('type="search"', self.body(table(8)))
        os.remove(os.path.join(self.state, 'pages', 'demo', 'meta.json'))
        got = self.body(table(9))
        self.assertIn('type="search"', got)
        self.assertEqual(got.count('class="sort"'), 2)

    def test_r5_light_dark_and_phone(self):
        got = self.make('x\n')
        for part in ('name="viewport"', '@media (prefers-color-scheme: dark)', ':root:not([data-theme="light"])',
                     ':root[data-theme="dark"]', 'color-scheme', 'overflow-x: auto'):
            self.assertIn(part, got)


class Links(Case):
    def test_r6_web_and_section_links_are_links(self):
        got = self.body('[site](https://a.example/p?q=1&r=2) then https://b.example/x. [jump](#my-part)\n\n## My part\n')
        self.assertIn('<a href="https://a.example/p?q=1&amp;r=2">site</a>', got)
        self.assertIn('<a href="https://b.example/x">https://b.example/x</a>.', got)
        self.assertIn('<a href="#h-my-part">jump</a>', got)

    def test_r6_a_local_path_is_text_with_a_copy_button(self):
        paths = ['/srv/app/x.py:12', '~/notes/a.md', 'harness/guard/page.py', 'file:///srv/app/y.txt',
                 'vscode://file/srv/app/z.py', '../docs/spec.md']
        got = self.body('see ' + ' and '.join(paths) + '\n\n`/srv/my dir/q.csv` [the log](logs/run.log) '
                        '[mail](mailto:someone) [js](javascript:alert(1))\n')
        for path in [*paths, '/srv/my dir/q.csv', 'logs/run.log']:
            self.assertIn(f'data-copy="{path}"', got)
        self.assertNotIn('<a ', got)

    def test_r6_ordinary_slashes_get_no_button(self):
        got = self.body('and/or, 4/5, /save, `origin/main`, read / write\n')
        self.assertNotIn('data-copy', got)


class Private(Case):
    def test_r7_emails_and_secrets_are_removed_everywhere(self):
        mail = 'a.person' + '@' + 'example.com'
        secrets = ['gh' + 'p_' + 'a1' * 18, 'sk-' + 'ant-' + 'api03-' + 'x' * 30, 'AKIA' + 'Q' * 16,
                   'eyJ' + 'a' * 20 + '.' + 'b' * 20 + '.' + 'c' * 20, 'sk_' + 'live_' + 'd4' * 12]
        bearer = 'abc123' * 6
        key = '-----BEGIN ' + 'RSA PRIVATE' + ' KEY-----\nMIIEsecretbody\n-----END RSA PRIVATE KEY-----'
        got = self.make(f'# For {mail}\n\n{" ".join(secrets)}\n\nAuthorization: Bearer {bearer}\n\n{key}\n\n'
                        f'`{secrets[0]}` [m](mailto:{mail})\n', '--title', f'T {mail}')
        self.make('two\n', '--changed', f'told {mail} {secrets[2]}')
        got += read(os.path.join(self.work, 'demo.html'))
        got += read(os.path.join(self.state, 'pages', 'demo', 'meta.json'))
        for gone in [mail, bearer, 'MIIEsecretbody', *secrets]:
            self.assertNotIn(gone, got)
        self.assertIn('[removed]', got)

    def test_r7_ordinary_text_is_left_alone(self):
        kept = ['3f9c2a1b7d8e4f60912c3a4b5c6d7e8f90123456', 'git@github.com:org/repo.git', '@types/node',
                'icon@2x.png', 'actions/checkout@v4.1.1', 'the Bearer token scheme', 'risk-assessment-of-the-whole-pipeline-x']
        got = self.body('\n\n'.join(kept) + '\n')
        self.assertNotIn('[removed]', got)


    def test_r7_credentials_in_urls_assignments_and_headers_are_removed(self):
        word = 'Zq9' + 'kTm4' * 3
        cases = ['postgres://admin:' + word + '@db.internal:5432/app', 'password' + ' = ' + word,
                 'DB_PASSWORD' + '="' + word + '"', '"password' + '": "' + word + '"', 'password' + ': ' + word,
                 'aws_secret_access' + '_key=' + word, 'Authorization' + ': Basic ' + word, 'whsec' + '_' + word * 2,
                 'https://hooks.slack' + '.com/services/T0/B0/' + word, 'ya' + '29.' + word * 2,
                 'https://a.example/x?access' + '_token=' + word + '&page=2']
        for case in cases:
            self.assertNotIn(word, page.scrub(case), case)
        mail = 'git' + '@' + 'corp.com'
        for case in (mail, f'write to {mail}: today'):
            self.assertNotIn(mail, page.scrub(case), case)

    def test_r7_talk_about_passwords_and_remotes_are_left_alone(self):
        for kept in ('password: required', 'Password: must be set.', 'if password == given:',
                     'password = os.environ["PW"]', 'git@github.com:org/repo.git', 'ssh://git@github.com/org/repo.git',
                     'Basic auth is off', 'http://localhost:8080/x', 'commit ' + '3f9c2a1b' * 5):
            self.assertEqual(page.scrub(kept), kept)

    def test_r7_passwords_written_in_more_ways_are_removed(self):
        word = 'Zq9' + 'kTm4' * 3
        pw = 'pass' + 'word'
        forms = [pw + ': `X`', pw + '=`X`', pw + ' = `X`', pw + ' := "X"', pw + ':="X"', pw + ' = b"X"',
                 pw + ": rb'X'", "'" + pw + "' => 'X'", '"' + pw + '" => "X"', pw + ': str = "X"',
                 pw + ': Optional[str] = "X"', pw + ': str | None = b"X"', pw + ': string = `X`', pw + '=ab1&X',
                 'DB_PASSWD: `X`', 'aws_secret_access' + '_key := "X"', 'https://a.example/?' + pw + '=ab1&X']
        for form in forms:
            case = form.replace('X', word)
            self.assertNotIn(word, page.scrub(case), case)

    def test_r7_code_and_talk_near_passwords_come_out_as_before(self):
        pw = 'pass' + 'word'
        for kept in (f'the {pw}: it was reset', f'{pw}: str = None',
                     f'press `{pw}=` then `enter`', f'the `{pw}:` field'):
            self.assertEqual(page.scrub(kept), kept)
        for text, out in ((f'login(user, {pw}={pw})', f'login(user, {pw}=[removed]'),
                          (f'{pw} => check({pw})', f'{pw} => [removed]'),
                          (f'{pw}: Optional[str]', f'{pw}: [removed]'),
                          (f'reset your {pw} = easy', f'reset your {pw} = [removed]'),
                          (f'?{pw}=ab1&page=2', f'?{pw}=[removed]&page=2')):
            self.assertEqual(page.scrub(text), out)

    def test_r7_any_secret_name_before_a_mark_loses_its_value(self):
        word = 'Zq9' + 'kTm4' * 3
        pw = 'Pass' + 'word'
        forms = [f'**{pw}:** `X`', f'**{pw}**: `X`', f'**{pw}:** X', f'`{pw.lower()}`: X', f'`{pw.lower()}` = X',
                 f'DB_{pw.upper()}: &str = "X"', f"DB_{pw.upper()}: &'static str = \"X\"",
                 f'{pw.lower()}: SecretStr = SecretStr("X")', f'{pw.lower()}?: string = "X"',
                 f'{pw.lower()}: "my X phrase"', f'{pw.lower()} = "two words X"', f'{pw.lower()} = "unclosed X',
                 f'| {pw} | X |', f'| **{pw}** | `X` |', f'env["DB_{pw.upper()}"] = X', f'\\"{pw.lower()}\\": \\"X\\"',
                 'Authorization' + ': token X', f'db{pw}=X']
        names = ['pwd', 'pass' + 'phrase', 'sec' + 'ret', 'tok' + 'en', 'api' + '_key', 'API' + ' key', 'api' + 'Key',
                 'access' + '-key', 'private' + ' key', 'client' + '_secret', 'creden' + 'tials',
                 'OAUTH' + '_TOKEN', 'SEC' + 'RET_KEY', 'auth' + 'orization']
        forms += [name + mark + 'X' for name in names for mark in (' = ', ': ', ' => ', '": "', ' | ')]
        forms += ['auth = X', 'auth => X', '"auth": "X"', 'authToken: X']
        for form in forms:
            case = form.replace('X', word)
            self.assertNotIn(word, page.scrub(case), case)

    def test_r7_values_the_review_found_are_removed(self):
        pw, key = 'PASS' + 'WORD', 'SEC' + 'RET'
        for word in ('2024!' + 'Fakepass', '123456789:' + 'AAFfakefake', '9.' + 'Fakepass', '7*' + 'fakefake',
                     '!9-fake-' + 'dev-key', 'correct-horse-' + 'fake-staple'):
            for form in (f'DB_{pw}=X', f'{pw.lower()}: X', f'TELEGRAM_BOT_TOKEN=X', f'{key}_KEY=X', 'DB_PASS=X',
                         'SMTP_PASS: X', "auth: { user: 'bot', pass: 'X' }", '"pass": "X"',
                         f'const a = process.env.JWT_{key} || "X";', f"{key}: process.env.A ?? 'X'",
                         'DB_PASS || "X"', f'{key}_KEY = os.environ.get("{key}_KEY", "X")',
                         f'k = os.getenv("JWT_{key}", "X")', f'{key} = os.environ.get("A") or "X"',
                         'tool --token X', 'tool --db-password "X"', "tool --api-key='X'", 'ENCRYPTION_KEY=X',
                         'Name=a;AccountKey=X;', 'curl -s -u bot:X https://a.example', "curl --user 'bot:X'",
                         f'Auth: https://a.example/?token=X', f'{pw.lower()}: https://bot:X@a.example/'):
                case = form.replace('X', word)
                self.assertNotIn(word, page.scrub(case), case)

    def test_r7_ordinary_lines_with_secret_names_are_unchanged(self):
        pw, key = 'pass' + 'word', 'tok' + 'en'
        for kept in (f'the {key} limit is 200', f'{key}s: 1,200', f'{pw} reset works', f'max_{key}s=4096',
                     f'{key.title()} usage: 45k', f'**{key.title()}s:** 12.', f'| {key}s | 1,200 |',
                     f'| {pw} | required |', f'| {key} | secret |', f'{pw}: **required**', f'Auth: see the guide.',
                     'author: J.Smith-2', 'Authors = 3 people', f'if {key} == other:', f'{key}::Kind',
                     'src/auth.py:12', f'{key} = <your-{key}>', f'{key} = $TOKEN', f'{key} = os.environ["API_TOKEN"]',
                     'fix(auth): sign-in works', f'the {pw}, not the {key}: it expired',
                     f'{{"max_{key}s": 4096}}', f'{{"max_{key}s":4096,"stream":true}}', f'[max_{key}s=4096]',
                     f'{key.title()}s: ~4,000', f'run with "--max-{key}s=4096" set', '- Auth: cookie-based sessions',
                     '- **Auth**: `middleware.ts` checks', '| Auth | `app/api/auth/route.ts` |',
                     '| Fix auth | https://github.com/o/r/pull/12 |', '**Authentication:** OAuth2 with PKCE',
                     f'| Rotate {key} | https://github.com/o/r/pull/12 |', f'| {key} | `lib/{key}.ts` |',
                     'tests pass: 40/40', f'the --{key} flag', f'tool --{key} $TOKEN', 'curl -u bot:$PASS x',
                     f'the {key} "a" or "b"'):
            self.assertEqual(page.scrub(kept), kept)

    def test_r7_longer_auth_names_and_a_spaced_colon_lose_their_value(self):
        word = 'Zz9' + 'fake0value1q'
        for form in ('X-Auth-Key: V', 'auth_key: V', 'authKey: V', 'auth_code: V', 'auth_header: V', 'authPass: V',
                     '| auth_key | V |', '"auth" : "V"', "'auth'  : 'V'"):
            case = form.replace('V', word)
            self.assertNotIn(word, page.scrub(case), case)

    def test_r7_a_call_does_not_hide_the_secret_inside_it(self):
        word, key = 'Zz9' + 'fake0value1q', 'sec' + 'ret'
        self.assertNotIn(word, page.scrub(f'all_pass = check({key} = "{word}")'))

    def test_r7_names_ending_in_pass_keep_code_and_counts(self):
        for kept in ('forward_pass = model(batch)', 'two_pass = True', 'TESTS_PASS=40/40', 'first_pass = self.model'):
            self.assertEqual(page.scrub(kept), kept)

    def test_r7_numbers_before_the_next_argument_or_a_unit_stay(self):
        key = 'tok' + 'en'
        for kept in (f'run(max_{key}s=4096,stream=True)', f'max_{key}s=100;temperature=1', f'{key}s:1,200/min'):
            self.assertEqual(page.scrub(kept), kept)

    def test_r7_a_command_a_type_name_and_a_quoted_note_stay(self):
        key = 'tok' + 'en'
        for kept in (f'Use a personal access {key} (PAT) or `gh auth login`.', f'{key}.type || "identifier"',
                     'Second pass: "tighten the intro"'):
            self.assertEqual(page.scrub(kept), kept)

    def test_r7_long_dotted_text_is_quick(self):
        start = time.monotonic()
        page.scrub('a.' * 40000)
        self.assertLess(time.monotonic() - start, 0.5)


class Worker(Case):
    def test_r4_help_reuses_a_topic_and_replies_with_it(self):
        said = self.run_page('--help')[1]
        self.assertRegex(said, r'ls "[^"]*pages"')
        self.assertRegex(said, r'reply to your parent is the link.*topic')
        self.assertNotIn('short answer', said)
        self.make('one\n')
        self.assertNotIn('short answer', self.run_page('demo', '--url', URL)[1])

    def test_r1_the_help_says_how_to_make_publish_and_answer(self):
        code, said = self.run_page('--help')
        self.assertEqual(code, 0)
        for part in ('guide', 'publish_files', 'get_artifact', 'base_version', 'shared_live', '--url', '--changed',
                     '--report', '--out', 'ToolSearch', os.path.join(HERE, 'page.py')):
            self.assertIn(part, said)

    def test_r8_without_the_artifact_tools_the_file_path_is_given(self):
        said = self.run_page('--help')[1]
        self.assertRegex(said, r'(?i)no artifact tools.*file path')
        code, said = self.run_page('demo', '--file', self.source('a\n'), '--out', self.work)
        self.assertIn(os.path.join(self.work, 'demo.html'), said)
        self.assertRegex(said, r'(?i)no artifact tools.*path')

    def test_r1_the_hooks_let_the_one_worker_start_and_run_the_script(self):
        args = {'subagent_type': 'general-purpose', 'model': 'sonnet', 'description': 'Apps: make a page'}
        self.assertIsNone(route.send_back('general-purpose', args))
        command = (f'python3 "{os.path.join(HERE, "page.py")}" demo --report a1b2 --changed "publish and deploy notes" '
                   f'--out "{self.work}"')
        for line in (command, f'python3 "{os.path.join(HERE, "page.py")}" demo --url {URL}'):
            self.assertIsNone(invariants.check(pre('Bash', 's', cwd=self.work, tool_input={'command': line})), line)
        self.assertFalse(invariants.mcp('mcp__claude-artifacts__publish_files'))

    def test_r1_the_rule_is_for_the_main_chat_only(self):
        self.assertIn('guard/page.py', read(os.path.join(RULES, 'main.md')))
        others = [os.path.join(RULES, n) for n in ('shared.md', 'routing.md', 'subagent.md')]
        others += glob.glob(os.path.join(AGENTS, '*.md'))
        self.assertGreater(len(others), 3)
        for path in others:
            self.assertNotIn('page.py', read(path), path)

    def test_r2_the_rule_says_what_is_long_and_what_stays(self):
        rule = next(line for line in read(os.path.join(RULES, 'main.md')).splitlines() if 'guard/page.py' in line)
        for part in ('`Apps: page`', 'about to show', 'answer', '15 lines', '8','report, audit, plan, comparison', 'needs the user', 'wrap-up', '/save',
                     'permission', '/quick', 'asked to see'):
            self.assertIn(part, rule)


class Found(Case):
    """What the live publish and the browser check found."""

    def test_r8_help_keeps_the_copy_inside_the_working_folder(self):
        said = self.run_page('--help')[1]
        self.assertIn(os.path.join(HERE, 'state'), said)
        self.assertRegex(said, r'--report <id> --out <folder inside your working folder>')

    def test_r4_help_has_all_a_republish_needs(self):
        said = self.run_page('--help')[1]
        for part in ('mcp__claude-artifacts__list_files', 'mcp__claude-artifacts__read_artifact', 'topic "pages"',
                     'icon=', 'title="<the Title line>"', 'not "owner"'):
            self.assertIn(part, said)

    def test_r4_the_printed_title_is_the_pages_title(self):
        code, said = self.run_page('demo', '--file', self.source('# One two three four five\n'), '--out', self.work)
        self.assertEqual(code, 0, said)
        self.assertIn('\nTitle: One two three four\n', said)
        self.assertIn('<title>One two three four</title>', read(os.path.join(self.work, 'demo.html')))

    def test_r4_the_search_description_is_plain_sentences(self):
        got = self.make('# T\n\nUse **the** [new](https://a.example) `x.py` now. It works. A third.\n\n## Rest\n')
        about = got.split('name="claude:search" content="')[1].split('"')[0]
        self.assertEqual(about, 'Use the new x.py now. It works.')

    def about(self, text, *more):
        return self.make(text, *more).split('name="claude:search" content="')[1].split('"')[0]

    def test_r4_the_search_description_skips_the_handoff_line_and_local_paths(self):
        got = self.about('# T\n\nHANDOFF: /srv/work/h.md\n\nToo short.\n\n'
                         'The gate now passes, see /srv/work/log.txt for more.\n')
        self.assertEqual(got, 'The gate now passes, see for more.')

    def test_r4_the_search_description_falls_back_to_title_and_sections(self):
        got = self.about('# T\n\nHANDOFF: /srv/work/h.md\n\n## Done\n\n## Open\n')
        self.assertEqual(got, 'T. Done, Open')

    def test_r5_a_bold_only_line_starts_a_section(self):
        got = self.body('The answer.\n\n**Done**\nfirst\n\n**Open:**\nsecond, with **bold** inside.\n')
        self.assertEqual(got.count('<details open'), 2)
        self.assertIn('<a href="#h-done">Done</a>', got)
        self.assertIn('<strong>bold</strong> inside', got)

    def test_r5_the_template_sorts_numbers_and_fits_a_phone(self):
        # the behaviour itself is checked in a browser; this keeps the parts from being dropped
        got = self.make('| a |\n|---|\n' + '| 1 |\n' * 9)
        for part in ('Number(', 'white-space: pre-wrap', '.path {', 'th { white-space: nowrap', 'No row matches'):
            self.assertIn(part, got)

    def test_r5_the_copy_button_keeps_its_width(self):
        # the look itself is checked in a browser; this keeps the CSS rule from being dropped
        got = self.make('| a |\n|---|\n| 1 |\n')
        self.assertIn('.path button { flex: none; }', got)

    def test_r6_a_labelled_local_link_keeps_the_path_apart(self):
        got = self.body('[the log](logs/run.log)\n')
        self.assertIn('the log (<span class="path"><code>logs/run.log</code><button', got)


if __name__ == '__main__':
    unittest.main()
