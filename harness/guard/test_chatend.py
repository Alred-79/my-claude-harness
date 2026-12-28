"""Tests for chatend.py: record what the user decided when a chat ends. The model is a fake `claude` on PATH."""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
CHATEND = os.path.join(HERE, 'chatend.py')
PROJECT = os.path.join(HERE, 'project.py')
sys.path.insert(0, HERE)
import chatend

FAKE = '''#!/usr/bin/env python3
import json, os, sys
d = os.environ['FAKE_DIR']
with open(os.path.join(d, 'calls'), 'a') as f:
    f.write(json.dumps({'argv': sys.argv[1:], 'stdin': sys.stdin.read(),
                        'marker': os.environ.get('CLAUDE_CHATEND'), 'unattended': os.environ.get('CLAUDE_UNATTENDED'),
                        'session': os.environ.get('CLAUDE_CODE_SESSION_ID')}) + '\\n')
reply = json.load(open(os.path.join(d, 'reply')))
if reply.get('fail'):
    sys.exit(1)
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
                        CLAUDE_CODE_SESSION_ATTENDED='1', HOME=self.tmp, CLAUDE_CONFIG_DIR=os.path.join(self.tmp, 'cfg'),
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

    def reply(self, *items, fail=False):
        with open(os.path.join(self.tmp, 'reply'), 'w') as f:
            json.dump({'items': list(items), 'fail': fail}, f)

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
    def run_one(self, item, *turns):
        c = self.chat()
        for who, text in turns:
            getattr(c, who)(text)
        self.reply(item)
        self.hook(c)
        self.assertEqual(self.doc(), DOC, 'must not be recorded')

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
                # doubted or taken back
                (redis, 'use Redis as the cache', ('user', 'use Redis as the cache. hmm, not sure')),
                (redis, 'use Redis as the cache', ('user', 'use Redis as the cache'), ('claude', 'Ok.'), ('user', 'never mind that')),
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
                m = {'text': answer, 'question': 'Use Redis or Memcached as the cache?', 'before': ''}
                self.assertFalse(chatend.decided('Use Redis as the cache', answer, m))

    def verdict(self, what, quote, *turns):
        c = self.chat(f's{time.time_ns()}')
        for who, text in turns:
            getattr(c, who)(text)
        found = chatend.messages(c.path)
        m = chatend.backing(quote, found)
        return chatend.decided(what, quote, m, found[found.index(m) + 1:])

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
        self.reply(clear('Use SQLite for storage', "Let's use SQLite for storage"))
        return c

    def later(self):
        """Another chat of the project starts."""
        d = self.chat('later')
        self.hook(d, 'SessionStart', env={'CLAUDE_PID': str(os.getpid())})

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

    def test_a_failed_call_is_retried_three_times_at_most(self):
        c = self.one()
        self.reply(fail=True)
        self.hook(c)
        for _ in range(5):
            self.later()
        self.assertEqual(len(self.calls()), 3)
        self.assertEqual(self.spooled(), [])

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


if __name__ == '__main__':
    unittest.main()
