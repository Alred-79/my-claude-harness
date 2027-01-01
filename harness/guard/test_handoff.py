"""The handoff hook."""
import contextlib, io, json, os, subprocess, sys, tempfile, time, unittest, unittest.mock
from testkit import HERE, TMP, data, own_state, ROOT, usage, guard, agentview, handoff


class HandoffHook(unittest.TestCase):
    """docs/specs/handoff-hook.md: a subagent near 85% of its window is told once to end with a HANDOFF block."""

    def setUp(self):
        self.state = own_state(self)
        self.agents = tempfile.mkdtemp(dir=TMP)
        p = unittest.mock.patch.object(handoff, 'AGENTS', self.agents)
        p.start()
        self.addCleanup(p.stop)
        self.agent_file('worker-sonnet', 'autoCompactWindow: 150000\n')
        self.proj = tempfile.mkdtemp(dir=TMP)
        self.chat = os.path.join(self.proj, 'S1.jsonl')
        open(self.chat, 'w').close()

    def agent_file(self, name, fields):
        with open(os.path.join(self.agents, f'{name}.md'), 'w') as f:
            f.write(f'---\nname: {name}\ndescription: x\nmodel: sonnet\n{fields}---\n\nBody.\nautoCompactWindow: 5\n')

    def own(self, aid='a1', sid='S1'):
        return os.path.join(self.proj, sid, 'subagents', f'agent-{aid}.jsonl')

    @staticmethod
    def turn(fresh=0, read=0, made=0, out=0, mid='m'):
        return json.dumps({'type': 'assistant', 'message': {'id': mid, 'role': 'assistant', 'model': 'claude-sonnet-5-5',
                           'content': [{'type': 'tool_use', 'id': 't' + mid, 'name': 'Read', 'input': {}}],
                           'usage': {'input_tokens': fresh, 'cache_read_input_tokens': read,
                                     'cache_creation_input_tokens': made, 'output_tokens': out}}}) + '\n'

    @staticmethod
    def result(mid='m', size=10):
        return json.dumps({'type': 'user', 'message': {'role': 'user', 'content': [
            {'type': 'tool_result', 'tool_use_id': 't' + mid, 'content': 'x' * size}]}}) + '\n'

    def write(self, *lines, aid='a1'):
        path = self.own(aid)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as f:
            f.writelines(lines)
        return path

    def hook(self, aid='a1', kind='worker-sonnet', transcript=None, **extra):
        h = dict(hook_event_name='PostToolUse', tool_name='Read', session_id='S1', transcript_path=transcript or self.chat,
                 agent_id=aid, agent_type=kind, **extra)
        return {k: v for k, v in h.items() if v is not None}

    def test_r1_told_at_85_percent_of_the_agent_file_window(self):
        self.write(self.turn(1000, 95000, 3000, 449, 'a'), self.result('a'))
        self.assertEqual(handoff.note(self.hook()), '')   # 99,449, just under 85% of 117,000 (150,000 less 33,000)
        self.write(self.turn(1000, 95000, 3000, 450, 'a'), self.result('a'))
        note = handoff.note(self.hook())
        self.assertIn('99,450 of 117,000 tokens', note)
        for word in ('HANDOFF', 'goal', 'done', 'remaining', 'key file paths', 'decisions made', 'next step', '85%'):
            self.assertIn(word, note)

    def test_r1_counts_the_latest_message_not_the_sum(self):
        self.write(self.turn(120000, mid='a'), self.result('a'), self.turn(40000, mid='b'), self.turn(40000, mid='b'),
                   self.result('b'))
        self.assertEqual(handoff.note(self.hook()), '')
        self.write(self.turn(40000, mid='a'), self.result('a'), self.turn(1, 100000, mid='b'), self.result('b'))
        self.assertIn('HANDOFF', handoff.note(self.hook()))

    def test_r1_finds_the_own_transcript_whichever_path_the_hook_names(self):
        path = self.write(self.turn(100000))
        self.assertIn('HANDOFF', handoff.note(self.hook(transcript=path)))
        self.write(self.turn(100000), aid='a2')
        self.assertIn('HANDOFF', handoff.note(self.hook('a2')))

    def test_r1_window_at_or_below_the_offset_fails_open(self):
        self.agent_file('tiny', 'autoCompactWindow: 33000\n')
        self.agent_file('small', 'autoCompactWindow: 20000\n')
        self.write(self.turn(500000))
        self.assertEqual(handoff.note(self.hook(kind='tiny')), '')
        self.assertEqual(handoff.note(self.hook(kind='small')), '')
        self.assertEqual(os.listdir(self.state), [])

    def test_r2_once_per_agent(self):
        self.write(self.turn(100000))
        self.assertIn('HANDOFF', handoff.note(self.hook()))
        self.write(self.turn(105000))
        self.assertEqual(handoff.note(self.hook()), '')
        self.write(self.turn(100000), aid='a2')
        self.assertIn('HANDOFF', handoff.note(self.hook('a2')))   # another agent still hears it

    def test_r2_below_the_mark_leaves_no_marker(self):
        self.write(self.turn(10000))
        self.assertEqual(handoff.note(self.hook()), '')
        self.write(self.turn(100000))
        self.assertIn('HANDOFF', handoff.note(self.hook()))

    def test_r3_main_chat_untouched(self):
        with open(self.chat, 'w') as f:
            f.write(self.turn(500000))
        self.write(self.turn(500000))
        self.assertEqual(handoff.note(self.hook(aid=None, kind=None)), '')
        self.assertEqual(handoff.note(self.hook(aid='', kind='worker-sonnet')), '')
        self.assertEqual(os.listdir(self.state), [])

    def test_r4_fails_open(self):
        self.write(self.turn(500000))
        self.agent_file('no-window', 'effort: high\n')
        self.agent_file('bad-window', 'autoCompactWindow: lots\n')
        for kind in (None, '', 'nobody', 'no-window', 'bad-window', '../worker-sonnet', 'plugin:worker-sonnet', 7):
            self.assertEqual(handoff.note(self.hook(kind=kind)), '', kind)
        self.assertEqual(handoff.note(self.hook('missing')), '')              # no transcript
        self.write('not json\n{"type": "assistant"\n', aid='junk')
        self.assertEqual(handoff.note(self.hook('junk')), '')
        self.assertEqual(handoff.note({'agent_id': 'a1', 'agent_type': 'worker-sonnet'}), '')   # no session, no path
        with unittest.mock.patch.object(usage, 'STATE', os.path.join(self.state, 'gone', 'x')):
            self.assertEqual(handoff.note(self.hook()), '')                  # marker cannot be made
        self.assertIn('HANDOFF', handoff.note(self.hook()))                   # and nothing was used up

    def test_r4_guard_still_answers_when_the_check_breaks(self):
        self.write(self.turn(100000))
        with unittest.mock.patch.object(handoff, 'note', side_effect=RuntimeError('boom')), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertIsNone(guard.handoff_note(None, self.hook()))

    def turns(self, n, start=0):
        """n small assistant replies, each followed by its tool result."""
        return ''.join(self.turn(10, mid=f'm{i}') + self.result(f'm{i}') for i in range(start, start + n))

    def test_r7_told_at_85_percent_of_max_turns_and_not_below(self):
        self.agent_file('capped', 'maxTurns: 40\n')
        self.write(self.turns(33))
        self.assertEqual(handoff.note(self.hook(kind='capped')), '')
        self.write(self.turns(34))
        note = handoff.note(self.hook(kind='capped'))
        self.assertIn('34 of your 40 turns', note)
        for word in ('Save your work', 'HANDOFF', 'goal', 'done', 'remaining', 'key file paths', 'decisions made', 'next step'):
            self.assertIn(word, note)
        self.write(self.turns(36))
        self.assertEqual(handoff.note(self.hook(kind='capped')), '')   # once

    def test_r7_one_reply_with_several_tool_calls_is_one_turn(self):
        self.agent_file('capped', 'maxTurns: 4\n')
        self.write(*[self.turn(10, mid='a') + self.result('a')] * 9, self.turns(2))
        self.assertEqual(handoff.note(self.hook(kind='capped')), '')   # 3 turns

    def test_r7_counts_as_the_transcript_grows(self):
        self.agent_file('capped', 'maxTurns: 10\n')
        path = self.write(self.turns(5))
        self.assertEqual(handoff.note(self.hook(kind='capped')), '')
        half = self.turn(10, mid='m8')
        with open(path, 'a') as f:
            f.write(self.turn(10, mid='m4') + self.turns(3, 5) + half[:30])   # more of m4, then a line still being written
        self.assertEqual(handoff.note(self.hook(kind='capped')), '')   # 8 turns
        with open(path, 'a') as f:
            f.write(half[30:])
        self.assertIn('9 of your 10 turns', handoff.note(self.hook(kind='capped')))

    def test_r7_count_is_per_agent(self):
        self.agent_file('capped', 'maxTurns: 10\n')
        self.write(self.turns(8))
        self.write(self.turns(2), aid='a2')
        self.assertEqual(handoff.note(self.hook(kind='capped')), '')
        self.assertEqual(handoff.note(self.hook('a2', kind='capped')), '')   # not 10 together
        self.write(self.turns(9))
        self.assertIn('9 of your 10', handoff.note(self.hook(kind='capped')))
        self.assertEqual(handoff.note(self.hook('a2', kind='capped')), '')

    def test_r7_no_max_turns_no_warning(self):
        self.write(self.turns(500))
        self.assertEqual(handoff.note(self.hook()), '')   # a window, no maxTurns
        self.assertEqual(os.listdir(self.state), [])

    def test_r2_r7_context_and_turns_share_the_one_note(self):
        self.agent_file('both', 'maxTurns: 10\nautoCompactWindow: 150000\n')
        self.write(self.turn(100000))
        self.assertIn('tokens', handoff.note(self.hook(kind='both')))
        self.write(self.turns(10))
        self.assertEqual(handoff.note(self.hook(kind='both')), '')

    @staticmethod
    def message(origin='coordinator'):
        """A message that wakes a stopped agent, which starts a new run."""
        return json.dumps({'type': 'user', 'isMeta': True, 'promptId': 'p2', 'origin': {'kind': origin},
                           'message': {'role': 'user', 'content': 'The coordinator sent a message.'}}) + '\n'

    def test_r7_a_resumed_agent_counts_the_new_run_only(self):
        self.agent_file('capped', 'maxTurns: 40\n')
        self.write(self.turns(30))
        self.assertEqual(handoff.note(self.hook(kind='capped')), '')
        self.write(self.turns(30), self.message(), self.turns(4, 30))
        self.assertEqual(handoff.note(self.hook(kind='capped')), '')   # 4 turns into the new run, not 34
        self.write(self.turns(30), self.message(), self.turns(33, 30))
        self.assertEqual(handoff.note(self.hook(kind='capped')), '')
        self.write(self.turns(30), self.message(), self.turns(34, 30))
        self.assertIn('34 of your 40 turns', handoff.note(self.hook(kind='capped')))

    def test_r2_r7_a_resumed_agent_can_be_told_again(self):
        self.agent_file('capped', 'maxTurns: 10\n')
        for origin in ('coordinator', 'task-notification', 'peer'):
            first = self.turns(9) + self.message(origin)
            self.write(self.turns(9), aid=origin)
            self.assertIn('9 of your 10', handoff.note(self.hook(origin, kind='capped')), origin)
            self.write(first, self.turns(1, 9), aid=origin)
            self.assertEqual(handoff.note(self.hook(origin, kind='capped')), '', origin)
            self.write(first, self.turns(9, 9), aid=origin)
            self.assertIn('9 of your 10', handoff.note(self.hook(origin, kind='capped')), origin)
            self.assertEqual(handoff.note(self.hook(origin, kind='capped')), '', origin)   # once in that run

    def test_r7_a_message_inside_a_run_does_not_restart_the_count(self):
        self.agent_file('capped', 'maxTurns: 10\n')
        inner = [{'type': 'user', 'isMeta': True, 'message': {'role': 'user', 'content': 'Your response was cut off.'}},
                 {'type': 'user', 'isCompactSummary': True, 'message': {'role': 'user', 'content': 'This session is'}},
                 {'type': 'attachment', 'attachment': {'type': 'queued_command', 'origin': {'kind': 'coordinator'}}}]
        self.write(self.turns(5), *[json.dumps(e) + '\n' for e in inner], self.turns(4, 5))
        self.assertIn('9 of your 10', handoff.note(self.hook(kind='capped')))

    def test_r4_a_broken_count_does_not_silence_the_context_note(self):
        self.agent_file('both', 'maxTurns: 10\nautoCompactWindow: 150000\n')
        self.write(self.turn(100000))
        with unittest.mock.patch.object(handoff, 'turns_so_far', side_effect=RecursionError):
            self.assertIn('tokens', handoff.note(self.hook(kind='both')))

    def test_r4_a_broken_context_read_does_not_silence_the_turn_note(self):
        self.agent_file('both', 'maxTurns: 10\nautoCompactWindow: 150000\n')
        self.write(self.turns(9))
        with unittest.mock.patch.object(handoff, 'last_context', side_effect=RecursionError):
            self.assertIn('9 of your 10', handoff.note(self.hook(kind='both')))

    def test_r5_reads_only_the_tail(self):
        path = self.write(self.turn(90000, mid='a'), *[self.result('a', 1000)] * (handoff.CAP // 1000 + 50))
        self.assertIsNone(handoff.last_context(path))                        # the usage line lies past the cap
        self.assertEqual(handoff.note(self.hook()), '')
        with open(path, 'a') as f:
            f.write(self.turn(70000, 20000, mid='b') + self.result('b', 300000))
        self.assertEqual(handoff.last_context(path), 90000)
        reads = []
        real = open
        def counting(*a, **k):
            f = real(*a, **k)
            return Counted(f, reads)
        class Counted:
            def __init__(self, f, log):
                self.f, self.log = f, log
            def read(self, n=-1):
                self.log.append(n)
                return self.f.read(n)
            def __getattr__(self, name):
                return getattr(self.f, name)
            def __enter__(self):
                return self
            def __exit__(self, *a):
                self.f.close()
        with unittest.mock.patch('builtins.open', counting):
            self.assertEqual(handoff.last_context(path), 90000)
        self.assertTrue(reads and all(0 < n <= handoff.CHUNK for n in reads), reads)
        self.assertLessEqual(sum(reads), handoff.CAP)

    def test_r5_skips_a_reply_without_usage(self):
        empty = self.turn(mid='z')   # a synthetic reply with zero usage
        self.write(self.turn(90000, mid='a'), self.result('a'), empty)
        self.assertEqual(handoff.last_context(self.own()), 90000)

    def test_r6_agentview_uses_the_same_reader(self):
        path = self.write(self.turn(5, 7, 11, 13, 'a'), self.result('a'), self.turn(1, 2, 3, 4, 'b'), self.result('b'))
        info = agentview.parse(path)
        self.assertEqual(info['context'], handoff.last_context(path))
        self.assertEqual(info['context'], 10)
        self.assertEqual(info['tokens'], 5 + 11 + 13 + 1 + 3 + 4)   # spent tokens stay as before, cache reads not counted
        self.assertIs(agentview.handoff, handoff)

    def run_guard(self, hook, **env):
        with open(os.path.join(self.state, 'usage.json'), 'w') as f:   # fresh, so guard.py starts no usage probe
            json.dump(dict(data(10), at=time.time()), f)
        env = dict({k: v for k, v in os.environ.items() if not k.startswith('CLAUDE')}, CLAUDE_GUARD_STATE=self.state,
                   CLAUDE_GUARD_PS=os.devnull, CLAUDE_GUARD_AGENTS=self.agents, CLAUDE_CONFIG_DIR=tempfile.mkdtemp(dir=TMP), **env)
        done = subprocess.run([sys.executable, os.path.join(HERE, 'guard.py')], input=json.dumps(hook), env=env,
                              capture_output=True, text=True, timeout=30)
        self.assertEqual(done.stderr, '')
        return json.loads(done.stdout)['hookSpecificOutput']['additionalContext'] if done.stdout.strip() else ''

    def test_guard_post_tool_use_says_it_once(self):
        self.write(self.turn(100000))
        self.assertIn('HANDOFF', self.run_guard(self.hook()))
        self.assertEqual(self.run_guard(self.hook()), '')
        self.write(self.turn(100000), aid='a2')
        self.assertIn('HANDOFF', self.run_guard(self.hook('a2'), CLAUDE_UNATTENDED='1'))   # a queued run's workers too
        self.write(self.turn(100000), aid='a3')
        self.assertEqual(self.run_guard(dict(self.hook('a3'), hook_event_name='PreToolUse')), '')

    def test_installed_guard_reads_the_installed_agents(self):
        cfg = tempfile.mkdtemp(dir=TMP)
        bin_dir = tempfile.mkdtemp(dir=TMP)
        with open(os.path.join(bin_dir, 'claude'), 'w') as f:
            f.write(f'#!{sys.executable}\n')
        os.chmod(os.path.join(bin_dir, 'claude'), 0o755)
        env = dict(os.environ, HOME=tempfile.mkdtemp(dir=TMP), PATH=bin_dir + os.pathsep + os.environ['PATH'])
        done = subprocess.run([sys.executable, os.path.join(ROOT, 'harness', 'install.py'), '--config-dir', cfg, '--skip-plugins'],
                              env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr)
        guard_dir = os.path.join(cfg, 'harness', 'guard')
        self.assertTrue(os.path.exists(os.path.join(guard_dir, 'handoff.py')))
        self.assertEqual(handoff.window('worker-sonnet', os.path.join(cfg, 'agents')), 150000)
        self.write(self.turn(130000))
        with open(os.path.join(self.state, 'usage.json'), 'w') as f:
            json.dump(dict(data(10), at=time.time()), f)
        env = dict({k: v for k, v in os.environ.items() if not k.startswith('CLAUDE')}, CLAUDE_GUARD_STATE=self.state,
                   CLAUDE_GUARD_PS=os.devnull)
        done = subprocess.run([sys.executable, os.path.join(guard_dir, 'guard.py')], input=json.dumps(self.hook()), env=env,
                              capture_output=True, text=True, timeout=30)
        self.assertIn('HANDOFF', done.stdout, done.stderr)
