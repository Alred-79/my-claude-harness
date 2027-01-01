"""The slow burn warning (slowburn.py): /agentview's line and the one note a chat gets. Transcripts are made up."""
import contextlib, datetime, io, json, os, shutil, sys, tempfile, time, unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import agentview, burst, context, guard, lock, pause, route, slowburn, usage, wrapup

HOUR, MIN = 3600, 60
BIG = 3_000_000     # output tokens of one opus reply: about $60 of list price, above SPENT


def iso(at):
    return datetime.datetime.fromtimestamp(at, datetime.timezone.utc).isoformat().replace('+00:00', 'Z')


def said(text, at, **more):
    """A message the user typed in VS Code."""
    entry = {'type': 'user', 'timestamp': iso(at), 'entrypoint': 'claude-vscode', 'origin': {'kind': 'human'},
             'promptSource': 'sdk', 'turnOrigin': 'human', 'message': {'role': 'user', 'content': [{'type': 'text', 'text': text}]}}
    entry.update(more)
    return {k: v for k, v in entry.items() if v is not None}


def other(text, at, **more):
    """A user entry nobody typed: no origin unless given."""
    return said(text, at, **{'origin': None, 'promptSource': None, 'turnOrigin': None,
                             'message': {'role': 'user', 'content': text}, **more})


def reply(at, out, mid=None):
    return {'type': 'assistant', 'timestamp': iso(at), 'message': {'id': mid or f'm{at}{out}', 'model': 'claude-opus-5-6',
            'role': 'assistant', 'usage': {'input_tokens': 10, 'output_tokens': out}, 'content': []}}


def queued(text, at, kind='human', mode='prompt'):
    return {'type': 'attachment', 'timestamp': iso(at),
            'attachment': {'type': 'queued_command', 'prompt': text, 'origin': {'kind': kind}, 'commandMode': mode}}


def result(at, shown, content='ok'):
    return {'type': 'user', 'timestamp': iso(at), 'toolUseResult': shown,
            'message': {'role': 'user', 'content': [{'type': 'tool_result', 'tool_use_id': 't', 'content': content}]}}


class Base(unittest.TestCase):
    def setUp(self):
        self.now = float(int(time.time()))   # a fraction can round 3h down to 2h59
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root)
        self.own_guard_folders()

    def own_guard_folders(self):
        """Guard state in a new folder per test, so the live one is never read or cleared. Modules cache the path at import."""
        top = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, top)
        state, queue, locks = (os.path.join(top, name) for name in ('state', 'queue', 'locks'))
        os.makedirs(state)
        patches = [mock.patch.dict(os.environ, CLAUDE_GUARD_STATE=state, CLAUDE_GUARD_QUEUE=queue, CLAUDE_LOCK_DIR=locks),
                   mock.patch.object(usage, 'CACHE', os.path.join(state, 'usage.json')),
                   mock.patch.object(lock, 'LOCKS', locks),
                   *(mock.patch.object(module, 'STATE', state) for module in (usage, pause, route, context, wrapup))]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def chat(self, entries, sid='abcd1234', last=None):
        folder = os.path.join(self.root, '-made-up')
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, f'{sid}.jsonl')
        self.write(path, entries, last)
        return path

    def write(self, path, entries, last=None):
        with open(path, 'w') as f:
            f.writelines(json.dumps(e) + '\n' for e in entries)
        if last is None:
            last = max(datetime.datetime.fromisoformat(e['timestamp'].replace('Z', '+00:00')).timestamp() for e in entries)
        os.utime(path, (last, last))

    def agents(self, chat, count, at, out=10):
        folder = os.path.join(chat[:-len('.jsonl')], 'subagents')
        os.makedirs(folder, exist_ok=True)
        for n in range(count):
            self.write(os.path.join(folder, f'agent-a{n}.jsonl'), [other('task', at, isSidechain=True), reply(at, out, f's{n}')])

    def spender(self, *after, typed_ago=3 * HOUR, out=BIG):
        """Typed `typed_ago` ago, spent since, last reply a minute ago."""
        return self.chat([said('please go', self.now - typed_ago), *after, reply(self.now - MIN, out)], last=self.now - MIN)

    def flag(self, path, **more):
        return slowburn.evaluate(path, self.now, **more)

    def screen(self):
        return agentview.screen(self.now, usage.STATE, self.root)


class R15Warns(Base):
    def test_r15_quiet_spender(self):
        found = self.flag(self.spender())
        self.assertAlmostEqual(found.since, self.now - 3 * HOUR, delta=1)
        self.assertGreaterEqual(found.cost, slowburn.SPENT)

    def test_r15_on_course_to_spend_a_lot(self):
        path = self.chat([said('go', self.now - slowburn.LONG - 30 * MIN), reply(self.now - 5 * MIN, 1_500_000)])
        found = self.flag(path)
        self.assertLess(found.cost, slowburn.SPENT)
        self.assertGreaterEqual(found.ahead, slowburn.PROJECTED)

    def test_r15_many_agents_started(self):
        path = self.spender(out=10)
        self.agents(path, slowburn.MANY, self.now - HOUR)
        self.assertEqual(self.flag(path).agents, slowburn.MANY)

    def test_r15_screen_line_for_a_chat_with_no_agent_row(self):
        self.spender()
        out = self.screen()
        self.assertIn('Warnings\n! ?#abcd  Unattended 3h: 3.0M tokens', out)

    def test_r15_screen_gives_about_a_share_when_the_week_is_known(self):
        self.spender()
        self.chat([reply(self.now - MIN, BIG, 'elsewhere')], sid='eeee0000')
        with open(usage.CACHE, 'w') as f:
            json.dump({'at': self.now, 'week': {'pct': 10, 'resets_at': self.now + 3 * 86400}}, f)
        out = self.screen()
        self.assertIn('Unattended 3h: about 5% of the week', out)
        self.assertIn('on course for', out)

    def test_r19_no_share_for_a_stretch_older_than_the_week(self):
        self.spender()
        with open(usage.CACHE, 'w') as f:   # this week's window began two hours ago, after the last typed message
            json.dump({'at': self.now, 'week': {'pct': 10, 'resets_at': self.now + 7 * 86400 - 2 * HOUR}}, f)
        out = self.screen()
        self.assertIn('3.0M tokens', out)
        self.assertNotIn('of the week', out)

    def test_r15_projection_is_bounded_when_the_reset_is_days_away(self):
        self.spender()
        with open(usage.CACHE, 'w') as f:
            json.dump({'at': self.now, 'week': {'pct': 10, 'resets_at': self.now + 6 * 86400}}, f)
        out = self.screen()
        self.assertIn('in the next 4h', out)
        self.assertNotIn('by the reset', out)


    def test_r19_share_is_about_under_or_over(self):
        self.assertEqual([slowburn.share(40, cost, 100) for cost in (1, 50, 250, 400)],
                         ['under 1%', 'about 20%', 'about 100%', 'over 100%'])


class R16Silent(Base):
    def test_r16_attended(self):
        self.assertIsNone(self.flag(self.spender(typed_ago=10 * MIN)))

    def test_r16_short_run(self):
        self.assertIsNone(self.flag(self.spender(typed_ago=slowburn.LONG - MIN)))

    def test_r16_little_spent(self):
        self.assertIsNone(self.flag(self.spender(out=100)))

    def finished(self):
        return self.chat([said('go', self.now - 6 * HOUR), reply(self.now - 3 * HOUR, BIG)])

    def test_r16_finished_chat(self):
        path = self.finished()
        self.assertIsNone(self.flag(path))
        self.assertNotIn('Unattended', self.screen())

    def test_r16_quiet_chat_with_a_running_agent_is_not_finished(self):
        self.assertIsNotNone(self.flag(self.finished(), running=True))

    def test_r16_a_working_agent_keeps_a_quiet_chat_going(self):
        path = self.finished()
        self.agents(path, 1, self.now - MIN)
        self.assertIsNotNone(self.flag(path))

    def reopen(self, path):
        """Rows Claude Code appends with no timestamp. They move the file time only."""
        with open(path, 'a') as f:
            for entry in ({'type': 'last-prompt', 'lastPrompt': 'x'}, {'type': 'mode', 'mode': 'normal'}, {'type': 'cost-state'}):
                f.write(json.dumps(entry) + '\n')
        os.utime(path, (self.now - MIN, self.now - MIN))

    def test_r16_finished_chat_with_rows_that_have_no_time(self):
        path = self.finished()
        self.reopen(path)
        self.assertIsNone(self.flag(path))
        self.assertNotIn('Unattended', self.screen())

    def test_r16_finished_agent_log_with_rows_that_have_no_time(self):
        path = self.finished()
        self.agents(path, 1, self.now - 3 * HOUR)
        self.reopen(os.path.join(path[:-len('.jsonl')], 'subagents', 'agent-a0.jsonl'))
        self.assertIsNone(self.flag(path))


class R17WhatStartsAStretch(Base):
    def since(self, entry):
        return self.flag(self.spender(entry)).since

    def stays(self, entry):
        self.assertAlmostEqual(self.since(entry), self.now - 3 * HOUR, delta=1)

    def resets(self, entry):
        self.assertIsNone(self.flag(self.spender(entry)))

    def test_r17_task_notification(self):
        self.stays(other('<task-notification>x</task-notification>', self.now - MIN * 5,
                         origin={'kind': 'task-notification'}, promptSource='system'))

    def test_r17_hook_feedback(self):
        self.stays(other('Stop hook feedback:\nmade up', self.now - 5 * MIN, isMeta=True))

    def test_r17_cross_session_message(self):
        self.stays(other('Another Claude session sent a message: hi', self.now - 5 * MIN, origin={'kind': 'peer'},
                         promptSource='system', isMeta=True))

    def test_r17_cross_session_message_queued(self):
        self.stays(queued('<cross-session-message>hi</cross-session-message>', self.now - 5 * MIN, kind='peer'))

    def test_r17_tool_loaded(self):
        self.stays(other('Tool loaded.', self.now - 5 * MIN))

    def test_r17_cq_follow_up_or_other_program_prompt(self):
        self.stays(other('You are running unattended from the job queue.', self.now - 5 * MIN, promptSource='sdk',
                         turnOrigin='sdk'))

    def test_r17_headless_run(self):
        path = self.chat([other('do it', self.now - 3 * HOUR, entrypoint='sdk-cli', promptSource='sdk', turnOrigin='sdk'),
                          reply(self.now - MIN, BIG)])
        self.assertIsNone(self.flag(path))

    def test_r17_hand_back(self):
        self.stays(other('Another Claude session sent a message: done', self.now - 5 * MIN,
                         origin={'kind': 'peer', 'handback': {'a': 1}}, promptSource='system', isMeta=True))

    def test_r17_auto_continuation(self):
        self.stays(other('carry on', self.now - 5 * MIN, origin={'kind': 'auto-continuation'}, isMeta=True))

    def test_r17_compaction_summary(self):
        self.stays(other('This session is being continued', self.now - 5 * MIN, isCompactSummary=True))

    def test_r17_command_output(self):
        self.stays(other('<local-command-stdout>ok</local-command-stdout>', self.now - 5 * MIN))

    def test_r17_typed_in_the_terminal(self):
        self.resets(said('more', self.now - 5 * MIN, entrypoint='cli', promptSource='typed',
                         message={'role': 'user', 'content': 'more'}))

    def test_r17_queued_while_working(self):
        self.resets(queued('also this', self.now - 5 * MIN))

    def test_r17_slash_command(self):
        self.resets(other('<command-message>quick</command-message><command-name>/quick</command-name>', self.now - 5 * MIN))

    def test_r17_answered_question(self):
        self.resets(result(self.now - 5 * MIN, {'questions': [], 'answers': {'q': 'a'}}))

    def test_r17_a_question_that_timed_out(self):
        self.stays(result(self.now - 5 * MIN, {'questions': [], 'answers': {}, 'afkTimeoutMs': 60000}))

    def test_r17_the_harness_refusing_an_agent_under_quick(self):
        deny = 'The user asked for quick (/quick or "quick question"): do this yourself, without subagents.'
        row = result(self.now - 5 * MIN, 'Error: ' + deny, deny)
        self.stays(dict(row, toolDenialKind='permission-rule'))

    def test_r17_approved_plan(self):
        self.resets(result(self.now - 5 * MIN, {'plan': 'x', 'isAgent': False, 'filePath': '/made/up/p.md'}))

    def test_r17_plan_of_an_agent(self):
        self.stays(result(self.now - 5 * MIN, {'plan': 'x', 'isAgent': True, 'filePath': '/made/up/p.md'}))

    def test_r17_refused_tool_with_feedback(self):
        self.resets(result(self.now - 5 * MIN, 'User rejected tool use', 'rejected. To tell you how to proceed, the user said:\nno'))

    def test_r17_refused_tool_without_feedback(self):
        self.stays(result(self.now - 5 * MIN, 'User rejected tool use', "The user doesn't want to proceed. STOP"))

    def test_r17_ordinary_tool_result(self):
        self.stays(result(self.now - 5 * MIN, {'stdout': 'the user said'}, 'the user said'))


class NoteBase(Base):
    def setUp(self):
        super().setUp()
        patch = mock.patch.object(burst, 'unattended', return_value=False)
        patch.start()
        self.addCleanup(patch.stop)
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop('CLAUDE_UNATTENDED', None)

    def note(self, path, later=0, **more):
        hook = {'session_id': 'abcd1234', 'transcript_path': path, 'hook_event_name': 'PostToolUse', **more}
        with mock.patch('time.time', return_value=self.now + later):
            return slowburn.note(hook)


class R18Note(NoteBase):
    def test_r18_one_note_per_stretch(self):
        path = self.spender()
        first = self.note(path)
        self.assertIn('last ask', first)
        self.assertIn('wrap-up', first)
        self.assertEqual(self.note(path, later=slowburn.CHECK_EVERY + 1), '')

    def test_r18_one_note_when_tool_calls_run_at_once(self):
        path = self.spender()
        with mock.patch.object(burst, 'read', return_value=None):   # both read the state before either wrote it
            self.assertEqual([bool(self.note(path)), bool(self.note(path))], [True, False])

    def test_r18_counts_one_agent_as_one(self):
        path = self.spender()
        self.agents(path, 1, self.now - HOUR)
        self.assertIn('1 agent started', self.note(path))

    def test_r18_throttled(self):
        path = self.spender(out=10)
        self.assertEqual(self.note(path), '')
        self.spender()
        self.assertEqual(self.note(path, later=slowburn.CHECK_EVERY - 1), '')
        self.assertTrue(self.note(path, later=slowburn.CHECK_EVERY + 1))

    def test_r18_typing_resets(self):
        self.assertTrue(self.note(self.spender()))
        path = self.spender(typed_ago=2 * HOUR)
        self.assertTrue(self.note(path, later=slowburn.CHECK_EVERY + 1))

    def test_r18_not_for_a_subagent_or_a_queued_run(self):
        path = self.spender()
        self.assertEqual(self.note(path, agent_id='a1'), '')
        os.environ['CLAUDE_UNATTENDED'] = '1'
        self.assertEqual(self.note(path), '')

    def test_r18_not_for_a_headless_run(self):
        with mock.patch.object(burst, 'unattended', return_value=True):
            self.assertEqual(self.note(self.spender()), '')

    def test_r18_the_hook_adds_the_note_and_blocks_nothing(self):
        payload = json.dumps({'session_id': 'abcd1234', 'transcript_path': self.spender(), 'hook_event_name': 'PostToolUse',
                              'tool_name': 'Read', 'tool_input': {}})
        printed = io.StringIO()
        with mock.patch.object(sys, 'stdin', io.StringIO(payload)), mock.patch.object(usage, 'refresh_in_background'), \
                contextlib.redirect_stdout(printed):
            guard.main()
        out = json.loads(printed.getvalue())
        self.assertIn('last ask', out['hookSpecificOutput']['additionalContext'])
        self.assertEqual(set(out), {'hookSpecificOutput'})
        self.assertNotIn('permissionDecision', out['hookSpecificOutput'])


class LinesBack(Base):
    def test_lines_back_is_the_split_reversed_at_any_block_size(self):
        path = os.path.join(self.root, 'lines')
        for data in (b'', b'\n', b'a', b'a\n', b'\n\nab\n', b'one\n' + b'x' * 40 + b'\ntwo'):
            with open(path, 'wb') as f:
                f.write(data)
            for block in (1, 3, 4, 100):
                with mock.patch.object(slowburn, 'BLOCK', block):
                    self.assertEqual(list(slowburn.lines_back(path)), data.split(b'\n')[::-1], (data, block))


class R19FailsOpen(NoteBase):
    def test_r19_missing_transcript(self):
        path = os.path.join(self.root, 'none.jsonl')
        self.assertIsNone(self.flag(path))
        self.assertEqual(self.note(path), '')
        self.assertEqual(self.note(None, later=HOUR), '')

    def test_r19_broken_transcript(self):
        path = self.spender()
        with open(path, 'wb') as f:
            f.write(b'\x00\xff{"type":"user"\n["user"]\n"user"\n{"type":"user","message":3}\n')
        self.assertIsNone(self.flag(path))
        self.assertNotIn('Unattended', self.screen())

    def test_r19_unreadable_transcript_on_the_screen(self):
        os.mkfifo(os.path.join(os.path.dirname(self.spender()), 'ffff0000.jsonl'))
        self.assertIn('Unattended', self.screen())

    def test_r19_corrupt_state(self):
        path = self.spender()
        for text in ('{', '[1]', '{"at": "x", "told": []}'):
            with open(burst.state_file('slow-abcd1234.json'), 'w') as f:
                f.write(text)
            for mark in os.listdir(usage.STATE):   # each case is a stretch not yet noted
                if mark.endswith('.told'):
                    os.remove(os.path.join(usage.STATE, mark))
            self.assertTrue(self.note(path), text)

    def test_r19_no_week_scan_when_nothing_is_flagged(self):
        self.spender(typed_ago=10 * MIN)
        with open(usage.CACHE, 'w') as f:
            json.dump({'at': self.now, 'week': {'pct': 10, 'resets_at': self.now + 3 * 86400}}, f)
        with mock.patch.object(slowburn, 'window_cost') as scanned:
            self.screen()
        scanned.assert_not_called()


if __name__ == '__main__':
    unittest.main()
