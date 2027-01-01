#!/usr/bin/env python3
"""The wrap-up gate asks for no wrap-up when an agent only pauses, and still asks when it really finishes. Every
transcript here is made up."""
import json, os, tempfile, unittest

from tests import TMP, HERE, own_state
import wrapup

WAITING = 'The first pass is in. I will wait for the checker to report before I close this.'
PLAIN = 'The table is built and every row checks out.'
CHILD = 'a1b2c3d4e5f6a7b8c'


def stamp(second):
    return f'2030-01-01T00:00:{second:02d}.000Z'


def prompt():
    return {'type': 'user', 'origin': {'kind': 'human'}, 'message': {'content': 'build the table'}}


def spawn():
    return {'type': 'assistant', 'message': {'content': [{'type': 'tool_use', 'id': 'm1', 'name': 'Agent', 'input': {
        'description': 'Build it', 'subagent_type': 'worker-sonnet', 'run_in_background': True}}]}}


def reply():
    return {'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': 'Noted.'}]}}


def notice(result, summary='Agent "Build it" finished', task='a0000000000000001', status='completed', second=30, **extra):
    text = (f'<task-notification>\n<task-id>{task}</task-id>\n<status>{status}</status>\n'
            f'<summary>{summary}</summary>\n<result>{result}</result>\n</task-notification>')
    return dict({'type': 'user', 'origin': {'kind': 'task-notification'}, 'timestamp': stamp(second),
                 'message': {'content': text}}, **extra)


def tool(name, said, second=10, error=False, **given):
    """A call in an agent's own transcript and its result, which carries no toolUseResult."""
    call = f'c-{name}-{second}'
    return [{'type': 'assistant', 'isSidechain': True, 'timestamp': stamp(second), 'message': {'content': [
                {'type': 'tool_use', 'id': call, 'name': name, 'input': given}]}},
            {'type': 'user', 'isSidechain': True, 'timestamp': stamp(second), 'message': {'content': [
                {'type': 'tool_result', 'tool_use_id': call, 'is_error': error,
                 'content': [{'type': 'text', 'text': said}]}]}}]


def resumed(second=10):
    return tool('SendMessage', json.dumps({'success': True, 'message': 'Resuming agent a1b2c3d',
                                           'resumedAgentId': CHILD}, separators=(',', ':')), second, to=CHILD)


def launched(second=10):
    return tool('Agent', f'Async agent launched successfully.\nagentId: {CHILD}', second)


def child_done(second=20, status='completed', summary='Agent "Check it" finished'):
    return dict(notice('Checked.', summary, CHILD, status, second), isSidechain=True)


class PausedAgent(unittest.TestCase):
    def setUp(self):
        own_state(self)
        self.folder = tempfile.mkdtemp(dir=TMP)
        self.path = os.path.join(self.folder, 'main.jsonl')

    def write(self, path, entries):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as f:
            f.writelines(json.dumps(e, separators=(',', ':')) + '\n' for e in entries)

    def stop(self, last, own=None, running=()):
        """The decision at a stop after `last` arrived. `own` is the reporting agent's transcript, when it has one."""
        if own is not None:
            self.write(os.path.join(self.folder, 'main', 'subagents', 'agent-a0000000000000001.jsonl'), own)
        self.write(self.path, [prompt(), spawn(), reply(), last])
        return wrapup.decide(dict(hook_event_name='Stop', stop_hook_active=False, background_tasks=list(running),
                                  last_assistant_message='Noted.', transcript_path=self.path))

    def assertAsks(self, decision):
        self.assertEqual((decision or {}).get('decision'), 'block')

    def worker(self, description, task):
        """A main chat's Agent call and the result that names the agent it started."""
        return [{'type': 'assistant', 'message': {'content': [{'type': 'tool_use', 'id': task, 'name': 'Agent', 'input': {
                    'description': description, 'subagent_type': 'general-purpose', 'run_in_background': True}}]}},
                {'type': 'user', 'toolUseResult': {'agentId': task, 'description': description, 'isAsync': True},
                 'message': {'content': [{'type': 'tool_result', 'tool_use_id': task, 'content': 'started'}]}}]

    def after(self, *descriptions):
        """The decision once each of these workers has started and reported."""
        tasks = [f'a{n:016d}' for n in range(len(descriptions))]
        self.write(self.path, [prompt(), *(e for d, t in zip(descriptions, tasks) for e in self.worker(d, t)), reply(),
                               *(notice(PLAIN, f'Agent "{d}" finished', t) for d, t in zip(descriptions, tasks))])
        return wrapup.decide(dict(hook_event_name='Stop', stop_hook_active=False, background_tasks=[],
                                  last_assistant_message='Noted.', transcript_path=self.path))

    def test_r1_the_page_worker_needs_no_wrap_up(self):
        self.assertIsNone(self.after('Apps: page'))
        self.assertIsNone(self.after('Apps: page: the audit'))

    def test_r1_other_apps_workers_and_work_beside_a_page_still_need_one(self):
        for descriptions in (('Apps: add a chart',), ('Apps: page speed fix',), ('Build it', 'Apps: page'),
                             ('Apps: page', 'Build it')):
            self.assertAsks(self.after(*descriptions))

    def test_an_agent_that_says_it_waits_on_a_child_it_resumed_is_only_paused(self):
        self.assertIsNone(self.stop(notice(WAITING), resumed()))

    def test_waiting_on_a_first_run_child_that_was_resumed_is_only_paused(self):
        """The child first ran in the foreground and handed back. A message then set it going again, so the harness
        calls the notice finished although the child still runs."""
        first = tool('Agent', f'[Subagent hand-back] First round done.\nagentId: {CHILD}', 5)
        queued = tool('SendMessage', '{"success":true,"message":"Message queued for delivery at its next tool round."}',
                      15, to=CHILD)
        last = notice('The helper from round one is still running and its edits are not saved yet. I told it what to '
                      'keep.\n\nThe second look comes after that. I\'m now waiting on its report.')
        own = first + resumed() + queued
        self.assertIsNone(self.stop(last, own))
        self.assertAsks(self.stop(last, own + [child_done()]))  # the same words once the child has ended
        self.assertAsks(self.stop(notice(PLAIN), own + [child_done()]))

    def test_every_way_of_leaving_work_outstanding_counts(self):
        for own in (launched(),
                    tool('Bash', 'Command running in background with ID: b77. Output is being written.', command='make check'),
                    tool('Bash', 'Command did not complete within its 90s timeout and was moved to the background '
                                 '(ID: b66). Output follows.', command='make check'),
                    tool('Bash', 'Command was moved to the background (ID: b65) so that a message can reach you.',
                         command='make check'),
                    tool('Monitor', 'Monitor started (task b88, timeout 1000ms).'),
                    tool('SendMessage', '{"success":true,"message":"Message queued for delivery"}', to=CHILD),
                    # a child that only paused, or reported after the notice, is still outstanding
                    launched() + [child_done(summary='Agent "Check it" is waiting on its own background work')],
                    launched() + [child_done(second=40)]):
            self.assertIsNone(self.stop(notice(WAITING), own))

    def test_the_same_words_with_nothing_outstanding_still_ask(self):
        self.assertAsks(self.stop(notice(WAITING)))  # no transcript of its own
        for own in ([], tool('Bash', 'Command running in background with ID: b77.', command='npm run dev'),
                    tool('Agent', f'agentId: {CHILD}\nThe check passed.'),
                    tool('SendMessage', '{"success":false,"message":"queued for delivery failed"}', to=CHILD),
                    launched() + tool('TaskStop', 'Stopped.', 15, task_id=CHILD)):
            self.assertAsks(self.stop(notice(WAITING), own))

    def test_outstanding_work_without_waiting_words_still_asks(self):
        for said in (PLAIN, 'I will wait for your answer on the colours.', WAITING + ' x' * 400):
            self.assertAsks(self.stop(notice(said), launched()))

    def test_saying_that_nothing_still_runs_is_no_waiting_line(self):
        for said in ('All five parts are in, and nothing of mine is still running.', 'No checks are still going.'):
            self.assertAsks(self.stop(notice(said), launched()))
        self.assertIsNone(self.stop(notice('Nothing failed so far. The fuzz run is still going.'), launched()))

    def test_a_child_that_already_reported_still_asks(self):
        handed = {'type': 'user', 'isSidechain': True, 'timestamp': stamp(20), 'message': {'content': 'Checked.'},
                  'origin': {'kind': 'peer', 'handback': True, 'senderTaskId': CHILD}}
        for report in (child_done(), child_done(status='killed'), handed):
            self.assertAsks(self.stop(notice(WAITING), launched() + [report]))

    def test_killed_and_failed_notices_are_no_pause(self):
        for status in ('killed', 'failed'):
            self.assertAsks(self.stop(notice(WAITING, status=status), launched()))

    def test_a_summary_that_says_waiting_asks_for_nothing(self):
        self.assertIsNone(self.stop(notice('Waiting.', 'Agent "Build it" is waiting on its own background work')))

    def test_a_turn_limit_notice_that_ends_in_the_waiting_note_is_a_pause(self):
        said = 'The harness left a note that work is still running.'
        summary = 'Agent "Build it" stopped at its 40-turn limit (partial result)'
        self.assertAsks(self.stop(notice(said, summary)))
        self.assertIsNone(self.stop(notice(said, summary, resultEndsInWaitingNote=True)))
        text = notice(said, summary)['message']['content']
        self.assertIsNone(self.stop({'type': 'attachment', 'timestamp': stamp(30), 'attachment': {
            'type': 'queued_command', 'commandMode': 'task-notification', 'prompt': text,
            'resultEndsInWaitingNote': True}}, running=[{'type': 'local_agent', 'status': 'running'}]))


if __name__ == '__main__':
    unittest.main()
