"""M7.4: exact raw-paste byte limits, atomic edits and discard recovery."""
import array
import fcntl
import hashlib
import os
import shlex
import signal
import subprocess
import termios
import unittest

from input_boundaries_test import BEGIN, END, INIT
from multiline_test import expect_rows
from support.session import ROOT, Session


LIMIT = 1024 * 1024
PATTERN = b'0123456789abcdef'
SIZE_INIT = INIT + r'''
# Use the harness's retained stream paths for large-byte failure diagnostics.
function record {
    printf '%s\0' "$@" > ../stdout 2> ../stderr
}
'''


def fill(size):
    return (PATTERN * ((size + len(PATTERN) - 1) // len(PATTERN)))[:size]


class PasteBoundaries(unittest.TestCase):
    def session(self):
        # These are correctness deadlines for a declared 1 MiB fixture, not
        # interactive latency targets. Do not stop a shell with a large paste.
        return Session(self.id(), init=SIZE_INIT, timeout=15)

    def untouched(self, shell):
        self.assertEqual(len(shell.events), 1, 'paste delivery submitted a command')
        for path in (shell.root / 'stdout', shell.root / 'stderr', shell.cwd / 'PASTE_EXECUTED'):
            self.assertFalse(path.exists(), f'paste delivery created {path.name}')

    def stream(self, shell, payload):
        # Fixed representative splits, including the final payload byte. Bound
        # writes to 64 KiB so the live decoder can drain the terminal queue.
        cuts = sorted({1, 4095, len(payload) // 2, len(payload) - 1, len(payload),
                       *range(65536, len(payload), 65536)})
        shell._record(boundary_case=dict(kind='paste-size', payload_bytes=len(payload),
                                         sha256=hashlib.sha256(payload).hexdigest(),
                                         chunk_ends=cuts, paste_limit=LIMIT))
        shell.send(BEGIN)
        start = 0
        for end in cuts:
            shell.send(payload[start:end])
            start = end
        slave = os.open((shell.cwd / 'tty-path').read_text().strip(),
                        os.O_RDONLY | os.O_NOCTTY | os.O_NONBLOCK)

        def drained():
            size = array.array('i', [0])
            fcntl.ioctl(slave, termios.FIONREAD, size, True)
            return size[0] == 0

        try:
            shell.wait(drained, 'large paste payload consumed before end delimiter')
        finally:
            os.close(slave)
        # A new trap acknowledgement proves a live host-loop turn after all
        # payload bytes were read, while the paste's end marker is withheld.
        offset = len(shell.raw)
        shell._record(signal='SIGUSR1', pid=shell.pid)
        os.kill(shell.pid, signal.SIGUSR1)
        shell.wait(lambda: b'PASTE_BOUNDARY_READY\r\n' in shell.raw[offset:],
                   'host trap after complete payload, before paste end')
        self.untouched(shell)

    def accepted(self, size):
        prefix = "record 'HEAD界é🙂\n".encode()
        suffix = b"\nPASTE_BOUNDARY_TAIL'\n"
        payload = prefix + fill(size - len(prefix) - len(suffix)) + suffix
        self.assertEqual(len(payload), size)
        body = payload[len(b"record '"):-len(b"'\n")]
        seed = '# KEPT_DRAFT'
        rows = ["... PASTE_BOUNDARY_TAIL'", '... ' + seed]
        with self.session() as shell:
            shell.type(seed)
            shell.press('Home')
            shell.expect_input(seed, cursor_column=2)
            self.stream(shell, payload)
            shell.expect_input(seed, cursor_column=2)
            shell.send(END)
            expect_rows(shell, rows, 1, 4)
            self.untouched(shell)
            shell.press('Undo')
            shell.expect_input(seed, cursor_column=2)
            self.untouched(shell)
            shell.send(b'\x1b/')
            expect_rows(shell, rows, 1, 4)
            self.untouched(shell)
            result = shell.submit()
            shell.check_result(result)
            actual = (shell.root / 'stdout').read_bytes()
            shell._record(stdout_bytes=len(actual), stdout_sha256=hashlib.sha256(actual).hexdigest(),
                          expected_sha256=hashlib.sha256(body + b'\0').hexdigest())
            self.assertEqual(actual, body + b'\0')
            self.assertEqual((shell.root / 'stderr').read_bytes(), b'')
            self.assertFalse((shell.cwd / 'PASTE_EXECUTED').exists())
            # A megabyte script cannot be an execve argv element on macOS.
            # Feed the independent stock-Zsh oracle over stdin instead.
            script = "printf '%s\\0' " + shlex.quote(body.decode())
            stock = subprocess.run([str(ROOT / 'target/bin/rzsh'), '--stock', '-s'],
                                   input=script.encode(), env=shell.env, cwd=shell.cwd,
                                   capture_output=True, timeout=15)
            self.assertEqual((actual, b'', result.status),
                             (stock.stdout, stock.stderr, stock.returncode))
            shell.exit()

    def test_one_byte_below_limit_is_exact_and_one_undoable_edit(self):
        self.accepted(LIMIT - 1)

    def test_exact_limit_is_exact_and_one_undoable_edit(self):
        self.accepted(LIMIT)

    def test_one_byte_above_limit_discards_preserves_undo_and_recovers(self):
        # If any discarded tail leaks into normal input, its newline-terminated
        # commands leave both a sentinel file and an observable command result.
        poison = b"\nprint -r -- LEAKED > PASTE_EXECUTED\nrecord 'LEAKED'\n"
        payload = b'#' + fill(LIMIT - len(poison)) + poison
        self.assertEqual(len(payload), LIMIT + 1)
        seed = "record 'KEPT'"
        with self.session() as shell:
            shell.paste(seed)  # One original undo checkpoint, distinguishable from a discarded edit.
            shell.expect_input(seed)
            shell.press('Left')
            shell.expect_input(seed, cursor_column=len(seed) + 1)
            self.stream(shell, payload)
            shell.expect_input(seed, cursor_column=len(seed) + 1)
            shell.send(END)
            shell.expect_screen(lambda screen: any('Paste discarded.' in row
                                                   for row in screen.display),
                                'one-byte-oversized paste discarded')
            shell.expect_input(seed, cursor_column=len(seed) + 1)
            self.untouched(shell)
            # Discard must add no phantom undo checkpoint.
            shell.press('Undo')
            shell.expect_input('')
            shell.send(b'\x1b/')
            shell.expect_input(seed, cursor_column=len(seed) + 1)
            self.untouched(shell)
            # A fresh, valid paste must work at the preserved mid-draft cursor.
            shell.paste(' RECOVERED')
            recovered = "record 'KEPT RECOVERED'"
            shell.expect_input(recovered, cursor_column=len(recovered) + 1)
            self.untouched(shell)
            shell.press('Undo')
            shell.expect_input(seed, cursor_column=len(seed) + 1)
            shell.send(b'\x1b/')
            shell.expect_input(recovered, cursor_column=len(recovered) + 1)
            self.untouched(shell)
            result = shell.submit()
            shell.check_result(result)
            self.assertEqual((shell.root / 'stdout').read_bytes(), b'KEPT RECOVERED\0')
            self.assertEqual((shell.root / 'stderr').read_bytes(), b'')
            self.assertFalse((shell.cwd / 'PASTE_EXECUTED').exists())
            shell.exit()


if __name__ == '__main__':
    unittest.main()
