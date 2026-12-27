"""M7.4's first deterministic corpus: UTF-8, escape keys and paste delimiters."""
import array
import fcntl
import os
import shlex
import signal
import termios
import unicodedata
import unittest

from multiline_test import expect_rows
from support.session import Session


BEGIN, END = b'\x1b[200~', b'\x1b[201~'
INIT = r'''
function record {
    printf '%s\0' "$@" > observed 2> observed-err
}
print -r -- "$TTY" > tty-path
function TRAPUSR1 { print -r -- PASTE_BOUNDARY_READY }
'''

# Each interior byte split of these declared fields is exercised, plus unsplit.
UTF8 = ('é', '界', '🙂', 'A界e\u0301🙂Z')
DRAFT = "record 'ABCD'"
# name, terminal bytes, initial byte cursor, resulting draft/cursor, insertion, argv
KEYS = (
    ('csi-left', b'\x1b[D', 12, DRAFT, 11, 'X', ('ABCXD',)),
    ('ss3-left', b'\x1bOD', 12, DRAFT, 11, 'X', ('ABCXD',)),
    ('csi-right', b'\x1b[C', 9, DRAFT, 10, 'X', ('ABXCD',)),
    ('delete', b'\x1b[3~', 11, "record 'ABC'", 11, 'X', ('ABCX',)),
    ('home', b'\x1b[H', 12, DRAFT, 0, ' ', ('ABCD',)),
    ('numeric-home', b'\x1b[1~', 12, DRAFT, 0, ' ', ('ABCD',)),
    ('end', b'\x1b[F', 9, DRAFT, len(DRAFT), ' X', ('ABCD', 'X')),
    ('numeric-end', b'\x1b[4~', 9, DRAFT, len(DRAFT), ' X', ('ABCD', 'X')),
)


def visible_prefix(data):
    # Independent expected projection: valid UTF-8, escaped undecodable bytes,
    # and pyte's NFC screen normalization. Do not call the product renderer.
    text = data.decode('utf-8', errors='surrogateescape')
    return unicodedata.normalize('NFC', ''.join(
        f'\\x{ord(char) - 0xdc00:02x}' if 0xdc80 <= ord(char) <= 0xdcff else char
        for char in text))


class InputBoundaries(unittest.TestCase):
    def session(self, case):
        return Session(self.id() + '-' + case, init=INIT)

    def queued(self, shell, parts):
        """Queue all chunks before decoding; never claim a write is a read boundary."""
        path = (shell.cwd / 'tty-path').read_text().strip()
        slave = os.open(path, os.O_RDONLY | os.O_NOCTTY | os.O_NONBLOCK)

        def pending():
            size = array.array('i', [0])
            fcntl.ioctl(slave, termios.FIONREAD, size, True)
            return size[0]

        try:
            shell._record(signal='SIGSTOP', pid=shell.pid)
            os.kill(shell.pid, signal.SIGSTOP)
            try:
                shell.wait(lambda: any(row['pid'] == shell.pid and row['state'].startswith('T')
                                       for row in shell.processes.refresh()),
                           'owned shell stopped before queuing chunks')
                self.assertEqual(pending(), 0)
                for part in parts:
                    shell.send(part)
                queued = pending()
                shell._record(input_queue_bytes=queued, expected_queue_bytes=sum(map(len, parts)))
                self.assertEqual(queued, sum(map(len, parts)))
            finally:
                if shell.returncode is None:
                    shell._record(signal='SIGCONT', pid=shell.pid)
                    os.kill(shell.pid, signal.SIGCONT)
            shell.wait(lambda: pending() == 0, 'owned terminal input queue drained')
        finally:
            os.close(slave)

    def execute(self, shell, args, signature):
        self.assertFalse((shell.cwd / 'observed').exists(), 'input executed before submission')
        self.assertFalse((shell.cwd / 'observed-err').exists())
        self.assertEqual(len(shell.events), 1, 'delivery submitted a command')
        result = shell.submit()
        actual = ((shell.cwd / 'observed').read_bytes(),
                  (shell.cwd / 'observed-err').read_bytes(), result.status, signature)
        stock = shell.stock("printf '%s\\0' " + ' '.join(map(shlex.quote, args)))
        self.assertEqual((actual[0], actual[1], actual[2]),
                         (stock.stdout, stock.stderr, stock.returncode))
        self.assertEqual(actual[:3], (b''.join(arg.encode() + b'\0' for arg in args), b'', 0))
        shell.expect_input('')
        shell.exit()
        return actual

    def test_utf8_each_split_has_an_observed_prefix_and_matches_unsplit(self):
        for value in UTF8:
            data = value.encode()
            baseline = None
            for split in (None, *range(1, len(data))):
                case = f'{data.hex()}-split-{split}'
                with self.subTest(value=value, split=split), self.session(case) as shell:
                    shell._record(boundary_case=dict(kind='utf8-observed-prefix',
                                                     bytes=data.hex(), split=split))
                    shell.type("record '")
                    shell.expect_input("record '")
                    if split is None:
                        shell.send(data)
                    else:
                        shell.send(data[:split])
                        shell.expect_input("record '" + visible_prefix(data[:split]))
                        self.assertFalse((shell.cwd / 'observed').exists())
                        self.assertEqual(len(shell.events), 1)
                        shell.send(data[split:])
                    shell.type("'")
                    command = "record '" + unicodedata.normalize('NFC', value) + "'"
                    shell.expect_input(command)
                    signature = (shell.screen.display[shell.screen.cursor.y].rstrip(),
                                 shell.screen.cursor.x)
                    actual = self.execute(shell, (value,), signature)
                    if split is None:
                        baseline = actual
                    else:
                        self.assertEqual(actual, baseline)

    def test_escape_keys_each_queued_split_matches_unsplit(self):
        for name, key, start, draft, cursor, insertion, args in KEYS:
            baseline = None
            for split in (None, *range(1, len(key))):
                with self.subTest(key=name, split=split), self.session(f'{name}-{split}') as shell:
                    shell._record(boundary_case=dict(kind='escape-queued', key=name,
                                                     bytes=key.hex(), split=split))
                    shell.type(DRAFT)
                    shell.press('Home')
                    shell.send(b'\x1b[C' * start)
                    shell.expect_input(DRAFT, cursor_column=start + 2)
                    parts = [key] if split is None else [key[:split], key[split:]]
                    self.queued(shell, parts)
                    shell.expect_input(draft, cursor_column=cursor + 2)
                    shell.type(insertion)
                    command = draft[:cursor] + insertion + draft[cursor:]
                    shell.expect_input(command, cursor_column=cursor + len(insertion) + 2)
                    signature = (shell.screen.display[shell.screen.cursor.y].rstrip(),
                                 shell.screen.cursor.x)
                    actual = self.execute(shell, args, signature)
                    if split is None:
                        baseline = actual
                    else:
                        self.assertEqual(actual, baseline)

    def test_expired_escape_prefix_dismisses_picker_and_tail_is_literal(self):
        for name, key in [('csi-left', b'\x1b[D'), ('ss3-left', b'\x1bOD'),
                          ('delete', b'\x1b[3~'), ('paste-start', BEGIN)]:
            for split in range(1, len(key)):
                with self.subTest(key=name, split=split), self.session(f'{name}-{split}') as shell:
                    shell._record(boundary_case=dict(kind='escape-expired', key=name,
                                                     bytes=key.hex(), split=split,
                                                     escape_continuation_ms=30))
                    shell.type(DRAFT)
                    shell.press('Left')
                    shell.expect_input(DRAFT, cursor_column=14)
                    shell.send(b'\x1bx')
                    shell.expect_screen(lambda screen: any('actions:' in row for row in screen.display),
                                        'action picker open before incomplete escape')
                    shell.send(key[:split])
                    # This visible transition establishes that the decoder has
                    # resolved the incomplete prefix as Escape after its timeout.
                    shell.expect_screen(lambda screen: all('actions:' not in row for row in screen.display),
                                        'incomplete escape expired and dismissed picker')
                    shell.expect_input(DRAFT, cursor_column=14)
                    tail = key[split:].decode('ascii')
                    shell.type(tail)
                    command = DRAFT[:-1] + tail + "'"
                    shell.expect_input(command, cursor_column=14 + len(tail))
                    self.execute(shell, ('ABCD' + tail,), (command, 14 + len(tail)))

    def test_paste_leaves_queued_input_for_the_foreground_command(self):
        partial_marker = b'\x1b[20\x1b[201?'
        command = b"read -r reply; record '" + partial_marker + b"' \"$reply\""
        with self.session('paste-and-foreground-input') as shell:
            shell.send(BEGIN + command + END + b'\rforeground input\n')
            shell.wait(lambda: len(shell.events) == 2, 'foreground read completed',
                       require_control=True)
            self.assertEqual(shell.events[-1], (2, 0))
            self.assertEqual((shell.cwd / 'observed').read_bytes(),
                             partial_marker + b'\0foreground input\0')
            self.assertEqual((shell.cwd / 'observed-err').read_bytes(), b'')
            shell.expect_input('')
            shell.exit()

    def test_paste_delimiter_splits_preserve_normalization_and_atomic_undo(self):
        payload = "record 'a\r\n界e\u0301🙂\rz'".encode()
        value = 'a\n界e\u0301🙂\nz'
        rows = ["❯ record 'a", '... 界é🙂', "... z'"]
        baseline = None
        cases = [('unsplit', None)]
        cases += [('start', split) for split in range(1, len(BEGIN))]
        cases += [('end', split) for split in range(1, len(END))]
        for delimiter, split in cases:
            with self.subTest(delimiter=delimiter, split=split), self.session(f'{delimiter}-{split}') as shell:
                shell._record(boundary_case=dict(kind='paste-delimiter', delimiter=delimiter,
                                                 split=split, payload=payload.hex()))
                if delimiter == 'end':
                    # The prefix is read from the real input queue before the
                    # suffix is available. A later trap proves the host loop is
                    # alive with this still-incomplete paste.
                    self.queued(shell, [BEGIN, payload, END[:split]])
                    offset = len(shell.raw)
                    shell._record(signal='SIGUSR1', pid=shell.pid)
                    os.kill(shell.pid, signal.SIGUSR1)
                    shell.wait(lambda: b'PASTE_BOUNDARY_READY\r\n' in shell.raw[offset:],
                               'host trap after partial paste-end delimiter')
                    shell.expect_input('')
                    self.assertFalse((shell.cwd / 'observed').exists())
                    self.assertEqual(len(shell.events), 1)
                    shell.send(END[split:])
                else:
                    parts = ([BEGIN, payload, END] if split is None else
                             [BEGIN[:split], BEGIN[split:], payload, END])
                    self.queued(shell, parts)
                expect_rows(shell, rows, 2, 6)
                self.assertFalse((shell.cwd / 'observed').exists())
                self.assertEqual(len(shell.events), 1)
                shell.press('Undo')
                shell.expect_input('')
                shell.send(b'\x1b/')
                expect_rows(shell, rows, 2, 6)
                actual = self.execute(shell, (value,), (tuple(rows), 2, 6))
                if delimiter == 'unsplit':
                    baseline = actual
                else:
                    self.assertEqual(actual, baseline)


if __name__ == '__main__':
    unittest.main()
