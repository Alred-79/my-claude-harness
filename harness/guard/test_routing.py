"""Who gets Opus: reason lines, /heavy work and the rule texts."""
import contextlib, io, json, os, re, tempfile, time, unittest, unittest.mock
from testkit import HERE, TMP, data, pre, own_state, ROOT, usage, guard, burst, route


class Routing(unittest.TestCase):
    """Who gets Opus: the reason line the hook checks (R3), /heavy work after it ends (R7) and the rule texts."""
    ROOT = os.path.dirname(os.path.dirname(HERE))

    def setUp(self):
        own_state(self)
        for p in (unittest.mock.patch.object(burst, 'ancestors', lambda: ['zsh', 'claude --resume x']),
                  unittest.mock.patch.dict(os.environ, {'CLAUDE_UNATTENDED': '', 'CLAUDE_CODE_ENTRYPOINT': 'cli',
                                                        'CLAUDE_CONFIG_DIR': tempfile.mkdtemp(dir=TMP)})):
            p.start()
            self.addCleanup(p.stop)
        self.sid = 'routing'

    def spawn(self, kind='worker-sonnet', model='opus', prompt='Do the job.', description='A job', sid=None, **who):
        """The reason the Agent call is refused, or None."""
        args = {'subagent_type': kind, 'prompt': prompt, 'description': description, 'model': model}
        out = route.decide(pre('Agent', sid or self.sid, tool_input=args, **who)) or {}
        return out.get('hookSpecificOutput', {}).get('permissionDecisionReason')

    def event(self, name, child, kind):
        route.decide(dict(hook_event_name=name, session_id=self.sid, agent_id=child, agent_type=kind))

    def ran(self, child, description, model='sonnet', kind='worker-sonnet', stop=True, prompt=None):
        self.assertIsNone(self.spawn(kind, model, prompt=prompt or f'brief of {child}', description=description))
        self.event('SubagentStart', child, kind)
        if stop:
            self.event('SubagentStop', child, kind)

    def heavy(self, on=True):
        if on:
            burst.write('heavy.json', {'until': time.time() + 3600})
        else:
            burst.remove('heavy.json')

    def typed(self, prompt, **extra):
        route.decide(dict(hook_event_name='UserPromptSubmit', session_id=self.sid, prompt=prompt, **extra))

    def send(self, to, **who):
        out = route.decide(pre('SendMessage', self.sid, tool_input={'to': to, 'message': 'go on'}, **who)) or {}
        return out.get('hookSpecificOutput', {}).get('permissionDecisionReason')

    def log(self):
        with open(route.SpawnLog(self.sid).path) as f:
            return json.load(f)

    def test_r3_opus_without_a_reason_is_refused_for_every_agent_and_not_recorded(self):
        for i, (kind, model) in enumerate((('worker-sonnet', 'opus'), ('worker-opus', 'claude-opus-5-5'),
                                           ('security-worker', 'Opus'), ('orchestrator', 'fable'),
                                           ('claude-code-guide', 'mythos'), ('Plan', 'opus'))):
            said = self.spawn(kind, model, prompt=f'brief {i}') or ''
            self.assertIn('Opus: retry', said, (kind, model))
            self.assertIn('model: "sonnet"', said, (kind, model))
        self.assertEqual(self.log()['spawns'], [])
        out = route.decide(pre('Task', self.sid, tool_input={'subagent_type': 'worker-sonnet', 'model': 'opus', 'prompt': 'x'}))
        self.assertIn('Opus: retry', out['hookSpecificOutput']['permissionDecisionReason'])

    def test_r3_other_models_need_no_line(self):
        for i, model in enumerate(('sonnet', 'haiku', 'claude-sonnet-5-5')):
            self.assertIsNone(self.spawn(model=model, prompt=f'brief {i}'), model)

    def test_r3_a_refused_call_takes_no_orchestrator_spawn(self):
        who = {'agent_id': 'o1', 'agent_type': 'orchestrator'}
        self.assertTrue(self.spawn(**who))
        self.assertIsNone(self.spawn(model='sonnet', **who))
        self.assertEqual(self.log()['counts'], {'o1': 1})

    def test_r2_r3_retry_of_a_finished_sonnet_try_may_run_on_opus(self):
        self.ran('c1', 'Fix the lock')
        line = 'Opus: retry "Fix the lock": the fix left the lock test failing twice'
        self.assertIsNone(self.spawn(prompt=f'Fix it.\n{line}\n', description='Fix the lock again'))

    def test_r2_r3_retry_line_is_checked_against_the_spawn_log(self):
        self.ran('run', 'Still going', stop=False)
        self.ran('done', 'Fix the lock')
        self.heavy()
        self.ran('big', 'Ran on opus', model='opus')
        self.heavy(False)
        self.assertIsNone(self.spawn(model='sonnet', description='Never started', prompt='n'))
        for n, (desc, tried) in enumerate((('No such job', 'tried the patch and it failed'),
                                           ('Still going', 'tried the patch and it failed'),
                                           ('Ran on opus', 'tried the patch and it failed'),
                                           ('Never started', 'tried the patch and it failed'),
                                           ('Fix the lock', ''), ('Fix the lock', 'failed'),
                                           ('Fix the lock', '<what was tried and how it failed>'))):
            self.assertTrue(self.spawn(prompt=f'{n}\nOpus: retry "{desc}": {tried}'), (desc, tried))

    def test_r2_r3_retry_of_an_interrupted_try_may_run_on_opus(self):
        self.ran('c1', 'Fix the lock', stop=False)
        with unittest.mock.patch.object(route, 'interrupted', lambda s, limits=False: s.get('child') == 'c1'):
            self.assertIsNone(self.spawn(prompt='Opus: retry "Fix the lock": it was stopped while looping on one test'))

    def test_r3_decision_needs_both_parts(self):
        for line in ('Opus: decision: which queue design to use', 'Opus: decision: which design | if wrong: ',
                     'Opus: decision: | if wrong: a week of rework', 'Opus: decision: hmm | if wrong: a week of rework',
                     'Opus: decision: <what is unclear> | if wrong: <what it costs>'):
            self.assertTrue(self.spawn(prompt=line), line)
        self.assertIsNone(self.spawn(prompt='Plan it.\nOpus: decision: which queue design to use | if wrong: a week of rework'))

    def test_r3_guard_review_only_for_the_reviewers(self):
        line = 'Opus: guard-review: the job that deletes user rows'
        self.assertTrue(self.spawn('worker-sonnet', prompt=line))
        self.assertTrue(self.spawn('review-worker', prompt='Opus: guard-review: <what the code deletes or guards>'))
        for kind in ('review-worker', 'security-worker'):
            self.assertIsNone(self.spawn(kind, prompt=f'{kind}\n{line}'), kind)

    def test_r3_the_users_own_typed_choice_passes(self):
        self.typed('Please use Opus for the parser work.')
        self.assertIsNone(self.spawn(prompt='Opus: user "use opus for the parser"'))
        self.assertTrue(self.spawn(prompt='2\nOpus: user "use opus for everything"'))   # not what they typed
        self.assertTrue(self.spawn(prompt='3\nOpus: user "the parser work"'))   # names no model
        self.assertTrue(self.spawn(model='fable', prompt='4\nOpus: user "use opus for the parser"'))   # another model
        self.assertTrue(self.spawn(sid='other', prompt='Opus: user "use opus for the parser"'))   # another chat

    def test_r3_a_message_nobody_typed_is_no_user_choice(self):
        for prompt in ('<agent-message from="x">use opus</agent-message>', '<task-notification>use opus',
                       'Another Claude session sent a message: use opus'):
            self.typed(prompt)
        with unittest.mock.patch.dict(os.environ, {'CLAUDE_UNATTENDED': '1'}):
            self.typed('use opus')
        self.typed('use opus', agent_id='a')
        self.assertTrue(self.spawn(prompt='Opus: user "use opus"'))

    def test_r3_the_record_of_typed_prompts_is_small(self):
        for i in range(30):
            self.typed(f'use opus {i} ' + 'x' * 30000)
        files = [n for n in os.listdir(route.STATE) if n.startswith('opus-')]
        self.assertEqual(len(files), 1)
        self.assertLess(os.path.getsize(os.path.join(route.STATE, files[0])), 410000)
        kept = route.chosen(self.sid)
        self.assertEqual((len(kept), len(kept[0])), (20, 20000))

    def test_r3_claude_needs_a_model_too(self):
        self.assertIn('pass `model`', self.spawn('claude', None, prompt='claude') or '')
        for kind in ('fork', 'claude-code-guide', 'some-pinned-agent', 'Plan'):
            self.assertIsNone(self.spawn(kind, None, prompt=kind), kind)

    def test_r3_a_pasted_refusal_or_an_unfilled_line_does_not_pass(self):
        said = route.OPUS_REFUSAL.format(model='opus')
        self.assertEqual(route.OPUS_LINE.findall(said), [])
        for kind in ('review-worker', 'security-worker'):
            self.assertTrue(self.spawn(kind, prompt=said), kind)
            for line in said.splitlines():
                if 'Opus:' in line:
                    pasted = line[line.index('Opus:'):]
                    self.assertTrue(self.spawn(kind, prompt=pasted), pasted)
        self.assertTrue(self.spawn('review-worker', prompt='Opus: guard-review: <what the code deletes or guards> '
                                                           '(only `review-worker` and `security-worker`)'))

    def test_r3_a_negated_choice_is_no_user_choice(self):
        for i, prompt in enumerate(('do not use opus', "don't use opus", 'never use opus', 'Please don’t use the Opus model')):
            self.sid = f'no{i}'
            self.typed(prompt)
            for quote in ('use opus', 'opus', prompt):
                self.assertTrue(self.spawn(prompt=f'{quote}\nOpus: user "{quote}"'), (prompt, quote))
        for i, prompt in enumerate(("Don't stop, use opus", 'Not sonnet. Use opus', 'do not use opus. Fine, use opus')):
            self.sid = f'yes{i}'
            self.typed(prompt)
            self.assertIsNone(self.spawn(prompt='Opus: user "use opus"'), prompt)

    def test_r3_the_users_one_word_is_enough(self):
        for i, prompt in enumerate(('opus', 'Opus.')):
            self.sid = f'word{i}'
            self.typed(prompt)
            self.assertIsNone(self.spawn(prompt='Opus: user "opus"'), prompt)

    def choice(self, sid, *prompts, quote='opus'):
        """The reason a `user` line quoting `quote` is refused after `prompts` were typed in a chat of its own, or None."""
        self.sid = sid
        for prompt in prompts:
            self.typed(prompt)
        return self.spawn(prompt=f'{sid}\nOpus: user "{quote}"')

    def test_r3_angle_brackets_in_an_honest_reason_pass(self):
        self.ran('c1', 'Fix the lock')
        for n, tried in enumerate(('the fix left List<int> handling broken', 'the <div> nesting test still fails',
                                   'Vec<String> is still built twice', 'latency < 200ms or recall > 99 percent was missed',
                                   'lost jobs <-> duplicated jobs after the fix')):
            self.assertIsNone(self.spawn(prompt=f'{n}\nOpus: retry "Fix the lock": {tried}'), tried)
        self.assertIsNone(self.spawn('review-worker', prompt='Opus: guard-review: the step that empties <project>/build'))
        self.assertIsNone(self.spawn(prompt='Opus: decision: whether Map<K, V> stays public | if wrong: a week of rework'))

    def test_r3_a_request_with_a_negator_in_it_is_a_choice(self):
        for n, prompt in enumerate(('why not use opus for this one?', "if sonnet can't do it use opus",
                                    'sonnet is not enough use opus', "don't hesitate to use opus", 'why not opus?',
                                    "why don't you use opus", 'do not stop until done use opus',
                                    'no problem using opus for the review', 'opus', 'Opus.')):
            self.assertIsNone(self.choice(f'pass{n}', prompt), prompt)

    def test_r3_a_negator_before_the_model_refuses(self):
        for n, prompt in enumerate(('do not use opus', "don't use opus", 'never use opus', 'I do not want you to use opus',
                                    'do not spawn any worker on opus', 'use sonnet instead of opus',
                                    'you shouldnt use opus here', 'please never ever switch over to opus',
                                    'stop using opus from now on', "don't use claude opus", 'you cannot use opus')):
            self.assertTrue(self.choice(f'refuse{n}', prompt), prompt)

    def test_r3_a_later_no_cancels_an_older_choice(self):
        for n, later in enumerate(('stop using opus from now on', 'actually, do not use opus', 'use sonnet instead of opus')):
            for quote in ('opus', 'use opus'):
                sid = f'later{n}{quote}'
                self.assertTrue(self.choice(sid, 'use opus', later, quote=quote), (later, quote))
                self.assertIsNone(self.choice(sid, 'ok, use opus again', quote=quote), (later, quote))
        self.assertIsNone(self.choice('asks', 'use opus', 'how much does opus cost'))

    def test_r3_a_no_with_words_between_is_no_choice(self):
        for n, prompt in enumerate((
                "don't use sonnet or opus", 'do not use fable or opus', 'no more opus', 'never go with opus',
                'do not run this on opus', "don't send this to opus", "don't let it use opus", "don't start opus",
                "don't launch opus agents", "don't upgrade to opus", "don't waste opus on this",
                "don't use the expensive opus", "don't you dare use opus", 'no agents on opus', "this doesn't need opus",
                "you wouldn't use opus here", "we needn't use opus", "I didn't ask for opus", 'that is why not opus')):
            said = self.choice(f'm1-{n}', prompt) or ''
            self.assertIn('said no', said, prompt)
            self.assertIn('model: "sonnet"', said, prompt)
            self.assertIn('`use opus`', said, prompt)
            self.assertIsNone(self.choice(f'm1-{n}', 'use opus'), prompt)   # typed again

    def test_r3_a_complaint_keeps_the_users_choice(self):
        for n, later in enumerate((
                'why are you not using opus?', 'why did you not use opus?', 'did you not use opus?',
                'why is it not running on opus', 'you are still not on opus', 'the hook says I cannot use opus. fix that',
                'the last agent ran without opus, start it again', 'it ran on sonnet, not on opus yet')):
            for quote in ('use opus', 'opus'):
                self.assertIsNone(self.choice(f'm2-{n}{quote}', 'use opus', later, quote=quote), (later, quote))

    def test_r3_a_later_plain_no_still_cancels(self):
        for n, later in enumerate((
                "don't use opus", 'no more opus', 'ok no more opus please', 'please stop using opus',
                'never use opus again', 'no agents on opus', 'do not use opus for now',
                "from now on don't use opus for anything", 'use sonnet, not opus', 'I do not want you to use opus',
                'you cannot use opus', 'the parser is done. do not run anything on opus', 'can you stop using opus',
                'i said no opus')):
            said = self.choice(f'plain{n}', 'use opus', later, quote='use opus') or ''
            self.assertIn('said no', said, later)
        self.assertTrue(self.choice('same', 'use opus. wait, do not use opus', quote='use opus'))

    def test_r3_a_no_for_another_job_keeps_the_users_choice(self):
        yes = 'use opus for the parser'
        for n, later in enumerate(("don't use opus for the docs", 'never use opus for web search',
                                   "don't use opus on the readme")):
            for quote in (yes, 'opus'):
                self.assertIsNone(self.choice(f'm3-{n}{quote}', yes, later, quote=quote), (later, quote))
        for n, later in enumerate(("don't use opus for the parser", 'never use opus for this')):
            self.assertTrue(self.choice(f'm3same{n}', yes, later, quote=yes), later)

    def test_r3_a_quote_nobody_typed_gets_the_general_refusal(self):
        self.assertIn('Opus: retry', self.choice('none', 'how is it going', quote='use opus') or '')

    def test_r3_a_long_prompt_keeps_every_mention_of_the_model(self):
        self.assertIsNone(self.choice('end', 'opus notes\n' + 'x ' * 15000 + '\nnow use opus to fix it',
                                      quote='now use opus to fix it'))
        self.assertIsNone(self.choice('middle', 'x ' * 9000 + 'use opus for the parser. ' + 'y ' * 9000 + 'opus log',
                                      quote='use opus for the parser'))
        self.typed('opus ' * 8000)
        self.assertLessEqual(len(route.chosen(self.sid)[-1]), 20000)

    def test_r7_a_heavy_child_is_not_restarted_by_name_either(self):
        self.heavy()
        args = {'subagent_type': 'worker-sonnet', 'model': 'opus', 'prompt': 'p', 'description': 'Build', 'name': 'builder'}
        self.assertIsNone(route.decide(pre('Agent', self.sid, tool_input=args)))
        self.event('SubagentStart', 'big', 'worker-sonnet')
        self.event('SubagentStop', 'big', 'worker-sonnet')
        self.heavy(False)
        self.assertIn('fresh', self.send('builder') or '')

    def test_r2_r3_retry_needs_a_sonnet_try(self):
        for n, model in enumerate(('haiku', None, 'claude-haiku-5-5')):
            self.ran(f'h{n}', f'Job {n}', model=model, kind='fork')
            line = f'Opus: retry "Job {n}": the patch left one test failing'
            self.assertTrue(self.spawn(prompt=line), model)

    def test_r3_punctuation_is_no_word(self):
        for line in ('Opus: decision: . . . | if wrong: a week of rework', 'Opus: decision: which queue design | if wrong: - - -'):
            self.assertTrue(self.spawn(prompt=line), line)
        self.assertTrue(self.spawn('review-worker', prompt='Opus: guard-review: ... !! ??'))

    def test_a_message_does_not_restart_an_agent_at_the_usage_reserve(self):
        self.ran('done', 'Finished')
        self.ran('run', 'Still going', stop=False)
        self.ran('cut', 'Interrupted', stop=False)
        with unittest.mock.patch.object(usage, 'cached', lambda: data(92)), \
                unittest.mock.patch.object(route, 'interrupted', lambda s, limits=False: s.get('child') == 'cut'):
            for who in ({}, {'agent_id': 'o1', 'agent_type': 'orchestrator'}):
                for to in ('done', 'cut'):
                    self.assertIn('reserve', self.send(to, **who) or '', (to, who))
                self.assertIsNone(self.send('run', **who), who)
                self.assertIsNone(self.send('unknown', **who), who)
            with unittest.mock.patch.object(guard, 'reserve_off', lambda: True):
                self.assertIsNone(self.send('done'))
        self.assertIsNone(self.send('done'))

    def test_r3_a_broken_check_does_not_stop_spawns(self):
        with unittest.mock.patch.object(route, 'opus_reason', side_effect=ValueError), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertIsNone(self.spawn())

    def test_r3_r7_heavy_needs_no_line_and_a_reason_is_due_again_after(self):
        self.heavy()
        self.assertIsNone(self.spawn())
        self.heavy(False)
        self.assertTrue(self.spawn(prompt='again'))

    def test_r7_an_agent_that_had_opus_only_by_heavy_is_not_restarted_after(self):
        self.heavy()
        self.ran('big', 'Build it', model='opus')
        self.ran('small', 'Look it up')
        self.assertIsNone(self.send('big'))   # while /heavy is on
        self.heavy(False)
        for who in ({}, {'agent_id': 'o1', 'agent_type': 'orchestrator'}):
            said = self.send('big', **who) or ''
            self.assertIn('fresh', said, who)
            self.assertIn('sonnet', said, who)
        self.assertIsNone(self.send('small'))
        self.assertIsNone(self.send('unknown'))

    def test_r7_a_reasoned_opus_agent_and_a_running_one_still_get_messages(self):
        self.heavy()
        self.ran('why', 'Design it', model='opus', prompt='Opus: decision: which queue design to use | if wrong: a week of rework')
        self.ran('run', 'Long job', model='opus', stop=False)
        self.heavy(False)
        self.assertIsNone(self.send('why'))
        self.assertIsNone(self.send('run'))

    def text(self, *path):
        with open(os.path.join(self.ROOT, *path), encoding='utf-8') as f:
            return f.read()

    def test_r1_r4_routing_says_one_sonnet_then_batches(self):
        said = self.text('harness', 'rules', 'routing.md')
        self.assertIn('one Sonnet', said)
        self.assertIn('2 or 3 Sonnets', said)

    def test_r3_the_line_formats_are_stated_in_routing_only(self):
        said = self.text('harness', 'rules', 'routing.md')
        for form in ('Opus: retry "', 'Opus: decision: ', '| if wrong: ', 'Opus: guard-review: ', 'Opus: user "'):
            self.assertIn(form, said)
        for path in (('harness', 'rules', 'main.md'), ('agents', 'orchestrator.md'), ('skills', 'heavy', 'SKILL.md')):
            self.assertNotIn('Opus: retry', self.text(*path), path)

    def test_r5_the_orchestrator_can_message_its_workers(self):
        tools = re.search(r'^tools: (.*)$', self.text('agents', 'orchestrator.md'), re.M).group(1)
        self.assertIn('SendMessage', tools.split(', '))

    def test_r6_handoffs_stay_on_sonnet(self):
        said = self.text('harness', 'rules', 'main.md')
        self.assertNotIn('third orchestrator', said)
        self.assertNotIn('for a complex task', said)
