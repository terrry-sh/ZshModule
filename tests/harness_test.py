"""Expected failures in the harness, using the actual shell and native module."""
import json
import os
from pathlib import Path
import signal
import shlex
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from support.processes import snapshot
from support.session import HarnessFailure, Session


class HarnessFailures(unittest.TestCase):
    def verify_artifact(self, failure):
        artifact = Path(failure.artifact)
        report = json.loads((artifact / 'report.json').read_text())
        self.assertTrue((artifact / 'terminal.bin').exists())
        self.assertTrue((artifact / 'screen.txt').exists())
        self.assertTrue(report['reason'])
        self.assertTrue(report['actions'])
        self.assertIn('events', report)
        self.assertIn('cursor', report)
        self.assertIn('build', report)
        self.assertIsNotNone(report['process_status'])
        self.assertIsNotNone(report['cleanup'])
        self.assertFalse(report['fixture_exists'])
        self.assertFalse(Path(report['fixture']).exists())
        self.assertEqual(report['processes']['survivors'], [])
        # Check OS state independently of the persisted cleanup verdict.
        current = snapshot()
        for record in report['processes']['processes']:
            now = current.get(record['pid'])
            if now and now['started'] == record['started']:
                self.assertTrue(now['state'].startswith('Z'), now)
        return artifact, report

    def healthy_after(self):
        with Session(self.id() + '-recovery') as shell:
            result = shell.capture('print HARNESS_RECOVERED')
            shell.check_result(result, stdout=b'HARNESS_RECOVERED\n', stderr=b'', status=0)
            shell.exit()

    def reject(self, exercise, pattern, **options):
        started = time.monotonic()
        with self.assertRaisesRegex(HarnessFailure, pattern) as caught:
            with Session(self.id(), timeout=.5, cleanup_timeout=2, **options) as shell:
                exercise(shell)
        # .5s assertion + 2s cleanup, with explicit headroom for process snapshots
        # and report I/O. This is a failure deadline, not a latency benchmark.
        self.assertLess(time.monotonic() - started, 5)
        artifact, report = self.verify_artifact(caught.exception)
        self.assertEqual(report['cleanup_errors'], [])
        self.healthy_after()
        return artifact, report

    def test_wrong_command_bytes_are_rejected_and_streams_retained(self):
        def exercise(shell):
            result = shell.capture("printf '\\377\\000WRONG'; print -ru2 ERROR; false")
            shell.check_result(result, stdout=b'\xff\x00RIGHT', stderr=b'ERROR\n', status=1)
        artifact, report = self.reject(exercise, 'Command result mismatch')
        self.assertEqual((artifact / 'stdout').read_bytes(), b'\xff\x00WRONG')
        self.assertEqual((artifact / 'stderr').read_bytes(), b'ERROR\n')
        self.assertTrue(any('actual_result' in action for action in report['actions']))

    def test_wrong_status_is_rejected(self):
        self.reject(lambda s: s.check_result(s.capture('false'), status=0), 'Command result mismatch')

    def test_wrong_stderr_is_rejected(self):
        self.reject(lambda s: s.check_result(s.capture('print -ru2 WRONG'), stderr=b'RIGHT\n'), 'Command result mismatch')

    def test_wrong_screen_text_is_rejected(self):
        def exercise(shell):
            shell.type('print RIGHT')
            shell.expect_input('print WRONG')
        artifact, report = self.reject(exercise, "input .*WRONG")
        self.assertIn('print RIGHT', (artifact / 'screen.txt').read_text())
        self.assertEqual(report['failure_state']['cursor'], report['cursor'])
        self.assertTrue((artifact / 'terminal-final.bin').exists())

    def test_wrong_cursor_is_rejected(self):
        def exercise(shell):
            shell.type('print 界')
            shell.expect_input('print 界', cursor_column=2)
        _, report = self.reject(exercise, 'cursor column 2')
        self.assertEqual(report['cursor'][0], 10)

    def test_old_visible_output_does_not_complete_a_new_command(self):
        def exercise(shell):
            shell.type('print STALE_RESULT')
            shell.submit()
            shell.expect_output('STALE_RESULT')
            shell.type('sleep 60 # STALE_RESULT')
            shell.submit(timeout=.2)
        _, report = self.reject(exercise, 'command completion 3')
        self.assertEqual(len(report['failure_state']['events']), 2)

    def test_hung_command_has_bounded_cleanup(self):
        _, report = self.reject(lambda s: s.capture("trap '' INT TERM; sleep 60", timeout=.2),
                                'command completion 2')
        self.assertTrue(any(row['pid'] != report['processes']['root']
                            for row in report['processes']['processes']))
        self.assertTrue(report['processes']['signals'])

    def test_dead_shell_cannot_satisfy_a_stale_screen_predicate(self):
        def exercise(shell):
            shell.type('print NOT_EXECUTED')
            shell.expect_input('print NOT_EXECUTED')
            os.kill(shell.pid, signal.SIGKILL)
            shell.wait(lambda: shell.returncode is not None, 'test shell exit', allow_exit=True)
            shell.expect_input('print NOT_EXECUTED')
        _, report = self.reject(exercise, 'shell terminated unexpectedly')
        self.assertEqual(report['process_status'], -signal.SIGKILL)

    def test_hung_up_terminal_cannot_satisfy_a_stale_screen_predicate(self):
        def exercise(shell):
            shell.type('print NOT_EXECUTED')
            shell.expect_input('print NOT_EXECUTED')
            shell.hangup()
            shell.expect_input('print NOT_EXECUTED')
        _, report = self.reject(exercise, 'terminal hung up')
        self.assertTrue(report['terminal_hung_up'])

    def test_input_after_terminal_hangup_is_rejected(self):
        def exercise(shell):
            shell.hangup()
            shell.send(b'x')
        _, report = self.reject(exercise, 'Cannot send input: terminal hung up')
        self.assertTrue(report['terminal_hung_up'])

    def test_post_exit_wait_still_requires_its_predicate_and_honors_deadline(self):
        def exercise(shell):
            shell.hangup()
            shell.wait(lambda: shell.returncode is not None, 'hangup exit', allow_exit=True)
            started = time.monotonic()
            try:
                shell.wait(lambda: False, 'impossible post-exit predicate',
                           timeout=.15, allow_exit=True)
            finally:
                self.assertGreaterEqual(time.monotonic() - started, .15)
        _, report = self.reject(exercise, 'impossible post-exit predicate')
        self.assertTrue(report['terminal_hung_up'])

    def test_closed_completion_pipe_is_rejected(self):
        def exercise(shell):
            shell.type('exec {RZSH_TEST_FD}>&-; print PIPE_CLOSED')
            shell.submit()
        _, report = self.reject(exercise, 'completion pipe closed')
        self.assertFalse(report['completion_pipe_open'])

    def test_background_job_is_owned_and_cleaned(self):
        observed = []
        def exercise(shell):
            shell.type('sleep 60 & print -r -- $! > background.pid')
            shell.submit()
            child = int((shell.cwd / 'background.pid').read_text())
            shell.processes.refresh()
            row = next(row for row in shell.processes.live() if row['pid'] == child)
            self.assertEqual(row['session'], shell.pid)
            self.assertNotEqual(row['group'], shell.pid)
            observed.append(child)
            shell.expect_input('BACKGROUND_FAILURE', timeout=.1)
        _, report = self.reject(exercise, 'BACKGROUND_FAILURE')
        self.assertIn(observed[0], [row['pid'] for row in report['processes']['processes']])

    def test_partial_completion_event_is_rejected(self):
        def exercise(shell):
            shell.type("print -nu $RZSH_TEST_FD -- '2 '; exec {RZSH_TEST_FD}>&-")
            shell.submit()
        _, report = self.reject(exercise, 'partial event')
        self.assertEqual(report['completion_pending_hex'], b'2 '.hex())

    def test_invalid_and_duplicate_events_are_rejected(self):
        for event in ('bogus', '1 0', '2 999'):
            with self.subTest(event=event):
                self.reject(lambda s: (s.type(f"print -ru $RZSH_TEST_FD -- '{event}'"), s.submit()),
                            'invalid completion event')

    def test_startup_exit_retains_final_disposition(self):
        _, report = self.reject(lambda s: self.fail('startup unexpectedly succeeded'),
                                'initial command-completion event', init='exit 17')
        self.assertEqual(report['process_status'], 17)

    def test_startup_hang_cleans_child_and_fixture(self):
        _, report = self.reject(lambda s: self.fail('startup unexpectedly succeeded'),
                                'initial command-completion event', init="trap '' INT TERM; sleep 60")
        self.assertGreaterEqual(len(report['processes']['processes']), 2)

    def test_orphaned_provider_descendant_is_cleaned_without_touching_unrelated_process(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ready = root / 'ready.json'
            child = root / 'child.py'
            child.write_text(
                'import os,signal,time,pathlib\n'
                'signal.signal(signal.SIGTERM,signal.SIG_IGN)\n'
                'signal.signal(signal.SIGINT,signal.SIG_IGN)\n'
                f'pathlib.Path({str(root / "child-ready")!r}).write_text(str(os.getpid()))\n'
                'while True: signal.pause()\n')
            worker = root / 'worker'
            implementation = root / 'worker.py'
            implementation.write_text(
                'import os,json,pathlib,signal,subprocess\n'
                f'p=subprocess.Popen([{sys.executable!r},{str(child)!r}],start_new_session=True)\n'
                f'pathlib.Path({str(ready)!r}).write_text(json.dumps([os.getpid(),p.pid]))\n'
                'while True: signal.pause()\n')
            worker.write_text('#!/bin/sh\nexec ' + shlex.quote(sys.executable) + ' '
                              + shlex.quote(str(implementation)) + '\n')
            worker.chmod(0o755)
            unrelated = subprocess.Popen(['/bin/sleep', '60'])
            observed = []
            trackers = []
            try:
                def exercise(shell):
                    trackers.append(shell.processes)
                    shell.wait(lambda: ready.exists() and (root / 'child-ready').exists(), 'provider descendants ready', timeout=3)
                    worker_pid, child_pid = json.loads(ready.read_text())
                    observed.extend((worker_pid, child_pid))
                    shell.processes.refresh()
                    self.assertIn(child_pid, [row['pid'] for row in shell.processes.live()])
                    self.assertEqual(os.getsid(child_pid), child_pid)
                    os.kill(worker_pid, signal.SIGKILL)
                    shell.expect_input('DELIBERATE_FAILURE', timeout=.1)
                _, report = self.reject(exercise, 'DELIBERATE_FAILURE', env_override={'RZSH_WORKER': str(worker)})
                self.assertIsNone(unrelated.poll(), 'cleanup touched an unrelated process')
                targeted = [row['pid'] for row in report['processes']['signals']]
                self.assertIn(observed[1], targeted)
                self.assertIn('SIGKILL', [entry['signal'] for entry in report['processes']['signals']
                                        if entry['pid'] == observed[1]])
                self.assertNotIn(unrelated.pid, targeted)
            finally:
                unrelated.terminate()
                unrelated.wait(timeout=3)
                # The normal assertion verifies cleanup; this fixture-owned
                # fallback protects the test host if that assertion regresses.
                for tracker in trackers:
                    tracker.signal(signal.SIGKILL)

    def test_cleanup_error_does_not_replace_primary_failure(self):
        shell = Session(self.id(), timeout=.5)
        caught = None
        try:
            # Inject an OS-signaling failure in the harness, never in the editor.
            with patch.object(shell.processes, 'signal', side_effect=OSError('injected cleanup error')):
                with self.assertRaisesRegex(HarnessFailure, 'command completion 2') as caught:
                    with shell:
                        shell.capture("trap '' INT TERM; sleep 60", timeout=.1)
            self.assertIn('injected cleanup error', ' '.join(shell.cleanup_errors))
            self.assertIn('command completion 2', str(caught.exception))
            report = json.loads((shell.artifact / 'report.json').read_text())
            self.assertIn('command completion 2', report['reason'])
            self.assertTrue(report['cleanup_errors'])
        finally:
            shell.processes.signal(signal.SIGKILL)
            end = time.monotonic() + 2
            while shell.processes.refresh() and time.monotonic() < end:
                shell.processes.signal(signal.SIGKILL)
            shell.save_failure('post-test fallback cleanup')
        self.verify_artifact(caught.exception)
        self.healthy_after()


if __name__ == '__main__':
    unittest.main()
