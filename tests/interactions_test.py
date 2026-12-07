"""M7.3 migrations: observable readiness, real TTYs and command-completion events."""
import os
import shlex
import signal
import sys
import unittest

from support.session import Session


READ_INIT = '''
function read_one {
    local answer
    read -k 1 'answer?READ_READY:'
    local code=$?
    print
    print -r -- "ANSWER:$answer"
    return $code
}
function timed_read {
    local answer
    read -t 0.05 answer
    local code=$?
    print -r -- "TIMEOUT:$code"
    return $code
}
'''


class Interactions(unittest.TestCase):
    def session(self, **options):
        return Session(self.id(), **options)

    def wait_bytes(self, shell, offset, marker):
        shell.wait(lambda: marker in shell.raw[offset:],
                   f'new terminal bytes {marker!r} after offset {offset}')

    def test_foreground_stop_resume_interrupt_and_terminal_restoration(self):
        with self.session() as shell:
            # The child reports readiness only after checking its TTY ownership
            # and modes. SIGCONT is a separate handshake, not a guessed fg delay.
            helper = shell.cwd / 'foreground.py'
            helper.write_text('''import os, signal, termios
signal.signal(signal.SIGINT, signal.SIG_DFL)
signal.signal(signal.SIGCONT, lambda *_: os.write(1, b"RESUMED\\n"))
assert all(os.isatty(fd) for fd in (0, 1, 2))
assert os.tcgetpgrp(0) == os.getpgrp()
modes = termios.tcgetattr(0)
assert modes[3] & termios.ICANON
assert modes[3] & termios.ECHO
os.write(1, b"FOREGROUND_READY\\n")
while True: signal.pause()
''')
            shell.type(shlex.quote(sys.executable) + ' foreground.py')
            pending = shell.start_command()
            self.wait_bytes(shell, pending.terminal_offset, b'FOREGROUND_READY\r\n')
            self.assertNotEqual(os.tcgetpgrp(shell.fd), shell.pid)
            shell.send(b'\x1a')  # Ctrl-Z must reach the foreground job, not undo.
            stopped = shell.finish_command(pending)
            shell.check_result(stopped, status=128 + signal.SIGTSTP)
            self.assertIn(b'suspended', stopped.terminal)
            self.assertEqual(os.tcgetpgrp(shell.fd), shell.pid)

            shell.type('fg')
            pending = shell.start_command()
            self.wait_bytes(shell, pending.terminal_offset, b'RESUMED\r\n')
            self.assertNotEqual(os.tcgetpgrp(shell.fd), shell.pid)
            shell.press('Ctrl-C')
            interrupted = shell.finish_command(pending)
            shell.check_result(interrupted, status=130)
            self.assertEqual(os.tcgetpgrp(shell.fd), shell.pid)
            shell.check_result(shell.capture('print STATUS:$?'), stdout=b'STATUS:130\n', stderr=b'')
            shell.check_result(shell.capture('jobs'), stdout=b'', stderr=b'')
            shell.exit()

    def test_key_read_timed_read_and_enter_typeahead(self):
        with self.session(init=READ_INIT) as shell:
            shell.type('read_one')
            pending = shell.start_command()
            # Zsh emits the read prompt after installing its key-read mode.
            self.wait_bytes(shell, pending.terminal_offset, b'READ_READY:')
            shell.send(b'y')
            result = shell.finish_command(pending)
            shell.check_result(result)
            self.assertIn(b'ANSWER:y\r\n', result.terminal)

            shell.type('timed_read')
            result = shell.submit()
            shell.check_result(result, status=1)
            self.assertIn(b'TIMEOUT:1\r\n', result.terminal)

            # A single PTY write puts Q immediately after Enter. No readiness
            # wait may consume it or turn it into the next editor draft.
            shell.type('read_one')
            pending = shell.start_command(typeahead=b'Q')
            result = shell.finish_command(pending)
            shell.check_result(result)
            self.assertIn(b'ANSWER:Q\r\n', result.terminal)
            shell.exit()

    def test_reentrant_trap_key_read_and_timeout_preserve_draft(self):
        init = '''
function TRAPUSR1 {
    local answer
    read -k 1 'answer?TRAP_READY:'
    local code=$?
    print
    print -r -- "TRAP_KEY:$answer:$code"
}
'''
        with self.session(init=init) as shell:
            draft = 'print AFTER_TRAP_READ'
            shell.type(draft)
            shell.expect_input(draft)
            sequence = shell.events[-1][0]
            offset = len(shell.raw)
            os.kill(shell.pid, signal.SIGUSR1)
            self.wait_bytes(shell, offset, b'TRAP_READY:')
            shell.send(b'y')
            self.wait_bytes(shell, offset, b'TRAP_KEY:y:0\r\n')
            shell.expect_input(draft)
            self.assertEqual(shell.events[-1][0], sequence)
            result = shell.submit()
            shell.check_result(result)
            self.assertIn(b'AFTER_TRAP_READ\r\n', result.terminal)
            shell.expect_output('AFTER_TRAP_READ')

            shell.check_result(shell.capture('''
function TRAPUSR1 {
    local answer
    read -t 0.05 -k 1 'answer?TRAP_TIMEOUT_READY:'
    local code=$?
    print
    print -r -- "TRAP_TIMEOUT:$code"
}
'''), stdout=b'', stderr=b'')
            shell.type(draft)
            shell.expect_input(draft)
            shell.press('Left')
            shell.expect_input(draft, cursor_column=len(draft) + 1)
            sequence = shell.events[-1][0]
            offset = len(shell.raw)
            os.kill(shell.pid, signal.SIGUSR1)
            self.wait_bytes(shell, offset, b'TRAP_TIMEOUT_READY:')
            self.wait_bytes(shell, offset, b'TRAP_TIMEOUT:1\r\n')
            shell.expect_input(draft, cursor_column=len(draft) + 1)
            self.assertEqual(shell.events[-1][0], sequence)
            shell.type('X')
            shell.expect_input('print AFTER_TRAP_REAXD', cursor_column=len(draft) + 2)
            result = shell.submit()
            shell.check_result(result)
            self.assertIn(b'AFTER_TRAP_REAXD\r\n', result.terminal)
            shell.expect_output('AFTER_TRAP_REAXD')
            shell.exit()


if __name__ == '__main__':
    unittest.main()
