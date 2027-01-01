"""The wrap-up gate and the usage line."""
import json, os, time, unittest, unittest.mock
from testkit import TMP, data, own_state, Chat, clock, usage, guard, burst, wrapup


class UsageLine(unittest.TestCase):
    """The one line of usage that goes into a wrap-up's State now, from the cached reading and the history."""
    def setUp(self):
        self.state = own_state(self)
        self.now = time.time()
        self.at = self.now - 60                   # the reading, a minute old
        self.end = self.at + 2250                 # the 5-hour reset: 18% + 12 per 30 min for 37.5 min is 33%
        self.week_end = self.now + 90_000

    def reading(self, session=18, week=48, history=((30, 6),), at=None, session_end=..., week_end=None, **more):
        """Write the cache and the history. `history` is (minutes before the reading, percent) of the same window."""
        at = at or self.at
        end = self.end if session_end is ... else session_end
        found = {'at': at}
        if session is not None:
            found['session'] = {'pct': session, 'resets_at': end}
        if week is not None:
            found['week'] = {'pct': week, 'resets_at': week_end or self.week_end}
        found.update(more)
        burst.write('usage.json', found)
        burst.write('history.json', [{'at': at - m * 60, 'pct': p, 'end': self.end} for m, p in history]
                    + [{'at': at, 'pct': session or 0, 'end': self.end}])
        return found

    def line(self):
        return burst.usage_line()

    def test_the_normal_line(self):
        self.reading()
        self.assertEqual(self.line(), f'Usage: 18% of 5 hours, +12 in 30 min, about 33% by the {clock(self.end)} reset; week 48%.')

    def test_it_says_when_90_comes_before_the_reset(self):
        self.end = self.at + 9000
        self.reading(40, history=((30, 22),))     # 0.01 point a second: 90% in 5000 s
        self.assertEqual(self.line(), f'Usage: 40% of 5 hours, +18 in 30 min, 90% at about {clock(self.at + 5000)}; week 48%.')

    def test_at_90_already_it_only_gives_the_reset(self):
        self.reading(91, history=((30, 70),))
        self.assertEqual(self.line(), f'Usage: 91% of 5 hours, +21 in 30 min, resets {clock(self.end)}; week 48%.')

    def test_no_speed_and_no_projection_when_the_history_does_not_allow_one(self):
        flat = f'Usage: 18% of 5 hours, resets {clock(self.end)}; week 48%.'
        for what, history in (('none', ()), ('too recent', ((19, 6),)), ('too old', ((41, 6),)), ('went down', ((30, 30),))):
            self.reading(history=history)
            self.assertEqual(self.line(), flat, what)
        self.reading()
        burst.write('history.json', [{'at': self.at - 1800, 'pct': 6, 'end': self.end + 3 * 3600}])   # another window
        self.assertEqual(self.line(), flat)
        burst.write('history.json', [{'at': self.at - 1800, 'pct': 30, 'end': self.end},
                                     {'at': self.at - 2300, 'pct': 6, 'end': self.end}])   # the closest one decides
        self.assertEqual(self.line(), flat)

    def test_the_baseline_is_the_reading_closest_to_30_minutes_and_the_real_minutes_are_printed(self):
        self.reading(history=((38, 2), (31, 6), (22, 12)))
        self.assertIn('+12 in 31 min', self.line())
        self.reading(history=((27, 6),))
        self.assertIn('+12 in 27 min', self.line())

    def test_no_reset_time_gives_no_speed_and_no_reset(self):
        self.reading(session_end=None)
        self.assertEqual(self.line(), 'Usage: 18% of 5 hours; week 48%.')

    def test_only_the_week_known(self):
        self.reading(session=None)
        self.assertEqual(self.line(), 'Usage: week 48%.')
        self.reading(week=None)
        self.assertEqual(self.line(), f'Usage: 18% of 5 hours, +12 in 30 min, about 33% by the {clock(self.end)} reset.')

    def test_a_window_that_reset_since_the_reading_is_left_out(self):
        self.reading(session_end=self.now - 5)
        self.assertEqual(self.line(), 'Usage: week 48%.')   # no 0%
        self.reading(week_end=self.now - 5)
        self.assertIn('18% of 5 hours', self.line())
        self.assertNotIn('week', self.line())
        self.reading(session_end=self.now - 5, week_end=self.now - 5)
        self.assertEqual(self.line(), '')

    def test_no_line_without_a_usable_reading(self):
        self.assertEqual(self.line(), '')                                  # no file
        self.reading(at=self.now - 301)
        self.assertEqual(self.line(), '')                                  # stale
        self.reading(at=self.now - 299)
        self.assertNotEqual(self.line(), '')
        burst.write('usage.json', {'at': self.now})
        self.assertEqual(self.line(), '')                                  # pay per token: {} plus the time
        with open(usage.CACHE, 'w') as f:
            f.write('{broken')
        self.assertEqual(self.line(), '')
        for junk in ({'at': self.now, 'session': 'x', 'week': []}, {'session': {'pct': 5, 'resets_at': self.end}},
                     {'at': self.now, 'session': {'pct': 'x', 'resets_at': self.end}}):
            burst.write('usage.json', junk)
            self.assertEqual(self.line(), '')                              # no time, or nothing to read in it

    def test_a_corrupt_history_gives_no_speed_not_an_error(self):
        self.reading()
        burst.write('history.json', [{'at': 'x'}, 5, None])
        self.assertEqual(self.line(), f'Usage: 18% of 5 hours, resets {clock(self.end)}; week 48%.')


class LineDelivery(Chat):
    """Where the line goes: each prompt, a long turn, and the request for a missing wrap-up."""
    HEAD = 'For State now, if you write a wrap-up: '
    AGE = 0

    def setUp(self):
        super().setUp()
        self.asked_ps = []
        p = unittest.mock.patch.object(burst, 'ancestors', lambda: self.asked_ps.append(1) or ['zsh', 'claude --resume x'])
        p.start()
        self.addCleanup(p.stop)

    def fresh(self, session=18, week=10):
        self.used(session, week)
        return burst.usage_line()

    def stale(self):
        burst.write('usage.json', dict(burst.read('usage.json'), at=time.time() - 400))

    def age_record(self, seconds, sid='chat'):
        burst.write(f'line-{sid}.json', {'at': time.time() - seconds})

    def test_every_prompt_gets_the_line_and_so_does_a_workers_report(self):
        line = self.fresh()
        self.assertTrue(line.startswith('Usage: 18% of 5 hours'))
        for text in ('go on', '<task-notification>\n<summary>Agent "Build it" finished</summary>', '/quick go on'):
            self.age_record(0)
            self.assertEqual(self.prompt(text), self.HEAD + line, text)

    def test_nothing_without_a_usable_reading(self):
        self.assertEqual(self.prompt(), '')                                    # no file
        self.fresh()
        self.stale()
        self.assertEqual([self.prompt(), self.told()], ['', ''])               # stale
        self.assertEqual(self.asked_ps, [])                                    # and no `ps` for it

    def test_a_subagent_a_queued_run_and_a_headless_run_hear_nothing(self):
        self.fresh()
        self.assertEqual(self.told(agent_id='w1'), '')
        for env in ({'CLAUDE_UNATTENDED': '1'}, {'CLAUDE_UNATTENDED': 'read-only'}, {'CLAUDE_CODE_ENTRYPOINT': 'sdk-cli'}):
            with unittest.mock.patch.dict(os.environ, env):
                self.age_record(3600)
                self.assertEqual([self.prompt(), self.told()], ['', ''], env)
        with unittest.mock.patch.object(burst, 'ancestors', lambda: ['zsh', 'claude -p hi']):   # found only in the process list
            self.age_record(3600)
            self.assertEqual([self.prompt(), self.told()], ['', ''])

    def test_a_headless_run_does_not_look_at_the_process_list_on_every_tool_call(self):
        self.fresh()
        looks = []
        with unittest.mock.patch.object(burst, 'ancestors', lambda: looks.append(1) or ['zsh', 'claude -p hi']):
            for _ in range(5):
                self.assertEqual(self.told(), '')
        self.assertEqual(len(looks), 1)

    def test_the_prompt_speaks_and_the_tool_calls_after_it_do_not(self):
        self.fresh()
        self.assertIn('Usage:', self.prompt())
        self.assertEqual([self.told(), self.told()], ['', ''])
        self.assertEqual(len(self.asked_ps), 1)    # one look, when it spoke

    def test_a_tool_call_speaks_again_after_10_minutes_and_not_before(self):
        line = self.fresh()
        self.age_record(590)
        self.assertEqual(self.told(), '')
        self.age_record(610)
        self.assertEqual(self.told(), self.HEAD + line)
        self.assertEqual(self.told(), '')
        self.assertEqual(self.told(sid='chat2'), self.HEAD + line)   # each chat has its own record

    def test_item4_a_line_that_did_not_change_is_not_shown_again(self):
        line = self.fresh()
        self.assertEqual(self.prompt(), self.HEAD + line)
        self.asked_ps.clear()
        self.assertEqual(self.prompt(), '')
        burst.write('line-chat.json', dict(burst.read('line-chat.json'), at=time.time() - 3600))
        self.assertEqual([self.told(), self.prompt()], ['', ''])
        self.assertEqual(self.asked_ps, [])                   # compared before `ps`
        self.assertEqual(self.prompt(sid='chat2'), self.HEAD + line)   # each chat has its own
        new = self.fresh(19)
        self.assertNotEqual(new, line)
        self.assertEqual(self.told(), self.HEAD + new)        # the hour since the last one is up
        self.assertEqual([self.told(), self.prompt()], ['', ''])
        self.assertEqual(self.prompt(sid='chat2'), self.HEAD + new)

    def test_item4_a_line_nobody_was_shown_is_not_saved(self):
        line = self.fresh()
        with unittest.mock.patch.object(burst, 'ancestors', lambda: ['zsh', 'claude -p hi']):
            self.assertEqual(self.prompt(), '')
        self.assertEqual(self.prompt(), self.HEAD + line)     # the same chat, opened by the user
        new = self.fresh(19)
        with unittest.mock.patch.object(burst, 'ancestors', lambda: ['zsh', 'claude -p hi']):
            self.assertEqual(self.prompt(), '')
        self.assertEqual(self.prompt(), self.HEAD + new)

    def test_item4_a_note_to_finish_or_stop_is_never_skipped(self):
        self.fresh(91)
        self.assertIn('Usage: 91%', self.prompt())
        self.assertEqual(self.prompt(), '')
        self.assertIn('Keep the reserve', self.told())
        self.fresh(95)
        self.assertIn('Usage: 95%', self.prompt())
        self.assertIn('stopped to keep your reserve', self.stop())

    def test_a_reading_too_old_at_the_prompt_is_picked_up_by_a_later_tool_call(self):
        self.used(18)
        self.stale()
        self.assertEqual(self.prompt(), '')
        self.assertEqual(self.told(), '')
        line = self.fresh()
        self.assertEqual(self.told(), self.HEAD + line)

    def test_it_is_not_given_in_a_pre_tool_call(self):
        self.fresh()
        self.assertEqual(self.guard('PreToolUse', 'Bash'), {})

    def test_the_request_for_a_missing_wrapup_carries_it(self):
        line = self.fresh()
        path = os.path.join(self.state, 'transcript.jsonl')
        with open(path, 'w') as f:
            f.writelines(json.dumps(e) + '\n' for e in (
                Wrapup.PROMPT, {'type': 'assistant', 'message': {'content': [{'type': 'tool_use', 'name': 'Agent'}]}}))
        stop = dict(hook_event_name='Stop', stop_hook_active=False, background_tasks=[], last_assistant_message='done',
                    transcript_path=path, session_id='chat')
        out = wrapup.decide(stop)
        self.assertEqual(out['decision'], 'block')
        self.assertTrue(out['reason'].startswith(wrapup.ASK))
        self.assertIn(self.HEAD + line, out['reason'])
        with unittest.mock.patch.dict(os.environ, {'CLAUDE_CODE_ENTRYPOINT': 'sdk-cli'}):
            out = wrapup.decide(stop)
            self.assertEqual(out['decision'], 'block')
            self.assertNotIn(guard.LINE_FOR, out['reason'])
        burst.remove('usage.json')
        self.assertNotIn(guard.LINE_FOR, wrapup.decide(stop)['reason'])

    def test_the_reset_note_and_the_line_arrive_together(self):
        for ask in (self.prompt, self.told):
            self.used(91, end=time.time() + 3600 + len(ask.__name__))
            self.told()
            self.reset()
            self.age_record(3600)
            told = ask()
            self.assertIn('5-hour limit has reset', told)
            self.assertTrue(told.endswith(self.HEAD + burst.usage_line()), told)

    def test_a_failing_line_takes_nothing_else_with_it(self):
        with unittest.mock.patch.object(burst, 'usage_line', side_effect=RuntimeError('boom')):
            for ask in (self.prompt, self.told):
                self.used(91, end=time.time() + 3600 + len(ask.__name__))
                self.told()
                self.reset()
                self.assertIn('5-hour limit has reset', ask())
            self.used(95)
            self.assertIn('stopped to keep your reserve', self.stop())

    def test_old_records_are_cleared_when_a_new_one_is_written(self):
        burst.write('line-gone.json', {'at': 1})
        os.utime(os.path.join(self.state, 'line-gone.json'), (time.time() - 8 * 86400,) * 2)
        self.fresh()
        self.prompt()
        self.assertEqual(sorted(n for n in os.listdir(self.state) if n.startswith('line-')), ['line-chat.json'])

    def test_a_record_that_vanishes_while_clearing_does_not_cost_the_line(self):
        burst.write('line-gone.json', {'at': 1})
        self.fresh()
        real = os.path.getmtime
        def vanishing(path):
            if os.path.basename(path) == 'line-gone.json':
                raise FileNotFoundError(path)
            return real(path)
        with unittest.mock.patch.object(os.path, 'getmtime', vanishing):
            self.assertIn('Usage:', self.prompt())


class Wrapup(unittest.TestCase):
    PROMPT = {'type': 'user', 'origin': {'kind': 'human'}, 'message': {'content': 'do the thing'}}
    REPORT = {'type': 'user', 'origin': {'kind': 'task-notification'}, 'message': {'content': '<task-notification>'}}

    def calls(self, *names):
        return {'type': 'assistant', 'message': {'content': [{'type': 'tool_use', 'name': n} for n in names]}}

    def stop(self, entries, **extra):
        path = os.path.join(TMP, 'transcript.jsonl')
        with open(path, 'w') as f:
            f.writelines(json.dumps(e, separators=(',', ':')) + '\n' for e in entries)
        data = dict(hook_event_name='Stop', stop_hook_active=False, background_tasks=[],
                    last_assistant_message='done', transcript_path=path)
        return wrapup.decide(dict(data, **extra))

    def test_asks_once_after_a_run_with_workers_or_many_steps(self):
        self.assertEqual(self.stop([self.PROMPT, self.calls('Agent'), self.REPORT])['decision'], 'block')
        self.assertIsNotNone(self.stop([self.PROMPT, self.calls(*['Bash'] * 15)]))
        self.assertIsNone(self.stop([self.PROMPT, self.calls('Agent')], stop_hook_active=True))
        self.assertIsNone(self.stop([self.PROMPT, self.calls('Agent')], last_assistant_message='## Wrap-up\nok'))

    @staticmethod
    def agent(what='Build it', kind='worker-sonnet', **extra):
        return {'type': 'assistant', 'message': {'content': [
            {'type': 'tool_use', 'name': 'Agent', 'input': dict(description=what, subagent_type=kind, **extra)}]}}

    ONE_RUNNING = [{'type': 'local_agent', 'status': 'running'}]

    def test_a_mid_round_relay_while_an_agent_still_runs_is_not_asked(self):
        relay = {'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': 'A finished. B still runs.'}]}}
        log = [self.PROMPT, self.agent('Build A'), self.agent('Build B'), self.REPORT, relay]
        self.assertIsNone(self.stop(log, session_id='m1', background_tasks=self.ONE_RUNNING))
        answer = [dict(self.PROMPT, message={'content': 'how is it going?'}), relay]
        self.assertIsNone(self.stop(log + answer, session_id='m1', background_tasks=self.ONE_RUNNING))

    def test_the_last_agent_finishing_asks_once(self):
        log = [dict(self.PROMPT, uuid='a'), self.agent('Build A'), self.agent('Build B'), self.REPORT]
        self.assertIsNone(self.stop(log, session_id='m2', background_tasks=self.ONE_RUNNING))
        log += [dict(self.PROMPT, uuid='b', message={'content': 'and?'}), self.REPLY, self.REPORT]
        self.assertEqual(self.stop(log, session_id='m2')['decision'], 'block')  # the run started at the first prompt
        self.assertIsNone(self.stop(log + [self.WRAPPED], last_assistant_message='## Wrap-up\nok'))
        self.assertIsNone(self.stop(log, stop_hook_active=True))

    def test_a_second_stop_in_the_same_round_after_a_wrapup_is_not_asked(self):
        log = [self.PROMPT, self.agent(), self.REPORT, self.WRAPPED]
        self.assertIsNone(self.stop(log + [self.REPLY]))
        self.assertIsNone(self.stop(log + [self.calls('Skill'), self.REPLY]))

    def test_a_round_of_only_read_only_lookups_is_not_asked(self):
        for kind in wrapup.LOOKUPS:
            self.assertIsNone(self.stop([self.PROMPT, self.agent('Find it', kind), self.REPORT, self.REPLY]), kind)
        both = [self.PROMPT, self.agent('Find it', 'Explore'), self.agent('Fetch it', 'web-fetch'), self.REPORT]
        self.assertIsNone(self.stop(both))
        self.assertIsNotNone(self.stop(both + [self.agent('Build it'), self.REPORT]))
        self.assertIsNotNone(self.stop([self.PROMPT, self.agent('Find it', 'Explore'), self.calls(*['Bash'] * 15)]))

    def test_a_save_turn_is_not_asked(self):
        done = {'type': 'user', 'origin': {'kind': 'task-notification'}, 'message': {
            'content': '<task-notification>\n<summary>Agent "Save: x" finished</summary>'}}
        self.assertIsNone(self.stop([self.PROMPT, self.calls('Skill'), self.agent('Save: x'), done, self.REPLY]))

    def test_many_calls_with_no_agents_is_asked(self):
        self.assertEqual(self.stop([self.PROMPT, self.calls(*['Bash'] * 15), self.REPLY])['decision'], 'block')

    def test_new_work_after_a_wrapup_is_asked_again(self):
        log = [self.PROMPT, self.agent(), self.REPORT, self.WRAPPED]
        self.assertIsNone(self.stop(log + [self.REPLY]))
        self.assertIsNotNone(self.stop(log + [self.agent('Build more'), self.REPORT, self.REPLY]))

    def test_silent_for_short_runs_and_when_unsure(self):
        long_run = [self.PROMPT, self.calls('Agent')]
        self.assertIsNone(self.stop([self.PROMPT, self.calls('Bash')]))
        self.assertIsNone(self.stop([self.PROMPT, self.calls('Bash')], background_tasks=[{'type': 'local_agent'}]))
        self.assertIsNone(self.stop(long_run + [self.PROMPT, self.calls('Read')]))  # only since the last message
        self.assertIsNone(self.stop(long_run, background_tasks=None))

    def test_a_save_alone_needs_no_wrapup(self):
        def agent(what):
            return {'type': 'assistant', 'message': {'content': [
                {'type': 'tool_use', 'name': 'Agent', 'input': {'description': what}}]}}
        self.assertIsNone(self.stop([self.PROMPT, self.calls('Skill'), agent('Save: typed entry')]))
        self.assertIsNotNone(self.stop([self.PROMPT, agent('Save: typed entry'), agent('Build typed entry')]))
        self.assertIsNotNone(self.stop([self.PROMPT, agent('Save button for the form')]))

    def test_a_save_that_returns_after_the_wrapup_needs_no_second_one(self):
        def agent(what):
            return {'type': 'assistant', 'message': {'content': [
                {'type': 'tool_use', 'name': 'Agent', 'input': {'description': what}}]}}
        wrap = {'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': 'Done.\n\n## Wrap-up\nok'}]}}
        done = lambda what: {'type': 'user', 'origin': {'kind': 'task-notification'}, 'message': {
            'content': f'<task-notification>\n<summary>Agent "{what}" finished</summary>'}}
        built = [self.PROMPT, agent('Build it'), self.REPORT, wrap]
        self.assertIsNotNone(self.stop([self.PROMPT, agent('Build it'), self.REPORT]))
        self.assertIsNone(self.stop(built + [self.calls('Skill'), agent('Save: typed entry'), done('Save: typed entry')]))
        self.assertIsNotNone(self.stop(built + [done('Build it')]))  # a worker still running at the wrap-up reports
        self.assertIsNotNone(self.stop(built + [agent('Save: typed entry'), agent('Build more')]))
        self.assertIsNotNone(self.stop(built + [self.calls('Bash')]))

    def test_a_save_turn_ends_on_the_saves_own_output_even_in_a_run_that_needs_a_wrapup(self):
        def agent(what):
            return {'type': 'assistant', 'message': {'content': [
                {'type': 'tool_use', 'name': 'Agent', 'input': {'description': what}}]}}
        say = lambda text: {'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': text}]}}
        typed = lambda text: dict(self.PROMPT, message={'content': text})
        done = lambda what: {'type': 'user', 'origin': {'kind': 'task-notification'}, 'message': {
            'content': f'<task-notification>\n<summary>Agent "{what}" finished</summary>'}}
        listed = 'Saving needs your yes.\n\nDecided\n1. Postgres. Why: joins. You said: "use Postgres"\n\nAnswer yes.'
        running = [{'type': 'local_agent', 'status': 'running'}]
        build = [dict(self.PROMPT, uuid='a'), agent('Build it')]  # still running, so every turn below is in its run
        self.assertIsNone(self.stop(build, session_id='w1', background_tasks=running))  # mid-round: the run stays open
        turns = {
            'typed /save': [typed('<command-message>save</command-message>\n<command-name>/save</command-name>'),
                            self.calls('Skill'), say('Nothing new to save.')],
            'answered the list': [say(listed), typed('explain 1'), say('Postgres because the reports join tables.')],
            'edited the list': [say(listed), typed('2 yes, make 1 say MySQL'), self.calls('Skill'), agent('Save: revise')],
            'said yes to the list': [say(listed), typed('yes'), agent('Save: apply')],
            'typed /compact yes': [typed('<command-name>/compact</command-name>\n<command-args>yes</command-args>')],
            'a save worker returned in the turn': [typed('save the database choice'), self.calls('Skill'),
                                                   agent('Save: apply'), say('Saved: database choice (abc1234)')],
            'a save worker returned': [agent('Save: apply'), done('Save: apply'), say('Saved: database choice (abc1234)')],
            'a save list shown': [typed('what would a save hold now?'), self.calls('Skill'), agent('Save: prepare'),
                                  self.REPORT, say(listed)],
        }
        for case, turn in turns.items():
            self.stop(build, session_id='w1', background_tasks=running)
            self.assertIsNone(self.stop(build + turn, session_id='w1',
                                        last_assistant_message=self.load(build + turn)), case)
        not_saves = {
            'other workers': [typed('now build the login page'), agent('Build login')],
            'a save beside other work': [typed('<command-name>/save</command-name>'), agent('Save: x'), agent('Build login')],
            'list answered with more work': [say(listed), typed('yes, and fix 2 bugs'), agent('Save: apply'), agent('Fix bugs')],
            'another worker returned': [done('Build it'), say('Built it.')],
        }
        for case, turn in not_saves.items():
            self.stop(build, session_id='w1', background_tasks=running)
            self.assertIsNotNone(self.stop(build + turn, session_id='w1',
                                           last_assistant_message=self.load(build + turn)), case)
        self.assertFalse([f for f in os.listdir(wrapup.STATE) if f.startswith('wrapup-w1')])

    @staticmethod
    def load(entries):
        """The last text the main chat wrote, as the Stop hook is given it."""
        texts = [b['text'] for e in entries if e['type'] == 'assistant' for b in e['message']['content'] if b['type'] == 'text']
        return texts[-1] if texts and entries[-1]['type'] == 'assistant' and entries[-1]['message']['content'][-1]['type'] == 'text' else ''

    def test_silent_in_a_queued_run_so_it_ends_on_its_status_line(self):
        run = [self.PROMPT, self.calls('Agent')]
        self.assertIsNotNone(self.stop(run))
        with unittest.mock.patch.dict(os.environ, CLAUDE_UNATTENDED='1'):
            self.assertIsNone(self.stop(run))

    def test_silent_while_a_background_task_or_timer_is_still_running(self):
        running = [{'type': 'local_agent', 'status': 'running'}]
        self.assertIsNone(self.stop([self.PROMPT, self.calls('Agent')], session_id='r1', background_tasks=running))
        for task in ({'type': 'local_bash', 'command': 'pytest'}, {'type': 'shell', 'command': 'make'},
                     {'type': 'local_workflow'}, {'type': 'remote_agent', 'status': 'pending'}):
            self.assertIsNone(self.stop([self.PROMPT, self.calls('Agent')], background_tasks=[task]), task)
        out = self.stop([self.PROMPT, self.calls('Agent')], session_id='r1')
        self.assertEqual(out['decision'], 'block')
        self.assertIn('only what changed', out['reason'])  # the format, read from rules/main.md
        self.assertIsNotNone(self.stop([self.PROMPT, self.calls('Agent')], background_tasks=[{'type': 'shell', 'command': 'npm run dev'}]))

    def test_timers_and_finished_tasks_are_not_in_flight(self):
        run = [self.PROMPT, self.calls('Agent'), self.REPORT]
        self.assertIsNotNone(self.stop(run, session_crons=[{'id': 'c'}]))
        for task in ({'type': 'timer'}, {'type': 'monitor', 'status': 'completed'},
                     {'type': 'local_agent', 'status': 'completed'}, {'type': 'local_bash', 'status': 'killed'},
                     {'type': 'local_agent', 'status': 'failed'}):
            self.assertIsNotNone(self.stop(run, background_tasks=[task]), task)

    def test_a_running_monitor_is_in_flight(self):
        """A monitor waits on a job and wakes the chat when it fires, so the round has not ended."""
        run = [self.PROMPT, self.calls('Agent'), self.REPORT]
        for task in ({'type': 'monitor', 'command': 'tail -f log'}, {'type': 'monitor_mcp', 'status': 'running'},
                     {'type': 'MONITOR'}):
            self.assertIsNone(self.stop(run, background_tasks=[task]), task)

    def test_a_save_that_never_started_does_not_hide_a_running_worker(self):
        """A save that route.py held or the user denied gets an error result and never reports, so it is no save in
        flight. The orchestrator started later is still running, so the round has not ended."""
        def call(what, kind, tid):
            return {'type': 'assistant', 'message': {'content': [{'type': 'tool_use', 'id': tid, 'name': 'Agent', 'input': {
                'description': what, 'subagent_type': kind, 'run_in_background': True}}]}}
        def launched(what, agent, tid):
            return {'type': 'user', 'toolUseResult': {'agentId': agent, 'description': what, 'isAsync': True,
                                                      'status': 'async_launched'},
                    'message': {'content': [{'type': 'tool_result', 'tool_use_id': tid, 'content': 'launched'}]}}
        def refused(tid, why):
            return {'type': 'user', 'toolUseResult': f'Error: {why}',
                    'message': {'content': [{'type': 'tool_result', 'tool_use_id': tid, 'is_error': True, 'content': why}]}}
        done = {'type': 'user', 'origin': {'kind': 'task-notification'}, 'message': {
            'content': '<task-notification>\n<task-id>s1</task-id>\n<summary>Agent "Save: a" finished</summary>'}}
        say = lambda text: {'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': text}]}}
        for why in ('A save is already running. Hold the new entries and send them in the next save when it returns.',
                    "The user doesn't want to proceed with this tool use."):
            log = [self.prompt('a', 'save'), call('Save: a', 'worker-haiku', 't1'), launched('Save: a', 's1', 't1'),
                   call('Save: b', 'worker-haiku', 't2'), refused('t2', why), done, say('Decided\n1. x'),
                   self.prompt('b', 'build'), call('Build it', 'orchestrator', 't3'), launched('Build it', 'o1', 't3'),
                   say('Started.')]
            for tasks in (self.RUNNING, [dict(self.RUNNING[0], description='Build it')]):
                self.assertIsNone(self.stop(log, session_id='hs1', background_tasks=tasks), (why, tasks))
            self.assertEqual(wrapup.saves_running(os.path.join(TMP, 'transcript.jsonl')), 0)

    def test_a_round_that_ends_with_a_save_gets_one_wrapup(self):
        """main.md has main start the save when the work is done, so the save runs while main relays the report."""
        say = lambda text: {'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': text}]}}
        done = lambda what, task: {'type': 'user', 'origin': {'kind': 'task-notification'}, 'message': {
            'content': f'<task-notification>\n<task-id>{task}</task-id>\n<summary>Agent "{what}" finished</summary>'}}
        listed = 'Saving needs your yes.\n\nDecided\n1. Postgres. Why: joins.\n\nAnswer yes.'
        log = [dict(self.PROMPT, uuid='a'), self.agent('Build it', 'orchestrator', run_in_background=True),
               self.spawned('Build it', 'o1')]
        self.assertIsNone(self.stop(log, session_id='sv1', background_tasks=self.RUNNING))  # the work runs
        log += [done('Build it', 'o1'), say('Report: built.'), self.calls('Skill'),
                self.agent('Save: build', 'worker-haiku', run_in_background=True), self.spawned('Save: build', 's1')]
        for tasks in (self.RUNNING, [dict(self.RUNNING[0], description='Save: build')]):
            out = self.stop(log, session_id='sv1', background_tasks=tasks, last_assistant_message='Report: built.')
            self.assertEqual((out or {}).get('decision'), 'block', tasks)  # only the save is in flight
        bare = [self.PROMPT, self.agent('Build it', 'orchestrator'), done('Build it', 'o1'), say('Report: built.'),
                self.agent('Save: build', 'worker-haiku', run_in_background=True)]  # no tool results logged
        self.assertIsNotNone(self.stop(bare, background_tasks=self.RUNNING, last_assistant_message='Report: built.'))
        self.assertIsNotNone(self.stop(bare, background_tasks=self.RUNNING * 2))  # asked while another agent still runs
        log += [self.WRAPPED, done('Save: build', 's1'), say(listed)]
        self.assertIsNone(self.stop(log, session_id='sv1', last_assistant_message=listed))  # the save list's turn
        nowrap = log[:-3] + [done('Save: build', 's1'), say(listed)]
        self.assertIsNone(self.stop(nowrap, session_id='sv2', last_assistant_message=listed))

    def test_entries_that_are_not_objects_are_skipped(self):
        junk = ['user', ['tool_use'], 'agentId wrap-up', 5, None]
        log = [self.PROMPT] + junk + [self.agent(), self.spawned('Build it')] + junk + [self.REPORT] + junk + [self.REPLY]
        self.assertEqual(self.stop(log)['decision'], 'block')

    RUNNING = [{'type': 'local_agent', 'status': 'running'}]
    REPLY = {'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': 'B answer'}]}}

    def prompt(self, uuid, text):
        return dict(self.PROMPT, uuid=uuid, message={'content': [{'type': 'text', 'text': text}]})

    def open_log(self, session):
        """A run left open by a stop with work in flight."""
        log = [self.prompt('a', 'start the long job'), self.calls('Agent')]
        self.assertIsNone(self.stop(log, session_id=session, background_tasks=self.RUNNING))
        return log

    def open_runs(self, session):
        return [f for f in os.listdir(wrapup.STATE) if f == f'wrapup-{session}']

    def test_a_chat_turn_with_no_work_running_or_just_finished_gets_no_wrapup(self):
        log = self.open_log('c1') + [self.prompt('b', 'quick question'), self.REPLY]
        self.assertIsNone(self.stop(log, session_id='c1', background_tasks=self.RUNNING))  # work still runs
        self.assertIsNone(self.stop(log, session_id='c1'))  # the work ended in no turn of this chat
        self.assertEqual(self.open_runs('c1'), [])
        log = self.open_log('c2') + [self.prompt('b', 'what is in it?'), self.calls('Read'), self.REPLY]
        self.assertIsNone(self.stop(log, session_id='c2'))

    def test_asks_on_the_turn_a_run_finishes(self):
        log = self.open_log('f1') + [self.prompt('b', 'quick question'), self.REPLY, self.REPORT, self.calls('Read')]
        self.assertIsNotNone(self.stop(log, session_id='f1'))
        self.assertEqual(self.open_runs('f1'), [])
        mid = {'type': 'attachment', 'attachment': {'type': 'queued_command', 'prompt': '<task-notification>',
                                                    'commandMode': 'task-notification'}}
        log = self.open_log('f2') + [self.prompt('b', 'and?'), self.calls('Read'), mid, self.REPLY]
        self.assertIsNotNone(self.stop(log, session_id='f2'))  # the report arrived while the chat was busy

    def test_the_request_asks_only_for_what_changed(self):
        log = self.open_log('d1') + [self.prompt('b', 'quick question'), self.REPLY, self.REPORT]
        reason = self.stop(log, session_id='d1')['reason']
        for text in ('start the long job', 'quick question', 'Cover each', 'whole run'):
            self.assertNotIn(text, reason)
        for text in ('only what changed since', 'left out when empty', 'no colons', '`Usage:` line'):
            self.assertIn(text, reason)

    MID = {'type': 'attachment', 'attachment': {'type': 'queued_command', 'commandMode': 'task-notification',
                                                'prompt': '<task-notification>'}}
    WRAPPED = {'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': '## Wrap-up\nok'}]}}

    def handback(self, agent='a1'):
        """A subagent's final report, in the shape Claude Code logs it."""
        return {'type': 'user', 'isMeta': True, 'isSidechain': False,
                'origin': {'kind': 'peer', 'from': agent, 'senderTaskId': agent, 'name': 'worker-sonnet', 'handback': True},
                'message': {'role': 'user', 'content': 'Another Claude session sent a message:\n'
                            f'<agent-message from="{agent}">\n[Subagent hand-back] report'}}

    def spawned(self, what, agent='a1'):
        return {'type': 'user', 'toolUseResult': {'agentId': agent, 'description': what, 'isAsync': True},
                'message': {'content': [{'type': 'tool_result'}]}}

    def test_a_report_that_arrives_mid_turn_after_a_wrapup_asks_again(self):
        built = [self.PROMPT, self.calls('Agent'), self.REPORT, self.WRAPPED]
        self.assertIsNotNone(self.stop(built + [self.MID, self.REPLY]))
        save = dict(self.MID, attachment=dict(self.MID['attachment'],
                    prompt='<task-notification>\n<summary>Agent "Save: x" finished</summary>'))
        self.assertIsNone(self.stop(built + [save, self.REPLY]))
        self.assertIsNone(self.stop([self.PROMPT, self.calls('Agent'), self.prompt('b', 'and?'), save, self.REPLY]))

    def test_a_subagent_hand_back_counts_as_work_finishing(self):
        log = [self.PROMPT, self.calls('Agent'), self.spawned('Build it'), self.REPLY]
        self.assertIsNotNone(self.stop(log + [self.WRAPPED, self.handback(), self.REPLY]))
        saved = [self.PROMPT, self.calls('Agent'), self.REPORT, self.WRAPPED, self.spawned('Save: x', 's1')]
        self.assertIsNone(self.stop(saved + [self.handback('s1'), self.REPLY]))
        running = [self.PROMPT, self.calls('Agent'), self.spawned('Save: x', 's1')]  # no wrap-up yet
        self.assertIsNone(self.stop(running + [self.handback('s1'), self.REPLY], background_tasks=self.RUNNING))
        mid = {'type': 'attachment', 'attachment': {'type': 'queued_command', 'commandMode': 'prompt', 'isMeta': True,
                                                    'origin': self.handback()['origin'], 'prompt': 'report'}}
        self.assertIsNotNone(self.stop(log + [self.WRAPPED, mid, self.REPLY]))

    def test_a_worker_that_is_no_save_does_not_make_later_turns_saves(self):
        built = [self.PROMPT, self.calls('Agent'), self.spawned('Build it'), self.REPLY]
        self.assertIsNotNone(self.stop(built + [self.REPORT, self.REPLY]))
        log = self.open_log('n1') + [self.spawned('Build it'), self.prompt('b', 'and?'), self.MID, self.REPLY]
        self.assertIsNotNone(self.stop(log, session_id='n1'))

    def test_a_task_notification_after_the_hand_back_of_its_agent_is_not_new_work(self):
        note = ('<task-notification>\n<task-id>a1</task-id>\n<summary>Agent "Build it" finished</summary>\n'
                '<result>This agent\'s report was delivered to you as a message.</result>')
        own = dict(self.REPORT, message={'content': note})
        mid = dict(self.MID, attachment=dict(self.MID['attachment'], prompt=note))
        for turn, session in (([own], 'n2'), ([self.prompt('b', 'and?'), mid], 'n3')):
            for before, check in (([self.handback()], self.assertIsNone), ([], self.assertIsNotNone)):
                spawn = self.open_log(session) + [self.spawned('Build it')]  # held open, so a mid-turn report is in the run
                check(self.stop(spawn + before + [self.WRAPPED] + turn + [self.REPLY], session_id=session))

    def test_later_news_from_an_agent_that_handed_back_is_new_work(self):
        note = '<task-notification>\n<task-id>a1</task-id>\n<summary>Agent "Build it" failed</summary>'
        own = dict(self.REPORT, message={'content': note})
        mid = dict(self.MID, attachment=dict(self.MID['attachment'], prompt=note))
        for turn, session in (([own], 'n4'), ([self.prompt('b', 'and?'), mid], 'n5')):
            log = self.open_log(session) + [self.spawned('Build it'), self.handback(), self.WRAPPED]
            self.assertIsNotNone(self.stop(log + turn + [self.REPLY], session_id=session), session)

    NO_IDS = ({}, {'agentId': None}, {'agentId': ''})

    def test_a_save_with_no_id_does_not_claim_a_hand_back_with_no_id(self):
        for ids in self.NO_IDS:
            save = {'type': 'user', 'toolUseResult': dict(ids, description='Save: x'),
                    'message': {'content': [{'type': 'tool_result'}]}}
            back = self.handback()
            back['origin'].pop('senderTaskId')
            if ids:
                back['origin']['senderTaskId'] = ids['agentId']
            log = [self.PROMPT, self.calls('Agent'), self.REPORT, self.WRAPPED, save, back, self.REPLY]
            self.assertIsNotNone(self.stop(log), ids)

    def test_a_turn_does_not_inherit_the_work_of_the_turn_before(self):
        save_note = dict(self.REPORT, message={'content': '<task-notification>\n<summary>Agent "Save: x" finished</summary>'})
        done = [self.PROMPT, self.calls('Agent'), self.REPORT, self.REPLY]
        self.assertIsNone(self.stop(done + [save_note, self.REPLY]))
        self.assertIsNone(self.stop(done + [self.spawned('Save: x', 's1'), self.handback('s1'), self.REPLY]))
        other = dict(self.handback(), origin={'kind': 'peer', 'from': 'z'})  # another session's message, no report
        self.assertIsNone(self.stop(done + [other, self.REPLY]))
        eight = self.calls(*['Bash'] * 8)
        self.assertIsNone(self.stop([self.PROMPT, eight, other, eight]))

    def test_only_real_servers_are_ignored(self):
        def busy(command):  # still in flight, so the round has not ended and no wrap-up is asked
            return self.stop([self.PROMPT, self.calls('Agent')], background_tasks=[{'type': 'shell', 'command': command}]) is None
        for command in ('npm run dev', 'npm start', 'yarn start:dev', 'pnpm --filter web dev', 'next dev -p 3000', 'vite', 'python3 -m http.server 8000', 'python manage.py runserver', 'uvicorn app:app --reload', 'flask run', 'npx serve -s build', 'node server.js', 'tsc --watch', 'mkdocs serve', 'cd web && npm run preview', 'node src/server.js', 'python3 server.py'):
            self.assertFalse(busy(command), command)
        for command in ('python train.py --start-epoch 3', 'python eval.py --split dev', 'vite build', 'pytest test_server.py', 'python sync.py --server-url http://x', './run_benchmark.sh --no-watch', 'python preview_report.py', 'pytest tests/server.py', 'node scripts/migrate-server.js'):
            self.assertTrue(busy(command), command)

    @staticmethod
    def said(text):
        return {'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': text}]}}

    @staticmethod
    def reported(agent, report):
        """A subagent's final report with its text, in the shape Claude Code logs it."""
        body = '\n'.join('  ' + line for line in report.split('\n'))
        return {'type': 'user', 'isMeta': True, 'isSidechain': False,
                'origin': {'kind': 'peer', 'from': agent, 'senderTaskId': agent, 'handback': True, 'body': body,
                           'handbackReportText': report, 'name': 'worker-haiku'},
                'message': {'role': 'user', 'content': 'Another Claude session sent a message:\n'
                            f'<agent-message from="{agent}">\n[Subagent hand-back] The report follows:\n{body}'}}

    @staticmethod
    def launched(what, agent, status='async_launched'):
        return {'type': 'user', 'toolUseResult': {'agentId': agent, 'description': what, 'isAsync': status != 'completed',
                                                  'status': status},
                'message': {'content': [{'type': 'tool_result', 'tool_use_id': 't-' + agent, 'content': 'ok'}]}}

    @staticmethod
    def notified(what, task, result='', how='finished'):
        return {'type': 'user', 'origin': {'kind': 'task-notification'}, 'message': {'content': (
            f'<task-notification>\n<task-id>{task}</task-id>\n<status>completed</status>\n'
            f'<summary>Agent "{what}" {how}</summary>\n<result>{result}</result>\n</task-notification>')}}

    LIST = '```\nDecided\n1. Postgres for the store. Why: the reports join tables.\n2. One login page.\n```'
    SHOWN = 'The list is long because two notes changed.\n\n' + LIST + '\n\nAnswer `yes`, or by number.'

    def built(self, session):
        """A round whose build reported while a worker fetching the save list text still ran."""
        log = [dict(self.PROMPT, uuid='a'), self.agent('Build the form', 'orchestrator', run_in_background=True),
               self.launched('Build the form', 'b1')]
        self.assertIsNone(self.stop(log, session_id=session, background_tasks=self.RUNNING))
        log += [self.reported('b1', 'Built the form and its tests pass.'),
                self.agent('Return the save list text', 'worker-haiku', run_in_background=True),
                self.launched('Return the save list text', 'h1'), self.said('Built. The save list comes next.')]
        self.assertIsNotNone(self.stop(log, session_id=session, background_tasks=self.RUNNING))  # the build finished
        return log

    def test_a_save_list_a_helper_returned_is_a_saves_turn(self):
        """Seen live: main sent a worker that is no `Save:` worker to return the save list word for word, then
        relayed it. That turn ends on the list, so it gets no wrap-up."""
        log = self.built('sl1') + [self.reported('h1', self.LIST), self.said(self.SHOWN)]
        self.assertIsNone(self.stop(log, session_id='sl1', last_assistant_message=self.SHOWN))
        note = self.built('sl2') + [self.notified('Return the save list text', 'h1', self.LIST), self.said(self.SHOWN)]
        self.assertIsNone(self.stop(note, session_id='sl2', last_assistant_message=self.SHOWN))

    def test_a_save_list_from_a_foreground_or_background_save_is_a_saves_turn(self):
        fore = [self.PROMPT, self.agent('Build it'), self.REPORT, self.said('Built.'),
                dict(self.PROMPT, message={'content': 'save'}), self.calls('Skill'),
                self.agent('Save: prepare', 'worker-haiku', run_in_background=False),
                self.launched('Save: prepare', 's1', 'completed'), self.said(self.SHOWN)]
        self.assertIsNone(self.stop(fore, last_assistant_message=self.SHOWN))
        back = self.built('sl3')[:-3] + [self.agent('Save: prepare', 'worker-haiku', run_in_background=True),
                                         self.launched('Save: prepare', 's1'), self.said('Built. Saving next.')]
        out = self.stop(back, session_id='sl3', background_tasks=self.RUNNING)
        self.assertEqual(out['decision'], 'block')  # only the save is in flight, so the build's round ended
        back += [self.WRAPPED]
        for came in (self.reported('s1', self.LIST), self.notified('Save: prepare', 's1', self.LIST)):
            self.assertIsNone(self.stop(back + [came, self.said(self.SHOWN)], session_id='sl3',
                                        last_assistant_message=self.SHOWN), came['origin']['kind'])

    def test_a_save_list_in_the_turn_a_real_worker_reported_still_gets_its_wrapup(self):
        """The list is shown in the turn a build reported, or in a report that holds a list after its summary."""
        log = self.built('sl4')[:-3] + [self.reported('b2', 'Built the login page.'), self.calls('Skill'),
                                        self.agent('Save: prepare', 'worker-haiku', run_in_background=False),
                                        self.launched('Save: prepare', 's1', 'completed'), self.said(self.SHOWN)]
        self.assertEqual(self.stop(log, session_id='sl4', last_assistant_message=self.SHOWN)['decision'], 'block')
        mixed = 'Built the login page and its tests pass.\n\n' + self.LIST
        for came in (self.reported('h1', mixed), self.notified('Return the save list text', 'h1', mixed)):
            log = self.built('sl5') + [came, self.said(self.SHOWN)]
            out = self.stop(log, session_id='sl5', last_assistant_message=self.SHOWN)
            self.assertEqual((out or {}).get('decision'), 'block', came['origin']['kind'])

    def test_a_real_report_that_opens_on_a_list_group_still_gets_its_wrapup(self):
        """Reviewer: a build orchestrator's report may open on `## Decided` and main may repeat it. Only a worker whose
        call says "save list" returns a save list, so this round is asked."""
        body = '\n1. Added the retry to sync.py and 14 tests pass.\n2. Migration 004 applied locally.\n'
        for i, group in enumerate(('Decided', '## Decided', '**Decided:**', 'Specs', '## Specs', 'Dropped',
                                   'For later', '**Needs your call**')):
            report = group + body
            for came in (self.reported('b1', report), self.notified('Build the form', 'b1', report)):
                log = [dict(self.PROMPT, uuid='a'), self.agent('Build the form', 'orchestrator', run_in_background=True),
                       self.launched('Build the form', 'b1'), came, self.said(report)]
                out = self.stop(log, session_id=f'rl{i}', last_assistant_message=report)
                self.assertEqual((out or {}).get('decision'), 'block', (group, came['origin']['kind']))
        mixed = 'Decided\n1. Postgres.\n\n## Build results\nShipped 4 files, 40 tests pass.'
        log = [dict(self.PROMPT, uuid='a'), self.agent('Build it', 'orchestrator', run_in_background=True),
               self.launched('Build it', 'b1'), self.reported('b1', mixed), self.said(mixed)]
        self.assertEqual(self.stop(log, session_id='rlm', last_assistant_message=mixed)['decision'], 'block')

    def test_only_a_call_that_says_save_list_returns_a_save_list(self):
        """A worker whose call says "save" but not "save list" (such as "Finish the save shrink") reports work, even
        when its report opens on `Decided` then `1.`. The live call that did return the list said "save list"."""
        report = 'Decided\n1. Cut the old notes.\n2. Shrank STATE.md to 40 lines.\n'
        for desc in ('Finish the save shrink', 'Save shrink round 2', 'Fix the saved file'):
            for came in (self.reported('b1', report), self.notified(desc, 'b1', report)):
                log = [dict(self.PROMPT, uuid='a'), self.agent(desc, 'orchestrator', run_in_background=True),
                       self.launched(desc, 'b1'), came, self.said(report)]
                out = self.stop(log, session_id='ss1', last_assistant_message=report)
                self.assertEqual((out or {}).get('decision'), 'block', (desc, came['origin']['kind']))
        for desc in ('Return reversal save list text', 'Return the SAVE LIST text'):   # the first is the live call
            log = [dict(self.PROMPT, uuid='a'), self.agent(desc, 'worker-haiku', run_in_background=True),
                   self.launched(desc, 'h1'), self.reported('h1', self.LIST), self.said(self.SHOWN)]
            self.assertIsNone(self.stop(log, session_id='ss2', last_assistant_message=self.SHOWN), desc)

    def started(self, what, agent, kind='orchestrator'):
        """An Agent call and its tool result, tied by the call's id as Claude Code logs them."""
        call = self.agent(what, kind, run_in_background=True)
        call['message']['content'][0]['id'] = 't-' + agent
        return [call, self.launched(what, agent)]

    def two(self):
        return [dict(self.PROMPT, uuid='a')] + self.started('Build A', 'a1') + self.started('Build B', 'b1') + [self.REPLY]

    def mid_turn(self, report):
        """The same report when it arrives while main is working: an attachment that holds the text as its prompt."""
        return {'type': 'attachment', 'attachment': {'type': 'queued_command', 'commandMode': 'prompt', 'isMeta': True,
                                                     'origin': {k: v for k, v in report['origin'].items() if k not in (
                                                         'body', 'handbackReportText')},
                                                     'prompt': report['message']['content']}}

    def test_an_agent_that_finishes_while_another_runs_gets_its_wrapup(self):
        for i, came in enumerate((self.reported('a1', 'Built A.'), self.notified('Build A', 'a1', 'Built A.'))):
            log = self.two() + [came, self.said('A is built.')]
            out = self.stop(log, session_id=f'mw{i}', background_tasks=self.RUNNING)
            self.assertEqual((out or {}).get('decision'), 'block', came['origin']['kind'])
            self.assertNotIn('All work in this round has finished', out['reason'])
            self.assertIn('only what changed since', out['reason'])
            self.assertEqual(self.open_runs(f'mw{i}'), [f'wrapup-mw{i}'])  # the round itself is still open
            log += [self.WRAPPED]
            self.assertIsNone(self.stop(log, session_id=f'mw{i}', background_tasks=self.RUNNING, stop_hook_active=True))
            self.assertIsNone(self.stop(log, session_id=f'mw{i}', background_tasks=self.RUNNING))
            log += [self.prompt('b', 'how is B going?'), self.REPLY]
            self.assertIsNone(self.stop(log, session_id=f'mw{i}', background_tasks=self.RUNNING))
            log += [self.reported('b1', 'Built B.'), self.said('B is built.')]
            self.assertIsNotNone(self.stop(log, session_id=f'mw{i}'))  # the second finish, later
            self.assertIsNone(self.stop(log + [self.WRAPPED], session_id=f'mw{i}'))

    def test_a_finish_that_was_asked_about_once_is_not_asked_about_again(self):
        """Main ignored the request. The next turn holds no report, so the hook stays silent."""
        log = self.two() + [self.reported('a1', 'Built A.'), self.said('A is built.')]
        self.assertIsNotNone(self.stop(log, session_id='ig1', background_tasks=self.RUNNING))
        self.assertIsNone(self.stop(log, session_id='ig1', background_tasks=self.RUNNING, stop_hook_active=True))
        for turn in (self.prompt('b', 'and?'), self.notified('Save: x', 's9')):
            self.assertIsNone(self.stop(log + [turn, self.REPLY], session_id='ig1', background_tasks=self.RUNNING))

    def test_an_agent_that_waits_on_its_own_background_work_has_not_finished(self):
        """Seen live: an orchestrator that ends a turn while its workers run sends a notice, and its report later."""
        for i, what in enumerate(('Build A', 'Build the "A" page')):
            log = self.two()[:1] + self.started(what, 'a1') + self.started('Build B', 'b1') + [self.REPLY]
            log += [self.notified(what, 'a1', 'Two workers run.', 'is waiting on its own background work'), self.REPLY]
            self.assertIsNone(self.stop(log, session_id=f'wb{i}', background_tasks=self.RUNNING), what)
            log += [self.notified(what, 'a1', 'It said "Agent "B" is waiting on its own background work".'), self.REPLY]
            self.assertIsNotNone(self.stop(log, session_id=f'wb{i}', background_tasks=self.RUNNING), what)

    def test_agents_that_finish_together_get_one_wrapup(self):
        a, b = self.reported('a1', 'Built A.'), self.reported('b1', 'Built B.')
        log = self.two() + self.started('Build C', 'c1')
        for came in ([a, b], [a, self.said('Reading.'), self.mid_turn(b)]):
            turn = log + came + [self.said('Both are built.')]
            self.assertIsNotNone(self.stop(turn, session_id='tg1', background_tasks=self.RUNNING))
            self.assertIsNone(self.stop(turn + [self.WRAPPED], session_id='tg1', background_tasks=self.RUNNING))
        quiet = [a, self.reported('b1', 'HANDOFF: docs/plans/b.md\nGoal: B.')]
        self.assertIsNotNone(self.stop(log + quiet + [self.REPLY], session_id='tg1', background_tasks=self.RUNNING))

    def test_a_report_that_arrives_mid_turn_is_asked_about_while_others_run(self):
        log = self.two() + [self.prompt('b', 'and?'), self.calls('Read'), self.mid_turn(self.reported('a1', 'Built A.'))]
        self.assertIsNotNone(self.stop(log + [self.REPLY], session_id='mt1', background_tasks=self.RUNNING))
        log = self.two() + [self.WRAPPED, self.mid_turn(self.reported('a1', 'Built A.')), self.REPLY]
        self.assertIsNotNone(self.stop(log, session_id='mt1', background_tasks=self.RUNNING))

    def test_a_report_that_ends_on_a_handoff_block_waits_for_the_chains_end(self):
        end = '\nGoal: build A.\nLeft: step 3.'
        for text in ('HANDOFF: docs/plans/a.md' + end, 'Half built.\n\n**HANDOFF:** docs/plans/a.md' + end,
                     *('Half built.\n\n' + head + end for head in (
                         '## HANDOFF', '**HANDOFF**', 'HANDOFF', 'HANDOFF:', '## HANDOFF: docs/plans/a.md', '### Handoff',
                         '**HANDOFF block**', 'HANDOFF BLOCK:', '---\n## HANDOFF  '))):
            report = self.reported('a1', text)
            for came in (report, self.mid_turn(report), self.notified('Build A', 'a1', text)):
                log = self.two()[:3] + [came] + self.started('Build A, part 2', 'a2') + [self.said('The next one started.')]
                self.assertIsNone(self.stop(log, session_id='ho1', background_tasks=self.RUNNING), text)
            log += [self.reported('a2', 'Built A.'), self.said('A is built.')]
            self.assertIsNotNone(self.stop(log, session_id='ho1'))
        for text in ('Built A. The HANDOFF: line now parses.', 'HANDOFF blocks are now read in every form.',
                     'Built A.\nHandoff is quicker now.', 'Built A.\nHANDOFF: none\nAll 14 tests pass.',
                     'Built A.\n\n## HANDOFF\n\nNone needed.', 'Built A.\n- **HANDOFF:** none'):
            spoken = self.two() + [self.reported('a1', text), self.REPLY]
            self.assertIsNotNone(self.stop(spoken, session_id='ho2', background_tasks=self.RUNNING), text)

    def test_a_save_or_a_lookup_that_finishes_while_others_run_gets_no_wrapup(self):
        for what, kind in (('Save: the store', 'worker-haiku'), ('Find the config', 'Explore'),
                           ('Look up the limit', 'web-researcher')):
            log = self.two() + self.started(what, 'q1', kind)
            for came in (self.reported('q1', 'Found it.'), self.notified(what, 'q1', 'Found it.')):
                self.assertIsNone(self.stop(log + [came, self.REPLY], session_id='lk1', background_tasks=self.RUNNING), what)

    def test_a_lookup_after_a_wrapup_is_no_new_work(self):
        log = self.two()[:3] + [self.reported('a1', 'Built A.'), self.WRAPPED]
        log += self.started('Find it', 'q1', 'Explore')
        self.assertIsNone(self.stop(log + [self.reported('q1', 'Found it.'), self.REPLY], session_id='lk2'))
        self.assertIsNotNone(self.stop(log + self.started('Build C', 'c1') + [self.reported('c1', 'Built C.'), self.REPLY]))

    def test_the_written_rule_names_the_same_moments_as_the_hook(self):
        rule = wrapup.wrapup_rule()
        for text in ('finishes its task, even while others still run', 'One covers all that finished together', 'a small lookup',
                     'a save worker', 'ends on a `HANDOFF:` block'):
            self.assertIn(text, rule)
        self.assertNotIn('last running agent', rule)

    def test_an_unreadable_task_list_stays_silent(self):
        log = self.two() + [self.reported('a1', 'Built A.'), self.REPLY]
        for tasks in (None, 'x', [1]):
            self.assertIsNone(self.stop(log, session_id='ur1', background_tasks=tasks), tasks)

    def test_a_long_run_of_newlines_in_a_report_is_fast(self):
        for text in ('Decided' + '\n' * 20000 + 'x', '#' * 100000, '\n' * 20000 + 'Decided\n1. x'):
            began = time.process_time()
            wrapup.LIST_REPORT.search(text)
            self.assertLess(time.process_time() - began, 0.2, text[:10])
        for text in ('HANDOFF' + '\n' * 100000 + 'x', 'HANDOFF' + ' ' * 100000 + 'x', '#' * 100000, '\n' * 100000,
                     'HANDOFF x\n' * 10000):
            began = time.process_time()
            wrapup.HANDED_ON.search(text)
            self.assertLess(time.process_time() - began, 0.2, text[:10])
