"""Spawn logs, held jobs, folder notes and orchestrator handoffs."""
import contextlib, io, json, os, tempfile, time, unittest, unittest.mock
from testkit import HERE, TMP, data, cpu, pre, own_state, run_hooks, burst, route, pause, handslevel


class Spawns(unittest.TestCase):
    """Guardrails on Agent calls: parallel caps, the orchestrator's budget, no nested orchestrator, no duplicates."""
    n = 0

    def setUp(self):
        own_state(self)
        Spawns.n += 1
        self.sid = f'spawn{Spawns.n}'

    def spawn(self, kind='worker-sonnet', prompt=None, parent=None, parent_type=None, sid=None, description=None):
        extra = {k: v for k, v in (('agent_id', parent), ('agent_type', parent_type)) if v}
        args = {'subagent_type': kind, 'prompt': prompt or os.urandom(16).hex(), 'model': 'sonnet'}  # unrelated briefs
        if description is not None:
            args['description'] = description
        return route.decide(pre('Agent', sid or self.sid, tool_input=args, **extra))

    def event(self, name, child, kind='worker-sonnet', sid=None):
        return route.decide(dict(hook_event_name=name, session_id=sid or self.sid, agent_id=child, agent_type=kind))

    def denied(self, out):
        return (out or {}).get('hookSpecificOutput', {}).get('permissionDecision') == 'deny'

    def reason(self, out):
        return out['hookSpecificOutput']['permissionDecisionReason']

    def test_main_cap_and_a_finished_one_frees_a_slot(self):
        for _ in range(route.AGENTS_AT_ONCE):
            self.assertFalse(self.denied(self.spawn()))
        out = self.spawn()
        self.assertTrue(self.denied(out))
        self.assertIn('Wait', self.reason(out))
        self.assertIsNone(self.event('SubagentStart', 'c1'))
        self.assertIsNone(self.event('SubagentStop', 'c1'))
        self.assertFalse(self.denied(self.spawn()))

    def told(self, sid=None):
        """What a prompt adds for the model, '' when nothing."""
        out = route.decide(dict(hook_event_name='UserPromptSubmit', session_id=sid or self.sid, prompt='and now?'))
        return ((out or {}).get('hookSpecificOutput') or {}).get('additionalContext') or ''

    def test_a_prompt_names_the_running_count_only_near_a_limit(self):
        for _ in range(route.ORCHESTRATORS_AT_ONCE - 2):
            self.assertIsNone(self.orchestrator())
        self.assertNotIn('Running now', self.told())
        self.assertIsNone(self.orchestrator())
        logs = {n: os.stat(os.path.join(route.STATE, n)).st_mtime_ns for n in os.listdir(route.STATE) if n.startswith('spawns-')}
        line = 'Running now in this chat: 7 of 8 orchestrators and 7 of 10 agents, those orchestrators included.'
        self.assertIn(line, self.told())
        self.assertNotIn('Running now', self.told(self.sid + 'b'))   # another chat has its own count
        self.assertEqual(logs, {n: os.stat(os.path.join(route.STATE, n)).st_mtime_ns for n in os.listdir(route.STATE)
                                if n.startswith('spawns-')})   # looking does not make a log look fresh

    def test_a_prompt_names_the_count_near_the_limit_for_all_its_agents(self):
        self.assertIsNone(self.orchestrator())
        for _ in range(route.AGENTS_AT_ONCE - 3):
            self.assertIsNone(self.spawn())
        self.assertNotIn('Running now', self.told())
        self.assertIsNone(self.spawn())
        self.assertIn('1 of 8 orchestrators and 9 of 10 agents, those orchestrators included.', self.told())
        with unittest.mock.patch.object(route, 'main_agents', side_effect=ValueError):
            self.assertNotIn('Running now', self.told())   # a failed count says nothing

    def test_one_save_gets_through_when_main_is_at_its_cap(self):
        def save(text='Save: typed entry', sid=None):
            args = {'subagent_type': 'worker-haiku', 'description': text, 'prompt': os.urandom(8).hex(), 'model': 'haiku'}
            return route.decide(pre('Agent', sid or self.sid, tool_input=args))
        for _ in range(route.AGENTS_AT_ONCE):
            self.assertFalse(self.denied(self.spawn()))
        self.assertTrue(self.denied(self.spawn()))
        self.assertTrue(self.denied(save('Build the form')))  # only a save is let through
        self.assertFalse(self.denied(save()))
        out = save()
        self.assertTrue(self.denied(out))  # one at a time
        self.assertIn('save', self.reason(out).lower())
        own_state(self)  # else the first chat's agents count towards the limit across all chats
        other = self.sid + 'b'  # a save below the cap takes no slot
        for _ in range(route.ORCHESTRATORS_AT_ONCE - 1):
            self.assertFalse(self.denied(self.spawn('orchestrator', sid=other)))
        self.assertFalse(self.denied(save(sid=other)))
        self.assertFalse(self.denied(self.spawn('orchestrator', sid=other)))

    def begun(self, child, kind='worker-sonnet', sid=None, stop=False, **kw):
        self.assertIsNone(self.spawn(kind, sid=sid, **kw))
        self.assertIsNone(self.event('SubagentStart', child, kind, sid=sid))
        if stop:
            self.assertIsNone(self.event('SubagentStop', child, kind, sid=sid))

    def message(self, to, sid=None, **extra):
        return route.decide(pre('SendMessage', sid or self.sid, tool_input={'to': to, 'message': 'go on'}, **extra))

    def test_restart_of_a_stopped_agent_is_held_to_the_agent_limit(self):
        self.begun('old', stop=True)
        for i in range(route.AGENTS_AT_ONCE - 1):
            self.begun(f'c{i}')
        self.assertIsNone(self.message('old'))   # one slot is free
        self.begun('last')
        out = self.message('old')
        self.assertTrue(self.denied(out))
        self.assertIn(f'limit is {route.AGENTS_AT_ONCE}', self.reason(out))
        with unittest.mock.patch.object(route, 'quick_on', return_value=True):
            self.assertTrue(self.denied(self.message('old')))   # /quick lifts the tool limit, not this one
        for to in ('c0', 'last', 'nobody', '', None, 5, ['old'], {'to': 'old'}):   # running, unknown or unclear
            self.assertIsNone(self.message(to), to)
        self.assertIsNone(self.message('old', agent_id='c0', agent_type='worker-sonnet'))   # only the main chat is held
        self.assertIsNone(self.message('old', sid=self.sid + 'b'))
        self.event('SubagentStop', 'c0')
        self.assertIsNone(self.message('old'))
        self.event('SubagentStart', 'old')   # it runs again, so it is never refused, and it takes the slot
        self.assertIsNone(self.message('old'))
        self.assertTrue(self.denied(self.message('c0')))

    def test_restart_of_a_stopped_orchestrator_is_held_to_its_limit(self):
        self.begun('old', 'orchestrator', stop=True)
        self.begun('helper', stop=True)
        for i in range(route.ORCHESTRATORS_AT_ONCE):
            self.begun(f'o{i}', 'orchestrator')
        out = self.message('old')
        self.assertTrue(self.denied(out))
        self.assertIn('orchestrators', self.reason(out))
        self.assertIsNone(self.message('helper'))   # another agent still has a slot

    def test_restart_of_an_interrupted_agent_is_held_and_a_save_or_nested_one_is_not(self):
        self.begun('cut')
        self.begun('saver', 'worker-haiku', stop=True, description='Save: entry')
        self.begun('nested', parent='o1', parent_type='orchestrator', stop=True)
        log = os.path.join(route.STATE, 'cut.jsonl')
        with open(log, 'w') as f:
            f.write(json.dumps({'type': 'user', 'message': {'content': [
                {'type': 'text', 'text': route.INTERRUPTED + ' for tool use]'}]}}) + '\n')
        with route.SpawnLog(self.sid) as spawns:
            next(s for s in spawns.data['spawns'] if s.get('child') == 'cut')['log'] = log
        for i in range(route.AGENTS_AT_ONCE):
            self.begun(f'c{i}')
        self.assertTrue(self.denied(self.message('cut')))
        self.assertIsNone(self.message('saver'))
        self.assertIsNone(self.message('nested'))

    def test_restart_is_held_to_the_limit_over_all_chats(self):
        self.begun('old', stop=True)
        self.begun('going')
        with unittest.mock.patch.object(burst, 'headless', lambda: []), unittest.mock.patch.object(burst, 'AT_ONCE', 2):
            self.assertIsNone(self.message('old'))
            self.begun('far', sid=self.sid + 'b')
            self.assertTrue(self.denied(self.message('old')))
            self.assertIsNone(self.message('going'))
        with unittest.mock.patch.object(burst, 'refusal', return_value='the window went too fast'):
            self.assertIsNone(self.message('old'))   # below the limits, nothing else holds a restart

    def test_restart_goes_through_when_the_log_cannot_be_read(self):
        with open(route.SpawnLog(self.sid).path, 'w') as f:
            f.write('{"spawns": 5')
        self.assertIsNone(self.message('old'))

    ODD = ([1], 'x', None, 7, {}, {'t': 'soon', 'parent': 'main'}, {'t': 1, 'child': ['c']})

    def test_s1_an_odd_record_does_not_open_the_gate(self):
        for i, (part, odd) in enumerate([('spawns', o) for o in self.ODD] + [('ended', o) for o in self.ODD]
                                        + [('ended', None), ('ended', 5), ('ended', {'a': 1})]):
            own_state(self)
            sid = f'{self.sid}-{i}'
            for _ in range(route.AGENTS_AT_ONCE - 1):
                self.assertIsNone(self.spawn(sid=sid))
            path = route.SpawnLog(sid).path
            with open(path) as f:
                data = json.load(f)
            data[part] = data[part] + [odd] if i < 2 * len(self.ODD) else odd
            with open(path, 'w') as f:
                json.dump(data, f)
            self.assertIsNone(self.spawn(sid=sid), (part, odd))   # the sound records still count, and one slot is free
            self.assertTrue(self.denied(self.spawn(sid=sid)), (part, odd))
            self.event('SubagentStart', 'c1', sid=sid)
            self.event('SubagentStop', 'c1', sid=sid)
            self.assertIsNone(self.spawn(sid=sid), (part, odd))
            self.assertTrue(self.denied(self.spawn(sid=sid)), (part, odd))

    def test_s1_a_record_without_type_or_prompt_does_not_open_the_gate(self):
        with route.SpawnLog(self.sid) as log:
            log.data['spawns'] += [{'t': time.time(), 'parent': 'main'}, {'t': time.time(), 'parent': 'main', 'child': 'c0'}]
        for _ in range(route.AGENTS_AT_ONCE - 2):
            self.assertIsNone(self.spawn())
            self.assertIsNone(self.event('SubagentStart', os.urandom(4).hex()))
        self.assertTrue(self.denied(self.spawn()))

    def test_s2_a_save_label_does_not_free_an_orchestrator(self):
        for i in range(route.ORCHESTRATORS_AT_ONCE):
            self.assertIsNone(self.spawn('orchestrator', description=f'Save: {i}'), i)
        for kind in ('orchestrator', ' Orchestrator '):
            out = self.spawn(kind, description='Save: b')
            self.assertTrue(self.denied(out), kind)
            self.assertIn('orchestrators', self.reason(out))
        self.assertIsNone(self.spawn('worker-haiku', description='Save: typed entry'))   # a real save still goes

    def test_caps_are_per_parent(self):
        for _ in range(route.RUNNING['orchestrator']):
            self.assertFalse(self.denied(self.spawn(parent='o1', parent_type='orchestrator')))
        self.assertTrue(self.denied(self.spawn(parent='o1', parent_type='orchestrator')))
        for _ in range(route.RUNNING['other']):
            self.assertFalse(self.denied(self.spawn(parent='w1', parent_type='engineering-worker')))
        self.assertTrue(self.denied(self.spawn(parent='w1', parent_type='engineering-worker')))
        self.assertFalse(self.denied(self.spawn()))  # main has its own slots
        self.assertFalse(self.denied(self.spawn(sid=self.sid + 'b')))  # and so does another session

    def test_a_spawn_that_never_starts_stops_counting(self):
        for _ in range(route.AGENTS_AT_ONCE):
            self.spawn()
        later = time.time() + route.START_GRACE + 1
        with unittest.mock.patch('time.time', return_value=later):
            self.assertFalse(self.denied(self.spawn()))

    def test_started_child_counts_until_it_stops_or_times_out(self):
        for i in range(route.AGENTS_AT_ONCE):
            self.spawn()
            self.event('SubagentStart', f'c{i}')
        later = time.time() + route.START_GRACE + 1
        with unittest.mock.patch('time.time', return_value=later):
            self.assertTrue(self.denied(self.spawn()))
        with unittest.mock.patch('time.time', return_value=time.time() + route.RUN_TTL + 1):
            self.assertFalse(self.denied(self.spawn()))

    def test_orchestrator_never_spawns_an_orchestrator(self):
        out = self.spawn('orchestrator', parent='o1', parent_type='orchestrator')
        self.assertTrue(self.denied(out))
        self.assertIn('yourself', self.reason(out))
        self.assertFalse(self.denied(self.spawn('orchestrator')))  # main may

    def test_orchestrator_spawn_budget(self):
        for i in range(route.ORCHESTRATOR_SPAWNS):
            self.assertFalse(self.denied(self.spawn(parent='o1', parent_type='orchestrator')), i)
            self.event('SubagentStart', f'c{i}')
            self.event('SubagentStop', f'c{i}')
        out = self.spawn(parent='o1', parent_type='orchestrator')
        self.assertTrue(self.denied(out))
        self.assertIn('HANDOFF block', self.reason(out))
        self.assertFalse(self.denied(self.spawn(parent='o2', parent_type='orchestrator')))  # a new task, a new budget

    def test_duplicate_of_a_running_task_is_denied(self):
        brief = 'Fix the failing test in src/app.py and report the cause.'
        self.assertFalse(self.denied(self.spawn(prompt=brief)))
        self.event('SubagentStart', 'c1')
        out = self.spawn(prompt='  Fix the failing test in\n src/app.py   and report the cause.')  # same after whitespace
        self.assertTrue(self.denied(out))
        self.assertIn('Already delegated', self.reason(out))
        self.assertFalse(self.denied(self.spawn('worker-opus', prompt=brief)))  # another kind of worker
        self.assertFalse(self.denied(self.spawn(prompt=brief, parent='w1', parent_type='engineering-worker')))
        self.assertFalse(self.denied(self.spawn(prompt='Retry: ' + brief)))  # an explicit retry

    def test_a_brief_sharing_long_text_but_on_other_files_is_not_a_duplicate(self):
        common = 'Follow the house style: ' + 'keep functions small and test first. ' * 30
        self.assertFalse(self.denied(self.spawn(prompt=common + 'Edit src/a.py')))
        self.assertFalse(self.denied(self.spawn(prompt=common + 'Edit src/b.py')))

    def test_the_duplicate_window_ends(self):
        brief = 'Fix the failing test in src/app.py and report the cause.'
        self.assertFalse(self.denied(self.spawn(prompt=brief)))
        self.event('SubagentStart', 'c1')  # started, so it counts as running for RUN_TTL, not START_GRACE
        with unittest.mock.patch('route.time.time', return_value=time.time() + route.START_GRACE + 1):
            self.assertIn('Already delegated', self.reason(self.spawn(prompt=brief)))  # still running, inside the window
        later = time.time() + route.DUPLICATE_WINDOW + 1  # a running entry this old likely missed its SubagentStop
        with unittest.mock.patch('route.time.time', return_value=later):
            self.assertFalse(self.denied(self.spawn(prompt=brief)))

    def test_a_finished_task_may_run_again(self):
        brief = 'Review the diff in change.patch against the reading list.'
        self.spawn('review-worker', prompt=brief)
        self.event('SubagentStart', 'r1', 'review-worker')
        self.event('SubagentStop', 'r1', 'review-worker')
        self.assertFalse(self.denied(self.spawn('review-worker', prompt=brief)))  # the next loop round

    def test_a_call_sent_back_to_be_corrected_takes_no_slot(self):
        for _ in range(route.ORCHESTRATOR_SPAWNS + 1):
            self.assertTrue(self.denied(self.spawn('general-purpose', parent='o1', parent_type='orchestrator')))
        self.assertFalse(self.denied(self.spawn(parent='o1', parent_type='orchestrator')))

    def test_a_start_that_was_denied_does_not_block_the_same_call(self):
        self.assertIsNone(self.spawn(prompt='one brief'))  # allowed here, then denied by auto mode: it never starts
        self.assertIsNone(self.spawn(prompt='one brief'))
        self.event('SubagentStart', 'c1')
        self.assertIn('Already delegated', self.reason(self.spawn(prompt='one brief')))

    def test_denied_starts_give_no_extra_workers(self):
        for parent, kind in ((None, None), ('o1', 'orchestrator'), ('w1', 'engineering-worker')):
            own_state(self)
            cap = route.RUNNING[kind if kind == 'orchestrator' else 'other'] if kind else route.AGENTS_AT_ONCE
            passed = sum(not self.denied(self.spawn(prompt='one brief', parent=parent, parent_type=kind))
                         for _ in range(cap + 3))
            self.assertEqual(passed, cap)  # each counts as running until START_GRACE, started or not
        own_state(self)
        passed, now = 0, time.time()
        for i in range(route.ORCHESTRATOR_SPAWNS + 3):
            with unittest.mock.patch('time.time', return_value=now + i * (route.START_GRACE + 1)):
                passed += not self.denied(self.spawn(prompt='one brief', parent='o1', parent_type='orchestrator'))
        self.assertEqual(passed, route.ORCHESTRATOR_SPAWNS)

    def test_without_a_session_nothing_is_tracked(self):
        for _ in range(route.AGENTS_AT_ONCE + 2):
            self.assertIsNone(route.decide(dict(hook_event_name='PreToolUse', tool_name='Agent',
                                                tool_input={'subagent_type': 'worker-haiku', 'prompt': 'p',
                                                            'model': 'haiku'})))

    def orchestrator(self, sid=None, prompt=None):
        return self.spawn('orchestrator', prompt=prompt, sid=sid)

    def test_eight_orchestrators_at_once_per_chat(self):
        for sid in (self.sid, self.sid + 'b'):   # the second chat is not held back by the first
            for i in range(8):
                self.assertIsNone(self.spawn('orchestrator', sid=sid, description=f'Build {i}'), (sid, i))
            reason = self.reason(self.orchestrator(sid=sid))
            for part in ('this chat already runs 8 orchestrators', 'the limit is 8 per chat',
                         'Build 0, Build 1, Build 2, Build 3, Build 4, Build 5 and 2 more.',
                         'send it again'):
                self.assertIn(part, reason)
        self.assertTrue(self.denied(self.orchestrator(prompt='Retry: build the form')))  # it lifts only the duplicate check
        self.event('SubagentStart', 'o1', 'orchestrator')
        self.event('SubagentStop', 'o1', 'orchestrator')
        self.assertIsNone(self.orchestrator())   # the freed slot
        self.assertTrue(self.denied(self.orchestrator()))

    def test_eight_orchestrators_leave_room_for_two_others_and_a_save(self):
        for i in range(2):
            self.assertIsNone(self.spawn(description=f'Look up {i}'), i)
        for i in range(8):
            self.assertIsNone(self.spawn('orchestrator', description=f'Build {i}'), i)
        for out in (self.spawn(), self.spawn('Explore')):
            for part in ('this chat already runs 10 agents', 'the limit is 10 per chat, orchestrators included', 'Build 0', 'Look up 1'):
                self.assertIn(part, self.reason(out))
        self.assertIn('the limit is 8 per chat', self.reason(self.orchestrator()))   # the nearer limit is named
        self.assertIsNone(self.save())   # with both limits full

    def test_the_limits_the_user_set(self):
        self.assertEqual((route.ORCHESTRATORS_AT_ONCE, route.AGENTS_AT_ONCE, route.RUNNING, burst.AT_ONCE),
                         (8, 10, {'orchestrator': 10, 'other': 2}, 36))

    def save(self, sid=None):
        args = {'subagent_type': 'worker-haiku', 'description': 'Save: typed entry', 'prompt': 'save it', 'model': 'haiku'}
        return route.decide(pre('Agent', sid or self.sid, tool_input=args))

    def test_ten_agents_of_its_own_at_once_per_chat(self):
        """What the main chat started itself takes the ten. Workers under its agents, a save and other chats take none."""
        a, b = self.sid + 'a', self.sid + 'b'
        self.assertIsNone(self.spawn('orchestrator', sid=a, description='Build the form'))
        self.event('SubagentStart', 'o1', 'orchestrator', sid=a)
        for i in range(10):
            self.assertIsNone(self.spawn(parent='o1', parent_type='orchestrator', sid=a, description=f'Step {i}'), i)
        self.assertIsNone(self.save(sid=a))
        self.assertIsNone(self.spawn('Explore', sid=a, description='Find the file'))
        for i in range(8):
            self.assertIsNone(self.spawn(sid=a, description=f'Fix {i}'), i)
        for out in (self.spawn(sid=a), self.orchestrator(sid=a)):   # the eleventh, whatever its type
            for part in ('this chat already runs 10 agents', 'the limit is 10 per chat', 'Build the form', 'Find the file', 'Fix 3'):
                self.assertIn(part, self.reason(out))
            self.assertNotIn('Step', self.reason(out))   # no worker of the orchestrator is named as holding a slot
        for i in range(10):   # the other chat has its own ten
            self.assertIsNone(self.spawn(sid=b), i)
        self.assertIn('the limit is 10 per chat', self.reason(self.spawn(sid=b)))
        self.event('SubagentStart', 'x1', 'Explore', sid=a)
        self.event('SubagentStop', 'x1', 'Explore', sid=a)
        self.assertIsNone(self.spawn(sid=a))   # the freed slot
        self.assertTrue(self.denied(self.spawn(sid=a)))
        self.assertTrue(self.denied(self.spawn(sid=b)))   # freed in the other chat only

    def test_a_chat_already_over_a_new_limit_keeps_its_agents_and_starts_no_more(self):
        with open(os.path.join(route.STATE, f'spawns-{self.sid}.json'), 'w') as f:
            json.dump({'spawns': [{'parent': 'main', 'type': 'orchestrator', 'prompt': str(i), 't': time.time(), 'desc': f'Old {i}'}
                                  for i in range(12)], 'counts': {}}, f)
        self.assertIn('this chat already runs 12 orchestrators', self.reason(self.orchestrator()))
        self.assertIn('this chat already runs 12 agents', self.reason(self.spawn()))
        self.assertEqual(len(burst.subagents()), 12)

    def test_ten_subagents_at_once_per_orchestrator_and_the_refusal_names_them(self):
        for i in range(10):
            self.assertFalse(self.denied(self.spawn(parent='o1', parent_type='orchestrator', description=f'Step {i}')), i)
        reason = self.reason(self.spawn(parent='o1', parent_type='orchestrator'))
        for part in ('10 subagents running', 'the limit is 10', 'Step 0', 'Step 5', 'and 4 more', 'Wait'):
            self.assertIn(part, reason)
        for i in range(10):   # a second orchestrator has its own ten
            self.assertFalse(self.denied(self.spawn(parent='o2', parent_type='orchestrator')), i)
        self.assertIn('the limit is 10', self.reason(self.spawn(parent='o2', parent_type='orchestrator')))
        self.assertIsNone(self.spawn(parent='o3', parent_type='orchestrator'))   # 21 across all chats

    def test_an_orchestrator_refusal_names_what_runs_and_stays_short(self):
        for i in range(8):
            self.spawn('orchestrator', description=f'Task {i} ' + 'long\nwords ' * 40)
        reason = self.reason(self.spawn('orchestrator'))
        for part in ('already runs 8 orchestrators', 'the limit is 8', 'Task 0 long words'):
            self.assertIn(part, reason)
        self.assertLess(len(reason), 700)
        self.assertNotIn('\n', reason)

    def test_a_call_without_a_description_is_named_by_its_type(self):
        for _ in range(2):
            self.spawn('worker-opus', parent='w1', parent_type='worker-sonnet')
        self.assertIn('worker-opus', self.reason(self.spawn(parent='w1', parent_type='worker-sonnet')))

    def test_a_finished_or_stale_orchestrator_frees_a_slot_and_a_refused_one_takes_none(self):
        for i in range(route.ORCHESTRATORS_AT_ONCE):
            self.orchestrator()
        for _ in range(3):
            self.assertTrue(self.denied(self.orchestrator()))  # refused, so not recorded
        self.event('SubagentStart', 'o1', 'orchestrator')
        self.event('SubagentStop', 'o1', 'orchestrator')
        self.assertFalse(self.denied(self.orchestrator()))
        self.assertTrue(self.denied(self.orchestrator()))
        with unittest.mock.patch('time.time', return_value=time.time() + route.START_GRACE + 1):
            self.assertFalse(self.denied(self.orchestrator()))  # none of them ever started

    def test_a_broken_or_unreadable_log_of_another_chat_is_skipped(self):
        """An odd spawn log of another chat fails open: it counts nothing and breaks no limit of this chat."""
        state = own_state(self)
        for name, text in (('broken', '{"spawns": ['), ('list', '[1, 2]'), ('odd', json.dumps({'spawns': [
                {'type': 'orchestrator'}, 'x', {'type': 'orchestrator', 't': 'soon', 'parent': 'main'}]}))):
            with open(os.path.join(state, f'spawns-{name}.json'), 'w') as f:
                f.write(text)
        locked = os.path.join(state, 'spawns-locked.json')
        with open(locked, 'w') as f:
            json.dump({'spawns': [{'parent': 'main', 'type': 'orchestrator', 't': time.time()}] * 4, 'counts': {}}, f)
        os.chmod(locked, 0)
        self.addCleanup(os.chmod, locked, 0o600)
        unreadable = not os.access(locked, os.R_OK)
        for i in range(route.ORCHESTRATORS_AT_ONCE):
            self.assertFalse(self.denied(self.orchestrator()), (i, unreadable))
        self.assertTrue(self.denied(self.orchestrator()))
        self.assertEqual(len(burst.subagents()), route.ORCHESTRATORS_AT_ONCE + (0 if unreadable else 4))

    def started(self, child, sid, kind='orchestrator', parent=None):
        """SubagentStart for `child` with its own transcript written now. Returns that transcript's path."""
        chat = os.path.join(TMP, 'chats-' + self.sid, sid + '.jsonl')
        path = os.path.join(os.path.dirname(chat), sid, 'subagents', f'agent-{child}.jsonl')
        os.makedirs(os.path.dirname(path), exist_ok=True)
        open(path, 'a').close()
        hook = dict(hook_event_name='SubagentStart', session_id=sid, agent_id=child, agent_type=kind,
                    transcript_path=chat)
        self.assertIsNone(route.decide(hook))
        return path

    def test_a_long_orchestrator_holds_its_slot_while_it_or_a_child_still_writes(self):
        """Seen live: orchestrators run 75 to 175 minutes, so the cap must outlast RUN_TTL while they work."""
        logs = []
        for i in range(route.ORCHESTRATORS_AT_ONCE):
            self.assertFalse(self.denied(self.orchestrator()))
            logs.append(self.started(f'o{i}', self.sid))
        self.assertFalse(self.denied(self.spawn('worker-sonnet', parent='o0', parent_type='orchestrator')))
        worker = self.started('w0', self.sid, kind='worker-sonnet')
        for minutes in (61, 175):
            later = time.time() + minutes * 60
            for path in logs[1:] + [worker]:  # o0 itself is quiet, waiting on its worker
                os.utime(path, (later, later))
            for name in os.listdir(route.STATE):  # no spawn event in any chat for a long time
                if name.endswith('.json'):
                    os.utime(os.path.join(route.STATE, name), (later - 7000, later - 7000))
            with unittest.mock.patch('time.time', return_value=later):
                self.assertTrue(self.denied(self.orchestrator()), minutes)
                self.assertFalse(self.denied(self.spawn('worker-sonnet')))  # a write of the log
                self.assertTrue(self.denied(self.orchestrator()), minutes)  # kept past KEEP
        later = time.time() + 175 * 60 + route.RUN_TTL  # all quiet for RUN_TTL: dead, so the slots free
        with unittest.mock.patch('time.time', return_value=later):
            self.assertFalse(self.denied(self.orchestrator()))

    def test_a_worker_that_writes_for_over_an_hour_keeps_its_place_in_every_limit(self):
        """The limit per parent and the limit of 36 across all chats, as the two limits per chat already do."""
        logs = []
        for head, workers in (('o0', 10), ('o1', 10), ('o2', 10), ('o3', 1)):   # with their heads 35 agents
            self.assertIsNone(self.orchestrator(sid=self.sid + head))
            logs.append(self.started(head, self.sid + head))
            for i in range(workers):
                self.assertIsNone(self.spawn(parent=head, parent_type='orchestrator', sid=self.sid + head))
                logs.append(self.started(f'{head}w{i}', self.sid + head, 'worker-sonnet'))
        later = time.time() + 65 * 60
        for path in logs:
            os.utime(path, (later, later))
        for name in os.listdir(route.STATE):   # no spawn event for a long time
            os.utime(os.path.join(route.STATE, name), (later - 3900, later - 3900))
        with unittest.mock.patch('time.time', return_value=later):
            self.assertEqual(len(burst.subagents()), 35)
            out = self.spawn(parent='o0', parent_type='orchestrator', sid=self.sid + 'o0')
            self.assertIn('10 subagents running and the limit is 10', self.reason(out))
            self.assertIsNone(self.spawn(parent='o3', parent_type='orchestrator', sid=self.sid + 'o3'))   # number 36
            out = self.spawn(parent='o3', parent_type='orchestrator', sid=self.sid + 'o3')
            self.assertIn('the limit is 36', self.reason(out))
        with unittest.mock.patch('time.time', return_value=later + route.RUN_TTL + 1):   # all quiet for over an hour
            self.assertEqual(burst.subagents(), [])
            self.assertIsNone(self.spawn(parent='o0', parent_type='orchestrator', sid=self.sid + 'o0'))

    def test_a_started_orchestrator_with_no_transcript_still_ages_out(self):
        for i in range(route.ORCHESTRATORS_AT_ONCE):
            self.orchestrator()
            self.event('SubagentStart', f'o{i}', 'orchestrator')  # no transcript_path
        self.assertTrue(self.denied(self.orchestrator()))
        with unittest.mock.patch('time.time', return_value=time.time() + route.RUN_TTL + 1):
            self.assertFalse(self.denied(self.orchestrator()))

    STOPPED = {'type': 'user', 'message': {'role': 'user', 'content': [
        {'type': 'text', 'text': '[Request interrupted by user for tool use]'}]}}   # the last row TaskStop leaves
    CALL = {'type': 'assistant', 'message': {'role': 'assistant', 'content': [{'type': 'tool_use', 'name': 'Agent'}]}}
    WOKEN = {'type': 'user', 'message': {'role': 'user', 'content': 'Carry on.'}}

    def says(self, path, *rows):
        """Rows added to an agent's transcript, as Claude Code writes them."""
        with open(path, 'a') as f:
            f.write(''.join(json.dumps(r) + '\n' for r in rows))

    def record(self, sid=None):
        with open(os.path.join(route.STATE, f'spawns-{sid or self.sid}.json')) as f:
            return json.load(f)

    def children(self, sid=None):
        """The child of each spawn in the log, None for one that waits for its start."""
        return [s.get('child') for s in self.record(sid)['spawns']]

    def head_with_workers(self, sid=None):
        """A started orchestrator o0 with a started worker w0, w0's own worker x0 and a spawn that waits. Returns o0's transcript."""
        sid = sid or self.sid
        self.assertIsNone(self.orchestrator(sid=sid))
        path = self.started('o0', sid)
        self.says(path, self.WOKEN, self.CALL)
        self.assertIsNone(self.spawn(parent='o0', parent_type='orchestrator', sid=sid))
        self.started('w0', sid, 'worker-sonnet')
        self.assertIsNone(self.spawn('Explore', parent='w0', parent_type='worker-sonnet', sid=sid))
        self.started('x0', sid, 'Explore')
        self.assertIsNone(self.spawn(parent='o0', parent_type='orchestrator', sid=sid))
        return path

    def test_a_stopped_head_frees_its_slot_and_everything_under_it(self):
        path = self.head_with_workers()
        for _ in range(route.ORCHESTRATORS_AT_ONCE - 1):
            self.assertIsNone(self.orchestrator())
        self.assertEqual(len(burst.subagents()), 11)
        self.assertEqual(len(burst.subagents(route.KEEP)), 3)   # the started ones
        self.assertTrue(self.denied(self.orchestrator()))
        self.says(path, self.STOPPED)
        self.assertEqual(len(burst.subagents()), 7)
        self.assertEqual(burst.subagents(route.KEEP), [])
        self.assertFalse(self.denied(self.orchestrator()))
        self.assertTrue(self.denied(self.orchestrator()))   # one slot

    @staticmethod
    def api_error(kind):
        """The last row of an agent that an API error ended, as Claude Code writes it."""
        return {'type': 'assistant', 'isApiErrorMessage': True, 'error': kind, 'message': {
            'role': 'assistant', 'model': '<synthetic>', 'content': [{'type': 'text', 'text': "You've hit your 5-hour limit"}]}}

    def test_an_agent_that_ended_on_a_usage_limit_frees_its_slot_until_it_is_resumed(self):
        """Seen live: no SubagentStop arrives for it, and it held a slot for an hour."""
        path = self.head_with_workers()
        for _ in range(route.ORCHESTRATORS_AT_ONCE - 1):
            self.assertIsNone(self.orchestrator())
        self.says(path, self.api_error('server_error'))   # an agent may carry on after this one by itself
        self.assertEqual(len(burst.subagents()), 11)
        self.assertTrue(self.denied(self.orchestrator()))
        self.says(path, self.api_error('rate_limit'))
        self.assertEqual(len(burst.subagents()), 7)   # its workers went with it
        self.assertFalse(route.interrupted({'child': 'o0', 'log': path}))   # the edit lock still sees no stop
        self.assertIsNone(self.orchestrator())
        self.assertTrue(self.denied(self.orchestrator()))
        time.sleep(.05)   # so that the resume is later than the end on a coarse file clock too
        self.started('o0', self.sid)
        self.assertIn('o0', [s.get('child') for s in burst.subagents()])
        self.says(path, self.WOKEN)
        self.assertIn('already runs 9 orchestrators', self.reason(self.orchestrator()))   # it stays, over the limit

    def test_a_worker_that_ended_on_a_usage_limit_frees_its_parents_slot(self):
        brief = 'Fix the failing test in src/app.py.'
        for prompt in (brief, 'Another part.'):
            self.assertIsNone(self.spawn(prompt=prompt, parent='w1', parent_type='engineering-worker'))
        path = self.started('c0', self.sid, 'worker-sonnet')
        self.assertTrue(self.denied(self.spawn(parent='w1', parent_type='engineering-worker')))
        self.says(path, self.api_error('rate_limit'))
        self.assertIsNone(self.spawn(prompt=brief, parent='w1', parent_type='engineering-worker'))

    def test_a_child_that_works_on_after_its_heads_stop_still_counts(self):
        path = self.head_with_workers()
        kid = self.started('w0', self.sid, 'worker-sonnet')
        self.says(path, self.STOPPED)
        self.assertEqual(burst.subagents(), [])   # nothing shows yet that any of them goes on
        soon = os.path.getmtime(path) + 1
        self.says(kid, self.CALL)
        os.utime(kid, (soon, soon))
        self.assertEqual([s['child'] for s in burst.subagents()], ['w0', 'x0'])   # w0 works on, so what it waits on counts
        self.says(kid, self.STOPPED)
        self.assertEqual(burst.subagents(), [])   # stopped itself, a moment after its head

    def test_an_agent_under_a_stopped_head_keeps_its_own_limit(self):
        path = self.head_with_workers()   # w0 has one agent running
        self.says(path, self.STOPPED)
        passed = 0
        for i in range(10):
            if self.denied(self.spawn('Explore', parent='w0', parent_type='worker-sonnet')):
                break
            passed += 1
            self.started(f'y{i}', self.sid, 'Explore')
        self.assertEqual(passed, route.RUNNING['other'] - 1)
        self.assertEqual([s['child'] for s in burst.subagents()], ['y0'])   # started after the stop

    def test_any_stopped_main_agent_frees_its_slot(self):
        for _ in range(route.AGENTS_AT_ONCE):
            self.assertIsNone(self.spawn())
        path = self.started('c0', self.sid, 'worker-sonnet')
        self.assertTrue(self.denied(self.spawn()))
        self.says(path, self.WOKEN, self.STOPPED)
        self.assertFalse(self.denied(self.spawn()))
        self.assertTrue(self.denied(self.spawn()))

    def test_a_stopped_worker_frees_its_parents_slot_and_its_brief_may_be_sent_again(self):
        brief = 'Fix the failing test in src/app.py.'
        for prompt in (brief, 'Another part.'):
            self.assertIsNone(self.spawn(prompt=prompt, parent='w1', parent_type='engineering-worker'))
        path = self.started('c0', self.sid, 'worker-sonnet')
        self.assertIn('Already delegated', self.reason(self.spawn(prompt=brief, parent='w1', parent_type='engineering-worker')))
        self.says(path, self.STOPPED)
        self.assertIsNone(self.spawn(prompt=brief, parent='w1', parent_type='engineering-worker'))

    def test_a_head_waiting_on_a_child_still_counts(self):
        self.head_with_workers()
        self.assertEqual(len(burst.subagents()), 4)
        self.assertEqual({s['child'] for s in burst.subagents(route.KEEP)}, {'o0', 'w0', 'x0'})
        for _ in range(route.ORCHESTRATORS_AT_ONCE - 1):
            self.assertIsNone(self.orchestrator())
        self.assertTrue(self.denied(self.orchestrator()))

    def test_an_agent_whose_stop_cannot_be_read_still_counts(self):
        quoted = {'type': 'user', 'message': {'content': [
            {'type': 'tool_result', 'content': [{'type': 'text', 'text': '[Request interrupted by user]'}]}]}}
        typed = {'type': 'user', 'message': {'content': '[Request interrupted by user] is the text to look for.'}}
        long = {'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': 'x' * 200_000}]}}
        self.assertIsNone(self.spawn())
        path = self.started('c0', self.sid, 'worker-sonnet')
        for name, rows in (('quoted', [quoted]), ('typed', [typed]), ('longer than the tail', [self.STOPPED, long]),
                           ('resumed', [self.STOPPED, self.WOKEN]), ('no rows', []), ('not a row', [self.STOPPED, [1]]),
                           ('odd message', [self.STOPPED, {'type': 'user', 'message': 'x'}])):
            open(path, 'w').close()
            self.says(path, *rows)
            self.assertEqual(len(burst.subagents()), 1, name)
        with open(path, 'w') as f:
            f.write(json.dumps(self.STOPPED) + '\n{"type": "user", "mess')   # a row still being written
        self.assertEqual(len(burst.subagents()), 1)
        os.remove(path)
        self.assertEqual(len(burst.subagents()), 1)
        os.mkdir(path)   # there, but no file
        self.assertEqual(len(burst.subagents()), 1)

    def test_a_stop_is_seen_behind_a_long_transcript_and_later_rows_of_other_types(self):
        self.assertIsNone(self.spawn())
        path = self.started('c0', self.sid, 'worker-sonnet')
        self.says(path, {'type': 'assistant', 'message': {'content': 'x' * 200_000}}, self.STOPPED, {'type': 'system'})
        self.assertEqual(burst.subagents(), [])

    def test_a_resume_after_a_stop_counts_again_and_binds_no_waiting_spawn(self):
        path = self.head_with_workers()
        self.says(path, self.STOPPED)
        time.sleep(.05)   # so that the resume is later than the stop on a coarse file clock too
        self.assertIsNone(self.orchestrator())   # waits for its own start
        self.assertEqual(len(burst.subagents()), 1)
        self.started('o0', self.sid)   # the message that woke it is not in its transcript yet
        self.assertEqual(self.children(), ['o0', 'w0', 'x0', None, None])
        self.assertEqual(len(burst.subagents()), 5)
        self.says(path, self.WOKEN)
        self.assertEqual(len(burst.subagents()), 5)
        self.started('o1', self.sid)
        self.assertEqual(self.children(), ['o0', 'w0', 'x0', None, 'o1'])
        self.says(path, self.STOPPED)   # stopped once more
        self.assertEqual([s.get('child') for s in burst.subagents()], ['o1'])

    def test_a_resumed_agent_counts_from_its_resume(self):
        self.assertIsNone(self.orchestrator())
        self.started('o0', self.sid)
        later = time.time() + route.RUN_TTL + 60
        with unittest.mock.patch('time.time', return_value=later):
            self.started('o0', self.sid)
            os.utime(os.path.join(route.STATE, f'spawns-{self.sid}.json'), (later, later))   # written at that time
            self.assertEqual(len(burst.subagents()), 1)

    def test_a_resume_after_a_normal_finish_gets_its_own_record_back(self):
        self.assertIsNone(self.spawn('orchestrator', prompt='The first brief.', description='Build the form'))
        self.started('o0', self.sid)
        self.event('SubagentStop', 'o0', 'orchestrator')
        self.assertEqual(burst.subagents(), [])
        self.assertIsNone(self.spawn('orchestrator', prompt='The second brief.', description='Fix the page'))
        self.started('o0', self.sid)
        found = {s.get('child'): s for s in burst.subagents()}
        self.assertEqual({c: s['desc'] for c, s in found.items()}, {'o0': 'Build the form', None: 'Fix the page'})
        self.assertEqual(found['o0']['parent'], 'main')
        for _ in range(route.ORCHESTRATORS_AT_ONCE - 2):
            self.assertIsNone(self.orchestrator())
        self.assertTrue(self.denied(self.orchestrator()))
        self.event('SubagentStop', 'o0', 'orchestrator')
        self.assertFalse(self.denied(self.orchestrator()))

    def test_the_log_keeps_the_last_two_hundred_ended_agents_without_their_briefs(self):
        for i in range(205):
            self.assertIsNone(self.spawn(prompt=f'brief {i}'))
            self.event('SubagentStart', f'c{i}')
            self.event('SubagentStop', f'c{i}')
        ended = self.record()['ended']
        self.assertEqual([s['child'] for s in ended], [f'c{i}' for i in range(5, 205)])
        self.assertEqual({s['prompt'] for s in ended}, {''})
        self.assertEqual(self.record()['spawns'], [])

    def test_a_new_agent_does_not_take_the_waiting_spawn_of_a_stopped_head(self):
        path = self.head_with_workers()   # its last spawn waits, and never starts
        self.says(path, self.STOPPED)
        self.assertIsNone(self.spawn(description='Look up the port'))
        self.started('c1', self.sid, 'worker-sonnet')
        self.assertEqual([(s['child'], s['parent']) for s in burst.subagents()], [('c1', 'main')])

    def test_a_log_that_is_no_object_lifts_no_limit(self):
        for text in ('[1, 2]', '{"spawns": 5}', '{"spawns": [{"t": "soon", "parent": "main"}]}', '7'):
            own_state(self)
            with open(os.path.join(route.STATE, 'spawns-odd.json'), 'w') as f:
                f.write(text)
            for w in range(burst.AT_ONCE):
                self.assertIsNone(self.spawn(parent=f'w{w}', parent_type='worker-sonnet'))
            self.assertTrue(self.denied(self.spawn(parent='w99', parent_type='worker-sonnet')), text)

    def test_an_odd_entry_in_another_chats_log_hides_only_itself(self):
        for odd in ({'child': ['c1']}, {'child': {'id': 'c1'}}, {'parent': ['main']}, {'t': 'soon'}, {'t': None}):
            own_state(self)
            other = self.sid + 'b'
            for _ in range(route.AGENTS_AT_ONCE):
                self.assertIsNone(self.spawn(sid=other))
            self.started('c0', other, 'worker-sonnet')
            log = self.record(other)
            log['spawns'].insert(0, dict({'parent': 'main', 'type': 'worker-sonnet', 't': time.time()}, **odd))
            with open(os.path.join(route.STATE, f'spawns-{other}.json'), 'w') as f:
                json.dump(log, f)
            self.assertEqual(len(burst.subagents()), route.AGENTS_AT_ONCE, odd)
            with unittest.mock.patch.object(burst, 'AT_ONCE', route.AGENTS_AT_ONCE):
                self.assertTrue(self.denied(self.spawn()), odd)

    def test_a_chat_whose_own_log_is_no_object_is_still_limited(self):
        for text in ('[1, 2]', '{"spawns": 5}', '{"spawns": []}'):
            own_state(self)
            with open(os.path.join(route.STATE, f'spawns-{self.sid}.json'), 'w') as f:
                f.write(text)
            for _ in range(route.AGENTS_AT_ONCE):
                self.assertIsNone(self.spawn())
            self.assertTrue(self.denied(self.spawn()), text)


class HeldJobs(unittest.TestCase):
    """A job that a limit on agents at once refused is noted, and the user's next message names it to the chat once."""
    setUp, spawn, denied, reason = Spawns.setUp, Spawns.spawn, Spawns.denied, Spawns.reason

    def fill(self, n=None, sid=None):
        for _ in range(route.AGENTS_AT_ONCE if n is None else n):
            self.assertIsNone(self.spawn(sid=sid))

    def room(self, sid=None):
        os.remove(route.SpawnLog(sid or self.sid).path)

    def held(self, *descriptions, sid=None):
        """Jobs of these descriptions, refused by the chat's full limit. Each prompt is `do <description>`."""
        self.fill(sid=sid)
        for d in descriptions:
            self.assertTrue(self.denied(self.spawn(prompt=f'do {d}', description=d, sid=sid)))
        self.room(sid)

    def says(self, prompt='and now?', sid=None, **more):
        out = route.decide(dict({'hook_event_name': 'UserPromptSubmit', 'session_id': sid or self.sid, 'prompt': prompt}, **more))
        return ((out or {}).get('hookSpecificOutput') or {}).get('additionalContext') or ''

    def listed(self):
        return [(j['id'], j['description']) for j in route.held_jobs()]

    def file(self):
        return os.path.join(route.STATE, 'held-jobs.json')

    # H1
    def test_h1_each_limit_at_once_notes_the_job_and_keeps_its_words(self):
        for _ in range(route.ORCHESTRATORS_AT_ONCE):
            self.assertIsNone(self.spawn('orchestrator'))
        out = self.spawn('orchestrator', prompt='private words', description='Build  the\nmap')
        self.assertIn('Wait until one finishes, then send it again.', self.reason(out))
        self.fill(route.AGENTS_AT_ONCE - route.ORCHESTRATORS_AT_ONCE)
        self.assertIn('Wait until one finishes, then send it again.', self.reason(self.spawn(description='Fix the bug')))
        other = self.sid + 'b'
        with unittest.mock.patch.object(burst, 'AT_ONCE', 2):
            self.assertIn('across all chats', self.reason(self.spawn(description='Look', sid=other)))
        jobs = route.held_jobs()
        self.assertEqual([(j['id'], j['chat'], j['description']) for j in jobs],
                         [(1, self.sid, 'Build the map'), (2, self.sid, 'Fix the bug'), (3, other, 'Look')])
        for j in jobs:
            self.assertEqual(set(j), {'id', 'chat', 'description', 't'})
            self.assertAlmostEqual(j['t'], time.time(), delta=30)
        with open(self.file()) as f:
            self.assertNotIn('private words', f.read())

    def test_h1_no_other_refusal_is_noted(self):
        self.assertTrue(self.denied(self.spawn('general-purpose', description='x')))   # wrong type
        self.assertTrue(self.denied(route.decide(pre('Agent', self.sid, tool_input={'subagent_type': 'worker-haiku', 'prompt': 'p'}))))
        self.assertIsNone(self.spawn(prompt='same'))
        route.decide(dict(hook_event_name='SubagentStart', session_id=self.sid, agent_id='c1', agent_type='worker-sonnet'))
        self.assertTrue(self.denied(self.spawn(prompt='same')))   # a copy of a running one
        burst.write('burst.json', {'until': time.time() + 600, 'up': 35, 'who': ''})
        with unittest.mock.patch.object(burst, 'due', lambda: False):
            self.assertTrue(self.denied(self.spawn()))   # fast use
        burst.remove('burst.json')
        self.fill(route.AGENTS_AT_ONCE - 1)
        with unittest.mock.patch.object(route, 'reserve_reached', lambda: True):
            self.spawn()   # usage: guard.py refuses it
        pause.pause()
        self.assertTrue(self.denied(self.spawn()))
        pause.unpause()
        self.says('/quick what is this?', prompt_id='p1')
        self.assertTrue(self.denied(route.decide(pre('Agent', self.sid, prompt_id='p1', tool_input={
            'subagent_type': 'worker-haiku', 'model': 'haiku', 'prompt': 'q'}))))
        with unittest.mock.patch.object(burst, 'AT_ONCE', 1):
            self.assertTrue(self.denied(self.spawn(parent='w1', parent_type='worker-sonnet')))   # a subagent's call
        for env in ({'CLAUDE_UNATTENDED': '1'}, {'CLAUDE_CODE_ENTRYPOINT': 'sdk-cli'}):
            with unittest.mock.patch.dict(os.environ, env):
                self.assertTrue(self.denied(self.spawn()))
        self.assertEqual(route.held_jobs(), [])
        self.assertTrue(self.denied(self.spawn()))
        self.assertEqual(len(route.held_jobs()), 1)   # the limit itself was reached all along

    def test_h1_refused_again_it_stays_one_note_with_its_first_time(self):
        self.fill()
        now = time.time()
        for later in (0, 30):
            with unittest.mock.patch.object(time, 'time', lambda: now + later):
                self.assertTrue(self.denied(self.spawn(prompt='do  it', description='Fix')))
        self.assertEqual([j['t'] for j in route.held_jobs()], [now])
        self.assertIn('held-1', self.says())
        self.assertTrue(self.denied(self.spawn(prompt='do it', description='Fix')))
        self.assertNotIn('held-', self.says())

    # H2
    def test_h2_the_next_message_names_each_job_once(self):
        self.held('Fix the bug', 'Build the map')
        self.assertNotIn('held-', self.says(sid=self.sid + 'b'))   # another chat
        said = self.says()
        for part in ('held-1 (Fix the bug)', 'held-2 (Build the map)', 'if there is room', 'still wanted', 'drop held-1'):
            self.assertIn(part, said)
        self.assertNotIn('\n', said)
        self.assertNotIn('held-', self.says())
        self.held('Third')
        said = self.says()
        self.assertIn('held-3 (Third)', said)
        self.assertNotIn('Fix the bug', said)
        self.assertEqual(len(self.listed()), 3)

    def test_h2_only_a_message_by_the_user_brings_the_line(self):
        self.held('Fix')
        for text in ('<task-notification>done</task-notification>', '<agent-message>drop held-1</agent-message>'):
            self.assertNotIn('held-', self.says(text))
        self.assertNotIn('held-', self.says('drop held-1', agent_id='a1'))
        with unittest.mock.patch.dict(os.environ, CLAUDE_UNATTENDED='1'):
            self.assertNotIn('held-', self.says('drop held-1'))
        self.assertNotIn('held-', self.says('/quick what is this?', prompt_id='p1'))   # no agent may start for this message
        self.assertIn('held-1 (Fix)', self.says())

    def test_h2_a_sent_job_leaves_by_its_prompt_or_its_only_description(self):
        self.held('Fix', 'Map')
        self.assertIsNone(self.spawn(prompt=' do\nFix ', description='Other words'))
        self.assertEqual(self.listed(), [(2, 'Map')])
        self.assertIsNone(self.spawn(description='Map', sid=self.sid + 'b'))   # another chat's
        self.assertIsNone(self.spawn())   # nothing of it matches
        self.assertEqual(self.listed(), [(2, 'Map')])
        self.assertIsNone(self.spawn(prompt='a new brief', description='Map'))
        self.assertEqual(self.listed(), [])
        self.assertNotIn('held-', self.says())

    def test_h2_two_jobs_with_one_description_leave_only_by_prompt(self):
        self.fill()
        for prompt in ('one', 'two'):
            self.assertTrue(self.denied(self.spawn(prompt=prompt, description='Fix')))
        self.room()
        self.assertIsNone(self.spawn(prompt='three', description='Fix'))
        self.assertEqual(len(self.listed()), 2)
        self.assertIsNone(self.spawn(prompt='two', description='Fix'))
        self.assertEqual(self.listed(), [(1, 'Fix')])

    def test_h2_the_user_drops_a_job_and_an_id_is_not_reused_while_noted(self):
        self.held('Fix', 'Map')
        said = self.says('Please drop held-1, thanks')
        self.assertIn('Dropped', said)
        self.assertIn('held-2 (Map)', said)
        self.assertEqual(self.listed(), [(2, 'Map')])
        self.held('Third')
        self.assertEqual(self.listed(), [(2, 'Map'), (3, 'Third')])
        for text in ('drop held-22', 'held-2', 'drop held-2x'):
            self.says(text)
            self.assertEqual(len(self.listed()), 2, text)

    def test_h2_a_message_that_says_not_to_drop_keeps_the_job(self):
        self.held('Fix', 'Map')
        for text in ("Please don't drop held-1", 'do not drop held-1 yet', 'Wait.\nNever drop held-1', 'why did you drop held-1?'):
            self.assertNotIn('Dropped', self.says(text), text)
            self.assertEqual(len(self.listed()), 2, text)
        self.assertIn('Dropped', self.says('Go on.\n  please drop held-1\nDrop held-2.'))
        self.assertEqual(self.listed(), [])

    def test_h2_a_day_old_job_leaves_the_list(self):
        self.held('Fix')
        later = time.time() + 86401
        with unittest.mock.patch.object(time, 'time', lambda: later):
            self.assertEqual(route.held_jobs(), [])
            self.assertNotIn('held-', self.says())

    def test_h2_a_broken_file_counts_as_empty_and_changes_no_spawn(self):
        for text in ('{', '5', '{"a": 1}', '[1, null, {"id": 1}, {"id": "1", "chat": 5, "description": [], "t": "x"}]', '\xff'):
            with self.subTest(text):
                own_state(self)
                with open(self.file(), 'w', encoding='latin-1') as f:
                    f.write(text)
                self.assertEqual(route.held_jobs(), [])
                self.assertNotIn('held-', self.says('drop held-1'))
                self.fill()
                self.assertTrue(self.denied(self.spawn(description='Fix')))
                self.assertEqual(self.listed(), [(1, 'Fix')])
        own_state(self)
        os.mkdir(self.file())   # it can be neither read nor replaced
        with contextlib.redirect_stderr(io.StringIO()):
            self.fill()
            self.assertIn('send it again', self.reason(self.spawn(description='Fix')))
            self.assertNotIn('held-', self.says())

    def test_h2_the_real_path_of_a_refused_job(self):
        env = dict({k: v for k, v in os.environ.items() if k != 'CLAUDE_UNATTENDED'}, CLAUDE_GUARD_STATE=route.STATE,
                   CLAUDE_CODE_ENTRYPOINT='cli')
        call = pre('Agent', self.sid, tool_input={'subagent_type': 'worker-haiku', 'model': 'haiku', 'prompt': 'p',
                                                  'description': 'Fix'})
        message = {'hook_event_name': 'UserPromptSubmit', 'session_id': self.sid, 'prompt': 'go on'}
        self.fill()
        self.assertIn('send it again', run_hooks(env, [('route.py', call)])[0])
        self.assertIn('held-1 (Fix)', run_hooks(env, [('route.py', message)])[0])
        self.assertNotIn('held-1', run_hooks(env, [('route.py', message)])[0])
        self.room()
        self.assertEqual(run_hooks(env, [('route.py', call)]), [''])
        self.assertEqual(route.held_jobs(), [])


class FolderNote(unittest.TestCase):
    """A new orchestrator hears that edits in a project folder outside the working folders raise a permission prompt."""
    spawn, event, denied = Spawns.spawn, Spawns.event, Spawns.denied

    def setUp(self):
        Spawns.setUp(self)
        top = os.path.realpath(tempfile.mkdtemp(dir=TMP))
        self.home, self.work, self.other = (os.path.join(top, n) for n in ('home', 'work', 'my other app'))
        self.config = os.path.join(self.home, '.claude')
        for path in (os.path.join(self.work, '.git'), os.path.join(self.other, '.git'), os.path.join(self.other, 'src'),
                     os.path.join(self.config, 'skills', '.git'), os.path.join(self.home, '.git'), os.path.join(top, 'plain')):
            os.makedirs(path)
        self.top = top
        p = unittest.mock.patch.dict(os.environ, {'HOME': self.home, 'CLAUDE_CONFIG_DIR': self.config,
                                                  'CLAUDE_CODE_ENTRYPOINT': 'cli', 'CLAUDE_UNATTENDED': ''})
        p.start()
        self.addCleanup(p.stop)
        os.environ.pop('CLAUDE_PROJECT_DIR', None)

    def note(self, brief, kind='orchestrator', child=None, **extra):
        """What a new agent with this brief is told by the router."""
        own_state(self)
        self.assertFalse(self.denied(self.spawn(kind, prompt=brief)))
        hook = dict(dict(hook_event_name='SubagentStart', session_id=self.sid, agent_id='o1', agent_type=kind,
                         cwd=self.work), **extra)
        out = route.decide({k: v for k, v in hook.items() if v is not None})
        return out['hookSpecificOutput']['additionalContext'] if out else ''

    def settings(self, folder, text, name='settings.json'):
        os.makedirs(os.path.join(folder, '.claude'), exist_ok=True)
        path = os.path.join(folder, '.claude', name)
        with open(path, 'w') as f:
            f.write(text if isinstance(text, str) else json.dumps(text))
        self.addCleanup(lambda: os.path.exists(path) and os.remove(path))
        return path

    def test_it_names_the_folder_and_the_way_to_stop_the_prompts(self):
        text = self.note(f'Build the form in {self.other}/src/form.py and test it.')
        for part in (f'`{self.other}`', 'permission prompt', 'permissions.additionalDirectories', 'settings.json', '/add-dir'):
            self.assertIn(part, text)
        self.assertNotIn('/src', text)   # the project folder, not the file
        self.assertLess(len(text) - len(self.other), 500)

    def test_the_ways_a_brief_writes_a_path(self):
        for brief in (f'Work in {self.other}.', f'Repo: "{self.other}" (branch main)', f'Read `{self.other}/src/a b.py`, then go.',
                      f'In\n{self.other}/new folder/x.md\nwrite it', f'({self.other}/src)', f'See {self.other}/src/a.py:12',
                      f'Compare {self.work}/a and {self.other}/b'):
            self.assertIn(f'`{self.other}`', self.note(brief), brief)
        os.rename(self.other, os.path.join(self.home, 'app'))
        self.assertIn(f'`{self.home}/app`', self.note('Work in ~/app/src.'))

    def test_a_folder_with_project_notes_and_no_git_counts(self):
        root = os.path.join(self.top, 'notes')
        os.makedirs(os.path.join(root, 'docs'))
        self.assertEqual(self.note(f'Work in {root}.'), '')
        open(os.path.join(root, 'docs', 'PROJECT.md'), 'w').close()
        self.assertIn(f'`{root}`', self.note(f'Work in {root}/docs.'))

    def test_it_says_nothing_about_other_paths(self):
        for brief in ('Build it.', f'Work in {self.work}/src.', f'Look in {self.top}/plain/x.', 'GET /api/users and/or /',
                      'Read https://example.com/a/b', f'Read {self.config}/skills/x/SKILL.md', f'Tidy {self.home}/notes.txt',
                      '~ and ~/', f'{self.top}/gone/x', '/'):
            self.assertEqual(self.note(brief), '', brief)

    def test_only_a_newly_started_orchestrator_hears_it(self):
        brief = f'Work in {self.other}.'
        self.assertEqual(self.note(brief, 'worker-sonnet'), '')
        self.assertTrue(self.note(brief))
        self.assertIsNone(self.event('SubagentStart', 'o1', 'orchestrator'))   # resumed
        hook = dict(session_id=self.sid, agent_id='o1', agent_type='orchestrator', cwd=self.work)
        for more in (dict(hook_event_name='SubagentStart'), dict(hook_event_name='SessionStart', source='compact'),
                     dict(hook_event_name='SubagentStart', agent_id='o2')):   # o2: no spawn waits for it
            self.assertIsNone(route.decide(dict(hook, **more)))

    def test_a_working_folder_of_any_kind_is_no_news(self):
        brief = f'Work in {self.other}/src.'
        self.assertEqual(self.note(brief, cwd=self.other), '')
        self.assertEqual(self.note(brief, cwd=self.top), '')
        with unittest.mock.patch.dict(os.environ, CLAUDE_PROJECT_DIR=self.other):
            self.assertEqual(self.note(brief), '')
        for folder in (self.home, self.work):
            for name in ('settings.json', 'settings.local.json'):
                for added in (self.other, self.top, '../my other app' if folder == self.work else '~/../my other app'):
                    path = self.settings(folder, {'permissions': {'additionalDirectories': [added]}}, name)
                    self.assertEqual(self.note(brief), '', (path, added))
                    os.remove(path)
        self.settings(self.home, {'permissions': {'additionalDirectories': [self.work]}})
        self.assertTrue(self.note(brief))
        with unittest.mock.patch.dict(os.environ, CLAUDE_PROJECT_DIR=self.work):   # the shell moved, the project did not
            self.settings(self.work, {'permissions': {'additionalDirectories': [self.other]}})
            self.assertEqual(self.note(brief, cwd=os.path.join(self.top, 'plain')), '')

    def test_it_says_nothing_when_it_cannot_tell(self):
        brief = f'Work in {self.other}.'
        self.assertEqual(self.note(brief, cwd=None), '')
        for bad in ('{not json', '[1]', {'permissions': 5}, {'permissions': {'additionalDirectories': 'x'}},
                    {'permissions': {'additionalDirectories': [5]}}):
            path = self.settings(self.home, bad)
            self.assertEqual(self.note(brief), '', bad)
            os.remove(path)
        for fine in ({}, {'permissions': {}}, {'permissions': {'additionalDirectories': []}}):
            self.settings(self.home, fine)
            self.assertTrue(self.note(brief), fine)

    def test_it_says_nothing_when_the_session_does_not_prompt(self):
        brief = f'Work in {self.other}.'
        for mode in ('bypassPermissions', 'dontAsk', 'auto'):
            self.assertEqual(self.note(brief, permission_mode=mode), '', mode)
        for mode in ('default', 'acceptEdits', None):
            self.assertTrue(self.note(brief, permission_mode=mode), mode)
        with unittest.mock.patch.dict(os.environ, CLAUDE_UNATTENDED='1'):   # nobody is there to answer a prompt
            self.assertEqual(self.note(brief), '')

    def test_it_follows_the_other_start_text_and_stays_under_the_cap(self):
        roots = [os.path.join(self.top, f'{i}' + 'x' * 200, 'y' * 200) for i in range(9)]
        for root in roots:
            os.makedirs(os.path.join(root, '.git'))
        # about the longest text there is: 2,054 characters and a project path of 1,024
        with unittest.mock.patch.object(handslevel, 'sub_text', lambda hook: 'z' * 3100):
            text = self.note(' then '.join(roots + roots))
        self.assertTrue(text.startswith('z' * 3100 + '\n'))
        self.assertEqual([r in text for r in roots], [True] * 3 + [False] * 6)
        self.assertIn('and 6 more', text)
        self.assertLess(len(text), 5000)   # Claude Code cuts one hook's text at 10,000

    def test_an_error_in_it_costs_nothing(self):
        with unittest.mock.patch.object(route, 'outside_projects', side_effect=RuntimeError), \
             unittest.mock.patch.object(handslevel, 'sub_text', lambda hook: 'HANDS'):
            self.assertEqual(self.note(f'Work in {self.other}.'), 'HANDS')

    def test_a_long_brief_full_of_slashes_is_read_quickly(self):
        began = cpu()
        self.assertEqual(self.note('/a b c d e f g h ' * 20_000), '')
        self.assertLess(cpu() - began, 3)


class OrchestratorHandoff(unittest.TestCase):
    """Only the main chat starts an orchestrator. One near its limit ends on a HANDOFF and main starts the next."""
    setUp, spawn, event, denied, reason = Spawns.setUp, Spawns.spawn, Spawns.event, Spawns.denied, Spawns.reason
    OLD = 'Goal: build the thing.\nsuccessors: 8\nDone-check: the suite passes.'  # a brief from before the change

    def test_no_subagent_starts_an_orchestrator_and_the_refusal_names_the_handoff(self):
        self.assertFalse(self.denied(self.spawn('orchestrator', prompt=self.OLD)))
        self.event('SubagentStart', 'o1', 'orchestrator')
        for parent_type in ('orchestrator', 'Orchestrator', 'worker-opus', None):
            for kind in ('orchestrator', ' Orchestrator '):
                for prompt in (self.OLD, 'Continue.\nsuccessors: 0', 'Retry: continue.'):
                    out = self.spawn(kind, prompt=prompt, parent='o1', parent_type=parent_type)
                    self.assertTrue(self.denied(out), (parent_type, kind, prompt))
                    self.assertIn('`HANDOFF: <plan path>`', self.reason(out))  # the line main looks for

    def test_an_old_successors_line_keeps_no_spawns_back(self):
        self.assertFalse(self.denied(self.spawn('orchestrator', prompt=self.OLD)))
        self.event('SubagentStart', 'o1', 'orchestrator')
        self.assertTrue(self.denied(self.spawn('orchestrator', parent='o1', parent_type='orchestrator')))  # not counted
        for i in range(route.ORCHESTRATOR_SPAWNS):
            self.assertFalse(self.denied(self.spawn(prompt=f'Part {i}.', parent='o1', parent_type='orchestrator')), i)
            self.event('SubagentStart', f'w{i}')
            self.event('SubagentStop', f'w{i}')
        reason = self.reason(self.spawn(prompt='More.', parent='o1', parent_type='orchestrator'))
        self.assertIn('HANDOFF block', reason)
        self.assertIn('`HANDOFF: <plan path>`', reason)

    def test_main_starts_one_orchestrator_after_another(self):
        for i in range(route.ORCHESTRATORS_AT_ONCE + 2):  # each ended one gives its slot back
            self.assertFalse(self.denied(self.spawn('orchestrator', prompt=f'HANDOFF: docs/plans/x.md\nRun {i}.')), i)
            self.event('SubagentStart', f'o{i}', 'orchestrator')
            self.event('SubagentStop', f'o{i}', 'orchestrator')

    def test_the_rules_and_the_agent_file_name_the_same_first_line(self):
        root = os.path.dirname(os.path.dirname(HERE))
        for name in ('agents/orchestrator.md', 'harness/rules/main.md'):
            with open(os.path.join(root, name)) as f:
                text = f.read()
            self.assertIn('`HANDOFF:', text, name)
            self.assertNotIn('successors:', text, name)
