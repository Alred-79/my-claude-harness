import datetime, json, os, sys, tempfile, time, unittest
from unittest import mock

from testkit import TMP, own_state, pre, run_hooks, route

import reports


def stamp(offset=0):
    at = datetime.datetime.fromtimestamp(time.time() + offset, datetime.timezone.utc)
    return at.strftime('%Y-%m-%dT%H:%M:%S.%fZ')


def notice(aid, offset=1, text='the report'):
    return {'type': 'user', 'timestamp': stamp(offset), 'origin': {'kind': 'task-notification'}, 'message': {
        'content': f'<task-notification>\n<task-id>{aid}</task-id>\n<result>{text}</result>\n</task-notification>'}}


def queued(aid):
    return {'type': 'attachment', 'timestamp': stamp(1), 'attachment': {
        'type': 'queued_command', 'origin': {'kind': 'task-notification'},
        'prompt': f'<task-notification>\n<task-id>{aid}</task-id>\n<result>the report</result></task-notification>'}}


def peer(aid, text='the report'):
    return {'type': 'user', 'timestamp': stamp(1), 'message': {'content': text},
            'origin': {'kind': 'peer', 'handback': True, 'senderTaskId': aid, 'handbackReportText': text}}


def enqueued(aid):
    return {'type': 'queue-operation', 'operation': 'enqueue', 'timestamp': stamp(1),
            'content': f'<task-notification>\n<task-id>{aid}</task-id>\n</task-notification>'}


def read_call(path):
    return {'type': 'assistant', 'timestamp': stamp(1), 'message': {'content': [
        {'type': 'tool_use', 'id': 't', 'name': 'Read', 'input': {'file_path': path}}]}}


def result(error=False):
    return {'type': 'user', 'timestamp': stamp(1), 'message': {'content': [
        {'type': 'tool_result', 'tool_use_id': 't', 'is_error': error, 'content': 'out'}]}}


def repeat(aid):
    return notice(aid, text='This report was delivered to you as a message; it is not repeated here.')


def handed(message):
    return {'type': 'assistant', 'message': {'content': [
        {'type': 'tool_use', 'name': 'SubagentHandback', 'input': {'message': message}}]}}


COMPACT = {'type': 'system', 'subtype': 'compact_boundary'}


def jsonl(rows):
    fd, path = tempfile.mkstemp(dir=TMP, suffix='.jsonl')
    with os.fdopen(fd, 'w') as f:
        f.write(''.join(json.dumps(r) + '\n' for r in rows))
    return path


def stopped(sid, aid, text='the report', kind='orchestrator', rows=()):
    reports.run({'hook_event_name': 'SubagentStop', 'session_id': sid, 'agent_id': aid, 'agent_type': kind,
                 'agent_transcript_path': jsonl(rows), 'last_assistant_message': text})


def turn_end(sid, rows):
    reports.run({'hook_event_name': 'Stop', 'session_id': sid, 'transcript_path': jsonl(rows)})


def listed(sid, source='compact'):
    return reports.run({'hook_event_name': 'SessionStart', 'session_id': sid, 'source': source})


class Reports(unittest.TestCase):
    def setUp(self):
        self.state = own_state(self)
        self.folder = os.path.join(self.state, 'reports')

    def path(self, sid, aid):
        return os.path.join(self.folder, f'{sid}--{aid}.md')

    def text(self, sid, aid):
        with open(self.path(sid, aid)) as f:
            return f.read()

    def test_stores_only_orchestrators_and_the_latest_stop_wins(self):
        stopped('s1', 'w1', kind='worker-sonnet')
        self.assertFalse(os.path.exists(self.path('s1', 'w1')))
        stopped('s1', 'o1', 'first')
        stopped('s1', 'o1', 'second')
        self.assertEqual(self.text('s1', 'o1'), 'second')

    def test_a_handback_is_the_report(self):
        rows = [{'type': 'assistant', 'message': {'content': [
            {'type': 'tool_use', 'name': 'SubagentHandback', 'input': {'message': m}}]}} for m in ('early', 'full report')]
        stopped('s1', 'o1', 'Sent it.', rows=rows)
        self.assertEqual(self.text('s1', 'o1'), 'full report')

    def test_ids_cannot_leave_the_folder(self):
        stopped('../../x', 'a/../b')
        self.assertEqual(os.listdir(self.folder), ['x--ab.md'])

    def test_before_a_compaction_with_no_turn_ending_after_it_is_listed(self):
        stopped('s1', 'o1')
        turn_end('s1', [notice('o1'), COMPACT])
        self.assertIn(self.path('s1', 'o1'), listed('s1'))

    def test_written_but_not_yet_seen_is_listed(self):
        stopped('s1', 'o1')
        turn_end('s1', [enqueued('o1')])
        self.assertIn(self.path('s1', 'o1'), listed('s1', 'resume'))

    def test_seen_after_a_compaction_then_a_stop_is_not_listed(self):
        for row in (notice, queued, peer):
            stopped('s1', 'o1')
            self.assertTrue(listed('s1'))
            turn_end('s1', [COMPACT, row('o1')])
            self.assertEqual(listed('s1'), '', row.__name__)

    def test_a_notification_older_than_the_report_does_not_count(self):
        stopped('s1', 'o1')
        turn_end('s1', [notice('o1', -60)])
        self.assertTrue(listed('s1'))

    def test_a_read_of_the_file_counts(self):
        stopped('s1', 'o1')
        turn_end('s1', [read_call(self.path('s1', 'o1')), result()])
        self.assertEqual(listed('s1'), '')

    def test_a_failed_refused_or_unanswered_read_does_not_count(self):
        stopped('s1', 'o1')
        call = read_call(self.path('s1', 'o1'))
        for rows in ([call, result(True)], [call], [call, COMPACT, result()]):
            turn_end('s1', rows)
            self.assertTrue(listed('s1'), rows)

    def test_a_repeat_notice_delivers_only_after_a_handback_since_the_compaction(self):
        early = dict(peer('o1'), timestamp=stamp(-30))
        stopped('s1', 'o1')
        for rows in ([early, COMPACT, repeat('o1')], [repeat('o1')]):
            turn_end('s1', rows)
            self.assertTrue(listed('s1'), rows)
        turn_end('s1', [COMPACT, early, repeat('o1')])
        self.assertEqual(listed('s1'), '')

    def test_a_handback_from_before_a_wake_message_is_not_the_report(self):
        wakes = ({'type': 'user', 'message': {'content': 'now fix it'}},
                 {'type': 'user', 'isMeta': True, 'origin': {'kind': 'coordinator'}, 'message': {'content': 'more'}},
                 {'type': 'attachment', 'attachment': {'type': 'queued_command', 'prompt': 'more',
                                                       'origin': {'kind': 'task-notification'}}})
        for wake in wakes:
            stopped('s1', 'o1', 'new report', rows=[handed('old report'), wake])
            self.assertEqual(self.text('s1', 'o1'), reports.LATER.join(['old report', 'new report']), wake)
        stopped('s1', 'o1', 'Sent.', rows=[handed('old'), wakes[0], handed('newer')])
        self.assertEqual(self.text('s1', 'o1'), 'newer')

    def test_no_reply_after_a_handback_is_dropped(self):
        wake = {'type': 'user', 'message': {'content': 'more'}}
        said = {'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': 'fixed R2'}]}}
        stopped('s1', 'o1', 'Ignore that.', rows=[handed('full report'), wake, said, wake])
        self.assertEqual(self.text('s1', 'o1'), reports.LATER.join(['full report', 'fixed R2', 'Ignore that.']))

    def test_an_odd_row_does_not_stop_the_settle(self):
        stopped('s1', 'o1')
        turn_end('s1', [{'type': 'user', 'message': 'hi'}, {'type': 'attachment', 'attachment': 'hi'},
                        {'type': 'user', 'origin': 'x'}, {'type': 'attachment', 'attachment': {'origin': 'x'}},
                        notice('o1')])
        self.assertEqual(listed('s1'), '')

    def test_a_tool_input_that_is_no_object_is_skipped(self):
        for odd in ('x', [1], 5, True):
            call = handed('x')
            call['message']['content'][0]['input'] = odd
            stopped('s1', 'o1', rows=[handed('the report'), call])
            self.assertEqual(self.text('s1', 'o1'), 'the report', odd)
            read = read_call('x')
            read['message']['content'][0]['input'] = odd
            turn_end('s1', [read, notice('o1')])
            self.assertEqual(listed('s1'), '', odd)
            os.remove(self.path('s1', 'o1'))

    def test_an_odd_row_does_not_stop_the_store(self):
        wake = {'type': 'user', 'origin': 'x', 'message': {'content': 'more'}}
        for row in ({'message': 'hi'}, {'attachment': 'hi'}, wake, {'attachment': {'origin': 'x'}}):
            stopped('s1', 'o1', rows=[handed('the report'), row] if row is wake else [row])
            self.assertEqual(self.text('s1', 'o1'), 'the report', row)
            os.remove(self.path('s1', 'o1'))

    def test_a_report_stored_while_the_stop_reads_is_still_listed(self):
        stopped('s1', 'o1', 'first')
        real = reports.wrapup.entries

        def slow(lines):
            yield from real(lines)
            reports.wrapup.entries = real
            time.sleep(0.05)
            stopped('s1', 'o1', 'second, unseen')

        with mock.patch.object(reports.wrapup, 'entries', slow):
            turn_end('s1', [notice('o1', text='first')])
        self.assertEqual(self.text('s1', 'o1'), 'second, unseen')
        self.assertTrue(listed('s1'))

    def test_a_tool_result_or_a_harness_nudge_is_no_wake(self):
        nudge = {'type': 'user', 'isMeta': True, 'message': {'content': '[handback-send-enforce] send it'}}
        summary = {'type': 'user', 'isCompactSummary': True, 'message': {'content': 'This session is being continued'}}
        stopped('s1', 'o1', 'Sent.', rows=[handed('full report'), result(), nudge, summary])
        self.assertEqual(self.text('s1', 'o1'), 'full report')

    def test_a_delivery_of_an_earlier_report_does_not_settle_a_later_one(self):
        stopped('s1', 'o1', 'first')
        stopped('s1', 'o1', 'second')
        bare = notice('o1')
        bare['message']['content'] = '<task-notification>\n<task-id>o1</task-id>\n</task-notification>'
        for row in (notice('o1', text='first'), peer('o1', 'first'), bare):
            turn_end('s1', [row])
            self.assertTrue(listed('s1'), row)
        turn_end('s1', [notice('o1', text='first'), notice('o1', text='second')])
        self.assertEqual(listed('s1'), '')

    def test_a_short_report_is_not_found_inside_another(self):
        stopped('s1', 'o1', 'done')
        turn_end('s1', [notice('o1', text='not done yet')])
        self.assertTrue(listed('s1'))

    def test_a_delivery_the_harness_noted_or_escaped_still_counts(self):
        text = 'Line about <file> and </task-notification> tags.\n' * 10
        stopped('s1', 'o1', text)
        sent = text.replace('<file>', '&lt;file>').replace('</task', '<\\/task')
        turn_end('s1', [notice('o1', text='NOTE: it stopped at its turn limit. ' + sent)])
        self.assertEqual(listed('s1'), '')

    def test_a_combined_report_needs_every_part_delivered(self):
        wake = {'type': 'user', 'message': {'content': 'more'}}
        stopped('s1', 'o1', 'later reply', rows=[handed('full report'), wake])
        turn_end('s1', [notice('o1', text='later reply')])
        self.assertTrue(listed('s1'))
        turn_end('s1', [peer('o1', 'full report'), notice('o1', text='later reply')])
        self.assertEqual(listed('s1'), '')

    def test_a_refused_handback_is_not_the_report(self):
        call = handed('refused draft')
        call['message']['content'][0]['id'] = 't'
        stopped('s1', 'o1', 'the real report', rows=[call, result(True)])
        self.assertEqual(self.text('s1', 'o1'), 'the real report')
        stopped('s1', 'o1', 'Sent.', rows=[call, result()])
        self.assertEqual(self.text('s1', 'o1'), 'refused draft')

    def test_a_partial_read_does_not_count(self):
        stopped('s1', 'o1')
        for part in ({'limit': 1}, {'offset': 5}):
            call = read_call(self.path('s1', 'o1'))
            call['message']['content'][0]['input'].update(part)
            turn_end('s1', [call, result()])
            self.assertTrue(listed('s1'), part)

    def test_a_new_stop_lists_it_again(self):
        stopped('s1', 'o1')
        turn_end('s1', [notice('o1')])
        stopped('s1', 'o1', 'more')
        self.assertTrue(listed('s1'))

    def test_two_chats_are_kept_apart(self):
        stopped('s1', 'o1')
        stopped('s2', 'o2')
        self.assertNotIn('s2--', listed('s1'))
        turn_end('s1', [notice('o1'), notice('o2')])
        self.assertEqual(listed('s1'), '')
        self.assertIn(self.path('s2', 'o2'), listed('s2'))

    def test_the_note_is_at_most_two_lines(self):
        for n in range(9):
            stopped('s1', f'o{n}')
        self.assertLessEqual(len(listed('s1').splitlines()), 2)
        self.assertEqual(listed('s1', 'startup'), '')

    def test_old_and_surplus_reports_are_pruned(self):
        stopped('s1', 'old')
        then = time.time() - reports.KEEP_SECONDS - 60
        os.utime(self.path('s1', 'old'), (then, then))
        for n in range(reports.KEEP + 3):
            stopped('s1', f'o{n}')
        self.assertFalse(os.path.exists(self.path('s1', 'old')))
        self.assertEqual(len([f for f in os.listdir(self.folder) if f.endswith('.md')]), reports.KEEP)

    def test_bad_input_never_fails_a_stop(self):
        env = dict(os.environ, CLAUDE_GUARD_STATE=self.state)
        bad = [('reports.py', h) for h in (
            [], {'hook_event_name': 'Stop', 'session_id': 's', 'transcript_path': '/nonexistent'},
            {'hook_event_name': 'SubagentStop', 'agent_type': 'orchestrator', 'agent_id': 5})]
        self.assertEqual(run_hooks(env, bad), ['', '', ''])

    def test_main_may_read_only_a_report(self):
        stopped('s1', 'o1')
        report = self.path('s1', 'o1')
        sibling, evil = os.path.join(self.state, 'other.md'), self.folder + '-evil'
        os.makedirs(os.path.join(self.folder, 'sub'))
        os.makedirs(evil)
        for f in (sibling, os.path.join(evil, 'a.md'), os.path.join(self.folder, 'sub', 'a.md'),
                  os.path.join(self.folder, 's1--o1.done')):
            open(f, 'w').close()
        link = os.path.join(self.folder, 'link.md')
        os.symlink(sibling, link)

        def refused(tool, path):
            return route.decide(pre(tool, 'main-reads', tool_input={'file_path': path})) is not None

        self.assertFalse(refused('Read', report))
        for path in (sibling, link, os.path.join(evil, 'a.md'), os.path.join(self.folder, 'sub', 'a.md'),
                     os.path.join(self.folder, 's1--o1.done'), os.path.join(self.folder, 'sub', '..', 's1--o1.md'),
                     self.folder + '/../other.md', os.path.join(self.folder, 'none.md')):
            self.assertTrue(refused('Read', path), path)
        self.assertTrue(refused('Write', report))
        self.assertTrue(refused('Edit', report))


if __name__ == '__main__':
    unittest.main()
