"""The router: which model a spawn gets."""
import json, os, re, sys, tempfile, time, unittest, unittest.mock
from testkit import TMP, data, pre, own_state, run_hooks, ROOT, usage, route


class OddPaths(unittest.TestCase):
    # A path the hooks cannot check is refused, never a crash that lets the call through (real scripts, JSON on stdin).
    # a NUL byte, lone surrogates (Python turns U+DC80 to U+DCFF into raw bytes), a user name with a NUL byte
    ODD = ('\x00', '\ud800', '\udc80', '\udcff', '~\x00/x')

    def setUp(self):
        box = tempfile.mkdtemp(dir=TMP)
        self.cfg = os.path.join(box, 'cfg')
        project = os.path.join(self.cfg, 'projects', 'p')
        self.mem, self.plans = os.path.join(project, 'memory'), os.path.join(self.cfg, 'plans')
        self.transcript = os.path.join(project, 's.jsonl')
        for folder in (self.mem, self.plans):
            os.makedirs(folder)
        self.env = dict(os.environ, CLAUDE_CONFIG_DIR=self.cfg, CLAUDE_GUARD_STATE=tempfile.mkdtemp(dir=box))
        for name in ('CLAUDE_MAIN_TOOLS', 'CLAUDE_UNATTENDED', 'CLAUDE_GUARD_PROBE'):
            self.env.pop(name, None)
        with open(os.path.join(self.env['CLAUDE_GUARD_STATE'], 'usage.json'), 'w') as f:   # fresh: guard.py starts no probe
            json.dump(dict(data(10), at=time.time()), f)

    def said(self, tool, args, script='route.py', **extra):
        hook = pre(tool, 'odd', tool_input=args, transcript_path=self.transcript, cwd=self.cfg, **extra)
        out = run_hooks(self.env, [(script, hook)])[0]
        return json.loads(out)['hookSpecificOutput'] if out else {}

    def refused(self, tool, args, **extra):
        return self.said(tool, args, **extra).get('permissionDecision') == 'deny'

    def odd_paths(self):
        yield from self.ODD
        for folder in (self.mem, self.plans):
            yield os.path.join(folder, 'a\x00.md')
            yield os.path.join(folder, 'a\ud800.md')

    def test_a_path_that_cannot_be_checked_is_refused(self):
        for path in self.odd_paths():
            for tool in ('Read', 'Write', 'Edit'):
                with self.subTest(tool=tool, path=path):
                    said = self.said(tool, {'file_path': path})
                    self.assertEqual(said.get('permissionDecision'), 'deny')
                    self.assertEqual(said['permissionDecisionReason'], f'This path could not be checked, so {tool} is refused.')

    def test_an_odd_path_does_not_skip_the_pause_check_for_a_worker(self):
        flag = os.path.join(self.env['CLAUDE_GUARD_STATE'], 'hold.json')
        self.assertTrue(self.refused('Write', {'first_path': '\x00', 'file_path': flag}, agent_id='w'))

    def test_a_memory_file_that_cannot_be_checked_is_refused(self):
        loop = os.path.join(self.mem, 'loop.md')
        os.symlink('loop.md', loop)
        for path in (os.path.join(self.mem, 'a' * 300 + '.md'), loop):
            for tool in ('Read', 'Write'):
                with self.subTest(tool=tool, path=path[-20:]):
                    self.assertTrue(self.refused(tool, {'file_path': path}))

    def test_a_hard_link_in_the_memory_folder_is_refused(self):
        outside, linked = os.path.join(self.cfg, 'settings.json'), os.path.join(self.mem, 'linked.md')
        with open(outside, 'w') as f:
            f.write('{}')
        os.link(outside, linked)
        for tool in ('Read', 'Write'):
            with self.subTest(tool):
                self.assertTrue(self.refused(tool, {'file_path': linked}))

    def test_the_usage_guard_refuses_a_write_it_cannot_check(self):
        for path in self.ODD:
            with self.subTest(path):
                said = self.said('Write', {'file_path': path}, script='guard.py')
                self.assertEqual(said.get('permissionDecision'), 'deny')
                self.assertEqual(said['permissionDecisionReason'], 'This path could not be checked, so Write is refused.')

    def test_normal_paths_still_pass(self):
        there = os.path.join(self.mem, 'there.md')
        with open(there, 'w') as f:
            f.write('x')
        for path in (there, os.path.join(self.mem, 'not yet.md'), os.path.join(self.mem, 'r\u00e9sum\u00e9 \u2713.md'),
                     os.path.join(self.mem, 'smile \U0001F600.md'), os.path.join(self.plans, 'a plan.md')):
            for tool in ('Read', 'Write', 'Edit'):
                with self.subTest(tool=tool, path=path):
                    self.assertFalse(self.refused(tool, {'file_path': path}))
                    self.assertEqual(self.said(tool, {'file_path': path}, script='guard.py'), {})
        for path in ('notes.md', 'sub dir/\u00fc.txt', '~nosuchuser/x', '/' + 'a' * 5000):
            with self.subTest(worker=path[:20]):
                self.assertFalse(self.refused('Read', {'file_path': path}, agent_id='w'))
                self.assertFalse(self.refused('Grep', {'pattern': 'x', 'path': path}, agent_id='w'))


class Route(unittest.TestCase):
    def setUp(self):
        own_state(self)

    def test_quick_lifts_the_limit_for_one_prompt(self):
        opus = self.transcript('claude-opus-5-5')
        def prompt(text):
            route.decide({'hook_event_name': 'UserPromptSubmit', 'session_id': 'quick', 'prompt': text, 'prompt_id': 'p1'})
        def refused(tool, **args):
            return bool(route.decide(pre(tool, 'quick', tool_input=args, transcript_path=opus, prompt_id='p1')))
        self.assertTrue(refused('Bash'))
        prompt('/quick what is in README.md?')
        self.assertEqual([refused(t) for t in ('Bash', 'Read', 'Edit', 'WebSearch')], [False] * 4)
        self.assertTrue(refused('Agent', subagent_type='worker-haiku', prompt='x', description='Look', model='haiku'))
        self.assertFalse(refused('Agent', subagent_type='worker-haiku', prompt='y', description='Save: x', model='haiku'))
        prompt('<task-notification>a worker is back</task-notification>')
        self.assertFalse(refused('Bash'))
        prompt('/quickly, please')
        self.assertTrue(refused('Bash'))

    # /quick holds for one message: R1 to R5 of the switches
    REPORT = '<task-notification>a worker is back</task-notification>'

    def typed(self, text, pid='p1'):
        """What the hook answers to a message, or to a notification, that starts or joins the reply `pid`."""
        return route.decide({'hook_event_name': 'UserPromptSubmit', 'session_id': 'q', 'prompt': text, 'prompt_id': pid}) or {}

    def held(self, pid='p1', tool='Bash'):
        """Whether the main chat's limits refuse a call of the reply `pid` (None: a call without a prompt_id)."""
        hook = pre(tool, 'q', tool_input={}, transcript_path=self.transcript('claude-opus-5-5'))
        return bool(route.decide(dict(hook, prompt_id=pid) if pid else hook))

    def session_start(self, source, pid):
        route.decide({'hook_event_name': 'SessionStart', 'source': source, 'session_id': 'q', 'prompt_id': pid})

    def test_r1_quick_lifts_every_call_of_its_own_reply(self):
        for n, text in enumerate(('/quick what is X?', 'what is X? /quick', 'also quick question, what is X?')):
            with self.subTest(text):
                pid = f'p{n}'
                self.typed(text, pid)
                self.assertEqual([self.held(pid, t) for t in ('Bash', 'Read', 'Edit', 'WebSearch', 'Monitor')], [False] * 5)
                self.assertTrue(self.held(pid, 'Agent'))
                self.session_start('compact', pid)   # an automatic compaction
                self.assertFalse(self.held(pid))
                self.typed(self.REPORT, pid)   # a notification inside the reply
                self.assertFalse(self.held(pid))

    def test_r2_nothing_after_the_reply_inherits_quick(self):
        def stop():
            route.decide({'hook_event_name': 'Stop', 'session_id': 'q', 'prompt_id': 'p1'})
        for name, events, pid in (   # what comes after the reply p1, and the id its calls carry
                ('a notification after Stop', (stop, lambda: self.typed(self.REPORT, 'p2')), 'p2'),
                ('a notification after Esc', (lambda: self.typed(self.REPORT, 'p2'),), 'p2'),   # Esc fires no hook
                ('a notification after resume', (lambda: self.session_start('resume', 'p2'),
                                                 lambda: self.typed(self.REPORT, 'p2')), 'p2'),
                ('a manual compaction', (lambda: self.session_start('compact', 'p2'),), 'p2'),
                ('a queued plain message', (lambda: self.typed('and fix Y', 'p1'),), 'p1'),   # it joins the running reply
                ('a new message', (lambda: self.typed('fix Y', 'p2'),), 'p2')):
            with self.subTest(name):
                self.typed('/quick what is X?')
                self.assertFalse(self.held())
                for event in events:
                    event()
                self.assertEqual([self.held(pid, t) for t in ('Bash', 'Read', 'Edit', 'WebSearch')], [True] * 4)

    def test_r3_quick_alone_is_answered_and_lifts_nothing(self):
        for text in ('/quick', '  /quick\n', '/quick.', '/quick !', '/QUICK'):
            with self.subTest(text):
                out = self.typed(text)
                self.assertEqual(out.get('decision'), 'block')
                self.assertIn('same message', out['reason'])
                self.assertNotIn('\n', out['reason'])
                self.assertTrue(self.held())
        self.typed('/quick what is X?')
        self.typed('/quick')   # typed while that reply runs
        self.assertTrue(self.held())

    def test_r4_no_prompt_id_keeps_the_limits(self):
        for pid in (None, ''):
            with self.subTest(pid):
                said = self.typed('what is X? /quick', pid).get('hookSpecificOutput', {}).get('additionalContext', '')
                self.assertNotIn('tool limit is off', said)
                self.assertEqual([self.held(None), self.held()], [True] * 2)
        self.typed('what is X? /quick')
        self.assertEqual([self.held(None), self.held()], [True, False])
        open(route.quick_mark({'session_id': 'q'}), 'w').close()   # a mark left by the version before this one
        self.assertEqual([self.held(None), self.held()], [True] * 2)

    def test_r5_quick_text_speaks_of_this_message(self):
        texts = {'the note': route.QUICK_NOTE, 'the bare answer': self.typed('/quick').get('reason', '')}
        self.typed('/quick what is X?')
        call = pre('Agent', 'q', tool_input={'subagent_type': 'worker-haiku', 'model': 'haiku', 'prompt': 'x'}, prompt_id='p1')
        texts['the refusal'] = route.decide(call)['hookSpecificOutput']['permissionDecisionReason']
        path = os.path.join(ROOT, 'skills', 'quick', 'SKILL.md')
        if os.path.exists(path):
            with open(path) as f:
                texts['the skill'] = f.read()
        if os.path.exists(os.path.join(ROOT, 'harness', 'skills_doc.py')):   # only the repo has it, never an installed copy
            sys.path.insert(0, os.path.join(ROOT, 'harness'))
            import skills_doc
            texts['the skill list'] = skills_doc.MAIN_CHAT['quick']
        never = r'(?i)quick mode|quick is (?:on|off)|turn(?:s|ed)? (?:on|off)|\bprompt\b|until'
        for name, text in texts.items():
            with self.subTest(name):
                self.assertRegex(text, r'(?i)\b(?:this|same|that) message\b')
                self.assertNotRegex(text, never)
        # In a doc only the lines that name /quick count, and all of a section headed with it
        for doc in ('README.md', 'docs/HARNESS.md', 'docs/ACCURACY.md', 'docs/STATE.md', 'docs/notes/harness-rules.md',
                    'docs/specs/save-and-specs.md'):
            path = os.path.join(ROOT, doc)
            if not os.path.exists(path):
                continue
            with open(path, encoding='utf-8') as f:
                lines, inside, about = f.read().split('\n'), False, []
            for line in lines:
                if line.startswith('#'):
                    inside = '/quick' in line
                if inside or re.search(r'(?i)/quick\b|quick mode|quick question', line):
                    about.append(line)
            with self.subTest(doc):
                for line in about:
                    self.assertNotRegex(line, never)
                if doc in ('README.md', 'docs/HARNESS.md'):
                    self.assertRegex('\n'.join(about), r'(?i)\b(?:this|same|that) message\b')

    def test_r1_r2_the_real_path_of_a_typed_quick(self):
        """route.py as Claude Code runs it, one process for each event with its JSON on stdin."""
        state = tempfile.mkdtemp(dir=TMP)
        env = {k: v for k, v in os.environ.items() if not k.startswith('CLAUDE')}
        env.update(CLAUDE_GUARD_STATE=state, CLAUDE_GUARD_PS=os.devnull, CLAUDE_CONFIG_DIR=tempfile.mkdtemp(dir=TMP))
        def hook(event, **fields):
            return run_hooks(env, [('route.py', dict(fields, hook_event_name=event, session_id='real', cwd=state))])[0]
        def bash(**ids):
            return hook('PreToolUse', tool_name='Bash', tool_input={'command': 'ls'}, **ids)
        hook('UserPromptSubmit', prompt='/quick what is in README.md?', prompt_id='p1')
        self.assertEqual(bash(prompt_id='p1'), '')
        self.assertIn('"deny"', bash(prompt_id='p2'))
        self.assertIn('"deny"', bash())
        self.assertIn('"block"', hook('UserPromptSubmit', prompt='/quick', prompt_id='p3'))
        self.assertIn('"deny"', bash(prompt_id='p3'))

    def quick_is_on(self, text):
        sid = 'trig-' + str(abs(hash(text)))
        route.decide({'hook_event_name': 'UserPromptSubmit', 'session_id': sid, 'prompt': text})
        return os.path.exists(route.quick_mark({'session_id': sid}))

    def test_quick_question_anywhere_in_a_prompt_turns_quick_on_in_any_case(self):
        for text in ('also quick question, where is the config?', 'Quick question: what does this do?',
                     'QUICK QUESTION', 'where is X? quick question', 'a quick   question about X'):
            self.assertTrue(self.quick_is_on(text), text)

    def test_slash_quick_counts_as_the_first_or_last_word(self):
        for text in ('/quick what is X?', '/quick, what is X?', '/quick\nwhat is X?',
                     'what is in README.md? /quick', 'fix this /quick.', 'fix this /quick!\n\n', 'fix this\n/quick  '):
            self.assertTrue(self.quick_is_on(text), text)

    def test_slash_quick_mentioned_mid_sentence_leaves_quick_off(self):
        for text in ('why did /quick turn on?', 'please /quick fix this', 'line one\n/quick line two', 'ok /quick, thanks',
                     'the "/quick" switch is broken', '/quick.md is the file'):
            self.assertFalse(self.quick_is_on(text), text)
            self.assertNotIn('subagents are off', self.quick_added(text), text)

    def test_a_first_word_slash_quick_with_punctuation_adds_the_instructions(self):
        self.assertIn('subagents are off', self.quick_added('/quick, what is X?'))   # no skill loads for "/quick,"

    def test_quick_stays_off_for_lookalikes(self):
        for text in ('/quickly, please', 'see skills/quick/SKILL.md', 'open /quick/SKILL.md', 'a /quickfix',
                     'quick questions about X', 'quick-question', 'a quick look', 'a question'):
            self.assertFalse(self.quick_is_on(text), text)

    def test_quick_question_inside_a_system_message_does_not_turn_quick_on(self):
        for text in ('<task-notification>Agent "x" finished: quick question /quick</task-notification>',
                     '<agent-message>quick question</agent-message>',
                     '<cross-session-message>quick question</cross-session-message>',
                     'Another Claude session sent a message: quick question'):
            self.assertFalse(self.quick_is_on(text), text)

    def test_a_read_only_run_stays_read_only_when_its_text_says_quick(self):
        def refused(tool, sid, **args):
            with unittest.mock.patch.dict(os.environ, CLAUDE_UNATTENDED='read-only'):
                out = route.decide(pre(tool, sid, tool_input=args, transcript_path=self.transcript('claude-opus-5-5')))
            return (out or {}).get('hookSpecificOutput', {}).get('permissionDecision') == 'deny'
        for text in ('summarise logs. quick question later', '/quick summarise logs', 'summarise logs /quick', 'Quick Question'):
            sid = 'ro-quick-' + str(abs(hash(text)))
            with unittest.mock.patch.dict(os.environ, CLAUDE_UNATTENDED='read-only'):
                route.decide({'hook_event_name': 'UserPromptSubmit', 'session_id': sid, 'prompt': text})
            for tool, args in (('WebFetch', {}), ('WebSearch', {}), ('Write', {}), ('Bash', {'command': 'rm -rf x'})):
                self.assertTrue(refused(tool, sid, **args), (text, tool))

    def test_no_quick_marker_is_set_in_a_queue_run(self):
        for env in ('1', 'read-only'):
            for text in ('quick question', '/quick go', 'go /quick'):
                sid = 'unat-' + env + str(abs(hash(text)))
                with unittest.mock.patch.dict(os.environ, CLAUDE_UNATTENDED=env):
                    route.decide({'hook_event_name': 'UserPromptSubmit', 'session_id': sid, 'prompt': text})
                self.assertFalse(os.path.exists(route.quick_mark({'session_id': sid})), (env, text))

    def test_a_marker_left_by_a_chat_does_not_open_a_read_only_run_that_resumes_it(self):
        route.decide({'hook_event_name': 'UserPromptSubmit', 'session_id': 'resumed', 'prompt': 'quick question'})
        with unittest.mock.patch.dict(os.environ, CLAUDE_UNATTENDED='read-only'):
            out = route.decide(pre('Write', 'resumed', tool_input={}, transcript_path=self.transcript('claude-opus-5-5')))
        self.assertEqual(out['hookSpecificOutput']['permissionDecision'], 'deny')

    def quick_added(self, text):
        sid = 'ctx-' + str(abs(hash(text)))
        out = route.decide({'hook_event_name': 'UserPromptSubmit', 'session_id': sid, 'prompt': text, 'prompt_id': 'p1'})
        return ((out or {}).get('hookSpecificOutput') or {}).get('additionalContext', '')

    def test_the_phrase_and_a_mid_message_slash_quick_add_the_quick_skills_instructions(self):
        for text in ('also quick question, where is X?', 'what is in README.md? /quick'):
            said = self.quick_added(text)
            self.assertIn('subagents are off', said, text)
            self.assertIn('Skip scouting, planning', said, text)
        path = os.path.join(ROOT, 'skills', 'quick', 'SKILL.md')
        if os.path.exists(path):   # an installed copy has no repo beside it
            with open(path) as f:
                skill = f.read()
            for line in route.QUICK_NOTE.split('\n')[1:]:   # after its first line, the note is the skill's own text
                self.assertIn(line, skill)

    def test_a_leading_slash_quick_adds_nothing_because_the_skill_loads(self):
        for text in ('/quick what is X?', '  /quick\nwhat is X?', '/quick quick question'):
            self.assertNotIn('subagents are off', self.quick_added(text), text)

    def test_other_prompts_and_reports_add_no_quick_instructions(self):
        for text in ('what is X?', '/quickly please', '<task-notification>quick question</task-notification>'):
            self.assertNotIn('subagents are off', self.quick_added(text), text)

    def test_a_read_only_queue_run_gets_only_the_searcher(self):
        def refused(tool, env='read-only', agent=None, **args):
            with unittest.mock.patch.dict(os.environ, CLAUDE_UNATTENDED=env):
                hook = pre(tool, 'ro-' + env, tool_input=args, transcript_path=self.transcript('claude-opus-5-5'))
                out = route.decide(dict(hook, agent_id=agent) if agent else hook)
            return (out or {}).get('hookSpecificOutput', {}).get('permissionDecision') == 'deny'
        self.assertFalse(refused('Agent', subagent_type='web-researcher', prompt='a', model='sonnet'))
        for kind in ('worker-haiku', 'orchestrator', 'general-purpose'):
            self.assertTrue(refused('Agent', subagent_type=kind, prompt=kind, model='sonnet'), kind)
        self.assertTrue(refused('Agent', prompt='no type given'))
        for tool in ('Write', 'Edit', 'Bash'):
            self.assertTrue(refused(tool) and refused(tool, agent='searcher'), tool)
        for web in ('WebSearch', 'WebFetch'):  # files for the run, the web for the searcher
            self.assertEqual((refused(web), refused(web, agent='searcher')), (True, False), web)
        for read in ('Read', 'Grep', 'Glob'):
            self.assertEqual((refused(read), refused(read, agent='searcher')), (False, True), read)
        self.assertFalse(refused('Write', env='1', agent='x'))

    def transcript(self, model):
        p = os.path.join(TMP, model + '.jsonl')
        open(p, 'w').write('{"message":{"model":"%s"}}\n' % model)
        return p

    OPUS_OK = 'Opus: decision: which queue design to use | if wrong: a week of rework'  # for spawns meant to pass

    def agent(self, sid, **args):
        """What the router says to an Agent call: None when it passes as sent, else the reason it is refused. It may never
        change the call: auto mode gives no verdict on a call that a hook changed after its review."""
        out = route.decide(pre('Agent', sid, tool_input=dict({'prompt': 'find the invoice'}, **args)))
        if out is None:
            return None
        self.assertEqual(sorted(out['hookSpecificOutput']),
                         ['hookEventName', 'permissionDecision', 'permissionDecisionReason'], args)
        self.assertEqual(out['hookSpecificOutput']['permissionDecision'], 'deny', args)
        return out['hookSpecificOutput']['permissionDecisionReason']

    def test_general_purpose_is_sent_back_for_a_worker(self):
        for i, args in enumerate(({}, {'subagent_type': 'general-purpose', 'model': 'opus'},
                                  {'subagent_type': 'general-purpose', 'description': 'Find apps: the invoice'})):
            reason = self.agent(f'gp{i}', **args)
            self.assertIn('`worker-sonnet`', reason)
            self.assertIn('Apps:', reason)
        self.assertIsNone(self.agent('gp9', subagent_type='worker-opus', model='opus', prompt=self.OPUS_OK))

    def test_the_trailofbits_helper_spawn_each_reviewer_is_told_to_make_starts(self):
        for i, name in enumerate(('review-worker', 'security-worker')):
            with open(os.path.join(ROOT, 'agents', name + '.md')) as f:
                line = next(l for l in f if 'semgrep-scanner' in l and 'spawn' in l)
            found = re.search(r'spawn `([^`]+)` with `model: "([^"]+)"`', line)
            self.assertTrue(found, line)
            kind, model = found.groups()
            args = {'subagent_type': kind, 'model': model, 'description': 'Semgrep scan',
                    'prompt': 'Follow semgrep-scanner.md on src/.'}
            out = route.decide(pre('Agent', f'tob{i}', agent_id=f'r{i}', agent_type=name, tool_input=args))
            self.assertIsNone(out, (name, out))

    def test_connected_app_jobs_start_as_sent_on_sonnet(self):
        gp = {'subagent_type': 'general-purpose', 'description': 'Apps: find the invoice'}
        self.assertIsNone(self.agent('apps0', model='sonnet', **gp))
        self.assertIsNone(self.agent('apps1', model='sonnet', description='apps: find the invoice'))
        for i, model in enumerate(({}, {'model': 'opus'}, {'model': 'haiku'})):
            self.assertIn('`model: "sonnet"`', self.agent(f'apps2{i}', **gp, **model))
        self.assertIsNone(self.agent('apps3', description='Apps: find it', subagent_type='worker-haiku', model='haiku'))
        reason = route.decide(pre('mcp__mail__search', 'apps5'))['hookSpecificOutput']['permissionDecisionReason']
        self.assertIn('Apps:', reason)
        self.assertIn('`model: "sonnet"`', reason)

    def test_vercel_work_goes_to_vercel_worker_and_other_connectors_stay_on_apps(self):
        self.assertIsNone(self.agent('vc0', subagent_type='vercel-worker', model='sonnet', description='Why did the deploy fail'))
        self.assertIsNone(self.agent('vc1', subagent_type='vercel-worker', model='sonnet'))
        reason = self.agent('vc2', subagent_type='general-purpose', description='Check the Vercel deploy')
        self.assertIn('`vercel-worker`', reason)
        self.assertIn('Apps:', reason)  # another connector still goes to general-purpose
        own_state(self)  # each allowed call counts towards the agents main chats may start
        self.assertIsNone(self.agent('vc3', subagent_type='general-purpose', model='sonnet', description='Apps: find the invoice'))
        self.assertIsNone(self.agent('vc3b', subagent_type='general-purpose', model='sonnet', description='Apps: check the Vercel deploy'))  # fallback while vercel-worker is not signed in
        for i, tool in enumerate(('mcp__claude_ai_Vercel__list_projects', 'mcp__vercel__get_runtime_logs')):
            reason = route.decide(pre(tool, f'vc4{i}'))['hookSpecificOutput']['permissionDecisionReason']
            self.assertIn('`vercel-worker`', reason, tool)
            self.assertNotIn('general-purpose', reason, tool)
        reason = route.decide(pre('mcp__claude_ai_Gmail__search_threads', 'vc5'))['hookSpecificOutput']['permissionDecisionReason']
        self.assertIn('general-purpose', reason)
        self.assertNotIn('vercel-worker', reason)
        with unittest.mock.patch.dict(os.environ, CLAUDE_UNATTENDED='1'):  # queued runs keep every tool
            self.assertIsNone(route.decide(pre('mcp__vercel__get_runtime_logs', 'vc6')))
        self.assertIsNone(route.decide(pre('mcp__vercel__get_runtime_logs', 'vc7', agent_id='w1')))  # a worker keeps its tools

    def test_web_agents_stay_on_sonnet(self):
        for i, kind in enumerate(('web-researcher', 'research-worker')):
            self.assertIn('with `model: "sonnet"`', self.agent(f'web{i}', subagent_type=kind, model='opus'))
            self.assertIn('with `model: "sonnet"`', self.agent(f'web{i}', subagent_type=kind))  # rule 3 and the model rule agree
            self.assertIsNone(self.agent(f'web{i}b', subagent_type=kind, model='sonnet'))
        self.assertIsNone(self.agent('web9', subagent_type='frontend-worker', model='opus', prompt=self.OPUS_OK))
        for i, kind in enumerate(('Web-Researcher', ' research-worker ')):  # any case or spacing
            self.assertIn('with `model: "sonnet"`', self.agent(f'webc{i}', subagent_type=kind, model='opus'))

    def test_browser_worker_is_refused_on_a_bigger_model(self):
        for i, model in enumerate(('opus', 'claude-opus-5-5', 'fable')):
            for kind in ('browser-worker', ' Browser-Worker '):
                self.assertIn('with `model: "sonnet"`', self.agent(f'bw{i}', subagent_type=kind, model=model) or '', model)
        for model in ('sonnet', 'haiku'):
            self.assertIsNone(self.agent(f'bw-{model}', subagent_type='browser-worker', model=model), model)

    def test_b3_refusal_gives_the_call(self):
        gp = 'general-purpose'
        cases = (('no label', {'description': 'find the "Mai" invoice für Zoë', 'model': 'sonnet'}, 'Apps: find the "Mai" invoice für Zoë'),
                 ('Opus', {'description': 'Apps: find it', 'model': 'opus'}, 'Apps: find it'),
                 ('no model', {'description': 'Apps: find it'}, 'Apps: find it'),
                 ('both wrong', {'description': 'find it', 'model': 'opus'}, 'Apps: find it'),
                 ('has the label', {'description': 'aPPs: find it', 'model': 'haiku'}, 'aPPs: find it'),
                 ('no description', {'model': 'sonnet'}, 'Apps: <what the job does>'),
                 ('blank description', {'description': '  '}, 'Apps: <what the job does>'))
        for i, (name, args, description) in enumerate(cases):
            reason = self.agent(f'b3-{i}', subagent_type=gp, **args) or ''
            call = re.search(r'`subagent_type: "general-purpose"`, `model: "sonnet"`, `description: (".*")`', reason)
            self.assertTrue(call, (name, reason))
            self.assertEqual(json.loads(call.group(1)), description, name)
            self.assertIn('ü' if 'ü' in description else '', call.group(1))   # readable, not escaped
            self.assertIsNone(self.agent(f'b3-{i}', subagent_type=gp, model='sonnet', description=json.loads(call.group(1))), name)
            if not args.get('description', '').lower().startswith('apps:'):
                self.assertLess(reason.index('`worker-sonnet`'), call.start(), name)   # work that needs no app comes first

    def test_b4_chrome_goes_to_general_purpose(self):
        def reason(tool):
            return route.decide(pre(tool, 'b4'))['hookSpecificOutput']['permissionDecisionReason']
        chrome = reason('mcp__claude-in-chrome__navigate')
        for part in ('`general-purpose`', 'Apps:', '`model: "sonnet"`'):
            self.assertIn(part, chrome)
        self.assertNotIn('browser-worker', chrome)
        self.assertNotIn('picked by the task', chrome)
        self.assertIn('`browser-worker`', reason('mcp__plugin_playwright_playwright__browser_navigate'))

    def harness_agents(self):
        """Every agent the harness ships: agents/ plus the one kept in a skill folder."""
        names = {f[:-3] for f in os.listdir(os.path.join(ROOT, 'agents')) if f.endswith('.md')}
        return sorted(names | {'hypothesis-investigator'})

    PICK = '`haiku` for a decided edit or lookup, `sonnet` by default, `opus` only with an `Opus:` reason line in the prompt'
    OMIT = object()

    def test_a_harness_agent_starts_only_with_a_model_picked_for_the_task(self):
        for kind in self.harness_agents():
            own_state(self)  # each allowed call counts towards burst.py's 36 across all chats
            web = kind in ('web-researcher', 'research-worker')
            for i, model in enumerate((self.OMIT, '', '  ', None, 5, ['opus'], {'model': 'opus'})):
                args = {} if model is self.OMIT else {'model': model}
                reason = self.agent(f'm-{kind}-{i}', subagent_type=kind, **args)
                self.assertIsNotNone(reason, (kind, model))
                self.assertIn('with `model: "sonnet"`' if web else self.PICK, reason, (kind, model))
            for model in ('sonnet', 'haiku') + (() if web or kind == 'browser-worker' else ('opus',)):
                why = {'prompt': self.OPUS_OK} if model == 'opus' else {}
                self.assertIsNone(self.agent(f'm-{kind}-{model}', subagent_type=kind, model=model, **why), (kind, model))
        for i, kind in enumerate(('Worker-Sonnet', ' review-worker ', 'ORCHESTRATOR', 'explore')):  # any case or spacing
            self.assertIn(self.PICK, self.agent(f'mc{i}', subagent_type=kind), kind)
        task = route.decide(pre('Task', 'mtask', tool_input={'subagent_type': 'worker-haiku', 'prompt': 'p'}))
        self.assertIn(self.PICK, task['hookSpecificOutput']['permissionDecisionReason'])

    def test_built_in_agents_the_harness_does_not_ship_need_no_model(self):
        for kind in ('claude-code-guide', 'statusline-setup', 'Plan'):
            self.assertIsNone(self.agent(f'bi-{kind}', subagent_type=kind), kind)
        out = route.decide(pre('Agent', 'bi-wf', agent_id='w1', agent_type='worker-sonnet',
                               tool_input={'subagent_type': 'web-fetch', 'prompt': 'read the page'}))
        self.assertIsNone(out)  # a worker keeps web-fetch, and it needs no model
        self.assertIn('Apps:', self.agent('bi-gp', subagent_type='general-purpose'))  # rule 1 still answers first

    def test_route_knows_every_harness_agent(self):
        self.assertEqual(sorted(getattr(route, 'HARNESS_AGENTS', ())), sorted(a.lower() for a in self.harness_agents()))

    def test_the_route_docstring_numbers_the_model_rule(self):
        self.assertRegex(route.__doc__, r'\n12\. Every Agent or Task call that starts a harness agent passes `model`')

    def test_general_purpose_is_sent_back_in_any_case(self):
        for i, kind in enumerate(('General-Purpose', ' general-purpose ', ' ')):
            self.assertIn('`worker-sonnet`', self.agent(f'gpc{i}', subagent_type=kind), kind)

    def test_web_search_only_blocked_for_big_main_models(self):
        opus, sonnet = self.transcript('claude-opus-5-5'), self.transcript('claude-sonnet-5-5')
        with unittest.mock.patch.dict(os.environ, CLAUDE_MAIN_TOOLS='all'):  # with the main tool limit lifted
            self.assertIn('web-researcher', json.dumps(route.decide(pre('WebSearch', 's', transcript_path=opus))))
            self.assertIsNone(route.decide(pre('WebSearch', 's', transcript_path=sonnet)))
        self.assertIsNone(route.decide(pre('WebFetch', 's', transcript_path=opus, agent_id='1')))

    def test_the_web_stays_with_the_search_agents(self):
        opus = self.transcript('claude-opus-5-5')
        for tool in ('WebSearch', 'WebFetch'):  # on any model, the main chat is sent to the searcher while its tool limit is on (under /quick or CLAUDE_MAIN_TOOLS=all a main chat may search, by design)
            for path in (opus, self.transcript('claude-sonnet-5-5')):
                out = route.decide(pre(tool, 'web-main', tool_input={}, transcript_path=path))['hookSpecificOutput']
                self.assertEqual(out['permissionDecision'], 'deny', tool)
                self.assertIn('`web-researcher`', out['permissionDecisionReason'], tool)
        for agent in ('orchestrator', 'research-worker', 'web-researcher', 'review-worker'):
            with open(os.path.join(ROOT, 'agents', agent + '.md')) as f:
                tools = [t.strip() for t in re.split(r'\s*,\s*', re.search(r'^tools: (.*)$', f.read(), re.M).group(1).strip())]
            web = {'WebSearch', 'WebFetch'}
            self.assertEqual(web & set(tools), set() if agent == 'orchestrator' else web, agent)
            if agent == 'orchestrator':
                self.assertEqual([t for t in tools if t.startswith('mcp__')], [], agent)  # no hand-added browser or web MCP tool
        sys.path.insert(0, os.path.join(ROOT, 'harness'))
        import menus
        self.assertNotIn('orchestrator', menus.AGENT_MCP)  # the install adds it no browser or docs tools either

    def frontmatter(self, path):
        with open(path) as f:
            m = re.match(r'---\n(.*?)\n---\n', f.read(), re.S)
        return m and m.group(1)

    def test_every_agent_file_pins_a_model_and_none_inherits(self):
        files = [os.path.join(ROOT, 'agents', f) for f in sorted(os.listdir(os.path.join(ROOT, 'agents'))) if f.endswith('.md')]
        for path in files:
            head = self.frontmatter(path)
            models = re.findall(r'^model:[ \t]*(\S*)[ \t]*$', head or '', re.M)
            self.assertEqual(len(models), 1, path)
            self.assertIn(models[0], ('haiku', 'sonnet', 'opus'), path)
            self.assertNotIn('inherit', head, path)
        pins = {os.path.basename(p)[:-3]: re.search(r'^model: (\S+)', self.frontmatter(p), re.M).group(1) for p in files}
        self.assertEqual((pins['orchestrator'], pins['review-worker']), ('sonnet', 'sonnet'))
        # hypothesis-investigator is a brief the skill pastes, not an installed agent, so the skill names its model
        investigator = os.path.join(ROOT, 'skills', 'fix-issue', 'agents', 'hypothesis-investigator.md')
        self.assertIsNone(self.frontmatter(investigator))
        with open(os.path.join(ROOT, 'skills', 'fix-issue', 'SKILL.md')) as f:
            step = next(line for line in f if 'agents/hypothesis-investigator.md' in line and 'Dispatch' in line)
        self.assertIn('`model: sonnet`', step)

    def test_main_chat_only_commissions(self):
        def refused(tool, **args):
            out = route.decide(pre(tool, 'mt', tool_input=args))
            return out and out['hookSpecificOutput'].get('permissionDecision') == 'deny' and \
                out['hookSpecificOutput']['permissionDecisionReason']
        for tool, worker in (('Bash', 'worker-haiku'), ('Read', 'Explore'), ('Edit', 'engineering-worker'),
                             ('Write', 'writing-worker'), ('WebSearch', 'web-researcher'),
                             ('mcp__claude-in-chrome__navigate', 'general-purpose'), ('Grep', 'Explore')):
            self.assertIn(worker, refused(tool) or '', tool)
        self.assertIn('Every task except a save and a single read-only lookup goes to one `orchestrator`', refused('Bash'))
        for tool in ('SendMessage', 'TaskStop', 'ToolSearch', 'AskUserQuestion', 'Skill', 'ExitPlanMode', 'EnterPlanMode'):
            self.assertFalse(refused(tool), tool)
        self.assertFalse(refused('Agent', subagent_type='worker-haiku', prompt='main may delegate', model='haiku'))
        self.skill_paths(refused)
        self.assertIsNone(route.decide(pre('Read', 'mt', agent_id='w1')))  # workers keep every tool
        for env in ({'CLAUDE_MAIN_TOOLS': 'all'}, {'CLAUDE_UNATTENDED': '1'}):  # escape hatch, queue runs
            with unittest.mock.patch.dict(os.environ, env):
                self.assertFalse(refused('Bash'), env)

    def skill_paths(self, refused):
        cfg = os.path.join(TMP, 'cfg')
        outside = os.path.join(TMP, 'outside')
        skill = os.path.join(cfg, 'skills', 'save')
        for d in (os.path.join(skill, 'scripts'), os.path.join(skill, 'references'), os.path.join(cfg, 'plans'),
                  os.path.join(TMP, 'project', 'skills'), os.path.join(TMP, 'project', 'plans'), outside):
            os.makedirs(d, exist_ok=True)
        script, ref = os.path.join(skill, 'scripts', 'run.py'), os.path.join(skill, 'references', 'p.md')
        for f in (script, ref, os.path.join(TMP, 'project', 'skills', 'a.md'), os.path.join(outside, 'secret')):
            open(f, 'w').write('x')
        link = os.path.join(skill, 'references', 'escape')
        if not os.path.lexists(link):
            os.symlink(outside, link)
        env = {'CLAUDE_CONFIG_DIR': cfg}
        env.pop('CLAUDE_SKILL_DIR', None)
        with unittest.mock.patch.dict(os.environ, env):
            os.environ.pop('CLAUDE_SKILL_DIR', None)
            self.assertFalse(refused('Read', file_path=ref))
            self.assertTrue(refused('Read', file_path=cfg + '/skills/../../etc/passwd'))
            self.assertTrue(refused('Read', file_path=skill + '/../../../etc/passwd'))
            self.assertTrue(refused('Read', file_path=os.path.join(TMP, 'project', 'skills', 'a.md')))
            self.assertTrue(refused('Read', file_path=cfg + '/skills-evil/x'))
            self.assertTrue(refused('Read', file_path=os.path.join(link, 'secret')))  # symlink out of the root
            plan = os.path.join(cfg, 'plans', 'p.md')
            self.assertFalse(refused('Write', file_path=plan))  # plan mode writes its plan file
            self.assertTrue(refused('Write', file_path=os.path.join(TMP, 'project', 'plans', 'p.md')))
            self.assertTrue(refused('Write', file_path=cfg + '/plans/../skills/x.md'))
            self.assertTrue(refused('Bash', command=f'python3 {script}'))  # a skill's script is a worker's job
        with unittest.mock.patch.dict(os.environ, {'CLAUDE_CONFIG_DIR': cfg, 'CLAUDE_SKILL_DIR': skill}):
            self.assertFalse(refused('Read', file_path=ref))

    def test_main_chat_keeps_its_own_memory(self):
        cfg = tempfile.mkdtemp(dir=TMP)
        project = os.path.join(cfg, 'projects', '-tmp-x')
        memory, outside = os.path.join(project, 'memory'), tempfile.mkdtemp(dir=TMP)
        os.makedirs(os.path.join(memory, 'sub.md'))
        note, transcript = os.path.join(memory, 'MEMORY.md'), os.path.join(project, 's.jsonl')
        for f in (note, transcript, os.path.join(project, 'notes.md'), os.path.join(outside, 'o.md')):
            open(f, 'w').close()
        os.symlink(os.path.join(outside, 'o.md'), os.path.join(memory, 'out.md'))
        os.symlink(transcript, os.path.join(memory, 'chat.md'))
        os.makedirs(os.path.join(cfg, 'projects', '-tmp-y'))
        os.symlink(outside, os.path.join(cfg, 'projects', '-tmp-y', 'memory'))

        projects = os.path.join(cfg, 'projects')
        other = os.path.join(projects, '-tmp-z', 'memory')
        os.makedirs(other)
        open(os.path.join(other, 'MEMORY.md'), 'w').close()
        os.symlink(os.path.join(other, 'MEMORY.md'), os.path.join(memory, 'theirs.md'))   # a linked file
        os.symlink(note, os.path.join(memory, 'alias.md'))
        os.symlink(note, os.path.join(outside, 'MEMORY.md'))
        os.makedirs(os.path.join(projects, '-tmp-l'))
        os.symlink(other, os.path.join(projects, '-tmp-l', 'memory'))   # a linked memory folder
        os.symlink(project, os.path.join(projects, '-tmp-p'))   # a linked project folder

        def refused(tool, path, transcript=transcript, **extra):
            if transcript is not None:
                extra['transcript_path'] = transcript
            return route.decide(pre(tool, 'mem', tool_input={'file_path': path}, **extra)) is not None

        def chat_of(folder):
            return os.path.join(projects, folder, 's.jsonl')

        with unittest.mock.patch.dict(os.environ, {'CLAUDE_CONFIG_DIR': cfg}):
            for tool in ('Read', 'Write', 'Edit'):
                self.assertFalse(refused(tool, note), tool)
                self.assertFalse(refused(tool, os.path.join(memory, 'new-fact.md')), tool)
                for path in (transcript, os.path.join(project, 'notes.md'), os.path.join(memory, 'data.json'),
                             os.path.join(memory, 'out.md'), os.path.join(memory, 'chat.md'),
                             os.path.join(memory, 'theirs.md'), os.path.join(memory, 'alias.md'),
                             os.path.join(outside, 'MEMORY.md'),
                             os.path.join(memory, 'sub.md'), os.path.join(memory, 'sub.md', 'a.md'),
                             memory + '/../notes.md', memory + '/../memory/MEMORY.md',
                             project + '/../-tmp-z/memory/MEMORY.md',
                             os.path.join(other, 'MEMORY.md'), os.path.join(other, 'new-fact.md'),
                             os.path.join(projects, '-tmp-p', 'memory', 'MEMORY.md'),
                             os.path.join(projects, '-tmp-y', 'memory', 'o.md'),
                             os.path.join(cfg, 'memory', 'a.md'), os.path.join(projects, 'memory', 'a.md'),
                             os.path.join(outside, 'projects', 'p', 'memory', 'a.md'), '', None, 7):
                    self.assertTrue(refused(tool, path), (tool, path))
                for folder in ('-tmp-l', '-tmp-p', '-tmp-y'):   # the chat's own folder is, or holds, a link
                    path = os.path.join(projects, folder, 'memory', 'MEMORY.md')
                    self.assertTrue(refused(tool, path, chat_of(folder)), (tool, folder))
                for odd in (None, '', 7, [transcript], 's.jsonl', os.path.relpath(transcript), project,
                            os.path.join(project, 's.txt'), os.path.join(project, 'sub', 's.jsonl'),
                            os.path.join(projects, 's.jsonl'), os.path.join(projects, '..', 's.jsonl'),
                            os.path.join(outside, '-tmp-x', 's.jsonl'),
                            project + '/../-tmp-x/s.jsonl'):
                    self.assertTrue(refused(tool, note, odd), (tool, odd))
                self.assertFalse(refused(tool, note, cwd=outside), tool)   # a chat may move; its transcript says whose it is
            self.assertTrue(refused('NotebookEdit', note))
            self.assertIsNone(route.decide(pre('Write', 'mem', agent_id='w1', tool_input={'file_path': note})))
        linked = os.path.join(outside, 'config')
        os.symlink(cfg, linked)   # a config folder that is itself a link is still the config folder
        with unittest.mock.patch.dict(os.environ, {'CLAUDE_CONFIG_DIR': linked}):
            mine = os.path.join(linked, 'projects', '-tmp-x')
            for path in (os.path.join(mine, 'memory', 'MEMORY.md'), os.path.realpath(note)):
                self.assertFalse(refused('Edit', path, os.path.join(mine, 's.jsonl')), path)

    def test_main_chat_writes_its_own_handoff_at_the_reserve(self):
        with open(usage.CACHE, 'w') as f:
            json.dump(data(91), f)
        try:
            self.assertIsNone(route.decide(pre('Write', 'mt2')))
        finally:
            os.remove(usage.CACHE)
        self.assertIsNotNone(route.decide(pre('Write', 'mt2')))
