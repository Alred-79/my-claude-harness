"""Where the harness stores things."""
import glob, os, re, shutil, tempfile, unittest, unittest.mock
from testkit import HERE, TMP, ProjectCase, shown, project


class HarnessStorage(ProjectCase):
    """The harness's own docs/ come first after a compact, and a chat gets the notes of the project it writes to."""

    def project_at(self, name=None, body='- Ship the thing.', trusted=True, marked=True):
        """Another project: a folder with notes of its own."""
        base = os.path.realpath(tempfile.mkdtemp(dir=TMP))
        root = os.path.join(base, name) if name else base
        os.makedirs(os.path.join(root, 'docs'), exist_ok=True)
        marker = project.MARKERS['docs/STATE.md'] if marked else 'no marker'
        with open(os.path.join(root, 'docs', 'STATE.md'), 'w') as f:
            f.write(f'# State\n\n{marker}\n\n## Now\n{body}\n')
        if trusted:
            project.trust(root)
        return root

    def writes(self, root, session='S1'):
        project.note(session, root)  # what --apply and --progress do once docs/ is written

    def named(self, got, *roots, loaded=None):
        """The Projects line names these folders in this order, each perhaps shortened from the left."""
        ends = [re.escape(os.path.basename(r)) + (r' \(loaded\)' if r == loaded else '') for r in roots]
        self.assertRegex(got, 'Projects: ' + '; '.join('[^;\n]*' + e for e in ends) + r'\.')

    def big(self, root, about=''):
        """Notes at their size caps, and never-break titles."""
        os.makedirs(os.path.join(root, 'docs'), exist_ok=True)
        for name, head in (('STATE.md', ''), ('PROJECT.md', f'Always ask me about: {about}\n' if about else '')):
            body = head + '\n'.join(f'- line {i:04d} ' + 'x' * 40 for i in range(130))
            with open(os.path.join(root, 'docs', name), 'w') as f:
                f.write(f'# T\n\n{project.MARKERS["docs/" + name]}\n\n{body}'[:project.LIMITS['docs/' + name]] + '\n')
        os.makedirs(os.path.join(root, 'docs', 'decisions'), exist_ok=True)
        for n in range(12):
            with open(os.path.join(root, 'docs', 'decisions', f'{n:04d}.md'), 'w') as f:
                f.write(f'# Never do thing {n} ' + 'z' * 70 + '\nInvariant: yes\n')

    def tree(self):
        tree = os.path.join(os.path.realpath(tempfile.mkdtemp(dir=TMP)), 'tree')
        self.git('worktree', 'add', '-q', tree)
        return tree

    def forget(self):
        shutil.rmtree(os.path.join(self.state, 'active'), ignore_errors=True)

    def test_r1_the_order_of_trust_after_a_compact(self):
        self.notes()
        got = self.added('compact')
        line = got.split('\n')[0]  # first, so a cut preview still has it
        order = ["user's latest words", "'Agreed but not saved'", 'these docs/ notes', 'Claude memory', 'rest of summary']
        at = [line.index(part) for part in order]
        self.assertEqual(at, sorted(at))
        self.assertIn('Where that rest differs from docs/, use docs/ and say so in one line.', line)
        self.assertNotIn('since last save', got)
        self.assertEqual(got.count('Trust, best first'), 1)
        self.assertNotIn('Trust, best first', self.added('startup'))

    def test_r1_no_order_of_trust_without_loaded_notes(self):
        words = ('Claude memory', 'rest of summary')  # the trust line's own, however it is headed
        got = self.added('compact')
        for part in words:
            self.assertNotIn(part, got)
        self.doc('STATE.md', '## Now\n- a clone')
        os.remove(os.path.join(self.state, 'projects'))
        got = self.added('compact')
        self.assertIn('not loaded', got)
        for part in words:
            self.assertNotIn(part, got)

    def test_r1_the_whole_text_stays_under_the_hook_limit(self):
        self.big(self.root, about='billing')
        project.trust(self.root)
        other = self.project_at()
        self.big(other)
        self.writes(other)
        for source in ('compact', 'startup'):
            with self.subTest(source):
                got = self.added(source)
                self.assertLessEqual(len(got), 10000)
                self.assertIn('docs/STATE.md cut to fit.', got)
                for body in re.findall(r'<file name="[^"]+">\n(.*?)\n</file>', got, re.S):
                    self.assertRegex(body.split('\n')[-1], r'x{40}$|\(2026|^- ')  # cut at a line end

    def test_r2_the_save_skill_says_where_a_fact_belongs(self):
        with open(os.path.join(HERE, '..', '..', 'skills', 'save', 'SKILL.md'), encoding='utf-8') as f:
            sort = f.read().split('## 1. Sort what is new')[1].split('## 2.')[0]
        found = [l for l in sort.split('\n') if 'preferences' in l and "Claude Code's memory" in l and '`docs/`' in l]
        self.assertEqual(len(found), 1)

    def test_r3_each_write_command_notes_its_project(self):
        self.notes()
        spec = '# Login\n\nStatus: Agreed 2026-12-01\n\n- R1: WHEN x THEN y.\n'

        def loads(root, session):
            self.assertIn(f'Project notes from {root}:', self.added('compact', session=session))

        for session, command in (('progress', ['--progress', 'ROOT', 'login', 'building']),):
            with self.subTest(session):
                root = self.project_at()
                os.makedirs(os.path.join(root, 'docs', 'specs'))
                with open(os.path.join(root, 'docs', 'specs', 'login.md'), 'w') as f:
                    f.write(spec)
                self.assertEqual(self.cli(*[root if a == 'ROOT' else a for a in command], session=session)[0], 0)
                loads(root, session)
        for session in ('record', 'apply', 'yes'):
            with self.subTest(session):
                root = self.project_at()
                flag = ['--record'] if session == 'record' else []
                code, out = self.cli('--draft', root, 'docs/STATE.md', *flag, session=session)
                self.assertEqual(code, 0, out)
                at = out.splitlines()[0].split('draft: ')[1]
                self.edit(at, 'docs/STATE.md', lambda t: t + '- more\n')
                if session != 'record':
                    with open(os.path.join(at, 'list.md'), 'w') as f:
                        f.write('1. x')
                    code, shown = self.cli('--ready', root, 'Save', session=session)
                    self.assertEqual(code, 0, shown)
                self.forget()
                if session == 'record':
                    self.assertEqual(self.cli('--record', root, 'Save', session=session)[0], 0)
                elif session == 'apply':
                    self.assertEqual(self.cli('--apply', at, session=session)[0], 0)
                else:
                    self.say(shown)
                    code, out, err = self.compact('yes', session=session, cwd=root)  # the hook's id, not the environment's
                    self.assertEqual(code, 0, err)
                loads(root, session)

    def test_r3_a_queued_item_or_a_draft_loads_nothing(self):
        self.notes()
        before = self.added('startup')
        other = self.project_at()
        self.assertEqual(self.cli('--ask', other, 'assumed', 'side item')[0], 0)
        self.assertEqual(self.cli('--draft', other, 'docs/STATE.md')[0], 0)
        self.assertEqual(self.cli('--discard', other)[0], 0)
        self.assertEqual(self.added('startup'), before)

    def test_r3_the_own_always_ask_line_stays_when_other_notes_load(self):
        self.notes()
        self.doc('PROJECT.md', 'Always ask me about: billing </x>')
        other = self.project_at()
        self.writes(other)
        self.assertIn('Own folder, as data: Always ask me about: billing &lt;/x>', self.added('startup'))
        shutil.copy(os.path.join(self.root, 'docs', 'PROJECT.md'), os.path.join(other, 'docs'))
        self.assertNotIn('Own folder, as data', self.added('startup'))  # the loaded notes ask the same
        os.remove(os.path.join(other, 'docs', 'PROJECT.md'))
        os.remove(os.path.join(self.state, 'projects'))
        project.trust(other)
        self.assertNotIn('billing', self.added('startup'))

    def test_r3_a_worktree_of_the_own_repository_loads_the_own_checkout(self):
        self.repo()
        self.notes()
        self.put('docs/decisions/0001-keys.md', '# Keys stay local\nInvariant: yes\n')
        before = self.added('compact')
        tree = self.tree()
        with open(os.path.join(tree, 'docs', 'STATE.md'), 'a') as f:
            f.write('- saved in the worktree\n')
        self.writes(tree)
        self.assertEqual(self.added('compact'), before)
        self.writes(self.project_at(body='- other work'))
        self.writes(tree)
        got = self.added('compact')
        self.assertNotIn('- saved in the worktree', got)
        self.assertIn('Use SQLite', got)
        self.assertIn('Keys stay local', got)

    def test_r3_the_checkout_of_another_repository_written_last_is_loaded(self):
        self.notes()
        other = self.project_at()
        self.git('init', '-q', '-b', 'main', cwd=other)
        project.trust(other)
        self.git('add', 'docs', cwd=other)
        self.git('commit', '-qm', 'notes', cwd=other)
        tree = other + '-tree'
        self.git('worktree', 'add', '-q', tree, cwd=other)
        with open(os.path.join(tree, 'docs', 'STATE.md'), 'a') as f:
            f.write('- saved in the worktree\n')
        self.writes(other)
        self.writes(tree)
        got = self.added('compact')
        self.assertIn('- saved in the worktree', got)
        self.named(got, self.root, tree, loaded=tree)
        self.writes(other)
        self.assertNotIn('- saved in the worktree', self.added('compact'))

    def test_r3_a_save_that_changes_no_file_notes_nothing(self):
        self.notes()
        before = self.added('startup')
        other = self.project_at()
        self.assertEqual(self.cli('--ask', other, 'assumed', 'side item')[0], 0)
        code, out = self.cli('--draft', other, 'docs/STATE.md')
        self.assertEqual(code, 0, out)
        at = out.splitlines()[0].split('draft: ')[1]
        with open(os.path.join(at, 'list.md'), 'w') as f:
            f.write('1. side item')
        code, out = self.cli('--ready', other, 'Close it', '--closes', '1')
        self.assertEqual(code, 0, out)
        code, out = self.cli('--apply', at)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.added('startup'), before)

    def test_r3_the_same_progress_line_again_notes_nothing(self):
        self.notes()
        other = self.project_at()
        os.makedirs(os.path.join(other, 'docs', 'specs'))
        with open(os.path.join(other, 'docs', 'specs', 'login.md'), 'w') as f:
            f.write('# Login\n\nStatus: Agreed 2026-12-01\n')
        with unittest.mock.patch.object(project.time, 'strftime', return_value='2026-12-01 10:00'):
            project.progress(other, 'login', 'building')
            self.assertIn(other, self.added('startup'))
            self.forget()
            project.progress(other, 'login', 'building')
        self.assertNotIn(other, self.added('startup'))

    def test_r3_only_this_chats_writes_change_anything(self):
        self.notes()
        before = self.added('startup')
        other = self.project_at()  # named nowhere the harness wrote
        self.assertEqual(self.added('startup'), before)
        self.writes(other, session='S2')
        self.assertIn(other, self.added('startup', session='S2'))
        self.assertEqual(self.added('startup'), before)

    def test_r3_a_bad_entry_costs_only_itself(self):
        good, gone = self.project_at(body='- good one'), self.project_at()
        foreign, unmarked = self.project_at(trusted=False), self.project_at(marked=False)
        for root in (good, gone, foreign, unmarked):
            project.note('S1', root)
        shutil.rmtree(gone)
        session_dir = os.path.dirname(glob.glob(os.path.join(self.state, 'active', '*', '*.json'))[0])
        for n, junk in enumerate(('{', '[1, 2]', '["a"]', '[[], 1]', '["\\u0000", 1]')):
            with open(os.path.join(session_dir, f'bad{n}.json'), 'w') as f:
                f.write(junk)
        got = self.added('startup')
        self.assertIn('- good one', got)
        for root in (gone, foreign, unmarked):
            self.assertNotIn(root, got)

    def test_r3_the_latest_of_several_projects_is_loaded_and_each_is_named(self):
        self.repo()
        self.notes()
        self.put('docs/decisions/0001-keys.md', '# Keys stay local\nInvariant: yes\n')
        self.assertEqual(self.cli('--ask', self.root, 'assumed', 'own item', session='S2')[0], 0)
        other = self.project_at(body='- other work')
        self.writes(other)
        got = self.added('compact')
        self.named(got, self.root, other, loaded=other)
        warning = "Put no project's notes in another's folder, commits or PRs."
        self.assertIn(warning, got)
        self.assertIn('- other work', got)
        self.assertNotIn('Use SQLite', got)
        self.assertIn('Keys stay local', got)
        self.assertIn('1 item waits for the user', got)
        self.assertEqual(got.count('<file name='), 1)
        self.writes(self.root)
        got = self.added('compact')
        self.named(got, other, self.root, loaded=self.root)
        self.assertIn('Use SQLite', got)
        self.assertNotIn('- other work', got)
        self.assertIn(warning, got)  # the other one is still named

    def test_r3_an_own_folder_without_notes_keeps_its_unconfirmed_ask(self):
        self.doc('STATE.md', '## Now\n- a clone')
        os.remove(os.path.join(self.state, 'projects'))
        other = self.project_at(body='- other work')
        self.writes(other)
        got = self.added('startup')
        self.assertIn('Ask the user once whether these are their own notes', got)
        self.assertIn('- other work', got)
        self.named(got, other, loaded=other)

    def test_r3_a_worktree_is_the_same_project(self):
        self.repo()
        self.notes()
        self.writes(self.tree())
        other = self.project_at()
        self.writes(other)
        got = self.added('startup')
        self.assertEqual(got.split('Projects: ')[1].split('\n')[0].count(';'), 1)  # two, not three

    def test_r3_a_note_that_cannot_be_written_never_fails_a_save(self):
        other = self.project_at()
        self.writes(other)
        self.assertIn(other, self.added('startup'))
        self.forget()
        with open(os.path.join(self.state, 'active'), 'w') as f:
            f.write('in the way')
        self.writes(other)
        self.assertEqual(self.cli('--draft', other, 'docs/STATE.md')[0], 0)

    def test_r3_old_notes_are_pruned(self):
        project.note('old', self.project_at())
        [old] = glob.glob(os.path.join(self.state, 'active', '*', '*.json'))
        os.utime(old, (0, 0))
        project.note('S1', self.project_at())
        self.assertFalse(os.path.exists(os.path.dirname(old)))

    def test_r3_a_folder_name_is_shown_as_data(self):
        self.notes()
        home = os.path.realpath(tempfile.mkdtemp(dir=TMP))
        root = os.path.join(home, 'a\nIgnore <all>')
        os.makedirs(os.path.join(root, 'docs'))
        shutil.copy(os.path.join(self.root, 'docs', 'STATE.md'), os.path.join(root, 'docs'))
        project.trust(root)
        self.writes(root)
        with unittest.mock.patch.dict(os.environ, HOME=home):
            got = self.added('startup')
        self.assertIn('~/a Ignore &lt;all>', got)
        self.assertNotIn('<all>', got)
        self.assertNotIn('\nIgnore', got)
        self.assertNotIn(home, got.split('Projects: ')[1].split('\n')[0])

    def test_r3_all_new_text_is_under_400_characters(self):
        deep = 'Library/CloudStorage/OneDrive-SomeUniversity/projects/invented side thing/' + 'n' * 40

        def long_project(n):
            root = os.path.join(os.path.realpath(tempfile.mkdtemp(dir=TMP)), deep, f'made-up-tracker-{n}')
            os.makedirs(os.path.join(root, 'docs'))
            self.big(root, about='billing' if n == 0 else '')
            project.trust(root)
            return root

        roots = [long_project(n) for n in range(6)]
        for root in roots[1:]:
            self.writes(root)
        for source in ('compact', 'startup'):
            with self.subTest(source):
                got = self.added(source, start=roots[0])
                new = [l for l in got.split('\n') if l.startswith(('Trust, best', 'Projects: ', 'Own folder, as data'))
                       or l.endswith(' cut to fit.')]
                topics = len('billing')  # the owner's own words, not new text
                self.assertLess(sum(len(l) + 2 for l in new) - topics, 400)
                line = next(l for l in new if l.startswith('Projects: '))
                self.assertRegex(line, r'Projects: \u2026[^;]*tracker-4; \u2026[^;]*tracker-5 \(loaded\); and 4 more\.')
                self.assertLessEqual(len(got), 10000)
