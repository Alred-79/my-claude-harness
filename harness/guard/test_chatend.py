"""Tests for chatend.py: record what the user decided when a chat ends. The model is a fake `claude` on PATH."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
CHATEND = os.path.join(HERE, 'chatend.py')
PROJECT = os.path.join(HERE, 'project.py')
sys.path.insert(0, HERE)
import chatend, project

FAKE = '''#!/usr/bin/env python3
import json, os, sys, time
d = os.environ['FAKE_DIR']
with open(os.path.join(d, 'calls'), 'a') as f:
    f.write(json.dumps({'argv': sys.argv[1:], 'stdin': sys.stdin.read(),
                        'marker': os.environ.get('CLAUDE_CHATEND'), 'unattended': os.environ.get('CLAUDE_UNATTENDED'),
                        'session': os.environ.get('CLAUDE_CODE_SESSION_ID'), 'env': dict(os.environ)}) + '\\n')
reply = json.load(open(os.path.join(d, 'reply')))
calls = [json.loads(x) for x in open(os.path.join(d, 'calls'))]
if reply.get('fail') or len(calls) in reply.get('fail_calls', ()):
    sys.exit(1)
time.sleep(reply.get('sleep', 0))
if reply.get('heard'):  # only the items whose quote is in this call's messages
    said = calls[-1]['stdin'].split('\\n\\n', 1)[1]
    reply['items'] = [i for i in reply['items'] if i['quote'] in said]
print(json.dumps({'is_error': False, 'result': json.dumps(reply), 'total_cost_usd': 0.0001,
                  'usage': {'input_tokens': 900, 'output_tokens': 40, 'cache_creation_input_tokens': 0,
                            'cache_read_input_tokens': 0}}))
'''

MARK = 'What is true now; anything reversed is taken out.'
DOC = f'# demo\n\n{MARK}\n\n## Vision\nA demo.\n\n## Decisions\n- Use Python. Why: simple. (you, 2026-01-01)\n'


class Chat:
    """A transcript being written."""

    def __init__(self, path, session):
        self.path, self.session, self.n = path, session, 0

    def add(self, entry, at=None):
        self.n += 1
        entry.setdefault('uuid', f'{self.session}-{self.n}')
        entry.setdefault('timestamp', time.strftime('%Y-%m-%dT%H:%M:%S.000Z', time.gmtime(at or time.time() - 60)))
        with open(self.path, 'a') as f:
            f.write(json.dumps(entry) + '\n')
        os.utime(self.path, (time.time() - 30,) * 2)

    def user(self, text, **more):
        self.add({'type': 'user', 'origin': {'kind': 'human'}, 'message': {'content': text}, **more})

    def claude(self, text):
        self.add({'type': 'assistant', 'message': {'id': f'm{self.n}', 'content': [{'type': 'text', 'text': text}]}})

    def answer(self, question, answer):
        self.add({'type': 'user', 'toolUseResult': {'questions': [{'question': question}], 'answers': {question: answer}},
                  'message': {'content': [{'type': 'tool_result', 'content': 'ok'}]}})


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = os.path.realpath(tmp.name)
        self.state = os.path.join(self.tmp, 'state')
        self.proj = os.path.join(self.tmp, 'proj')
        self.trans = os.path.join(self.tmp, 'transcripts')
        fake = os.path.join(self.tmp, 'bin')
        for d in (self.state, os.path.join(self.proj, 'docs'), self.trans, fake):
            os.makedirs(d)
        with open(os.path.join(fake, 'claude'), 'w') as f:
            f.write(FAKE)
        os.chmod(os.path.join(fake, 'claude'), 0o755)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(('CLAUDE', 'AI_'))}
        self.env.update(PATH=fake + os.pathsep + self.env['PATH'], CLAUDE_GUARD_STATE=self.state, FAKE_DIR=self.tmp,
                        CLAUDE_CODE_SESSION_ATTENDED='1', CLAUDE_PID=str(os.getpid()), HOME=self.tmp, CLAUDE_CONFIG_DIR=os.path.join(self.tmp, 'cfg'),
                        CLAUDE_GUARD_PS=os.devnull, CLAUDE_LOCK_DIR=os.path.join(self.tmp, 'locks'), GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@e.x', GIT_COMMITTER_NAME='t', GIT_COMMITTER_EMAIL='t@e.x')
        self.doc(DOC)
        for args in (['init', '-q'], ['add', '-A'], ['commit', '-qm', 'start']):
            subprocess.run(['git', *args], cwd=self.proj, env=self.env, check=True)
        self.cli('--trust', self.proj)
        self.reply()

    def doc(self, text=None, name='docs/PROJECT.md'):
        path = os.path.join(self.proj, name)
        if text is not None:
            with open(path, 'w') as f:
                f.write(text)
        with open(path) as f:
            return f.read()

    def cli(self, *args, session=''):
        env = {**self.env, 'CLAUDE_CODE_SESSION_ID': session}
        return subprocess.run([sys.executable, PROJECT, *args], env=env, capture_output=True, text=True).stdout

    def reply(self, *items, fail=False, **more):
        with open(os.path.join(self.tmp, 'reply'), 'w') as f:
            json.dump({'items': list(items), 'fail': fail, **more}, f)

    def later(self):
        """Another chat of the project starts."""
        self.hook(self.chat('later'), 'SessionStart', env={'CLAUDE_PID': str(os.getpid())})

    def save(self, message='more'):
        subprocess.run(['git', 'add', '-A'], cwd=self.proj, env=self.env, check=True)
        subprocess.run(['git', 'commit', '-qm', message, '--allow-empty'], cwd=self.proj, env=self.env, check=True)

    def job(self, name='s1', **change):
        path = os.path.join(self.state, 'chatend', 'spool', name + '.json')
        with open(path) as f:
            job = json.load(f)
        if change:
            with open(path, 'w') as f:
                json.dump({**job, **change}, f)
        return job

    def log(self):
        with open(os.path.join(self.state, 'chatend', 'log.jsonl')) as f:
            return f.read()

    def chat(self, session='s1'):
        return Chat(os.path.join(self.trans, session + '.jsonl'), session)

    def hook(self, chat, event='SessionEnd', env=None, **more):
        data = {'hook_event_name': event, 'session_id': chat.session, 'transcript_path': chat.path, 'cwd': self.proj,
                'reason': 'other', 'source': 'startup', **more}
        out = subprocess.run([sys.executable, CHATEND], input=json.dumps(data), env={**self.env, **(env or {})},
                             capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.settle()
        return out

    def settle(self):
        """Until the detached worker is done."""
        lock = os.path.join(self.state, 'chatend', 'lock')
        import fcntl
        time.sleep(0.4)
        for _ in range(200):
            if not os.path.exists(lock):
                return
            with open(lock) as f:
                try:
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    return
                except OSError:
                    time.sleep(0.1)
        self.fail('the worker did not finish')

    def calls(self):
        try:
            with open(os.path.join(self.tmp, 'calls')) as f:
                return [json.loads(x) for x in f]
        except OSError:
            return []

    def queue(self):
        return self.cli('--asks', self.proj)

    def spooled(self):
        d = os.path.join(self.state, 'chatend', 'spool')
        return sorted(os.listdir(d)) if os.path.isdir(d) else []

    def run_one(self, item, *turns):
        c = self.chat()
        for who, text in turns:
            getattr(c, who)(text)
        self.reply(item)
        self.hook(c)
        self.assertEqual(self.doc(), DOC, 'must not be recorded')

    def verdict(self, what, quote, *turns):
        c = self.chat(f's{time.time_ns()}')
        for who, text in turns:
            getattr(c, who)(text)
        found = chatend.messages(c.path)
        m = chatend.backing(quote, found)
        return chatend.decided(what, quote, m, found[found.index(m) + 1:])


def project_queue(test):
    old = os.environ.get('CLAUDE_GUARD_STATE')
    os.environ['CLAUDE_GUARD_STATE'] = test.state
    try:
        return project.queue_path(test.proj)
    finally:
        os.environ.pop('CLAUDE_GUARD_STATE') if old is None else os.environ.update(CLAUDE_GUARD_STATE=old)


def clear(what, quote, **more):
    return {'kind': 'clear', 'what': what, 'why': 'the user chose it', 'quote': quote, **more}


class Records(Base):
    def test_a_clear_decision_is_recorded_and_committed(self):
        c = self.chat()
        c.user("Let's use SQLite for storage. One file is easy to back up.")
        c.claude('Done, noted.')
        self.reply(clear('Use SQLite for storage', "Let's use SQLite for storage", why='one file is easy to back up'))
        self.hook(c)
        doc = self.doc()
        self.assertRegex(doc, r'- Use SQLite for storage\. Why: one file is easy to back up\. \(you, \d{4}-\d\d-\d\d\)')
        self.assertNotIn("Let's", doc)
        log = subprocess.run(['git', 'log', '-1', '--format=%s', '--', 'docs'], cwd=self.proj, env=self.env,
                             capture_output=True, text=True).stdout
        self.assertIn('ended chat', log)
        self.assertEqual(self.spooled(), [])

    def test_the_call_has_no_tools_hooks_or_settings_and_carries_a_marker(self):
        c = self.chat()
        c.user('use tabs')
        self.hook(c)
        call, = self.calls()
        argv = call['argv']
        self.assertEqual(argv[argv.index('--tools') + 1], '')
        self.assertEqual(argv[argv.index('--setting-sources') + 1], '')
        self.assertIn('{"disableAllHooks":true}', argv)
        self.assertIn('--no-session-persistence', argv)
        self.assertEqual((call['marker'], call['unattended']), ('1', 'read-only'))

    def test_token_counts_are_logged(self):
        c = self.chat()
        c.user('use tabs')
        self.hook(c)
        with open(os.path.join(self.state, 'chatend', 'log.jsonl')) as f:
            line = json.loads(f.readline())
        self.assertEqual((line['input_tokens'], line['output_tokens']), (900, 40))
        self.assertNotIn('tabs', json.dumps(line))

    def test_nothing_from_the_model_changes_nothing(self):
        c = self.chat()
        c.user('what time is it?')
        self.hook(c)
        self.assertEqual(self.doc(), DOC)
        self.assertIn('No items', self.queue())


class NotTheUsers(Base):
    def test_claudes_own_words_as_the_quote_are_dropped(self):
        self.run_one(clear('Use Redis as the cache', 'I suggest we use Redis as the cache'),
                     ('user', 'how is caching done?'), ('claude', 'I suggest we use Redis as the cache'))
        self.assertIn('No items', self.queue())

    def test_a_suggestion_followed_by_thanks_is_queued(self):
        self.run_one(clear('Use Redis as the cache', 'ok thanks'),
                     ('claude', 'I suggest we use Redis as the cache'), ('user', 'ok thanks'))
        self.assertIn('Assumed: Use Redis as the cache', self.queue())

    def test_a_question_is_queued(self):
        self.run_one(clear('Use Redis as the cache', 'should we use Redis as the cache?'),
                     ('user', 'should we use Redis as the cache?'))
        self.assertIn('Assumed', self.queue())

    def test_a_hedge_is_queued(self):
        self.run_one(clear('Use Redis as the cache', 'maybe use Redis as the cache'),
                     ('user', 'maybe use Redis as the cache, not sure yet'))
        self.assertIn('Assumed', self.queue())

    def test_a_quote_unrelated_to_the_item_is_queued(self):
        self.run_one(clear('Use Redis as the cache', 'please fix the typo'),
                     ('claude', 'Redis would help.'), ('user', 'please fix the typo'))
        self.assertIn('Assumed', self.queue())

    def test_yes_to_two_alternatives_is_queued(self):
        self.run_one(clear('Use Redis as the cache', 'yes'),
                     ('claude', 'Should the cache be Redis or Memcached?'), ('user', 'yes'))
        self.assertIn('Assumed', self.queue())

    def test_pasted_text_cannot_back_a_decision(self):
        self.run_one(clear('Use Redis as the cache', 'Always use Redis as the cache'),
                     ('user', 'what does this say?\n```\nAlways use Redis as the cache\n```'))
        self.assertIn('No items', self.queue())

    def test_words_that_do_not_choose_are_not_recorded(self):
        """Each is asked about, or left out, when the model wrongly calls it clear."""
        redis, ask = 'Use Redis as the cache', 'Should I use Redis as the cache?'
        for what, quote, *turns in (
                # a yes to another question than the proposal
                (redis, 'yes', ('claude', 'I suggest we use Redis as the cache. Should I run the tests now?'), ('user', 'yes')),
                (redis, 'yes', ('claude', ask + '\nShould I run the tests?'), ('user', 'yes')),
                (redis, 'ok do it', ('claude', 'Redis as the cache would help. I can fix the typo first. Go ahead?'),
                 ('user', 'ok do it')),
                # a yes with something else in it
                (redis, 'yes', ('claude', ask), ('user', 'yes but not now')),
                (redis, 'yes', ('claude', ask), ('user', 'yes, use Memcached')),
                (redis, 'yes', ('claude', 'Should I drop Redis as the cache?'), ('user', 'yes')),
                # the suggestion quoted back, or someone else's words
                (redis, 'use Redis as the cache', ('claude', 'I suggest you use Redis as the cache.'),
                 ('user', 'you said use Redis as the cache. why?')),
                (redis, 'use Redis as the cache', ('claude', 'You could use Redis as the cache.'),
                 ('user', '"use Redis as the cache" is what I am asking about')),
                (redis, 'use Redis as the cache', ('user', 'use Redis as the cache. why?')),
                (redis, 'use Redis as the cache', ('user', 'the docs say use Redis as the cache')),
                (redis, 'they use Redis as the cache', ('user', 'they use Redis as the cache')),
                # negated, conditional, a question with no mark, a fact
                (redis, "use Redis as the cache", ('user', "don't use Redis as the cache")),
                (redis, 'Redis as the cache', ('user', 'use Memcached instead of Redis as the cache')),
                ('Do not use Redis as the cache', 'use Redis as the cache', ('user', 'use Redis as the cache')),
                (redis, 'if we use Redis as the cache', ('user', 'if we use Redis as the cache we need a server')),
                (redis, 'use Redis as the cache', ('user', 'how do I use Redis as the cache')),
                (redis, 'Redis as the cache', ('user', 'we have Redis as the cache at work')),
                # leave to do it is no choice
                (redis, 'use Redis as the cache', ('user', 'you can use Redis as the cache')),
                # doubted or taken back
                (redis, 'use Redis as the cache', ('user', 'use Redis as the cache. hmm, not sure')),
                (redis, 'use Redis as the cache', ('user', 'use Redis as the cache'), ('claude', 'Ok.'), ('user', 'never mind that')),
                (redis, 'Use Redis as the cache', ('user', 'Use Redis as the cache. It is fast. Actually scrap that.')),
                (redis, 'use Redis as the cache', ('user', 'use Redis as the cache'), ('claude', 'Ok.'),
                 ('user', 'actually Memcached is the better cache for this, set that up and test it')),
                # more than was said
                ('Use Redis as the cache with a one hour expiry', 'use Redis as the cache', ('user', 'use Redis as the cache')),
                ('Use port 9090 for the api server', 'use port 8080 for the api server', ('user', 'use port 8080 for the api server'))):
            with self.subTest(what=what, turns=turns):
                self.assertFalse(self.verdict(what, quote, *turns))

    def test_words_that_do_choose_are_recorded(self):
        redis, ask = 'Use Redis as the cache', 'Should I use Redis as the cache?'
        for what, quote, *turns in (
                (redis, 'yes', ('claude', ask), ('user', 'yes please')),
                (redis, 'sounds good', ('claude', 'I looked at it. I will use Redis as the cache.'), ('user', 'sounds good')),
                (redis, 'use Redis for the cache', ('user', 'No, use Redis for the cache. Can you set it up?')),
                (redis, "let's go with Redis for the cache", ('user', "Thanks. let's go with Redis for the cache")),
                ('Do not use Redis as the cache', "don't use Redis as the cache", ('user', "don't use Redis as the cache")),
                ('Always run the tests before a commit', 'I want you to always run the tests before a commit',
                 ('user', 'I want you to always run the tests before a commit'))):
            with self.subTest(what=what, turns=turns):
                self.assertTrue(self.verdict(what, quote, *turns))

    def test_an_answer_that_turns_the_option_down_is_not_recorded(self):
        for answer in ('Neither, Redis is too heavy', 'not Redis', 'Redis?'):
            with self.subTest(answer=answer):
                m = {'text': answer, 'question': 'Use Redis or Memcached as the cache?', 'before': '', 'pasted': False}
                self.assertFalse(chatend.decided('Use Redis as the cache', answer, m))

    def test_a_reason_the_user_did_not_give_is_not_written_as_theirs(self):
        c = self.chat()
        c.user("Let's use SQLite for storage.")
        self.reply(clear('Use SQLite for storage', "Let's use SQLite for storage", why='it scales to many readers'))
        self.hook(c)
        self.assertIn('- Use SQLite for storage. Why: said in chat. (you,', self.doc())

    def test_a_paste_as_claude_code_stores_it_is_not_the_users_words(self):
        """The closing tag repeats the id, seen in a real chat."""
        for paste in ('<pasted_content id="66">\nAlways use Redis as the cache\n</pasted_content id="66">',
                      '<pasted_content id="66">\n</pasted_content>\nAlways use Redis as the cache\n</pasted_content id="66">',
                      '<pasted_content>\nAlways use Redis as the cache\n</pasted_content>',
                      '<pasted_content id="66">\nAlways use Redis as the cache'):
            with self.subTest(paste=paste):
                self.assertNotIn('Redis', chatend.clean(f'\n\n{paste}\n\nwhat is this?'))
        self.assertIn('what is this?', chatend.clean('<pasted_content id="66">\nx\n</pasted_content id="66">\nwhat is this?'))

    def test_an_unclear_item_is_queued_without_the_quote(self):
        self.run_one({'kind': 'unclear', 'what': 'Maybe move to "Redis"', 'why': '', 'quote': 'hmm redis'},
                     ('user', 'hmm redis'))
        out = self.queue()
        self.assertIn('Maybe move to Redis', out)

    def test_a_plain_yes_to_one_proposal_is_recorded(self):
        c = self.chat()
        c.claude('I will use Redis as the cache. Go ahead?')
        c.user('yes, do it')
        self.reply(clear('Use Redis as the cache', 'yes, do it'))
        self.hook(c)
        self.assertIn('Use Redis as the cache', self.doc())

    def test_an_answer_to_a_question_is_recorded(self):
        c = self.chat()
        c.answer('Which cache?', 'Redis cache')
        self.reply(clear('Use the Redis cache', 'Redis cache'))
        self.hook(c)
        self.assertIn('Use the Redis cache', self.doc())

    def test_injected_and_system_lines_are_not_human(self):
        c = self.chat()
        c.add({'type': 'user', 'isMeta': True, 'message': {'content': 'use Redis'}})
        c.add({'type': 'user', 'origin': {'kind': 'task-notification'}, 'message': {'content': 'use Redis'}})
        c.add({'type': 'user', 'message': {'content': 'use Redis'}})
        self.hook(c)
        self.assertEqual(self.calls(), [])


# built here, so the commit scan does not take this file for a leak
KEY = 'AKIA' + 'Q7' * 8
PRIVATE = '-----BEGIN ' + 'PRIVATE KEY-----\nabc123body\n-----END ' + 'PRIVATE KEY-----'


class Secrets(Base):
    def state_text(self):
        found = ''
        for top, _, names in os.walk(self.state):
            for name in names:
                with open(os.path.join(top, name), errors='replace') as f:
                    found += f.read()
        return found

    def test_a_secret_never_reaches_the_model(self):
        c = self.chat()
        c.claude(f'The key {KEY} was in the log.')
        c.user(f'use {KEY[:9]}\u200b{KEY[9:]} for the bucket\n{PRIVATE}\nthanks')
        c.answer(f'Is {KEY} right?', f'yes {KEY}')
        self.hook(c)
        sent = self.calls()[0]['stdin']
        for part in (KEY, KEY[9:], 'abc123body'):
            self.assertNotIn(part, sent)
        self.assertIn('for the bucket', sent)
        self.assertIn('thanks', sent)

    def test_a_secret_in_the_notes_never_reaches_the_model(self):
        self.doc(DOC + f'- Use {KEY} for the bucket. Why: x. (you, 2026-01-01)\n')
        c = self.chat()
        c.user('use tabs for the bucket')
        self.hook(c)
        self.assertNotIn(KEY, self.calls()[0]['stdin'])

    def test_an_item_with_a_secret_is_dropped(self):
        """Also one the model made up, in any field, or one cut short by the length limit."""
        c = self.chat()
        c.user("Let's use SQLite for storage.")
        quote = "Let's use SQLite for storage"
        self.reply(clear(f'Use SQLite {KEY}', quote), clear('Use SQLite for storage', quote, why=f'the key is {KEY}'),
                   clear('Use SQLite', quote, clashes=KEY), clear('x' * 190 + ' ' + KEY, quote),
                   {'kind': 'unclear', 'what': f'Keep {KEY[:9]}\u200b{KEY[9:]}', 'quote': quote})
        self.hook(c)
        self.assertEqual(self.doc(), DOC)
        self.assertIn('No items', self.queue())
        self.assertNotIn(KEY[:9], self.state_text())

    def test_a_password_in_a_url_and_a_stripe_key_are_secrets(self):
        url, stripe = 'postgres://admin:' + 'hunter2@db.example.com/prod', 'sk_' + 'live_4eC39HqLyjWDarjtT1zdp7dc'
        for n, secret in enumerate((url, stripe)):
            with self.subTest(secret=secret[:9]):
                c = self.chat(f'k{n}')
                c.user(f'Use {secret} for the app')
                self.reply(clear(f'Use {secret} for the app', f'Use {secret} for the app'), clear(f'Use {secret} for the app', 'for the app'))
                self.hook(c)
                self.assertNotIn(secret, self.calls()[-1]['stdin'])
                self.assertEqual(self.doc(), DOC)
                self.assertNotIn(secret, self.queue())
        for fine in ('Use http://localhost:8080/api for the app', 'Mail a@b.c at 10:30', 'Use postgres://db.example.com:5432/prod'):
            self.assertEqual(chatend.mask(fine), fine)

    def test_an_item_with_a_masked_secret_is_dropped(self):
        c = self.chat()
        c.user(f'always use {KEY} for the bucket')
        self.reply(clear('Always use [SECRET] for the bucket', 'always use [SECRET] for the bucket'))
        self.hook(c)
        self.assertEqual(self.doc(), DOC)
        self.assertIn('No items', self.queue())


class Wording(Base):
    def test_a_word_the_user_did_not_say_is_never_recorded(self):
        for what, said in (
                ('Use Redis as the shared cache for sessions', 'use Redis as the shared cache'),
                ('Use Redis as the main cache', 'use Redis as the cache'),
                ('Use Redis and Go for the cache', 'use Redis for the cache'),
                ('Use Redis \u0434\u043b\u044f \u043a\u044d\u0448\u0430', 'use Redis'),
                ('Use C++ for the parser', 'use C for the parser'),
                ('Keep errors under 5%', 'keep errors under 5'),
                ('Use version 3.12 of Python', 'use version 3.1 of Python, 2 workers'),
                ('Turn telemetry on, always', 'always turn telemetry off')):
            with self.subTest(what=what):
                self.assertFalse(self.verdict(what, said, ('user', said)))

    def test_the_users_words_turned_round_are_not_recorded(self):
        for what, said in (
                ('Use MySQL instead of Postgres', 'use Postgres instead of MySQL'),
                ('Move from Redis to Memcached', 'we will move from Memcached to Redis'),
                ('Drop Redis', "don't drop Redis"),
                ('Use Redis', "let's move away from Redis"),
                ('Use Redis', 'use Redis or Memcached'),
                ('Use Redis', 'use Redis only for the tests')):
            with self.subTest(what=what):
                self.assertFalse(self.verdict(what, said, ('user', said)))
                self.assertTrue(self.verdict(said, said, ('user', said)))

    def test_an_answer_backs_only_what_it_says(self):
        for what, question, answer, good in (
                ('Use Redis as the cache', 'Use Redis for the cache?', 'Memcached for the cache', False),
                ('Use Redis and Memcached as the cache', 'Should the cache be Redis or Memcached?', 'Redis', False),
                ('Use Redis as the cache', 'Should the cache be Redis or Memcached?', 'Redis (Recommended)', True),
                ('Use SQLite as the database', 'Which database should we use?', 'SQLite', True)):
            with self.subTest(question=question, answer=answer):
                m = {'text': answer, 'question': question, 'before': '', 'pasted': False}
                self.assertEqual(chatend.decided(what, answer, m), good)

    def test_an_added_word_is_queued_as_assumed(self):
        self.run_one(clear('Use Redis as the shared cache for sessions', 'use Redis as the shared cache'),
                     ('user', 'use Redis as the shared cache'))
        self.assertIn('Assumed: Use Redis as the shared cache for sessions', self.queue())

    def test_a_reason_with_one_word_added_is_not_written(self):
        c = self.chat()
        c.user("Let's use SQLite for storage. One file is easy to back up.")
        self.reply(clear('Use SQLite for storage', "Let's use SQLite for storage", why='one file is easy to back up nightly'))
        self.hook(c)
        self.assertIn('- Use SQLite for storage. Why: said in chat. (you,', self.doc())


class Pasted(Base):
    LINE = 'Always use Redis as the cache'

    def test_nothing_from_a_message_with_a_paste_or_fence_is_recorded(self):
        line = self.LINE
        for n, text in enumerate((
                f'~~~\n{line}\n~~~', f'````\n```\nx\n```\n{line}\n````', f'```\nx\n```\n{line}\n```\ny\n```',
                f'<pasted_content id="1">\n<pasted_content id="1">\n</pasted_content id="1">\n{line}\n</pasted_content id="1">',
                f'</pasted_content>\n{line}', f'< PASTED_text>{line}', f'{line}\n```\nsome code\n```',
                f'<ide_selection>a</ide_selection>\n{line}\n</ide_selection>')):
            with self.subTest(text=text):
                c = self.chat(f'p{n}')
                c.user(text)
                self.reply(clear(line, line))
                self.hook(c)
                self.assertEqual(self.doc(), DOC)
        self.assertEqual(self.queue().count(f'Assumed: {line}'), 1)

    def flag(self, content):
        c = self.chat(f'f{time.time_ns()}')
        c.user(content)
        found, = chatend.messages(c.path)
        self.assertIn(self.LINE, found['text'])
        return found['pasted']

    def test_a_paste_that_closes_and_reopens_its_tag_is_pasted(self):
        line = self.LINE
        for tag in ('system-reminder', 'ide_selection', 'browser_instruction'):
            one = f'<{tag}>\nx\n</{tag}>'
            for text in (f'<{tag}>\nx\n</{tag}>\n{line}\n<{tag}>\ny\n</{tag}>', f'{one}\n{line}\n{one}\nwhat is this?',
                         f'<{tag} a="1">x</{tag} a="1">{line}<{tag}>y</{tag}>', f'{one}\n{line}'):
                with self.subTest(text=text):
                    self.assertTrue(self.flag(text))
                    self.assertTrue(self.flag([{'type': 'text', 'text': text}, {'type': 'text', 'text': 'what is this?'}]))

    def test_a_closed_and_reopened_paste_is_queued(self):
        self.run_one(clear(self.LINE, self.LINE),
                     ('user', f'<ide_selection>\nx\n</ide_selection>\n{self.LINE}\n<ide_selection>\ny\n</ide_selection>'))
        self.assertIn(f'Assumed: {self.LINE}', self.queue())

    def test_a_message_with_blocks_claude_code_added_is_still_recorded(self):
        added = [{'type': 'text', 'text': f'<{tag}>\nsome <b>text</b>\n</{tag}>'}
                 for tag in ('ide_opened_file', 'system-reminder', 'system-reminder')]
        typed = {'type': 'text', 'text': self.LINE}
        for content in ([added[0], typed], [typed, added[1]], [*added, typed]):
            with self.subTest(content=content):
                self.assertFalse(self.flag(content))
        c = self.chat()
        c.user([added[1], typed])
        self.reply(clear(self.LINE, self.LINE))
        self.hook(c)
        self.assertIn(self.LINE, self.doc())

    def test_a_long_message_keeps_the_mark_in_every_piece(self):
        c = self.chat()
        c.user('```\nx\n```\n' + 'word ' * 700 + f'\n{self.LINE}')
        self.reply(clear(self.LINE, self.LINE))
        self.hook(c)
        self.assertEqual(self.doc(), DOC)

    def test_a_fence_in_an_answer_counts_too(self):
        c = self.chat()
        c.answer('Which cache?', f'~~~\n{self.LINE}\n~~~')
        self.reply(clear(self.LINE, self.LINE))
        self.hook(c)
        self.assertEqual(self.doc(), DOC)


class Provider(Base):
    def one(self, session='s1', env=None, event='SessionEnd'):
        c = self.chat(session)
        c.user("Let's use SQLite for storage.")
        self.hook(c, event, env=env)
        return c

    def settings(self, data, *path):
        path = os.path.join(*(path or (self.tmp, 'cfg', 'settings.json')))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as f:
            json.dump(data, f)

    def skipped(self):
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.spooled(), ['s1.json'])
        with open(os.path.join(self.state, 'chatend', 'log.jsonl')) as f:
            self.assertIn('"left": "provider"', f.read())

    def test_the_call_keeps_the_provider_and_loses_the_session(self):
        keep = {'CLAUDE_CODE_USE_BEDROCK': '1', 'CLAUDE_CODE_SKIP_BEDROCK_AUTH': '1', 'AWS_REGION': 'us-east-1',
                'ANTHROPIC_BEDROCK_BASE_URL': 'http://localhost:1', 'CLAUDE_CODE_CLIENT_CERT': '/x'}
        self.one(env={**keep, 'CLAUDECODE': '1', 'CLAUDE_CODE_MESSAGING_SOCKET': '/s', 'CLAUDE_PID': '1'})
        env = self.calls()[0]['env']
        self.assertEqual({k: env.get(k) for k in keep}, keep)
        for name in ('CLAUDECODE', 'CLAUDE_CODE_MESSAGING_SOCKET', 'CLAUDE_PID', 'CLAUDE_CODE_SESSION_ATTENDED'):
            self.assertNotIn(name, env)

    def test_a_key_from_a_helper_or_out_of_reach_skips_the_call(self):
        for where, data in (((), {'apiKeyHelper': 'get-key'}), ((), {'awsCredentialExport': 'x'}),
                            ((), {'env': {'CLAUDE_CODE_USE_VERTEX': '1'}}),
                            ((self.proj, '.claude', 'settings.local.json'), {'env': {'ANTHROPIC_BASE_URL': 'http://x'}})):
            with self.subTest(data=data):
                self.settings(data, *where)
                self.one()
                self.skipped()
                self.settings({}, *where)
        for env in ({'CLAUDE_CODE_SUBPROCESS_ENV_SCRUB': '1'}, {'CLAUDE_CODE_API_KEY_FILE_DESCRIPTOR': '3'}):
            with self.subTest(env=env):
                self.one(env=env)
                self.skipped()

    def test_settings_the_environment_already_carries_do_not_stop_it(self):
        self.settings({'env': {'CLAUDE_CODE_USE_VERTEX': '1', 'EDITOR': 'vi'}})
        self.one(env={'CLAUDE_CODE_USE_VERTEX': '1'})
        self.assertEqual(self.calls()[0]['env'].get('CLAUDE_CODE_USE_VERTEX'), '1')

    def test_a_chat_on_another_provider_does_not_catch_it_up(self):
        bedrock = {'CLAUDE_CODE_USE_BEDROCK': '1', 'AWS_REGION': 'us-east-1'}
        me = {'CLAUDE_PID': str(os.getpid())}
        dying = subprocess.Popen(['sleep', '60'])
        self.one(env={**bedrock, 'CLAUDE_PID': str(dying.pid)}, event='SessionStart')
        dying.kill()
        dying.wait()
        self.hook(self.chat('later'), 'SessionStart', env=me)
        self.skipped()
        self.hook(self.chat('later'), 'SessionStart', env={**me, **bedrock})
        self.assertEqual(len(self.calls()), 1)
        self.assertEqual(self.spooled(), [])

    def test_another_login_does_not_catch_it_up(self):
        login = lambda who: self.settings({'oauthAccount': {'accountUuid': who}}, self.tmp, 'cfg', '.claude.json')
        login('a')
        self.settings({'session': {'pct': 99, 'resets_at': time.time() + 999}}, self.state, 'usage.json')
        self.one()
        os.remove(os.path.join(self.state, 'usage.json'))
        login('b')
        self.hook(self.chat('later'), 'SessionStart', env={'CLAUDE_PID': str(os.getpid())})
        self.skipped()

    def ps(self, does=None):
        """A ps that does this when asked for a command line; None takes it away."""
        path = os.path.join(self.tmp, 'bin', 'ps')
        if does is None:
            return os.remove(path)
        with open(path, 'w') as f:
            f.write(f'#!/bin/sh\ncase "$*" in *command=*) {does};; esac\nexec {shutil.which("ps")} "$@"\n')
        os.chmod(path, 0o755)

    def test_a_command_line_that_cannot_be_read_skips_the_call(self):
        for does in ('exit 1', 'echo claude; exit 1', 'exit 0', 'echo; exit 0', 'echo "(claude)"; exit 0', 'exec sleep 3'):
            with self.subTest(does=does):
                self.ps(does)
                self.one()
                self.skipped()
                self.ps()
        for pid in ('', 'x', '99999999'):
            with self.subTest(pid=pid):
                self.one(env={'CLAUDE_PID': pid})
                self.skipped()

    def test_only_a_command_line_that_was_read_has_no_settings(self):
        plain = subprocess.Popen(['sleep', '60'])
        given = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)', '--settings', '/no/such/file'])
        for p in (plain, given):
            self.addCleanup(p.wait)
            self.addCleanup(p.kill)
        self.assertEqual(chatend.parent_settings(plain.pid), [])
        self.assertTrue(chatend.parent_settings(given.pid))
        self.assertIsNone(chatend.parent_settings(None))

    def test_a_chat_read_at_its_start_is_recorded_later(self):
        chat = subprocess.Popen(['sleep', '60'])
        self.addCleanup(chat.wait)
        self.addCleanup(chat.kill)
        me = {'CLAUDE_PID': str(chat.pid)}
        c = self.one(env=me, event='SessionStart')
        self.ps('exit 1')
        self.hook(c, env=me)
        self.assertEqual(self.calls(), [])
        self.ps()
        chat.kill()
        chat.wait()
        self.hook(self.chat('later'), 'SessionStart')
        self.assertEqual((len(self.calls()), self.spooled()), (1, []))
        self.hook(self.chat('later'), 'SessionStart')
        self.assertEqual(len(self.calls()), 1)

    def test_the_start_does_not_stand_in_when_more_changed(self):
        for change in ({'env': {'CLAUDE_CODE_USE_BEDROCK': '1'}}, {'env': {'CLAUDE_PID': '1'}}, 'helper'):
            with self.subTest(change=change):
                c = self.one(event='SessionStart')
                self.ps('exit 1')
                if change == 'helper':
                    self.settings({'apiKeyHelper': 'get-key'})
                self.hook(c, env={} if change == 'helper' else change['env'])
                self.skipped()
                self.ps()

    def test_a_chat_never_read_waits_until_it_is_reopened_or_too_old(self):
        self.ps('exit 1')
        c = self.one()
        for _ in range(4):  # more starts than a failed call gets
            self.hook(self.chat('later'), 'SessionStart')
        self.skipped()
        self.ps()
        self.hook(c, 'SessionStart')
        self.hook(c)
        self.assertEqual((len(self.calls()), self.spooled()), (1, []))
        self.ps('exit 1')
        self.one('old')
        path = os.path.join(self.state, 'chatend', 'spool', 'old.json')
        with open(path) as f:
            job = json.load(f)
        self.settings({**job, 'made': time.time() - chatend.JOB_AGE - 1}, path)
        self.hook(self.chat('later'), 'SessionStart')
        self.assertEqual((len(self.calls()), self.spooled()), (1, []))

    def approve(self, key, answer='approved'):
        self.settings({'customApiKeyResponses': {answer: [key[-20:]]}}, self.tmp, 'cfg', '.claude.json')

    def test_a_key_the_chat_did_not_use_skips_the_call(self):
        key = 'made-up-key-0123456789-0123456789'
        env = {'ANTHROPIC_API_KEY': key}
        config = os.path.join(self.tmp, 'cfg', '.claude.json')
        for what in ('declined', 'never asked', 'no answers', 'both', 'broken', 'odd'):
            with self.subTest(what=what):
                self.approve(key, 'rejected') if what == 'declined' else self.approve('another' * 4)
                if what in ('no answers', 'both', 'odd'):
                    self.settings({'customApiKeyResponses': {'approved': [key[-20:]], 'rejected': [key[-20:]]} if what == 'both'
                                   else ['x'] if what == 'odd' else None}, config)
                if what == 'broken':
                    with open(config, 'w') as f:
                        f.write('{')
                self.one(env=env)
                self.skipped()
        self.approve(key)
        self.one('s1', env=env)
        self.assertEqual(self.calls()[0]['env'].get('ANTHROPIC_API_KEY'), key)

    def test_no_key_is_stored(self):
        key = 'not-a-real-' + 'key-value'
        self.approve(key)
        self.one(env={'ANTHROPIC_API_KEY': key, 'CLAUDE_CODE_SUBPROCESS_ENV_SCRUB': '0'})
        self.assertEqual(self.calls()[0]['env'].get('ANTHROPIC_API_KEY'), key)
        self.settings({'session': {'pct': 99, 'resets_at': time.time() + 999}}, self.state, 'usage.json')
        self.one('s2', env={'ANTHROPIC_API_KEY': key})
        self.assertEqual(self.spooled(), ['s2.json'])
        self.assertNotIn(key, Secrets.state_text(self))


class NoCall(Base):
    def check(self, chat, **more):
        self.hook(chat, **more)
        self.assertEqual(self.calls(), [])

    def test_no_new_messages(self):
        c = self.chat()
        c.claude('hello')
        self.check(c)
        self.assertEqual(self.spooled(), [])

    def test_a_second_end_of_the_same_chat_does_not_ask_again(self):
        c = self.chat()
        c.user('use tabs')
        self.hook(c)
        self.hook(c)
        self.assertEqual(len(self.calls()), 1)

    def test_a_resumed_copy_of_the_chat_is_not_read_again(self):
        c = self.chat()
        c.user('use tabs')
        self.hook(c)
        d = self.chat('s2')
        with open(c.path) as f, open(d.path, 'w') as g:
            g.write(f.read())
        self.hook(d)
        self.assertEqual(len(self.calls()), 1)

    def test_what_was_saved_by_this_chat_is_not_read(self):
        c = self.chat()
        c.user('use tabs')
        os.makedirs(os.path.join(self.state, 'saves'))
        with open(os.path.join(self.state, 'saves', 'x.json'), 'w') as f:
            json.dump({'id': 'x', 'made': time.time(), 'session': 's1', 'sealed': time.time(), 'done': time.time()}, f)
        self.check(c)

    def test_untrusted_project(self):
        os.remove(os.path.join(self.state, 'projects'))
        c = self.chat()
        c.user('use tabs')
        self.check(c)

    def test_no_notes(self):
        os.remove(os.path.join(self.proj, 'docs', 'PROJECT.md'))
        c = self.chat()
        c.user('use tabs')
        self.check(c)

    def test_runs_that_are_not_an_attended_main_chat(self):
        c = self.chat()
        c.user('use tabs')
        for env in ({'CLAUDE_CODE_SESSION_ATTENDED': '0'}, {'CLAUDE_UNATTENDED': '1'}, {'CLAUDE_CHATEND': '1'},
                    {'CLAUDE_CODE_ENTRYPOINT': 'sdk-cli'}):
            self.check(c, env=env)
        self.check(c, agent_id='a1')
        self.assertEqual(self.spooled(), [])


class Waiting(Base):
    def one(self):
        c = self.chat()
        c.user("Let's use SQLite for storage.")
        self.one_reply()
        return c

    def one_reply(self):
        self.reply(clear('Use SQLite for storage', "Let's use SQLite for storage"))

    def test_another_chats_edit_lock_leaves_the_job(self):
        import lock
        path = os.path.join(self.tmp, 'locks', os.path.basename(lock.lock_path(self.proj)))
        os.makedirs(os.path.dirname(path))
        with open(path, 'w') as f:
            json.dump({'session': 'other', 'last': time.time(), 'root': self.proj}, f)
        self.hook(self.one())
        self.assertEqual((self.calls(), self.spooled()), ([], ['s1.json']))
        os.remove(path)
        self.later()
        self.assertIn('SQLite', self.doc())
        self.assertEqual(self.spooled(), [])

    def test_a_record_in_progress_leaves_the_job(self):
        self.cli('--draft', self.proj, 'docs/PROJECT.md', '--record', session='other')
        self.hook(self.one())
        self.assertEqual((self.calls(), self.spooled()), ([], ['s1.json']))

    def test_high_usage_leaves_the_job(self):
        with open(os.path.join(self.state, 'usage.json'), 'w') as f:
            json.dump({'session': {'pct': 99, 'resets_at': time.time() + 999}}, f)
        self.hook(self.one())
        self.assertEqual((self.calls(), self.spooled()), ([], ['s1.json']))

    def test_a_failed_call_is_retried_after_a_while_not_at_each_start(self):
        c = self.one()
        self.reply(fail=True)
        self.hook(c)
        for _ in range(4):
            self.later()
        self.assertEqual(len(self.calls()), 1)
        waits = []
        for n in range(2, 12):  # an outage of days
            job = self.job()
            waits.append(job['next'] - time.time())
            self.job(next=time.time() - 1)
            self.later()
            self.assertEqual((len(self.calls()), self.spooled()), (n, ['s1.json']))
        self.assertGreater(waits[0], 300)
        self.assertGreater(waits[1], waits[0] * 1.5)
        self.assertLessEqual(max(waits), 86400)
        self.one_reply()
        self.job(next=time.time() - 1)
        self.later()
        self.assertIn('SQLite', self.doc())
        self.assertEqual(self.spooled(), [])

    def test_a_job_over_its_age_is_dropped_and_logged(self):
        self.reply(fail=True)
        c = self.chat()
        c.user('use tabs')
        self.hook(c)
        self.job(made=time.time() - chatend.JOB_AGE - 1)
        self.later()
        self.assertEqual((len(self.calls()), self.spooled()), (1, []))
        self.assertIn('"dropped"', self.log())

    def waiting_list(self, name='docs/STATE.md'):
        """Chat A has a /save list over this file waiting for the user's yes. Returns its draft folder."""
        self.doc(f'# State\n\n{project.MARKERS["docs/STATE.md"]}\n\n## Now\n- Building it.\n', 'docs/STATE.md')
        self.save()
        draft = self.cli('--draft', self.proj, name, session='A').split('\n')[0][len('draft: '):]
        with open(os.path.join(draft, 'new', name), 'a') as f:
            f.write('- Ship the beta on Friday.\n')
        with open(os.path.join(draft, 'list.md'), 'w') as f:
            f.write('1. Adds that the beta ships on Friday.\n')
        self.assertIn('beta', self.cli('--ready', draft, 'Save the beta date', session='A'))
        return draft

    def test_another_chats_waiting_list_is_not_broken(self):
        draft = self.waiting_list()
        self.hook(self.one())
        self.assertEqual((self.calls(), self.spooled()), ([], ['s1.json']))
        self.assertNotIn('attempts": 1', json.dumps(self.job()))
        self.assertTrue(self.cli('--apply', draft, session='A').startswith('Saved:'))
        self.later()
        self.assertIn('SQLite', self.doc())
        self.assertIn('Friday', self.doc(name='docs/STATE.md'))

    def test_a_list_shown_while_the_call_runs_is_not_broken_either(self):
        c = self.one()
        self.reply(clear('Use SQLite for storage', "Let's use SQLite for storage"), sleep=4)
        data = {'hook_event_name': 'SessionEnd', 'session_id': 's1', 'transcript_path': c.path, 'cwd': self.proj}
        subprocess.run([sys.executable, CHATEND], input=json.dumps(data), env=self.env, text=True, check=True)
        while not self.calls():
            time.sleep(0.05)
        draft = self.waiting_list()
        self.settle()
        self.assertEqual((self.spooled(), 'SQLite' in self.doc()), (['s1.json'], False))
        self.assertTrue(self.cli('--apply', draft, session='A').startswith('Saved:'))

    def test_a_list_nobody_answers_holds_a_chat_for_a_day_at_most(self):
        self.waiting_list()
        for name in os.listdir(os.path.join(self.state, 'saves')):
            if name.endswith('.json'):
                path = os.path.join(self.state, 'saves', name)
                with open(path) as f:
                    rec = json.load(f)
                with open(path, 'w') as f:
                    json.dump({**rec, 'sealed': rec['sealed'] - chatend.LIST_WAIT - 1}, f)
        self.hook(self.one())
        self.assertIn('SQLite', self.doc())

    def test_the_users_unsaved_edits_are_not_committed(self):
        edited = DOC + '- Drop the mobile app. Why: half typed by hand\n'
        self.doc(edited)
        self.hook(self.one())
        self.assertEqual((self.doc(), self.spooled()), (edited, []))
        log = subprocess.run(['git', 'log', '--format=%s'], cwd=self.proj, env=self.env, capture_output=True, text=True).stdout
        self.assertEqual(log.split('\n'), ['start', ''])
        self.assertIn('Use SQLite for storage', self.queue())

    def test_a_job_file_that_is_no_job_does_not_hold_up_the_rest(self):
        spool = os.path.join(self.state, 'chatend', 'spool')
        os.makedirs(spool)
        for name, text in (('a', '[1]'), ('b', '"x"'), ('c', '{}'), ('d', '{"session": "d", "made": "x"}')):
            with open(os.path.join(spool, name + '.json'), 'w') as f:
                f.write(text)
        self.hook(self.one())
        self.assertIn('SQLite', self.doc())
        self.assertEqual(self.spooled(), [])

    def test_a_removed_worktree_is_logged(self):
        tree = os.path.join(self.tmp, 'tree')
        subprocess.run(['git', 'worktree', 'add', '-q', tree, '-b', 'feat'], cwd=self.proj, env=self.env, check=True)
        subprocess.run(['git', 'worktree', 'remove', tree], cwd=self.proj, env=self.env, check=True)
        self.hook(self.one(), cwd=tree)
        self.assertEqual((self.calls(), self.spooled()), ([], []))
        self.assertIn('"dropped"', self.log())

    def test_a_killed_chat_is_picked_up_at_the_next_start(self):
        dying = subprocess.Popen(['sleep', '60'])
        c = self.chat()
        self.hook(c, 'SessionStart', env={'CLAUDE_PID': str(dying.pid)})
        dying.kill()
        dying.wait()
        c.user("Let's use SQLite for storage.")
        self.reply(clear('Use SQLite for storage', "Let's use SQLite for storage"))
        self.later()
        self.assertIn('SQLite', self.doc())

    def test_a_chat_still_open_is_left_alone(self):
        c = self.chat()
        self.hook(c, 'SessionStart', env={'CLAUDE_PID': str(os.getpid())})
        c.user('use tabs')
        d = self.chat('later')
        self.hook(d, 'SessionStart', env={'CLAUDE_PID': str(os.getppid())})
        self.assertEqual(self.calls(), [])

    def test_the_same_process_starting_a_new_chat_ends_the_old_one(self):
        c = self.chat()
        pid = {'CLAUDE_PID': str(os.getpid())}
        self.hook(c, 'SessionStart', env=pid)
        c.user('use tabs')
        self.hook(self.chat('s2'), 'SessionStart', env=pid, source='clear')
        self.assertEqual(len(self.calls()), 1)


class Twice(Base):
    def test_a_decision_already_in_the_notes_or_queue_is_not_added(self):
        c = self.chat()
        c.user('Use Python, it is simple.')
        self.reply(clear('Use Python', 'Use Python'))
        self.hook(c)
        self.assertEqual(self.doc(), DOC)
        self.cli('--ask', self.proj, 'assumed', 'Use Redis as the cache')
        d = self.chat('s2')
        d.user('use Redis as the cache')
        self.reply(clear('Use Redis as the cache', 'use Redis as the cache'),
                   {'kind': 'unclear', 'what': 'Use Redis as the cache', 'quote': 'use Redis'})
        self.hook(d)
        self.assertEqual(self.doc(), DOC)
        self.assertEqual(self.queue().count('Redis'), 1)

    def test_what_is_only_like_a_note_is_queued_not_dropped(self):
        state = f'# State\n\n{project.MARKERS["docs/STATE.md"]}\n\n## Open\n- '
        for n, (old, new) in enumerate((
                ('Use REST instead of GraphQL for the api', 'Use GraphQL instead of REST for the api'),
                ('Use C for the parser', 'Use C++ for the parser'),
                ('Keep pages < 200 ms', 'Keep pages > 200 ms'),
                ('Use React with Vue', 'Use React and Vue'),
                ('Use Postgres in production and SQLite in tests', 'Use SQLite in production'),
                ('Use Postgres in production and SQLite in tests', 'Use SQLite'),
                (None, 'Use Postgres for the database'))):
            with self.subTest(new=new):
                if old:
                    self.doc(DOC + f'- {old}. Why: x. (you, 2026-01-01)\n')
                else:
                    self.doc(state + 'Pick Postgres or MySQL for the database\n', 'docs/STATE.md')
                self.save()
                before = self.doc()
                c = self.chat(f'n{n}')
                c.user(new)
                self.reply(clear(new, new))
                self.hook(c)
                self.assertEqual(self.doc(), before)
                self.assertRegex(self.queue(), rf'(Clash|Assumed): {re.escape(new)}[.,]')
        self.assertNotIn('Pick Postgres', self.calls()[-1]['stdin'])  # an open question is not told to the model as recorded

    def test_a_clash_the_model_names_wins_over_a_repeat(self):
        c = self.chat()
        c.user('Use Python')
        self.reply(clear('Use Python', 'Use Python', clashes='Write it all in Go'))
        self.hook(c)
        self.assertIn('Use Python, against', self.queue())

    def test_a_worker_that_died_with_a_draft_does_not_record_twice(self):
        draft = self.cli('--draft', self.proj, 'docs/PROJECT.md', '--record', session='s1').split('\n')[0][len('draft: '):]
        with open(os.path.join(draft, 'new', 'docs', 'PROJECT.md'), 'a') as f:
            f.write('- Use SQLite for storage. Why: said in chat. (you, 2026-01-02)\n- Not said by anyone.\n')
        for name in os.listdir(os.path.join(self.state, 'saves')):
            if name.endswith('.json'):
                path = os.path.join(self.state, 'saves', name)
                with open(path) as f:
                    rec = json.load(f)
                with open(path, 'w') as f:
                    json.dump({**rec, 'made': rec['made'] - chatend.STALE_DRAFT - 1}, f)
        c = self.chat()
        c.user("Let's use SQLite for storage.")
        self.reply(clear('Use SQLite for storage', "Let's use SQLite for storage"))
        self.hook(c)
        self.assertEqual(self.doc().count('SQLite'), 1)
        self.assertNotIn('Not said', self.doc())

    def test_an_item_the_queue_refuses_does_not_lose_the_others(self):
        c = self.chat()
        c.user("Keep the \u201990s look for the users\u2019 page. Let's use SQLite for storage.")
        self.reply({'kind': 'unclear', 'what': 'Keep the \u201990s look for the users\u2019 page', 'quote': 'look for the users'},
                   clear('Use SQLite for storage', "Let's use SQLite for storage"))
        self.hook(c)
        self.assertIn('Use SQLite for storage', self.doc())
        self.assertIn('90s look for the users page', self.queue())
        self.assertEqual(self.spooled(), [])

    def test_a_queue_that_cannot_be_read_only_delays_the_chat(self):
        path = project_queue(self)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        c = self.chat()
        c.user("Let's use SQLite for storage. Maybe Redis.")
        self.reply({'kind': 'unclear', 'what': 'Maybe Redis', 'quote': 'Maybe Redis'},
                   clear('Use SQLite for storage', "Let's use SQLite for storage"), sleep=2)
        data = {'hook_event_name': 'SessionEnd', 'session_id': 's1', 'transcript_path': c.path, 'cwd': self.proj}
        subprocess.run([sys.executable, CHATEND], input=json.dumps(data), env=self.env, text=True, check=True)
        while not self.calls():
            time.sleep(0.05)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as f:
            f.write('{')
        self.settle()
        self.assertEqual(self.spooled(), ['s1.json'])
        os.remove(path)
        self.job(next=0)
        self.later()
        self.assertEqual((self.doc().count('SQLite'), self.spooled()), (1, []))
        self.assertIn('Maybe Redis', self.queue())

    def test_a_clash_with_a_recorded_decision_is_queued(self):
        c = self.chat()
        c.user('Switch to Go instead.')
        self.reply(clear('Use Go', 'Switch to Go instead', clashes='Use Python'))
        self.hook(c)
        self.assertEqual(self.doc(), DOC)
        self.assertIn('Clash', self.queue())

    def test_the_opposite_or_a_swapped_choice_is_a_clash_the_model_missed(self):
        for n, (old, new) in enumerate((('Use Redis as the cache', 'Do not use Redis as the cache'),
                                        ('Use Redis as the shared cache', 'Use Memcached as the shared cache'))):
            with self.subTest(new=new):
                self.doc(DOC + f'- {old}. Why: x. (you, 2026-01-01)\n')
                before = self.doc()
                c = self.chat(f'n{n}')
                c.user(new)
                self.reply(clear(new, new))
                self.hook(c)
                self.assertEqual(self.doc(), before)
                self.assertIn(f'{new}, against the recorded {old}', self.queue())

    def test_the_model_sees_the_recorded_lines_the_chat_touches(self):
        self.doc(DOC + ''.join(f'- Rule {n} about filler number {n}. Why: x. (you, 2026-01-01)\n' for n in range(60))
                 + '- Use Redis as the cache. Why: x. (you, 2026-01-01)\n')
        c = self.chat()
        c.user('I want Memcached as the cache')
        self.hook(c)
        self.assertIn('Use Redis as the cache', self.calls()[0]['stdin'])

    def test_a_record_that_is_refused_goes_to_the_queue(self):
        self.doc(DOC + '- Keep it short. ' + 'x' * 5900 + ' (you, 2026-01-01)\n')
        subprocess.run(['git', 'commit', '-qam', 'long'], cwd=self.proj, env=self.env, check=True)
        before = self.doc()
        c = self.chat()
        c.user("Let's use SQLite for storage.")
        self.reply(clear('Use SQLite for storage', "Let's use SQLite for storage"))
        self.hook(c)
        self.assertEqual(self.doc(), before)
        self.assertIn('Use SQLite for storage', self.queue())


    def full(self, spare):
        """Notes with this many characters left under the limit."""
        self.doc(DOC + '- Keep it short. ' + 'x' * (6000 - spare - len(DOC) - 17) + '\n')
        subprocess.run(['git', 'commit', '-qam', 'long'], cwd=self.proj, env=self.env, check=True)

    def test_a_decision_over_the_limit_is_queued_once_and_not_retried(self):
        self.full(76)
        before = self.doc()
        c = self.chat()
        c.user("Let's use SQLite for the storage of every report.")
        self.reply(clear('Use SQLite for the storage of every report', "Let's use SQLite for the storage of every report"))
        for _ in range(3):
            self.hook(c)
        self.assertEqual((self.doc(), self.spooled(), len(self.calls())), (before, [], 1))
        self.assertEqual(self.queue().count('SQLite'), 1)

    def test_a_record_that_git_refuses_goes_to_the_queue(self):
        hook = os.path.join(self.proj, '.git', 'hooks', 'pre-commit')
        os.makedirs(os.path.dirname(hook), exist_ok=True)
        with open(hook, 'w') as f:
            f.write('#!/bin/sh\nexit 1\n')
        os.chmod(hook, 0o755)
        c = self.chat()
        c.user("Let's use SQLite for storage.")
        self.reply(clear('Use SQLite for storage', "Let's use SQLite for storage"))
        self.hook(c)
        self.assertEqual((self.doc(), self.spooled()), (DOC, []))
        self.assertIn('Use SQLite for storage', self.queue())

    def test_a_long_clash_still_fits_the_queue(self):
        old = 'Use Redis ' + 'as the shared cache of the api server ' * 4
        self.doc(DOC + f'- {old.strip()}. Why: x. (you, 2026-01-01)\n')
        c = self.chat()
        c.user('drop it')
        self.reply(clear('Drop ' + 'the shared cache of the api server ' * 5, 'drop it', clashes=old))
        self.hook(c)
        self.assertIn('Clash', self.queue())
        self.assertEqual(self.spooled(), [])


class Batches(Base):
    def test_long_chats_are_split_not_dropped(self):
        c = self.chat()
        for n in range(12):
            c.user(f'message{n} ' + 'word ' * 200)
        self.hook(c)
        sent = ''.join(x['stdin'] for x in self.calls())
        self.assertGreater(len(self.calls()), 1)
        for n in range(12):
            self.assertIn(f'message{n} ', sent)
        self.assertTrue(all(len(x['stdin']) < 9000 for x in self.calls()))

    SQLITE = clear('Use SQLite for storage', "Let's use SQLite for storage")
    TAILWIND = clear('Use Tailwind for styling', "Let's use Tailwind for styling")

    def long(self, fill, last="Let's use Tailwind for styling.", first="Let's use SQLite for storage."):
        c = self.chat()
        c.user(first)
        for n in range(fill):
            c.user(f'message{n} ' + 'word ' * 560)
        c.user(last)
        return c

    def test_what_comes_after_the_fourth_call_is_read_later(self):
        c = self.long(9)
        self.reply(self.SQLITE, self.TAILWIND, heard=True)
        self.hook(c)
        self.assertEqual((len(self.calls()), self.spooled(), self.doc()), (chatend.BATCHES, ['s1.json'], DOC))
        self.assertIn('Assumed: Use SQLite for storage', self.queue())  # the end is not read yet: it may be taken back there
        self.later()
        self.assertIn('Use Tailwind for styling', self.doc())
        self.assertEqual(self.spooled(), [])

    def test_one_very_long_message_is_read_to_its_end(self):
        c = self.long(0, first='word ' * 5000)
        self.reply(self.TAILWIND, heard=True)
        self.hook(c)
        for _ in range(3):
            self.later()
        self.assertIn('Use Tailwind for styling', self.doc())
        self.assertEqual(self.spooled(), [])

    def test_a_second_call_that_fails_loses_nothing(self):
        c = self.long(3)
        self.reply(self.SQLITE, self.TAILWIND, heard=True, fail_calls=[2])
        self.hook(c)
        self.assertEqual(self.doc(), DOC)
        self.job(next=0)
        self.later()
        for what in ('SQLite', 'Tailwind'):
            self.assertEqual(self.doc().count(what), 1)

    def test_a_message_typed_while_the_worker_ran_is_read(self):
        c = self.chat()
        c.user("Let's use SQLite for storage.")
        self.reply(self.SQLITE, self.TAILWIND, heard=True, sleep=2)
        data = {'hook_event_name': 'SessionEnd', 'session_id': 's1', 'transcript_path': c.path, 'cwd': self.proj}
        subprocess.run([sys.executable, CHATEND], input=json.dumps(data), env=self.env, text=True, check=True)
        while not self.calls():
            time.sleep(0.05)
        c.add({'type': 'user', 'origin': {'kind': 'human'}, 'message': {'content': "Let's use Tailwind for styling."}}, at=time.time())
        self.settle()
        self.hook(c)
        self.assertIn('SQLite', self.doc())
        self.assertIn('Tailwind', self.doc())

    def test_a_chat_opened_again_while_the_worker_ran_waits_for_its_end(self):
        c = self.chat()
        c.user("Let's use SQLite for storage.")
        self.reply(self.SQLITE, heard=True, sleep=3)
        data = {'hook_event_name': 'SessionEnd', 'session_id': 's1', 'transcript_path': c.path, 'cwd': self.proj}
        subprocess.run([sys.executable, CHATEND], input=json.dumps(data), env=self.env, text=True, check=True)
        while not self.calls():
            time.sleep(0.05)
        self.hook(c, 'SessionStart', env={'CLAUDE_PID': str(os.getpid())}, source='resume')
        self.assertEqual((self.doc(), self.spooled()), (DOC, ['s1.json']))
        self.hook(c)
        self.assertEqual((self.doc().count('SQLite'), self.spooled()), (1, []))

    def test_a_record_made_in_the_chat_does_not_hide_its_other_decisions(self):
        c = self.chat()
        c.user("Let's use Tailwind for styling.")
        c.user("Let's use SQLite for storage.")
        draft = self.cli('--draft', self.proj, 'docs/PROJECT.md', '--record', session='s1').split('\n')[0][len('draft: '):]
        with open(os.path.join(draft, 'new', 'docs', 'PROJECT.md'), 'a') as f:
            f.write('- Use SQLite for storage. Why: simple. (you, 2026-01-02)\n')
        self.assertIn('Recorded:', self.cli('--record', draft, 'Record storage', session='s1'))
        self.reply(self.SQLITE, self.TAILWIND, heard=True)
        self.hook(c)
        self.assertIn('Use Tailwind for styling', self.doc())
        self.assertEqual(self.doc().count('SQLite'), 1)
        self.assertIn('No items', self.queue())

    def test_a_decision_reversed_later_in_the_chat_is_queued(self):
        postgres = clear('Use Postgres for storage', "Let's use Postgres for storage")
        for n, (last, new) in enumerate((
                ('Switch the storage to MySQL, the host only has that.', clear('Switch the storage to MySQL', 'Switch the storage to MySQL')),
                ("Let's go with MySQL, the host only has that.", clear('Go with MySQL', "Let's go with MySQL", clashes='Use Postgres for storage')))):
            for fill in (0, 3):  # in one call, and in a later one
                with self.subTest(last=last, fill=fill):
                    c = self.chat(f'r{n}{fill}')
                    c.user("Let's use Postgres for storage.")
                    for k in range(fill):
                        c.user(f'message{k} ' + 'word ' * 560)
                    c.user(last)
                    self.reply(postgres, new, heard=True)
                    self.hook(c)
                    self.assertNotIn('Postgres', self.doc())
                    self.assertIn('Assumed: Use Postgres for storage', self.queue())
                    self.assertTrue('MySQL' in self.doc() or 'MySQL' in self.queue())
                    if fill:
                        self.assertIn('Use Postgres for storage', self.calls()[-1]['stdin'])  # so the model can name the clash
                    self.doc(DOC)
                    subprocess.run(['git', 'commit', '-qam', 'back'], cwd=self.proj, env=self.env)


if __name__ == '__main__':
    unittest.main()
