"""/agentview's tasks."""
import json, os, shutil, subprocess, tempfile, threading, time, unittest, unittest.mock
from testkit import TMP, cpu, shown, route, agentview
import test_agentview


class AgentViewTasks(unittest.TestCase):
    """/agentview's Tasks and Overlaps sections, on made-up orchestrator runs in a throwaway repo."""
    iso, log, main_chat, transcript, view = (test_agentview.AgentView.iso, test_agentview.AgentView.log, test_agentview.AgentView.main_chat, test_agentview.AgentView.transcript,
                                             test_agentview.AgentView.view)

    def setUp(self):
        test_agentview.AgentView.setUp(self)
        self.root = os.path.realpath(tempfile.mkdtemp(dir=TMP))
        subprocess.run(['git', 'init', '-q', self.root], check=True)

    def put(self, path, text='x\n', ago=None):
        full = os.path.join(self.root, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, 'w') as f:
            f.write(text)
        if ago is not None:
            os.utime(full, (self.now - ago, self.now - ago))
        return full

    def plan(self, path, owns=(), spec=None):
        cells = ' '.join(f'`{p}`' for p in owns) or 'none'
        head = f'Spec: docs/specs/{spec}.md\n' if spec else 'No spec.\n'
        return self.put(path, f'# Plan\n\n{head}\n| Step | Owns | State |\n|---|---|---|\n| 1 | {cells} | todo |\n')

    def orch(self, aid, desc, plan=None, report=None, age=600, quiet=0, finished=False, sid='s1aaaaaa', cwd=None):
        steps = [('Write', {'file_path': plan, 'content': 'x'}, 'ok')] if plan else [('Read', {'file_path': 'x'}, 'ok')]
        if report is not None:
            steps.append(('SubagentHandback', {'message': report}, 'ok'))
        self.transcript(sid, aid, steps, age=age, quiet=quiet, kind='orchestrator', desc=desc, finished=finished)
        path = os.path.join(self.proj, sid, 'subagents', f'agent-{aid}.jsonl')
        with open(path) as f:
            text = f.read().replace('"/work/app"', json.dumps(cwd or self.root))
        with open(path, 'w') as f:
            f.write(text)
        os.utime(path, (self.now - quiet, self.now - quiet))
        return path

    def section(self, title, out=None):
        lines = (self.view() if out is None else out).splitlines()
        if title not in lines:
            return []
        rest = lines[lines.index(title) + 1:]
        return rest[:rest.index('')] if '' in rest else rest

    # H3 (held jobs)
    HELD = 'Held by a limit, not sent'

    def held_file(self, notes):
        with open(os.path.join(route.STATE, 'held-jobs.json'), 'w') as f:
            f.write(notes if isinstance(notes, str) else json.dumps(notes))

    def test_h3_held_jobs_of_every_chat_show_after_the_ended_list(self):
        self.orch('o1', 'Boss', report='Push it?', finished=True)
        note = {'hash': 'x'}
        self.held_file([{**note, 'id': 1, 'chat': 's1aaaaaa', 't': self.now - 720, 'description': 'Fix the bug'},
                        {**note, 'id': 3, 'chat': 's2bbbbbb', 't': self.now - 60, 'description': 'Long ' * 30},
                        {**note, 'id': 2, 'chat': 's2bbbbbb', 't': self.now - 2 * 86400, 'description': 'Old one'}])
        out = self.view()
        self.assertLess(out.index(self.ENDED), out.index(self.HELD))
        rows = self.section(self.HELD, out)
        self.assertEqual(len(rows), 3, out)   # two jobs and how to drop one
        name = os.path.basename(self.root)[:10]
        self.assertRegex(rows[0], rf'^  {name}[^#]*#s1aa +held-1 +12m +Fix the bug$')
        self.assertRegex(rows[1], r'^  \?#s2bb +held-3 +1m +Long .*~$')
        self.assertLessEqual(len(rows[1]), 100)
        self.assertIn('`drop held-<n>` at the start of a line of a message', rows[2])
        self.assertLessEqual(len(rows[2]), 100)
        self.assertNotIn('Old one', out)

    def test_h3_a_broken_or_empty_file_shows_nothing(self):
        for notes in ('[{"id": 1,', '[]', '{"a": 1}', '[1, {"id": "x"}]'):
            self.held_file(notes)
            out = self.view()
            self.assertNotIn('Held by', out)
            self.assertIn('No agents running', out)
        with unittest.mock.patch.object(route, 'held_jobs', side_effect=ValueError):
            self.assertIn('No agents running', self.view())

    ENDED = 'Ended, needs a next step (not counted above)'

    def ended(self, out=None):
        return self.section(self.ENDED, out)

    def listed(self, desc, out=None):
        return any(desc in row for row in self.ended(out))

    def state_of(self, desc):
        agentview.PROJECTS_NOW[0] = self.projects
        return next(t['state'] for t in agentview.tasks(self.now, None) if t['task'] == desc)

    def overlaps(self):
        return '\n'.join(self.section('Overlaps'))

    def says(self, ago, busy=False, sid='s1aaaaaa', kind='human'):
        """One message in the chat's transcript, as Claude Code writes it: typed while idle, or queued while busy."""
        path = os.path.join(self.proj, f'{sid}.jsonl')
        if busy:
            row = {'type': 'attachment', 'timestamp': self.iso(ago),
                   'attachment': {'type': 'queued_command', 'prompt': 'go on', 'origin': {'kind': kind}}}
        else:
            row = {'type': 'user', 'timestamp': self.iso(ago), 'origin': {'kind': kind},
                   'message': {'role': 'user', 'content': 'go on'}}
        with open(path, 'a') as f:
            f.write(json.dumps(row, separators=(',', ':')) + '\n')

    ASKS = 'Built it. 40 tests pass.\nShould it push?'

    # Ended, needs a next step (A6 of spec-agentview.md)
    def test_a6_needs_you(self):
        for desc, report in (('Done job', 'Done and committed.\n**Open:** nothing.'), ('Asks job', self.ASKS),
                             ('Yes job', 'Built it.\nThe push waits for your yes.'),
                             ('Back and asks', 'HANDED BACK:\n- a migration. Should it run?'),
                             ('Back quietly', 'Did part.\nHANDED BACK:\n- a migration'),
                             ('Handoff quietly', '## HANDOFF\n- goal: x'), ('Failed job', self.ASKS)):
            self.orch(desc.replace(' ', ''), desc, report=report, finished=True, age=600)
        self.notify('s1aaaaaa', 'Failedjob', 'failed', ago=30)
        asking = ('Asks job', 'Yes job', 'Back and asks')

        def check(shown):
            out = self.view()
            for desc in ('Done job', 'Back quietly', 'Handoff quietly', 'Failed job'):
                self.assertFalse(self.listed(desc, out), desc)
            for desc in asking:
                self.assertEqual(self.listed(desc, out), shown, f'{desc}\n{out}')
            return out

        out = check(True)
        for row in self.ended(out):
            self.assertIn('needs you', row)
            self.assertIn('#s1aa', row)
        self.says(400)                                    # written before they ended: they stay
        self.says(0, kind='task-notification', busy=True)   # not the user
        self.says(0, kind='peer')
        check(True)
        path = os.path.join(self.proj, 's1aaaaaa.jsonl')
        with open(path) as f:
            before = f.read()
        for busy in (False, True):
            with open(path, 'w') as f:
                f.write(before)
            self.says(0, busy=busy)
            self.assertNotIn(self.ENDED, check(False).splitlines())

    def test_a6_a_report_that_waits_for_the_user_is_listed(self):
        waits = ("Waiting for the user's yes: push to main.", '**Needs the user:** pick Postgres or MySQL.',
                 'Decision for the user: A or B. I recommend A.', 'The push needs your approval.', 'Needs the user to pick a name.')
        over = ('The user approved the push and it is done.', 'Told the user it is finished.', "Nothing needs the user's yes.",
                'Needs the user: nothing.', "Waiting for the user's yes: none.", 'The table needs the user id.')
        for i, line in enumerate(waits + over):
            self.orch(f'o{i}', f'Job {i:02}', report=f'Built.\n{line}', finished=True)
        out = self.view()
        for i, line in enumerate(waits + over):
            self.assertEqual(self.listed(f'Job {i:02}', out), line in waits, line)

    def test_a6_each_sentence_that_asks_is_listed_and_a_negated_or_done_one_is_not(self):
        waits = ('Awaiting your approval.', 'Nothing else is open. I need your OK to delete the branch.',
                 'Not pushed: needs your yes.', '- **Waiting on you:** the install.', 'Once you confirm the cost, I will start.')
        over = ('Nothing needs your yes.', 'It no longer needs your approval.', "I didn't need the user to confirm it.",
                "Got the user's yes, pushed.", 'You approved the spec, so I built it.', 'The login test needs a user id.')
        for line in waits + over:
            self.assertEqual(agentview.verdict('Built.\n' + line), 'asks' if line in waits else '', line)
        start = time.process_time()
        agentview.verdict('x ' + 'you need ' * 7000)
        self.assertLess(time.process_time() - start, 1)

    def test_a6_a_no_or_done_word_in_one_part_does_not_hide_a_request_in_another(self):
        waits = ('The build is approved, the push waits for your yes.',
                 'I confirmed the tests, but the install needs your approval.',
                 'The review came back clean, and the push waits for your yes.',
                 'Needs the user: approve the push, nothing else.',
                 "The install needs your approval, so I didn't run it.",
                 '**Needs your yes.** I did not run the install.',
                 'Decision for you: should `None` be kept or dropped, as in the plan')
        over = ('Nothing needs your yes.', 'You approved the spec, so I built it.', "Got the user's yes, pushed.",
                'It no longer needs your approval.')
        for line in waits + over:
            self.assertEqual(agentview.verdict('Built.\n' + line), 'asks' if line in waits else '', line)

    def test_a6_needs_you_not_counted_nor_hidden_by_a_later_one_and_no_cap(self):
        for i in range(12):
            self.orch(f'o{i}', f'Job {i:02}', report=self.ASKS, finished=True, age=3600, quiet=60 * i)
        self.orch('later', 'Later boss', age=100)
        self.log('s1aaaaaa', 'later', kind='orchestrator', age=100)
        self.orch('live', 'Asking but counted', report=self.ASKS)
        self.log('s1aaaaaa', 'live', kind='orchestrator')
        self.says(0, sid='s2bbbbbb')   # the user wrote in another chat only
        out = self.view()
        self.assertEqual(len(self.ended(out)), 12, out)
        self.assertNotIn('more', '\n'.join(self.ended(out)))
        self.assertFalse(self.listed('Asking but counted', out))

    # tasks() still feeds Overlaps
    def test_a_running_orchestrator_is_a_row_and_not_ended(self):
        self.orch('o1', 'Build menu', plan=self.plan('docs/plans/menu.md', spec='menu'), age=1500)
        self.log('s1aaaaaa', 'o1', kind='orchestrator', age=1500)
        out = self.view()
        self.assertIn('25m', next(l for l in out.splitlines() if 'Build menu' in l))
        self.assertNotIn(self.ENDED, out.splitlines())

    def test_a_finished_run_is_done(self):
        self.orch('o1', 'Ship it', report='Done and committed.\n**Open:** nothing.', finished=True, age=3600, quiet=1800)
        self.assertEqual(self.state_of('Ship it'), 'done')
        self.assertFalse(self.listed('Ship it'))

    def test_a_report_ending_on_a_question_needs_you(self):
        self.orch('o1', 'Ship it', report='Done.\n1. Should it push?\n\nPlan: docs/plans/x.md', finished=True)
        self.orch('o2', 'Audit it', report='Could it be cheaper? Yes.\n' + 'line\n' * 20, finished=True)
        self.assertTrue(self.listed('Ship it'))
        self.assertFalse(self.listed('Audit it'))

    def test_handed_back_and_handoff_reports_need_you_only_when_they_ask(self):
        self.orch('o1', 'Half job', report='Did part.\nHANDED BACK:\n- a migration', finished=True)
        self.orch('o2', 'Long job', report='## HANDOFF\n- goal: x\nThis needs your decision.', finished=True)
        self.assertFalse(self.listed('Half job'))
        self.assertTrue(self.listed('Long job'))

    def notify(self, sid, aid, status, ago=0):
        self.main_chat(sid)
        with open(os.path.join(self.proj, f'{sid}.jsonl'), 'a') as f:
            f.write(json.dumps({'type': 'user', 'timestamp': self.iso(ago), 'message': {'role': 'user', 'content':
                    f'<task-notification>\n<task-id>{aid}</task-id>\n<status>{status}</status>\n</task-notification>'}}) + '\n')

    def test_a_run_the_chat_was_told_failed_is_failed(self):
        self.orch('o1', 'Broke job', report=self.ASKS, finished=True, quiet=60)
        self.notify('s1aaaaaa', 'o1', 'failed', ago=30)
        self.assertEqual(self.state_of('Broke job'), 'failed')
        self.assertFalse(self.listed('Broke job'))

    def test_an_unfinished_run_quiet_for_over_an_hour_or_interrupted_is_failed(self):
        self.orch('o1', 'Stale job', age=3 * 3600, quiet=2 * 3600)
        path = self.orch('o2', 'Cut job', report=self.ASKS)
        with open(path, 'a') as f:
            f.write(json.dumps({'type': 'user', 'timestamp': self.iso(0), 'message': {'role': 'user', 'content':
                    [{'type': 'text', 'text': '[Request interrupted by user]'}]}}) + '\n')
        for desc in ('Stale job', 'Cut job'):
            self.assertEqual(self.state_of(desc), 'failed')
            self.assertFalse(self.listed(desc))

    def test_waiting_over_an_hour_on_an_active_child_is_still_running(self):
        self.orch('o1', 'Big job', age=3 * 3600, quiet=2 * 3600)
        self.transcript('s1aaaaaa', 'kid', age=600, quiet=0)
        meta = os.path.join(self.proj, 's1aaaaaa', 'subagents', 'agent-kid.meta.json')
        with open(meta, 'w') as f:
            json.dump({'agentType': 'engineering-worker', 'parentAgentId': 'o1'}, f)
        self.assertEqual(self.state_of('Big job'), 'running')

    def test_only_orchestrators_of_the_last_day_are_tasks(self):
        self.orch('o1', 'Old job', report=self.ASKS, age=30 * 3600, quiet=25 * 3600, finished=True)
        self.transcript('s1aaaaaa', 'w1', [('SubagentHandback', {'message': self.ASKS}, 'ok')], desc='A worker', finished=True)
        out = self.view()
        self.assertNotIn(self.ENDED, out.splitlines())   # neither an old orchestrator nor a worker
        self.assertNotIn('Overlaps', out.splitlines())

    # Overlaps
    def test_a_file_owned_by_two_running_plans(self):
        self.orch('o1', 'One', plan=self.plan('docs/plans/one.md', ['src/{a.py,b.py}']))
        self.orch('o2', 'Two', plan=self.plan('docs/work/two/plan.md', ['src/b.py', 'src/c.py']))
        out = self.overlaps()
        self.assertIn('src/b.py', out)
        self.assertIn('owned twice', out)
        self.assertNotIn('src/a.py', out.split('owned twice')[1].splitlines()[0])

    def test_a_finished_plan_overlaps_nothing(self):
        self.orch('o1', 'One', plan=self.plan('docs/plans/one.md', ['src/a.py'], spec='menu'))
        self.orch('o2', 'Two', plan=self.plan('docs/plans/two.md', ['src/a.py'], spec='menu'), report='Done.', finished=True)
        self.put('docs/PROJECT.md', ago=0)
        out = self.overlaps()
        self.assertNotIn('owned twice', out)
        self.assertNotIn('same spec', out)

    def test_changed_files_no_running_plan_owns(self):
        self.put('src/a.py')
        self.put('lib/changed.py')
        self.put('pkg/mine.py')
        self.put('docs/STATE.md', 'progress\n')
        self.orch('o1', 'One', plan=self.plan('docs/plans/one.md', ['src/a.py', 'pkg/']))
        line = self.loose()
        self.assertIn('lib/changed.py', line)
        for text in ('src/a.py', 'pkg/mine.py', 'one.md', 'STATE.md', 'cut short'):
            self.assertNotIn(text, line)

    def loose(self):
        return next(l for l in self.section('Overlaps') if 'no owner' in l)

    def test_only_files_changed_after_the_earliest_start_of_a_repos_tasks_are_listed(self):
        self.put('lib/before.py', ago=1200)
        self.put('lib/between.py', ago=700)
        self.put('lib/after.py', ago=60)
        self.orch('o1', 'One', age=600)
        line = self.loose()
        self.assertIn('lib/after.py', line)
        self.assertNotIn('between', line)
        self.assertNotIn('before', line)
        self.orch('o2', 'Two', age=900)
        line = self.loose()
        self.assertIn('lib/between.py', line)
        self.assertNotIn('before', line)

    def test_a_task_in_a_subfolder_is_walked_from_the_repo_top(self):
        self.put('lib/new.py')
        self.put('sub/deep/x.py')
        self.orch('o1', 'One', cwd=os.path.join(self.root, 'sub', 'deep'))
        self.assertIn('lib/new.py', self.loose())

    def test_a_folder_that_is_no_repo_is_not_walked(self):
        folder = os.path.realpath(tempfile.mkdtemp(dir=TMP))
        with open(os.path.join(folder, 'new.py'), 'w') as f:
            f.write('x')
        self.orch('o1', 'One', cwd=folder)
        self.assertNotIn('no owner', self.overlaps())

    def test_skipped_folders_and_nested_repos_are_not_walked(self):
        for path in ('node_modules/p/i.js', '.venv/x.py', 'a/__pycache__/x.pyc', 'build/o.o', 'docs/work/t/notes.md',
                     'vendor/dep/lib.py', 'sub/mod/code.py', '.git/scratch', 'lib/new.py', 'work/kept.py'):
            self.put(path)
        os.mkdir(os.path.join(self.root, 'vendor', 'dep', '.git'))   # a clone inside
        self.put('sub/mod/.git', 'gitdir: elsewhere\n')            # a submodule
        self.orch('o1', 'One')
        real, seen = os.scandir, []
        with unittest.mock.patch.object(agentview.os, 'scandir', lambda p: seen.append(p) or real(p)):
            found = agentview.changed(self.root, self.now - 600)[0]
        self.assertEqual(sorted(os.path.relpath(p, self.root) for p in found), ['lib/new.py', 'work/kept.py'])
        walked = {os.path.relpath(p, self.root) for p in seen}
        for folder in ('.git', 'node_modules', '.venv', 'a/__pycache__', 'build', 'docs/work'):
            self.assertNotIn(folder, walked)

    def test_a_symlink_to_a_folder_outside_the_repo_is_not_followed(self):
        outside = tempfile.mkdtemp(dir=TMP)
        with open(os.path.join(outside, 'secret.py'), 'w') as f:
            f.write('x')
        os.symlink(outside, os.path.join(self.root, 'link'))
        os.symlink(os.path.join(outside, 'secret.py'), os.path.join(self.root, 'old-link'))
        os.utime(os.path.join(self.root, 'old-link'), (self.now - 3600,) * 2, follow_symlinks=False)
        self.put('lib/new.py')
        self.orch('o1', 'One')
        line = self.loose()
        self.assertIn('lib/new.py', line)
        self.assertNotIn('secret', line)
        self.assertNotIn('old-link', line)   # the link's own time counts, not its target's

    def test_a_walk_that_hits_its_bound_says_it_was_cut_short(self):
        for i in range(10):
            self.put(f'lib/f{i}.py')
        self.orch('o1', 'One')
        for name, value in (('WALK_CAP', 3), ('WALK_WAIT', -1)):
            with unittest.mock.patch.object(agentview, name, value):
                self.assertIn('cut short', self.loose(), name)
        self.assertNotIn('cut short', self.loose())

    def test_one_deadline_bounds_every_repos_walk_and_the_owner_check(self):
        repos = [self.root] + [os.path.realpath(tempfile.mkdtemp(dir=TMP)) for _ in range(3)]
        for i, repo in enumerate(repos):
            if i:
                os.mkdir(os.path.join(repo, '.git'))
            for j in range(30):
                os.makedirs(os.path.join(repo, 'lib'), exist_ok=True)
                with open(os.path.join(repo, 'lib', f'f{j}.py'), 'w') as f:
                    f.write('x')
            self.orch(f'o{i}', f'Task {i}', cwd=repo)
        self.orch('op', 'Owner', plan=self.plan('docs/plans/p.md', [f'pkg/m{k}/' for k in range(50)]))
        real_scandir, real_covers = os.scandir, agentview.covers

        def slow_scandir(p):
            if any(str(p).startswith(r) for r in repos):
                time.sleep(0.02)
            return real_scandir(p)

        def slow_covers(e, p):
            time.sleep(0.001)
            return real_covers(e, p)
        with unittest.mock.patch.object(agentview, 'WALK_WAIT', 0.1), \
                unittest.mock.patch.object(agentview.os, 'scandir', slow_scandir), \
                unittest.mock.patch.object(agentview, 'covers', slow_covers):
            began = time.monotonic()
            lines = self.section('Overlaps')
            took = time.monotonic() - began
        self.assertLess(took, 0.4)
        loose = [l for l in lines if 'no owner' in l]
        self.assertEqual(len(loose), len(repos))
        for line in loose:
            self.assertIn('(walk cut short)', line)

    def old(self, *folders):
        for folder in folders:
            os.utime(os.path.join(self.root, folder), (self.now - 1200,) * 2)

    def test_deleted_renamed_and_copied_files_name_their_folder(self):
        for path in ('del/gone.py', 'del/stays.py', 'ren/old.py', 'cp/keep.py', 'mine/gone.py', 'quiet/same.py'):
            self.put(path, ago=1200)
        self.old('del', 'ren', 'cp', 'mine', 'quiet', '.')
        self.orch('o1', 'One', plan=self.plan('docs/plans/one.md', ['mine/']), age=600)
        os.remove(os.path.join(self.root, 'del', 'gone.py'))
        os.rename(os.path.join(self.root, 'ren', 'old.py'), os.path.join(self.root, 'ren', 'new.py'))
        shutil.copy2(os.path.join(self.root, 'cp', 'keep.py'), os.path.join(self.root, 'cp', 'copy.py'))
        os.remove(os.path.join(self.root, 'mine', 'gone.py'))
        line = self.loose()
        for text in ('del/', 'ren/', 'cp/'):
            self.assertIn(text, line)
        for text in ('mine', 'quiet', 'stays', 'keep', 'cut short'):
            self.assertNotIn(text, line)

    def test_a_file_deleted_at_the_repo_top_names_the_top(self):
        self.put('gone.py', ago=1200)
        self.old('.git', '.')
        self.orch('o1', 'One', age=600)
        os.remove(os.path.join(self.root, 'gone.py'))
        self.assertIn('./', self.loose())

    def test_a_folder_with_a_new_file_in_it_names_only_the_file(self):
        self.put('lib/old.py', ago=1200)
        self.orch('o1', 'One', age=600)
        self.put('lib/new.py')
        line = self.loose()
        self.assertIn('lib/new.py', line)
        self.assertNotIn('lib/,', line + ',')
        self.assertNotIn('lib/ ', line + ' ')

    def test_an_unreadable_folder_cuts_the_walk_short(self):
        self.put('locked/secret.py')
        self.orch('o1', 'One')
        os.chmod(os.path.join(self.root, 'locked'), 0)
        self.addCleanup(os.chmod, os.path.join(self.root, 'locked'), 0o755)
        self.put('zzz/new.py')   # walked after the locked folder
        self.assertIn('cut short', self.loose())
        self.assertIn('zzz/new.py', self.loose())

    def test_build_folders_below_the_top_and_ds_store_are_walked_or_skipped_right(self):
        for path in ('build/o.o', 'dist/x.js', 'target/y', 'lib/build/real.py', 'src/dist/d.py', 'a/.DS_Store',
                     '.DS_Store', 'a/node_modules/m.js', 'a/.venv/v.py'):
            self.put(path)
        self.orch('o1', 'One')
        found = sorted(os.path.relpath(p, self.root) for p in agentview.changed(self.root, self.now - 600)[0]
                       if not p.endswith('/'))
        self.assertEqual(found, ['lib/build/real.py', 'src/dist/d.py'])

    def test_plans_and_state_files_that_are_no_regular_file_are_not_read(self):
        fifo = os.path.join(self.root, 'docs', 'fifo')
        os.makedirs(os.path.dirname(fifo))
        os.mkfifo(fifo)
        state = os.path.join(self.root, 'docs', 'STATE.md')
        os.symlink(fifo, state)
        os.symlink(fifo, os.path.join(self.root, 'plan-f.md'))
        os.symlink('/dev/zero', os.path.join(self.root, 'plan-z.md'))
        results = {}

        def run():
            results['text'] = agentview.read_text(state)
            results['zero'] = agentview.read_text('/dev/zero')
            for name in ('plan-f.md', 'plan-z.md'):
                info = {'cwd': self.root, 'actions': [{'name': 'Write', 'input': {'file_path': name}, 'error': False}]}
                results[name] = agentview.plan_steps(info)
        worker = threading.Thread(target=run, daemon=True)
        worker.start()
        worker.join(3)
        if worker.is_alive():   # free the blocked open so the test run can end
            os.close(os.open(fifo, os.O_RDWR))
            worker.join(3)
            self.fail('a read blocked on a FIFO')
        self.assertEqual(results, {'text': None, 'zero': None, 'plan-f.md': None, 'plan-z.md': None})

    def test_a_big_plan_is_read_only_up_to_the_cap(self):
        path = self.put('docs/plans/big.md', 'a' * (agentview.READ_CAP + 5000))
        self.assertEqual(len(agentview.read_text(path)), agentview.READ_CAP)
        self.assertEqual(agentview.read_text(self.put('docs/plans/s.md', 'é\n')), 'é\n')

    def test_git_is_never_run(self):
        self.put('lib/new.py')
        self.orch('o1', 'One', plan=self.plan('docs/plans/one.md', ['pkg/']))
        bin_dir = tempfile.mkdtemp(dir=TMP)
        marker, script = os.path.join(bin_dir, 'ran'), os.path.join(bin_dir, 'git')
        with open(script, 'w') as f:
            f.write(f'#!/bin/sh\ntouch "{marker}"\n')
        os.chmod(script, 0o755)
        with unittest.mock.patch.dict(os.environ, PATH=bin_dir + os.pathsep + os.environ['PATH']):
            out = self.view()
            self.assertFalse(os.path.exists(marker))
            self.assertIn('lib/new.py', '\n'.join(self.section('Overlaps', out)))
            subprocess.run(['git', 'status'], check=True, timeout=20)
        self.assertTrue(os.path.exists(marker))   # the trap works

    def test_model_names_are_cleaned(self):
        self.assertEqual(agentview.family('claude-opus-5-5'), 'opus')
        self.assertNotIn('\x1b', agentview.family('\x1b[2J'))
        self.assertEqual(agentview.family(''), '?')

    BAD_NAMES = ('red\x1b[31mtext', 'csi\x9bthing', 'two\nlines', 'cr\rtab\there', 'flip\u202ecod.exe',
                 'iso\u2066x\u2069y\u200ez\u200f', 'del\x7fc1\x85', 'n' * 5000)

    def assertClean(self, text):
        for line in text.split('\n'):
            bad = [c for c in line if not c.isprintable()]
            self.assertEqual(bad, [], repr(line[:80]))
            self.assertLessEqual(len(line), 600, line[:80])

    def test_names_that_reach_the_screen_are_cleaned_and_capped(self):
        for name in self.BAD_NAMES:
            for shown in (agentview.short(name), agentview.short(name, 48), agentview.named(['/r/' + name], '/r')):
                self.assertClean(shown)
                self.assertNotIn('\n', shown)
            self.assertTrue(agentview.clean(name).isprintable())
        self.assertEqual(agentview.short('red\x1b[31mtext', 40), 'red?[31mtext')
        self.assertEqual(agentview.named(['/r/a\u202eb'], '/r'), 'a?b')
        self.assertLessEqual(len(agentview.named(['/r/' + 'n' * 5000], '/r')), agentview.NAME_CAP)
        self.assertEqual(agentview.short('plain words  here'), 'plain words here')

    def test_bad_names_in_tasks_files_and_plans_are_cleaned_on_screen(self):
        for i, name in enumerate(self.BAD_NAMES):
            if len(name) < 255:
                self.put(f'lib/{name}.py')
            self.orch(f'o{i}', name, plan=self.plan(f'docs/plans/{name[:200]}.md' if '\n' not in name and len(name) < 255
                                                      else f'docs/plans/p{i}.md', ['src/shared.py']))
        out = self.view()
        self.assertIn('no owner', out)
        self.assertIn('owned twice', out)
        self.assertNotIn('\x1b', out)
        self.assertClean(out)

    def test_two_running_plans_on_one_spec(self):
        self.orch('o1', 'One', plan=self.plan('docs/plans/one.md', spec='menu'))
        self.orch('o2', 'Two', plan=self.plan('docs/plans/two.md', spec='menu'))
        out = self.overlaps()
        self.assertIn('same spec', out)
        self.assertIn('menu.md', out)

    def test_one_orchestrator_with_two_plans_overlaps_nothing(self):
        one = self.plan('docs/plans/menu.md', ['src/a.py'], spec='menu')
        two = self.plan('docs/work/menu/plan.md', ['src/a.py'], spec='menu')
        self.transcript('s1aaaaaa', 'o1', [('Write', {'file_path': one, 'content': 'x'}, 'ok'),
                                           ('Write', {'file_path': two, 'content': 'x'}, 'ok')],
                        kind='orchestrator', desc='Menu')
        path = os.path.join(self.proj, 's1aaaaaa', 'subagents', 'agent-o1.jsonl')
        with open(path) as f:
            text = f.read().replace('"/work/app"', json.dumps(self.root))
        with open(path, 'w') as f:
            f.write(text)
        self.assertEqual(self.state_of('Menu'), 'running')
        out = self.overlaps()
        self.assertNotIn('owned twice', out)
        self.assertNotIn('same spec', out)

    def test_a_report_that_waits_on_your_yes_needs_you(self):
        for i, end in enumerate(('The push waits for your yes.', 'Needs your yes.', 'This waits on your call.',
                                 'It needs your decision on the schema.')):
            self.orch(f'o{i}', f'Job {i}', report=f'Built it. 40 tests pass.\n{end}', finished=True)
            self.assertTrue(self.listed(f'Job {i}'), end)
        self.orch('o9', 'Plain', report='Built it. Your yes on the push came in and it is pushed.', finished=True)
        self.assertFalse(self.listed('Plain'))

    def test_a_handoff_followed_by_a_later_orchestrator_in_its_chat_still_needs_you(self):
        self.orch('o1', 'Long job', report='## HANDOFF\n- goal: x. Go on?', finished=True, age=3600, quiet=1800)
        self.orch('o2', 'Long job, part 2', age=600)
        self.assertTrue(self.listed('Long job'))

    def test_decisions_and_project_changed_since_a_running_task_started(self):
        self.put('docs/decisions/0001-old.md', ago=3600)
        self.put('docs/decisions/0002-new.md', ago=60)
        self.put('docs/PROJECT.md', ago=60)
        self.orch('o1', 'One', age=600)
        out = '\n'.join(l for l in self.section('Overlaps') if 'changed since' in l)
        self.assertIn('docs/decisions/0002-new.md', out)
        self.assertIn('docs/PROJECT.md', out)
        self.assertNotIn('0001-old', out)

    def test_a_malformed_plan_and_a_non_repo_folder_are_skipped(self):
        bad = self.put('docs/plans/bad.md')
        with open(bad, 'wb') as f:
            f.write(b'\xff\xfe| Owns |\n|---|\n| `{{{` `\x00` `a/' + b'{x,' * 50 + b'` |\n||||\n')
        self.orch('o1', 'Bad plan', plan=bad, report=self.ASKS)
        self.orch('o2', 'Gone plan', plan=os.path.join(self.root, 'docs/plans/none.md'), report=self.ASKS)
        self.orch('o3', 'No repo', cwd=os.path.join(TMP, 'nowhere'), report=self.ASKS)
        out = self.view()
        for desc in ('Bad plan', 'Gone plan', 'No repo'):
            self.assertTrue(self.listed(desc, out), desc)
        with unittest.mock.patch.dict(os.environ, PATH=''):   # nothing on PATH is needed
            self.assertIn('Bad plan', self.view())

    def huge(self, path, n):
        items = ','.join(f'x{i}' for i in range(n))
        return self.put(path, f'## Owns\n- `zz/{{{items}}}/{{{items}}}/{{{items}}}.py`\n')

    def test_a_huge_brace_line_stays_capped_and_quick(self):
        plan = self.huge('docs/plans/big.md', 40)   # 64,000 paths if expanded in full
        with open(plan) as f:
            text = f.read()
        self.assertLessEqual(len(agentview.braces('a/{' + ','.join(map(str, range(99))) + '}/{b,c}/{d,e}')[0]),
                             agentview.BRACE_CAP)
        self.assertLessEqual(len(agentview.owned(text)[0]), agentview.OWN_CAP)
        self.orch('o1', 'Big', plan=plan)
        began = cpu()
        self.section('Overlaps')
        self.assertLess(cpu() - began, 1)

    def test_two_huge_plans_finish_under_the_deadline_and_say_cut_short(self):
        self.orch('o1', 'One', plan=self.huge('docs/plans/a.md', 16))
        self.orch('o2', 'Two', plan=self.huge('docs/plans/b.md', 16))
        began = cpu()
        lines = self.section('Overlaps')
        self.assertLess(cpu() - began, 1)
        self.assertTrue(any('owned twice' in l for l in lines), lines)
        with unittest.mock.patch.object(agentview, 'WALK_WAIT', -1):
            lines = self.section('Overlaps')
        twice = [l for l in lines if 'owned twice' in l]
        self.assertTrue(twice and all('cut short' in l for l in twice), lines)
        self.assertTrue(all('cut short' in l for l in lines if 'no owner' in l), lines)

    def test_a_decisions_folder_with_many_files_is_capped(self):
        for i in range(3):
            self.put(f'docs/decisions/{i:04}.md', ago=60)
        os.symlink(self.put('fresh.md', ago=0), os.path.join(self.root, 'docs/decisions/link.md'))
        os.utime(os.path.join(self.root, 'docs/decisions/link.md'), (self.now - 3600,) * 2, follow_symlinks=False)
        self.orch('o1', 'One', age=600)
        late = lambda: '\n'.join(l for l in self.section('Overlaps') if 'changed since' in l)
        out = late()
        self.assertIn('docs/decisions/0000.md', out)
        self.assertNotIn('link.md', out)   # the link's own time counts, not its target's
        self.assertNotIn('cut short', out)
        with unittest.mock.patch.object(agentview, 'DECISIONS_CAP', 2):
            self.assertIn('cut short', late())

    def test_owned_files_are_read_from_a_real_plans_table(self):
        text = ('| Step | Covers | Worker, skills | Owns | Needs | State |\n|---|---|---|---|---|---|\n'
                '| 1 Rules | d | worker-sonnet; writing-for-agents | `agents/orchestrator.md` `README.md` | none | todo |\n'
                '| 2 Hooks | x | opus (`guard`); fix-issue | `harness/guard/{guard.py,cq}` | `not/owned.py` | todo |\n\n'
                '## Owned files\n- `skills/save/*`\n\n## Notes\nRead `docs/elsewhere.md`.\n')
        self.assertEqual(agentview.owned(text), ({'agents/orchestrator.md', 'README.md', 'harness/guard/guard.py',
                                                  'harness/guard/cq', 'skills/save/*'}, False))

    # Overlaps limits (recheck2 F1 to F3): every limit that trips says cut short, and none costs much time or memory
    def two(self, a_text, b_text='## Owns\n- `src/shared.py`\n'):
        self.orch('o1', 'One', plan=self.put('docs/plans/a.md', a_text))
        self.orch('o2', 'Two', plan=self.put('docs/plans/b.md', b_text))
        began = cpu()
        out = self.overlaps()
        return out, cpu() - began

    def test_the_control_pair_says_owned_twice_and_not_cut_short(self):
        out, _ = self.two('## Owns\n- `src/shared.py`\n')
        self.assertIn('owned twice  src/shared.py', out)
        self.assertNotIn('cut short', out)

    def test_a_plan_over_64_kb_is_skipped_and_says_cut_short(self):
        out, _ = self.two('## Owns\n- `src/shared.py`\n\n' + 'x' * (agentview.PLAN_CAP + 10))
        self.assertNotIn('owned twice  src/shared.py', out)
        self.assertIn('cut short', out)
        self.assertNotIn('a.md', out.replace('(a.md, b.md)', ''))   # a skipped plan is still no ownerless file

    def test_an_entry_over_1_kb_is_dropped_and_says_cut_short(self):
        long = 'src/' + 'b' * agentview.ENTRY_CAP + '.py'
        self.assertEqual(agentview.owned(f'## Owns\n- `{long}`\n'), (set(), True))
        out, _ = self.two(f'## Owns\n- `{long}`\n', '## Owns\n- `src/*`\n')
        self.assertNotIn('bbbb', out)
        self.assertIn('cut short', out)

    def test_many_brace_parts_times_a_long_tail_stay_small_and_quick(self):   # F1
        import tracemalloc
        token = 'src/{' + ','.join(f'a{i}' for i in range(5000)) + '}' + 'b' * 20_000 + ' x'
        tracemalloc.start()
        try:
            began = cpu()
            found, cut = agentview.braces(token)
            took = cpu() - began
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertTrue(cut)
        self.assertLessEqual(len(found), agentview.BRACE_CAP)
        self.assertLess(peak, 10_000_000)
        self.assertLess(took, 3)
        found, cut = agentview.braces('a/{' + ','.join(map(str, range(99))) + '}/{b,c}/{d,e}')   # 396 would pass no cap
        self.assertEqual((len(found), cut), (396, False))
        found, cut = agentview.braces('a/{' + ','.join(map(str, range(400))) + '}/{b,c}/{d,e}')   # 1600 would
        self.assertTrue(cut)
        self.assertLessEqual(len(found), agentview.BRACE_CAP)
        out, took = self.two(f'## Owns\n- `{token}` `{token}`\n')
        self.assertIn('cut short', out)
        self.assertLess(took, 3)

    def test_running_out_of_tries_says_cut_short(self):   # F2
        out, _ = self.two('## Owns\n- ' + ' '.join('`none`' for _ in range(2000)) + ' `src/shared.py`\n')
        self.assertIn('cut short', out)

    def test_a_brace_token_past_the_cap_says_cut_short(self):   # F2
        out, _ = self.two('## Owns\n- `src/{' + 'a,' * 1000 + 'shared}.py`\n')
        self.assertIn('cut short', out)

    def test_two_plans_with_long_entries_finish_well_under_the_hook_timeout(self):   # F3
        def plan(p):
            return '## Owns\n- `src/{' + ','.join(f'p{p}a{i}' for i in range(1000)) + '}/*' + 'b' * 20_000 + '.py`\n'
        out, took = self.two(plan(0), plan(1))
        self.assertLess(took, 3)
        self.assertIn('cut short', out)

    def slow_covers(self):
        real = agentview.covers

        def slow(entry, path):
            time.sleep(0.01)
            return real(entry, path)
        return unittest.mock.patch.object(agentview, 'covers', slow)

    def test_the_pair_check_stops_at_the_deadline_inside_one_entry(self):   # F3
        many = '## Owns\n- ' + ' '.join(f'`src/b{i}.py`' for i in range(400)) + '\n'
        with self.slow_covers():
            began = time.monotonic()   # wall clock: the sleeps are what is timed, and two() counts CPU
            out, _ = self.two('## Owns\n- `src/x.py`\n', many)
            took = time.monotonic() - began
        self.assertLess(took, 3)
        self.assertTrue(any('owned twice' in l and 'cut short' in l for l in out.splitlines()), out)

    def test_the_owner_check_stops_at_the_deadline_inside_one_file(self):   # F3
        self.orch('o1', 'One', plan=self.put('docs/plans/a.md', '## Owns\n- ' +
                                             ' '.join(f'`src/b{i}.py`' for i in range(400)) + '\n'))
        self.put('src/new.txt')
        with self.slow_covers():
            began = time.monotonic()
            out = self.overlaps()
            took = time.monotonic() - began
        self.assertLess(took, 3)
        self.assertIn('walk cut short', out)
