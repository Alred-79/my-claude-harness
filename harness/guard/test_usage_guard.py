"""The usage reading, the guard, both hooks together and autosave."""
import datetime, json, os, subprocess, sys, tempfile, time, unittest, unittest.mock, zoneinfo
from testkit import HERE, TMP, data, pre, own_state, local_zone, usage, guard, burst, project, autosave


class Usage(unittest.TestCase):
    def test_parse(self):
        d = usage.parse('Current session: 6% used · 14m of 5h · resets Dec 12 at 11pm (America/New_York)\n'
                        'Current week (all models): 59% used · day 5 of 7 · resets Dec 15 at 5:30am (x)\n'
                        'Current week (Fable): 3% used')
        self.assertEqual((d['session']['pct'], d['week']['pct']), (6.0, 59.0))
        t = datetime.datetime.fromtimestamp(d['week']['resets_at'])
        self.assertEqual((t.month, t.day, t.hour, t.minute), (12, 15, 5, 30))

    def test_reset_time_uses_the_printed_zone(self):
        now = datetime.datetime(2026, 12, 13, 12, 0)
        for zone in ('Asia/Tokyo', 'America/Los_Angeles'):
            want = datetime.datetime(2026, 12, 15, 5, 0, tzinfo=zoneinfo.ZoneInfo(zone)).timestamp()
            self.assertEqual(usage.reset_epoch(f'resets Dec 15 at 5am ({zone})', now), want, zone)

    LINES = ('Current session: 87% used · 4h 25m of 5h · resets {} (America/New_York)',
             'Current week (all models): 97% used · day 1 of 7 · resets {} (America/New_York)')

    def test_reset_time_with_and_without_a_year(self):
        zone = zoneinfo.ZoneInfo('America/New_York')
        late, early, summer = (datetime.datetime(*d, tzinfo=zone).astimezone().replace(tzinfo=None)   # local, as now() gives it
                               for d in ((2026, 12, 30, 12), (2027, 1, 2, 12), (2027, 7, 1, 12)))
        for now, said, want in (
                (late, 'Jan 5, 2027 at 5am', (2027, 1, 5, 5)), (late, 'Jan 5 at 5am', (2027, 1, 5, 5)),
                (late, 'Dec 31, 2026 at 4:10am', (2026, 12, 31, 4, 10)), (late, 'Dec 31 at 4:10am', (2026, 12, 31, 4, 10)),
                (early, 'Dec 31, 2026 at 11:30pm', (2026, 12, 31, 23, 30)), (early, 'Dec 31 at 11:30pm', (2026, 12, 31, 23, 30)),
                (early, 'Jan 5, 2027 at 5am', (2027, 1, 5, 5)), (early, 'Jan 5 at 5am', (2027, 1, 5, 5)),
                (summer, 'Jul 6, 2027 at 12pm', (2027, 7, 6, 12)), (summer, 'Jul 6 at 12am', (2027, 7, 6, 0)),
                (late, 'Jan 5, 2028 at 5am', (2028, 1, 5, 5)), (late, 'Dec 31, 2025 at 5am', (2025, 12, 31, 5))):   # as stated
            for line in self.LINES:
                with self.subTest(now=f'{now:%Y-%m-%d}', said=said, line=line[:15]):
                    got = usage.reset_epoch(line.format(said), now)
                    self.assertEqual(got, datetime.datetime(*want, tzinfo=zone).timestamp())

    def test_parse_reads_a_reset_with_a_year_in_both_windows(self):
        want = datetime.datetime(2027, 1, 1, 1, 10, tzinfo=zoneinfo.ZoneInfo('America/New_York')).timestamp()
        read = usage.parse('\n'.join(line.format('Jan 1, 2027 at 1:10am') for line in self.LINES))
        self.assertEqual(read, {'session': {'pct': 87.0, 'resets_at': want}, 'week': {'pct': 97.0, 'resets_at': want}})

    def test_a_reset_that_is_no_date_is_unknown_and_keeps_the_percentage(self):
        now = datetime.datetime(2026, 12, 30, 12)
        for said in ('Jan 5, 0000 at 5am', 'Jan 5, 99999 at 5am', 'Feb 30, 2027 at 5am', 'Feb 30 at 5am', 'Feb 29, 2027 at 5am',
                     'Jan 99999999999999999999 at 5am', 'Jan 5, 2027 at 5:99am', 'Foo 5, 2027 at 5am', 'Jan 5, soon at 5am'):
            for line in self.LINES:
                self.assertIsNone(usage.reset_epoch(line.format(said), now), said)
            self.assertEqual(usage.parse(self.LINES[1].format(said)), {'week': {'pct': 97.0, 'resets_at': None}}, said)

    def test_expired_window_is_empty(self):
        self.assertEqual(usage.percent(data(99, resets=time.time() - 5), 'session'), 0.0)

    def test_a_usage_file_of_the_wrong_shape_counts_as_missing_and_heals(self):
        own_state(self)
        good = dict(data(99), at=time.time())
        burst.write('usage.json', good)
        self.assertEqual(usage.cached(), good)
        for end in (None, [], {}):   # no reset time to read, but the percentage holds
            burst.write('usage.json', dict(good, session={'pct': 99, 'resets_at': end}))
            self.assertEqual(usage.percent(usage.cached(), 'session'), 99, end)
        bad = [(value, None) for value in ([1], [], 'text', 7, True, {'at': time.time(), 'session': {}})]
        # a sound window still counts, as an old reading, so that a broken part lifts no guard
        bad += [(dict(good, at=at), dict(good, at=0)) for at in ('x', None, [], {}, True)]
        bad += [(dict(good, **{key: window}), {other: good[other], 'at': 0}) for key, other in (('session', 'week'), ('week', 'session'))
                for window in ('x', 7, None, [], {}, {'pct': '99'}, {'pct': None}, {'pct': 99, 'resets_at': 'x'})]
        for value, left in bad:
            burst.write('usage.json', value)
            burst.remove('probe.lock')
            with unittest.mock.patch.object(usage.subprocess, 'Popen') as probe:
                usage.refresh_in_background()
            self.assertEqual((usage.cached(), probe.call_count), (left, 1), value)

    def test_odd_records_in_the_history_are_dropped_and_the_others_kept(self):
        own_state(self)
        now = time.time()
        good = {'at': now - 60, 'pct': 9.0, 'end': now + 900}
        reading = dict(data(12, resets=now + 900), at=now)
        for value, kept in (([7, good, None, dict(good, at=None), dict(good, pct='x'), {'at': now}], 1), ({'a': 1}, 0), ('x', 0), (7, 0)):
            burst.write('history.json', value)
            self.assertEqual(burst.rise(reading), 3 if kept else 0, value)
            usage.remember(reading)
            self.assertEqual(burst.read('history.json'), [good] * kept + [{'at': now, 'pct': 12, 'end': now + 900}], value)


class Guard(unittest.TestCase):
    def setUp(self):
        own_state(self)   # the hard limit sets the usage hold, which must not reach other tests

    def test_quiet_below_soft(self):
        self.assertIsNone(guard.decide(pre('Agent', 'a'), data(89), False))

    def test_soft_blocks_new_agents_only_and_warns_once(self):
        d = data(91, resets=time.time() + 1111)
        out = guard.decide(pre('Agent', 'b'), d, False)
        self.assertEqual(out['hookSpecificOutput']['permissionDecision'], 'deny')
        self.assertIsNone(guard.decide(pre('Bash', 'b'), d, False))
        post = dict(hook_event_name='PostToolUse', tool_name='Bash', session_id='b')
        self.assertIn('handoff', guard.decide(post, d, False)['hookSpecificOutput']['additionalContext'])
        self.assertIsNone(guard.decide(post, d, False))

    def test_hard_stops_interactive_once(self):
        d = data(96, resets=time.time() + 2222)
        out = guard.decide(pre('Bash', 'c'), d, False)
        self.assertEqual((out['continue'], out['hookSpecificOutput']['permissionDecision']), (False, 'deny'))
        self.assertIsNone(guard.decide(pre('Bash', 'c'), d, False))

    def test_unattended_stays_stopped(self):
        d = data(94, resets=time.time() + 3333)
        for _ in range(2):
            self.assertEqual(guard.decide(pre('Bash', 'u'), d, True)['hookSpecificOutput']['permissionDecision'], 'deny')

    def test_weekly_limit_counts(self):
        out = guard.decide(pre('Workflow', 'w'), data(5, week=97), False)
        self.assertEqual(out['hookSpecificOutput']['permissionDecision'], 'deny')

    def test_w1_the_week_acts_at_97(self):
        def said(out):
            out = out or {}
            return ('stop' if out.get('continue') is False else out.get('hookSpecificOutput', {}).get('permissionDecision')
                    or ('note' if out else None))
        for unattended in (False, True):
            for agent in ({}, {'agent_id': 'w'}):
                for week, spawn, note, call in ((96, None, None, None), (96.9, None, None, None), (97, 'deny', 'note', None),
                                                (98, 'stop', 'note', 'stop')):
                    name = f'{unattended}-{len(agent)}-{week}'
                    d = data(5, week=week)
                    post = dict(hook_event_name='PostToolUse', tool_name='Bash', session_id=name, **agent)
                    self.assertEqual(said(guard.decide(pre('Agent', f'{name}-a', **agent), d, unattended)), spawn, name)
                    self.assertEqual(said(guard.decide(post, d, unattended)), note, name)
                    self.assertIsNone(guard.decide(post, d, unattended), name)   # once in a 5-hour window
                    self.assertEqual(said(guard.decide(pre('Bash', name, **agent), d, unattended)), call, name)

    def test_w4_the_message_names_the_weekly_reset(self):
        end = datetime.datetime(2030, 1, 8, 9, 0, tzinfo=zoneinfo.ZoneInfo('America/New_York')).timestamp()
        week = 'weekly usage is at 97% and has room again after the weekly reset'
        when = ' (Tue 2030-01-08 09:00 local time)'
        def texts(name, session, week_pct, reset, hard):
            """The refusal, the note and the stop."""
            d = {'session': {'pct': session, 'resets_at': time.time() + 4000}, 'week': {'pct': week_pct, 'resets_at': reset}}
            post = dict(hook_event_name='PostToolUse', tool_name='Bash', session_id=name)
            stop = {key: dict(d[key], pct=pct) for key, pct in zip(d, hard)}
            with local_zone('America/New_York'):
                return (guard.decide(pre('Agent', name), d, False)['hookSpecificOutput']['permissionDecisionReason'],
                        guard.decide(post, d, False)['hookSpecificOutput']['additionalContext'],
                        guard.decide(pre('Bash', name), stop, False)['stopReason'])
        with unittest.mock.patch.object(burst, 'unattended', return_value=False):
            *early, stop = texts('week', 5, 97, end, (5, 98))
            for text in early:
                self.assertTrue(text.startswith(f'{week}{when}. Keep the reserve'), text)
            self.assertTrue(stop.startswith(f'{week.replace("97", "98")}{when}: stopped'), stop)
            *early, stop = texts('both', 91, 97, end, (95, 97))   # the 5-hour limit stops it, and the week is still named
            for text in early:
                self.assertTrue(text.startswith(f'5-hour usage is at 91% and {week}{when}. Keep'), text)
            self.assertTrue(stop.startswith(f'5-hour usage is at 95% and {week}{when}: stopped'), stop)
            for text in texts('unknown', 5, 97, None, (5, 98)):
                self.assertRegex(text, r'^weekly usage is at 9[78]% and has room again after the weekly reset[.:] ')
            *early, stop = texts('session', 91, 96, end, (95, 96))
            for text in early:
                self.assertTrue(text.startswith('5-hour usage is at 91%. Keep the reserve'), text)
            self.assertEqual(stop, '5-hour usage is at 95%: stopped to keep your reserve. Send another message to carry on.')


class BothHooks(unittest.TestCase):
    def test_parallel_agent_calls_start_exactly_up_to_thirty_six(self):
        """guard.py and route.py as Claude Code runs them: two processes per call, all at the same moment."""
        state = tempfile.mkdtemp(dir=TMP)
        ps = os.path.join(state, 'ps')
        with open(ps, 'w') as f:   # two runs going already, with pids no system has; nothing here can trip the burst
            f.write('99999991 00:10 claude -p a\n99999992 00:10 claude -p b\n')
        with open(os.path.join(state, 'usage.json'), 'w') as f:   # fresh, so guard.py starts no usage probe
            json.dump(dict(data(10), at=time.time()), f)
        env = {k: v for k, v in os.environ.items() if not k.startswith('CLAUDE')}
        env.update(CLAUDE_GUARD_STATE=state, CLAUDE_GUARD_PS=ps, CLAUDE_CONFIG_DIR=tempfile.mkdtemp(dir=TMP))
        def call(n, hooks=('guard.py', 'route.py')):
            hook = json.dumps(pre('Agent', f'chat{n % 10}', tool_input={'subagent_type': 'worker-haiku', 'model': 'haiku',
                                                                   'prompt': f'task {n}'},
                                  agent_id=f'o{n % 10}', agent_type='orchestrator'))   # a main chat stops at ten
            runs = [subprocess.Popen([sys.executable, os.path.join(HERE, h)], env=env, text=True, stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE) for h in hooks]
            for r in runs:
                r.stdin.write(hook)
                r.stdin.close()
            return runs
        calls = [call(n) for n in range(45)]
        started = 0
        for runs in calls:
            out = [r.stdout.read() for r in runs]
            self.assertEqual([r.stderr.read() for r in runs], ['', ''])
            for r in runs:
                r.wait(), r.stdout.close(), r.stderr.close()
            started += not any('"deny"' in o for o in out)
        self.assertEqual(started, 34)


class Autosave(unittest.TestCase):
    def setUp(self):
        self.path = os.path.join(tempfile.mkdtemp(dir=TMP), 't.jsonl')
        self.sid = os.path.basename(os.path.dirname(self.path))
        self.add(type='user', message={'content': 'use SQLite, not Postgres'})

    def add(self, **entry):
        with open(self.path, 'a') as f:
            f.write(json.dumps(entry) + '\n')

    def reply(self, tokens, *blocks):
        self.add(type='assistant', message={'model': 'claude-x', 'content': list(blocks),
                                            'usage': {'input_tokens': 5, 'cache_read_input_tokens': tokens - 5}})

    def save(self, sealed, done=None):
        """A save of this chat whose list was made at `sealed`; None while it is being prepared."""
        rec = {'id': 'one', 'made': 1, 'session': self.sid, 'sealed': sealed, 'list': '1. SQLite'}
        project.keep({**rec, 'done': time.time()} if done else rec)

    def asks(self, event='PostToolUse', env=None, **more):
        hook = dict(hook_event_name=event, session_id=self.sid, transcript_path=self.path, **more)
        return bool(autosave.decide(hook, env or {}))

    def prompt(self, env=None, **more):
        return self.asks('UserPromptSubmit', env, **more)

    def test_nothing_happens_below_350k(self):
        self.reply(349_999)
        self.assertEqual([self.prompt(), self.asks(), self.asks('Stop')], [False] * 3)

    def test_the_prompt_reminder_starts_at_350k(self):
        self.reply(350_000)
        out = autosave.decide(dict(hook_event_name='UserPromptSubmit', session_id=self.sid, transcript_path=self.path), {})
        self.assertEqual(out['hookSpecificOutput']['hookEventName'], 'UserPromptSubmit')
        self.assertIn('send a background save worker now', out['hookSpecificOutput']['additionalContext'])

    def test_every_prompt_past_350k_is_reminded(self):
        seen = []
        for tokens in (351_000, 360_000, 395_000):
            self.reply(tokens)
            seen.append(self.prompt())
        self.save(time.time(), done=True)
        self.assertEqual(seen + [self.prompt()], [True] * 4)

    def test_a_worker_report_is_not_reminded(self):
        self.reply(360_000)
        for report in ('<task-notification>\n<task-id>a1</task-id>\n</task-notification>',
                       '<agent-message from="a1">saved</agent-message>'):
            with self.subTest(report=report):
                self.assertFalse(self.prompt(prompt=report))

    def test_a_typed_prompt_is_reminded(self):
        self.reply(360_000)
        self.assertTrue(self.prompt(prompt='2 yes, drop 6'))

    def test_an_error_leaves_stdout_empty(self):
        for stdin in ('not json', json.dumps({'session_id': self.sid, 'hook_event_name': 'UserPromptSubmit'})):
            r = subprocess.run([sys.executable, os.path.join(HERE, 'autosave.py')], input=stdin, capture_output=True,
                               text=True, env=dict(os.environ, CLAUDE_UNATTENDED=''), timeout=60)
            self.assertEqual((r.returncode, r.stdout), (0, ''), stdin)
            self.assertIn('autosave skipped', r.stderr, stdin)

    def test_tool_calls_and_stops_do_not_repeat_it(self):
        self.reply(351_000)
        self.assertEqual([self.asks(), self.asks(), self.asks('Stop')], [True, False, False])
        self.reply(391_000)
        self.assertEqual([self.asks(), self.asks('Stop')], [False] * 2)

    def test_after_a_prompt_reminder_the_turn_is_not_reminded_again(self):
        self.reply(351_000)
        self.assertEqual([self.prompt(), self.asks(), self.asks('Stop')], [True, False, False])

    def test_a_long_turn_that_passes_350k_is_reminded_only_for_something_new(self):
        self.reply(391_000), self.save(1_000, done=True)
        self.add(type='user', timestamp='1970-01-01T00:10:00.000Z', message={'content': 'use SQLite'})
        self.assertFalse(self.asks())
        self.add(type='user', timestamp='1970-01-01T00:20:00.000Z', message={'content': 'drop the CSV export'})
        self.assertEqual([self.asks(), self.asks()], [True, False])

    def test_a_save_counts_only_once_it_was_applied(self):
        def text(tokens):
            self.reply(tokens)
            return autosave.decide(dict(hook_event_name='UserPromptSubmit', session_id=self.sid, transcript_path=self.path), {})['hookSpecificOutput']['additionalContext']
        self.reply(351_000, {'type': 'tool_use', 'id': 'toolu_1', 'name': 'Agent', 'input': {'description': 'Save: SQLite'}})
        self.save(None)
        self.assertIn('send a background save worker now', text(351_000))  # sent, but nothing is saved by that
        self.save(time.time())
        waiting = text(391_000)
        for said in ('answers a waiting save list, act on the answer', 'do not reprint it, only mention it in one line'):
            self.assertIn(said, waiting)
        self.save(time.time(), done=True)
        self.add(type='user', message={'content': 'no time on it'})  # unknown counts as unsaved
        self.assertIn('send a background save worker now', text(392_000))

    def test_a_compaction_starts_it_over(self):
        self.reply(391_000), self.asks(), self.add(type='system', subtype='compact_boundary')
        self.assertEqual([self.prompt(), self.asks()], [False] * 2)
        self.reply(351_000)
        self.assertTrue(self.asks())

    def test_it_leaves_workers_and_queued_runs_alone(self):
        self.reply(395_000)
        for event in ('UserPromptSubmit', 'PostToolUse', 'Stop'):
            self.assertFalse(self.asks(event, agent_id='w1'), event)
            self.assertFalse(self.asks(event, env={'CLAUDE_UNATTENDED': '1'}), event)
