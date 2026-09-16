"""Real-process checks of the guided runner; these do NOT validate GUI terminals."""
import fcntl
import os
from pathlib import Path
import pty
import select
import signal
import struct
import sys
import tempfile
import termios
import time
import unittest

import pyte

from support.real_terminal import (CLI, STEPS, begin_step, check_step, events,
                                   prepare, read_json, verify_behavior)
from support.session import Session


class Fixture:
    def __init__(self, base):
        self.run = prepare('ghostty', 'protocol fixture; no real font', 'not-a-GUI',
                           base=base, evidence_kind='protocol-only')
        self.screen = pyte.Screen(80, 24)
        self.stream = pyte.ByteStream(self.screen)
        self.raw = bytearray()
        self.status = None
        self.pid, self.fd = pty.fork()
        if not self.pid:
            fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack('HHHH', 24, 80, 0, 0))
            env = dict(os.environ, TERM='xterm-256color')
            env.pop('TMUX', None)
            os.execve(sys.executable, [sys.executable, str(CLI), '_launch', str(self.run)], env)
        try:
            self.wait(lambda: bool(events(self.run)))
            self.prompt()
        except BaseException:
            self.close()
            raise

    def pump(self):
        if select.select([self.fd], [], [], .02)[0]:
            try:
                data = os.read(self.fd, 65536)
            except OSError:
                data = b''
            self.raw.extend(data)
            self.stream.feed(data)
        if self.status is None:
            pid, status = os.waitpid(self.pid, os.WNOHANG)
            if pid:
                self.status = os.waitstatus_to_exitcode(status)

    def wait(self, predicate, timeout=5):
        end = time.monotonic() + timeout
        while not predicate():
            self.pump()
            if time.monotonic() > end or (self.status is not None and not predicate()):
                raise AssertionError(f'Fixture wait failed: {bytes(self.raw)!r}')

    def prompt(self):
        self.wait(lambda: self.screen.display[self.screen.cursor.y].rstrip() == '❯'
                  and self.screen.cursor.x == 2)

    def action(self, action, value):
        if action == 'type':
            data = value.encode()
        elif action == 'paste':
            data = b'\x1b[200~' + value.encode() + b'\x1b[201~'
        elif action == 'key':
            data = Session.KEYS[value]
        elif action == 'resize':
            columns, rows = value
            self.screen.resize(lines=rows, columns=columns)
            fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack('HHHH', rows, columns, 0, 0))
            os.kill(read_json(self.run / 'process.json')['shell_pid'], signal.SIGWINCH)
            return
        else:
            raise ValueError(action)
        while data:
            data = data[os.write(self.fd, data):]

    def close(self):
        if self.status is None:
            try:
                os.write(self.fd, b'\x03\x04')
                self.wait(lambda: self.status is not None, timeout=2)
            except (AssertionError, OSError):
                if (self.run / 'process.json').exists():
                    shell_pid = read_json(self.run / 'process.json')['shell_pid']
                    try:
                        os.kill(shell_pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                try:
                    os.kill(self.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                if self.status is None:
                    os.waitpid(self.pid, 0)
        os.close(self.fd)


class TerminalAcceptanceProtocol(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.fixture = Fixture(Path(self.temp.name))
        self.addCleanup(self.fixture.close)

    def test_shared_scenarios_and_terminal_restoration(self):
        fixture = self.fixture
        for step in STEPS:
            begin_step(fixture.run, step)
            before = len(events(fixture.run))
            for action, value in step['actions']:
                fixture.action(action, value)
            if 'status' in step:
                fixture.wait(lambda: len(events(fixture.run)) > before)
                fixture.prompt()
            elif step.get('exited'):
                fixture.wait(lambda: fixture.status is not None)
            elif step['id'] == 'paste-undone':
                fixture.prompt()
            else:
                # Observe current rendered input before asserting no execution.
                expected = {
                    'editing': '❯ rt-record edit AB',
                    'unicode-narrow': ' A界',
                    'unicode-wide': '❯ rt-record unicode A界',
                    'paste-held': '... rt-record paste-two TWO',
                }[step['id']]
                fixture.wait(lambda: fixture.screen.display[fixture.screen.cursor.y].rstrip() == expected)
            result = check_step(fixture.run, 'pending')
            self.assertEqual(result['behavior'], 'passed', result)
        self.assertEqual(read_json(fixture.run / 'run.json')['status'], 'protocol-only')
        self.assertEqual(fixture.status, 0)
        self.assertTrue(read_json(fixture.run / 'exit.json')['modes_restored'])

    def test_wrong_output_is_rejected_with_evidence(self):
        run = self.fixture.run
        begin_step(run, STEPS[0])
        self.fixture.action('type', 'rt-record edit WRONG')
        check_step(run, 'pending')
        begin_step(run, STEPS[1])
        self.fixture.action('key', 'Enter')
        self.fixture.wait(lambda: len(events(run)) > 1)
        result = check_step(run, 'pending')
        self.assertEqual(result['behavior'], 'failed')
        self.assertIn('WRONG', result['error'])
        self.assertEqual(read_json(run / 'run.json')['status'], 'failed')
        self.assertEqual((run / 'events/2.command').read_text(), 'rt-record edit WRONG\n')
        self.assertEqual((run / 'results/edit').read_bytes(), b'WRONG\n')

    def test_missing_completion_and_nonzero_exit_are_rejected(self):
        run = self.fixture.run
        with self.assertRaisesRegex(AssertionError, 'No completion event'):
            verify_behavior(run, STEPS[1], before=1, timeout=.05)
        self.fixture.action('type', 'exit 7')
        self.fixture.action('key', 'Enter')
        self.fixture.wait(lambda: self.fixture.status is not None)
        with self.assertRaisesRegex(AssertionError, 'Bad exit/restoration'):
            verify_behavior(run, STEPS[-1], before=1)
        self.assertEqual(read_json(run / 'exit.json')['status'], 7)


if __name__ == '__main__':
    unittest.main()
