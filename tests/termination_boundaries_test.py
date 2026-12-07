"""M7.4: partial-paste controls/SIGINT and actual terminal-master hangup."""
import array
import fcntl
import json
import os
import shlex
import signal
import sys
import termios
import unittest

from input_boundaries_test import BEGIN, END
from multiline_test import expect_rows
from support.session import Session


INIT = r'''
function record { printf '%s\0' "$@" > ../stdout 2> ../stderr }
print -r -- "$TTY" > tty-path
function TRAPUSR1 { print -r -- PARTIAL_PASTE_READY }
'''


class TerminationBoundaries(unittest.TestCase):
    def session(self, suffix=''):
        return Session(self.id() + suffix, init=INIT)

    def untouched(self, shell, sequence=1):
        self.assertEqual(len(shell.events), sequence, 'partial input executed a command')
        for path in (shell.root / 'stdout', shell.root / 'stderr',
                     shell.cwd / 'PASTE_EXECUTED', shell.cwd / 'ORIGINAL_EXECUTED'):
            self.assertFalse(path.exists(), f'partial input created {path.name}')

    def partial_ready(self, shell):
        slave = os.open((shell.cwd / 'tty-path').read_text().strip(),
                        os.O_RDONLY | os.O_NOCTTY | os.O_NONBLOCK)

        def drained():
            size = array.array('i', [0])
            fcntl.ioctl(slave, termios.FIONREAD, size, True)
            return size[0] == 0

        try:
            shell.wait(drained, 'partial paste bytes consumed')
            offset = len(shell.raw)
            shell._record(signal='SIGUSR1', pid=shell.pid)
            os.kill(shell.pid, signal.SIGUSR1)
            shell.wait(lambda: b'PARTIAL_PASTE_READY\r\n' in shell.raw[offset:],
                       'host loop after partial paste, before remaining bytes')
            # The trap prints while Zsh temporarily owns cooked terminal modes.
            # Its text alone does not prove a literal Ctrl-C can safely arrive.
            shell.wait(lambda: not termios.tcgetattr(slave)[3]
                       & (termios.ICANON | termios.ECHO | termios.ISIG),
                       'raw editor modes restored after readiness trap')
        finally:
            os.close(slave)

    def execute_record(self, shell, value, sequence=1):
        self.untouched(shell, sequence)
        result = shell.submit()
        result.stdout = (shell.root / 'stdout').read_bytes()
        result.stderr = (shell.root / 'stderr').read_bytes()
        shell.check_result(result, stdout=value.encode() + b'\0', stderr=b'')
        stock = shell.stock("printf '%s\\0' " + shlex.quote(value))
        self.assertEqual((result.stdout, result.stderr, result.status),
                         (stock.stdout, stock.stderr, stock.returncode))
        shell.exit()

    def healthy_restart(self):
        with self.session('-recovery') as shell:
            shell.type("record 'RECOVERED界e\u0301'")
            shell.expect_input("record 'RECOVERED界é'")
            self.execute_record(shell, 'RECOVERED界e\u0301')

    def naturally_exited(self, shell):
        shell.wait(lambda: shell.returncode is not None, 'shell exit after PTY close',
                   allow_exit=True)
        # Initial supported arm64 macOS target: failed terminal input returns 1.
        self.assertEqual(shell.returncode, 1)
        shell.wait(lambda: not shell.processes.refresh(), 'all owned processes exited after hangup',
                   allow_exit=True)
        self.assertEqual(shell.processes.signals, [], 'harness cleanup supplied the exit')

    def test_control_keys_inside_partial_paste_are_literal_and_atomic(self):
        controls = (('Ctrl-C', b'\x03', '\\x03'), ('Ctrl-G', b'\x07', '\\x07'),
                    ('Escape', b'\x1b', '\\x1b'))
        for name, control, visible in controls:
            with self.subTest(control=name), self.session('-' + name) as shell:
                shell._record(boundary_case=dict(kind='literal-paste-control',
                                                 control=control.hex()))
                shell.send(BEGIN + "record 'head界".encode())
                self.partial_ready(shell)
                shell.expect_input('')
                self.untouched(shell)
                shell.send(control)
                self.partial_ready(shell)
                shell.expect_input('')
                self.untouched(shell)
                shell.send("e\u0301🙂tail'\n".encode() + END)
                rows = ["❯ record 'head界" + visible + "é🙂tail'", '... ']
                expect_rows(shell, rows, 1, 4)
                self.untouched(shell)
                shell.press('Undo')
                shell.expect_input('')
                shell.send(b'\x1b/')
                expect_rows(shell, rows, 1, 4)
                self.execute_record(shell, 'head界' + control.decode() + 'e\u0301🙂tail')

    def test_sigint_discards_received_partial_paste_and_recovers(self):
        with self.session() as shell:
            shell._record(boundary_case=dict(kind='partial-paste-sigint',
                                             producer_stops_at_cancellation=True))
            shell.type('touch ORIGINAL_EXECUTED')
            shell.press('Home')
            shell.expect_input('touch ORIGINAL_EXECUTED', cursor_column=2)
            shell.send(BEGIN + b'touch PASTE_EXECUTED\n')
            self.partial_ready(shell)
            shell.expect_input('touch ORIGINAL_EXECUTED', cursor_column=2)
            self.untouched(shell)
            shell._record(signal='SIGINT', pid=shell.pid)
            os.kill(shell.pid, signal.SIGINT)
            shell.wait(lambda: len(shell.events) == 2, 'SIGINT cancellation completion')
            shell.expect_input('')
            self.assertEqual(shell.events[-1], (2, 130))
            self.untouched(shell, 2)
            shell.press('Undo')
            shell.expect_input('')  # No received paste or old draft can be resurrected.
            shell.paste("record 'RECOVERED界e\u0301'\n")
            expect_rows(shell, ["❯ record 'RECOVERED界é'", '... '], 1, 4)
            self.execute_record(shell, 'RECOVERED界e\u0301', sequence=2)
            self.assertFalse((shell.cwd / 'PASTE_EXECUTED').exists())
            self.assertFalse((shell.cwd / 'ORIGINAL_EXECUTED').exists())

    def test_terminal_hangup_during_editing_or_partial_paste_does_not_submit(self):
        for phase in ('editing', 'partial-paste'):
            with self.subTest(phase=phase), self.session('-' + phase) as shell:
                shell._record(boundary_case=dict(kind='terminal-hangup', phase=phase))
                shell.type('touch ORIGINAL_EXECUTED')
                shell.expect_input('touch ORIGINAL_EXECUTED')
                if phase == 'partial-paste':
                    shell.send(BEGIN + b'\ntouch PASTE_EXECUTED\n')
                    self.partial_ready(shell)
                    shell.expect_input('touch ORIGINAL_EXECUTED')
                self.untouched(shell)
                shell.hangup()
                self.naturally_exited(shell)
                self.untouched(shell)
            self.healthy_restart()

    def test_terminal_hangup_reaches_foreground_job_without_cleanup_signals(self):
        with self.session() as shell:
            shell._record(boundary_case=dict(kind='terminal-hangup', phase='foreground'))
            helper = shell.cwd / 'foreground.py'
            helper.write_text('''import json, os, pathlib, signal
def publish(name, values):
    pending = pathlib.Path(name + '.tmp')
    pending.write_text(json.dumps(values))
    pending.replace(name)
def hup(number, frame):
    publish('hup.json', dict(pid=os.getpid(), signal=number))
    os._exit(128 + number)
signal.signal(signal.SIGHUP, hup)
assert all(os.isatty(fd) for fd in (0, 1, 2))
assert os.tcgetpgrp(0) == os.getpgrp()
publish('ready.json', dict(pid=os.getpid(), group=os.getpgrp()))
while True: signal.pause()
''')
            shell.type(shlex.quote(sys.executable) + ' foreground.py')
            shell.start_command()
            shell.wait(lambda: (shell.cwd / 'ready.json').exists(), 'foreground helper owns terminal')
            ready = json.loads((shell.cwd / 'ready.json').read_text())
            shell._record(foreground_ready=ready)
            self.assertEqual(os.tcgetpgrp(shell.fd), ready['group'])
            self.assertNotEqual(ready['group'], shell.pid)
            shell.processes.refresh()
            self.assertTrue(any(row['pid'] == ready['pid'] for row in shell.processes.live()))
            shell.hangup()
            self.naturally_exited(shell)
            shell.wait(lambda: (shell.cwd / 'hup.json').exists(), 'foreground SIGHUP receipt',
                       allow_exit=True)
            received = json.loads((shell.cwd / 'hup.json').read_text())
            shell._record(foreground_hangup=received)
            self.assertEqual(received, dict(pid=ready['pid'], signal=signal.SIGHUP))
            self.assertEqual(len(shell.events), 1, 'hangup returned to an interactive prompt')
            self.assertEqual(shell.processes.signals, [])
        self.healthy_restart()


if __name__ == '__main__':
    unittest.main()
