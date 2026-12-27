"""M7.3 worker lifecycle migrations with controlled replies, not readiness sleeps."""
from pathlib import Path
import tempfile
import unittest

from support.controlled_worker import ControlledWorker
from support.session import Session


class WorkerInteractions(unittest.TestCase):
    def session(self, worker, suffix=''):
        return Session(self.id() + suffix, env_override={'RZSH_WORKER': str(worker.executable)})

    def shown(self, shell, text):
        shell.expect_screen(lambda screen: any(text in row for row in screen.display), text)

    def gone(self, shell, event):
        # Verify the product retired this owned worker before harness cleanup.
        records = [row for row in shell.processes.records.values() if row['pid'] == event['pid']]
        self.assertEqual(len(records), 1)
        identity = records[0]['started']
        shell.wait(lambda: not any(row['pid'] == event['pid'] and row['started'] == identity
                                   for row in shell.processes.refresh()),
                   f"owned worker {event['pid']} retired")

    def recover(self, shell, worker, number):
        shell.press('Tab')
        event = worker.request(shell, number)
        worker.send(shell, event, worker.response(event), final=True, exit=True)
        self.shown(shell, 'RECOVERED_CANDIDATE')
        sequence = shell.events[-1][0]
        shell.press('Enter')
        shell.expect_input('print RECOVERED ')
        self.assertEqual(shell.events[-1][0], sequence, 'selection executed a command')
        shell.check_result(shell.submit())
        shell.expect_output('RECOVERED')
        shell.exit()
        return event

    def test_worker_timeout_preserves_draft_and_recovers(self):
        with tempfile.TemporaryDirectory(prefix='rzsh-worker-') as tmp:
            with ControlledWorker(Path(tmp)) as worker, self.session(worker) as shell:
                shell.type('rec')
                shell.press('Tab')
                event = worker.request(shell, 1)
                self.shown(shell, 'Completing')
                # Redraw remains usable while the external worker is blocked.
                offset = len(shell.raw)
                shell.send(b'\x0c')
                shell.wait(lambda: b'\x1b[2J' in shell.raw[offset:], 'pending completion redraw')
                shell.expect_input('rec')
                self.shown(shell, 'provider timed out')
                shell.expect_input('rec')
                self.assertEqual(len(shell.events), 1)
                self.gone(shell, event)
                recovered = self.recover(shell, worker, 2)
                self.assertGreater(recovered['request']['id'], event['request']['id'])

    def test_worker_crash_preserves_shell_and_complete_reply_survives_eof(self):
        with tempfile.TemporaryDirectory(prefix='rzsh-worker-') as tmp:
            with ControlledWorker(Path(tmp)) as worker, self.session(worker) as shell:
                shell.type('rec')
                shell.press('Tab')
                event = worker.request(shell, 1)
                worker.send(shell, event, crash=9)
                self.shown(shell, 'Provider unavailable')
                shell.expect_input('rec')
                self.assertEqual(len(shell.events), 1)
                self.gone(shell, event)
                self.recover(shell, worker, 2)

    def cancel(self, action):
        with tempfile.TemporaryDirectory(prefix='rzsh-worker-') as tmp:
            with ControlledWorker(Path(tmp)) as worker, self.session(worker, '-' + action) as shell:
                shell.type('rec')
                shell.press('Tab')
                event = worker.request(shell, 1)
                self.shown(shell, 'Completing')
                if action == 'edit':
                    shell.type('X')
                    shell.expect_input('recX')
                else:
                    shell.press(action)
                self.gone(shell, event)
                expected = 'recX' if action == 'edit' else 'rec'
                shell.press('Left')
                shell.expect_input(expected, cursor_column=len(expected) + 1)
                self.assertTrue(all('Completing' not in row for row in shell.screen.display))
                # Release a stale response to the retired process's private gate.
                # No replacement process can consume it; the old PID must be gone.
                worker.send(shell, event, worker.response(event, stale=True, label='STALE_RESPONSE'),
                            final=True, wait=False)
                shell.press('Right')
                shell.expect_input(expected)
                recovered = self.recover(shell, worker, 2)
                self.assertNotEqual(recovered['pid'], event['pid'])
                self.assertGreater(recovered['request']['id'], event['request']['id'])
                self.assertNotIn(b'STALE_RESPONSE', shell.raw)
                self.assertEqual([entry['pid'] for entry in worker.events('sent')], [recovered['pid']])

    def test_ctrl_g_and_edit_cancel_pending_provider(self):
        for action in ('Ctrl-G', 'edit'):
            with self.subTest(action=action):
                self.cancel(action)

    def test_escape_cancels_and_discards_stale_worker(self):
        self.cancel('Escape')

    def test_fragmented_reply_and_recovery_from_invalid_request_id(self):
        with tempfile.TemporaryDirectory(prefix='rzsh-worker-') as tmp:
            with ControlledWorker(Path(tmp)) as worker, self.session(worker) as shell:
                shell.type('rec')
                shell.press('Tab')
                bad = worker.request(shell, 1)
                # Invalid frames retire the worker immediately. Its post-write
                # acknowledgement can race SIGKILL; the editor reply proves delivery.
                worker.send(shell, bad, worker.response(bad, stale=True, label='STALE_RESPONSE'),
                            final=True, wait=False)
                self.shown(shell, 'Invalid provider data')
                shell.expect_input('rec')
                self.assertNotIn(b'STALE_RESPONSE', shell.raw)
                self.gone(shell, bad)
                shell.press('Tab')
                event = worker.request(shell, 2)
                self.assertGreater(event['request']['id'], bad['request']['id'])
                self.shown(shell, 'Completing')
                frame = worker.response(event)
                # Withhold the rest until a new editor redraw proves the event
                # loop is responsive with the incomplete frame still pending.
                for part in (frame[:2], frame[2:4], frame[4:20]):
                    worker.send(shell, event, part)
                    offset = len(shell.raw)
                    shell.send(b'\x0c')
                    shell.wait(lambda: b'\x1b[2J' in shell.raw[offset:]
                               and b'Completing' in shell.raw[offset:],
                               'fresh pending redraw after partial worker frame')
                    shell.expect_input('rec')
                    self.assertTrue(all('RECOVERED_CANDIDATE' not in row
                                        for row in shell.screen.display))
                    self.assertEqual(len(shell.events), 1)
                worker.send(shell, event, frame[20:], final=True, exit=True)
                self.shown(shell, 'RECOVERED_CANDIDATE')
                shell.press('Enter')
                shell.expect_input('print RECOVERED ')
                self.assertEqual(len(shell.events), 1)
                shell.check_result(shell.submit())
                shell.expect_output('RECOVERED')
                shell.exit()

    def test_cached_completion_avoids_second_provider_request(self):
        with tempfile.TemporaryDirectory(prefix='rzsh-worker-') as tmp:
            with ControlledWorker(Path(tmp)) as worker, self.session(worker) as shell:
                shell.type('cache')
                shell.press('Tab')
                event = worker.request(shell, 1)
                frame = worker.response(event, insert=b'print CACHED', label='CACHE_CANDIDATE')
                worker.send(shell, event, frame, final=True)
                self.shown(shell, 'CACHE_CANDIDATE')
                shell.press('Ctrl-G')
                shell.expect_screen(lambda screen: all('CACHE_CANDIDATE' not in row
                                                        for row in screen.display),
                                    'first completion menu dismissed')
                shell.expect_input('cache')
                shell.press('Tab')
                self.shown(shell, 'CACHE_CANDIDATE')
                self.assertEqual(len(worker.events('request')), 1)
                shell.press('Enter')
                shell.expect_input('print CACHED ')
                self.assertEqual(len(shell.events), 1)
                shell.check_result(shell.submit())
                shell.expect_output('CACHED')
                shell.exit()


if __name__ == '__main__':
    unittest.main()
