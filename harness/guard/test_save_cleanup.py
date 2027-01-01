"""What /save cleans up and shrinks."""
import os, re, shutil, tempfile, time, unittest, unittest.mock
from testkit import TMP, SPEC, ProjectCase, ROOT, shown, project


class SaveCleanup(ProjectCase):
    """What a save moves aside, logs and empties (docs/specs/save-cleanup.md)."""
    OLD = time.time() - 31 * 86400

    def log(self, at):
        return self.read(f'docs/work/save-log/{os.path.basename(at)[len("save-"):]}.md')

    def age(self, name, when):
        path = os.path.join(self.root, name)
        os.utime(path, (when, when), follow_symlinks=False)

    def old_file(self, name, text='old'):
        self.put(name, text)
        self.age(name, self.OLD)

    def outside(self):
        """A folder outside the project with an old file in it."""
        out = tempfile.mkdtemp(dir=TMP)
        mine = os.path.join(out, 'mine.txt')
        with open(mine, 'w') as f:
            f.write('keep')
        os.utime(mine, (self.OLD, self.OLD))
        return out, mine

    def removed(self, name=''):
        return os.path.exists(os.path.join(self.root, 'docs/work/removed', name))

    def saved(self):
        self.repo()
        self.notes()
        self.simple()
        return self.apply()

    def prepare(self):
        self.repo()
        self.notes()
        return self.draft('docs/STATE.md')

    def go(self, at):
        self.edit(at, 'docs/STATE.md', lambda t: t + '- task\n')
        self.ready('1. x')
        return self.apply()

    # ---- R1
    def test_a_save_empties_entries_older_than_30_days_and_keeps_fresh_ones(self):
        at = self.prepare()
        self.old_file('docs/work/removed/old.md')
        self.put('docs/work/removed/fresh.md', 'new')
        self.old_file('docs/work/removed/save-old/docs/a.md')
        self.old_file('docs/work/removed/save-old/docs/b.md')
        self.old_file('docs/work/removed/mixed/a.md')
        self.put('docs/work/removed/mixed/b.md', 'fresh inside')  # a fresh file keeps the folder
        self.old_file('docs/work/removed/mixed/c.md')
        os.makedirs(os.path.join(self.root, 'docs/work/removed/empty-old'))
        self.age('docs/work/removed/empty-old', self.OLD)
        os.makedirs(os.path.join(self.root, 'docs/work/removed/empty-fresh'))
        self.go(at)
        for gone in ('old.md', 'save-old', 'empty-old'):
            self.assertFalse(self.removed(gone), gone)
        for kept in ('fresh.md', 'mixed/a.md', 'mixed/b.md', 'empty-fresh'):
            self.assertTrue(self.removed(kept), kept)

    # ---- R2
    def test_a_symlink_entry_is_unlinked_and_its_target_survives(self):
        at = self.prepare()
        out, mine = self.outside()
        os.makedirs(os.path.join(self.root, 'docs/work/removed'))
        link = os.path.join(self.root, 'docs/work/removed/link')
        os.symlink(out, link)
        self.age('docs/work/removed/link', self.OLD)
        self.go(at)
        self.assertFalse(os.path.lexists(link))
        self.assertTrue(os.path.exists(mine))

    def test_a_symlink_inside_an_old_entry_is_not_followed(self):
        at = self.prepare()
        out, mine = self.outside()
        self.old_file('docs/work/removed/e/a.md')
        os.symlink(out, os.path.join(self.root, 'docs/work/removed/e/link'))
        os.utime(os.path.join(self.root, 'docs/work/removed/e/link'), (self.OLD, self.OLD), follow_symlinks=False)
        self.age('docs/work/removed/e', self.OLD)
        self.go(at)
        self.assertFalse(self.removed('e'))
        self.assertTrue(os.path.exists(mine))

    def test_nothing_is_deleted_when_removed_or_work_is_a_symlink(self):
        for linked in ('docs/work/removed', 'docs/work', 'docs'):
            with self.subTest(linked):
                self.setUp()
                out, mine = self.outside()
                os.makedirs(os.path.join(out, 'removed'), exist_ok=True)
                os.makedirs(os.path.join(out, 'work/removed'), exist_ok=True)
                olds = [os.path.join(out, n) for n in ('removed/old.md', 'work/removed/old.md')]
                for old in olds:
                    with open(old, 'w') as f:
                        f.write('x')
                    os.utime(old, (self.OLD, self.OLD))
                os.makedirs(os.path.dirname(os.path.join(self.root, linked)), exist_ok=True)
                os.symlink({'docs/work/removed': out + '/removed', 'docs/work': out, 'docs': out + '/..'}[linked],
                           os.path.join(self.root, linked))
                project.tidy_removed(self.root)
                self.assertTrue(all(os.path.exists(o) for o in olds + [mine]))

    def test_an_old_file_outside_docs_work_removed_survives(self):
        at = self.prepare()
        for name in ('docs/work/loose.md', 'docs/work/save-x/new/a.md', 'docs/notes/old.md', 'app.py', 'docs/work/removed.md'):
            self.old_file(name)
        self.old_file('docs/work/removed/old.md')
        self.go(at)
        self.assertFalse(self.removed('old.md'))
        for name in ('docs/work/loose.md', 'docs/work/save-x/new/a.md', 'docs/notes/old.md', 'app.py', 'docs/work/removed.md'):
            self.assertTrue(os.path.exists(os.path.join(self.root, name)), name)

    def test_a_cleanup_that_fails_never_fails_the_save(self):
        at = self.prepare()
        self.old_file('docs/work/removed/old.md')
        self.old_file('docs/work/removed/older.md')
        with unittest.mock.patch.object(os, 'remove', side_effect=OSError('no')), \
                unittest.mock.patch.object(os, 'unlink', side_effect=OSError('no')):
            project.tidy_removed(self.root)  # must not raise
        self.assertTrue(self.removed('old.md'))
        os.chmod(os.path.join(self.root, 'docs/work/removed'), 0o500)  # nothing can go: a real failure
        self.addCleanup(os.chmod, os.path.join(self.root, 'docs/work/removed'), 0o700)
        self.assertIn('Saved', self.go(at))

    def test_an_entry_with_an_unreadable_part_is_kept_whole(self):
        at = self.prepare()
        self.old_file('docs/work/removed/e/old.txt')
        self.old_file('docs/work/removed/e/locked/fresh.txt')
        locked = os.path.join(self.root, 'docs/work/removed/e/locked')
        os.chmod(locked, 0)
        self.addCleanup(os.chmod, locked, 0o700)
        self.go(at)
        os.chmod(locked, 0o700)
        self.assertTrue(self.removed('e/old.txt'))

    def test_an_entry_with_a_folder_that_lists_but_cannot_be_searched_is_kept_whole(self):
        at = self.prepare()
        self.old_file('docs/work/removed/ent/old.md')
        self.put('docs/work/removed/ent/sub/new.md', 'new')
        sub = os.path.join(self.root, 'docs/work/removed/ent/sub')
        os.chmod(sub, 0o600)
        self.addCleanup(os.chmod, sub, 0o700)
        self.go(at)
        os.chmod(sub, 0o700)
        self.assertTrue(self.removed('ent/old.md'))

    def test_dropping_a_draft_that_is_a_link_leaves_the_files_it_points_at_alone(self):
        self.prepare()
        out, mine = self.outside()
        rec = next(iter(project.waiting(self.root)))
        shutil.rmtree(project.folder(rec))
        os.symlink(out, project.folder(rec))
        project.close(rec, False)
        self.assertEqual(os.stat(mine).st_mtime, self.OLD)

    def test_a_link_swapped_in_during_the_run_deletes_nothing_outside(self):
        self.prepare()
        out, mine = self.outside()
        os.makedirs(os.path.join(out, 'removed'))
        keep = os.path.join(out, 'removed', 'old.md')
        with open(keep, 'w') as f:
            f.write('x')
        os.utime(keep, (self.OLD, self.OLD))
        self.old_file('docs/work/removed/old.md')
        real = project.newest

        def swap(path):
            found = real(path)
            work = os.path.join(self.root, 'docs/work')
            os.rename(work, work + '-moved')
            os.symlink(out, work)
            return found
        with unittest.mock.patch.object(project, 'newest', swap):
            project.tidy_removed(self.root)
        self.assertTrue(os.path.exists(keep) and os.path.exists(mine))

    def test_a_discarded_old_draft_is_kept_30_days_from_the_discard(self):
        self.repo()
        self.notes()
        at = self.simple()
        for here, _, files in os.walk(at):
            for n in files:
                os.utime(os.path.join(here, n), (self.OLD, self.OLD))
        self.cli('--discard', self.root)
        project.tidy_removed(self.root)
        self.assertTrue(self.removed(os.path.basename(at) + '/new/docs/STATE.md'))

    # ---- R3, R4
    def test_files_moved_aside_never_make_the_list_too_long_and_are_all_logged(self):
        self.repo()
        self.notes()
        names = [f'docs/plans/{n:02d}-' + 'p' * 230 + '.md' for n in range(45)]
        for name in names:
            self.put(name, '# Plan\n')
        self.commit('plans')
        at = self.draft('docs/STATE.md', *names)
        for name in names:
            self.edit(at, name, None)
        self.assertEqual(self.ready('1. Done: plans').split('\n\nNote warnings')[0], '1. Done: plans')  # save-shrink D2
        self.assertEqual(self.log(at).count(' (finished)\n'), 45)

    def test_a_nested_plan_taken_out_is_finished(self):
        self.repo()
        self.notes()
        self.put('docs/plans/sub/deep plan.md', '# Plan\n')
        self.commit('plan')
        at = self.draft('docs/STATE.md', 'docs/plans/sub/deep plan.md')
        self.edit(at, 'docs/plans/sub/deep plan.md', None)
        self.ready('1. Done: x')
        self.assertIn('\n- docs/plans/sub/deep plan.md (finished)\n', self.log(at))

    def moving(self):
        """A plan that is finished and a spec that is dropped, both committed."""
        self.repo()
        self.notes(spec=SPEC)
        self.put('docs/plans/export.md', '# Plan\n')
        self.commit('plan')
        at = self.draft('docs/STATE.md', 'docs/specs/login.md', 'docs/plans/export.md')
        self.edit(at, 'docs/plans/export.md', None)
        self.edit(at, 'docs/specs/login.md', None)
        return at

    def test_the_log_names_each_file_moved_aside_with_why(self):
        at = self.moving()
        final = self.ready('1. Done: export. Dropped the login. Replaces: docs/specs/login.md')
        self.assertNotIn('Moved', final)  # save-shrink D2: in the log, not the list
        self.assertIn('\n## Moved aside on a yes\n- docs/plans/export.md (finished)\n- docs/specs/login.md (dropped)\n', self.log(at))

    def test_a_save_that_moves_nothing_has_no_such_section(self):
        at = self.prepare()
        self.edit(at, 'docs/STATE.md', lambda t: t + '- task\n')
        self.assertNotIn('Moved', self.ready('1. x'))

    def test_text_git_would_not_have_is_named_too(self):
        self.repo()
        self.notes()
        self.put('docs/STATE.md', self.read('docs/STATE.md') + '- by hand\n')  # uncommitted
        at = self.draft('docs/STATE.md')
        self.edit(at, 'docs/STATE.md', lambda t: t.replace('- by hand\n', '- better\n'))
        self.ready('1. x')
        self.assertIn('\n- docs/STATE.md (old text not in git)\n', self.log(at))

    def test_the_saved_line_names_the_files_moved_aside(self):
        self.moving()
        self.ready('1. Done: export. Dropped the login. Replaces: docs/specs/login.md')
        self.assertRegex(self.apply(), r'^Saved: Save \(\w+\)\. Moved aside: docs/plans/export\.md, docs/specs/login\.md\n$')

    def test_the_saved_line_says_nothing_when_nothing_moved(self):
        self.assertNotIn('Moved', self.saved())


class SaveShrink(ProjectCase):
    """docs/plans/save-shrink.md: the list shows the worker's items and then only the recorded decisions a save takes out,
    rewords or retags (D1, D3). The rest is silent and goes to a log in docs/work/save-log/ (D2, F1)."""
    HEADING = 'Recorded decisions this save takes out, rewords, retags or moves (answer keep <n> to keep one):'

    def shown_list(self, items, headline='Save'):
        return self.ready(items, headline).split('\n\nNote warnings', 1)[0]

    def log(self, at):
        return self.read(f'docs/work/save-log/{os.path.basename(at)[len("save-"):]}.md')

    def prose(self):
        """Vision prose, an Open line in STATE.md and a parked idea, all committed, and a draft that changes each."""
        self.repo()
        self.notes()
        self.put('docs/PROJECT.md', self.read('docs/PROJECT.md').replace('## Decisions', '## Vision\nFor one user.\n\n## Decisions'))
        self.put('docs/STATE.md', self.read('docs/STATE.md') + '\n## Open\n- Which queue for jobs?\n')
        self.commit('vision')
        at = self.draft('docs/PROJECT.md', 'docs/STATE.md')
        self.edit(at, 'docs/PROJECT.md', lambda t: t.replace('For one user.', 'For banks.')
                  .replace('- Dark mode. Parked 2026-12-01: no demand.\n', ''))
        self.edit(at, 'docs/PROJECT.md', self.add('Use Redis. Why: a.'))
        self.edit(at, 'docs/STATE.md', lambda t: t.replace('\n## Open\n- Which queue for jobs?\n', '\n- task\n'))
        return at

    def add(self, line):
        return lambda t: t.replace('\n\n## Later', f'\n- {line}\n\n## Later')

    # ---- D1, D2: what is shown
    def test_d2_prose_state_new_lines_and_unrecorded_removals_are_not_shown(self):
        self.prose()
        self.assertEqual(self.shown_list('1. Use Redis. Why: a.'), '1. Use Redis. Why: a.')

    def test_d1_recorded_decisions_taken_out_or_reworded_are_listed_numbered_on(self):
        self.repo()
        self.notes()
        self.put('docs/notes/data.md', '# Data\n\n## Storage\n- Keep a year of logs. Why: audits. (you, 2026-12-20)\n'
                                       '- Back up nightly. (agreed, 2026-12-20)\n- Cache in memory. (assumed, 2026-12-20)\n- Use tabs.\n')
        self.commit('data')
        at = self.draft('docs/PROJECT.md', 'docs/notes/data.md')
        self.edit(at, 'docs/PROJECT.md', lambda t: t.replace('- Not doing a mobile app: no demand. (2026-12-01)\n', ''))
        self.edit(at, 'docs/notes/data.md', '# Data\n\n## Storage\n- Keep two years of logs. Why: audits. (you, 2026-12-21)\n')
        self.assertIn('Replaces: not doing a mobile app no demand', self.not_ready('Decided\n1. a\n2. b'))  # D3
        items = ('Decided\n1. a. Replaces: Not doing a mobile app: no demand\n2. Keep two years of logs. Why: audits. Replaces: '
                 'Keep a year of logs. Why: audits.; Replaces: Back up nightly.; Replaces: Use tabs.')
        self.assertEqual(self.shown_list(items), '\n'.join([
            *items.split('\n'), '', self.HEADING,
            '3. docs/PROJECT.md: Not doing a mobile app: no demand. (2026-12-01)',
            '4. docs/notes/data.md: Keep a year of logs. Why: audits. (you, 2026-12-20)',
            '5. docs/notes/data.md: Back up nightly. (agreed, 2026-12-20)',
            '6. docs/notes/data.md: Use tabs.',  # D3: an untagged line in notes/ does not go silently
            "7. docs/notes/data.md: an assumed choice becomes the user's: Keep two years of logs. Why: audits. (you, 2026-12-21) "
            '(assumed in docs/notes/data.md: Cache in memory. (assumed, 2026-12-20))']))  # an assumed one does, but not beside a new user line

    def test_d2_a_tag_or_date_change_is_always_listed(self):
        self.repo()
        self.notes()
        self.put('docs/PROJECT.md', self.add('Cache in memory. (assumed, 2026-12-01)')(self.read('docs/PROJECT.md')))
        self.put('docs/notes/data.md', '# Data\n\n- Ship weekly. (you, 2026-12-01)\n')
        self.commit('more')
        at = self.draft('docs/PROJECT.md', 'docs/notes/data.md')
        self.edit(at, 'docs/PROJECT.md', lambda t: t.replace('one user. (2026-12-01)', 'one user. (you, 2026-12-02)')
                  .replace('no demand. (2026-12-01)', 'no demand. (2026-12-05)')
                  .replace('Cache in memory. (assumed, 2026-12-01)', 'Cache in memory. (you, 2026-12-02)'))
        self.edit(at, 'docs/notes/data.md', lambda t: t.replace('(you, 2026-12-01)', '(assumed, 2026-12-02)'))
        self.assertIn('retags the recorded decision "Ship weekly. (you, 2026-12-01)" from you to assumed', self.not_ready('1. x'))
        self.assertEqual(self.shown_list('1. Replaces: Ship weekly'), '\n'.join([
            '1. Replaces: Ship weekly', '', self.HEADING,
            '2. docs/PROJECT.md: tag none to you: Use SQLite for storage. Why: one user. (you, 2026-12-02)',
            '3. docs/PROJECT.md: tag (2026-12-01) to (2026-12-05): Not doing a mobile app: no demand. (2026-12-01)',
            '4. docs/PROJECT.md: tag assumed to you: Cache in memory. (you, 2026-12-02)',
            '5. docs/notes/data.md: tag you to assumed: Ship weekly. (you, 2026-12-01)']))

    def test_d1_an_agreed_specs_requirement_reworded_is_listed_but_not_a_drafts(self):
        for status in ('Status: Agreed 2026-12-01', 'Status: Draft'):
            self.root = os.path.realpath(tempfile.mkdtemp(dir=TMP))
            self.repo()
            self.notes(spec=SPEC.replace('Status: Agreed 2026-12-01', status).replace('- R1: passed 2026-12-02\n', ''))
            at = self.draft('docs/specs/login.md')
            self.edit(at, 'docs/specs/login.md', lambda t: t.replace('five fail', 'three fail'))
            if 'Agreed' in status:
                self.assertIn('Replaces: r2 when five fail then lock', self.not_ready('1. login: three fail'))
                self.assertIn('"R2. WHEN three fail, THEN lock." would be recorded as a decision no list item states',
                              self.not_ready('1. Replaces: R2. WHEN five fail'))
                items = '1. R2. WHEN three fail, THEN lock. Replaces: R2. WHEN five fail, THEN lock.'
                self.assertEqual(self.shown_list(items), f'{items}\n\n{self.HEADING}\n2. docs/specs/login.md: R2. WHEN five fail, THEN lock.')
            else:
                self.assertEqual(self.shown_list('1. login: three fail'), '1. login: three fail')

    def test_d1_a_whole_file_taken_out_is_one_item_with_its_count(self):
        self.repo()
        self.notes(spec=SPEC)
        at = self.draft('docs/specs/login.md')
        self.edit(at, 'docs/specs/login.md', None)
        self.assertIn('no list item says Replaces: docs/specs/login.md', self.not_ready('1. Dropped the login'))
        self.assertEqual(self.shown_list('1. Dropped the login. Replaces: specs/login.md'),
                         f'1. Dropped the login. Replaces: specs/login.md\n\n{self.HEADING}\n2. docs/specs/login.md: removed whole, '
                         'with 3 recorded decisions: R1. WHEN a password is wrong, THEN say so.; R2. WHEN five fail, THEN lock.; '
                         'R3. WHEN locked, THEN mail the user.')

    def test_a_whole_file_whose_recorded_lines_moved_lists_the_move(self):
        self.repo()
        self.notes()
        line = '- Export as CSV. Why: asked. (you, 2026-12-20)'
        self.put('docs/plans/export.md', f'# Plan\n\n{line}\n- step one\n')
        self.commit('plan')
        at = self.draft('docs/PROJECT.md', 'docs/plans/export.md')
        self.edit(at, 'docs/plans/export.md', None)
        self.edit(at, 'docs/PROJECT.md', self.add(line[2:]))
        self.assertEqual(self.shown_list('1. Done: export'), f'1. Done: export\n\n{self.HEADING}\n2. docs/plans/export.md: a recorded decision is moved out of its place (now in docs/PROJECT.md, # Title / ## Decisions): {line[2:]}')

    def test_a_long_recorded_line_is_cut_near_160_characters(self):
        self.repo()
        self.notes()
        long = 'Keep ' + 'very ' * 60 + 'long logs. (you, 2026-12-20)'
        self.put('docs/PROJECT.md', self.add(long)(self.read('docs/PROJECT.md')))
        self.commit('long')
        at = self.draft('docs/PROJECT.md')
        self.edit(at, 'docs/PROJECT.md', lambda t: t.replace(f'- {long}\n', ''))
        item = self.shown_list('1. x. Replaces: Keep very very very very very very very').split('\n')[-1]
        self.assertTrue(item.startswith('2. docs/PROJECT.md: Keep very') and item.endswith('...'), item)
        self.assertLessEqual(len(item), len('2. docs/PROJECT.md: ') + 165)

    def test_d1_too_many_to_show_counts_only_the_list_and_the_recorded_part(self):
        self.repo()
        self.notes()
        lines = [f'- Line {n} {"x" * 300}' for n in range(100)]
        at = self.draft('docs/plans/big.md')
        self.edit(at, 'docs/plans/big.md', '# Big\n\n' + ''.join(f'{line}\n' for line in lines))
        self.assertEqual(self.shown_list('1. A big note'), '1. A big note')  # 30,000 characters added, all silent (in notes/ each would need an item)
        self.apply()
        at = self.draft('docs/plans/big.md')
        self.edit(at, 'docs/plans/big.md', '# Big\n\n' + ''.join(f'{line} (you, 2026-12-20)\n' for line in lines))
        self.assertIn('100 recorded decisions taken out, reworded or retagged, too many to show', self.not_ready('1. Retag'))
        self.cli('--discard', self.root)
        self.put('docs/plans/big.md', '# Big\n\n' + ''.join(f'{line} (you, 2026-12-20)\n' for line in lines))
        self.commit('tagged')
        at = self.draft('docs/plans/big.md')
        self.edit(at, 'docs/plans/big.md', '# Big\n\n- One line\n')
        self.assertIn('too many to show', self.not_ready('1. Cut it'))

    # ---- fix round 1: what counts as recorded, coverage, additions, status
    def save_of(self, files, edits, extra=()):
        """A committed project with these files, and a draft that makes these edits (a text, a function or None)."""
        self.repo()
        self.notes()
        for name, text in files.items():
            self.put(name, text(self.read(name)) if callable(text) else text)
        self.git('add', 'docs')
        self.git('commit', '-qm', 'more', '--allow-empty')
        at = self.draft('docs/PROJECT.md', *edits, *extra)
        for name, text in edits.items():
            self.edit(at, name, text)
        return at

    def refused(self, items, *says):
        out = self.not_ready(items)
        for said in says:
            self.assertIn(said, out)
        return out

    def takes_out(self, name, line, opening):
        return (f'{name}: this save takes out the recorded decision "{line}" and no list item says Replaces: {opening}. '
                'Keep it in the copies, or, if the user changed it in this chat, add Replaces: to that item')

    def states(self, name, line):
        return (f'{name}: "{line}" would be recorded as a decision no list item states: {project.opening(line)}. State it in '
                'a Decided or Already approved item, or, only if the user has not approved it, take it out of the copies')

    def test_r1_a_new_tagged_line_no_item_states_is_refused_and_one_an_item_states_is_not(self):
        self.save_of({}, {'docs/PROJECT.md': self.add('Drop the free tier (you, 2026-12-24)')})
        self.refused('1. Unrelated thing', self.states('docs/PROJECT.md', 'Drop the free tier (you, 2026-12-24)'))
        self.assertEqual(self.shown_list('1. Drop the free tier. Why: costs.'), '1. Drop the free tier. Why: costs.')

    def test_r1_a_new_dated_or_untagged_line_under_decisions_must_be_stated(self):
        for line in ('Use Postgres. Why: scale. (2026-12-24)', 'Use Postgres. Why: scale.'):
            self.root = os.path.realpath(tempfile.mkdtemp(dir=TMP))
            self.save_of({}, {'docs/PROJECT.md': self.add(line)})
            self.refused('1. Unrelated thing', self.states('docs/PROJECT.md', line))

    def test_r1_a_requirement_added_to_an_agreed_spec_must_be_stated(self):
        self.save_of({'docs/specs/login.md': SPEC}, {'docs/specs/login.md': lambda t: t.replace(
            '- R2.', '- R9. WHEN anyone logs in, THEN email the admin.\n- R2.')})
        self.refused('1. x', self.states('docs/specs/login.md', 'R9. WHEN anyone logs in, THEN email the admin.'))
        self.ready('1. R9. WHEN anyone logs in, THEN email the admin.')

    def test_r1_draft_to_agreed_needs_an_item_naming_the_spec_and_lists_what_changed_this_save(self):
        draft = SPEC.replace('Status: Agreed 2026-12-01', 'Status: Draft').replace('- R1: passed 2026-12-02\n', '')
        self.save_of({'docs/specs/login.md': draft}, {'docs/specs/login.md': lambda t: t.replace(
            'Status: Draft', 'Status: Agreed 2026-12-24').replace('five fail', 'fifty fail')})
        self.refused('1. x', 'docs/specs/login.md becomes Agreed and no list item names specs/login.md')
        self.assertEqual(self.shown_list('1. specs/login.md: Draft to Agreed'), '\n'.join([
            '1. specs/login.md: Draft to Agreed', '', self.HEADING,
            '2. docs/specs/login.md: new in this save: R2. WHEN fifty fail, THEN lock.']))

    def test_r1_agreed_to_draft_is_listed_and_needs_replaces_naming_the_spec(self):
        self.save_of({'docs/specs/login.md': SPEC}, {'docs/specs/login.md': lambda t: t.replace(
            'Status: Agreed 2026-12-01', 'Status: Draft')})
        self.refused('1. x', 'docs/specs/login.md: this save turns the Agreed spec back to Draft and no list item says '
                             'Replaces: docs/specs/login.md')
        self.assertEqual(self.shown_list('1. Login back to Draft. Replaces: specs/login.md'), '\n'.join([
            '1. Login back to Draft. Replaces: specs/login.md', '', self.HEADING, '2. docs/specs/login.md: Agreed to Draft']))

    def test_r1_a_recorded_line_taken_out_needs_replaces_even_when_listed(self):  # D3: a plain yes never deletes it
        self.save_of({}, {'docs/PROJECT.md': lambda t: t.replace('- Not doing a mobile app: no demand. (2026-12-01)\n', '')})
        self.refused('1. x', self.takes_out('docs/PROJECT.md', 'Not doing a mobile app: no demand. (2026-12-01)',
                                            'not doing a mobile app no demand'))
        self.refused('1. Replaces: not doing a tablet app')
        self.assertEqual(self.shown_list('1. Mobile app back on. Replaces: Not doing a mobile app: no demand'), '\n'.join([
            '1. Mobile app back on. Replaces: Not doing a mobile app: no demand', '', self.HEADING,
            '2. docs/PROJECT.md: Not doing a mobile app: no demand. (2026-12-01)']))

    def test_r1_legacy_lines_in_notes_and_old_adrs_are_recorded(self):
        files = {'docs/notes/auth.md': '# Auth\n\n## Login\n- Use magic links, no passwords. (2026-01-01)\n- Sessions last a week.\n',
                 'docs/decisions/0001-db.md': '# Use SQLite\n\n## Decision\n- Host on Fly.io for latency.\n'}
        self.save_of(files, {'docs/notes/auth.md': '# Auth\n\n## Login\n- Use passwords.\n', 'docs/decisions/0001-db.md': None})
        out = self.refused('1. Use passwords.', self.takes_out('docs/notes/auth.md', 'Use magic links, no passwords. (2026-01-01)',
                                                               'use magic links no passwords'),
                           self.takes_out('docs/notes/auth.md', 'Sessions last a week.', 'sessions last a week'),
                           'docs/decisions/0001-db.md: this save takes out the whole file with 1 recorded decision, such as '
                           '"Host on Fly.io for latency." and no list item says Replaces: docs/decisions/0001-db.md')
        self.assertEqual(self.shown_list('1. Use passwords. Replaces: Use magic links, no passwords\n2. Replaces: Sessions last a week\n'
                                         '3. Off Fly.io. Replaces: docs/decisions/0001-db.md').split('\n')[4:], [
            self.HEADING, '4. docs/notes/auth.md: Use magic links, no passwords. (2026-01-01)',
            '5. docs/notes/auth.md: Sessions last a week.',
            '6. docs/decisions/0001-db.md: removed whole, with 1 recorded decision: Host on Fly.io for latency.'])

    def test_r1_a_retag_from_you_to_assumed_needs_replaces_and_a_retag_up_does_not(self):  # closes retag, then drop
        line = 'Drop the free tier (you, 2026-12-01)'
        self.save_of({'docs/PROJECT.md': self.add(line)}, {'docs/PROJECT.md': lambda t: t.replace(
            line, 'Drop the free tier (assumed, 2026-12-24)')})
        self.refused('1. x', f'docs/PROJECT.md: this save retags the recorded decision "{line}" from you to assumed and no list '
                             'item says Replaces: drop the free tier. Keep its tag in the copies, or, if the user changed it in '
                             'this chat, add Replaces: to that item')
        self.assertEqual(self.shown_list('1. Free tier is open again. Replaces: Drop the free tier'), '\n'.join([
            '1. Free tier is open again. Replaces: Drop the free tier', '', self.HEADING,
            f'2. docs/PROJECT.md: tag you to assumed: {line}']))
        self.root = os.path.realpath(tempfile.mkdtemp(dir=TMP))
        self.save_of({'docs/PROJECT.md': self.add('Drop the free tier (assumed, 2026-12-01)')}, {'docs/PROJECT.md': lambda t: t.replace(
            'Drop the free tier (assumed, 2026-12-01)', line)})
        self.assertEqual(self.shown_list('1. x'), '\n'.join(['1. x', '', self.HEADING,
                                                            f'2. docs/PROJECT.md: tag assumed to you: {line}']))

    def test_r1_untagged_ideas_under_later_in_notes_are_not_recorded_and_tagged_ones_are(self):
        note = '# Auth\n\n## Later\n- Passkeys. Parked 2026-12-01: no demand.\n- SSO for teams (you, 2026-12-01)\n'
        self.save_of({'docs/notes/auth.md': note}, {'docs/notes/auth.md': '# Auth\n\n## Later\n- Biometrics. Parked 2026-12-24.\n'})
        out = self.refused('1. x', self.takes_out('docs/notes/auth.md', 'SSO for teams (you, 2026-12-01)', 'sso for teams'))
        self.assertNotIn('Passkeys', out)
        self.assertNotIn('Biometrics', out)
        self.assertEqual(self.shown_list('1. No SSO. Replaces: SSO for teams'), '\n'.join([
            '1. No SSO. Replaces: SSO for teams', '', self.HEADING, '2. docs/notes/auth.md: SSO for teams (you, 2026-12-01)']))

    def test_r1_a_trailing_link_is_not_part_of_a_lines_opening(self):
        self.assertEqual(project.opening('Use SQLite. Why: one user. [more](decisions/001-storage.md) (agreed, 2026-12-01)'),
                         'use sqlite why one user')
        self.assertEqual(project.opening('See [the plan](plan.md) for storage (you)'), 'see the plan for storage')

    # ---- fix round 2
    def test_m1_an_open_line_or_later_idea_moved_into_decisions_must_be_stated(self):
        line = 'Use Redis for the cache; leaning yes.'
        self.save_of({'docs/STATE.md': lambda t: t + f'\n## Open\n- {line}\n'},
                     {'docs/STATE.md': lambda t: t.replace(f'\n## Open\n- {line}\n', ''), 'docs/PROJECT.md': self.add(line)})
        self.refused('1. x', self.states('docs/PROJECT.md', line))
        self.assertEqual(self.shown_list('1. Use Redis for the cache; leaning yes.'), '1. Use Redis for the cache; leaning yes.')
        self.root = os.path.realpath(tempfile.mkdtemp(dir=TMP))
        idea = 'Dark mode. Parked 2026-12-01: no demand.'
        self.save_of({}, {'docs/PROJECT.md': lambda t: self.add(idea)(t.replace(f'- {idea}\n', '').rstrip('\n') + '\n')})
        self.refused('1. x', self.states('docs/PROJECT.md', idea))

    def test_m2_a_reword_past_word_eight_shows_the_old_and_new_line(self):
        old = 'Keep logs for a year in the archive. Why: audits. (you, 2026-12-01)'
        new = 'Keep logs for a year in the archive. Why: audits and tax. (you, 2026-12-01)'
        self.save_of({'docs/PROJECT.md': self.add(old)}, {'docs/PROJECT.md': lambda t: t.replace(old, new)})
        items = '1. Keep logs for a year in the archive. Why: audits and tax. Replaces: Keep logs for a year in the archive'
        self.assertEqual(self.shown_list(items), '\n'.join([items, '', self.HEADING, f'2. docs/PROJECT.md: was {old} / now {new}']))

    def test_m3_writing_mds_own_shapes_pass_ready(self):
        with open(os.path.join(ROOT, 'skills', 'save', 'writing.md')) as f:
            text = f.read()
        blocks = re.findall(r'```markdown\n(.*?)```', text, re.S)
        listing = next(b for b in blocks if b.startswith('Needs your call'))
        stored = next(b for b in blocks if b.startswith('# <project>'))
        choice, not_doing = re.search(r'^- <what>\..*$', stored, re.M)[0], re.search(r'^- Not doing <X>.*$', stored, re.M)[0]
        decided = listing.split('Decided\n')[1].split('\n\n')[0].split('\n')

        def fill(shape, **values):
            for k, v in values.items():
                shape = shape.replace(f'<{k}>', v)
            return shape
        old = fill(choice, what='Use SQLite', why='one user', **{'what was rejected': 'Postgres', 'tag': 'you', 'date': '2026-12-01'})
        tagged = {'tag': 'you', 'date': '2026-12-24'}
        lines = [fill(choice, what='Ship weekly', why='calm', **{'what was rejected': 'daily'}, **tagged),
                 fill(choice, what='Use Postgres', why='more users', **{'what was rejected': 'SQLite'}, **tagged),
                 fill(not_doing, X='a tablet app', why='no demand', **tagged)]
        items = [fill(decided[0], what='Ship weekly', why='calm', **{'what was rejected': 'daily'}),
                 fill(decided[1], **{'new choice': 'Use Postgres', 'why': 'more users', 'what was rejected': 'SQLite',
                                     "old line's first 8 words": 'Use SQLite. Why: one user. Not: Postgres'}),
                 fill(decided[2].split('. Or:')[0], X='a tablet app', why='no demand')]
        self.assertNotIn('<', '\n'.join(lines + items))
        self.save_of({'docs/PROJECT.md': self.add(old[2:])},
                     {'docs/PROJECT.md': lambda t: t.replace(old + '\n', ''.join(f'{x}\n' for x in lines))})
        self.ready('Decided\n' + '\n'.join(items))

    def test_m4_untagged_ideas_in_notes_later_md_are_not_recorded(self):
        idea = 'Dark mode. Parked 2026-12-01: no demand.'
        self.save_of({}, {'docs/PROJECT.md': lambda t: t.replace(f'- {idea}\n', '- Later ideas: [notes](notes/later.md)\n'),
                          'docs/notes/later.md': f'# Later ideas\n\n- {idea}\n'})
        self.assertEqual(self.shown_list('1. x'), '1. x')
        self.apply()
        at = self.draft('docs/notes/later.md')
        self.edit(at, 'docs/notes/later.md', '# Later ideas\n\n- Other idea.\n')
        self.assertEqual(self.shown_list('1. x'), '1. x')

    def test_m5_replaces_in_a_needs_your_call_item_covers_no_removal(self):
        line = 'Not doing a mobile app: no demand. (2026-12-01)'
        self.save_of({}, {'docs/PROJECT.md': lambda t: t.replace(f'- {line}\n', '')})
        self.refused('Needs your call\n1. Clash: apps against Replaces: Not doing a mobile app: no demand. Recommended: keep.',
                     self.takes_out('docs/PROJECT.md', line, 'not doing a mobile app no demand'))

    def test_m5_decomposed_unicode_in_an_item_matches_the_line(self):
        self.assertEqual(project.words('nai\u0308ve cafe\u0301'), project.words('na\u00efve caf\u00e9'))

    def test_m5_draft_to_agreed_needs_the_spec_named_as_a_whole_path(self):
        draft = SPEC.replace('Status: Agreed 2026-12-01', 'Status: Draft').replace('- R1: passed 2026-12-02\n', '')
        self.save_of({'docs/specs/login.md': draft}, {'docs/specs/login.md': lambda t: t.replace('Status: Draft', 'Status: Agreed 2026-12-24')})
        self.refused('1. specs/login.md.bak: Draft to Agreed', 'docs/specs/login.md becomes Agreed and no list item names specs/login.md')
        self.ready('1. specs/login.md: Draft to Agreed.')

    def test_r1_a_heading_renamed_away_from_decisions_counts_as_taking_its_lines_out(self):
        self.save_of({'docs/PROJECT.md': self.add('Use tabs.')},
                     {'docs/PROJECT.md': lambda t: t.replace('## Decisions', '## Choices')})
        self.refused('1. x', self.takes_out('docs/PROJECT.md', 'Use tabs.', 'use tabs'))

    def test_r1_a_line_moved_to_notes_stays_recorded_so_the_next_save_cannot_cut_it(self):
        line = '- Use SQLite for storage. Why: one user. (2026-12-01)'
        at = self.save_of({}, {'docs/PROJECT.md': lambda t: t.replace(line + '\n', '- Storage: [notes](notes/storage.md)\n'),
                               'docs/notes/storage.md': f'# Storage\n\n{line}\n'})
        self.assertEqual(self.shown_list('1. x'), f'1. x\n\n{self.HEADING}\n2. docs/PROJECT.md: a recorded decision is moved out of its place (now in docs/notes/storage.md, # Storage): {line[2:]}')  # and the pointer line is no decision
        self.apply()
        at = self.draft('docs/notes/storage.md')
        self.edit(at, 'docs/notes/storage.md', '# Storage\n\n- Use Postgres.\n')
        self.refused('1. Use Postgres.', self.takes_out('docs/notes/storage.md', line[2:], 'use sqlite for storage why one user'))

    def test_r1_a_line_in_every_format_is_recorded(self):
        old = ('## How we work\nWe ship on Fridays only. (you, 2026-01-03)\n\n| Choice | Who |\n|---|---|\n'
               '| Use Postgres | (you, 2026-01-01) |\n\n- Review PRs (you, 2026-01-03). Why: calm weekends.\n'
               '- Tests first (you, 2026-01-04).\n- Lint _(you, 2026-01-04)_\n- ~~Old idea~~ (you, 2026-01-04)\n'
               '- We will not use\nPostgres for jobs. (you, 2026-01-01)\n')
        self.save_of({'docs/PROJECT.md': lambda t: t + '\n' + old},
                     {'docs/PROJECT.md': lambda t: t.split('## How we work')[0] + '## How we work\n- We will not use\nMySQL for jobs. (you, 2026-01-01)\n'})
        out = self.refused('1. We will not use MySQL for jobs')
        for line in ('We ship on Fridays only. (you, 2026-01-03)', '| Use Postgres | (you, 2026-01-01) |',
                     'Review PRs (you, 2026-01-03). Why: calm weekends.', 'Tests first (you, 2026-01-04).',
                     'Lint _(you, 2026-01-04)_', '~~Old idea~~ (you, 2026-01-04)', 'We will not use Postgres for jobs. (you, 2026-01-01)'):
            self.assertIn(f'takes out the recorded decision "{line}"', out)

    def test_r1_punctuation_and_markup_around_a_tag_are_listed_and_need_no_item(self):
        self.save_of({'docs/PROJECT.md': self.add('Use Postgres (you, 2026-01-01)')},
                     {'docs/PROJECT.md': lambda t: t.replace('- Use Postgres (you, 2026-01-01)', '- **Use Postgres** (you, 2026-01-01).')
                      .replace('one user. (2026-12-01)', 'one user. (2026-12-01).')})
        self.assertEqual(self.shown_list('1. x'), f'1. x\n\n{self.HEADING}\n2. docs/PROJECT.md: ** or a final period changed: Use SQLite for storage. Why: one user. (2026-12-01)\n'
                         '3. docs/PROJECT.md: ** or a final period changed: Use Postgres (you, 2026-01-01)')

    def test_r1_a_whole_file_shows_up_to_three_of_its_recorded_lines(self):
        self.save_of({'docs/notes/a.md': '# A\n\n- One.\n- Two.\n- Three.\n- Four.\n- Five (assumed, 2026-01-01)\n'},
                     {'docs/notes/a.md': None, 'docs/PROJECT.md': lambda t: t + '\n'})
        self.assertEqual(self.shown_list('1. Dropped area a. Replaces: docs/notes/a.md').split('\n')[2:], [
            self.HEADING, '2. docs/notes/a.md: removed whole, with 4 recorded decisions: One.; Two.; Three.; and 1 more'])

    def test_r1_the_log_says_whether_the_save_was_applied_or_discarded(self):
        self.repo()
        self.notes()
        at = self.simple()
        self.apply()
        self.assertRegex(self.log(at), r'\nApplied \d{4}-\d\d-\d\d \d\d:\d\d \([0-9a-f]{7,}\)\n$')
        at = self.simple(text='- two')
        self.cli('--discard', self.root)
        self.assertRegex(self.log(at), r'\nDiscarded \d{4}-\d\d-\d\d \d\d:\d\d\n$')

    # ---- D2, F1: the log
    def test_f1_the_log_holds_every_change_prose_and_state_too(self):
        at = self.prose()
        self.ready('1. Use Redis. Why: a.', 'Use Redis')
        log = self.log(at)
        self.assertTrue(log.startswith(f'# Save {os.path.basename(at)[len("save-"):]}: Use Redis\n'), log[:200])
        for line in ('--- a/docs/PROJECT.md', '+++ b/docs/PROJECT.md', '-For one user.', '+For banks.', '-- Dark mode. Parked',
                     '+- Use Redis. Why: a.', '--- a/docs/STATE.md', '-## Open', '-- Which queue for jobs?', '+- task'):
            self.assertIn(f'\n{line}', log)
        self.assertEqual(self.read('docs/work/.gitignore').split()[-1], '*')
        self.assertNotIn('docs/work', self.git('status', '--porcelain', '-uall'))

    def test_files_moved_aside_and_note_warnings_go_to_the_log_not_the_list(self):
        self.repo()
        self.notes(spec=SPEC.replace('Status: Agreed 2026-12-01', 'Status: Draft'))
        self.put('docs/plans/export.md', '# Plan\n- step\n')
        self.commit('plan')
        at = self.draft('docs/plans/export.md', 'docs/specs/login.md', 'docs/notes/new.md')
        self.edit(at, 'docs/plans/export.md', None)
        self.edit(at, 'docs/specs/login.md', None)
        self.edit(at, 'docs/notes/new.md', '# New\n\n- a fact\n')
        out = self.ready('1. Dropped the login\n2. A fact.')
        shown, warned = out.split('\n\nNote warnings', 1)
        self.assertEqual(shown, '1. Dropped the login\n2. A fact.')
        self.assertIn('docs/notes/new.md is linked from no other note', warned)  # still returned to the worker
        log = self.log(at)
        for line in ('- docs/plans/export.md (finished)', '- docs/specs/login.md (dropped)',
                     '- docs/notes/new.md is linked from no other note', '+++ /dev/null', '+- a fact'):
            self.assertIn(line, log)

    def test_the_log_is_rewritten_on_each_ready_and_kept_after_apply_and_discard(self):
        self.repo()
        self.notes()
        at = self.draft('docs/STATE.md')
        self.edit(at, 'docs/STATE.md', lambda t: t + '- one\n')
        self.ready('1. x', 'First')
        self.assertIn(': First\n', self.log(at))
        self.edit(at, 'docs/STATE.md', lambda t: t + '- two\n')
        self.ready('1. x', 'Second')
        self.assertNotIn(': First\n', self.log(at))
        self.assertIn('+- two', self.log(at))
        self.apply()
        self.assertIn(': Second\n', self.log(at))
        at = self.simple(text='- three')
        self.cli('--discard', self.root)
        self.assertIn('+- three', self.log(at))

    # ---- F2
    def test_f2_notes_changed_outside_the_save_are_named_and_not_blamed_on_another_chat(self):
        self.repo()
        self.notes(spec=SPEC)
        self.simple()
        self.put('docs/specs/login.md', SPEC.replace('five fail', 'ten fail'))  # this chat's own agent
        code, said = self.cli('--apply', self.root)
        self.assertEqual(code, 1)
        self.assertIn('docs/specs/login.md', said)
        self.assertIn('another chat, or an agent or edit in this chat', said)
        self.assertNotIn('as when another chat saved', said)

    def test_f2_an_old_record_without_file_hashes_still_refuses(self):
        self.repo()
        self.notes(spec=SPEC)
        self.simple()
        rec = project.waiting(self.root)[0]
        rec.pop('other_files', None)
        project.keep(rec)
        self.put('docs/specs/login.md', SPEC.replace('five fail', 'ten fail'))
        code, said = self.cli('--apply', self.root)
        self.assertEqual(code, 1)
        self.assertIn('notes outside this save changed after this list was made', said)
        self.assertNotIn('Five fail', self.read('docs/specs/login.md'))

    # ---- F3
    def test_f3_a_subagent_that_compacts_hears_nothing_of_a_waiting_list(self):
        self.repo()
        self.notes()
        self.simple()
        self.assertIn('A save list still waits', self.added('compact', waiting_only=True))  # the main chat still does
        self.assertIn('A save list still waits', self.added('startup', waiting_only=True, session='S2'))
        for waiting_only in (True, False):
            out = project.decide({'hook_event_name': 'SessionStart', 'source': 'compact', 'cwd': self.root, 'session_id': 'S1',
                                  'agent_id': 'w1', 'agent_type': 'worker-sonnet'}, env={}, waiting_only=waiting_only)
            self.assertIsNone(out)
        code, out, err = self.hook(hook_event_name='SessionStart', source='compact', session_id='S1', agent_id='w1')
        self.assertEqual((code, out, err), (0, '', ''))


    # ---- fix round 3
    def test_x1_a_retag_up_that_leaves_an_old_tagged_copy_must_be_stated(self):
        old, up = 'Cache in memory. (assumed, 2026-12-01)', 'Cache in memory. (you, 2026-12-24)'
        self.save_of({'docs/PROJECT.md': self.add(old)}, {'docs/PROJECT.md': self.add(up)})  # same file, old copy kept
        self.refused('1. x', self.states('docs/PROJECT.md', up))
        self.ready('1. Cache in memory.')
        self.root = os.path.realpath(tempfile.mkdtemp(dir=TMP))
        self.save_of({'docs/PROJECT.md': self.add(old)}, {'docs/notes/cache.md': f'# Cache\n\n- {up}\n'})  # copy in a note
        self.refused('1. x', self.states('docs/notes/cache.md', up))

    def test_x2_a_line_that_is_only_a_link_opens_with_its_link_text(self):
        line = '[Use Postgres for storage](decisions/0007.md) (you, 2026-12-24)'
        self.assertEqual(project.opening(line), 'use postgres for storage')
        self.assertFalse(project.stated('Decided\n\n1. x', '[](decisions/0007.md)'))
        self.assertFalse(project.replaced('1. x. Replaces: anything', '[](decisions/0007.md)'))
        adr = {'docs/decisions/0007.md': '# Use Postgres\n\nStatus: accepted\n'}
        self.save_of(adr, {'docs/PROJECT.md': self.add(line)})
        self.refused('Needs your call\n1. Assumed: x. Recommended: keep.\n\nDecided\n2. y.', self.states('docs/PROJECT.md', line))
        self.ready('1. Use Postgres for storage.')
        self.root = os.path.realpath(tempfile.mkdtemp(dir=TMP))
        self.save_of(dict(adr, **{'docs/PROJECT.md': self.add(line)}), {'docs/PROJECT.md': lambda t: t.replace(f'- {line}\n', '')})
        self.refused('1. x', self.takes_out('docs/PROJECT.md', line, 'use postgres for storage'))
        self.assertIn(f'2. docs/PROJECT.md: {line}', self.shown_list('1. Drop it. Replaces: Use Postgres for storage'))

    def test_x3_a_wrapped_or_indented_line_stays_in_needs_your_call(self):
        own = 'Needs your call\n1. Clash: a.\n   Recommended: keep.\n2. Again. Replaces: x\n\nDecided\n3. y'
        self.assertEqual([d for d in project.decided(own) if d.strip()], ['3. y'])

    def test_x4_an_untagged_item_under_decisions_in_notes_later_md_is_recorded(self):
        self.assertTrue(project.recorded('Keep the API private', 'decisions', False, 'docs/notes/later.md'))
        self.assertFalse(project.recorded('Dark mode.', 'later', False, 'docs/notes/later.md'))

    # ---- fix round 4
    def test_y1_an_assumed_line_made_recorded_without_a_you_or_agreed_tag_must_be_stated(self):
        old, dated = 'Cache in memory. (assumed, 2026-12-01)', 'Cache in memory. (2026-12-24)'
        cases = (({'docs/PROJECT.md': lambda t: t.replace(old, dated)}, 'docs/PROJECT.md', dated),
                 ({'docs/PROJECT.md': lambda t: t.replace(f'- {old}\n', ''),
                   'docs/notes/cache.md': '# Cache\n\n- Cache in memory.\n'}, 'docs/notes/cache.md', 'Cache in memory.'),
                 ({'docs/PROJECT.md': lambda t: t.replace(f'- {old}\n', ''),
                   'docs/decisions/0002-cache.md': '# Cache\n\n- Cache in memory.\n'}, 'docs/decisions/0002-cache.md',
                  'Cache in memory.'))
        for edits, name, line in cases:
            self.root = os.path.realpath(tempfile.mkdtemp(dir=TMP))
            self.save_of({'docs/PROJECT.md': self.add(old)}, edits)
            self.refused('1. x', self.states(name, line))
            shown = self.shown_list('1. Cache in memory.')
            self.assertNotIn('to none', shown)
            self.assertIn(f'docs/PROJECT.md: tag assumed to recorded: {old}', shown)

    def test_y2_only_a_group_heading_ends_needs_your_call(self):
        rep = '2. Clash: a against b. Recommended: keep b. Replaces: b'
        for own in (f'Needs your call\n1. Assumed: x. Recommended:\ndrop.\n{rep}',
                    f'Needs your call\n- note: two calls below\n{rep}',
                    f'## Needs your call\n1. a\n{rep}', f' Needs your call\n1. a\n{rep}'):
            self.assertEqual([d for d in project.decided(own) if d.strip()], [], own)
        self.assertEqual([d for d in project.decided('Needs your call\n1. a\n\n# Decided\n2. b\nSpecs\n3. c') if d.strip()], ['2. b', '3. c'])

    # ---- security review of --ready (a31e2a0)
    def test_z1_only_a_decided_or_specs_item_that_opens_with_the_line_states_it(self):
        line = 'Use Postgres for storage. (you, 2026-12-24)'
        for own in ('Needs your call\n1. Clash: Use Postgres for storage against SQLite. Recommended: Use Postgres for storage.',
                    'Decided\n1. x\n\nDropped\n2. Use Postgres for storage.',
                    'Decided\n1. Not doing Use Postgres for storage.', 'Decided\n1. Asked: use postgres for storage? Later.',
                    '1. Clash: Use Postgres for storage against SQLite.', '1. Assumed: Use Postgres for storage. Recommended: keep.',
                    'Decided\n1. x\n   Use Postgres for storage, wrapped.'):
            self.assertFalse(project.stated(own, line), own)
        for own in ('Decided\n1. Use Postgres for storage. Why: scale.', '1. **Use Postgres for storage.**',
                    'Needs your call\n1. a\n\nSpecs\n2. Use Postgres for storage', '- Use Postgres for storage'):
            self.assertTrue(project.stated(own, line), own)
        self.save_of({}, {'docs/PROJECT.md': self.add(line)})
        self.refused('Needs your call\n1. Clash: Use Postgres for storage against SQLite. Recommended: Use Postgres for storage.',
                     self.states('docs/PROJECT.md', line))

    def test_z2_a_tagged_line_under_a_check_or_progress_heading_is_recorded(self):
        lines = {'docs/PROJECT.md': ('## Checks\n- Build readiness checked 2026-12-22 in docs/reviews/r.md (you, 2026-12-22)\n'
                                     '\n## Progress notes\n- Ship the beta first (agreed, 2026-12-20)\n'),
                 'docs/notes/build.md': '# Build\n\n## Check\n- Build readiness checked 2026-12-22 in docs/reviews/r.md\n'}
        self.save_of({'docs/PROJECT.md': lambda t: t + '\n' + lines['docs/PROJECT.md'], 'docs/notes/build.md': lines['docs/notes/build.md']},
                     {'docs/PROJECT.md': lambda t: t.split('## Checks')[0], 'docs/notes/build.md': '# Build\n'})
        self.refused('1. x', self.takes_out('docs/PROJECT.md', 'Build readiness checked 2026-12-22 in docs/reviews/r.md (you, 2026-12-22)',
                                            'build readiness checked 2026 12 22 in docs'),
                     self.takes_out('docs/PROJECT.md', 'Ship the beta first (agreed, 2026-12-20)', 'ship the beta first'),
                     self.takes_out('docs/notes/build.md', 'Build readiness checked 2026-12-22 in docs/reviews/r.md',
                                    'build readiness checked 2026 12 22 in docs'))

    def test_z2_check_results_in_a_spec_and_progress_lines_in_state_stay_skipped(self):
        self.save_of({'docs/specs/login.md': SPEC, 'docs/STATE.md': lambda t: t + '\n## Progress\n- specs/login.md: R1 built (2026-12-20 10:00)\n'},
                     {'docs/specs/login.md': lambda t: t.replace('- R1: passed 2026-12-02\n', ''),
                      'docs/STATE.md': lambda t: t.replace('R1 built (2026-12-20 10:00)', 'R1-R2 built (2026-12-24 10:00)')})
        self.assertEqual(self.shown_list('1. x'), '1. x')

    def test_z3_a_line_stated_only_in_its_opening_is_shown_whole(self):
        line = 'Keep logs for a year in the archive. Why: audits, and delete them after. (you, 2026-12-24)'
        self.save_of({}, {'docs/PROJECT.md': self.add(line)})
        item = '1. Keep logs for a year in the archive. Why: audits.'
        self.assertEqual(self.shown_list(item), '\n'.join([item, '', self.HEADING, f'2. docs/PROJECT.md: new in this save: {line}']))
        self.root = os.path.realpath(tempfile.mkdtemp(dir=TMP))
        self.save_of({}, {'docs/PROJECT.md': self.add(line)})
        self.assertEqual(self.shown_list('1. Keep logs for a year in the archive. Why: audits, and delete them after.'),
                         '1. Keep logs for a year in the archive. Why: audits, and delete them after.')

    def test_z3_a_long_reword_shows_was_and_now_whole(self):
        head = 'Keep logs for a year in the archive. Why: audits by the regulator, the bank and the auditors each spring and fall'
        old, new = f'{head}, then purge. (you, 2026-12-01)', f'{head}, then keep. (you, 2026-12-01)'
        self.save_of({'docs/PROJECT.md': self.add(old)}, {'docs/PROJECT.md': lambda t: t.replace(old, new)})
        items = f'1. {new[:-len(" (you, 2026-12-01)")]} Replaces: Keep logs for a year in the archive'
        self.assertEqual(self.shown_list(items), '\n'.join([items, '', self.HEADING, f'2. docs/PROJECT.md: was {old} / now {new}']))

    def test_z4_an_already_approved_line_of_a_revise_states_and_replaces(self):
        line, asked = 'Use Redis for the cache. Why: speed. (you, 2026-12-24)', 'Needs your call\n1. Assumed: monorepo layout. Recommended: keep.\n\n'
        for own in (asked + 'Already approved: Use Redis for the cache. Why: speed.', asked + 'Already approved:\n2. Use Redis for the cache. Why: speed.',
                    asked + '**Already approved:**\n- Use Redis for the cache. Why: speed.'):
            self.assertEqual(project.stated(own, line), 'whole', own)
        self.assertEqual(project.stated(asked + 'Already approved: x\n\nNeeds your call\n2. Use Redis for the cache. Why: speed.', line), '')
        self.save_of({}, {'docs/PROJECT.md': self.add(line)})
        own = asked + 'Already approved: Use Redis for the cache. Why: speed.'
        self.assertEqual(self.shown_list(own), own)
        old, new = 'Use SQLite for storage. Why: one user. (you, 2026-12-01)', 'Use Postgres for storage. Why: scale. (you, 2026-12-24)'
        self.root = os.path.realpath(tempfile.mkdtemp(dir=TMP))
        self.save_of({'docs/PROJECT.md': self.add(old)}, {'docs/PROJECT.md': lambda t: t.replace(old, new)})
        own = asked + 'Already approved: Use Postgres for storage. Why: scale. Replaces: Use SQLite for storage. Why: one user.'
        self.assertEqual(self.shown_list(own), '\n'.join([own, '', self.HEADING, f'2. docs/PROJECT.md: {old}']))

    def test_z4b_an_inline_already_approved_line_states_only_its_own_text(self):
        line, needs = 'Use Redis for the cache. Why: speed. (you, 2026-12-24)', 'Needs your call\n1. Assumed: monorepo layout. Recommended: keep.\n'
        item = 'Use Redis for the cache. Why: speed.'
        for own in (needs + f'- Already approved: {item}', f'Needs your call\n1. Redis? The old note said\nalready approved: {item}\nRecommended: ask.',
                    f'Needs your call\n- Already approved: Reports next.\n1. {item} Recommended: yes.',
                    f'Needs your call\n**Already approved:** Reports next.\n1. {item} Recommended: yes.',
                    needs + f'\nAlready approved: Reports next.\n2. {item} Recommended: yes.'):
            self.assertEqual(project.stated(own, line), '', own)
        for own in (needs + f'\nAlready approved: {item}', needs + f'\n## Already approved\n- {item}', needs + f'\n**Already approved**\n- {item}',
                    needs + f'\nAlready approved:\n2. {item}', f'Decided\n- Already approved: {item}'):
            self.assertEqual(project.stated(own, line), 'whole', own)
        clash = '1. Clash: drop SQLite? Recommended: keep SQLite. Replaces: Use SQLite for storage'
        old = 'Use SQLite for storage. (you, 2026-12-01)'
        self.assertFalse(project.replaced(f'Needs your call\n- Already approved: Reports next.\n{clash}', old))
        self.assertFalse(project.replaced(f'Needs your call\n**Already approved:** Reports next.\n{clash}', old))
        self.assertTrue(project.replaced(needs + '\nAlready approved: Use Postgres. Replaces: Use SQLite for storage', old))

    def test_z6_only_a_canonical_tag_is_left_out_of_the_whole_line(self):
        item = 'Decided\n1. Use Redis for the cache.'
        for tag in ('(you, 2026-12-24)', '(agreed 2026-12-20)', '(assumed)', '(2026-12-24)', '(agreed 2026-12-20, tests changed 2026-12-24)',
                    '(agreed, 2026-12-20; list changed you, 2026-12-24)'):
            self.assertEqual(project.stated(item, f'Use Redis for the cache {tag}'), 'whole', tag)
        for tag in ('(you, only in production, 2026-12-24)', '(agreed; never in dev)', '(you, 2026-12-24; commit 43fbd4d)'):
            line = f'Use Redis for the cache {tag}'
            self.assertEqual(project.stated(item, line), 'opening', tag)
            self.assertEqual(project.opening(line, None).split()[:5], 'use redis for the cache'.split())
            self.assertGreater(len(project.opening(line, None).split()), 5, tag)

    def test_z7_an_item_says_whole_only_with_the_lines_own_words(self):
        line = 'Use Redis for the cache (you, 2026-12-24)'
        for own in ('Decided\n1. Use Redis for the cache only in production, not yet in dev.',
                    'Decided\n1. Use Redis for the cache? Not decided, asked again next week.',
                    'Decided\n1. Use Redis for the cache. Not: Memcached.'):
            self.assertEqual(project.stated(own, line), 'opening', own)
        for own in ('Decided\n1. Use Redis for the cache.', 'Decided\n1. Use Redis for the cache. Replaces: Use Memcached for the cache',
                    'Decided\n1. Use Redis for the cache. Why: speed.', 'Decided\n1. Use Redis for the cache. Why: speed. Replaces: Use Memcached'):
            self.assertEqual(project.stated(own, line), 'whole', own)
        why = 'Use Redis for the cache. Why: speed. (you, 2026-12-24)'
        self.assertEqual(project.stated('Decided\n1. Use Redis for the cache. Why: speed and cost.', why), 'opening')
        self.assertEqual(project.stated('Decided\n1. Use Redis for the cache. Why: speed. Replaces: Use Memcached', why), 'whole')
        self.save_of({}, {'docs/PROJECT.md': self.add(line)})
        item = '1. Use Redis for the cache only in production, not yet in dev.'
        self.assertEqual(self.shown_list(item), '\n'.join([item, '', self.HEADING, f'2. docs/PROJECT.md: new in this save: {line}']))

    def test_z8_only_a_whole_check_result_or_progress_line_is_skipped(self):
        spec = ('# Login\n\n## Check results\n- R2: passed 2026-12-02, suite\n'
                '- R3: failed 2026-12-03\n- R1-R4: passed 2026-12-21, review\n- Use Redis too (you, 2026-12-24)\n- R5 passed soon\n')
        self.assertEqual([s for _, s, _ in project.lines_in(spec, 'docs/specs/login.md')],
                         ['Use Redis too (you, 2026-12-24)', 'R5 passed soon'])
        state = ('# State\n\n## Progress\n- specs/login.md: R1 built (2026-12-24 10:00)\n'
                 '- specs/login.md: Use Redis for the cache (you, 2026-12-24) (2026-12-24 10:00)\n'
                 '\n## Now\n- specs/login.md: R2 built (2026-12-24 10:00)\n')
        self.assertEqual([s for _, s, _ in project.lines_in(state, 'docs/STATE.md')],
                         ['specs/login.md: Use Redis for the cache (you, 2026-12-24) (2026-12-24 10:00)',
                          'specs/login.md: R2 built (2026-12-24 10:00)'])

    def test_z9_a_check_result_of_any_status_is_not_a_recorded_line(self):
        for result in ('R1: partial 2026-12-24, fake tests pass', 'R1: not checked, needs the owner', 'R1: instructed (writing.md step 3).',
                       'R1: Passed 2026-12-24, suite', 'R1: passed (2026-12-24)', 'R1: passed on 2026-12-24', 'R1 and R2: passed 2026-12-24',
                       'R1, R2 & R3: open', '**R1-R3**: passed soon', 'R1: passed 2026-12-24 (agreed, 2026-12-24)'):
            self.assertEqual(project.lines_in(f'## Check results\n- {result}\n', 'docs/specs/login.md'), [], result)
        spec = ('# Login\n\nStatus: Agreed 2026-12-01\n\nWhy: x.\n\n## Requirements\n- R1. WHEN a, THEN b.\n- R2. WHEN c, THEN d.\n\n'
                '## Check results\n- R2: partial 2026-12-20, unit tests only\n')
        self.repo()
        self.notes(spec=spec)
        at = self.draft('docs/PROJECT.md', 'docs/specs/login.md')
        item = '1. Use Redis. Why: a.'
        self.edit(at, 'docs/PROJECT.md', self.add('Use Redis. Why: a.'))
        self.edit(at, 'docs/specs/login.md', lambda t: t.replace('partial 2026-12-20, unit tests only', 'passed 2026-12-24, suite')
                  + '- R1: not checked, needs the owner\n')
        self.assertEqual(self.ready(item).split('\n\nNote warnings')[0], item)

    def test_z5_words_in_a_link_that_ends_the_line_must_be_stated_too(self):
        line = 'Use Redis for the cache [unless we drop backups](STATE.md) (you, 2026-12-24)'
        for each in (line, 'Use Redis for the cache (you, 2026-12-24) [but only on Fridays](STATE.md)'):
            self.assertEqual(project.stated('Decided\n1. Use Redis for the cache.', each), 'opening', each)
        self.assertEqual(project.stated('Decided\n1. Use Redis for the cache unless we drop backups.', line), 'whole')
        self.save_of({}, {'docs/PROJECT.md': self.add(line)})
        item = 'Decided\n1. Use Redis for the cache.'
        self.assertEqual(self.shown_list(item), '\n'.join([item, '', self.HEADING, f'2. docs/PROJECT.md: new in this save: {line}']))
