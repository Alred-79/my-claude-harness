"""What /agentview says was used."""
import json, os, re, signal, subprocess, sys, tempfile, time, unittest, unittest.mock
from testkit import HERE, TMP, shown, usage, agentview
import test_agentview


class AgentViewUsed(unittest.TestCase):
    """/agentview's "Used most" section, on made-up transcripts written in the key order the real ones have."""
    iso, prompt = test_agentview.AgentView.iso, test_agentview.AgentView.prompt
    MILLION = 1_000_000

    def setUp(self):
        test_agentview.AgentView.setUp(self)

    def view(self):
        return agentview.screen(now=self.now, state=self.state, projects=self.projects)

    def reading(self, session=None, week=None, at=None):
        """The cached reading: (percent, seconds to the reset) for each window."""
        found = {k: {'pct': v[0], 'resets_at': self.now + v[1]} for k, v in (('session', session), ('week', week)) if v}
        with open(os.path.join(self.state, 'usage.json'), 'w') as f:
            json.dump({**found, 'at': self.now if at is None else at}, f)

    def line(self, mid, ago, model='claude-opus-5-6', content=(), top=None, compact=True, **usage):
        usage = {'input_tokens': 0, 'cache_creation_input_tokens': 0, 'cache_read_input_tokens': 0, 'output_tokens': 0, **usage}
        entry = {'parentUuid': None, 'isSidechain': True, 'message': {
            'model': model, 'id': mid, 'type': 'message', 'role': 'assistant', 'content': list(content), 'stop_details': None,
            'usage': usage, 'context_management': None}, 'requestId': 'r', 'type': 'assistant', 'timestamp': self.iso(ago),
            'cwd': '/work/shop', **(top or {})}
        return json.dumps(entry, separators=(',', ':') if compact else None)

    def out(self, mid, ago, millions, **kw):
        """One message of this many million output tokens."""
        return self.line(mid, ago, output_tokens=int(millions * self.MILLION), **kw)

    def write(self, path, lines, quiet=0):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as f:
            f.write(''.join(l + '\n' for l in lines))
        os.utime(path, (self.now - quiet, self.now - quiet))
        return path

    def chat(self, sid, lines, quiet=0):
        first = json.dumps({'type': 'user', 'timestamp': self.iso(9000), 'cwd': '/work/shop', 'message': {'role': 'user', 'content': 'hi'}})
        return self.write(os.path.join(self.proj, f'{sid}.jsonl'), [first, *lines], quiet)

    def agent(self, aid, lines, desc='A job', kind='worker-sonnet', parent=None, quiet=0, sid='s1aaaaaa', folder='', **meta):
        base = os.path.join(self.proj, sid, 'subagents', folder, f'agent-{aid}')
        self.write(base + '.jsonl', lines, quiet)
        with open(base + '.meta.json', 'w') as f:
            json.dump({'agentType': kind, 'description': desc, **({'parentAgentId': parent} if parent else {}), **meta}, f)
        return base + '.jsonl'

    def used(self, out=None, week=False):
        """The lines of the section, its first line included."""
        out = agentview.screen(now=self.now, state=self.state, projects=self.projects, week=week) if out is None else out
        lines = out.splitlines()
        at = next((i for i, l in enumerate(lines) if l.startswith('Used most')), None)
        return [] if at is None else lines[at:]

    def rows(self, lines):
        """{what: (share, tokens, model, the part it is in, indent)}"""
        found, part = {}, None
        for l in lines:
            if l in ('running now', 'finished, stopped or idle'):
                part = l.split(',')[0]
            m = re.match(r'^ +(<?\d+)% +(\S+)  (\S*) +(.*?)(?:  +\d\S*)?$', l)
            if m:
                what = m[4].split('  ')[-1].strip()
                self.assertNotIn(what, found)
                found[what] = (int(m[1].strip('<')), m[2], m[3], part, len(l[25:]) - len(l[25:].lstrip()))
        return found

    # R8
    def test_r8_ended_stopped_and_idle_agents_stay_in_the_second_part(self):
        self.agent('a1', [self.out('m1', 60, 4)], 'Still going')
        self.agent('a2', [self.out('m2', 120, 3)], 'Reported', finished=True, quiet=120)
        self.agent('a3', [self.out('m3', 120, 2)], 'Was stopped', stoppedByUser=True, quiet=180)
        self.agent('a4', [self.out('m4', 7200, 1)], 'Went quiet', quiet=7200)
        lines = self.used()
        self.assertEqual({k: v[3] for k, v in self.rows(lines).items()},
                         {'Still going': 'running now', 'Reported': 'finished', 'Was stopped': 'finished', 'Went quiet': 'finished'})
        self.assertRegex('\n'.join(lines), r'Reported +2m\n.*Was stopped +3m\n.*Went quiet +2h00')
        self.assertNotRegex(next(l for l in lines if 'Still going' in l), r'going +\d')

    def test_r8_a_quiet_parent_of_a_running_agent_is_running(self):
        self.agent('o1', [self.out('m1', 1200, 1)], 'Boss', 'orchestrator', quiet=1200)
        self.agent('a1', [self.out('m2', 30, 1)], 'Helper', parent='o1')
        self.assertEqual({v[3] for v in self.rows(self.used()).values()}, {'running now'})

    def test_r8_ended_agents_of_a_running_row_stand_in_the_second_part_under_its_name(self):
        self.agent('o1', [self.out('m1', 60, 4)], 'Boss', 'orchestrator')
        self.agent('a1', [self.out('m2', 60, 3)], 'Helper', parent='o1')
        self.agent('a2', [self.out('m3', 300, 2)], 'Reported', parent='o1', finished=True, quiet=300)
        self.agent('a3', [self.out('m4', 900, 1)], 'Went quiet', parent='a1', quiet=900)
        self.agent('b1', [self.out('m5', 1200, 6)], 'Over', 'orchestrator', quiet=1200)
        self.agent('b2', [self.out('m6', 1200, 4)], 'Over too', parent='b1', quiet=1200)
        lines = self.used()
        rows = self.rows(lines)   # which fails on a row listed twice
        self.assertEqual({k: v[3] for k, v in rows.items()},
                         {'Boss': 'running now', 'Helper': 'running now', 'Reported': 'finished', 'Went quiet': 'finished',
                          'Over': 'finished', 'Over too': 'finished'})
        self.assertEqual((rows['Boss'][:2], rows['Reported'][0], rows['Over'][0]), ((50, '10.0M'), 10, 50))
        at = next(i for i, l in enumerate(lines) if l.strip() == 'under Boss, still running, counted above')
        self.assertGreater(at, next(i for i, l in enumerate(lines) if 'Over too' in l))
        self.assertRegex('\n'.join(lines[at + 1:]), r'^.* 10% .*Reported +5m\n.* 5% .*Went quiet +15m$')
        self.assertEqual([rows[k][4] for k in ('Reported', 'Went quiet', 'Over too')], [2, 2, 2])
        self.assertEqual(sum('counted above' in l for l in lines), 1)

    def test_r8_the_line_that_names_a_running_row_keeps_the_screen_narrow(self):
        self.agent('o1', [self.out('m1', 60, 1)], 'Boss ' + 'x' * 90, 'orchestrator')
        self.agent('a1', [self.out('m2', 900, 1)], 'Job', parent='o1', quiet=900)
        lines = self.used()
        self.assertTrue(any('counted above' in l for l in lines))
        self.assertLessEqual(max(map(len, lines)), 100)

    def test_r8_an_ended_agent_keeps_its_own_agents_under_it(self):
        self.agent('o1', [self.out('m1', 60, 5)], 'Boss', 'orchestrator')
        self.agent('a1', [self.out('m2', 900, 3)], 'Middle', parent='o1', quiet=900)
        self.agent('a2', [self.out('m3', 900, 2)], 'Deep', parent='a1', quiet=900)
        rows = self.rows(self.used())
        self.assertEqual([(rows[k][3], rows[k][4]) for k in ('Middle', 'Deep')], [('finished', 2), ('finished', 4)])

    def test_r8_at_most_ten_rows_and_the_rest_in_the_last_line(self):
        for i in range(15):
            self.agent(f'a{i}', [self.out(f'm{i}', 60, 1 + i)], f'Job {i:02}', quiet=0 if i % 2 else 3600)
        lines = self.used()
        rows = self.rows(lines)
        self.assertEqual(len(rows), 11, lines)
        self.assertIn('everything not listed', lines[-1])
        self.assertEqual(rows['everything not listed'][1], '15.0M')   # the five smallest, 1 to 5
        self.assertEqual([k for k in rows if k.startswith('Job')], [f'Job {i:02}' for i in (13, 11, 9, 7, 5, 14, 12, 10, 8, 6)])

    # R9
    def test_r9_descendants_counted_once(self):
        self.chat('s1aaaaaa', [self.out('m0', 60, 1)])
        self.agent('o1', [self.out('m1', 60, 1)], 'Boss', 'orchestrator')
        self.agent('a1', [self.out('m2', 60, 3)], 'Helper', parent='o1')
        self.agent('a2', [self.out('m3', 60, 2)], 'Deep', parent='a1')
        self.agent('a3', [self.out('m4', 60, 1)], 'Deepest', parent='a2')
        self.agent('b1', [self.out('m5', 60, 2)], 'Alone')
        rows = self.rows(self.used())
        self.assertEqual({k: v[:2] for k, v in rows.items()},
                         {'Boss': (70, '7.0M'), 'Helper': (60, '6.0M'), 'Deep': (30, '3.0M'), 'Deepest': (10, '1.0M'),
                          'Alone': (20, '2.0M'), 'shop#s1aa': (10, '1.0M')})   # nothing is left for a last line
        self.assertEqual([rows[k][4] for k in ('Boss', 'Helper', 'Deep')], [0, 2, 4])

    def test_r9_shares_of_top_rows_and_the_last_line_add_up_to_100(self):
        for i in range(13):
            self.agent(f'a{i}', [self.out(f'm{i}', 60, 1)], f'Job {i:02}')
            self.agent(f'c{i}', [self.out(f'n{i}', 60, .1)], f'Child {i:02}', parent=f'a{i}')
        rows = self.rows(self.used())
        self.assertEqual(sum(v[0] for v in rows.values() if v[4] == 0), 100, rows)

    def test_r9_one_big_family_does_not_push_out_the_other_rows(self):
        self.agent('o1', [self.out('m', 60, 1)], 'Boss', 'orchestrator')
        for i in range(12):
            self.agent(f'a{i}', [self.out(f'm{i}', 60, 5 + i)], f'Child {i:02}', parent='o1')
        self.agent('b1', [self.out('mb', 60, 1)], 'Alone')
        rows = self.rows(self.used())
        self.assertIn('Alone', rows)
        self.assertEqual([k for k in rows if k.startswith('Child')], ['Child 11', 'Child 10', 'Child 09'])

    def test_r9_ten_big_orchestrators_still_name_their_agents(self):
        for i in range(12):
            self.agent(f'o{i}', [self.out(f'm{i}', 60, 5)], f'Boss {i:02}', 'orchestrator')
            for k, millions in enumerate((3, 2, 2, 1.8, .5)):
                self.agent(f'c{i}x{k}', [self.out(f'n{i}x{k}', 60, millions)], f'Child {i:02} {k}', parent=f'o{i}')
        lines = self.used()   # of 171.6M, so 1% is 1.7M
        rows = self.rows(lines)
        self.assertEqual(sum(k.startswith('Boss') for k in rows), 10)
        self.assertEqual([k[-1] for k in rows if k.startswith('Child')], ['0', '1', '2'] * 10)
        self.assertEqual(sum(v[0] for v in rows.values() if v[4] == 0), 100, rows)

    def test_r9_an_agent_under_one_percent_is_not_named(self):
        self.agent('o1', [self.out('m1', 60, 97.2)], 'Boss', 'orchestrator')
        self.agent('a1', [self.out('m2', 60, 1.9)], 'Enough', parent='o1')
        self.agent('a2', [self.out('m3', 60, .9)], 'Too little', parent='o1')
        self.assertEqual({k: v[0] for k, v in self.rows(self.used()).items()}, {'Boss': 100, 'Enough': 2})

    def test_r9_a_handoff_chain_is_separate_rows(self):
        self.agent('o1', [self.out('m1', 4000, 1)], 'Rebuild', 'orchestrator', finished=True, quiet=4000)
        self.agent('o2', [self.out('m2', 60, 3)], 'Rebuild, part 2', 'orchestrator')
        rows = self.rows(self.used())
        self.assertEqual((rows['Rebuild'][0], rows['Rebuild, part 2'][0]), (25, 75))

    def test_r9_agents_of_a_workflow_and_a_circle_of_parents_count_once(self):
        self.agent('w1', [self.out('m1', 60, 2)], 'Flow step', folder='workflows/wf_1')
        self.agent('w2', [self.out('m2', 60, 1)], 'Under it', parent='w1')
        self.agent('x1', [self.out('m3', 60, 1)], 'Loop one', parent='x2')
        self.agent('x2', [self.out('m4', 60, 1)], 'Loop two', parent='x1')
        rows = self.rows(self.used())
        self.assertEqual((rows['Flow step'][0], rows['Under it'][4]), (60, 2))
        self.assertEqual(sum(v[0] for v in rows.values() if v[4] == 0), 100, rows)

    def test_r9_agents_of_two_workflows_with_the_same_id_both_count(self):
        for n in (1, 2):
            self.agent('w1', [self.out(f'm{n}', 60, n)], f'Step of {n}', folder=f'workflows/wf_{n}')
            self.agent(f'w{n + 1}', [self.out(f'n{n}', 60, 1)], f'Under {n}', parent='w1', folder=f'workflows/wf_{n}')
        rows = self.rows(self.used())
        self.assertEqual({k: v[1] for k, v in rows.items()}, {'Step of 1': '2.0M', 'Step of 2': '3.0M', 'Under 1': '1.0M', 'Under 2': '1.0M'})
        self.assertEqual([rows[f'Under {n}'][4] for n in (1, 2)], [2, 2])

    # R10
    def test_r10_the_lines_of_one_message_count_once_at_their_largest(self):
        steps = [self.line('m1', 60 - i, input_tokens=100_000, output_tokens=n) for i, n in enumerate((3, 700_000, 900_000))]
        self.agent('a1', steps, 'Streams')
        self.agent('a2', [self.out('m2', 60, 1)], 'Once')
        self.assertEqual(self.rows(self.used())['Streams'][1], '1.0M')

    def test_r10_a_message_copied_into_other_files_counts_once_in_the_first_file(self):
        self.agent('a1', [self.out('m1', 60, 2)], 'First', sid='s1aaaaaa', quiet=1)   # macOS moves the created time back to it
        time.sleep(0.02)   # the file made first gets the credit
        self.agent('a1', [self.out('m1', 60, 2), self.out('m2', 50, 1)], 'Second', sid='s0bbbbbb')
        self.chat('s2cccccc', [self.out('m3', 60, 1, top={'forkedFrom': {'sessionId': 'x'}})], quiet=1)
        time.sleep(0.02)
        self.chat('s3dddddd', [self.out('m3', 60, 1)])   # not marked as a fork, so it wins over the older file
        for _ in range(2):
            self.assertEqual({k: v[1] for k, v in self.rows(self.used()).items()},
                             {'First': '2.0M', 'Second': '1.0M', 'shop#s3dd': '1.0M'})

    def test_r10_zeroed_counts_are_read_from_the_iterations(self):
        parts = [{'type': 'message', 'input_tokens': 100_000, 'output_tokens': 400_000, 'cache_read_input_tokens': 0,
                  'cache_creation_input_tokens': 500_000,
                  'cache_creation': {'ephemeral_5m_input_tokens': 0, 'ephemeral_1h_input_tokens': 500_000}}] * 2
        self.agent('a1', [self.line('m1', 60, iterations=parts)], 'Zeroed')
        self.assertEqual(self.rows(self.used())['Zeroed'][1], '2.0M')

    def test_r10_each_kind_of_token_has_its_own_weight(self):
        m = self.MILLION
        kinds = {'Input': dict(input_tokens=m), 'Write short': dict(cache_creation_input_tokens=m),
                 'Write long': dict(cache_creation_input_tokens=m, cache_creation={'ephemeral_5m_input_tokens': 0, 'ephemeral_1h_input_tokens': m}),
                 'Read': dict(cache_read_input_tokens=m), 'Output': dict(output_tokens=m)}
        weigh = lambda model, **usage: agentview.weight(model, *agentview.counts(usage))
        for model, prices in (('claude-opus-5-6', (4, 5, 8, .2, 20)), ('claude-fable-5-1', (10, 12.5, 20, .25, 50)),
                              ('claude-haiku-4-5-20251001', (1, 1.25, 2, .1, 5)), ('claude-opus-4-20250514', (15, 18.75, 30, 1.5, 75)),
                              ('claude-sonnet-5-5[1m]', (2, 2.5, 4, .1, 10)), ('claude-haiku-5-5', (.5, .625, 1, .05, .5))):
            with self.subTest(model):   # the output of haiku-5-5 has a short prompt, so the low price
                self.assertEqual([round(weigh(model, **u) / m, 6) for u in kinds.values()], list(prices))
        self.assertAlmostEqual(weigh('claude-opus-5-6', output_tokens=m, speed='fast', inference_geo='us') / m, 44)
        for i, (desc, usage) in enumerate(kinds.items()):
            self.agent(f'a{i}', [self.line(f'm{i}', 60, **usage)], desc)
        self.assertEqual({k: v[0] for k, v in self.rows(self.used()).items()},   # of 37.2
                         {'Output': 54, 'Write long': 21, 'Write short': 13, 'Input': 11, 'Read': 1})

    def test_r10_a_model_without_a_price_gets_its_familys_newest_or_the_fallback_and_is_named(self):
        def price(model):
            return agentview.PRICES[agentview.price(model)[0]]
        self.assertEqual(price('claude-sonnet-9-1'), agentview.PRICES['sonnet-5-6'])
        self.assertEqual(price('claude-opus-4-9'), agentview.PRICES['opus-5-6'])   # not the old opus-4
        for odd in ('other-model', '', None, 7):
            self.assertEqual(price(odd), agentview.PRICES[agentview.FALLBACK])
        self.agent('a1', [self.out('m1', 60, 1, model='claude-sonnet-9-1')], 'New one')
        self.agent('a2', [self.out('m2', 60, 1, model='oth\x1ber')], 'Odd one')
        text = '\n'.join(self.used())
        self.assertIn('No listed price for claude-sonnet-9-1, counted as sonnet-5-6.', text)
        self.assertIn(f'No listed price for oth?er, counted as {agentview.FALLBACK}.', text)

    def test_r10_look_alikes_in_text_and_tool_input_do_not_count(self):
        fake = {'usage': {'input_tokens': 9 * self.MILLION, 'output_tokens': 9 * self.MILLION}}
        content = [{'type': 'text', 'text': 'x "usage":{"output_tokens":9000000} ' + json.dumps(fake, separators=(',', ':'))},
                   {'type': 'tool_use', 'id': 't', 'name': 'n', 'input': {'message': {'model': 'm', 'id': 'q', **fake}, **fake}}]
        for compact in (True, False):
            self.agent('a1', [self.out('m1', 60, 1, content=content, compact=compact),
                              json.dumps({'type': 'user', 'timestamp': self.iso(50), 'toolUseResult': fake,
                                          'message': {'role': 'user', 'content': [fake]}}, separators=(',', ':'))], 'Careful')
            self.assertEqual({k: v[1] for k, v in self.rows(self.used()).items()}, {'Careful': '1.0M'})

    def test_r10_a_reply_with_its_type_and_time_first_counts(self):
        entry = json.loads(self.out('m1', 60, 1))
        entry = {k: entry[k] for k in ('type', 'timestamp', 'message')}
        self.agent('a1', [json.dumps(entry, separators=(',', ':'))], 'Other order')
        self.assertEqual(self.rows(self.used())['Other order'][1], '1.0M')

    # R11
    def test_r11_only_tokens_inside_the_window_count(self):
        lines = [self.out('m1', 5 * 3600, 5), self.out('m2', 3 * 3600 + 60, 3), self.out('m3', 3 * 3600 - 60, 2), self.out('m4', 60, 1)]
        self.agent('a1', lines, 'Long one')
        self.agent('a2', [self.out('m5', 4 * 3600, 9)], 'Copied history')   # its file is new, its lines are not
        self.reading(session=(23, 2 * 3600), week=(61, 86400))   # so the 5 hours began 3 hours ago
        lines = self.used()
        self.assertEqual(lines[0], 'Used most this 5 hour window (23% used)')
        self.assertEqual({k: v[1] for k, v in self.rows(lines).items()}, {'Long one': '3.0M'})
        lines = self.used(week=True)
        self.assertEqual(lines[0], 'Used most this weekly window (61% used)')
        self.assertEqual({k: v[1] for k, v in self.rows(lines).items()}, {'Long one': '11.0M', 'Copied history': '9.0M'})

    def test_r11_without_a_usable_reading_it_covers_the_last_hours_and_says_so(self):
        self.agent('a1', [self.out('m1', 6 * 3600, 4), self.out('m2', 4 * 3600, 1)], 'Long one')
        for name, make in (('none', lambda: None), ('passed', lambda: self.reading(session=(23, -60), week=(61, -60))),
                           ('no reset', lambda: self.reading()), ('nonsense', lambda: self.reading(session=(23, 9e9), week=(61, 9e9)))):
            with self.subTest(name):
                make()
                self.assertEqual(self.used()[0], 'Used most in the last 5 hours (?% used, no current reading of the limit)')
                self.assertEqual(self.rows(self.used())['Long one'][1], '1.0M')
                self.assertEqual(self.used(week=True)[0], 'Used most in the last 7 days (?% used, no current reading of the limit)')
                self.assertEqual(self.rows(self.used(week=True))['Long one'][1], '5.0M')
        self.reading(session=(23, 1800), at=self.now - 3600)   # an old reading still knows the reset, not the percent
        self.assertEqual(self.used()[0], 'Used most this 5 hour window (?% used)')

    def test_r11_a_percent_without_a_reset_time_is_kept(self):
        self.agent('a1', [self.out('m1', 6 * 3600, 4), self.out('m2', 4 * 3600, 1)], 'Long one')
        window = {'pct': 46.0, 'resets_at': None}
        for at, said in ((self.now, '46% used, reset time unknown'), (self.now - 90000, '?% used, no current reading of the limit')):
            with open(os.path.join(self.state, 'usage.json'), 'w') as f:
                json.dump({'session': window, 'week': window, 'at': at}, f)
            for week, last, tokens in ((False, '5 hours', '1.0M'), (True, '7 days', '5.0M')):
                lines = self.used(week=week)
                self.assertEqual(lines[0], f'Used most in the last {last} ({said})')
                self.assertEqual(self.rows(lines)['Long one'][1], tokens)

    def test_r11_one_line_out_of_order_hides_no_newer_ones(self):
        lines = [self.out('m1', 90, 2), self.out('m2', 9 * 3600, 5), self.out('m3', 60, 1)]
        self.agent('a1', lines, 'Mixed')
        self.assertEqual(self.rows(self.used())['Mixed'][1], '3.0M')

    def test_r11_a_reply_dated_in_the_future_is_not_counted_and_is_said(self):
        self.agent('a1', [self.out('m1', 60, 1), self.out('m2', -7200, 5)], 'Ahead')
        lines = self.used()
        self.assertEqual(self.rows(lines)['Ahead'][1], '1.0M')
        self.assertIn('Could not read: 1 damaged line.', lines)

    # R12
    DEEP = '[' * 200_000 + ']' * 200_000

    def test_r12_one_bad_line_in_a_running_or_ended_log_leaves_the_rest_of_the_screen(self):
        for name, bad, said in (
                ('list', '[1]', 'Could not read: 3 damaged lines.'), ('number', '5', 'Could not read: 3 damaged lines.'),
                ('deep', self.DEEP, 'Could not read: 3 damaged lines.'),
                ('deep reply', '{"type":"assistant","message":{"content":%s}}' % self.DEEP, '! could not read  Broken  1 damaged line'),
                ('huge count', self.line('mx', 50, input_tokens=10 ** 400), 'Could not read: 3 damaged lines.'),
                ('odd ids', self.line(['m'], 50, content=[{'type': 'tool_use', 'id': ['t'], 'name': ['n'], 'input': {}}]), 'Used most')):
            with self.subTest(name):
                for aid in ('a1', 'a2'):
                    test_agentview.AgentView.log(self, 's1aaaaaa', aid, kind='worker-sonnet')
                self.agent('a2', [self.out('ma2', 60, 1)], 'Good')
                self.agent('a1', [bad, self.out('ma1', 60, 1)], 'Broken')
                self.agent('a3', [bad, self.out('ma3', 60, 1)], 'Past run', finished=True)
                self.agent('a4', [bad, self.out('ma4', 60, 1)], 'Past boss', 'orchestrator', finished=True)
                out = self.view()
                self.assertRegex(out, r'worker +Broken +opus')
                self.assertRegex(out, r'worker +Good +opus')
                self.assertIn(said, out)
                self.assertEqual({k: v[1] for k, v in self.rows(self.used(out)).items()},
                                 dict.fromkeys(('Broken', 'Good', 'Past run', 'Past boss'), '1.0M'))
                os.remove(os.path.join(self.state, 'spawns-s1aaaaaa.json'))

    def test_r12_a_record_of_any_shape_leaves_the_rest_of_the_screen(self):
        for bad in ('{"a":' + self.DEEP + '}', '[1]', '{"agentType": [1], "description": {"a": 1}, "parentAgentId": [2], "model": 5}'):
            with self.subTest(bad[:20]):
                for aid, desc in (('a1', 'Broken'), ('a2', 'Good')):
                    test_agentview.AgentView.log(self, 's1aaaaaa', aid, kind='worker-sonnet')
                    self.agent(aid, [self.out(f'm{aid}', 60, 1)], desc)
                with open(os.path.join(self.proj, 's1aaaaaa', 'subagents', 'agent-a1.meta.json'), 'w') as f:
                    f.write(bad)
                out = self.view()
                self.assertRegex(out, r'worker +Good +opus')
                lines = self.used(out)
                self.assertEqual({k: v[0] for k, v in self.rows(lines).items()}, {'Good': 50, 'no description': 50})
                self.assertIn('Could not read: 1 agent record.', lines)
                os.remove(os.path.join(self.state, 'spawns-s1aaaaaa.json'))

    def test_r12_a_pipe_named_like_a_log_or_record_never_hangs(self):
        self.agent('a1', [self.out('m1', 60, 1)], 'Good')
        for aid, kind in (('p1', 'orchestrator'), ('p2', 'worker-sonnet')):
            path = self.agent(aid, [], 'Pipe', kind, finished=True)
            os.remove(path)
            os.mkfifo(path)
        meta = self.agent('p3', [self.out('m2', 60, 1)], 'x')[:-len('.jsonl')] + '.meta.json'
        os.remove(meta)
        os.mkfifo(meta)
        os.mkfifo(os.path.join(self.proj, 's9pipe.jsonl'))
        env = dict(os.environ, CLAUDE_GUARD_STATE=self.state, CLAUDE_CONFIG_DIR=self.cfg, CLAUDE_GUARD_PS=os.devnull)
        done = subprocess.run([sys.executable, os.path.join(HERE, 'agentview.py')], env=env, capture_output=True, text=True, cwd=TMP, timeout=10)
        self.assertEqual(self.rows(self.used(done.stdout)).keys(), {'Good', 'no description'})
        self.assertIn('Could not read: 3 transcripts, 1 agent record.', done.stdout)

    def test_r12_agents_with_no_saved_transcript_are_told_apart_from_damage(self):
        self.agent('a1', [self.out('m1', 60, 1)], 'Job')
        for i in range(3):
            os.remove(self.agent(f'n{i}', [], 'Never saved'))
        lines = self.used()
        self.assertIn('Not counted: 3 agents with no saved transcript.', lines)
        self.assertNotIn('Could not read', '\n'.join(lines))

    def test_r12_a_config_folder_with_brackets_shows_the_section(self):
        self.projects = os.path.join(self.cfg, 'set[1]', 'projects')
        self.proj = os.path.join(self.projects, '-work-app')
        self.chat('s1aaaaaa', [self.out('m0', 60, 1)])
        self.agent('a1', [self.out('m1', 60, 1)], 'Job')
        self.assertEqual(set(self.rows(self.used())), {'Job', 'shop#s1aa'})

    def test_r12_damaged_and_missing_files_are_said_and_the_rest_counts(self):
        whole = self.out('m1', 60, 1)
        self.agent('a1', [whole, self.out('m2', 50, 9)[:-40], '{"half": ', self.out('m3', 40, 1), whole[:200]], 'Damaged')
        self.agent('a2', [self.out('m4', 60, 1)], 'No record')
        os.remove(os.path.join(self.proj, 's1aaaaaa', 'subagents', 'agent-a2.meta.json'))
        self.agent('a3', [self.out('m5', 60, 1)], 'Broken record')
        with open(os.path.join(self.proj, 's1aaaaaa', 'subagents', 'agent-a3.meta.json'), 'w') as f:
            f.write('{"agentType": ')
        os.remove(self.agent('a4', [], 'Lost'))
        os.makedirs(self.agent('a5', [], 'Lost')[:-len('a5.jsonl')] + 'a6.jsonl')
        lines = self.used()
        self.assertIn('Could not read: 1 transcript, 3 damaged lines, 2 agent records.', lines)
        self.assertIn('Not counted: 1 agent with no saved transcript.', lines)
        self.assertEqual(self.rows([l for l in lines if 'Damaged' in l])['Damaged'][1], '2.0M')
        self.assertEqual(sum('no description' in l for l in lines), 2, lines)

    def test_r12_odd_values_and_an_error_never_stop_the_screen(self):
        self.agent('a1', [self.line('m1', 60, input_tokens='x', output_tokens=None, cache_creation=[1], iterations=[3, {'output_tokens': -5}]),
                          '[1,"usage",{"usage":{}}]', '{"type":"assistant","message":{"usage":{"output_tokens":5}},"timestamp":7}',
                          self.line(['m'], 50, model=['x'], output_tokens=1000),
                          self.line(None, 40, output_tokens=1000)], 'Odd', kind=None)
        self.assertEqual(self.rows(self.used())['Odd'][1], '2k')
        with unittest.mock.patch.object(agentview, 'scan', side_effect=KeyError('private text')):
            lines = self.used()
        self.assertEqual(lines, ['Used most: could not be read (KeyError).'])

    def test_r12_the_section_works_when_no_extra_process_can_start(self):
        self.agent('a1', [self.out('m1', 60, 1)], 'Job')
        with unittest.mock.patch.object(agentview, 'SERIAL', 0):
            both = [self.used()]
            with unittest.mock.patch('os.fork', side_effect=PermissionError) as fork:
                both.append(self.used())
        fork.assert_called()
        self.assertEqual(both[0], both[1])
        self.assertIn('Job', self.rows(both[0]))

    def lock(self, path, mode=0):
        """Take permissions from a made-up file or folder until the test ends, also when it fails."""
        if not os.geteuid():
            self.skipTest('root reads everything')
        self.addCleanup(os.chmod, path, os.stat(path).st_mode & 0o777)
        os.chmod(path, mode)

    def test_r12_a_missing_projects_folder_is_said(self):
        os.rmdir(self.proj)
        os.rmdir(self.projects)
        out = self.view()
        self.assertIn('No agents running.', out)
        self.assertIn('Could not read: the projects folder (missing), so no chat or agent is counted.', self.used(out))
        self.assertNotIn(self.cfg, out)

    def test_r12_a_folder_that_cannot_be_read_is_said(self):
        one, two, away = 'Could not read: 1 folder (any chats or agents in it left out).', '1 transcript, 1 folder (', '2 transcripts, 1 folder ('
        root = 'Could not read: the projects folder, so no chat or agent is counted.'
        self.chat('s1aaaaaa', [self.out('m0', 60, 1)])
        self.agent('o1', [self.out('m1', 60, 1)], 'Boss', 'orchestrator')
        self.agent('a1', [self.out('m2', 60, 1)], 'Helper', parent='o1')
        self.agent('w1', [self.out('m3', 60, 1)], 'Flow step', folder='workflows/wf_1')
        home, self.proj = self.proj, os.path.join(self.projects, '-work-other')
        self.agent('b1', [self.out('m4', 60, 1)], 'Elsewhere', sid='s2bbbbbb')
        inner = os.path.join(home, 's1aaaaaa', 'subagents')
        every = {'shop#s1aa', 'Boss', 'Helper', 'Flow step', 'Elsewhere'}
        for path, mode, said, left in (   # 0o444 can be listed, but nothing in it can be opened
                (self.projects, 0, root, set()), (self.projects, 0o444, '2 folders (any chats or agents in them left out)', set()),
                (home, 0, one, {'Elsewhere'}), (home, 0o444, two, {'Elsewhere'}),
                (os.path.dirname(inner), 0, one, {'Elsewhere', 'shop#s1aa'}), (os.path.dirname(inner), 0o444, one, {'Elsewhere', 'shop#s1aa'}),
                (inner, 0, one, {'Elsewhere', 'shop#s1aa'}), (inner, 0o444, away, {'Elsewhere', 'shop#s1aa'}),
                (os.path.join(inner, 'workflows'), 0, one, every - {'Flow step'}),
                (os.path.join(inner, 'workflows', 'wf_1'), 0, one, every - {'Flow step'}),
                (os.path.join(inner, 'workflows', 'wf_1'), 0o444, 'Could not read: 1 transcript.', every - {'Flow step'})):
            with self.subTest(f'{os.path.basename(path)} {mode:o}'):
                try:
                    self.lock(path, mode)
                    out = self.view()
                finally:
                    os.chmod(path, 0o755)
                lines = self.used(out)
                self.assertEqual(set(self.rows(lines)), left)
                self.assertIn(said, '\n'.join(lines))
                self.assertEqual(sum('Could not read' in l for l in lines), 1)
                self.assertNotIn(self.cfg, out)
        self.assertNotIn('Could not read', '\n'.join(self.used()))

    def test_r12_a_link_to_a_folder_that_is_gone_is_said(self):
        self.agent('a1', [self.out('m1', 60, 1)], 'Job')
        os.symlink(os.path.join(self.cfg, 'gone'), os.path.join(self.projects, '-work-moved'))
        self.assertIn('Could not read: 1 folder (any chats or agents in it left out).', self.used())

    def test_r12_an_unreadable_agent_under_a_readable_orchestrator_is_said(self):
        self.agent('o1', [self.out('m1', 60, 1)], 'Boss', 'orchestrator')
        self.lock(self.agent('a1', [self.out('m2', 60, 1)], 'Helper', parent='o1'))
        for serial in (agentview.SERIAL, 0):   # 0: read in extra processes
            with self.subTest(serial), unittest.mock.patch.object(agentview, 'SERIAL', serial):
                lines = self.used()
                self.assertEqual({k: v[0] for k, v in self.rows(lines).items()}, {'Boss': 100})
                self.assertIn('Could not read: 1 transcript.', lines)

    def test_r12_an_unreadable_record_of_a_parent_with_no_tokens_in_the_window_is_said(self):
        log = self.agent('o1', [self.out('m1', 9 * 3600, 1)], 'Boss', 'orchestrator', quiet=9 * 3600)
        self.agent('a1', [self.out('m2', 60, 1)], 'Helper', parent='o1')
        self.lock(log[:-len('.jsonl')] + '.meta.json')
        lines = self.used()
        self.assertEqual(set(self.rows(lines)), {'no description', 'Helper'})
        self.assertIn('Could not read: 1 agent record.', lines)

    def test_r12_what_is_normal_is_not_reported(self):
        self.chat('s1aaaaaa', [self.out('m0', 60, 1)])   # a chat that started no agent
        os.makedirs(os.path.join(self.proj, 's1aaaaaa', 'tool-results'))
        os.makedirs(os.path.join(self.proj, 'memory'))
        self.agent('a1', [], 'Wrote nothing', sid='s2bbbbbb')
        for path in (os.path.join(self.projects, 'note.txt'), os.path.join(self.proj, 'note.txt')):
            self.write(path, ['x'])
            self.lock(path)
        lines = self.used()
        self.assertEqual({k: v[0] for k, v in self.rows(lines).items()}, {'shop#s1aa': 100})
        self.assertNotRegex('\n'.join(lines), 'Could not read|Not counted')

    def test_r13_a_reader_that_dies_loses_nothing(self):
        for i in range(12):
            self.agent(f'a{i}', [self.out(f'm{i}', 60, 1)], f'Job {i:02}')
        whole, here, real = self.used(), os.getpid(), agentview.scan

        def scan(path, *a):
            if os.getpid() != here and 'agent-a3' in path:
                os._exit(1)
            return real(path, *a)
        with unittest.mock.patch.object(agentview, 'SERIAL', 0), unittest.mock.patch.object(agentview, 'scan', scan):
            self.assertEqual(self.used(), whole)

    def test_r13_no_reader_outlives_a_killed_command_or_holds_its_output(self):
        for i in range(12):
            self.agent(f'a{i}', [self.out(f'm{i}', 60, 1)], f'Job {i:02}')
        code = ('import os, sys, time, agentview\n'
                'def scan(*a):\n'
                '    open(os.path.join(sys.argv[1], str(os.getpid())), "w").close()\n'
                '    time.sleep(40)\n'
                'agentview.SERIAL, agentview.scan = 0, scan\n'
                'agentview.screen()\n')
        env = dict(os.environ, CLAUDE_GUARD_STATE=self.state, CLAUDE_CONFIG_DIR=self.cfg, CLAUDE_GUARD_PS=os.devnull, PYTHONPATH=HERE)

        def alive(pid):
            try:
                os.kill(pid, 0)
                return True
            except ProcessLookupError:
                return False
        for sign in (signal.SIGTERM, signal.SIGKILL):
            with self.subTest(sign):
                seen = tempfile.mkdtemp(dir=TMP)
                run = subprocess.Popen([sys.executable, '-c', code, seen], env=env, cwd=TMP, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                pids = []
                try:
                    until = time.time() + 15
                    while time.time() < until and len(pids) < min(8, os.cpu_count() or 1):
                        time.sleep(0.05)
                        pids = [int(p) for p in os.listdir(seen)]
                    self.assertTrue(pids)
                    self.assertNotIn(run.pid, pids)
                    run.send_signal(sign)
                    run.communicate(timeout=4)   # raises when something still holds the output
                    until = time.time() + 4
                    while time.time() < until and any(map(alive, pids)):
                        time.sleep(0.05)
                    self.assertEqual([p for p in pids if alive(p)], [])
                finally:
                    for pid in filter(alive, pids):
                        os.kill(pid, signal.SIGKILL)
                    run.kill()
                    run.communicate()

    def test_r12_only_descriptions_and_names_are_shown_and_cleaned(self):
        self.agent('a1', [self.out('m1', 60, 1, content=[{'type': 'text', 'text': 'private words'}])], 'Bad\x1b[2J\nname ' + 'x' * 200, prompt='private words')
        self.agent('a2', [self.out('m2', 60, 1), 'private words "usage":{'], 'Other')
        text = '\n'.join(self.used())
        self.assertIn('Bad?[2J', text)
        self.assertNotIn('private', text)
        self.assertNotIn('\x1b', text)
        self.assertLessEqual(max(map(len, text.splitlines())), 100)

    # R13
    def test_r13_old_files_are_never_opened_and_reading_stops_at_the_window(self):
        old = self.agent('a1', [self.out('m1', 60, 1)], 'Untouched', quiet=6 * 3600)
        self.agent('a2', [self.out(f'n{i}', 8 * 3600 - i, 1) for i in range(500)] + [self.out('m2', 60, 1)], 'Recent')
        agentview.PROJECTS_NOW[0] = self.projects
        opened, real, read = [], open, []
        with unittest.mock.patch('builtins.open', lambda p, *a, **k: opened.append(p) or real(p, *a, **k)), \
                unittest.mock.patch.object(agentview, 'reply', side_effect=lambda *a, real=agentview.reply: read.append(1) or real(*a)):
            lines = agentview.used_lines(self.now, False)
        self.assertEqual(list(self.rows(lines)), ['Recent'])
        self.assertNotIn(old, opened)
        self.assertEqual(len(read), 1 + agentview.OLD_LINES)   # not the 500

    # R14
    def test_r14_the_screen_above_is_unchanged_and_the_section_is_last(self):
        test_agentview.AgentView.log(self, 's1aaaaaa', 'a1')
        self.agent('a1', [self.line('m1', 60, input_tokens=5000, cache_read_input_tokens=90000)] * 2, 'Fix it')
        with unittest.mock.patch.object(agentview, 'used_lines', return_value=[]):
            before = self.view()
        after = self.view()
        self.assertTrue(after.startswith(before + '\n\nUsed most '), after)
        self.assertRegex(before, r'Fix it +opus +5k ')   # the count of the row above is as before
        self.assertEqual(self.rows(self.used(after))['Fix it'][1], '95k')

    def test_r14_nothing_used_shows_no_section(self):
        self.agent('a1', [self.line('m1', 60, model='<synthetic>')], 'Empty')
        self.assertEqual(self.used(), [])

    # the real path
    def test_r8_the_typed_command_and_the_script_take_week(self):
        self.agent('a1', [self.out('m1', 6 * 3600, 1)], 'Older job', quiet=60)
        with unittest.mock.patch.object(agentview, 'PROJECTS', self.projects):
            five, week, spaced = (self.prompt(p) for p in ('/agentview', '/agentview week', ' /agentview  week \n'))
            for other in ('/agentview weekly', '/agentview week x', '/agentviewweek', '/agentview month'):
                self.assertNotEqual((self.prompt(other) or {}).get('decision'), 'block', other)
        self.assertEqual({five['decision'], (week or {}).get('decision')}, {'block'})
        self.assertNotIn('Older job', five['reason'])
        self.assertIn('Older job', week['reason'])
        self.assertEqual(week, spaced)
        env = dict(os.environ, CLAUDE_GUARD_STATE=self.state, CLAUDE_CONFIG_DIR=self.cfg, CLAUDE_GUARD_PS=os.devnull)
        for args, shown in (([], False), (['week'], True)):
            done = subprocess.run([sys.executable, os.path.join(HERE, 'agentview.py'), *args], env=env, capture_output=True,
                                  text=True, cwd=TMP, timeout=20)
            self.assertEqual((done.returncode, done.stderr, 'Older job' in done.stdout), (0, '', shown), done.stdout)
