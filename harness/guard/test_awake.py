#!/usr/bin/env python3
"""Keep awake (docs/specs/keep-awake.md): what counts as live, the hold, the queue, the hook and /agentview's line. The
caffeinate, pmset and process list are stand-ins, so no test holds the real Mac or looks at a real chat."""
import contextlib, fcntl, json, os, signal, subprocess, sys, tempfile, threading, time, unittest
from unittest import mock

import tests
from tests import TMP, HERE, QueueCase, agentview, own_state
import awake, awake_tool, pause

HOUR = 3600
SNAP = "/bin/zsh -c source /x/.claude/shell-snapshots/snapshot-zsh-1.sh && eval 'make test'"
CAFFEINATE = '''#!/bin/sh
if [ "$1" = -is ]; then shift; exec "$@"; fi
while [ -e "$0" ]; do sleep 1; done
'''
PMSET = '''#!/bin/sh
if [ "$2" = batt ]; then echo look >> "%(at)s/looks"; cat "%(at)s/power"; [ -e "%(at)s/slow" ] && sleep 1; exit 0; fi
[ -e "%(at)s/broken" ] && { echo none; exit; }
ps -axww -o pid=,command= | grep "%(at)s/caffeinate -i" | sed 's/^ *\\([0-9]*\\).*/   pid \\1(caffeinate): [0x1] PreventUserIdleSystemSleep/'
'''
MAINS = "Now drawing from 'AC Power'\n -InternalBattery-0 (id=1)\t{}%; charging; present: true\n"
BATTERY = "Now drawing from 'Battery Power'\n -InternalBattery-0 (id=1)\t{}%; discharging; 2:00 remaining present: true\n"


def holding(at):
    """The stand-in caffeinates that run now."""
    out = subprocess.run(['ps', '-axww', '-o', 'pid=,command='], capture_output=True, text=True).stdout
    return [int(row.split()[0]) for row in out.splitlines() if row.endswith(f'{at}/caffeinate -i -t 600')]


holding_lock = tests.holding


def fakes(test):
    """A folder with a stand-in caffeinate, pmset and process list, and the environment that points at them."""
    at = tempfile.mkdtemp(dir=TMP)
    for name, text in (('caffeinate', CAFFEINATE), ('pmset', PMSET % {'at': at}), ('ps', ''), ('power', BATTERY.format(80))):
        with open(os.path.join(at, name), 'w') as f:
            f.write(text)
        os.chmod(os.path.join(at, name), 0o755)
    # without its file a stand-in cannot start any more, and one that slipped through ends by itself
    def clean():
        os.remove(os.path.join(at, 'caffeinate'))
        for pid in holding(at):
            with contextlib.suppress(ProcessLookupError):   # it has ended since it was listed
                os.kill(pid, signal.SIGKILL)
    test.addCleanup(clean)
    return at, {'CLAUDE_AWAKE_BIN': os.path.join(at, 'caffeinate'), 'CLAUDE_AWAKE_PMSET': os.path.join(at, 'pmset'),
                'CLAUDE_AWAKE_PS': os.path.join(at, 'ps')}


class Case(unittest.TestCase):
    def setUp(self):
        self.state = own_state(self)
        self.at, env = fakes(self)
        self.q, self.cfg = tempfile.mkdtemp(dir=TMP), tempfile.mkdtemp(dir=TMP)
        p = mock.patch.dict(os.environ, {**env, 'CLAUDE_GUARD_STATE': self.state, 'CLAUDE_GUARD_QUEUE': self.q,
                                         'CLAUDE_CONFIG_DIR': self.cfg})
        p.start()
        self.addCleanup(p.stop)
        self.now = time.time()
        self.rows = []
        self.chat('A', 900001)

    def put(self, path, text, ago=0):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as f:
            f.write(text if isinstance(text, str) else json.dumps(text))
        os.utime(path, (self.now - ago,) * 2)
        return path

    def ps(self, pid, ppid, command, age='10:00', stat='S'):
        self.rows.append(f'{pid} {ppid} {age} {stat} {command}')
        self.put(os.path.join(self.at, 'ps'), '\n'.join(self.rows) + '\n')

    def die(self, pid):
        self.rows = [r for r in self.rows if not r.startswith(f'{pid} ')]
        self.put(os.path.join(self.at, 'ps'), '\n'.join(self.rows) + '\n')

    def chat(self, sid, pid):
        self.ps(pid, 1, 'claude')
        # written after its process began. The stand-in's age stays the same, so its start moves on with each look
        self.put(os.path.join(self.cfg, 'sessions', f'{pid}.json'),
                 {'pid': pid, 'sessionId': sid, 'startedAt': self.now * 1000})

    def agent(self, sid='A', age=60, child='a1', wrote=0):
        log = self.put(os.path.join(self.cfg, 'log', f'{child}.jsonl'), '{}', wrote)
        self.put(os.path.join(self.state, f'spawns-{sid}.json'), {'spawns': [
            {'id': 'c1', 't': self.now - age, 'parent': 'main', 'child': child, 'type': 'worker-sonnet', 'desc': 'Build it',
             'log': log}]})

    def pause(self, **flag):
        self.put(os.path.join(self.state, 'hold.json'), flag)

    def power(self, text):
        self.put(os.path.join(self.at, 'power'), text)

    def usage(self, session=10, week=10):
        self.put(os.path.join(self.state, 'usage.json'), {'at': self.now, **{
            k: {'pct': v, 'resets_at': self.now + HOUR} for k, v in (('session', session), ('week', week))}})

    def job(self, name='j', ago=60, **more):
        self.put(os.path.join(self.q, name, 'job.json'), dict({
            'name': name, 'then': 'x', 'cwd': TMP, 'model': 'sonnet', 'max_turns': 5, 'created': self.now - ago,
            'status': 'waiting', 'attempts': 0, 'after': None, 'command': None, 'pid': None}, **more))

    def stop(self, sid='A', tasks=(), crons=()):
        return {'hook_event_name': 'Stop', 'session_id': sid,
                'transcript_path': os.path.join(self.cfg, 'projects', 'p', f'{sid}.jsonl'),
                'background_tasks': [{'id': i, 'type': kind, 'status': 'running'} for i, kind in tasks],
                'session_crons': [{'id': 'c', 'schedule': s, 'recurring': True, 'prompt': 'x'} for s in crons]}

    def installed_hooks(self):
        path = os.path.join(os.path.dirname(HERE), 'install.py')
        import importlib.util
        spec = importlib.util.spec_from_file_location('harness_install', path)
        install = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(install)
        return install.Install.our_hooks(mock.Mock(hook_cmd=lambda script: script))

    def assertHeld(self, *args, **more):
        awake.check(*args, **more)
        self.assertEqual(len(holding(self.at)), 1, awake.line())

    def assertFree(self, *args, **more):
        awake.check(*args, **more)
        time.sleep(.1)
        self.assertEqual(holding(self.at), [], awake.line())


class Live(Case):
    """What counts as live, and the hold that follows from it."""
    def test_r1_a_running_subagent_holds_at_a_stop(self):
        self.agent()
        self.assertHeld(self.stop())
        self.assertIn('1 agent', awake.line())

    def test_r1_a_background_shell_of_an_open_chat_holds(self):
        self.ps(900002, 900001, SNAP)
        self.assertHeld()
        self.assertIn('1 background shell', awake.line())

    def test_r1_a_shell_that_belongs_to_no_open_chat_does_not_count(self):
        self.ps(900002, 1, SNAP)
        self.assertFree()

    def test_r1_a_headless_run_holds_unless_stopped(self):
        self.ps(900005, 1, 'claude -p hello')
        self.assertHeld()
        self.die(900005)
        self.ps(900005, 1, 'claude -p hello', stat='T')
        self.assertFree()

    def test_r1_r5_a_long_headless_run_holds_while_it_writes_and_else_the_line_says_so(self):
        run = subprocess.Popen(['sleep', '60'], cwd=tempfile.mkdtemp(prefix='a b_c.', dir=TMP))   # its folder is read from the system
        self.addCleanup(lambda: (run.kill(), run.wait()))
        self.ps(run.pid, 1, 'claude -p hello', age='01:31:00')
        self.assertFree()
        self.assertIn('headless run shows no progress for an hour', awake.line())
        cwd = os.path.realpath(subprocess.run(['/usr/sbin/lsof', '-a', '-d', 'cwd', '-Fn', '-p', str(run.pid)], capture_output=True,
                                              text=True).stdout.split('\nn')[1].strip())
        name = ''.join(c if c.isascii() and c.isalnum() else '-' for c in cwd)
        log = os.path.join(self.cfg, 'projects', name, 'S', 'subagents', 'agent-x.jsonl')
        self.put(log, '{}', ago=2 * HOUR)
        self.put(os.path.join(self.cfg, 'projects', name, 'memory', 'x.md'), 'x')   # not a transcript
        self.put(os.path.join(self.cfg, 'projects', 'another', 'y.jsonl'), '{}')
        self.assertFree()
        self.put(log, '{}', ago=60)
        self.assertHeld()
        self.assertIn('1 headless run', awake.line())

    def test_r5_a_silent_headless_run_lets_go_after_an_hour(self):
        self.ps(900005, 1, 'claude -p hello', age='01:15:00')
        self.assertFree()
        self.assertIn('headless run shows no progress for an hour', awake.line())

    def test_r1_a_shell_live_by_age_survives_a_failing_lsof(self):
        self.ps(900002, 900001, SNAP, age='02:00:00')
        self.ps(900003, 900001, SNAP, age='00:30')
        for error in (FileNotFoundError, subprocess.TimeoutExpired('lsof', 5)):
            with mock.patch.object(awake, 'outputs', side_effect=error):
                self.assertHeld()
                self.assertIn('1 background shell', awake.line())

    def test_r1_other_events_start_a_hold_and_keep_what_the_last_stop_recorded(self):
        for event in ('StopFailure', 'SubagentStart'):
            self.assertHeld(self.stop(tasks=[('w', 'workflow')], crons=['* * * * *']))
            path = os.path.join(self.state, 'awake', 'chats.json')
            with open(path) as f:
                before = json.load(f)
            hook = {k: v for k, v in self.stop().items() if k not in ('background_tasks', 'session_crons')}
            self.assertHeld({**hook, 'hook_event_name': event, 'agent_id': 'a9'})
            with open(path) as f:
                self.assertEqual(json.load(f), before, event)
            self.assertFree(self.stop())
            self.agent()
            self.assertHeld({**hook, 'hook_event_name': event, 'agent_id': 'a1'})
            os.remove(os.path.join(self.state, 'spawns-A.json'))
            self.assertFree()

    def test_r1_an_agent_is_held_from_its_start_before_the_router_has_it(self):
        start = {'hook_event_name': 'SubagentStart', 'session_id': 'A', 'agent_id': 'a9', 'agent_type': 'Explore'}
        self.assertHeld(start)
        self.assertFree()   # the next look goes by the router's log
        self.pause(since=self.now - 60, reason='user')
        self.assertFree(start)

    def test_r1_an_interrupted_turn_with_only_a_background_shell_is_held(self):
        self.ps(900002, 900001, SNAP)
        self.assertHeld({'hook_event_name': 'Interrupt', 'session_id': 'A', 'source': 'user', 'reason': 'interrupt',
                         'transcript_path': self.stop()['transcript_path'], 'cwd': TMP})

    def test_r1_a_run_that_ends_on_an_api_error_does_not_count_itself(self):
        self.ps(900005, 1, 'claude -p hello')
        self.ps(os.getppid(), 900005, '/bin/sh -c awake.py')
        self.assertFree({'hook_event_name': 'StopFailure', 'session_id': 'H', 'error': 'rate_limit'})

    def test_r1_the_run_whose_turn_ends_does_not_count_itself(self):
        self.ps(900005, 1, 'claude -p hello')
        self.ps(os.getppid(), 900005, '/bin/sh -c awake.py')
        self.assertFree(self.stop('H'))
        self.assertHeld()   # seen from anywhere else it is a live run

    def test_r1_tasks_only_the_payload_knows_hold_too(self):
        for kind in ('workflow', 'teammate'):
            self.assertHeld(self.stop(tasks=[('t1', kind)]))
            self.assertHeld()   # kept for the next check
            self.assertFree(self.stop())   # the next turn end no longer lists it
        self.assertFree(self.stop(tasks=[('t1', 'cloud session'), ('t2', 'MCP task')]))

    def test_r3_a_listed_task_that_a_look_can_see_holds_only_at_that_stop(self):
        for kind in ('shell', 'monitor', 'subagent'):
            self.assertHeld(self.stop(tasks=[('t1', kind)]))
            self.assertFree()   # nothing shows it, so it has ended or its id matches nothing

    def test_r3_a_monitor_is_counted_once(self):
        self.ps(os.getppid(), 900001, '/bin/sh -c awake.py')
        self.ps(900002, 900001, SNAP)   # its output is a pipe
        self.assertHeld(self.stop(tasks=[('m1', 'monitor')]))
        found = awake.look(self.stop(tasks=[('m1', 'monitor')]))[0]
        self.assertEqual(len(found), 1, found)
        self.assertIn('by 1 background shell.', awake.line())
        self.die(900002)
        self.assertFree()

    def test_r5_a_listed_task_that_is_seen_to_be_stuck_starts_no_hold(self):
        self.ps(os.getppid(), 900001, '/bin/sh -c awake.py')
        self.ps(900002, 900001, SNAP, age='02:00:00')
        self.agent(age=2 * HOUR, wrote=2 * HOUR)
        self.assertFree(self.stop(tasks=[('s1', 'shell'), ('a1', 'subagent')]))

    def test_r1_a_renewal_has_no_gap_and_leaves_one(self):
        self.agent()
        self.assertHeld()
        first = holding(self.at)
        self.assertHeld()
        self.assertEqual(holding(self.at), first)   # young, so kept
        seen, real = [], awake.end
        with mock.patch.object(awake, 'RENEW', 0), \
                mock.patch.object(awake, 'end', lambda pid: (seen.append(holding(self.at)), real(pid))):
            awake.check()
        self.assertEqual(len(seen[0]), 2)   # the new one is up before the old one goes
        time.sleep(.1)
        self.assertEqual(len(holding(self.at)), 1)
        self.assertNotEqual(holding(self.at), first)

    def test_r1_a_failed_renewal_keeps_the_old_hold(self):
        self.agent()
        self.assertHeld()
        first = holding(self.at)
        self.put(os.path.join(self.at, 'broken'), '')
        with mock.patch.object(awake, 'RENEW', 0), mock.patch.object(awake, 'CONFIRM', .3):
            awake.check()
        time.sleep(.1)
        self.assertEqual(holding(self.at), first)

    def test_r3_the_hold_ends_when_nothing_is_live(self):
        self.agent()
        self.assertHeld()
        os.remove(os.path.join(self.state, 'spawns-A.json'))
        self.assertFree(tick=True)
        self.assertEqual(awake.line(), 'Mac may sleep: nothing is live.')

    def test_r4_a_killed_chat_lets_go(self):
        self.agent()
        self.ps(900002, 900001, SNAP)
        self.assertHeld(self.stop(tasks=[('w', 'workflow')], crons=['* * * * *']))
        self.die(900001)
        self.chat('B', 900003)
        self.assertFree()

    def test_r4_a_reused_pid_is_not_the_chat(self):
        self.agent()
        self.die(900001)
        self.ps(900001, 1, 'vim', age='00:05')
        # the file of the gone chat, from long before this process began
        self.put(os.path.join(self.cfg, 'sessions', '900001.json'),
                 {'pid': 900001, 'sessionId': 'A', 'startedAt': (self.now - 599) * 1000})
        self.assertFree()

    def test_r1_no_sessions_folder_means_open(self):
        self.agent()
        os.remove(os.path.join(self.cfg, 'sessions', '900001.json'))
        os.rmdir(os.path.join(self.cfg, 'sessions'))
        self.assertHeld()

    def test_r3_the_last_chat_that_closes_lets_go_of_its_agent(self):
        self.agent()
        self.assertHeld()
        os.remove(os.path.join(self.cfg, 'sessions', '900001.json'))   # what a clean exit does, the folder stays
        self.die(900001)
        self.assertFree(tick=True)

    def test_r5_a_shell_without_output_for_an_hour_lets_go_and_says_so(self):
        self.ps(900002, 900001, SNAP, age='02:00:00')
        self.ps(900003, 900002, 'make test', age='02:00:00')
        out = self.put(os.path.join(self.at, 'tasks', 'sh1.output'), 'x', ago=2 * HOUR)
        with mock.patch.object(awake, 'outputs', lambda pids: {900003: out}):
            self.assertFree()
            self.assertIn('no output for an hour', awake.line())
            self.put(out, 'x', ago=60)
            self.assertHeld()

    def test_r5_an_agent_without_progress_for_an_hour_lets_go_and_is_named(self):
        self.agent(age=2 * HOUR, wrote=2 * HOUR)
        self.assertFree()
        self.assertIn('"Build it"', awake.line())
        self.agent(age=2 * HOUR, wrote=60)
        self.assertHeld()

    def test_r5_a_payload_task_lives_an_hour_past_its_last_write(self):
        self.assertHeld(self.stop(tasks=[('w', 'workflow')]))
        with mock.patch.object(awake, 'clock', lambda: self.now + 2 * HOUR):
            self.assertFree()
            log = self.put(os.path.join(self.cfg, 'projects', 'p', 'A', 'subagents', 'workflows', 'x.jsonl'), '')
            os.utime(log, (self.now + 1.5 * HOUR,) * 2)
            self.assertHeld()

    def test_r5_a_low_battery_lets_go_and_says_so(self):
        self.agent()
        self.assertHeld()
        self.power(BATTERY.format(19))
        self.assertFree()
        self.assertIn('battery is at 19%', awake.line())
        self.power(MAINS.format(5))
        self.assertHeld()

    def test_r5_an_unreadable_battery_is_not_low(self):
        self.agent()
        self.power('?')
        self.assertHeld()


class Waits(Case):
    """R6: waiting on the usage reset holds on mains only."""
    def on_mains_only(self, *stop):
        self.assertFree(*stop)
        self.assertIn('usage reset', awake.line())
        self.power(MAINS.format(50))
        self.assertHeld(*stop)

    def test_r6_a_ready_job_with_no_room(self):
        self.usage(session=86)
        self.job()
        self.on_mains_only()

    def test_r6_override_makes_a_ready_job_work(self):
        self.usage(session=86)
        self.job()
        self.put(os.path.join(self.state, 'reserve-off'), '')
        self.assertHeld()

    def test_r6_a_burst_mark_is_a_reset_wait(self):
        self.job()
        self.put(os.path.join(self.state, 'burst.json'), {'until': self.now + HOUR, 'up': 40})
        self.on_mains_only()

    def test_r6_agents_under_a_usage_hold(self):
        self.agent(age=2.5 * HOUR, wrote=2.2 * HOUR)   # aged out by now, but not when the hold began
        self.pause(since=self.now - 2 * HOUR, reason='usage', until=self.now + HOUR)
        self.on_mains_only()

    def test_r6_agents_under_a_user_pause_do_not_count(self):
        self.agent()
        self.pause(since=self.now - 60, reason='user')
        self.power(MAINS.format(50))
        self.assertFree(self.stop(tasks=[('w', 'workflow')]))
        self.ps(900002, 900001, SNAP)
        self.assertHeld()   # a shell goes on under a pause

    def test_r6_a_wake_up_counts_if_due_within_six_hours(self):
        at = time.localtime(self.now + 5 * HOUR)
        self.on_mains_only(self.stop(crons=[f'{at.tm_min} {at.tm_hour} * * *']))
        at = time.localtime(self.now + 7 * HOUR)
        self.assertFree(self.stop(crons=[f'{at.tm_min} {at.tm_hour} * * *']))

    def test_r6_cron_expressions(self):
        noon = time.mktime((2026, 12, 30, 12, 0, 30, 0, 0, -1))   # a Wednesday
        for schedule, due in (('* * * * *', 1), ('*/7 * * * *', 1), ('0 18 * * *', 1), ('1 18 * * *', 0), ('0 12 * * *', 0),
                              ('0 13-15 * * 3', 1), ('0 13 * * 1,2', 0), ('0 13 30 12 *', 1), ('0 13 31 12 *', 0),
                              ('0 13 31 * 3', 1), ('0 13 * * 7', 0), ('5/10 13 * * *', 1), ('bad', 0), ('a b c d e', 0),
                              ('*/0 * * * *', 0), (None, 0)):
            self.assertEqual(awake.due(schedule, noon), bool(due), schedule)


class Lifted(Case):
    """R5 and R6: time under a usage hold is no silence, also when no look ran as the hold lifted."""
    WORK = ('agent', 'turn', 'workflow', 'headless run')

    def work(self, kind, wrote, started):
        """One piece of work, by the minutes since its last write and its start."""
        ago = wrote * 60
        if kind == 'agent':
            self.agent(age=started * 60, wrote=ago)
        elif kind == 'turn':
            self.put(os.path.join(self.cfg, 'sessions', '900001.json'), {
                'pid': 900001, 'sessionId': 'A', 'startedAt': self.now * 1000, 'status': 'busy',
                'statusUpdatedAt': (self.now - ago) * 1000})
        elif kind == 'workflow':
            self.put(os.path.join(self.state, 'awake', 'chats.json'), {
                'A': {'at': self.now - ago, 'tasks': [{'type': 'workflow'}], 'crons': [], 'folder': ''}})
        else:
            self.ps(900005, 1, 'claude -p hello', age=f'{started // 60:02}:{started % 60:02}:00')
            self.put(os.path.join(self.cfg, 'projects', '-x', 'H.jsonl'), '{}', ago=ago)
            p = mock.patch.object(awake, 'opened', lambda pids, what: {pid: '/x' for pid in pids if what == 'cwd'})
            p.start()
            self.addCleanup(p.stop)

    def live(self, kind, wrote, started, begun, ended, looked=True, released=True, spoil=None):
        """Whether that work holds now. The hold ran from `begun` to `ended` minutes ago. `looked`: a look ran while it did.
        `released`: a tool call has cleared it since. `spoil` takes the place of what that look wrote about the hold."""
        self.doCleanups()
        self.setUp()
        self.work(kind, wrote, started)
        self.pause(since=self.now - begun * 60, reason='usage', until=self.now - ended * 60)
        if looked:
            with mock.patch.object(awake, 'clock', lambda: self.now - (ended + 1) * 60):
                awake.check()
        if released:
            pause.release(self.now, self.state)
            self.assertIsNone(pause.read(self.state))
        if spoil is not None:
            self.put(os.path.join(self.state, 'awake', 'paused.json'), spoil)
        awake.check()
        time.sleep(.1)
        held = len(holding(self.at))
        self.assertEqual(awake.line().startswith('Mac kept awake'), bool(held))
        return held == 1

    def test_r6_work_that_waited_is_held_up_to_an_hour_from_the_lift(self):
        for kind in self.WORK:
            for looked, released in ((True, True), (True, False), (False, False)):
                with self.subTest(kind, looked=looked, released=released):
                    how = {'looked': looked, 'released': released}
                    # a hold of two hours; the work began 80 minutes and last wrote 5 minutes before it
                    self.assertTrue(self.live(kind, 128, 203, 123, 3, **how))
                    self.assertTrue(self.live(kind, 173, 248, 168, 48, **how))    # silent for 53 minutes
                    self.assertFalse(self.live(kind, 183, 258, 178, 58, **how))   # for 63
                    self.assertFalse(self.live(kind, 186, 260, 185, 65, **how))   # over an hour since the lift
                    self.assertFalse(self.live(kind, 188, 303, 123, 3, **how))    # silent for 65 when the hold began

    def test_r6_a_write_under_the_hold_or_after_it_gets_an_hour_at_most(self):
        for kind in self.WORK:
            with self.subTest(kind):
                self.assertTrue(self.live(kind, 100, 300, 170, 50))
                self.assertFalse(self.live(kind, 100, 300, 185, 65))
                self.assertFalse(self.live(kind, 70, 300, 300, 100))

    def test_r6_a_missing_or_broken_record_changes_nothing_else(self):
        for spoil in ('', '[1]', '{}', {'since': 0, 'until': self.now - 60}, {'since': 'x', 'until': None},
                      {'since': self.now, 'until': self.now - 9000}, '{"since": NaN, "until": NaN}',
                      {'since': self.now + HOUR, 'until': self.now + 2 * HOUR}):
            with self.subTest(spoil=spoil):
                self.assertFalse(self.live('turn', 128, 203, 123, 3, spoil=spoil))
                self.assertTrue(self.live('turn', 30, 203, 123, 3, spoil=spoil))
        self.assertTrue(self.live('turn', 128, 203, 123, 3, released=False, spoil='{'))   # the flag still tells it

    def test_r6_a_record_that_cannot_be_written_stops_no_look(self):
        self.work('turn', 30, 60)
        os.makedirs(os.path.join(self.state, 'awake', 'paused.json'))
        self.pause(since=self.now - 60, reason='usage', until=self.now + HOUR)
        self.power(MAINS.format(50))
        self.assertHeld()

    def test_r6_a_record_that_breaks_the_reading_stops_no_look(self):
        self.job()
        self.usage()
        for spoil in ('[' * 1000000,'{"since": %s, "until": 1.5}' % ('1' * 400)):
            with self.subTest(spoil[:12]):
                self.put(os.path.join(self.state, 'awake', 'paused.json'), spoil)
                self.assertHeld()
                for pid in holding(self.at):
                    os.kill(pid, signal.SIGKILL)

    def test_r6_a_flag_that_stays_after_an_early_lift_keeps_the_end_first_seen(self):
        self.work('turn', 65, 65)
        self.pause(since=self.now - HOUR, reason='usage', until=self.now + 3 * HOUR)
        awake.check()
        with mock.patch.object(pause, 'lifted', lambda state: True):   # as /override does
            awake.check()
            with mock.patch.object(awake, 'clock', lambda: self.now + 56 * 60):
                self.assertFree()

    def test_r6_a_hold_lifted_early_ends_at_the_first_look_after_it(self):
        self.work('turn', 65, 65)
        self.pause(since=self.now - HOUR, reason='usage', until=self.now + 3 * HOUR)
        awake.check()
        os.remove(os.path.join(self.state, 'hold.json'))
        self.assertHeld()
        with mock.patch.object(awake, 'clock', lambda: self.now + 50 * 60):
            self.assertHeld()
        with mock.patch.object(awake, 'clock', lambda: self.now + 56 * 60):   # its end has not moved along
            self.assertFree()

    def test_r5_a_background_shell_goes_on_under_the_hold_so_its_silence_counts(self):
        self.ps(900002, 900001, SNAP, age='03:23:00')
        out = self.put(os.path.join(self.at, 'sh1.output'), 'x', ago=128 * 60)
        self.pause(since=self.now - 123 * 60, reason='usage', until=self.now - 3 * 60)
        with mock.patch.object(awake, 'outputs', lambda pids: {900002: out}):
            self.assertFree()
            self.put(out, 'x', ago=50 * 60)
            self.assertHeld()

    def test_r6_under_the_hold_a_headless_run_silent_for_an_hour_is_a_wait(self):
        self.work('headless run', 128, 203)
        self.pause(since=self.now - 123 * 60, reason='usage', until=self.now + HOUR)
        self.assertFree()
        self.assertIn('usage reset', awake.line())
        self.power(MAINS.format(50))
        self.assertHeld()


class Turns(Case):
    """R9: a running turn is a live job."""
    def status(self, status='busy', ago=60, pid=900001, sid='A'):
        self.put(os.path.join(self.cfg, 'sessions', f'{pid}.json'), {
            'pid': pid, 'sessionId': sid, 'startedAt': self.now * 1000, 'status': status,
            'statusUpdatedAt': (self.now - ago) * 1000})

    def test_r9_a_busy_chat_holds_and_one_idle_or_waiting_does_not(self):
        self.status()
        self.assertHeld()
        self.assertIn('1 turn', awake.line())
        for status in ('idle', 'waiting'):
            self.status(status)
            self.assertFree(tick=True)

    def test_r9_the_prompt_hook_holds_before_the_status_says_busy(self):
        self.status('idle', ago=5 * HOUR)
        self.assertHeld({'hook_event_name': 'UserPromptSubmit', 'session_id': 'A', 'prompt': 'x'})
        self.assertFree()

    def test_r9_the_own_chat_still_counts_at_its_stop(self):
        self.status()
        self.ps(os.getppid(), 900001, '/bin/sh -c awake.py')
        self.assertHeld(self.stop())

    def test_r9_r5_a_turn_without_progress_for_an_hour_lets_go_and_says_so(self):
        self.status(ago=2 * HOUR)
        self.assertFree()
        self.assertIn('a turn shows no progress for an hour', awake.line())
        for log in (('p', 'A.jsonl'), ('p', 'A', 'subagents', 'agent-x.jsonl')):
            path = self.put(os.path.join(self.cfg, 'projects', *log), '{}', ago=60)
            self.assertHeld()
            os.remove(path)
            self.assertFree()

    def test_r9_under_a_user_pause_a_turn_does_not_count(self):
        self.status()
        self.pause(since=self.now - 30, reason='user')
        self.power(MAINS.format(50))
        self.assertFree()

    def test_r9_under_a_usage_hold_a_turn_is_a_wait(self):
        self.status(ago=2.2 * HOUR)   # aged out by now, but not when the hold began
        self.pause(since=self.now - 2 * HOUR, reason='usage', until=self.now + HOUR)
        self.assertFree()
        self.assertIn('usage reset', awake.line())
        self.power(MAINS.format(50))
        self.assertHeld()

    def test_r3_a_usage_probe_is_no_turn(self):
        for command in ('/x/claude -p /usage --no-session-persistence --strict-mcp-config --output-format json', 'claude -p /usage'):
            self.ps(900005, 1, command)
            self.status(pid=900005, sid='P')
            self.assertFree()
            self.assertEqual(awake.line(), 'Mac may sleep: nothing is live.')
            self.status()   # a real turn beside it still holds
            self.assertHeld()
            self.assertIn('by 1 turn.', awake.line())
            self.status('idle')
            self.die(900005)

    def test_r3_a_headless_job_is_still_held_and_let_go_after_an_hour_of_silence(self):
        for command in ('claude -p hello', 'claude -p /usage is wrong, fix it', 'claude --model x -p look at /usage'):
            self.ps(900005, 1, command)
            self.status(pid=900005, sid='H')
            self.assertHeld()
            self.assertEqual(len(awake.look()[0]), 1, command)
            self.status(pid=900005, sid='H', ago=2 * HOUR)
            self.assertFree()
            self.assertIn('no progress for an hour', awake.line())
            self.die(900005)

    def test_r9_a_headless_run_with_a_sessions_file_is_counted_once(self):
        self.ps(900005, 1, 'claude -p hello')
        self.status(pid=900005, sid='H')
        found = awake.look()[0]
        self.assertEqual(found, [('turn', False)])


class ToolEnds(Case):
    """R9: the hook that runs after every tool call. It runs as a real process, as the installer wires it."""
    status = Turns.status

    # A long sleep writes down how long it would be and then lasts until the gate file is there, at most 25 s
    GATED = '''
import os, time
gate, real = sys.argv[3], time.sleep
def sleep(seconds):
    if seconds < 1:
        return real(seconds)
    with open(gate + '.asleep', 'a') as f:
        f.write(f'{seconds}\\n')
    until = time.monotonic() + 25
    while not os.path.exists(gate) and time.monotonic() < until:
        real(.02)
time.sleep = sleep
'''

    def start(self, event='PostToolUse', least=None, flags=(), gate=None):
        """Start keep awake's own hook of this event. `least` is another LEAST. `gate` is the file that ends its long sleep."""
        own = [h for group in self.installed_hooks().get(event, []) for h in group['hooks'] if h['command'].startswith('awake')]
        runs = []
        for hook in own:
            script = os.path.join(HERE, hook['command'])
            what = [script] if least is None else ['-c', (
                'import sys; sys.path.insert(0, sys.argv[1]); import awake_tool; awake_tool.LEAST = float(sys.argv[2])\n'
                + (self.GATED if gate else '') + 'awake_tool.main()'), HERE, str(least), str(gate)]
            runs.append(subprocess.Popen([sys.executable, *flags, *what], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                         stderr=subprocess.PIPE, text=True))
        return runs

    def ended(self, runs):
        out = [run.communicate(timeout=30) for run in runs]
        self.assertEqual([run.returncode for run in runs], [0] * len(runs), out)
        return out

    def fire(self, *args, **more):
        out = self.ended(self.start(*args, **more))
        self.assertEqual(out, [('', '')] * len(out))

    def looks(self):
        """How many full looks there were at a live job: each asks for the battery once."""
        path = os.path.join(self.at, 'looks')
        if not os.path.exists(path):
            return 0
        with open(path) as f:
            return len(f.readlines())

    def test_r9_after_an_answered_prompt_the_next_tool_end_holds(self):
        for event in ('PostToolUse', 'PostToolUseFailure'):
            self.status()
            self.assertHeld({'hook_event_name': 'UserPromptSubmit', 'session_id': 'A', 'prompt': 'x'})
            self.status('waiting')   # a permission prompt or a question is open
            self.assertFree(tick=True)
            self.status()   # answered: no hook runs
            self.assertEqual(holding(self.at), [])
            self.fire(event)   # the approved tool ends, well or not
            self.assertEqual(len(holding(self.at)), 1, event)
            self.status('idle')
            self.assertFree(tick=True)
            os.utime(os.path.join(self.state, 'awake', 'looked'), (0, 0))

    def test_r9_with_a_young_hold_it_imports_nothing_heavy_and_waits_for_no_lock(self):
        self.status()
        self.assertHeld()
        first, looks = holding(self.at), self.looks()
        with holding_lock(os.path.join(self.state, 'awake', 'lock')):   # another look goes on
            run, = self.start(flags=['-X', 'importtime'])
            _, err = self.ended([run])[0]
        names = {row.split('|')[-1].strip() for row in err.splitlines()}
        self.assertIn('os', names)
        self.assertFalse(names & {'awake', 'burst', 'usage', 'json', 'subprocess', 'fcntl'}, names)
        self.assertEqual((holding(self.at), self.looks()), (first, looks))

    def test_r9_a_pid_file_without_its_process_is_no_hold(self):
        self.status()
        gone = subprocess.Popen(['true'])
        gone.wait()
        self.put(os.path.join(self.state, 'awake', str(gone.pid)), '')
        self.fire()
        self.assertEqual(len(holding(self.at)), 1)

    def test_r9_an_old_hold_is_replaced(self):
        self.status()
        self.fire()
        first = holding(self.at)
        self.assertEqual(len(first), 1)
        with mock.patch.object(awake, 'RENEW', 0), mock.patch.object(awake_tool, 'RENEW', 0), \
                mock.patch.object(awake_tool, 'LEAST', 0):
            awake_tool.main()
        time.sleep(.1)
        self.assertEqual(len(holding(self.at)), 1)
        self.assertNotEqual(holding(self.at), first)

    def test_r9_many_tools_that_end_at_once_make_one_hold_and_few_looks(self):
        self.status()
        self.ended([run for _ in range(12) for run in self.start(least=1)])
        self.assertEqual(len(holding(self.at)), 1)
        self.assertLessEqual(self.looks(), 2)

    def test_r9_r5_while_it_may_not_hold_it_looks_now_and_then_and_misses_nothing(self):
        self.status()
        self.power(BATTERY.format(10))
        self.fire(least=300)
        self.assertEqual((holding(self.at), self.looks()), ([], 1))
        gate = os.path.join(self.at, 'gate')   # so that a slow machine cannot end the wait too soon
        runs = [run for _ in range(8) for run in self.start(least=300, gate=gate)]

        def left():
            return sum(run.poll() is None for run in runs)
        until = time.monotonic() + 20
        while (left() > 1 or not os.path.exists(gate + '.asleep')) and time.monotonic() < until:
            time.sleep(.02)
        self.assertEqual(left(), 1)   # one waits for its turn to look, the others are gone
        self.assertEqual(self.looks(), 1)
        self.power(MAINS.format(10))
        self.put(gate, '')
        self.ended(runs)
        self.assertEqual((len(holding(self.at)), self.looks()), (1, 2))
        with open(gate + '.asleep') as f:
            slept, = map(float, f)   # one sleep, for what was left of the 300 seconds
        self.assertTrue(200 < slept <= 300, slept)

    def test_r9_a_clock_that_was_set_back_makes_no_long_wait(self):
        self.status()
        self.put(os.path.join(self.state, 'awake', 'looked'), '', ago=-HOUR)
        clock = mock.Mock(time=time.time)
        with mock.patch.object(awake_tool, 'time', clock):
            awake_tool.main()
        clock.sleep.assert_not_called()
        self.assertEqual(len(holding(self.at)), 1)

    def test_r9_a_hold_that_comes_during_the_wait_makes_a_look_needless(self):
        self.status()
        self.put(os.path.join(self.state, 'awake', 'looked'), '')
        clock = mock.Mock(time=time.time)
        clock.sleep.side_effect = lambda seconds: awake.check()   # another hook looks in the meantime
        with mock.patch.object(awake_tool, 'time', clock), mock.patch.object(awake_tool, 'LEAST', 300):
            awake_tool.main()
        clock.sleep.assert_called_once()
        self.assertEqual((len(holding(self.at)), self.looks()), (1, 1))

    def test_r9_a_tool_that_waits_for_another_look_still_stands_in_for_the_others(self):
        self.status()
        top, seen, real = os.path.join(self.state, 'awake'), [], awake.locked

        def locked(*args):   # called when it asks for the lock of the look, so before it has it
            with open(os.path.join(top, 'next')) as turn:
                try:
                    fcntl.flock(turn, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    seen.append('free')
                except BlockingIOError:
                    seen.append('taken')
            seen.append(os.path.exists(os.path.join(top, 'looked')))
            return real(*args)
        with mock.patch.object(awake, 'locked', locked):
            awake_tool.main()
        self.assertEqual(seen, ['taken', False])
        self.assertTrue(os.path.exists(os.path.join(top, 'looked')))

    def test_r9_a_tool_that_ends_during_a_look_gets_a_look_of_its_own(self):
        self.status()
        self.power(BATTERY.format(10))
        self.put(os.path.join(self.at, 'slow'), '')   # the look has read the battery and goes on for a second
        first = self.start(least=.5)
        until = time.monotonic() + 10
        while not self.looks() and time.monotonic() < until:
            time.sleep(.02)
        time.sleep(.2)
        self.power(MAINS.format(10))
        self.ended(self.start(least=.5) + first)
        self.assertEqual(len(holding(self.at)), 1)

    def test_r8_r9_a_failure_after_a_tool_is_silent(self):
        self.status()
        os.remove(os.path.join(self.at, 'ps'))
        self.fire()
        os.rename(os.path.join(self.state, 'awake'), os.path.join(self.state, 'gone'))
        self.put(os.path.join(self.state, 'awake'), 'a file')
        self.fire()

    def test_r7_r9_off_a_mac_it_does_nothing(self):
        with mock.patch.object(sys, 'platform', 'linux'):
            awake_tool.main()
        self.assertFalse(os.path.exists(os.path.join(self.state, 'awake')))

    def test_r9_both_ends_of_a_tool_run_it_async_beside_the_others(self):
        groups = self.installed_hooks()
        for event in ('PostToolUse', 'PostToolUseFailure'):
            self.assertIn({'matcher': '*', 'hooks': [{'type': 'command', 'command': 'awake_tool.py', 'timeout': 15, 'async': True}]},
                          groups.get(event, []), event)


class Jobs(Case):
    """The queue's jobs."""
    def test_r2_a_running_job_holds_while_its_tick_is_at_work(self):
        self.job(status='running', started=self.now - 60, after='/nowhere')
        self.assertFree()   # its tick was killed, and it waits on a file
        with open(os.path.join(self.q, '.lock'), 'w') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.assertHeld()

    def test_r2_a_ready_job_holds(self):
        self.job()
        self.assertHeld()
        self.assertIn('1 queued job', awake.line())

    def test_r2_a_running_command_gets_no_second_hold(self):
        child = subprocess.Popen(['sleep', '60'])
        self.addCleanup(lambda: (child.kill(), child.wait()))
        self.job(command=['x'], pid=child.pid)
        self.ps(child.pid, 1, 'sh -c x')
        self.ps(900011, child.pid, 'claude -p inside')
        self.assertFree()
        self.assertEqual(awake.line(), 'Mac kept awake by 1 queued command.')
        self.agent()
        self.power(BATTERY.format(10))
        self.assertFree()
        self.assertRegex(awake.line(), '^Mac kept awake by 1 queued command. No other hold: the battery is at 10%')
        self.power(BATTERY.format(80))
        os.remove(os.path.join(self.state, 'spawns-A.json'))
        self.put(os.path.join(self.q, 'j', 'exit'), '0')
        self.assertHeld()   # its decision is ready to run

    def test_r3_jobs_that_cannot_start_do_not_hold(self):
        for more in ({'after': '/nowhere'}, {'problem': 'logged out'}, {'status': 'done'}, {'status': 'blocked'}):
            self.job(**more)
            self.assertFree()
        self.job()
        self.usage(week=97)
        self.assertFree()

    def test_r5_a_ready_job_that_no_tick_starts_is_stuck_and_named(self):
        self.usage()
        self.job('slow', ago=2 * HOUR)
        self.assertFree()
        self.assertIn('job slow', awake.line())
        self.assertHeld(tick=True)


class Safe(Case):
    """R4, R7 and R8: kills, other machines and failures."""
    def test_r4_a_hold_is_recorded_with_its_time_cap_and_outlives_the_script(self):
        self.agent()
        self.assertHeld()
        pid, = holding(self.at)   # holding() wants `-i -t 600` at the end of the command
        self.assertIn(str(pid), os.listdir(os.path.join(self.state, 'awake')))
        self.assertEqual(os.getsid(pid), pid)

    def test_r4_another_process_is_never_ended(self):
        other = subprocess.Popen(['sleep', '60'])
        twin = subprocess.Popen([os.path.join(self.at, 'caffeinate'), '-i', '-t', '600'])
        self.addCleanup(lambda: [(p.kill(), p.wait()) for p in (other, twin)])
        time.sleep(.2)
        self.put(os.path.join(self.state, 'awake', str(other.pid)), '', ago=600)
        self.put(os.path.join(self.state, 'awake', str(twin.pid)), '', ago=600)   # a pid used again
        awake.check()
        time.sleep(.1)
        self.assertEqual((other.poll(), twin.poll()), (None, None))
        self.assertFalse({str(twin.pid), str(other.pid)} & set(os.listdir(os.path.join(self.state, 'awake'))))

    def test_r4_checks_at_the_same_moment_leave_one_hold(self):
        self.agent()
        runs = [subprocess.Popen([sys.executable, os.path.join(HERE, 'awake.py'), '--check']) for _ in range(5)]
        self.assertEqual([r.wait() for r in runs], [0] * 5)
        self.assertEqual(len(holding(self.at)), 1)

    def test_r4_extra_holds_are_ended(self):
        self.agent()
        self.assertHeld()
        for _ in range(2):
            awake.start(awake.binary())
        self.assertEqual(len(holding(self.at)), 3)
        awake.check()
        time.sleep(.1)
        self.assertEqual(len(holding(self.at)), 1)

    def test_r4_kills_in_the_handover_never_stack_holds(self):
        self.agent()
        self.assertHeld()
        real = awake.start

        def killed(caffeinate):
            real(caffeinate)
            raise KeyboardInterrupt   # the script dies with the new hold up and the old one not yet ended
        for _ in range(3):
            with mock.patch.object(awake, 'RENEW', 0), mock.patch.object(awake, 'start', killed), \
                    self.assertRaises(KeyboardInterrupt):
                awake.check()
            time.sleep(.1)
            self.assertEqual(len(holding(self.at)), 2)
        self.assertHeld()   # the next look trims the leftover

    def test_r7_nothing_happens_without_a_mac_or_caffeinate(self):
        self.agent()
        with mock.patch.object(sys, 'platform', 'linux'):
            awake.check(self.stop())
            self.assertEqual((awake.binary(), awake.line()), (None, ''))
        with mock.patch.dict(os.environ):
            del os.environ['CLAUDE_AWAKE_BIN']
            awake.check(self.stop())   # the test variables are set: never the real one
            self.assertIsNone(awake.binary())
            for name in ('CLAUDE_GUARD_STATE', 'CLAUDE_GUARD_QUEUE', 'CLAUDE_GUARD_PS'):
                os.environ.pop(name, None)
            with mock.patch.object(awake.shutil, 'which', lambda name: None):
                awake.check(self.stop())
                self.assertIsNone(awake.binary())
        self.assertFalse(os.path.exists(os.path.join(self.state, 'awake')))
        self.assertHeld()   # and with one it does hold

    def hook(self, text):
        done = subprocess.run([sys.executable, os.path.join(HERE, 'awake.py')], input=text, capture_output=True, text=True)
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, '', ''), text)

    def test_r8_the_hook_holds_and_says_nothing(self):
        self.hook(json.dumps(self.stop(tasks=[('w', 'workflow')])))
        self.assertEqual(len(holding(self.at)), 1)

    def test_r8_a_failure_is_silent(self):
        self.put(os.path.join(self.q, 'odd', 'job.json'), '{')
        for text in ('', '[]', 'x', '{"session_id": 5, "background_tasks": 3, "session_crons": [4]}'):
            self.hook(text)
        self.put(os.path.join(self.state, 'awake', 'chats.json'), '[1]')
        self.hook(json.dumps(self.stop(tasks=[('w', 'workflow')])))
        self.assertEqual(len(holding(self.at)), 1)   # odd files stop nothing
        os.remove(os.path.join(self.at, 'ps'))
        self.hook(json.dumps(self.stop()))
        os.rename(os.path.join(self.state, 'awake'), os.path.join(self.state, 'gone'))
        self.put(os.path.join(self.state, 'awake'), 'a file')
        self.hook(json.dumps(self.stop()))

    def test_r8_an_odd_pid_in_a_file_does_not_stop_the_check(self):
        self.agent()
        for odd in ([1], {'a': 1}):
            self.put(os.path.join(self.cfg, 'sessions', 'odd.json'), {'pid': odd, 'sessionId': 'O', 'startedAt': 1})
            self.assertHeld()
            self.put(os.path.join(self.cfg, 'sessions', 'odd.json'), {'pid': 900001, 'sessionId': odd, 'startedAt': self.now * 1000})
            self.assertHeld()
            os.remove(os.path.join(self.cfg, 'sessions', 'odd.json'))
            self.put(os.path.join(self.state, 'awake', 'chats.json'), {'O': {'pid': odd, 'start': 1, 'at': self.now}})
            self.assertHeld()

    def test_r8_one_bad_chat_record_hides_nothing_else(self):
        self.chat('B', 900003)
        good = {'at': self.now, 'tasks': [{'type': 'workflow'}], 'crons': [], 'folder': ''}
        for bad in ({'tasks': 5}, {'tasks': [1]}, {'tasks': [{}]}, {'crons': 5}, {'folder': 5, 'tasks': good['tasks']}):
            self.put(os.path.join(self.state, 'awake', 'chats.json'), {'A': {'at': self.now, **bad}, 'B': good})
            self.assertHeld()
            self.assertIn('workflow', awake.line(), bad)

    def test_r8_one_part_that_fails_leaves_the_others(self):
        self.agent()
        with mock.patch.object(awake, 'queued', side_effect=ValueError):
            self.assertHeld()

    def test_r8_the_hook_is_async_in_its_own_group(self):
        groups = self.installed_hooks()
        for event in ('Stop', 'StopFailure', 'SubagentStart'):
            self.assertIn({'hooks': [{'type': 'command', 'command': 'awake.py', 'timeout': 15, 'async': True}]}, groups.get(event, []), event)


    def test_r9_a_prompt_runs_the_hook_async_beside_the_others(self):
        groups = self.installed_hooks()['UserPromptSubmit']
        self.assertIn({'hooks': [{'type': 'command', 'command': 'awake.py', 'timeout': 15, 'async': True}]}, groups)

    def test_r1_the_interrupt_event_runs_the_hook(self):
        groups = self.installed_hooks()
        # no async: Claude Code ignores it on this event
        self.assertIn({'hooks': [{'type': 'command', 'command': 'awake.py', 'timeout': 15}]}, groups.get('Interrupt', []))

class Screen(Case):
    def view(self):
        return agentview.screen(state=self.state, projects=os.path.join(self.cfg, 'projects'))

    def test_r5_agentview_has_the_line_after_the_usage_line(self):
        self.agent()
        out = self.view().splitlines()
        self.assertTrue(out[0].startswith('5h '), out)
        self.assertTrue(out[1].startswith('Mac should stay awake for 1 agent'), out)
        self.assertEqual(holding(self.at), [])   # it starts nothing and writes nothing
        self.assertFalse(os.path.exists(os.path.join(self.state, 'awake')))
        self.assertHeld()
        self.assertTrue(self.view().splitlines()[1].startswith('Mac kept awake by 1 agent'))

    def test_r7_agentview_has_no_line_without_caffeinate_or_on_a_failure(self):
        self.assertIn('\nMac ', self.view())
        for broken in (mock.patch.object(awake, 'binary', lambda: None), mock.patch.object(awake, 'line', side_effect=ValueError)):
            with broken:
                self.assertNotIn('\nMac ', self.view())


class QueueHolds(QueueCase):
    """The real cq with stand-ins for claude and caffeinate."""
    def setUp(self):
        super().setUp()
        self.at, env = fakes(self)
        self.env.update(env, CLAUDE_CONFIG_DIR=tempfile.mkdtemp(dir=TMP))

    def until(self, reached):
        """Wait for it, at most 20 s: a busy machine is slow."""
        end = time.monotonic() + 20
        while not reached() and time.monotonic() < end:
            time.sleep(.05)

    def test_r2_a_claude_job_is_held_for_its_run_and_let_go_after(self):
        self.cq('add', 'j', '--then', 'x', '--cwd', TMP)
        run = threading.Thread(target=self.cq, args=('tick',), kwargs={'FAKE_SLEEP': '3'})
        run.start()
        self.until(lambda: self.status('j') == 'running')
        time.sleep(.5)
        seen = self.status('j'), len(holding(self.at))
        run.join()
        time.sleep(.1)
        self.assertEqual((seen, self.status('j'), holding(self.at)), (('running', 1), 'done', []))

    def test_r2_a_command_job_is_held_again_once_its_command_ends(self):
        self.cq('run', 'j', '--then', 'x', '--cwd', TMP, '--', 'sh', '-c', 'sleep 2; exit 3')
        time.sleep(1)
        self.assertEqual(holding(self.at), [])
        self.until(lambda: holding(self.at))
        self.assertEqual(len(holding(self.at)), 1)
        with open(os.path.join(self.q, 'j', 'exit')) as f:
            self.assertEqual(f.read().strip(), '3')

    def test_r2_a_very_short_command_is_held_too(self):
        self.cq('run', 'j', '--then', 'x', '--cwd', TMP, '--', 'true')
        self.until(lambda: holding(self.at))
        self.assertEqual(len(holding(self.at)), 1)

    def test_r5_a_silent_run_that_times_out_is_no_limit_hit(self):
        words = 'The usage limit stopped that chat, resets 3pm. Carry on.'   # as in the job of a stopped chat
        self.cq('add', 'j', '--then', words, '--cwd', TMP)
        quick = ('import runpy, subprocess, sys; real = subprocess.run; sys.argv = sys.argv[1:]\n'   # an hour passes in a second
                 'subprocess.run = lambda *a, **k: real(*a, **{**k, "timeout": 1 if k.get("timeout") == 3600 else k.get("timeout")})\n'
                 'runpy.run_path(sys.argv[0], run_name="__main__")')
        ticks = 0
        while self.status('j') == 'waiting' and ticks < 8:
            ticks += 1
            subprocess.run([sys.executable, '-c', quick, os.path.join(HERE, 'cq'), 'tick'], env=dict(self.env, FAKE_SLEEP='20'),
                           capture_output=True, timeout=30, check=True)
        self.assertEqual((self.status('j'), ticks, len(self.calls())), ('failed', 2, 2))
        self.assertEqual(holding(self.at), [])
        with open(os.path.join(self.q, 'j', 'result.txt')) as f:
            said = f.read()
        self.assertIn('timed out after 1 seconds', said)
        self.assertNotIn('Carry on', said)

    def test_r1_a_tick_with_the_schedulers_path_keeps_a_hold(self):
        out = os.path.join(self.at, 'out')
        with open(out, 'w') as f:
            child = subprocess.Popen(['sleep', '60'], stdout=f)
        self.addCleanup(lambda: (child.kill(), child.wait()))
        with open(os.path.join(self.at, 'ps'), 'w') as f:   # two hours old, and its output was written just now
            f.write(f'900001 1 03:00:00 S claude\n900002 900001 02:00:00 S {SNAP}\n{child.pid} 900002 02:00:00 S make test\n')
        self.cq('tick', PATH='/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin')   # as in the plist of install.py
        self.assertEqual(len(holding(self.at)), 1)

    def test_r8_a_failing_check_never_breaks_the_tick(self):
        self.cq('add', 'j', '--then', 'x', '--cwd', TMP)
        with open(os.path.join(self.env['CLAUDE_GUARD_STATE'], 'awake'), 'w'):
            pass   # its folder cannot be made
        self.assertIn('keep awake', self.cq('tick'))
        self.assertEqual(self.status('j'), 'done')


if __name__ == '__main__':
    unittest.main()
