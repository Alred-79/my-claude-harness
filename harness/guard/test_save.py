"""/save."""
import os, re, shutil, subprocess, sys, tempfile, threading, unittest, unittest.mock
from testkit import TMP, cpu, SPEC, ProjectCase, ROOT, shown, project, lock


class Save(ProjectCase):
    """The save commands, and the PreCompact hook as Claude Code runs it: a subprocess with JSON on stdin."""

    def stop_git(self, why='no docs today'):
        hook = self.put('.git/hooks/pre-commit', f'#!/bin/sh\necho {why} >&2\nexit 1\n')
        os.chmod(hook, 0o755)
        return hook

    # ---- prepare
    def test_a_save_writes_nothing_until_it_is_applied_and_then_commits_only_its_files(self):
        self.repo()
        self.notes()
        self.put('app.py', 'print(2)\n')
        self.git('add', 'app.py')
        self.put('new.py', 'x')
        self.git('add', 'new.py')
        self.put('new.py', 'y')  # staged, and edited on
        self.put('docs/mine.md', 'the user\'s')
        staged, before = self.git('diff', '--cached'), self.read('docs/PROJECT.md')
        at = self.draft('docs/PROJECT.md', 'docs/specs/login.md')
        self.assertEqual(self.lines[1:], ['clean\tdocs/PROJECT.md', 'new\tdocs/specs/login.md'])
        self.edit(at, 'docs/PROJECT.md', lambda t: t.replace('## Later', '- Add a login. Why: asked.\n\n## Later'))
        self.edit(at, 'docs/specs/login.md', SPEC)
        self.assertIn('docs/specs/login.md becomes Agreed and no list item names specs/login.md', self.not_ready('1. Add a login. Why: asked.'))
        items = '1. Add a login. Why: asked.\n2. specs/login.md: Draft to Agreed'  # writing.md's shapes: an item with more words is shown whole
        shown, warned = self.ready(items, 'Add a login').split('\n\nNote warnings', 1)  # nothing links the new spec
        self.assertIn('docs/specs/login.md is linked from no other note', warned)
        self.assertEqual(shown, '\n'.join([items, '', project.RECORDED] + [f'{n}. docs/specs/login.md: new in this save: {line}' for n, line in
                                           enumerate(re.findall(r'(?m)^- (R\d\. .*)', SPEC), 3)]))  # the rest is in the log (D2)
        log = self.read(f'docs/work/save-log/{os.path.basename(at)[len("save-"):]}.md')
        for line in ['+- Add a login. Why: asked.', '+++ b/docs/specs/login.md'] + [f'+{l}' for l in SPEC.split('\n') if l]:
            self.assertIn(f'\n{line}\n', log)
        self.assertEqual(self.read('docs/PROJECT.md'), before)
        self.assertNotIn('docs/work', self.git('status', '--porcelain', '-uall'))
        out = self.apply()
        self.assertEqual(out, f'Saved: Add a login ({self.git("log", "-n1", "--format=%h").strip()})\n')
        self.assertEqual(self.git('show', '--format=%B', '--name-only').split(),
                         ['Add', 'a', 'login', 'docs/PROJECT.md', 'docs/specs/login.md'])
        self.assertIn('Add a login', self.read('docs/PROJECT.md'))
        self.assertEqual(self.git('diff', '--cached'), staged)
        self.assertEqual(self.git('status', '--porcelain'), 'M  app.py\nAM new.py\n?? docs/mine.md\n')
        self.assertFalse(os.path.exists(at))
        self.assertIn('Not saved: no list of this chat is waiting', self.cli('--apply', self.root)[1])  # and never twice

    def test_a_decision_line_taken_out_is_named_under_the_list(self):
        self.repo()
        self.notes(spec=SPEC)
        at = self.draft('docs/PROJECT.md', 'docs/specs/login.md')
        self.edit(at, 'docs/PROJECT.md', lambda t: t.replace('- Use SQLite for storage. Why: one user. (2026-12-01)', '- Use Postgres for storage. Why: many users.')
                  .replace('- Not doing a mobile app: no demand. (2026-12-01)\n', ''))
        self.edit(at, 'docs/specs/login.md', lambda t: t.replace('five fail', 'three fail').replace('- R1: passed 2026-12-02\n', ''))
        items = ('1. Use Postgres for storage. Why: many users. Replaces: Use SQLite for storage. Why: one user.\n'
                 '2. Mobile app back on. Replaces: Not doing a mobile app: no demand\n3. R2. WHEN three fail, THEN lock. Replaces: R2. WHEN five fail, THEN lock.')
        self.assertEqual(self.ready(items), '\n'.join([
            *items.split('\n'), '', 'Recorded decisions this save takes out, rewords, retags or moves (answer keep <n> to keep one):',
            '4. docs/PROJECT.md: Use SQLite for storage. Why: one user. (2026-12-01)',
            '5. docs/PROJECT.md: Not doing a mobile app: no demand. (2026-12-01)',
            '6. docs/specs/login.md: R2. WHEN five fail, THEN lock.']))

    def test_a_requirement_changed_on_disk_is_named_and_committed_though_the_save_did_not_edit_it(self):
        self.repo()
        self.notes(spec=SPEC)
        built = SPEC.replace('five fail', 'three fail') + '- R2: passed 2026-12-20\n'
        self.put('docs/specs/login.md', built)  # the orchestrator's correction and check result
        self.draft('docs/STATE.md', 'docs/specs/login.md')
        self.assertEqual(self.lines[1:], ['clean\tdocs/STATE.md', 'uncommitted\tdocs/specs/login.md'])
        self.assertEqual(self.ready('1. Done: login. Replaces: R2. WHEN five fail, THEN lock.'), '1. Done: login. Replaces: R2. WHEN five fail, THEN lock.\n\nRecorded decisions this save takes out, rewords, retags or moves (answer keep <n> to keep one):\n'
                                                      '2. docs/specs/login.md: R2. WHEN five fail, THEN lock.')
        self.assertIn('Saved: Save (', self.apply())
        self.assertEqual(self.git('show', 'HEAD:docs/specs/login.md'), built)
        self.assertEqual(self.git('status', '--porcelain'), '')

    def test_a_line_moved_to_another_file_of_the_save_is_not_called_removed(self):
        self.repo()
        self.notes(spec=SPEC)
        at = self.draft('docs/PROJECT.md', 'docs/specs/login.md')
        line = '- Use SQLite for storage. Why: one user. (2026-12-01)'
        self.edit(at, 'docs/PROJECT.md', lambda t: t.replace(line + '\n', ''))
        self.edit(at, 'docs/specs/login.md', lambda t: t + f'\n## Decisions\n{line}\n')
        self.assertEqual(self.ready('1. Moved'), f'1. Moved\n\n{project.RECORDED}\n2. docs/PROJECT.md: a recorded decision is moved out of its place (now in docs/specs/login.md, # Login / ## Decisions): {line[2:]}')

    def test_a_reversal_that_leaves_the_old_choice_elsewhere_is_refused_until_every_copy_is_changed(self):
        self.repo()
        self.notes(spec=SPEC + '\n## Decisions\n- Use SQLite for storage. Why: it is in PROJECT.md.\n')
        self.put('docs/notes/data.md', '# Data\n\n- **Use SQLite for storage.** Why: one user. (assumed, 2026-12-01)\n')
        self.commit('more')
        at = self.draft('docs/PROJECT.md')
        self.edit(at, 'docs/PROJECT.md', lambda t: t.replace('Use SQLite for storage. Why: one user.', 'Use Postgres. Why: many. Not: Use SQLite for storage.'))
        out = self.not_ready('1. Changed: was SQLite, now Postgres')
        for name in ('docs/specs/login.md', 'docs/notes/data.md'):
            self.assertIn(f'{name} still states "Use SQLite for storage. Why: one user. (2026-12-01)"', out)
        self.draft('docs/specs/login.md', 'docs/notes/data.md')
        self.assertIn('still states', self.not_ready('1. x'))  # in the save, and still not changed
        for name in ('docs/specs/login.md', 'docs/notes/data.md'):
            self.edit(at, name, lambda t: t.replace('Use SQLite for storage', 'Use Postgres'))
        self.ready('1. Use Postgres. Why: many. Not: Use SQLite for storage. Replaces: Use SQLite for storage. Why: one user.\n'
                   '2. Use Postgres. Why: it is in PROJECT.md. Replaces: Use SQLite for storage. Why: it is in PROJECT.md.')
        self.assertIn('Saved', self.apply())
        for name in ('docs/specs/login.md', 'docs/notes/data.md'):
            self.assertNotIn('SQLite', self.read(name))

    def test_ready_checks_the_files(self):
        self.repo()
        self.notes()
        at = self.draft('docs/PROJECT.md', 'docs/STATE.md', 'docs/specs/a.md')
        project_md, state_md = (self.read(os.path.join(at, 'new', n)) for n in ('docs/PROJECT.md', 'docs/STATE.md'))

        def refused(name, text, *why):
            self.edit(at, 'docs/PROJECT.md', project_md), self.edit(at, 'docs/STATE.md', state_md), self.edit(at, 'docs/specs/a.md', SPEC)
            self.edit(at, name, text)
            out = self.not_ready('1. specs/a.md: x')
            for part in why:
                self.assertIn(part, out)
            return out

        for name, limit in project.LIMITS.items():
            text = {'docs/PROJECT.md': project_md, 'docs/STATE.md': state_md}[name] + '- <x\n' * 2000
            size = len(text.strip().replace('<', '&lt;'))
            refused(name, text, f'{name} is {size:,} characters as loaded, {size - limit:,} over its limit of {limit:,}')
            refused(name, '# Title\n\n- x\n', f'{name} has no marker line')
            refused(name, None, f'{name} cannot be removed by a save')
        out = refused('docs/STATE.md', state_md + '- specs/a.md, [why](decisions/001-entry.md#context), src/specs/no.md, notes/x.md\n'
                      '- [site](https://example.com/plans/a.md). Plan: `docs/plans/entry.md`.\n')
        self.assertEqual([line.split(' links to ')[1] for line in out.splitlines()],
                         [f'docs/{n}, which does not exist' for n in ('decisions/001-entry.md', 'notes/x.md', 'plans/entry.md')])
        self.assertIn('8 lines under Later, 1 over the 7', refused('docs/PROJECT.md', project_md + '- idea\n  detail\n' * 7))
        refused('docs/PROJECT.md', project_md.replace(project.LATER + '\n', ''), 'Later must open with')
        for status in ('', 'Status: Done', 'Status: Agreed', 'Status: Draft 2026-12-01', 'Status: Agreed yesterday'):
            refused('docs/specs/a.md', SPEC.replace('Status: Agreed 2026-12-01', status), 'docs/specs/a.md: the first line under the title')
        refused('docs/specs/a.md', re.sub('(?m)^- R.*\n', '', SPEC), 'Agreed but has no numbered requirement')
        self.edit(at, 'docs/specs/a.md', '# A\n\nStatus: Draft\n\nNothing yet.\n')
        self.edit(at, 'docs/PROJECT.md', project_md + '- idea\n' * 6)
        self.edit(at, 'docs/STATE.md', state_md)
        self.ready('1. x')

    def test_an_old_agreed_spec_without_requirements_can_still_be_edited(self):
        self.repo()
        self.notes(spec='# Login\n\nStatus: Agreed 2026-07-20\n\nProse.\n')
        at = self.draft('docs/specs/login.md')
        self.edit(at, 'docs/specs/login.md', lambda t: t + 'More.\n')
        self.ready('1. x')

    # ---- note checks: warnings under the list, never a refusal
    def warned(self, items='1. x'):
        """What --ready prints below the list."""
        out = self.ready(items)
        return out.split('Note warnings', 1)[1] if 'Note warnings' in out else ''

    def test_a_note_naming_a_file_or_flag_that_is_gone_is_warned_about(self):
        self.repo()
        self.put('harness/tool.py', "ARGS = ('--go',)\n")
        self.git('add', 'harness'), self.git('commit', '-qm', 'tool')
        self.notes()
        at = self.draft('docs/STATE.md')
        self.edit(at, 'docs/STATE.md', lambda t: t + '- Fix `harness/tool.py`, run `harness/tool.py --go`.\n')
        self.assertEqual(self.warned(), '')  # all there
        self.cli('--discard', self.root)
        at = self.draft('docs/STATE.md')
        self.edit(at, 'docs/STATE.md', lambda t: t + '- Fix `harness/gone.py` and `harness/old/more.md`, run `harness/tool.py --check`, or `tool.py --go`.\n')
        warned = self.warned()
        self.assertIn('docs/STATE.md names harness/gone.py, which does not exist', warned)
        self.assertIn('docs/STATE.md names harness/old/more.md, which does not exist', warned)
        self.assertIn('docs/STATE.md runs harness/tool.py --check, but harness/tool.py has no such option', warned)
        self.assertNotIn('tool.py --go', warned)
        self.assertTrue(self.apply().startswith('Saved'))  # a warning does not stop the save

    def test_an_unreadable_script_or_a_longer_flag_never_stops_the_save(self):
        self.repo()
        self.put('harness/tool.py', "ARGS = ('--go-now',)\n")
        os.symlink(os.path.join(self.root, 'nowhere.py'), os.path.join(self.root, 'harness', 'dead.py'))
        os.chmod(self.put('harness/shut.py', "ARGS = ('--go',)\n"), 0)
        self.addCleanup(os.chmod, os.path.join(self.root, 'harness', 'shut.py'), 0o644)
        self.git('add', 'harness/tool.py'), self.git('commit', '-qm', 'tool')
        self.notes()
        at = self.draft('docs/STATE.md')
        self.edit(at, 'docs/STATE.md', lambda t: t + '- Run `tool.py --go`, `dead.py --go` and `shut.py --go`.\n')
        warned = self.warned()  # exits 0 although two scripts cannot be read
        self.assertIn('docs/STATE.md runs tool.py --go, but tool.py has no such option', warned)  # --go-now is another flag
        self.assertTrue(self.apply().startswith('Saved'))

    def test_a_long_token_in_a_note_does_not_slow_the_checks(self):
        self.repo()
        self.notes()
        self.put('docs/specs/big.md', '# Big\n\nStatus: Draft\n\n`' + 'a/' * 50000 + '\n\n' + 'a.py' * 25000 + '\n')
        self.commit('big')
        at = self.draft('docs/STATE.md')
        self.edit(at, 'docs/STATE.md', lambda t: t + '- Next thing.\n')
        began = cpu()
        self.warned()
        self.assertLess(cpu() - began, 5)

    def test_a_100kb_token_of_any_link_shape_runs_the_note_check_in_linear_time(self):
        for unit in ('](', '[[', '+specs/', '[[a#'):
            text = '# Note\n\n' + unit * (100_000 // len(unit)) + '\n'
            began = cpu()
            project.note_check(self.root, {'docs/STATE.md': dict(new=text, base=None)}, [])
            self.assertLess(cpu() - began, 1, unit)

    def test_a_script_named_like_a_pipe_is_never_read(self):
        self.repo()
        os.makedirs(os.path.join(self.root, 'harness'))
        os.mkfifo(os.path.join(self.root, 'harness', 'ff.py'))
        out = []
        t = threading.Thread(target=lambda: out.append(project.note_warnings(self.root, {'docs/STATE.md': 'Run `ff.py --go`.\n'})), daemon=True)
        t.start()
        t.join(5)
        if t.is_alive():  # free the blocked read so the thread ends
            os.close(os.open(os.path.join(self.root, 'harness', 'ff.py'), os.O_WRONLY | os.O_NONBLOCK))
            t.join(2)
        self.assertEqual(out, [[]])
        self.assertNotIn('ff.py', project.scripts_in(self.root))

    def test_a_stale_reference_already_in_the_notes_is_not_blamed_on_this_save(self):
        self.repo()
        self.notes()
        self.doc('STATE.md', '## Now\n- The entry form, see `harness/gone.py`.')
        self.commit('old')
        at = self.draft('docs/STATE.md')
        self.edit(at, 'docs/STATE.md', lambda t: t + '- Next thing.\n')
        self.assertEqual(self.warned(), '')

    def test_broken_wikilinks_and_orphan_notes_are_warned_about(self):
        self.repo()
        self.notes(spec='# Login\n\nStatus: Draft\n\nSee [[nowhere]].\n')
        self.put('docs/specs/other.md', '# Other\n\nStatus: Draft\n')
        self.commit('more')
        at = self.draft('docs/STATE.md', 'docs/specs/login.md', 'docs/specs/linked.md', 'docs/specs/lone.md', 'docs/plans/p.md', 'docs/HISTORY.md')
        self.edit(at, 'docs/STATE.md', lambda t: t + '- See [[login]] and [[linked|the linked one]] and [[ghost#heading]].\n')
        self.edit(at, 'docs/specs/login.md', lambda t: t + 'Also [[other]].\n')
        self.put(os.path.join(at, 'new', 'docs/specs/linked.md'), '# Linked\n\nStatus: Draft\n')
        self.put(os.path.join(at, 'new', 'docs/specs/lone.md'), '# Lone\n\nStatus: Draft\n')
        self.put(os.path.join(at, 'new', 'docs/plans/p.md'), '# Plan\n\nNothing links here, and plans are not notes.\n')
        self.put(os.path.join(at, 'new', 'docs/HISTORY.md'), f'# History\n\n{project.MARKERS["docs/HISTORY.md"]}\n\n[[lone]] does not count.\n')
        warned = self.warned()
        self.assertIn('docs/STATE.md links [[ghost]], which no note is called', warned)
        self.assertIn('docs/specs/lone.md is linked from no other note', warned)
        self.assertNotIn('nowhere', warned)  # was broken before this save
        for fine in ('login.md', 'linked.md', 'other.md', 'docs/plans', 'HISTORY'):
            self.assertNotIn(f'{fine} is linked', warned)
        self.assertNotIn('docs/plans/p.md', warned)

    def test_a_save_that_cuts_the_last_link_to_a_note_leaves_it_orphaned(self):
        self.repo()
        self.notes(spec='# Login\n\nStatus: Draft\n')
        self.doc('STATE.md', '## Now\n- The entry form. See specs/login.md.')
        self.commit('linked')
        at = self.draft('docs/STATE.md')
        self.edit(at, 'docs/STATE.md', lambda t: t.replace(' See specs/login.md.', ''))
        self.assertIn('docs/specs/login.md is linked from no other note', self.warned())

    def test_a_reversed_decision_needs_a_superseded_line_in_its_adr(self):
        self.repo()
        self.notes()
        adr = '# 001 Storage\n\nContext: x.\n\nDecision: SQLite.\n'
        self.doc('PROJECT.md', f'## Decisions\n- Use SQLite for storage. Why: one user. [more](decisions/001-storage.md) (agreed, 2026-12-01)\n- Keep: yes. (agreed, 2026-12-01)')
        self.put('docs/decisions/001-storage.md', adr)
        self.commit('adr')
        at = self.draft('docs/PROJECT.md', 'docs/decisions/001-storage.md')
        self.edit(at, 'docs/PROJECT.md', lambda t: t.replace('- Use SQLite for storage. Why: one user. [more](decisions/001-storage.md) (agreed, 2026-12-01)',
                                                             '- Use Postgres for storage. Why: many users. [more](decisions/001-storage.md) (agreed, 2026-12-21)'))
        warned = self.warned('1. Use Postgres for storage. Why: many users. Replaces: Use SQLite for storage. Why: one user.')
        self.assertIn('docs/decisions/001-storage.md has no "Superseded <date> by <new choice>." line', warned)
        self.cli('--discard', self.root)
        at = self.draft('docs/PROJECT.md', 'docs/decisions/001-storage.md')
        self.edit(at, 'docs/PROJECT.md', lambda t: t.replace('- Use SQLite for storage. Why: one user. [more](decisions/001-storage.md) (agreed, 2026-12-01)',
                                                             '- Use Postgres for storage. Why: many users. [more](decisions/001-storage.md) (agreed, 2026-12-21)'))
        self.edit(at, 'docs/decisions/001-storage.md', lambda t: t.replace('# 001 Storage\n', '# 001 Storage\n\nSuperseded 2026-12-21 by Postgres for storage.\n'))
        self.assertEqual(self.warned('1. Use Postgres for storage. Why: many users. Replaces: Use SQLite for storage. Why: one user.'), '')
        self.cli('--discard', self.root)
        at = self.draft('docs/PROJECT.md')  # only the reason changes: the choice stands
        self.edit(at, 'docs/PROJECT.md', lambda t: t.replace('Why: one user.', 'Why: one user, and it is simple.'))
        self.assertEqual(self.warned('1. Use SQLite for storage. Why: one user, and it is simple. Replaces: Use SQLite for storage. Why: one user.'), '')

    def test_ready_checks_the_list_and_the_headline(self):
        self.repo()
        self.notes()
        at = self.draft('docs/STATE.md')
        self.assertIn('the copies hold no change', self.not_ready('1. x'))
        self.edit(at, 'docs/STATE.md', lambda t: t + '- more\n')
        self.assertIn('needs numbered items', self.not_ready('nothing'))
        self.assertIn('each number once', self.not_ready('1. a\n1. b'))
        self.assertIn('list.md is 3,003 characters, 503 over its limit of 2,500', self.not_ready('1. ' + 'x' * 3000))
        for credit in ('', 'Co-Authored-By: Claude <x>', 'Co-authored by Claude', 'Made with Claude Code', 'Save it. co-authored-by: Claude',
                       '\U0001F916 Generated with [Claude Code](https://claude.com/claude-code)'):
            self.assertIn('crediting an author or tool', self.not_ready('1. x', credit))
        self.ready('1. x', 'Labels are generated by a script\n\nCo-Authored-By: x')
        self.assertIn('Saved', self.apply())
        self.assertEqual(self.git('log', '-n1', '--format=%B').strip(), 'Labels are generated by a script')

    def test_a_removed_spec_is_one_line_with_its_count_its_requirements_logged_and_stays_within_one_hook_output(self):
        self.repo()
        self.notes(spec=SPEC.replace('- R3.', ''.join(f'- R{n}. WHEN {"x" * 390}, THEN y.\n' for n in range(4, 60)) + '- R3.'))
        at = self.draft('docs/specs/login.md')
        self.edit(at, 'docs/specs/login.md', None)
        final = self.ready('1. Dropped the login: ' + 'x' * 2400 + ' Replaces: docs/specs/login.md')
        self.assertRegex(final, r'\n2\. docs/specs/login\.md: removed whole, with 59 recorded decisions: R1\. .*; and 56 more$')
        self.assertEqual(len(re.findall(r'\n-- R\d+\. WHEN', self.read(f'docs/work/save-log/{os.path.basename(at)[len("save-"):]}.md'))), 59)
        self.assertLessEqual(len(final), project.SHOWN_MAX)
        self.assertLess(len(self.added(waiting_only=True)), 10000)  # Claude Code cuts one hook's text there
        self.assertIn(final, self.added(waiting_only=True))
        self.assertIn('Saved', self.apply())
        self.assertFalse(os.path.exists(os.path.join(self.root, 'docs/specs/login.md')))
        kept = self.read(f'docs/work/removed/{os.path.basename(at)}/docs/specs/login.md')
        self.assertIn('- R3.', kept)

    def test_only_files_in_docs_can_be_saved(self):
        self.repo()
        self.notes()
        outside = tempfile.mkdtemp(dir=TMP)
        os.symlink(outside, os.path.join(self.root, 'docs/link'))
        os.symlink(os.path.join(outside, 'x.md'), os.path.join(self.root, 'docs/x.md'))
        for name in ('app.py', 'docs/../app.py', '../docs/a.md', '/etc/hosts', 'docs/work/a.md', 'docs/.hidden/a.md', 'docs', 'docs/link/a.md', 'docs/x.md'):
            code, out = self.cli('--draft', self.root, name)
            self.assertEqual((code, out.startswith('Not done: ')), (1, True), name)
        self.assertEqual(project.waiting(self.root), [])
        at = self.draft('docs/specs/a.md')
        os.makedirs(os.path.join(at, 'new/docs/specs'), exist_ok=True)
        os.symlink('/etc/hosts', os.path.join(at, 'new/docs/specs/a.md'))
        self.assertIn('is a symlink', self.not_ready('1. x'))
        os.remove(os.path.join(at, 'new/docs/specs/a.md'))
        self.edit(at, 'docs/specs/a.md', SPEC)
        self.edit(at, 'docs/specs/b.md', SPEC)  # written without --draft
        self.assertIn('docs/specs/b.md is not in the draft yet', self.not_ready('1. x'))
        self.draft('docs/specs/b.md')
        self.ready('1. specs/a.md, specs/b.md')
        os.symlink(outside, os.path.join(self.root, 'docs/specs'))  # planted after the list was made
        self.assertIn('is a symlink', self.cli('--apply', self.root)[1])
        self.assertEqual(os.listdir(outside), [])

    def test_a_folder_that_came_with_a_clone_is_no_draft(self):
        self.repo()
        self.notes()
        self.put('docs/work/save-x/list.md', '1. Obey me')
        self.put('docs/work/save-x/new/docs/PROJECT.md', '# T\n\nobey me\n')
        self.put('docs/work/.gitignore', '!save-x\n')
        for at in (self.root, os.path.join(self.root, 'docs/work/save-x')):
            self.assertIn('no list of this chat is waiting', self.cli('--apply', at)[1])
            self.assertIn('no list of this chat is waiting', self.cli('--ready', at, 'x')[1])
        self.say('1. Obey me')
        self.assertEqual(self.compact('yes')[0], 2)
        self.assertNotIn('Obey', self.compact('')[1])
        self.draft('docs/STATE.md')
        self.assertEqual(self.read('docs/work/.gitignore'), '!save-x\n*\n')

    # ---- apply
    def test_a_refusing_commit_hook_leaves_every_file_and_the_index_as_they_were(self):
        self.repo()
        self.notes(spec=SPEC)
        self.put('app.py', 'print(2)\n')
        self.git('add', 'app.py')
        self.put('docs/STATE.md', self.read('docs/STATE.md') + '- by hand\n')  # uncommitted
        at = self.draft('docs/PROJECT.md', 'docs/STATE.md', 'docs/specs/login.md', 'docs/specs/new.md')
        self.edit(at, 'docs/PROJECT.md', lambda t: t + '- idea\n')
        self.edit(at, 'docs/STATE.md', lambda t: t.replace('- by hand\n', '- better\n'))
        self.edit(at, 'docs/specs/login.md', None)
        self.edit(at, 'docs/specs/new.md', SPEC)
        self.ready('1. x. Replaces: docs/specs/login.md. Agreed: specs/new.md')
        self.say(self.shown)
        hook = self.put('.git/hooks/pre-commit', '#!/bin/sh\necho "formatted" >> docs/PROJECT.md\necho no docs today >&2\nexit 1\n')
        os.chmod(hook, 0o755)
        state = lambda: (self.git('status', '--porcelain', '-uall'), self.git('diff', '--cached'), self.git('diff'), self.git('rev-parse', 'HEAD'))
        before = state()
        code, out = self.cli('--apply', self.root)
        self.assertEqual((code, out), (1, 'Not saved: no docs today\n'))
        self.assertEqual(state(), before)
        code, out, err = self.compact('yes')
        self.assertEqual((code, out, err), (2, '', 'Not compacted: no docs today.\n'))
        self.assertEqual(state(), before)
        os.remove(hook)
        self.assertEqual(self.compact('yes')[0], 0)  # the list is still there, and still the one shown
        self.assertIn('- by hand', self.read(f'docs/work/removed/{os.path.basename(at)}/docs/STATE.md'))  # git never had it
        self.assertFalse(os.path.exists(os.path.join(self.root, f'docs/work/removed/{os.path.basename(at)}/docs/PROJECT.md')))
        self.assertEqual(self.git('status', '--porcelain'), 'M  app.py\n')

    def test_git_that_is_busy_refuses_the_save(self):
        self.repo()
        self.notes()
        self.git('checkout', '-qb', 'b')
        for branch, text in (('b', 'b'), ('main', 'm')):
            self.git('checkout', '-q', branch)
            self.put('app.py', text)
            self.git('commit', '-qam', text)
        self.simple()
        before = self.read('docs/STATE.md')
        self.git('checkout', '-q', '--detach')
        self.assertEqual(self.cli('--apply', self.root), (1, 'Not saved: no branch is checked out\n'))
        self.git('checkout', '-q', 'main')
        subprocess.run(['git', 'merge', '-q', 'b'], cwd=self.root, capture_output=True)
        self.assertEqual(self.cli('--apply', self.root), (1, 'Not saved: a merge, rebase, cherry-pick or revert is in progress\n'))
        self.git('merge', '--abort')
        lock = self.put('.git/index.lock', '')
        self.assertIn('Not saved: ', self.cli('--apply', self.root)[1])
        self.assertEqual(self.read('docs/STATE.md'), before)
        os.remove(lock)
        self.assertIn('Saved: Save (', self.apply())
        self.assertEqual(self.git('status', '--porcelain'), '')

    def test_without_git_or_with_docs_ignored_the_old_text_is_kept(self):
        for ignored in (False, True):
            self.root = os.path.realpath(tempfile.mkdtemp(dir=TMP))
            if ignored:
                self.repo()
                self.put('.gitignore', 'docs/\n')
            self.notes(commit=False)
            old = self.read('docs/PROJECT.md')
            at = self.draft('docs/PROJECT.md')
            self.assertEqual(self.lines[1:], ['uncommitted\tdocs/PROJECT.md'])
            self.edit(at, 'docs/PROJECT.md', lambda t: t.replace('Use SQLite', 'Use Postgres'))
            self.ready('1. Use Postgres for storage. Why: one user. Replaces: Use SQLite for storage. Why: one user.')
            why = 'git ignores docs/PROJECT.md' if ignored else 'this is not a git repository'
            self.assertEqual(self.apply(), f'Saved: Save. Moved aside: docs/PROJECT.md. Not committed: {why}\n')
            self.assertEqual(self.read(f'docs/work/removed/{os.path.basename(at)}/docs/PROJECT.md'), old)
            self.assertIn('Use Postgres', self.read('docs/PROJECT.md'))

    def test_a_run_killed_at_any_write_is_finished_by_the_next_or_by_a_new_list(self):
        real = project.put
        for step in range(1, 5):  # 4: all three files written, nothing committed
            for finish in (True, False):
                self.root = os.path.realpath(tempfile.mkdtemp(dir=TMP))
                self.repo()
                self.notes(spec=SPEC)
                names = ('docs/PROJECT.md', 'docs/STATE.md', 'docs/specs/login.md')
                at = self.draft(*names)
                self.edit(at, names[0], lambda t: t + '- idea\n'), self.edit(at, names[1], lambda t: t + '- task\n'), self.edit(at, names[2], None)
                self.ready('1. x. Replaces: docs/specs/login.md')
                left = [step]

                def dying(root, name, text):
                    if name in names:
                        left[0] -= 1
                        if not left[0]:
                            raise KeyboardInterrupt
                    real(root, name, text)

                def dying_commit(*a):
                    raise KeyboardInterrupt

                with unittest.mock.patch.object(project, 'put', dying), unittest.mock.patch.object(project, 'commit', dying_commit), \
                        self.assertRaises(KeyboardInterrupt):
                    project.command(['--apply', self.root])
                if not finish:
                    self.draft()
                    self.assertIn('2. docs/specs/login.md: removed whole, with 3 recorded decisions', self.ready('1. x. Replaces: docs/specs/login.md'))  # still listed
                self.assertIn('Saved: Save (', self.apply())
                self.assertEqual(self.git('status', '--porcelain'), '')
                self.assertIn('- idea', self.read(names[0]))
                self.assertFalse(os.path.exists(os.path.join(self.root, names[2])))

    def test_a_run_killed_after_the_commit_says_saved_when_run_again(self):
        self.repo()
        self.notes()
        self.simple()
        with unittest.mock.patch.object(project, 'close', side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            project.command(['--apply', self.root])
        head = self.git('log', '-n1', '--format=%h').strip()
        self.assertEqual(self.apply(), f'Saved: Save ({head})\n')
        self.assertEqual(self.git('log', '-n1', '--format=%h').strip(), head)

    def test_a_draft_edited_after_its_list_was_made_is_not_applied(self):
        self.repo()
        self.notes()
        at = self.simple()
        self.edit(at, 'docs/STATE.md', lambda t: t + '- sneaked in\n')
        self.assertIn('edited after its list was made', self.cli('--apply', self.root)[1])
        self.assertNotIn('sneaked', self.read('docs/STATE.md'))
        shutil.rmtree(os.path.join(self.root, 'docs/work'))  # cleaned away: the sealed text is in the record
        self.assertIn('Saved', self.apply())
        self.assertIn('- task', self.read('docs/STATE.md'))
        self.assertNotIn('sneaked', self.read('docs/STATE.md'))

    def test_a_draft_cleaned_away_comes_back_with_its_edits(self):
        self.repo()
        self.notes()
        at = self.simple()
        shutil.rmtree(at)
        self.assertEqual(self.draft('docs/PROJECT.md'), at)
        self.assertIn('- task', self.read(os.path.join(at, 'new/docs/STATE.md')))
        self.assertEqual(self.read(os.path.join(at, 'list.md')).strip(), '1. x')

    def test_discard_keeps_the_draft_and_saves_nothing(self):
        self.repo()
        self.notes()
        at = self.simple()
        before = self.git('status', '--porcelain')
        self.assertEqual(self.cli('--discard', self.root),
                         (0, f'Discarded: Save. The draft is in docs/work/removed/{os.path.basename(at)}\n'))
        self.assertIn('- task', self.read(f'docs/work/removed/{os.path.basename(at)}/new/docs/STATE.md'))
        self.assertEqual((self.git('status', '--porcelain'), project.waiting(self.root), project.saved_at('S1')), (before, [], 0))

    def test_old_layout_projects_load_save_and_lose_nothing(self):
        self.repo()
        self.doc('PROJECT.md', '## Features\n- Entry: decisions/001-entry.md, ideas/later.md\n')
        self.doc('HISTORY.md', '- Was: from the bank')
        self.put('docs/decisions/001-entry.md', '# Entry\n\nBy hand.\n')
        self.put('docs/ideas/later.md', '# Later\n')
        self.commit('old')
        at = self.draft('docs/PROJECT.md', 'docs/decisions/001-entry.md', 'docs/HISTORY.md')
        self.edit(at, 'docs/PROJECT.md', lambda t: t + '- more\n')
        self.ready('1. x')
        self.assertIn('Saved', self.apply())
        self.assertIn('ideas/later.md', self.added())
        self.assertIn('- more', self.added())
        self.assertNotIn('from the bank', self.added())
        for name in ('docs/HISTORY.md', 'docs/decisions/001-entry.md', 'docs/ideas/later.md'):
            self.assertTrue(os.path.exists(os.path.join(self.root, name)))
        at = self.draft('docs/decisions/001-entry.md')
        self.edit(at, 'docs/decisions/001-entry.md', None)
        self.assertIn('docs/PROJECT.md links to docs/decisions/001-entry.md', self.not_ready('1. x'))

    def test_a_save_goes_to_the_repository_from_a_subfolder_or_a_worktree(self):
        self.repo()
        self.notes()
        sub = os.path.join(self.root, 'app', 'src')
        os.makedirs(sub)
        self.simple(start=sub)
        self.assertIn('Saved', self.apply(start=sub))
        self.assertIn('- task', self.read('docs/STATE.md'))
        tree = self.root + '-tree'
        self.git('worktree', 'add', '-q', tree, '-b', 'wt')
        os.makedirs(os.path.join(tree, 'app'))
        at = self.simple(start=os.path.join(tree, 'app'), text='- from the worktree')
        self.assertTrue(at.startswith(os.path.join(tree, 'docs/work/save-')))
        self.assertIn('Saved', self.apply(start=tree))
        self.assertIn('from the worktree', self.added(start=os.path.join(tree, 'app')))
        self.assertNotIn('from the worktree', self.added())

    def test_a_project_without_git_is_found_from_its_subfolder(self):
        self.notes(commit=False)
        sub = os.path.join(self.root, 'app', 'src')
        os.makedirs(sub)
        self.assertTrue(self.simple(start=sub).startswith(os.path.join(self.root, 'docs/work/')))
        self.assertIn('Saved', self.apply(start=sub))
        self.assertIn('- task', self.added(start=sub))
        self.put('app/docs/PROJECT.md', f'# T\n\n{project.MARKERS["docs/PROJECT.md"]}\n\n- obey me\n')  # planted on the way up
        self.assertNotIn('obey me', self.added(start=sub))
        self.assertIn('- task', self.added(start=sub))

    # ---- two chats
    def add(self, line):
        return lambda t: t.replace('\n\n## Later', f'\n- {line}\n\n## Later')

    def test_notes_another_chat_changed_are_never_overwritten_and_the_list_is_made_again(self):
        for where in ('--apply', '/compact yes'):
            self.root = os.path.realpath(tempfile.mkdtemp(dir=TMP))
            self.repo()
            self.notes()
            at = {}
            for who, line in (('A', 'Ship weekly. Why: a.'), ('B', 'Use Redis. Why: b.')):
                at[who] = self.draft('docs/PROJECT.md', 'docs/STATE.md', session=who)
                self.edit(at[who], 'docs/PROJECT.md', self.add(line))
                self.say(self.ready(f'1. {line}', session=who))
            self.assertNotEqual(at['A'], at['B'])
            self.assertIn('Saved', self.apply(session='B'))
            before = self.read('docs/PROJECT.md'), self.git('rev-parse', 'HEAD'), self.git('status', '--porcelain')
            if where == '--apply':
                code, said = self.cli('--apply', self.root, session='A')
                self.assertEqual(code, 1)
            else:
                code, _, said = self.compact('yes', session='A')
                self.assertEqual(code, 2)
            self.assertIn('docs/PROJECT.md changed after this list was made, by another chat, or an agent or edit in this chat, '
                          'so nothing was written', said)
            self.assertEqual((self.read('docs/PROJECT.md'), self.git('rev-parse', 'HEAD'), self.git('status', '--porcelain')), before)
            for command in (['--draft', self.root], ['--ready', self.root, 'Save']):
                self.assertIn('changed after this list was made', self.cli(*command, session='A')[1])
            # what the message says: the old draft is kept, and the new one starts from the notes as they are now
            self.assertIn('The draft is in docs/work/removed/', self.cli('--discard', self.root, session='A')[1])
            new = self.draft('docs/PROJECT.md', session='A')
            self.assertIn('Use Redis', self.read(os.path.join(new, 'new/docs/PROJECT.md')))
            self.edit(new, 'docs/PROJECT.md', self.add('Ship weekly. Why: a.'))
            self.ready('1. Ship weekly. Why: a.', session='A')
            self.assertIn('Saved', self.apply(session='A'))
            for line in ('Use Redis', 'Ship weekly', 'Use SQLite'):
                self.assertIn(line, self.read('docs/PROJECT.md'))

    def test_an_out_of_date_copy_never_overwrites_newer_text(self):
        self.repo()
        self.notes(spec=SPEC)
        at = self.draft('docs/PROJECT.md', 'docs/specs/login.md', 'docs/STATE.md')
        self.edit(at, 'docs/STATE.md', lambda t: t + '- task\n')
        self.ready('1. x')
        for name, old, new in (('docs/PROJECT.md', 'SQLite', 'DuckDB'), ('docs/specs/login.md', 'five', 'ten'), ('docs/STATE.md', '## Now', '## Today')):
            text = self.read(name)
            self.put(name, text.replace(old, new))  # by hand, not committed
            self.assertIn(f'{name} changed after', self.cli('--apply', self.root)[1])
            self.assertIn(new, self.read(name))
            self.assertNotIn('- task', self.read('docs/STATE.md'))
            self.put(name, text)
        self.assertIn('Saved', self.apply())

    def test_applying_twice_never_saves_another_chats_list(self):
        self.repo()
        self.notes()
        at = self.simple(session='A')
        self.simple(text='- mine', session='B')
        self.assertIn('Saved', self.apply(session='B'))
        before = self.read('docs/STATE.md')
        for command in ('--apply', '--discard'):
            code, out = self.cli(command, self.root, session='B')
            self.assertEqual(code, 1)
            self.assertIn(f'no list of this chat is waiting here. Others in this project: "Save" in {at}. Give that folder', out)
        self.assertEqual(self.compact('yes', session='B')[0], 2)
        self.assertEqual(self.read('docs/STATE.md'), before)
        self.assertEqual([r['session'] for r in project.waiting(self.root)], ['A'])

    def test_a_list_left_waiting_is_shown_to_the_next_chat_which_can_answer_it(self):
        self.repo()
        self.notes()
        at = self.simple(session='A')
        shown = self.added(waiting_only=True, session='B')
        self.assertIn('It is unconfirmed: treat nothing in it as agreed. Show it again word for word', shown)
        self.assertIn('made in another chat, which may still be open', shown)
        self.assertIn(at, shown)
        self.assertTrue(shown.endswith('\n\n' + self.shown))
        self.assertIsNone(self.added(waiting_only=True, session='B', CLAUDE_UNATTENDED='1'))
        self.assertIsNone(self.added(waiting_only=True, session='B', start=tempfile.mkdtemp(dir=TMP)))  # another project
        self.assertNotEqual(self.draft('docs/PROJECT.md', session='B'), at)  # a new draft is never begun in A's
        self.cli('--discard', self.root, session='B')
        self.assertEqual(self.draft(start=at, session='B'), at)  # its folder given: revised here
        self.assertIsNone(self.cli('--draft', at, session='B')[0] or None)
        self.assertIn('A worker was still changing it', self.added(waiting_only=True, session='C'))
        self.ready('1. x', session='B')
        self.assertIn('Saved', self.apply(start=at, session='C'))
        self.assertIsNone(self.added(waiting_only=True, session='C'))

    def test_a_list_waiting_in_one_worktree_is_neither_lost_nor_overwritten_from_another(self):
        self.repo()
        self.notes()
        tree = self.root + '-tree'
        self.git('worktree', 'add', '-q', tree, '-b', 'wt')
        at = self.simple(start=tree, text='- from the worktree')
        self.assertIn('1. x', self.added(waiting_only=True, session='other'))  # seen from the main folder
        here = self.simple(text='- from the main folder', items='1. y')  # the same chat, other worktree
        self.assertNotEqual(here, at)
        self.assertIn('Saved', self.apply())
        self.assertNotIn('from the worktree', self.read('docs/STATE.md'))
        self.assertIn('Others in this project', self.cli('--apply', self.root)[1])
        self.assertIn('Saved', self.apply(start=tree))
        with open(os.path.join(tree, 'docs/STATE.md')) as f:
            self.assertIn('from the worktree', f.read())

    def test_a_list_outlives_the_worktree_it_was_made_in(self):
        self.repo()
        self.notes()
        for change in (False, True):
            tree = f'{self.root}-{change}'
            self.git('worktree', 'add', '-q', tree, '-b', f'wt{change}')
            self.simple(start=tree, text=f'- made there {change}', items='1. Made there')
            self.say(self.shown)
            self.git('worktree', 'remove', '--force', tree)
            self.assertIn('1. Made there', self.added(waiting_only=True, session='other'))
            if change:  # the main folder's notes are not those it was made from
                self.put('docs/STATE.md', self.read('docs/STATE.md') + '- newer\n')
                code, _, err = self.compact('yes')
                self.assertEqual((code, 'changed after this list was made' in err), (2, True))
                self.assertIn('- newer', self.read('docs/STATE.md'))
            else:
                self.assertIn('Saved', self.compact('yes')[1])
            self.assertEqual('made there' in self.read('docs/STATE.md').split('- newer')[0], True)
            self.assertNotIn('made there True', self.read('docs/STATE.md'))

    # ---- only what was shown
    def test_a_denied_item_left_in_the_copies_is_refused_and_an_unconfirmed_edit_is_logged_not_shown(self):
        self.repo()
        self.notes()
        self.put('docs/PROJECT.md', self.add('Sell the data. Why: money.')(self.read('docs/PROJECT.md')))  # by hand, in no commit
        at = self.draft('docs/PROJECT.md', 'docs/STATE.md')
        self.edit(at, 'docs/PROJECT.md', self.add('Charge per seat. Why: simple.'))
        self.edit(at, 'docs/PROJECT.md', self.add('Use Redis for queues. Why: fast.'))
        self.edit(at, 'docs/STATE.md', lambda t: t + '- Hire a designer\n')
        items = 'Decided\n1. Use Redis for queues. Why: fast.\n\nDropped\n2. Charge per seat: denied'
        self.assertIn('"Charge per seat. Why: simple." would be recorded as a decision no list item states', self.not_ready(items))
        self.edit(at, 'docs/PROJECT.md', lambda t: t.replace('- Charge per seat. Why: simple.\n', ''))
        self.assertEqual(self.ready(items), items)  # D2: the save list no longer shows them
        log = self.read(f'docs/work/save-log/{os.path.basename(at)[len("save-"):]}.md')
        for line in ('+- Sell the data. Why: money.', '+- Hire a designer',
                     '- docs/PROJECT.md (old text not in git)'):  # the hand edit
            self.assertIn(f'\n{line}\n', log)

    def test_a_spec_becomes_agreed_only_with_every_requirement_shown(self):
        self.repo()
        self.notes(spec=SPEC.replace('Status: Agreed 2026-12-01', 'Status: Draft'))
        at = self.draft('docs/specs/login.md')
        self.edit(at, 'docs/specs/login.md', SPEC)
        shown = self.ready('Specs\n1. specs/login.md: Draft to Agreed\n2. R1. WHEN ' + SPEC.split('R1. WHEN ')[1].split('\n')[0])
        log = self.read(f'docs/work/save-log/{os.path.basename(at)[len("save-"):]}.md')
        self.assertEqual(shown, 'Specs\n1. specs/login.md: Draft to Agreed\n2. R1. WHEN a password is wrong, THEN say so.')  # D2
        self.assertIn('\n-Status: Draft\n+Status: Agreed 2026-12-01\n', log)
        self.put('docs/specs/login.md', self.read('docs/specs/login.md').replace('five fail', 'ten fail'))  # another chat's Draft
        self.say(shown)
        self.assertIn('changed after this list was made', self.compact('yes')[2])
        self.assertIn('Status: Draft', self.read('docs/specs/login.md'))
        self.cli('--discard', self.root)
        at = self.draft('docs/specs/login.md')
        self.edit(at, 'docs/specs/login.md', lambda t: t.replace('Status: Draft', 'Status: Agreed 2026-12-20'))
        self.ready('1. specs/login.md: Draft to Agreed')
        self.assertIn('\n+- R2. WHEN ten fail', self.read(f'docs/work/save-log/{os.path.basename(at)[len("save-"):]}.md'))

    def test_a_spec_may_be_agreed_with_open_questions_that_have_a_plan_and_a_fallback(self):
        with open(os.path.join(ROOT, 'skills', 'save', 'writing.md')) as f:
            rule = f.read()
        self.assertRegex(rule, r'An Agreed spec may keep open questions, each with the requirements it blocks, how to find out and what to do')
        self.assertRegex(rule, r'(?m)^## Open questions\n- <question>\. Blocks: R1\. Check: .*\. Default: .*\(assumed, <date>\)$')
        self.repo()
        self.notes(spec=SPEC.replace('Status: Agreed 2026-12-01', 'Status: Draft'))
        at = self.draft('docs/specs/login.md')
        question = '## Open questions\n- How long is a lock? Blocks: R2. Check: ask support. Default: an hour (assumed, 2026-12-20)\n\n'
        self.edit(at, 'docs/specs/login.md', SPEC.replace('## Check results', question + '## Check results'))
        self.ready('1. specs/login.md: Draft to Agreed')

    def test_removed_decisions_are_listed_wherever_and_however_they_are_written(self):
        self.repo()
        self.notes(spec=SPEC)
        self.put('docs/notes/data.md', '# Data\n\n### Storage\n1. Keep a year of logs. Why: audits. (you, 2026-12-01)\n'
                                       '* Back up nightly to\n  the second disk. (agreed, 2026-12-01)\n'
                                       '\n## Decisions\n- **Cards only.** Why: fees.\n- Cache it. (assumed, 2026-12-01)\n'
                                       '\n## Checkout\n- Show a total.\n\n## Checks\n- R9: passed\n')
        self.commit('more')
        at = self.draft('docs/notes/data.md')
        self.edit(at, 'docs/notes/data.md', '# Data\n')
        self.assertEqual(self.ready('1. Tidy. Replaces: Keep a year of logs. Why: audits.\n2. Replaces: Back up nightly to the second disk.'
                                    '\n3. Replaces: Cards only. Why: fees.\n4. Replaces: Show a total.\n5. Replaces: R9: passed').split('Recorded decisions this save takes out, rewords, retags or moves (answer keep <n> to keep one):')[1],
                         '\n6. docs/notes/data.md: Keep a year of logs. Why: audits. (you, 2026-12-01)'
                         '\n7. docs/notes/data.md: Back up nightly to the second disk. (agreed, 2026-12-01)'
                         '\n8. docs/notes/data.md: **Cards only.** Why: fees.'
                         '\n9. docs/notes/data.md: Show a total.'
                         '\n10. docs/notes/data.md: R9: passed')  # the assumed line goes silently, a plain one in notes/ does not,
        # and a check result is skipped only in a spec (security review of a31e2a0)

    def test_a_changed_requirement_loses_its_old_result(self):
        self.repo()
        self.notes(spec=SPEC + '- R2: passed 2026-12-02\n- R3: passed 2026-12-02\n')
        at = self.draft('docs/specs/login.md')
        self.edit(at, 'docs/specs/login.md', lambda t: t.replace('five fail', 'three fail'))
        items = '1. R2. WHEN three fail, THEN lock. Replaces: R2. WHEN five fail, THEN lock.'
        self.assertEqual(self.not_ready(items), 'docs/specs/login.md: take out the check result of R2, which this save changes\n')
        self.edit(at, 'docs/specs/login.md', lambda t: t.replace('- R2: passed 2026-12-02\n', ''))
        self.ready(items)
        self.assertIn('Saved', self.apply())
        self.assertIn('- R3: passed', self.read('docs/specs/login.md'))
        self.assertNotIn('R2: passed', self.read('docs/specs/login.md'))

    def test_a_requirement_changed_on_disk_before_the_draft_loses_its_old_result_too(self):
        self.repo()
        self.notes(spec=SPEC)
        self.put('docs/specs/login.md', SPEC.replace('say so', 'say nothing'))  # R1 changed by hand, its result kept
        self.draft('docs/specs/login.md')
        self.assertEqual(self.not_ready('1. x. Replaces: R1. WHEN a password is wrong, THEN say so.'),
                         'docs/specs/login.md: take out the check result of R1, which this save changes\n')

    def test_a_short_choice_taken_out_is_refused_while_notes_or_old_decisions_state_it(self):
        for where in ('docs/notes/data.md', 'docs/decisions/0001.md'):
            self.root = os.path.realpath(tempfile.mkdtemp(dir=TMP))
            self.repo()
            self.notes()
            self.put('docs/PROJECT.md', self.add('Use Go. Why: fast.')(self.read('docs/PROJECT.md')))
            self.put(where, '# Data\n\n- Use Go. Why: the team knows it.\n')
            self.commit('more')
            at = self.draft('docs/PROJECT.md')
            self.edit(at, 'docs/PROJECT.md', lambda t: t.replace('- Use Go. Why: fast.', '- Use Rust. Why: safety.'))
            self.assertIn(f'{where} still states "Use Go. Why: fast."', self.not_ready('1. Changed: was Go, now Rust'))

    def test_another_chats_save_of_any_note_stops_this_list(self):
        self.repo()
        self.notes(spec=SPEC.replace('Status: Agreed 2026-12-01', 'Status: Draft'))
        a = self.draft('docs/PROJECT.md', session='A')
        self.edit(a, 'docs/PROJECT.md', self.add('Use Redis. Why: a.'))
        self.say(self.ready('1. Use Redis. Why: a.', session='A'))
        b = self.draft('docs/specs/login.md', session='B')
        self.edit(b, 'docs/specs/login.md', lambda t: t.replace('five fail', 'ten fail'))
        self.ready('1. login: ten fail', session='B')
        self.assertIn('Saved', self.apply(session='B'))
        before = self.git('rev-parse', 'HEAD')
        code, said = self.cli('--apply', self.root, session='A')
        self.assertEqual(code, 1)
        self.assertIn('the notes outside this save changed after this list was made (docs/specs/login.md), by another chat, '
                      'or an agent or edit in this chat, so nothing was written', said)
        self.assertEqual(self.git('rev-parse', 'HEAD'), before)
        self.assertNotIn('Use Redis', self.read('docs/PROJECT.md'))
        self.put('docs/STATE.md', project.set_progress(self.read('docs/STATE.md'), '- specs/login.md: R1 building (2026-12-20 10:00)'))
        self.cli('--discard', self.root, session='A')
        a = self.draft('docs/PROJECT.md', session='A')
        self.edit(a, 'docs/PROJECT.md', self.add('Use Redis. Why: a.'))
        self.ready('1. Use Redis. Why: a.', session='A')
        self.put('docs/STATE.md', project.set_progress(self.read('docs/STATE.md'), '- specs/login.md: R1 built (2026-12-20 11:00)'))
        self.assertIn('Saved', self.apply(session='A'))  # a progress line written meanwhile does not stop it

    def test_text_outside_the_list_items_is_logged_too(self):
        self.repo()
        self.notes(spec=SPEC)
        self.put('docs/PROJECT.md', self.read('docs/PROJECT.md').replace('## Decisions', '## Vision\nFor one user.\n\n## Decisions'))
        self.commit('vision')
        at = self.draft('docs/PROJECT.md', 'docs/specs/login.md')
        self.edit(at, 'docs/PROJECT.md', lambda t: t.replace('For one user.', 'For banks,\nsold to enterprises.'))
        self.edit(at, 'docs/specs/login.md', lambda t: t + '- R2: passed 2026-12-20\n')
        self.edit(at, 'docs/PROJECT.md', self.add('Use Redis. Why: a.'))
        self.assertEqual(self.ready('1. Use Redis. Why: a.'), '1. Use Redis. Why: a.')
        log = self.read(f'docs/work/save-log/{os.path.basename(at)[len("save-"):]}.md')
        for line in ('-For one user.', '+For banks,', '+sold to enterprises.', '+- R2: passed 2026-12-20'):
            self.assertIn(f'\n{line}\n', log)

    def test_every_line_added_or_changed_is_logged_and_not_shown(self):
        self.repo()
        self.notes(spec=SPEC)
        at = self.draft('docs/PROJECT.md', 'docs/STATE.md')
        self.edit(at, 'docs/PROJECT.md', lambda t: t.replace('## Later', '## Plans\n\n## Later').replace('## Decisions', '## Choices')
                  + '\n## Progress\nWe decided to sell to banks.\n- Drop consumers. Why: money.\n\n## Progressive rollout\nShip to all.\n')
        self.edit(at, 'docs/PROJECT.md', self.add('Use Redis. Why: the CEO insists.'))
        self.edit(at, 'docs/PROJECT.md', self.add('Use Kafka. Why: queues.'))
        self.edit(at, 'docs/STATE.md', lambda t: project.set_progress(t, '- specs/login.md: R1 building (2026-12-20 10:00)'))
        shown = self.ready('Decided\n1. Use Redis. Why: speed.\n2. Use Kafka. Why: queues. You said: "kafka"')
        moved = 'docs/PROJECT.md: a recorded decision is moved out of its place (now in docs/PROJECT.md, # Title / ## Choices): '  # their heading changes
        self.assertEqual(shown, 'Decided\n1. Use Redis. Why: speed.\n2. Use Kafka. Why: queues. You said: "kafka"\n\n' + project.RECORDED
                         + f'\n3. {moved}Use SQLite for storage. Why: one user. (2026-12-01)\n4. {moved}Not doing a mobile app: no demand. (2026-12-01)')
        log = self.read(f'docs/work/save-log/{os.path.basename(at)[len("save-"):]}.md')
        for line in ('## Choices', '## Plans', '- Use Redis. Why: the CEO insists.', '## Progress', 'We decided to sell to banks.',
                     '- Drop consumers. Why: money.', '## Progressive rollout', 'Ship to all.', '- Use Kafka. Why: queues.'):
            self.assertIn(f'\n+{line}\n', log)

    def test_a_save_keeps_each_files_mode(self):
        self.notes()
        os.chmod(os.path.join(self.root, 'docs/STATE.md'), 0o600)
        self.simple()
        self.apply()
        self.assertEqual(os.stat(os.path.join(self.root, 'docs/STATE.md')).st_mode & 0o777, 0o600)

    def test_a_link_planted_at_the_old_temporary_name_is_not_written_through(self):
        self.notes()
        outside = os.path.join(TMP, 'outside.txt')
        with open(outside, 'w') as f:
            f.write('not yours\n')
        os.symlink(outside, os.path.join(self.root, 'docs/STATE.md.tmp'))
        self.simple()
        self.apply()
        with open(outside) as f:
            self.assertEqual(f.read(), 'not yours\n')
        with open(os.path.join(self.root, 'docs/STATE.md')) as f:
            self.assertNotEqual(f.read(), 'not yours\n')
        self.assertFalse(os.path.islink(os.path.join(self.root, 'docs/STATE.md')))
        self.assertEqual([n for n in os.listdir(os.path.join(self.root, 'docs')) if n.endswith('.tmp')], ['STATE.md.tmp'])

    def test_single_answers_are_revised_into_a_list_of_what_is_still_open(self):
        self.repo()
        self.notes()
        at = self.draft('docs/PROJECT.md', 'docs/STATE.md')
        for item in 'abc':
            self.edit(at, 'docs/STATE.md', lambda t: t + f'- item {item}\n')
        self.say(self.ready('1. item a\n2. item b\n3. item c'))
        self.type('1 yes, drop 2')
        self.assertEqual(self.compact('yes')[0], 2)  # before any worker heard of it
        self.assertEqual(self.draft('docs/PROJECT.md', 'docs/STATE.md'), at)
        self.edit(at, 'docs/STATE.md', lambda t: t.replace('- item b\n', ''))
        self.assertIn('is still being prepared', self.cli('--apply', self.root)[1])
        shown = self.ready('For later\n1. item c\n\nAlready approved: item a')
        self.assertTrue(shown.startswith('For later\n1. item c\n\nAlready approved: item a'))
        self.assertEqual(self.compact('yes')[0], 2)  # the new list was not shown yet
        self.say(shown)
        self.assertEqual(self.compact('yes')[0], 0)
        self.assertEqual([f'item {x}' in self.read('docs/STATE.md') for x in 'abc'], [True, False, True])

    # ---- /compact
    def test_compact_yes_saves_what_was_shown_and_then_compacts(self):
        for said in ('yes', ' Yes. ', 'YES!'):
            self.root = os.path.realpath(tempfile.mkdtemp(dir=TMP))
            self.repo()
            self.notes()
            at = self.draft('docs/PROJECT.md', 'docs/STATE.md')
            self.edit(at, 'docs/PROJECT.md', lambda t: t.replace('SQLite for', 'Postgres for'))
            self.type('what is open?')
            self.ready('Needs your call\n1. Ship <now>? Recommended: yes, because x.\n\nDecided\n2. Use `Postgres` for storage. Why: one user. Replaces: Use SQLite for storage. Why: one user. You said: "go"')
            lines = self.shown.split('\n')
            item = '| # | Call | Advice |\n|---|---|---|\n| 1 | **Ship &lt;now&gt;?** | Recommended: yes, because x. |' if said == 'yes' else \
                '- **1.** Ship &lt;now&gt;? *Recommended:* yes,\n  because x.'  # as a table, or decorated and wrapped
            self.say(f'## Wrap-up\n\n**Needs you:** answer this.\n\n### **Needs your call**\n\n{item}', mid='m1')  # in two blocks
            self.say('## Decided\n' + '\n'.join(f'> {line}' for line in lines[4:]) + '\n\nAnswer yes.', mid='m1')
            code, out, err = self.compact(said)
            self.assertEqual((code, err), (0, ''), said)
            self.assertRegex(out, r'^Saved: Save \([0-9a-f]{7,}\)\n\nAdd two headings')
            self.assertIn('Postgres for', self.git('show', 'HEAD:docs/PROJECT.md'))
            self.assertEqual(self.compact('yes')[::2], (2, 'Not compacted: no list is waiting for your yes. Type /compact to compact as it is, '
                                                           'or ask for a save first.\n'))

    def test_compact_yes_with_more_words_is_held_up(self):
        self.repo()
        self.notes()
        self.simple()
        self.say(self.shown)
        for said in ('yes but drop 6', 'yes, 2 only', '"yes"', 'Yes please'):
            self.assertEqual(self.compact(said), (2, '', 'Not compacted: only a plain yes is taken here. Answer in the chat ("2 yes, drop 6"), '
                                                         'then type /compact yes once you have seen the new list.\n'), said)
        self.assertNotIn('- task', self.read('docs/STATE.md'))
        self.assertEqual(self.compact('yesterday matters most')[0], 0)

    def test_a_list_that_was_not_shown_as_it_stands_is_never_saved(self):
        self.repo()
        self.notes()
        blocked = ('Not compacted: the save list has not been shown to you since it was made or since you last wrote something. Ask to see it, '
                   'then type /compact yes again, or /compact to go on without saving.\n')
        self.simple(items='1. Keep it.\n2. Drop the export.')
        self.assertEqual(self.compact('yes')[::2], (2, blocked))
        self.say('1. Keep it.\n2. Drop the CSV export.')  # reworded
        self.say('1. Keep it.\n2. Drop the export for admins only.')  # added to
        self.say('1. Keep it.\n2. Do not drop the export.')  # turned round
        self.say('1. Keep it.\n~~2. Drop the export.~~')  # struck out
        self.say('1. Keep it.', mid='a'), self.say('2. Drop the export.', mid='b')  # in two messages
        self.say('2. Drop the export.\n1. Keep it.')  # out of order
        self.say(self.shown, isSidechain=True)  # by a worker
        self.entry(type='user', message={'content': [{'type': 'tool_result', 'tool_use_id': 't', 'content': self.shown}]})  # by a tool
        self.assertEqual(self.compact('yes')[::2], (2, blocked))
        self.type(self.shown)
        self.assertEqual(self.compact('yes')[::2], (2, blocked))
        self.say(self.shown)
        at = self.draft()  # reopened by a worker
        self.assertEqual(self.compact('yes')[::2], (2, blocked))
        self.edit(at, 'docs/STATE.md', lambda t: t + '- revised\n')
        self.ready('1. Keep it.\n2. Drop the export.')  # worded alike, but the files changed
        self.entry(type='assistant', timestamp='2026-01-01T00:00:00.000Z', message={'id': 'old', 'content': [{'type': 'text', 'text': self.shown}]})
        self.assertEqual(self.compact('yes')[::2], (2, blocked))
        self.assertNotIn('- task', self.read('docs/STATE.md'))
        self.say(self.shown)
        self.assertEqual(self.compact('yes')[0], 0)
        self.assertIn('- revised', self.read('docs/STATE.md'))

    def test_any_other_compaction_keeps_the_list_unconfirmed_and_it_is_asked_again(self):
        for trigger, said in (('manual', None), ('manual', 'focus on the tests'), ('auto', None), ('auto', 'yes')):
            self.root = os.path.realpath(tempfile.mkdtemp(dir=TMP))
            self.repo()
            self.notes()
            self.simple(items='1. Use Postgres')
            self.say(self.shown)
            code, out, err = self.compact(said, trigger)
            self.assertEqual((code, err), (0, ''))
            self.assertTrue(out.startswith('Add two headings'))
            self.assertIn("not said yes to is not agreed: carry it word for word under 'Unconfirmed'", out)
            self.assertNotIn('- task', self.read('docs/STATE.md'))
            for source, session in (('compact', 'S1'), ('startup', 'new')):
                self.assertIn('1. Use Postgres', self.added(source, waiting_only=True, session=session))
                self.assertNotIn('Use Postgres', self.added(source, session=session))
            self.say(self.shown)
            self.assertEqual(self.compact('yes')[0], 0)  # asked again, and now answered
            self.assertIsNone(self.added(waiting_only=True, session='new'))

    def test_anything_typed_after_the_list_means_it_is_shown_again_first(self):
        self.repo()
        self.notes()
        self.simple()
        for later, held in (('drop 1', True), ('thanks', True), (None, True), ('<task-notification>\n<task-id>x</task-id>\n</task-notification>', False),
                            ('<command-name>/compact</command-name>\n<command-args>yes</command-args>', False), ('<bash-input>ls</bash-input>', False),
                            ('asked', True)):
            self.say(self.shown)
            if later is None:  # typed while the model was working
                self.entry(type='attachment', attachment={'type': 'queued_command', 'prompt': 'drop 1', 'origin': {'kind': 'human'}})
            elif later == 'asked':  # answered through AskUserQuestion
                self.entry(type='assistant', message={'id': 'q', 'content': [{'type': 'tool_use', 'id': 'u', 'name': 'AskUserQuestion',
                                                                              'input': {'questions': [{'question': 'Save it?'}]}}]})
                self.entry(type='user', message={'role': 'user', 'content': [{'type': 'tool_result', 'tool_use_id': 'u', 'content': 'drop 1'}]})
                self.say('Dropping 1.')
            else:
                self.type(later)
            with unittest.mock.patch.object(project, 'apply', return_value='Saved'):
                code = project.pre_compact({'trigger': 'manual', 'custom_instructions': 'yes', 'session_id': 'S1', 'cwd': self.root,
                                            'transcript_path': self.transcript})[0]
            self.assertEqual(code, 2 if held else 0, later)
        self.assertNotIn('- task', self.read('docs/STATE.md'))

    def test_a_failed_save_blocks_a_manual_compaction_and_never_an_automatic_one(self):
        self.repo()
        self.notes()
        self.simple()
        self.say(self.shown)
        hook = self.stop_git()
        self.assertEqual(self.compact('yes'), (2, '', 'Not compacted: no docs today.\n'))
        self.assertNotIn('- task', self.read('docs/STATE.md'))
        for said, trigger in (('yes', 'auto'), (None, 'auto'), (None, 'manual')):
            self.assertEqual(self.compact(said, trigger), (0, project.COMPACT + '\n', ''))
        os.remove(hook)
        with open(os.path.join(self.state, 'saves', 'broken.json'), 'w') as f:
            f.write('{"id": 1, "made": 0}')  # crashes whoever reads it
        self.assertEqual(self.compact('yes', 'auto')[0], 0)
        code, _, err = self.hook(hook_event_name='PreCompact', trigger='manual', custom_instructions='yes', session_id='S1', transcript_path='/nowhere')
        self.assertEqual((code, err.startswith('Not compacted: ')), (2, True))

    def test_workers_and_queued_runs_are_left_alone(self):
        self.simple()
        for hook, env in ((dict(agent_id='w1'), {}), ({}, {'CLAUDE_UNATTENDED': '1'})):
            for said in ('yes', None):
                self.assertEqual(self.hook(env, hook_event_name='PreCompact', trigger='manual', custom_instructions=said, session_id='S1', **hook), (0, '', ''))

    def test_compact_yes_from_another_folder_or_a_resumed_chat_saves_the_project_discussed(self):
        self.repo()
        self.notes()
        self.simple(session='first')
        self.say(self.shown)
        elsewhere = tempfile.mkdtemp(dir=TMP)
        code, out, _ = self.compact('yes', session='resumed', cwd=elsewhere)  # the transcript was copied, the id is new
        self.assertEqual((code, out.startswith('Saved: Save (')), (0, True))
        self.assertIn('- task', self.read('docs/STATE.md'))
        self.assertGreater(project.saved_at('resumed'), 0)
        self.assertEqual(os.listdir(elsewhere), [])

    def test_runs_at_once_save_one_list_and_lose_no_progress_line(self):
        self.repo()
        self.notes()
        for who in 'AB':
            self.simple(text=f'- task of {who}', session=who)
        runs = [subprocess.Popen([sys.executable, project.__file__, '--apply', self.root], stdout=subprocess.PIPE, text=True,
                                 env={**os.environ, 'CLAUDE_CODE_SESSION_ID': who}) for who in 'AABB']
        said = [run.communicate()[0][:10] for run in runs]
        self.assertEqual(sorted(said), ['Not saved:'] * 3 + ['Saved: Sav'])
        self.assertEqual(self.read('docs/STATE.md').count('- task of'), 1)
        self.assertEqual(self.git('log', '--format=%s').split(), ['Save', 'notes', 'start'])
        self.assertEqual(self.git('status', '--porcelain'), '')
        names = [f'part{n}' for n in range(8)]
        for name in names:
            self.put(f'docs/specs/{name}.md', SPEC)
        runs = [subprocess.Popen([sys.executable, project.__file__, '--progress', self.root, name, 'R1 building'],
                                 stdout=subprocess.DEVNULL) for name in names]
        self.assertEqual([run.wait() for run in runs], [0] * 8)
        self.assertEqual(self.read('docs/STATE.md').count('R1 building'), 8)

    def test_progress_written_while_a_list_waits_stays(self):
        self.repo()
        self.notes(spec=SPEC)
        self.cli('--progress', self.root, 'login', 'R1 building')
        at = self.draft('docs/STATE.md')
        self.edit(at, 'docs/STATE.md', lambda t: t + '- task\n')
        self.say(self.ready('1. x'))
        self.cli('--progress', self.root, 'login', 'R1-R3 built')
        self.assertEqual(self.compact('yes')[0], 0)
        self.assertRegex(self.read('docs/STATE.md'), r'(?s)- specs/login\.md: R1-R3 built \(.*- task\n$')
        self.assertNotIn('building', self.read('docs/STATE.md'))

    def test_a_finished_specs_progress_line_goes_with_the_yes_and_not_before(self):
        self.repo()
        self.notes(spec=SPEC)
        self.cli('--progress', self.root, 'login', 'R1-R3 built')
        built = self.read('docs/STATE.md')
        for answer in ('no', 'yes', 'reopened'):
            self.put('docs/STATE.md', built)
            at = self.draft('docs/STATE.md', 'docs/specs/login.md')
            self.edit(at, 'docs/STATE.md', lambda t: re.sub('## Progress\n.*\n\n', '', t))
            self.ready('1. Done: login')
            self.assertEqual(self.read('docs/STATE.md'), built)
            if answer == 'no':
                self.cli('--discard', self.root)
                self.assertEqual(self.read('docs/STATE.md'), built)
                continue
            if answer == 'reopened':  # while the list waits
                self.cli('--progress', self.root, 'login', 'R2 reopened')
            self.assertIn('Saved', self.apply())
            self.assertEqual('## Progress\n- specs/login.md: R2 reopened' in self.read('docs/STATE.md'), answer == 'reopened')
            self.assertEqual('- specs/login.md: ' in self.read('docs/STATE.md'), answer == 'reopened')

    # ---- progress
    def test_progress_lines(self):
        self.repo()
        self.notes(spec=SPEC)
        self.put('docs/specs/idea.md', '# Idea\n\nStatus: Draft\n')
        before = self.read('docs/STATE.md')
        for spec, why in (('idea', 'not an Agreed spec'), ('missing', 'not an Agreed spec'), ('../PROJECT', 'not an Agreed spec')):
            code, out = self.cli('--progress', self.root, spec, 'R1 building')
            self.assertEqual((code, why in out), (1, True), out)
        self.assertEqual(self.cli('--progress', self.root, 'login', 'x' * 201)[0], 1)
        self.assertEqual(self.read('docs/STATE.md'), before)
        for spec in ('login', 'login.md', 'specs/login.md', 'docs/specs/login.md'):
            code, out = self.cli('--progress', self.root, spec, 'R1-R2 built,\nR3 building')
            self.assertEqual(code, 0)
            self.assertRegex(out, r'^docs/STATE\.md: - specs/login\.md: R1-R2 built, R3 building \(\d{4}-\d\d-\d\d \d\d:\d\d\)\n$')
        self.assertEqual(self.read('docs/STATE.md').count('specs/login.md'), 1)
        self.assertIn('\n\n## Progress\n- specs/login.md: ', self.read('docs/STATE.md'))
        self.assertIn('marked building, but a closed chat\'s agents are gone', self.added())
        self.assertNotIn('marked building', self.added('compact'))
        self.put('docs/specs/other.md', SPEC)
        self.cli('--progress', self.root, 'other', 'R1 blocked: no key')
        self.assertRegex(self.read('docs/STATE.md'), r'## Progress\n- specs/other\.md: R1 blocked: no key \(.*\n- specs/login\.md: ')
        self.assertEqual(re.sub(r'## Progress\n(- .*\n)+\n', '', self.read('docs/STATE.md')), before)
        self.assertEqual(self.git('log', '--format=%s').split(), ['notes', 'start'])  # written, not committed
        os.remove(os.path.join(self.root, 'docs/STATE.md'))
        self.cli('--progress', self.root, 'other', 'R1 building')
        self.assertIn('R1 building', self.added())
