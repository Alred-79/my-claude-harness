"""/agentview."""
import datetime, json, os, subprocess, sys, tempfile, time, unittest, unittest.mock
from testkit import HERE, TMP, data, cpu, pre, own_state, shown, usage, burst, route, agentview, pause


class AgentView(unittest.TestCase):
    """/agentview: one screen of every running agent, from the spawn logs and chat transcripts (made-up ones here)."""

    def setUp(self):
        self.state = own_state(self)
        self.cfg = tempfile.mkdtemp(dir=TMP)
        self.projects = os.path.join(self.cfg, 'projects')
        self.proj = os.path.join(self.projects, '-work-app')
        os.makedirs(self.proj)
        self.now = time.time()

    def iso(self, ago):
        return datetime.datetime.fromtimestamp(self.now - ago, datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.000Z')

    def log(self, sid, aid, parent='main', kind='engineering-worker', age=600, child=True, stopped=False, save=False):
        """One entry in the session's spawn log, as route.py writes it."""
        path = os.path.join(self.state, f'spawns-{sid}.json')
        try:
            with open(path) as f:
                data = json.load(f)
        except OSError:
            data = {'spawns': [], 'counts': {}}
        entry = {'parent': parent, 'type': kind, 'prompt': f'brief of {aid}', 't': self.now - age, 'save': save}
        if child:
            entry['child'] = aid
            entry['log'] = os.path.join(self.proj, sid, 'subagents', f'agent-{aid}.jsonl')   # route.live reads it
        if stopped:
            entry['stopped'] = self.now - 5
        data['spawns'].append(entry)
        with open(path, 'w') as f:
            json.dump(data, f)

    def main_chat(self, sid, quiet=0):
        path = os.path.join(self.proj, f'{sid}.jsonl')
        with open(path, 'w') as f:
            f.write(json.dumps({'type': 'user', 'timestamp': self.iso(quiet), 'message': {'role': 'user', 'content': 'hi'}}) + '\n')
        os.utime(path, (self.now - quiet, self.now - quiet))

    def transcript(self, sid, aid, steps=(), model='claude-sonnet-5-5', age=600, quiet=0, tokens=4000, kind='engineering-worker',
                   desc='Fix the lock', folder=None, finished=False, meta_parent=None):
        """The agent's transcript: one assistant turn per step (name, input, result text or None for no result yet, is_error)."""
        folder = folder or os.path.join(self.proj, sid, 'subagents')
        os.makedirs(folder, exist_ok=True)
        per = tokens // max(1, len(steps))
        span = (age - quiet) / (2 * len(steps) + 1)
        lines = [{'type': 'user', 'timestamp': self.iso(age), 'cwd': '/work/app', 'agentId': aid,
                  'message': {'role': 'user', 'content': 'brief'}}]
        for i, (name, args, result, *err) in enumerate(steps):
            at = age - span * (2 * i + 1)
            lines.append({'type': 'assistant', 'timestamp': self.iso(at), 'cwd': '/work/app', 'agentId': aid,
                          'message': {'id': f'msg{aid}{i}', 'model': model,
                                      'usage': {'input_tokens': per, 'cache_creation_input_tokens': 0, 'cache_read_input_tokens': 90000,
                                                'output_tokens': 0},
                                      'content': [{'type': 'tool_use', 'id': f'tu{aid}{i}', 'name': name, 'input': args}]}})
            if result is not None:
                lines.append({'type': 'user', 'timestamp': self.iso(at - span), 'agentId': aid,
                              'message': {'role': 'user', 'content': [{'type': 'tool_result', 'tool_use_id': f'tu{aid}{i}',
                                                                       'content': result, 'is_error': bool(err and err[0])}]}})
        path = os.path.join(folder, f'agent-{aid}.jsonl')
        with open(path, 'w') as f:
            f.write(''.join(json.dumps(x) + '\n' for x in lines))
        os.utime(path, (self.now - quiet, self.now - quiet))
        with open(os.path.join(folder, f'agent-{aid}.meta.json'), 'w') as f:
            json.dump({'agentType': kind, 'description': desc, 'model': model, 'finished': finished,
                       **({'parentAgentId': meta_parent} if meta_parent else {})}, f)

    def add(self, sid, aid, kind='engineering-worker', parent='main', age=600, quiet=0, main=True, **kw):
        self.log(sid, aid, parent=parent, kind=kind, age=age, save=kw.pop('save', False))
        self.transcript(sid, aid, kind=kind, age=age, quiet=quiet, **kw)
        if main and not os.path.exists(os.path.join(self.proj, f'{sid}.jsonl')):
            self.main_chat(sid)

    def past(self, kind, minutes, n):
        """Finished runs of one kind, as the history for the median."""
        for k in range(n):
            self.transcript('old', f'old{kind}{minutes}{k}', [('Read', {'file_path': 'a'}, 'x')], age=minutes * 60 + 3600,
                            quiet=3600, kind=kind, finished=True)

    def view(self):
        """The screen above "Used most", which names the same agents again and has its own tests in AgentViewUsed."""
        return agentview.screen(now=self.now, state=self.state, projects=self.projects).split('\n\nUsed most ')[0]

    def warnings(self, out):
        return [l for l in out.splitlines() if l.startswith('!')]

    def row(self, out, text):
        return next(l for l in out.splitlines() if text in l and not l.startswith(('!', 'Cut', 'Cheaper')))

    READS = [('Read', {'file_path': f'f{i}.py'}, 'text') for i in range(12)]

    def clock(self, ahead):
        return time.strftime('%H:%M', time.localtime(self.now + ahead))

    def headless(self, *runs):
        p = unittest.mock.patch.object(burst, 'headless', lambda: list(runs))
        p.start()
        self.addCleanup(p.stop)

    def table(self, out, heading=None):
        """The lines of the agent table, or of the section under `heading`, to the next blank line."""
        lines = out.splitlines()
        start = next((i for i, l in enumerate(lines) if (l == heading if heading else l.startswith('agent '))), None)
        if start is None:
            return []
        rest = lines[start + 1:]
        return rest[:next((i for i, l in enumerate(rest) if not l or l == 'Paused, not counted'), len(rest))]

    def rows(self, out, heading=None):
        return [l for l in self.table(out, heading) if l.startswith('  ')]

    def test_s1_an_odd_record_leaves_the_screen_readable(self):
        self.add('s1', 'a1', desc='Fix the lock')
        path = os.path.join(self.state, 'spawns-s1.json')
        with open(path) as f:
            data = json.load(f)
        data['spawns'] = [[1], {'t': self.now, 'parent': 'main'}] + data['spawns']
        with open(path, 'w') as f:
            json.dump(data, f)
        self.assertIn('Fix the lock', self.view())
        with route.SpawnLog('s1'):   # the next hook writes the log again
            pass
        self.assertIn('Fix the lock', self.view())

    # A1 to A5 (spec-agentview.md)
    def test_a1_types(self):
        self.headless({'pid': 48213, 'start': self.now - 240})
        cases = [('orchestrator', 'orchestrator'), ('review-worker', 'reviewer'), ('security-worker', 'reviewer'),
                 ('worker-opus', 'worker'), ('engineering-worker', 'worker'), ('web-researcher', 'worker'), ('Explore', 'Explore')]
        for i, (kind, _) in enumerate(cases):
            self.add('s1aaaaaa', f'k{i}', kind=kind, desc=f'Job {i}.')
        self.add('s1aaaaaa', 'sv', kind='worker-sonnet', desc='Save: notes', save=True)
        out = self.view()
        for i, (_, shown) in enumerate(cases):
            self.assertEqual(self.row(out, f'Job {i}.').split()[0], shown)
        self.assertEqual(self.row(out, 'Save: notes').split()[0], 'save')
        self.assertEqual(self.row(out, 'pid 48213').split()[0], 'background')

    def test_a2_tree(self):
        self.headless()
        self.add('s1aaaaaa', 'o1', kind='orchestrator', desc='Boss one', age=900)
        self.add('s1aaaaaa', 'o2', kind='orchestrator', desc='Boss two', age=800)
        self.add('s1aaaaaa', 'w1', parent='o1', desc='Moved child', age=700, meta_parent='o2')   # the meta file wins
        self.add('s1aaaaaa', 'r1', parent='w1', kind='review-worker', desc='Third level', age=600)
        self.add('s1aaaaaa', 'w2', parent='gone', desc='Lost child', age=500)
        self.add('s2bbbbbb', 'x1', desc='Other chat', age=100)
        out = self.view()
        table = self.table(out)
        self.assertEqual([l for l in table if not l.startswith(' ')],
                         ['app#s1aa  orchestrators 2/8  agents 2/10', 'app#s2bb  orchestrators 0/8  agents 1/10'])
        order = ['Boss one', 'Boss two', 'Moved child', 'Third level', 'Lost child', 'Other chat']
        rows = self.rows(out)
        self.assertEqual([next(t for t in order if t in l) for l in rows], order)
        self.assertEqual([len(l) - len(l.lstrip()) for l in rows], [2, 2, 4, 6, 2, 2])
        self.assertEqual([t for t, l in zip(order, rows) if 'parent?' in l], ['Lost child'])

    def test_a2_tree_a_cycle_still_prints_each_row_once(self):
        self.headless()
        self.add('s1aaaaaa', 'a1', parent='a2', desc='Ring one')
        self.add('s1aaaaaa', 'a2', parent='a1', desc='Ring two')
        rows = self.rows(self.view())
        self.assertEqual(len(rows), 2)
        self.assertIn('parent?', rows[0])

    def test_a3_states(self):
        self.headless({'pid': 48213, 'start': self.now - 240})
        self.log('s1aaaaaa', 'new', age=60, child=False)
        self.add('s1aaaaaa', 'o1', kind='orchestrator', desc='Quiet boss', age=2000, quiet=1500)
        self.add('s1aaaaaa', 'a1', parent='o1', desc='Child one', age=720, quiet=90)
        self.add('s1aaaaaa', 'a2', parent='o1', desc='Child two', age=360, quiet=0)
        out = self.view()
        state = lambda text: self.row(out, text)[59:73].strip()
        self.assertEqual(state('brief of new'), 'starting')
        self.assertEqual(state('Quiet boss'), 'waiting on 2')
        self.assertEqual(state('Child one'), 'idle 1m')
        self.assertEqual(state('Child two'), 'idle 0m')
        self.assertEqual(state('pid 48213'), '')
        self.assertEqual(self.row(out, 'Child one')[52:57].strip(), '12m')   # run time

    def usage(self, at, five=42, week=61):
        reset = self.now + 3600
        with open(usage.CACHE, 'w') as f:
            json.dump({**data(five, week, reset), 'at': at}, f)
        return agentview.clock(reset)

    def fill(self, sid, kind):
        """Spawns of one kind until check_spawn refuses; how many it allowed."""
        n = 0
        while route.check_spawn({'session_id': sid}, kind, f'{kind} job {sid} {n}', full=burst.refusal([])) is None:
            n += 1
            self.assertLess(n, 100)
        return n

    def test_a4_first_line(self):
        self.headless()
        reset = self.usage(time.time())
        self.assertEqual(self.fill('s1aaaaaa', 'orchestrator'), route.ORCHESTRATORS_AT_ONCE)
        self.assertEqual(route.ORCHESTRATORS_AT_ONCE + self.fill('s1aaaaaa', 'worker-sonnet'), route.AGENTS_AT_ONCE)
        out = self.view()
        self.assertEqual(out.splitlines()[0], f'5h 42% (resets {reset})  week 61%  all 10/36')
        self.assertIn(f'?#s1aa  orchestrators 8/{route.ORCHESTRATORS_AT_ONCE}  agents 10/{route.AGENTS_AT_ONCE}', out.splitlines())
        total = 10
        for k in range(2, 10):
            total += self.fill(f's{k}cccccc', 'worker-sonnet')
        self.assertEqual(total, burst.AT_ONCE)
        self.assertTrue(self.view().splitlines()[0].endswith(f'all {burst.AT_ONCE}/{burst.AT_ONCE}'))

    def test_a4_first_line_with_a_missing_or_old_reading(self):
        self.headless()
        self.assertEqual(self.view().splitlines()[0], '5h ?  week ?  all 0/36')
        self.usage(time.time() - burst.READING - 10)
        self.assertEqual(self.view().splitlines()[0], '5h ?  week ?  all 0/36')

    def ends(self, sid, aid, row):
        path = os.path.join(self.proj, sid, 'subagents', f'agent-{aid}.jsonl')
        with open(path, 'a') as f:
            f.write(json.dumps(row) + '\n')
        os.utime(path, (self.now - 1, self.now - 1))

    def test_a5_rows_match(self):
        self.headless({'pid': 48213, 'start': self.now - 240})
        self.add('s1aaaaaa', 'int', desc='Interrupted one')
        self.ends('s1aaaaaa', 'int', {'type': 'user', 'message': {'role': 'user', 'content': [
            {'type': 'text', 'text': '[Request interrupted by user]'}]}})
        self.log('s1aaaaaa', 'never', age=400, child=False)
        self.add('s1aaaaaa', 'old', desc='Long writer', age=7200, quiet=30)
        self.add('s2bbbbbb', 'sv', desc='Save: notes', save=True)
        self.add('s2bbbbbb', 'held', desc='Held one', age=7200, quiet=5400)
        self.add('s3cccccc', 'fin', desc='Finished meta', finished=True)
        with open(os.path.join(self.state, 'spawns-broken.json'), 'w') as f:
            f.write('{"spawns": [')
        out = self.view()
        self.assertTrue(out.splitlines()[0].endswith('all 4/36'), out)
        self.assertEqual(len(self.rows(out)), 4)
        for text in ('Interrupted one', 'brief of never', 'Held one', 'Paused, not counted'):
            self.assertNotIn(text, '\n'.join(self.rows(out)) if text != 'Paused, not counted' else out)
        self.assertTrue([w for w in self.warnings(out) if 'blocked 6 min' in w and 'brief of never' in w])   # still reported
        pause.pause(now=self.now - 5400, state=self.state)
        out = self.view()
        self.assertTrue(out.splitlines()[1].endswith('all 4/36'), out)
        self.assertEqual(len(self.rows(out)), 4)
        held = self.rows(out, 'Paused, not counted')
        self.assertEqual(len(held), 1)
        self.assertIn('Held one', held[0])

    def test_a5_rows_match_without_an_agent_that_hit_the_usage_limit(self):
        self.headless()
        self.add('s1aaaaaa', 'died', desc='Limit death')
        self.add('s1aaaaaa', 'ok', desc='Still going')
        self.ends('s1aaaaaa', 'died', {'type': 'assistant', 'isApiErrorMessage': True, 'error': 'rate_limit',
                                       'message': {'role': 'assistant', 'content': [{'type': 'text', 'text': 'limit'}]}})
        out = self.view()
        self.assertTrue(out.splitlines()[0].endswith('all 1/36'), out)
        self.assertEqual(len(self.rows(out)), 1)
        self.assertNotIn('Limit death', out)

    def test_a8_width_and_reads(self):
        self.headless({'pid': 48213, 'start': self.now - 240})
        for n, minutes in ((3, 10), (3, 20)):
            self.past('engineering-worker', minutes, n)
        self.past('data-worker', 30, 3)
        long = 'Very long title ' * 13
        kinds = ('engineering-worker', 'data-worker', 'Explore')
        for i in range(20):
            sid, parent = f's{i // 5}aaaaaa', 'main' if i % 5 == 0 else f'a{i - 1}' if i % 5 < 3 else f'a{i - i % 5}'
            self.add(sid, f'a{i}', parent=parent, kind='orchestrator' if i % 5 == 0 else kinds[i % 3], age=300,
                     desc=f'J{i:02} {long}', steps=[('Read', {'file_path': 'x'}, 'ok')])
        self.transcript('s0aaaaaa', 'done1', [('SubagentHandback', {'message': 'Push it?'}, 'ok')], kind='orchestrator',
                        desc='Ended ' + long, finished=True)
        def files():
            return {os.path.join(d, f): os.stat(os.path.join(d, f)).st_mtime_ns for root in (self.state, self.cfg)
                    for d, _, names in os.walk(root) for f in names}
        def new_rows(out):
            lines = out.splitlines()
            return [lines[0]] + [l for l in lines[1:] if l.startswith('  ')]
        before, real = files(), agentview.past_runs
        with unittest.mock.patch.object(agentview, 'past_runs', side_effect=real) as reader, \
                unittest.mock.patch.object(subprocess, 'Popen') as ran:
            out = self.view()
        self.assertEqual(reader.call_count, 1)
        ran.assert_not_called()
        self.assertEqual(files(), before)
        rows = new_rows(out)
        self.assertEqual(len(rows), 1 + 21 + 1, out)   # the first line, 20 agents and the background run, one ended
        self.assertEqual([l for l in rows if len(l) > 100], [])
        self.assertTrue(all('~' in l for l in rows if 'J' in l or 'Ended ' in l), out)
        self.assertIn(' ' * 6 + 'worker', out)   # the third level
        with unittest.mock.patch.object(agentview, 'estimate', lambda *a: 'x' * 60):
            cut = [l for l in new_rows(self.view()) if 'xxx' in l]
        self.assertEqual({(len(l), l[-1]) for l in cut}, {(100, '~')})

    # A7 (spec-time-left.md)
    def runs(self, minutes, kind='engineering-worker'):
        """One finished run of each of these lengths."""
        for m in set(minutes):
            self.past(kind, m, minutes.count(m))

    def left(self, text='Fix the lock'):
        """The 'left' column of one row."""
        out = self.view()
        head = next(l for l in out.splitlines() if l.startswith('agent '))
        return self.row(out, text)[head.index('left'):]

    def running(self, minutes=5, kind='engineering-worker', desc='Fix the lock', aid='a1', steps=None):
        self.add('s1aaaaaa', aid, kind=kind, age=minutes * 60, desc=desc,
                 steps=steps or [('Read', {'file_path': 'x'}, 'ok')])

    def test_a7_few_past_runs(self):
        self.runs([30] * 9)
        self.running()
        self.assertEqual(self.left(), 'no estimate')

    def test_a7_longer_than_usual(self):
        self.runs([10] * 10)
        self.running(15)
        self.assertEqual(self.left(), 'longer than usual')

    def test_a7_few_longer_runs(self):
        self.runs([5] + [30] * 9)
        self.running(10)
        self.assertEqual(self.left(), 'no estimate')

    def test_a7_range(self):
        self.runs(list(range(11, 21)))
        self.running()
        self.assertEqual(self.left(), '8-12m left')   # q25 8m15, q75 12m45 of the 6 to 15 min that were left

    def test_a7_temp_folder_runs(self):
        self.runs(list(range(11, 21)))
        for name in os.listdir(os.path.join(self.proj, 'old', 'subagents')):
            if name.endswith('.meta.json'):
                os.utime(os.path.join(self.proj, 'old', 'subagents', name), (self.now - 900, self.now - 900))
        for prefix in ('-private-tmp', '-private-var', '-tmp', '-var-folders'):
            folder = os.path.join(self.projects, prefix + '-x', 'old', 'subagents')
            for k in range(12):
                self.transcript('old', f't{prefix}{k}', [('Read', {'file_path': 'a'}, 'x')], age=3660, quiet=3600,
                                finished=True, folder=folder)
        self.running()
        with unittest.mock.patch.object(agentview, 'HISTORY_RUNS', 10):   # they are dropped before the newest are taken
            self.assertEqual(self.left(), '8-12m left')

    def test_a7_pool(self):
        self.runs([30] * 10, kind='engineering-worker')
        self.runs([10] * 10, kind='worker-sonnet')
        self.running(desc='Fix the lock')
        self.running(kind='worker-sonnet', desc='Count rows', aid='a2')
        self.assertEqual(self.left('Fix the lock'), '25-25m left')
        self.assertEqual(self.left('Count rows'), '5-5m left')
        def run(name, ago, minutes):
            self.transcript('old', name, [('Read', {'file_path': 'a'}, 'x')], age=ago + minutes * 60, quiet=ago,
                            kind='Explore', finished=True)
            meta = os.path.join(self.proj, 'old', 'subagents', f'agent-{name}.meta.json')   # its time orders the runs
            os.utime(meta, (self.now - ago, self.now - ago))
        for i in range(105):
            run(f'x{i}', 100 + i, 1 if i < 100 else 7)
        run('gone', 20 * 86400, 5)   # past HISTORY_DAYS
        agentview.PROJECTS_NOW[0] = self.projects
        self.assertEqual([round(s / 60) for s in agentview.past_runs(self.now)['Explore']], [1] * 100)

    def plan4(self, done=2):
        path = os.path.join(self.cfg, f'plan-{done}.md')
        with open(path, 'w') as f:
            f.write('| # | Step | State |\n|---|---|---|\n' + ''.join(
                f'| {i} | a | {"done" if i < done else "todo"} |\n' for i in range(4)))
        return [('Write', {'file_path': path, 'content': 'x'}, 'ok')]

    def test_a7_rows(self):
        self.headless({'pid': 48213, 'start': self.now - 240})
        self.runs(list(range(60, 160, 10)), kind='orchestrator')
        self.running(40, 'orchestrator', 'With steps', 'o1', self.plan4())
        self.running(40, 'orchestrator', 'No plan', 'o2')
        self.running(155, 'orchestrator', 'Far over', 'o3', self.plan4(1))
        self.running(40, 'data-worker', 'Unknown kind', 'w1')
        self.log('s1aaaaaa', 'soon', kind='orchestrator', age=60, child=False)
        out = self.view()
        self.assertTrue(out.splitlines()[0])
        self.assertEqual(self.left('With steps'), '~42m-1h27 left, 2/4 steps')
        self.assertEqual(self.left('No plan'), '~42m-1h27 left')
        far = self.row(self.view(), 'Far over')
        self.assertTrue(far.endswith(' longer than usual, 1/4 steps'), far)   # whole, within the 100 columns
        self.assertEqual(len(far), 100)
        self.assertEqual(self.left('Unknown kind'), 'no estimate')
        self.assertEqual(self.left('brief of soon'), 'no estimate')
        self.assertEqual(self.left('claude -p'), 'no estimate')
        os.remove(os.path.join(self.proj, 'old', 'subagents', 'agent-oldorchestrator600.meta.json'))
        self.assertEqual(self.left('With steps'), 'no estimate, 2/4 steps')   # 9 past runs
        pause.pause(now=self.now, state=self.state)
        with unittest.mock.patch.object(burst, 'subagents', lambda: []):   # every row is one the pause holds
            held = self.table(self.view(), 'Paused, not counted')
        row = next(l for l in held if 'With steps' in l)
        self.assertNotRegex(row, r'left|estimate|usual|/4')
        self.assertTrue(row.endswith('m'), row)

    # R1
    def test_r1_every_running_agent_of_every_chat_with_its_numbers(self):
        self.add('s1aaaaaa', 'a1', age=600, tokens=412000, desc='Fix the lock', model='claude-opus-5',
                 steps=[('Edit', {'file_path': 'x', 'old_string': 'a', 'new_string': 'b'}, 'ok')])
        self.add('s2bbbbbb', 'a2', age=1500, tokens=9000, desc='Scan the docs', model='claude-haiku-5-5', kind='Explore',
                 steps=[('Read', {'file_path': 'x'}, 'ok')])
        self.log('s1aaaaaa', 'gone', stopped=True)   # finished: not shown
        self.log('s1aaaaaa', 'ghost', age=route.RUN_TTL + 60)   # a stop that never came, over an hour ago: not shown
        out = self.view()
        first, second = self.row(out, 'Fix the lock'), self.row(out, 'Scan the docs')
        self.assertIn('app#s1aa', out)
        for text in ('opus', '10m', '412k', 'no estimate'):
            self.assertIn(text, first)
        self.assertIn('app#s2bb', out)
        for text in ('haiku', '25m', '9k', 'no estimate'):
            self.assertIn(text, second)
        self.assertNotIn('gone', out)
        self.assertEqual(len([l for l in out.splitlines() if 'Fix the lock' in l or 'Scan the docs' in l]), 2)

    def test_r1_slots_full_still_lists_everything_fast(self):
        for n in range(7):
            self.add('s1aaaaaa', f'a{n}', desc=f'Task {n}', steps=[('Read', {'file_path': 'x'}, 'ok')])
        ps = os.path.join(self.cfg, 'ps.txt')
        with open(ps, 'w') as f:
            f.write(f'4242 03:00 claude -p do the thing\n')
        with unittest.mock.patch.dict(os.environ, {'CLAUDE_GUARD_PS': ps}):
            start = cpu()
            out = self.view()
            took = cpu() - start
        self.assertIn('8/36', out)
        self.assertEqual(len([l for l in out.splitlines() if 'Task ' in l]), 7)
        self.assertIn('background', out)
        self.assertLess(took, 1)

    def test_r1_the_usage_line_comes_first(self):
        with open(usage.CACHE, 'w') as f:
            json.dump({**data(18), 'at': time.time()}, f)
        self.assertTrue(self.view().splitlines()[0].startswith('5h 18% (resets '))

    def test_r1_nothing_running_says_so(self):
        out = self.view()
        self.assertIn('0/36', out)
        self.assertIn('No agents running', out)

    # R2
    def test_r2_idle_after_ten_quiet_minutes(self):
        self.add('s1aaaaaa', 'a1', quiet=11 * 60, age=1800, desc='Quiet one', steps=[('Read', {'file_path': 'x'}, 'ok')])
        self.add('s1aaaaaa', 'a2', quiet=9 * 60, age=1800, desc='Busy one', steps=[('Read', {'file_path': 'x'}, 'ok')])
        warns = self.warnings(self.view())
        self.assertEqual(len(warns), 1)
        self.assertIn('idle', warns[0])
        self.assertIn('Quiet one', warns[0])

    def test_r2_an_orchestrator_waiting_on_a_busy_worker_is_not_idle(self):
        self.add('s1aaaaaa', 'o1', kind='orchestrator', quiet=15 * 60, age=3000, desc='Boss',
                 steps=[('Agent', {'prompt': 'go'}, None)])
        self.add('s1aaaaaa', 'a1', parent='o1', quiet=30, age=900, desc='Helper', steps=[('Read', {'file_path': 'x'}, 'ok')])
        self.assertEqual(self.warnings(self.view()), [])

    def test_r2_an_orchestrator_waiting_on_a_child_in_a_long_silent_run_is_not_idle(self):
        self.add('s1aaaaaa', 'o1', kind='orchestrator', quiet=15 * 60, age=3000, desc='Boss',
                 steps=[('Agent', {'prompt': 'go'}, None)])
        self.add('s1aaaaaa', 'c1', parent='o1', quiet=12 * 60, age=1500, desc='Child tests',
                 steps=[('Edit', {'file_path': 'a', 'old_string': 'x', 'new_string': 'y'}, 'ok'), ('Bash', {'command': 'pytest'}, None)])
        self.assertFalse([w for w in self.warnings(self.view()) if 'Boss' in w])

    def test_r2_an_orchestrator_waiting_on_a_call_with_no_running_child_is_still_idle(self):
        self.add('s1aaaaaa', 'o1', kind='orchestrator', quiet=15 * 60, age=3000, desc='Boss',
                 steps=[('Agent', {'prompt': 'go'}, None)])
        warns = self.warnings(self.view())
        self.assertEqual(len(warns), 1)
        self.assertIn('idle', warns[0])

    # R3
    def test_r3_blocked_after_five_minutes_on_a_permission_prompt(self):
        self.add('s1aaaaaa', 'a1', quiet=6 * 60, age=900, desc='Stuck one', steps=[('Bash', {'command': 'rm -rf x'}, None)])
        self.add('s1aaaaaa', 'a2', quiet=2 * 60, age=900, desc='Fresh one', steps=[('Bash', {'command': 'ls'}, None)])
        warns = self.warnings(self.view())
        self.assertEqual(len(warns), 1)
        self.assertIn('blocked', warns[0])
        self.assertIn('Stuck one', warns[0])

    def test_r3_blocked_when_a_spawn_waited_over_five_minutes_for_a_slot(self):
        self.log('s1aaaaaa', 'w1', age=6 * 60, child=False)
        self.log('s1aaaaaa', 'w2', age=2 * 60, child=False)
        out = self.view()
        warns = self.warnings(out)
        self.assertEqual(len(warns), 1)
        self.assertIn('blocked', warns[0])
        self.assertIn('6 min', warns[0])

    def test_r3_a_spawn_that_never_started_frees_its_slot_when_the_router_does(self):
        self.log('s1aaaaaa', 'w1', age=route.START_GRACE + 60, child=False)
        self.log('s1aaaaaa', 'w2', age=route.START_GRACE - 60, child=False)
        out = self.view()
        self.assertIn('all 1/36', out.splitlines()[0])
        self.assertEqual(len(self.warnings(out)), 1)   # the long wait is still reported

    # R4
    def edits(self, n, extra=()):
        return [('Edit', {'file_path': 'a.py', 'old_string': 'x', 'new_string': 'y'}, 'not found', True)] * n + list(extra)

    def test_r4_the_same_command_three_times_with_nothing_changing(self):
        self.add('s1aaaaaa', 'a1', desc='Loop A', steps=[('Bash', {'command': 'git status'}, 'clean')] * 3)
        warns = self.warnings(self.view())
        self.assertEqual(len(warns), 1)
        self.assertIn('circles', warns[0])
        self.assertIn('git status', warns[0])

    def test_r4_a_change_between_runs_is_progress(self):
        edit = ('Edit', {'file_path': 'a.py', 'old_string': 'a', 'new_string': 'b'}, 'ok')
        run = ('Bash', {'command': 'python3 tests.py Route'}, 'FAILED (failures=1)')
        self.add('s1aaaaaa', 'a1', desc='Loop A', steps=[run, edit, run, ('Edit', {'file_path': 'b.py', 'old_string': 'a', 'new_string': 'c'}, 'ok'), run])
        self.assertEqual(self.warnings(self.view()), [])

    def test_r4_the_same_failing_test_three_times_and_the_same_edit_three_times(self):
        self.add('s1aaaaaa', 'a1', desc='Loop A', steps=[('Bash', {'command': 'pytest -x'}, '1 failed', True)] * 3)
        self.add('s1aaaaaa', 'a2', desc='Loop B', steps=self.edits(3))
        warns = self.warnings(self.view())
        self.assertEqual([('circles' in w) for w in warns], [True, True])
        self.assertIn('pytest -x', ' '.join(warns))
        self.assertIn('a.py', ' '.join(warns))

    def test_r4_two_repeats_are_fine(self):
        self.add('s1aaaaaa', 'a1', desc='Loop A', steps=[('Bash', {'command': 'git status'}, 'clean')] * 2)
        self.assertEqual(self.warnings(self.view()), [])

    # R5
    def test_r5_over_100k_tokens_without_a_change_or_a_report(self):
        self.add('s1aaaaaa', 'a1', desc='Reader', tokens=120000, steps=[('Read', {'file_path': f'f{i}'}, 'x') for i in range(6)])
        self.add('s1aaaaaa', 'a2', desc='Writer', tokens=120000,
                 steps=[('Read', {'file_path': 'f'}, 'x'), ('Write', {'file_path': 'g', 'content': 'c'}, 'ok')])
        self.add('s1aaaaaa', 'a3', desc='Small', tokens=90000, steps=[('Read', {'file_path': f'f{i}'}, 'x') for i in range(6)])
        self.add('s1aaaaaa', 'a4', desc='Reporter', tokens=120000, steps=[('Read', {'file_path': 'f'}, 'x'), ('SendMessage', {'message': 'm'}, 'ok')])
        warns = self.warnings(self.view())
        self.assertEqual(len(warns), 1)
        self.assertIn('no real work', warns[0])
        self.assertIn('Reader', warns[0])

    def test_r5_agents_that_only_read_are_not_expected_to_change_files(self):
        for i, kind in enumerate(('review-worker', 'research-worker', 'web-researcher', 'Explore', 'security-worker')):
            self.add('s1aaaaaa', f'k{i}', kind=kind, desc=f'Look {i}', tokens=150000, steps=[('Read', {'file_path': f'f{n}'}, 'x') for n in range(6)])
        self.add('s1aaaaaa', 'd1', kind='worker-opus', desc='Review the diff', tokens=150000, steps=[('Read', {'file_path': f'f{n}'}, 'x') for n in range(6)])
        self.add('s1aaaaaa', 'd2', kind='worker-sonnet', desc='Research the options', tokens=150000, steps=[('Read', {'file_path': f'f{n}'}, 'x') for n in range(6)])
        self.assertEqual(self.warnings(self.view()), [])

    def test_r5_a_worker_that_should_change_files_still_warns_even_if_it_mentions_review(self):
        self.add('s1aaaaaa', 'a1', kind='worker-opus', desc='Fix the lock after review', tokens=150000,
                 steps=[('Read', {'file_path': f'f{n}'}, 'x') for n in range(6)])
        warns = self.warnings(self.view())
        self.assertEqual(len(warns), 1)
        self.assertIn('no real work', warns[0])

    def test_r5_a_bash_command_that_is_not_a_plain_read_counts_as_work(self):
        for i, cmd in enumerate(("sed -i '' 's/a/b/' x.py", 'echo hi > out.txt', 'git commit -m x', 'python3 tests.py', 'pytest -x',
                                 'mv a b', 'cp a b', 'rm a', 'git diff | tee notes', 'cat a && touch b')):
            self.add('s1aaaaaa', f'w{i}', desc=f'Runner {i}', tokens=150000,
                     steps=[('Read', {'file_path': f'f{n}'}, 'x') for n in range(5)] + [('Bash', {'command': cmd}, 'ok')])
        self.assertEqual(self.warnings(self.view()), [])

    def test_r5_plain_reads_in_bash_are_not_work(self):
        cmds = ('cat a.py', 'head -5 a', 'tail a', 'less a', 'grep -rn x .', 'rg x', 'ls -la', 'find . -name "*.py"', 'wc -l a', 'pwd',
                'echo hello', 'git status', 'git log --oneline', 'git diff HEAD~1', 'git show abc', 'cat a | grep x | wc -l',
                'git log | head -5', 'ls && pwd')
        for i, cmd in enumerate(cmds):
            self.add('s1aaaaaa', f'r{i}', desc=f'Looker {i}', tokens=150000,
                     steps=[('Read', {'file_path': f'f{n}'}, 'x') for n in range(5)] + [('Bash', {'command': cmd}, 'ok')])
        warns = self.warnings(self.view())
        self.assertEqual(len(warns), len(cmds))
        self.assertTrue(all('no real work' in w for w in warns))

    def test_r5_a_redirect_or_a_deleting_find_is_not_a_plain_read(self):
        for i, cmd in enumerate(('cat a > b', 'echo x >> log', 'grep x a 2>&1 | tee out', 'find . -name x -delete', 'find . -exec rm {} ;')):
            self.add('s1aaaaaa', f'w{i}', desc=f'Writer {i}', tokens=150000,
                     steps=[('Read', {'file_path': f'f{n}'}, 'x') for n in range(5)] + [('Bash', {'command': cmd}, 'ok')])
        self.assertEqual(self.warnings(self.view()), [])

    def test_r5_claude_code_guide_only_reads(self):
        self.add('s1aaaaaa', 'g1', kind='claude-code-guide', desc='How do hooks work', tokens=150000,
                 steps=[('Read', {'file_path': f'f{n}'}, 'x') for n in range(6)])
        self.assertEqual(self.warnings(self.view()), [])

    # R6
    def test_r6_an_opus_agent_mostly_reading_could_run_cheaper(self):
        self.add('s1aaaaaa', 'a1', desc='Opus reader', model='claude-opus-5', steps=self.READS)
        self.add('s1aaaaaa', 'a2', desc='Sonnet reader', model='claude-sonnet-5-5', steps=self.READS)
        out = self.view()
        cheaper = [l for l in out.splitlines() if l.startswith('Cheaper:')]
        self.assertEqual(len(cheaper), 1)
        self.assertIn('Opus reader', cheaper[0])

    def test_r6_opus_reviewers_and_researchers_reading_is_policy_not_waste(self):
        self.add('s1aaaaaa', 'a1', kind='review-worker', desc='Check the diff', model='claude-opus-5', steps=self.READS)
        self.add('s1aaaaaa', 'a2', kind='worker-opus', desc='Review the plan', model='claude-opus-5', steps=self.READS)
        self.add('s1aaaaaa', 'a3', kind='security-worker', desc='Audit auth', model='claude-opus-5', steps=self.READS)
        self.add('s1aaaaaa', 'a4', kind='review-worker', desc='Verify claims', model='claude-opus-5', steps=self.READS)
        self.assertNotIn('Cheaper:', self.view())

    def test_r6_an_opus_agent_that_edits_is_left_alone(self):
        steps = self.READS[:4] + [('Edit', {'file_path': f'f{i}', 'old_string': 'a', 'new_string': str(i)}, 'ok') for i in range(8)]
        self.add('s1aaaaaa', 'a1', desc='Opus builder', model='claude-opus-5', steps=steps)
        self.assertNotIn('Cheaper:', self.view())

    def test_r6_the_full_test_suite_more_than_three_times(self):
        suite = ('Bash', {'command': 'cd /x && python3 /work/tests.py 2>&1 | tail -5'}, 'OK')
        edit = lambda n: ('Edit', {'file_path': 'a.py', 'old_string': 'a', 'new_string': str(n)}, 'ok')
        steps = [suite, edit(1), suite, edit(2), suite, edit(3), suite]
        self.add('s1aaaaaa', 'a1', desc='Tester', steps=steps)
        self.add('s1aaaaaa', 'a2', desc='Careful', steps=steps[:-1])   # three runs
        self.add('s1aaaaaa', 'a3', desc='Picky', steps=[('Bash', {'command': f'python3 tests.py Route.test_{n}'}, 'OK') if n % 2 else edit(n)
                                                       for n in range(1, 12)])
        cut = [l for l in self.view().splitlines() if l.startswith('Cut:')]
        self.assertEqual(len(cut), 1)
        self.assertIn('Tester', cut[0])
        self.assertIn('4 times', cut[0])

    def test_r6_an_agent_whose_chat_is_closed(self):
        self.add('s1aaaaaa', 'a1', desc='Orphan', quiet=12 * 60, age=2400, main=False, steps=[('Read', {'file_path': 'x'}, 'ok')])
        self.main_chat('s1aaaaaa', quiet=45 * 60)
        self.add('s2bbbbbb', 'a2', desc='Attended', quiet=12 * 60, age=2400, main=False, steps=[('Read', {'file_path': 'x'}, 'ok')])
        self.main_chat('s2bbbbbb', quiet=60)
        cut = [l for l in self.view().splitlines() if l.startswith('Cut:')]
        self.assertEqual(len(cut), 1)
        self.assertIn('Orphan', cut[0])
        self.assertIn('chat is closed', cut[0])

    def test_r6_at_most_three_suggestions(self):
        for n in range(5):
            self.add('s1aaaaaa', f'a{n}', desc=f'Reader {n}', model='claude-opus-5', steps=self.READS)
        out = self.view()
        self.assertEqual(len([l for l in out.splitlines() if l.startswith(('Cut:', 'Cheaper:'))]), 3)

    # R7
    def test_r7_no_warnings_section_when_nothing_is_wrong(self):
        self.add('s1aaaaaa', 'a1', steps=[('Read', {'file_path': 'x'}, 'ok'), ('Edit', {'file_path': 'x', 'old_string': 'a', 'new_string': 'b'}, 'ok')])
        out = self.view()
        self.assertNotIn('Warnings', out)
        self.assertEqual(self.warnings(out), [])
        self.assertIn('Fix the lock', out)

    def test_r7_warnings_get_their_own_section_when_there_are_some(self):
        self.add('s1aaaaaa', 'a1', quiet=11 * 60, age=1800, steps=[('Read', {'file_path': 'x'}, 'ok')])
        self.assertIn('Warnings', self.view())

    # reaching the user, and read-only
    def prompt(self, text):
        return route.decide({'hook_event_name': 'UserPromptSubmit', 'session_id': 'chat', 'prompt': text})

    def test_typed_agentview_is_answered_by_the_hook_without_the_model(self):
        self.add('s1aaaaaa', 'a1', steps=[('Read', {'file_path': 'x'}, 'ok')])
        with unittest.mock.patch.object(agentview, 'PROJECTS', self.projects):
            out = self.prompt('/agentview')
        self.assertEqual(out['decision'], 'block')   # the prompt never reaches the model
        self.assertIn('Fix the lock', out['reason'])
        self.assertEqual(out['reason'].splitlines()[0], 'Your /agentview screen:')
        self.assertIn('all 1/36', out['reason'].splitlines()[1])
        for other in ('/agentviewer', 'go on', 'what does /agentview do'):
            self.assertNotEqual((self.prompt(other) or {}).get('decision'), 'block', other)

    def test_the_main_chats_tool_limit_is_unchanged(self):
        out = route.decide(pre('Bash', 'chat', tool_input={'command': 'python3 agentview.py'}))
        self.assertEqual(out['hookSpecificOutput']['permissionDecision'], 'deny')

    def test_the_script_prints_the_screen_and_changes_nothing(self):
        self.add('s1aaaaaa', 'a1', steps=[('Read', {'file_path': 'x'}, 'ok')])
        def tree():
            return {os.path.join(d, f): os.stat(os.path.join(d, f)).st_mtime_ns for root in (self.state, self.cfg)
                    for d, _, names in os.walk(root) for f in names}
        before = tree()
        env = dict(os.environ, CLAUDE_GUARD_STATE=self.state, CLAUDE_CONFIG_DIR=self.cfg, CLAUDE_GUARD_PS=os.devnull)
        done = subprocess.run([sys.executable, os.path.join(HERE, 'agentview.py')], env=env, capture_output=True, text=True,
                              cwd=TMP, timeout=20)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('Fix the lock', done.stdout)
        self.assertEqual(tree(), before)
        self.assertEqual(done.stderr, '')

    def test_a_broken_transcript_does_not_break_the_screen(self):
        self.add('s1aaaaaa', 'a1', steps=[('Read', {'file_path': 'x'}, 'ok')])
        with open(os.path.join(self.proj, 's1aaaaaa', 'subagents', 'agent-a1.jsonl'), 'a') as f:
            f.write('{"type": "assistant", "message": \nnot json at all\n')
        self.assertIn('Fix the lock', self.view())

    # /pause (docs/specs/pause.md R5)
    def test_paused_shows_on_top_without_idle_or_blocked_warnings(self):
        self.add('s1aaaaaa', 'a1', quiet=20 * 60, age=1800, steps=[('Bash', {'command': 'make'}, None)])   # would be blocked
        self.add('s2bbbbbb', 'b1', quiet=15 * 60, age=1800, steps=[('Read', {'file_path': 'x'}, 'ok')], desc='Fix the menu')
        self.assertEqual(len(self.warnings(self.view())), 2)
        pause.pause(now=self.now - 12 * 60, state=self.state)
        out = self.view()
        self.assertEqual(out.splitlines()[0], f'PAUSED by you since {agentview.clock(self.now - 12 * 60)} (12 min). Type /unpause to continue.')
        self.assertEqual(self.warnings(out), [])   # every held agent would look idle or blocked
        self.assertIn('Fix the lock', out)
        self.assertIn('all 2/36', out.splitlines()[1])

    # usage hold (docs/specs/usage-hold.md R8)
    def test_a_usage_hold_shows_its_reason_and_release_time(self):
        self.add('s1aaaaaa', 'a1', quiet=20 * 60, age=1800, steps=[('Bash', {'command': 'make'}, None)])
        until = self.now + 1800
        with open(pause.flag_path(self.state), 'w') as f:
            json.dump({'since': self.now - 600, 'reason': 'usage', 'until': until}, f)
        out = self.view()
        self.assertEqual(out.splitlines()[0], f'PAUSED at 95% usage until {agentview.clock(until)}. It lifts by itself then, '
                                              'or type /unpause.')
        self.assertEqual(self.warnings(out), [])
        with open(pause.flag_path(self.state), 'w') as f:   # written before the usage hold: a user hold
            json.dump({'since': self.now - 60}, f)
        self.assertTrue(self.view().startswith('PAUSED by you since'))
        with open(pause.flag_path(self.state), 'w') as f:   # past its release time: nothing is held
            json.dump({'since': self.now - 600, 'reason': 'usage', 'until': self.now - 1}, f)
        self.assertNotIn('PAUSED', self.view())

    def test_a_long_pause_keeps_held_agents_on_the_screen(self):
        self.add('s1aaaaaa', 'a1', age=3 * 3600, quiet=2 * 3600, steps=[('Read', {'file_path': 'x'}, 'ok')])
        path = os.path.join(self.state, 'spawns-s1aaaaaa.json')
        os.utime(path, (self.now - 2 * 3600, self.now - 2 * 3600))
        self.assertNotIn('Fix the lock', self.view())   # not paused, it is past the router's hour
        pause.pause(now=self.now - 2 * 3600 - 60, state=self.state)   # paused 59 min after it started
        self.assertIn('Fix the lock', self.view())
