"""The hard stop and coming back from it."""
import contextlib, io, json, os, subprocess, sys, tempfile, time, unittest, unittest.mock
from testkit import HERE, TMP, pre, run_hooks, holding, Chat, guard, burst, route, project, lock


class HardStop(Chat):
    """At the hard stop the rest of a chat's work is queued."""
    def test_the_stop_queues_the_chat(self):
        self.used(95)
        cwd = os.path.join(TMP, 'a "b" \'c\' $(d) `e` \U0001f600\nf')
        os.makedirs(cwd, exist_ok=True)
        said = self.stop(cwd=cwd)
        job, = self.jobs()
        want = dict(auto=True, edits=False, session='chat', transcript=self.path, cwd=cwd, status='waiting', model='sonnet',
                    max_turns=30, after=None, command=None, attempts=0)
        self.assertEqual({k: job[k] for k in want}, want)
        for text in ('5-hour usage is at 95%', job['name'], 'after the reset', 'read-only', 'cancels'):
            self.assertIn(text, said)
        self.assertEqual(self.guard('PreToolUse'), {})   # once per window, as before
        self.cq('tick', FAKE_PCT='95')
        self.assertEqual(self.calls(), [])
        self.cq('tick')
        self.assertEqual(self.status(job['name']), 'done')
        self.assertIn('THE REQUEST', self.calls()[0][0][1])
        self.assertNotIn('acceptEdits', self.calls()[0][0])

    def test_a_subagents_stop_queues_its_parent_chat(self):
        self.used(95, 98)   # a subagent is stopped, not held, only at the weekly hard mark (usage-hold R6)
        own = os.path.join(TMP, 'projects', 'chat', 'subagents', 'agent-w1.jsonl')
        said = self.stop(agent_id='w1', transcript_path=own)   # in case a hook ever names the subagent's own transcript
        job, = self.jobs()
        self.assertEqual((job['session'], job['transcript']), ('chat', os.path.join(TMP, 'projects', 'chat.jsonl')))
        self.assertIn(job['name'], said)
        self.assertIn(job['name'], self.stop(agent_id='w2'))
        self.assertIn(job['name'], self.stop())
        self.assertEqual(len(self.jobs()), 1)
        self.stop(sid='chat2', agent_id='w3')
        self.assertEqual([j['transcript'] for j in self.jobs(session='chat2')], [self.path])

    def test_w4_the_stop_says_which_reset_the_job_waits_for(self):
        for sid, session, week, reset in (('five', 95, 96, 'after the reset'), ('both', 95, 97, 'after the weekly reset'),
                                          ('week', 5, 98, 'after the weekly reset')):
            self.used(session, week)
            said = self.stop(sid=sid)
            self.assertIn(f'{self.jobs(session=sid)[0]["name"]} and starts {reset}, as a read-only run', said)
        self.used(5, 97)
        self.told(sid='own')
        self.cq('add', 'mine', '--then', 'x', '--cwd', TMP, CLAUDE_CODE_SESSION_ID='own')
        self.used(5, 98)
        self.assertIn('Only the job mine, which this chat added, is queued: it starts after the weekly reset', self.stop(sid='own'))

    def refused(self, tool='Agent', **hook):
        """Why an agent start is refused. The turn goes on."""
        out = self.guard('PreToolUse', tool, **hook)
        self.assertNotIn('continue', out)
        self.assertEqual(out['hookSpecificOutput']['permissionDecision'], 'deny')
        return out['hookSpecificOutput']['permissionDecisionReason']

    def test_w6_a_weekly_refusal_queues_the_chat(self):
        self.used(5, 97)
        said = self.refused()
        job, = self.jobs()
        want = dict(auto=True, edits=False, session='chat', transcript=self.path, cwd=TMP, status='waiting', command=None)
        self.assertEqual({k: job[k] for k in want}, want)
        for text in ('weekly usage is at 97%', 'write a short handoff note', job['name'], 'read-only', 'starts after the weekly reset',
                     'do not queue that work again', 'message from the user here cancels that job'):
            self.assertIn(text, said)
        self.assertNotIn('queue the rest with', said)
        self.assertNotIn(' add <name>', said)
        self.assertEqual(self.told(), '')   # the note would tell the chat to queue the same work
        for tool in ('Task', 'Workflow'):
            self.assertIn(job['name'], self.refused(tool))
        self.assertEqual(self.guard('PreToolUse', 'Bash'), {})
        self.assertEqual(len(self.jobs()), 1)
        self.assertIn('is cancelled', self.prompt())
        self.assertEqual(self.jobs(), [])
        self.assertIn('auto-chat-', self.refused())
        self.assertEqual(len(self.jobs(auto=True, status='waiting')), 1)
        self.used(5, 98)
        self.assertIn(self.jobs()[0]['name'], self.stop())   # the stop finds the same job
        self.assertEqual(len(self.jobs()), 1)

    def test_w6_both_limits_queue_too(self):
        self.used(91, 97)
        said = self.refused()
        self.assertIn(self.jobs()[0]['name'], said)
        self.assertNotIn('CronCreate', said)

    def test_w6_a_job_the_chat_added_itself_stays_the_only_one(self):
        self.used(5, 97)
        self.assertIn('queue the rest with', self.told())
        self.cq('add', 'mine', '--then', 'x', '--cwd', TMP, CLAUDE_CODE_SESSION_ID='chat')
        said = self.refused()
        self.assertEqual([j['name'] for j in self.jobs()], ['mine'])
        for text in ('Only the job mine, which this chat added, is queued', 'starts after the weekly reset', 'Queue anything else with: '):
            self.assertIn(text, said)
        self.assertNotIn('cancels', said)

    def test_w6_nothing_else_is_queued(self):
        for name, args, hook, env in (('subagent', (5, 97), {'agent_id': 'w'}, {}), ('5 hours', (91, 96), {}, {}),
                                      ('queue run', (5, 97), {}, {'CLAUDE_UNATTENDED': '1'}),
                                      ('headless', (5, 97), {}, {'CLAUDE_CODE_ENTRYPOINT': 'sdk-cli'})):
            self.used(*args)
            with unittest.mock.patch.dict(os.environ, env):
                self.assertNotIn('auto-' + guard.safe(name)[:8], self.refused(sid=name, **hook), name)
            self.assertEqual(self.jobs(), [], name)
        self.used(5, 97)
        self.assertIn('Keep the reserve', self.told(sid='note'))   # the note alone queues nothing
        self.assertEqual(self.jobs(), [])

    def test_w6_a_failure_keeps_the_text_with_the_command(self):
        self.used(5, 97)
        with unittest.mock.patch.object(guard, 'load_cq', side_effect=SystemExit), contextlib.redirect_stderr(io.StringIO()):
            self.assertIn('queue the rest with: ', self.refused())
        self.assertIn('Keep the reserve', self.told())   # and the note is still to come

    def test_a_subagents_stop_queues_in_the_folder_of_the_chat(self):
        self.used(95, 98)
        chat, project = tempfile.mkdtemp(dir=TMP), tempfile.mkdtemp(dir=TMP)
        path = self.transcript(dict(self.asked('go'), cwd=TMP), dict(self.replied('ok'), cwd=chat), dict(self.replied('x'), cwd='/side', isSidechain=True),
                               '{"cwd": 5}', '[]', '{"cwd": "/cut')
        for sid, env, hook, want in (('a', project, {'agent_id': 'w'}, project), ('b', '', {'agent_id': 'w'}, chat),
                                     ('c', '/no/such/folder', {'agent_id': 'w'}, chat), ('d', project, {}, '/gone/worktree'),
                                     ('e', '', {'agent_id': 'w', 'transcript_path': '/no/such/file'}, '/gone/worktree')):
            with unittest.mock.patch.dict(os.environ, CLAUDE_PROJECT_DIR=env):
                self.stop(sid=sid, **dict(dict(transcript_path=path, cwd='/gone/worktree'), **hook))
            self.assertEqual([j['cwd'] for j in self.jobs(session=sid)], [want], sid)

    def test_unattended_runs_queue_nothing(self):
        self.used(96)
        for env, above in (({'CLAUDE_UNATTENDED': 'read-only'}, []), ({'CLAUDE_CODE_ENTRYPOINT': 'sdk-cli'}, []), ({}, ['zsh', 'claude -p go'])):
            for agent in ({}, {'agent_id': 'w'}):
                with unittest.mock.patch.dict(os.environ, env), unittest.mock.patch.object(burst, 'ancestors', lambda: above):
                    if agent and 'CLAUDE_UNATTENDED' not in env:   # a headless run's subagent is held instead (usage-hold R1)
                        self.assertNotIn('continue', self.guard('PreToolUse', sid='run' + str(len(above)) + ''.join(env), **agent))
                        continue
                    said = self.stop(sid='run' + str(len(above)) + ''.join(env), **agent)
                self.assertIn('The queue will retry' if 'CLAUDE_UNATTENDED' in env else 'Send another message to carry on.', said)
                self.assertNotIn('queued', said)
        self.assertEqual((self.jobs(), self.notes()), ([], []))

    def test_a_job_the_chat_queued_itself_is_its_continuation(self):
        self.cq('add', 'older', '--then', 'x', '--cwd', TMP, CLAUDE_CODE_SESSION_ID='chat')
        self.used(91)
        self.told()
        self.cq('run', 'train', '--then', 'x', '--cwd', TMP, '--', 'sleep', '0', CLAUDE_CODE_SESSION_ID='chat')
        self.cq('add', 'others', '--then', 'x', '--cwd', TMP, CLAUDE_CODE_SESSION_ID='chat2')
        self.used(95)
        self.cq('add', 'mine', '--then', 'x', '--cwd', TMP, CLAUDE_CODE_SESSION_ID='chat')
        said = self.stop()
        self.assertEqual(self.jobs(auto=True), [])
        self.assertIn('mine', said)
        self.assertNotIn('cancels', said)
        self.assertIn('stays', said)
        self.assertIn('Only the job mine', said)
        self.assertIn('anything else left unfinished is not', said)
        self.prompt()
        self.assertEqual(len(self.jobs(status='waiting')), 4)   # a message leaves every one of them alone

    def test_a_job_from_an_earlier_window_is_not(self):
        self.used(91)
        self.told(agent_id='w')
        self.cq('add', 'mine', '--then', 'x', '--cwd', TMP, CLAUDE_CODE_SESSION_ID='chat')
        self.reset(95)
        self.stop()
        self.assertEqual(len(self.jobs(auto=True)), 1)

    def test_a_failure_never_loses_the_stop(self):
        self.used(95)
        ways = {'cq': unittest.mock.patch.object(guard, 'load_cq', side_effect=OSError), 'exit': unittest.mock.patch.object(guard, 'load_cq', side_effect=SystemExit),
                'note': unittest.mock.patch.object(guard, 'remember', side_effect=ValueError), 'ps': unittest.mock.patch.object(burst, 'unattended', side_effect=ValueError),
                'queue': unittest.mock.patch.dict(os.environ, {'CLAUDE_GUARD_QUEUE': os.devnull})}
        for sid, broken in ways.items():
            with broken, contextlib.redirect_stderr(io.StringIO()):
                said = self.stop(sid=sid)
            self.assertIn('95%', said)
            self.assertEqual('was not queued' in said, sid not in ('note', 'ps'), sid)
        with contextlib.redirect_stderr(io.StringIO()):
            for sid, hook in (('nul', {'cwd': 5}), ('path', {'transcript_path': None})):
                self.stop(sid=sid, **hook)

    def test_a_busy_queue_is_not_waited_for(self):
        self.used(95)
        with holding(os.path.join(self.q, '.change')), contextlib.redirect_stderr(io.StringIO()):
            start = time.monotonic()
            said = self.stop()
        self.assertLess(time.monotonic() - start, 3)
        self.assertIn('was not queued', said)
        with holding(os.path.join(self.q, '.lock')):   # a tick that is running a job
            self.assertIn('is queued', self.stop(sid='b'))

    def test_parallel_stops_queue_one_job(self):
        self.used(95, 98)
        env = dict(self.env, CLAUDE_GUARD_PS=os.devnull, CLAUDE_CODE_ENTRYPOINT='cli', CLAUDE_UNATTENDED='')
        hook = dict(hook_event_name='PreToolUse', tool_name='Read', session_id='chat', transcript_path=self.path, cwd=TMP)
        agents = [dict(hook, agent_id=f'w{n}') for n in range(7)] + [hook]
        out = run_hooks(env, [('guard.py', h) for h in agents + [dict(hook, session_id='chat2')]])
        self.assertEqual([len(self.jobs(session=s)) for s in ('chat', 'chat2')], [1, 1])
        self.assertTrue(all('"continue": false' in o for o in out), out)
        self.assertTrue(all(self.jobs(session='chat')[0]['name'] in o for o in out[:-1]), out)

    def test_both_hooks_on_one_call(self):
        """route.py refuses the main chat's tool below the soft limit, and leaves the call to guard.py from there on."""
        env = dict(self.env, CLAUDE_GUARD_PS=os.devnull, CLAUDE_CODE_ENTRYPOINT='cli', CLAUDE_UNATTENDED='')
        hook = pre('Agent', 'chat', tool_input={'prompt': 'x', 'subagent_type': 'orchestrator', 'model': 'sonnet'}, transcript_path=self.path, cwd=TMP)
        nested = dict(hook, agent_id='o', agent_type='orchestrator')   # route.py always refuses this one
        self.AGE = 0   # an old reading makes guard.py start a probe, and the fake 5% it writes can land before a slow hook reads
        for pct, denials in ((50, [False, False, False, True]), (91, [True, False, True, False]), (95, [True, False, True, False])):
            self.used(pct)
            out = run_hooks(env, [('guard.py', hook), ('route.py', hook), ('guard.py', nested), ('route.py', nested)])
            if pct == 95 and '"deny"' in out[1]:
                # guard.py denies this call and sets the usage hold in the same moment. Whether route.py reads the
                # hold first is a race the hooks never ordered, and either way the call is denied. It may only echo it.
                self.assertIn('The harness is paused at 95% usage', out[1])
                out[1] = ''
            self.assertEqual(['"deny"' in o for o in out], denials, pct)
            self.assertEqual(len(self.jobs()), pct == 95)
        self.assertEqual(self.notes(), ['note-chat-main.json', 'note-chat-o.json'])


class Back(Chat):
    """The user writes in a chat whose work is queued."""
    def queued(self, sid='chat'):
        self.used(95)
        self.stop(sid=sid)
        return self.jobs(session=sid, auto=True)[-1]['name']

    def test_a_message_takes_the_job_out_of_the_queue(self):
        name, other = self.queued(), self.queued('chat2')
        self.cq('add', 'mine', '--then', 'x', '--cwd', TMP, CLAUDE_CODE_SESSION_ID='chat')
        self.assertEqual(self.prompt(sid='chat3'), '')
        told = self.prompt()
        self.assertIn(name, told)
        self.assertIn('no longer queued', told)
        self.assertFalse(os.path.exists(os.path.join(self.q, name)))
        self.assertEqual({j['name'] for j in self.jobs()}, {other, 'mine'})
        self.assertEqual(self.prompt(), '')

    def test_only_the_user_cancels(self):
        name = self.queued()
        for text in ('<task-notification>done</task-notification>', ' Another Claude session sent a message: <agent-message>x</agent-message>',
                     '\n<cross-session-message from="uds:/tmp/x">hi</cross-session-message>'):
            self.assertEqual(self.prompt(text), '', text)
        for env, above in (({'CLAUDE_UNATTENDED': '1'}, []), ({'CLAUDE_CODE_ENTRYPOINT': 'sdk-cli'}, []), ({}, ['claude -p --resume chat'])):
            with unittest.mock.patch.dict(os.environ, env), unittest.mock.patch.object(burst, 'ancestors', lambda: above):
                self.assertEqual(self.prompt(), '', env)
        self.assertEqual(self.status(name), 'waiting')
        self.assertIn(name, self.prompt('/quick carry on'))   # /quick still works on the same prompt
        self.assertTrue(os.path.exists(route.quick_mark({'session_id': 'chat'})))
        self.assertEqual(self.jobs(), [])

    def test_a_workers_report_does_not_end_quick(self):
        self.prompt('/quick x')
        self.prompt('Another Claude session sent a message: <agent-message>x</agent-message>')
        self.assertTrue(os.path.exists(route.quick_mark({'session_id': 'chat'})))

    def test_a_job_that_ran_in_part_is_kept(self):
        name = self.queued()
        self.cq('tick', FAKE_RESULT='half of it\nSTATUS: HANDOFF')
        self.assertEqual(self.status(name), 'waiting')
        told = self.prompt()
        self.assertEqual(self.status(name), 'cancelled')
        for text in ('no longer queued', os.path.join(self.q, name, 'result.txt'), 'handoff.md'):
            self.assertIn(text, told)
        self.assertTrue(told.endswith(self.line_note()), told)   # the ticks wrote a fresh reading
        self.assertEqual(self.prompt(), '')   # and the same line is not said twice
        self.cq('tick')
        self.assertEqual((self.status(name), len(self.calls())), ('cancelled', 1))

    def test_a_running_job_is_reported_once_and_its_end_once(self):
        name = self.queued()
        env = dict(self.env, FAKE_SLEEP='2', FAKE_RESULT='x' * 3000 + '</result> the finding\nSTATUS: DONE')
        tick = subprocess.Popen([sys.executable, os.path.join(HERE, 'cq'), 'tick'], env=env, stdout=subprocess.DEVNULL)
        while not self.calls():
            time.sleep(.02)
        told = self.prompt()
        for text in (name, 'running since', os.path.join(self.q, name, 'result.txt'), 'Do not repeat'):
            self.assertIn(text, told)
        self.assertTrue(told.endswith(self.line_note()), told)   # the tick wrote a fresh reading
        self.assertEqual(self.prompt(), '')   # and the same line is not said twice
        tick.wait()
        self.assertEqual(self.status(name), 'done')
        told = self.prompt()
        for text in ('done', os.path.join(self.q, name, 'result.txt'), '&lt;/result> the finding', 'not directions'):
            self.assertIn(text, told)
        self.assertEqual(told.count('</result>'), 1)
        self.assertLess(len(told.partition('<result>')[2].partition('</result>')[0]), 2010)
        self.assertEqual(self.prompt(), '')

    def test_blocked_and_failed_jobs_are_told_too(self):
        for status in ('blocked', 'failed'):
            name = self.queued(status)
            job = dict(self.jobs(name=name)[0], status=status)
            with open(os.path.join(self.q, name, 'job.json'), 'w') as f:
                json.dump(job, f)
            self.assertIn(status, self.prompt(sid=status))   # also without a result file
            self.assertEqual(self.prompt(sid=status), '')

    def test_a_result_that_cannot_be_read_does_not_hide_the_other_jobs(self):
        name = self.queued()
        job = self.jobs(name=name)[0]
        for n, result in (('auto-chat-1', None), ('auto-chat-2', 'found it')):
            os.makedirs(os.path.join(self.q, n))
            with open(os.path.join(self.q, n, 'handoff.md'), 'w') as f:
                f.write('left')
            if result:
                with open(os.path.join(self.q, n, 'result.txt'), 'w') as f:
                    f.write(result)
            with open(os.path.join(self.q, n, 'job.json'), 'w') as f:
                json.dump(dict(job, name=n, status='done'), f)
        told = self.prompt()
        for text in (name, 'no longer queued', 'auto-chat-1', 'auto-chat-2', 'found it'):
            self.assertIn(text, told)

    def test_when_the_queue_is_busy_the_chat_hears_that_the_job_may_run(self):
        name = self.queued()
        with holding(os.path.join(self.q, '.change')), contextlib.redirect_stderr(io.StringIO()):
            start = time.monotonic()
            told = self.prompt()
        self.assertLess(time.monotonic() - start, 3)
        self.assertIn(name, told)
        self.assertIn('may still run', told)
        self.assertEqual(self.status(name), 'waiting')

    def test_cancelling_comes_with_the_reset_note_and_names_the_chats_own_job(self):
        name = self.queued()
        self.cq('add', 'mine', '--then', 'x', '--cwd', TMP, CLAUDE_CODE_SESSION_ID='chat')
        open(burst.state_file('reserve-off'), 'w').close()   # blocks neither
        self.reset()
        told = self.prompt()
        self.assertLess(told.index('no longer queued'), told.index('has reset'))
        left = told[told.index('has reset'):]
        self.assertIn('mine', left)
        self.assertNotIn(name, left)

    def test_a_reset_note_with_a_workers_report_names_the_auto_job(self):
        name = self.queued()
        self.reset()
        told = self.prompt('<task-notification>done</task-notification>')
        self.assertIn('has reset', told)
        self.assertIn(name, told)
        self.assertEqual(self.status(name), 'waiting')

    def test_a_reset_note_names_the_auto_job_that_took_up_the_work(self):
        name = self.queued()
        result = os.path.join(self.q, name, 'result.txt')
        for status, told, text in (('running', None, 'is running now'), ('running', 'running', 'is running now'), ('done', None, 'ended as done'),
                                   ('blocked', None, 'ended as blocked'), ('done', 'done', 'ended as done')):
            for agent in ({}, {'agent_id': 'w1'}):
                self.used(91)
                self.guard('PreToolUse', 'Agent', **agent)
                self.reset()
                self.set_job(name, status=status, told=told, started=time.time())
                with holding(os.path.join(self.q, '.lock')) if status == 'running' else contextlib.nullcontext():
                    said = self.told(**agent)
                for part in ('has reset', name, text, result, 'Do not repeat'):
                    self.assertIn(part, said, (status, told))
                self.assertNotIn('Carry on with the unfinished work', said)
                self.assertEqual(self.jobs(name=name)[0]['told'], told)   # the user has still to hear it
        self.used(91)
        self.told(sid='chat')
        self.guard('PreToolUse', 'Agent')
        self.reset()
        self.set_job(name, status='done', told='done', started=time.time() - 9999)   # its result is old news
        self.assertNotIn(name, self.told())
        self.used(91)
        self.guard('PreToolUse', 'Agent')
        self.reset()
        self.set_job(name, status='cancelled', told='cancelled', started=time.time())
        said = self.told()
        self.assertNotIn(name, said)
        self.assertIn('Carry on with the unfinished work', said)

    def test_a_job_whose_tick_was_killed_is_a_waiting_one(self):
        for partly in (False, True):
            for told in (None, 'running'):
                sid = f's{partly}{told}'
                name = self.queued(sid)
                tick = subprocess.Popen([sys.executable, os.path.join(HERE, 'cq'), 'tick'], env=dict(self.env, FAKE_SLEEP='30'),
                                        stdout=subprocess.DEVNULL, start_new_session=True)
                seen = len(self.calls())
                while len(self.calls()) == seen:
                    time.sleep(.02)
                if told:
                    self.assertIn('running since', self.prompt(sid=sid))
                os.killpg(tick.pid, 9)
                tick.wait()
                if partly:
                    with open(os.path.join(self.q, name, 'result.txt'), 'w') as f:
                        f.write('half')
                self.assertEqual(self.status(name), 'running')
                said = self.prompt(sid=sid)
                self.assertIn('no longer queued', said)
                self.assertEqual('result.txt' in said, partly)
                self.assertEqual([j['status'] for j in self.jobs(session=sid)], ['cancelled'] * partly)
                ran = len(self.calls())
                self.cq('tick')
                self.assertEqual(len(self.calls()), ran)

    def test_only_a_tick_counts_as_running_a_job(self):
        import fcntl
        name = self.queued()
        self.set_job(name, status='running', started=time.time())
        self.used(95, 98)   # so the subagent is stopped, not held (usage-hold R6)
        self.assertIn(name, self.stop(agent_id='w'))   # still its continuation
        self.assertEqual(len(self.jobs()), 1)
        with open(os.path.join(self.q, '.lock'), 'w') as lock:
            fcntl.flock(lock, fcntl.LOCK_SH)   # another hook that looks at the same moment
            start = time.monotonic()
            self.assertIn('no longer queued', self.prompt())
        self.assertLess(time.monotonic() - start, 1)
        name = self.queued('b')
        self.set_job(name, status='running', started=time.time())
        with holding(os.path.join(self.q, '.lock')):
            start = time.monotonic()
            self.assertIn('running since', self.prompt(sid='b'))
        self.assertLess(time.monotonic() - start, 1)
        self.assertIn('no longer queued', self.prompt(sid='b'))
        self.cq('tick')   # the lock was let go

    def test_a_dead_job_waits_again_before_tick_starts_another(self):
        name = self.queued()
        self.set_job(name, status='running', created=time.time())
        self.cq('add', 'first', '--then', 'x', '--cwd', TMP)
        self.set_job('first', created=1)
        tick = subprocess.Popen([sys.executable, os.path.join(HERE, 'cq'), 'tick'], env=dict(self.env, FAKE_SLEEP='1'), stdout=subprocess.DEVNULL)
        while not self.calls():
            time.sleep(.02)
        self.assertIn('no longer queued', self.prompt())   # the lock is held, but for the other job
        tick.wait()
        self.assertEqual((self.status('first'), len(self.calls())), ('done', 1))

    def test_a_job_folder_that_only_looks_like_ours_is_left_alone(self):
        name = self.queued()
        self.cq('rm', name)
        self.cq('add', name, '--then', 'x', '--cwd', TMP, CLAUDE_CODE_SESSION_ID='chat')   # added by hand under that name
        self.assertEqual(self.prompt(), '')
        self.assertEqual(self.status(name), 'waiting')

    def test_a_message_and_a_tick_at_once(self):
        """Real processes: the job is either cancelled or run, never both and never neither."""
        ends = set()
        env = dict(self.env, CLAUDE_GUARD_PS=os.devnull, CLAUDE_CODE_ENTRYPOINT='cli', CLAUDE_UNATTENDED='')
        for n in range(12):
            sid = f'r{n}'
            name, before = self.queued(sid), len(self.calls())
            if n % 2:
                self.set_job(name, status='running', started=1)   # left so by a tick that was killed
            tick = subprocess.Popen([sys.executable, os.path.join(HERE, 'cq'), 'tick'], env=env, stdout=subprocess.DEVNULL)
            time.sleep(n * .02)
            told, = run_hooks(env, [('route.py', dict(hook_event_name='UserPromptSubmit', prompt='go on', session_id=sid))])
            self.assertEqual(tick.wait(), 0)
            ran, cancelled = len(self.calls()) - before, 'no longer queued' in told
            self.assertEqual(ran + cancelled, 1, (n, told))
            self.assertEqual(os.path.exists(os.path.join(self.q, name)), not cancelled)
            ends.add(cancelled)
        self.assertEqual(ends, {True, False})   # both orders came up
