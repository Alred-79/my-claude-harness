"""Waking a chat after the window resets, and typed replies."""
import contextlib, datetime, io, json, os, tempfile, time, unittest, unittest.mock, zoneinfo
from testkit import TMP, data, pre, run_hooks, Chat, local_zone, shown, usage, guard, burst, route, agentview, pause


class ResetNote(Chat):
    """The word a chat gets once the limit it was warned about has reset."""
    def test_it_comes_once_after_the_reset(self):
        self.used(91)
        self.assertIn('Keep the reserve', self.told())
        self.assertEqual([self.told(), self.prompt()], ['', ''])
        self.reset()
        self.assertEqual(self.told(sid='other'), '')
        told = self.told()
        for text in ('5-hour limit has reset', 'no longer applies', 'Carry on with the unfinished work'):
            self.assertIn(text, told)
        self.assertNotIn('weekly', told)
        self.assertEqual([self.told(), self.prompt(), self.notes()], ['', '', []])

    def test_a_prompt_or_a_workers_report_brings_it_too(self):
        for text in ('go on', '<task-notification>done</task-notification>', '/quick go on'):
            self.used(91, end=time.time() + 3600 + len(text))
            self.told()
            self.reset()
            self.assertIn('5-hour limit has reset', self.prompt(text))

    def test_a_refused_spawn_and_a_stop_leave_a_record(self):
        self.used(91)
        self.guard('PreToolUse', 'Agent')
        self.assertEqual(self.notes(), ['note-chat-main.json'])
        self.used(95, 98)   # at the weekly hard mark a subagent is stopped, not held (usage-hold R6)
        self.stop(agent_id='w1')
        self.assertEqual(self.notes(), ['note-chat-main.json', 'note-chat-w1.json'])
        self.reset()
        self.assertIn('have reset', self.told(agent_id='w1'))   # each agent hears it for itself, for both limits it noted
        self.assertIn('has reset', self.told())

    def test_it_waits_for_every_limit_that_was_noted(self):
        self.used(91)
        self.told()
        self.used(91, 97)
        self.guard('PreToolUse', 'Agent')
        self.assertEqual(set(burst.read('note-chat-main.json')['limits']), {'session', 'week'})
        self.used(5, 97, time.time() + 18_000)
        self.assertIn('weekly usage is at 97%', self.told())    # the week's own first note
        self.assertEqual(self.told(), '')
        self.assertRegex(self.prompt(), r'^The job auto-chat-\S+ is cancelled: [^.]*\.$')   # the refusal had queued it (W6)
        self.assertEqual([self.told(), self.prompt()], ['', ''])
        note = burst.read('note-chat-main.json')
        note['limits']['week'] = time.time() - 1
        burst.write('note-chat-main.json', note)
        self.used(90, 1)                                        # both have reset, but one is full again
        self.assertEqual(self.prompt(), '')
        self.used(89.9, 96.9)
        self.assertIn('5-hour and weekly limits have reset', self.told())

    def test_a_note_in_a_new_window_starts_a_new_record(self):
        self.used(5, 97)
        self.told()
        self.used(91, 97.5)
        self.guard('PreToolUse', 'Agent')
        old = burst.read('note-chat-main.json')
        burst.write('note-chat-main.json', {'at': 1, 'limits': {'week': time.time() - 1}})
        self.used(92, 1)
        self.guard('PreToolUse', 'Agent')
        new = burst.read('note-chat-main.json')
        self.assertEqual([set(old['limits']), set(new['limits'])], [{'session', 'week'}, {'session'}])
        self.assertGreater(new['at'], old['at'])

    def test_the_exact_moment_and_an_early_reset(self):
        now = time.time()
        with unittest.mock.patch.object(time, 'time', lambda: now):
            data = {'session': {'pct': 5, 'resets_at': now + 100}, 'week': {'pct': 5, 'resets_at': now + 100}}
            for end, reset in ((now, True), (now + 1, False), (now + 1000, False), (now + 1001, True),
                               (None, True)):
                self.assertEqual(guard.has_reset(data, 'session', end), reset, end and end - now)
            data['session']['resets_at'] = None   # the new end is not known
            self.assertEqual([guard.has_reset(data, 'session', end) for end in (now, now + 1)], [True, False])

    def test_the_soft_and_hard_limits_are_exact(self):
        for session, week, soft, hard in ((89.9, 10, False, False), (90, 10, True, False), (94.9, 10, True, False), (95, 10, True, True),
                                          (10, 96.9, False, False), (10, 97, True, False), (10, 97.9, True, False), (10, 98, True, True)):
            sid = f'c{session}-{week}'.replace('.', '_')
            self.used(session, week)
            self.assertEqual(bool(self.guard('PreToolUse', sid=sid).get('continue') is False), hard, sid)
            self.assertEqual('Keep the reserve' in self.told(sid=sid), soft, sid)
            self.assertEqual(os.path.exists(burst.state_file(f'note-{sid}-main.json')), soft, sid)

    def test_unknown_usage_stays_silent(self):
        self.used(91)
        self.told()
        self.reset()
        known = open(usage.CACHE).read()
        half = {'session': {'pct': 5, 'resets_at': time.time() + 9}, 'at': time.time()}
        for text in (None, '', '{"session":', '[]', '{}', '{"session": 5, "week": null}', json.dumps(half)):
            if text is None:
                os.remove(usage.CACHE)
            else:
                with open(usage.CACHE, 'w') as f:
                    f.write(text)
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(self.prompt(), self.line_note(), text)   # only half a reading can give the line
                try:
                    self.assertEqual(self.told(), '', text)
                except AttributeError:   # decide() has always failed open on these two
                    self.assertIn(text, ('[]', '{"session": 5, "week": null}'))
            self.assertEqual(len(self.notes()), 1, text)
        with open(usage.CACHE, 'w') as f:
            f.write(known)
        self.assertIn('has reset', self.told())

    def test_a_corrupt_record_names_no_limit(self):
        for text in ('', '{"limits"', '[]', '{"at": 1}', '{"limits": {}}', '{"limits": {"month": 5}}', '{"limits": {"session": "x"}}'):
            with open(burst.state_file('note-chat-main.json'), 'w') as f:
                f.write(text)
            self.used(5, 97)
            self.assertEqual(self.prompt(), '', text)
            self.used(5, 10)
            told = self.told()
            self.assertIn('The usage limit has reset', told, text)
            self.assertNotIn('5-hour', told)
            self.assertEqual(self.notes(), [])

    def test_it_does_not_swallow_a_burst_notice(self):
        self.used(91)
        self.told()
        self.reset()
        burst.write('unsent.json', ['At 10:00: something ran for long.'])
        told = self.told()
        self.assertIn('something ran for long', told)
        self.assertIn('has reset', told)

    def test_a_broken_note_does_not_lose_the_burst_notice_or_the_reverse(self):
        self.used(91)
        self.told()
        self.reset()
        burst.write('unsent.json', ['At 10:00: something ran for long.'])
        with unittest.mock.patch.object(guard, 'reset_note', side_effect=ValueError), contextlib.redirect_stderr(io.StringIO()):
            self.assertIn('something ran for long', self.told())
        with unittest.mock.patch.object(burst, 'gate', side_effect=ValueError), contextlib.redirect_stderr(io.StringIO()):
            self.assertIn('has reset', self.told())

    def test_reserve_off_blocks_new_notes_but_not_the_reset_note(self):
        self.used(91)
        self.told()
        open(burst.state_file('reserve-off'), 'w').close()
        self.used(96)
        self.assertEqual([self.guard('PreToolUse', sid='b'), self.told(sid='b'), self.notes(), self.jobs()],
                         [{}, '', ['note-chat-main.json'], []])
        self.reset()
        self.assertIn('has reset', self.told())

    def test_unattended_runs_keep_no_record_and_hear_nothing(self):
        self.used(91)
        for env, above in (({'CLAUDE_UNATTENDED': '1'}, []), ({'CLAUDE_CODE_ENTRYPOINT': 'sdk-cli'}, []), ({}, ['zsh', 'claude -p go'])):
            sid = 'run' + str(len(above)) + ''.join(env)
            with unittest.mock.patch.dict(os.environ, env), unittest.mock.patch.object(burst, 'ancestors', lambda: above):
                self.assertIn('Keep the reserve', self.told(sid=sid))
                self.guard('PreToolUse', 'Agent', sid=sid)
                self.assertEqual(self.notes(), [], env)
        self.told()
        self.reset()
        with unittest.mock.patch.object(burst, 'ancestors', lambda: ['claude -p --resume chat']):
            self.assertEqual([self.told(), self.prompt()], ['', ''])
        self.assertIn('has reset', self.told())

    def test_a_prompt_with_a_record_asks_for_fresh_usage(self):
        self.used(91)
        self.prompt()
        self.assertEqual(self.probes, [])
        self.told()
        self.probes.clear()
        self.prompt()
        self.assertEqual(len(self.probes), 1)

    def test_odd_ids_make_safe_file_names(self):
        self.used(91)
        for sid in ('../../x', 'a/b "c"\n$(d)\x00\ud800', '\U0001f600' * 300, 'y' * 400):
            guard.remember({'session_id': sid, 'agent_id': sid}, usage.cached())
        for name in self.notes():
            self.assertRegex(name, r'^note-[A-Za-z0-9_-]{0,100}-[A-Za-z0-9_-]{0,100}\.json$')
        self.assertEqual(len(self.notes()), 4)

    def test_an_ordinary_call_costs_one_file_check(self):
        self.used(50)
        looked, real = [], os.path.exists
        def exists(path):
            looked.append(path)
            return real(path)
        self.told()   # the first call runs burst's own check
        with unittest.mock.patch.object(burst, 'ancestors', side_effect=AssertionError), \
                unittest.mock.patch.object(guard, 'load_cq', side_effect=AssertionError), \
                unittest.mock.patch.object(guard.os.path, 'exists', exists):
            self.assertEqual([self.guard(), self.guard('PreToolUse'), self.prompt()], [{}, {}, ''])
        self.assertEqual(len([p for p in looked if 'note-' in str(p)]), 2)   # the tool result and the prompt

    def test_one_of_several_parallel_hooks_announces(self):
        self.used(91)
        self.told()
        self.reset()
        env = dict(self.env, CLAUDE_GUARD_PS=os.devnull, CLAUDE_CODE_ENTRYPOINT='cli', CLAUDE_UNATTENDED='')
        out = run_hooks(env, [('guard.py', dict(hook_event_name='PostToolUse', tool_name='Read', session_id='chat')),
                              ('route.py', dict(hook_event_name='UserPromptSubmit', prompt='go on', session_id='chat'))] * 6)
        self.assertEqual(sum('has reset' in o for o in out), 1)

    def test_a_removal_that_succeeds_in_two_hooks_still_announces_once(self):
        self.used(91)
        self.told()
        self.reset()
        said, real, remove = [], guard.read_note, os.remove
        hook = dict(hook_event_name='PostToolUse', session_id='chat')

        def read(name):   # a second hook gets in between this one's look and its claim
            note = real(name)
            if not said:
                said.append(None)
                said.append(guard.reset_note(hook))
            return note

        def both(path):   # macOS lets removals made at the same moment all succeed
            with contextlib.suppress(FileNotFoundError):
                remove(path)
        with unittest.mock.patch.object(guard, 'read_note', read), unittest.mock.patch.object(os, 'remove', both):
            said.append(guard.reset_note(hook))
        self.assertEqual(sum('has reset' in (s or '') for s in said), 1)
        self.assertEqual([n for n in os.listdir(self.state) if n.startswith('note-')], [])


class WakeUp(Chat):
    """The 90% note also tells the main chat to set itself a wake-up for just after the reset."""
    def test_main_is_given_the_local_time_just_after_the_reset(self):
        end = time.time() + 3600
        self.used(91, end=end)
        with local_zone('America/New_York'):
            told = self.told()
        want = datetime.datetime.fromtimestamp(end + 180, zoneinfo.ZoneInfo('America/New_York')).strftime('%Y-%m-%d %H:%M')
        for text in ('CronCreate', 'one-shot', f'{want} local time', 'what to carry on with', 'instead of queueing', 'handoff'):
            self.assertIn(text, told)

    def test_without_a_reset_time_it_says_a_few_minutes_after(self):
        burst.write('usage.json', {'session': {'pct': 91}, 'week': {'pct': 10}, 'at': time.time()})
        told = self.told()
        self.assertIn('CronCreate', told)
        self.assertIn('a few minutes after the 5-hour reset', told)
        self.assertNotRegex(told, r'\d{4}-\d\d-\d\d')

    def test_only_a_main_chat_with_a_5_hour_limit_and_a_chat_to_wake_gets_it(self):
        for name, args, hook, env in (
                ('subagent', (91, 10), {'agent_id': 'sub'}, {}),
                ('week only', (5, 97), {}, {}),
                ('both limits', (91, 97), {}, {}),
                ('queue run', (91, 10), {}, {'CLAUDE_UNATTENDED': '1'}),
                ('headless run', (91, 10), {}, {'CLAUDE_CODE_ENTRYPOINT': 'sdk-cli'})):
            self.used(*args)
            with unittest.mock.patch.dict(os.environ, env):
                told = self.told(sid=name, **hook)
            self.assertIn('Keep the reserve', told, name)
            self.assertNotIn('CronCreate', told, name)

    def test_a_claude_p_parent_is_headless_too(self):
        self.used(91)
        with unittest.mock.patch.object(burst, 'ancestors', lambda: ['zsh', 'claude -p go']):
            told = self.told()
        self.assertIn('Keep the reserve', told)
        self.assertNotIn('CronCreate', told)

    def test_it_is_given_once_per_window(self):
        self.used(91)
        self.assertIn('CronCreate', self.told())
        self.assertEqual(self.told(), '')

    def test_ps_is_looked_at_only_when_the_note_may_carry_it(self):
        post = dict(hook_event_name='PostToolUse', tool_name='Bash', session_id='p')
        ps = unittest.mock.patch.object(burst, 'unattended', side_effect=AssertionError('ps was run'))
        with ps:
            for name, hook, d, unattended in (('subagent', dict(post, agent_id='s'), data(91), False),
                                              ('week only', post, data(5, week=97), False), ('both', post, data(91, week=97), False),
                                              ('queue run', post, data(91), True), ('below', post, data(80), False)):
                guard.decide(dict(hook, session_id=name), d, unattended)
        once = data(91, resets=time.time() + 5000)
        with unittest.mock.patch.object(burst, 'unattended', return_value=False) as asked:
            self.assertIn('CronCreate', guard.decide(post, once, False)['hookSpecificOutput']['additionalContext'])
            self.assertIsNone(guard.decide(post, once, False))
        self.assertEqual(asked.call_count, 1)
        with ps:   # a refusal that cannot carry it does not look either
            for name, hook, d, unattended in (('subagent', dict(pre('Agent', 'r'), agent_id='s'), data(91), False),
                                              ('week only', pre('Agent', 'r'), data(5, week=97), False),
                                              ('queue run', pre('Agent', 'r'), data(91), True), ('other tool', pre('Bash', 'r'), data(91), False)):
                guard.decide(dict(hook, session_id=name), d, unattended)
        with unittest.mock.patch.object(burst, 'unattended', return_value=False) as asked:
            self.assertIn('CronCreate', guard.decide(pre('Agent', 'r'), once, False)['hookSpecificOutput']['permissionDecisionReason'])
        self.assertEqual(asked.call_count, 1)

    def refusal(self, tool='Agent', **hook):
        """Why an agent start is refused, as the chat reads it."""
        out = self.guard('PreToolUse', tool=tool, **hook)
        self.assertEqual(out['hookSpecificOutput']['permissionDecision'], 'deny')
        return out['hookSpecificOutput']['permissionDecisionReason']

    def test_the_refusal_to_main_carries_the_wake_up_and_not_queue_the_rest(self):
        end = time.time() + 3600
        self.used(91, end=end)
        for tool in ('Agent', 'Task', 'Workflow'):
            with local_zone('America/New_York'):
                told = self.refusal(tool)
            want = datetime.datetime.fromtimestamp(end + 180, zoneinfo.ZoneInfo('America/New_York')).strftime('%Y-%m-%d %H:%M')
            for text in ('CronCreate', 'one-shot', f'{want} local time', 'what to carry on with', 'instead of queueing', 'handoff'):
                self.assertIn(text, told, tool)
            self.assertNotIn('queue the rest', told, tool)

    def test_the_refusal_and_the_note_give_the_same_text(self):
        self.used(91)
        self.assertEqual(self.refusal(), self.told())

    def test_the_text_keeps_it_to_one_wake_up_and_says_an_auto_job_is_read_only(self):
        self.used(91)
        told = self.told()
        self.assertIn('unless you already set one', told)
        self.assertIn('`auto-` queue job', told)
        self.assertIn('read-only', told)
        self.assertIn('use its result and do the rest in this chat', told)

    def test_other_refusals_keep_the_old_text(self):
        for name, args, hook, env in (
                ('subagent', (91, 10), {'agent_id': 'sub'}, {}),
                ('week only', (5, 97), {}, {}),
                ('both limits', (91, 97), {}, {}),
                ('queue run', (91, 10), {}, {'CLAUDE_UNATTENDED': '1'}),
                ('headless run', (91, 10), {}, {'CLAUDE_CODE_ENTRYPOINT': 'sdk-cli'})):
            self.used(*args)
            with unittest.mock.patch.dict(os.environ, env):
                told = self.refusal(sid=name, **hook)
            self.assertIn('Keep the reserve', told, name)
            self.assertNotIn('CronCreate', told, name)
            if name in ('week only', 'both limits'):   # the guard queued it (W6)
                self.assertIn('do not queue that work again', told, name)
            elif name != 'queue run':
                self.assertIn('queue the rest with: ', told, name)

    def ask(self, tool):
        out = route.decide(pre(tool, 'chat', tool_input={'prompt': 'carry on'})) or {}
        return out.get('hookSpecificOutput', {}).get('permissionDecisionReason')

    def test_main_may_use_the_wake_up_tools_at_90_and_the_limit_below_it_stays(self):
        self.used(89)
        self.assertIn('does not use CronCreate itself', self.ask('CronCreate'))
        self.assertIsNone(self.ask('ToolSearch'))
        self.used(91)
        self.assertIsNone(self.ask('CronCreate'))
        self.assertIsNone(self.ask('ToolSearch'))


class TypedReplies(Chat):
    """The commands route.py answers itself, through `decision: block`."""

    def setUp(self):
        super().setUp()
        p = unittest.mock.patch.dict(os.environ, {'CLAUDE_CONFIG_DIR': tempfile.mkdtemp(dir=TMP)})
        p.start()
        self.addCleanup(p.stop)

    def typed(self, text):
        out = route.decide({'hook_event_name': 'UserPromptSubmit', 'session_id': 'typed', 'prompt': text}) or {}
        self.assertNotIn('Nothing failed', out.get('reason', ''))
        return out

    def failed(self, command, text):
        """A failure is the text alone, first, with nothing added to the reply."""
        self.assertEqual(self.typed(command), {'decision': 'block', 'reason': text})

    def test_agentview_screen_is_unchanged_under_its_first_line(self):
        for screen in ('the screen', 'the screen\nUsed most: could not be read (PermissionError).'):
            with self.subTest(screen), unittest.mock.patch.object(agentview, 'screen', return_value=screen):
                self.assertEqual(self.typed('/agentview'), shown(f'Your /agentview screen:\n{screen}'))

    def test_pause_and_pause_again(self):
        out = self.typed('/pause')
        self.assertTrue(out['reason'].startswith('Your /pause result: Paused 0 agents in 0 chats. '), out)
        self.assertEqual(out, shown(out['reason']))
        again = self.typed('/pause')
        self.assertTrue(again['reason'].startswith('Your /pause result: Already paused since '), again)
        self.assertEqual(again, shown(again['reason']))

    def test_unpause_with_and_without_a_pause_or_a_readable_flag(self):
        self.assertEqual(self.typed('/unpause'), shown('Your /unpause result: Nothing is paused.'))
        self.typed('/pause')
        self.assertEqual(self.typed('/unpause'),
                         shown('Your /unpause result: Resumed 0 agents in 0 chats (paused 0 min).'))
        with open(pause.flag_path(route.STATE), 'w') as f:
            f.write('not json')
        self.assertEqual(self.typed('/unpause'),
                         shown('Your /unpause result: Nothing was paused (the flag was unreadable); it is cleared.'))

    def test_bare_quick(self):
        self.assertEqual(self.typed('/quick'), shown(
            'Your /quick result: /quick holds for one message, so type the request in the same message, '
            'like `/quick what is in README.md?`. Nothing was lifted.'))

    def test_override_off_on_and_not_on(self):
        self.assertEqual(self.typed('/override off'), shown(
            'Your /override off result: The override was not on. The usage guards hold as usual.'))
        self.typed('/override')
        self.assertEqual(self.typed('/override off'), shown(
            'Your /override off result: Override off: the usage guards are back for every chat, agent and queued job.'))

    def test_a_refused_or_broken_pause_and_unpause_are_the_error_alone(self):
        for command in ('/pause', '/unpause'):
            with unittest.mock.patch.dict(os.environ, CLAUDE_UNATTENDED='1'):
                self.failed(command, 'A headless or queued run cannot pause or unpause the harness. '
                                     'Only the user can, by typing /pause or /unpause in a chat.')
            with unittest.mock.patch.object(pause, command[1:], side_effect=KeyError('x')):
                self.failed(command, f'{command} failed (KeyError). Nothing is held.')

    def test_a_pause_that_cannot_be_written_is_the_error_alone(self):
        unwritable = unittest.mock.patch.object(pause, 'write', side_effect=PermissionError('x'))
        with unwritable:
            self.failed('/pause', 'Could not pause (PermissionError). Nothing is held.')
        with open(pause.flag_path(route.STATE), 'w') as f:   # over a usage hold that stands
            json.dump({'since': time.time() - 60, 'reason': 'usage', 'until': time.time() + 3600}, f)
        with unwritable:
            self.failed('/pause', 'Could not pause (PermissionError). Nothing is held.')

    def test_a_screen_that_cannot_be_made_is_the_error_alone(self):
        with unittest.mock.patch.object(agentview, 'screen', side_effect=KeyError('x')):
            self.failed('/agentview', 'agentview could not read the logs.')

    def test_an_override_that_cannot_be_ended_is_the_error_alone(self):
        with unittest.mock.patch.object(guard, 'reserve_off', return_value=True):
            self.failed('/override off', 'The override could not be ended: its file cannot be removed.')
