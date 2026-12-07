"""F8a logical-line motion: screen cells plus exact bytes executed by Zsh."""
import unicodedata
import unittest

from support.session import Session

SAVE = 'function save { print -rn -- "$1" > observed; }\n'
UP, DOWN = b'\x1b[A', b'\x1b[B'


def shown(data):
    if isinstance(data, str):
        data = data.encode()
    # Fixtures use only these escaped input bytes; do not ask the editor to
    # calculate expected screen cells or cursor positions for the harness.
    return unicodedata.normalize('NFC', data.replace(b'\t', b'\\x09')
                                 .replace(b'\xff', b'\\xff').decode())


def expect_rows(shell, rows, cursor_row, column):
    expected = [unicodedata.normalize('NFC', row).rstrip() for row in rows]

    def matches(screen):
        display = [row.rstrip() for row in screen.display]
        return any(display[top:top + len(expected)] == expected
                   and screen.cursor.y == top + cursor_row and screen.cursor.x == column
                   for top in range(len(display) - len(expected) + 1))

    shell.expect_screen(matches, f'multiline rows {expected!r}, cursor ({cursor_row}, {column})')


class Multiline(unittest.TestCase):
    def stage(self, shell, lines):
        rows = [b"save '"] + [line.encode() if isinstance(line, str) else line for line in lines] + [b"'"]
        shell.send(b'\x1b[200~' + b'\n'.join(rows) + b'\x1b[201~')
        visible = ['❯ ' + shown(rows[0])] + ['... ' + shown(line) for line in rows[1:]]
        expect_rows(shell, visible, len(rows) - 1, 5)
        self.assertFalse((shell.cwd / 'observed').exists())
        return rows, visible

    def execute(self, shell, lines):
        self.assertFalse((shell.cwd / 'observed').exists(), 'navigation executed the staged command')
        self.assertEqual(shell.submit().status, 0)
        expected = b'\n' + b'\n'.join(line.encode() if isinstance(line, str) else line for line in lines) + b'\n'
        self.assertEqual((shell.cwd / 'observed').read_bytes(), expected)

    def test_preferred_unicode_column_survives_short_and_empty_lines_and_undo(self):
        line = 'ab界e\u0301Z'
        with Session(self.id(), init=SAVE) as shell:
            _, rows = self.stage(shell, [line, 'x', '', line])
            shell.press('Home')
            shell.send(UP)
            shell.press('End')
            expect_rows(shell, rows, 4, 10)
            for key, row, col in [(b'\x10', 3, 4), (UP, 2, 5), (UP, 1, 10),
                                  (b'\x0e', 2, 5), (DOWN, 3, 4), (DOWN, 4, 10)]:
                shell.send(key)
                expect_rows(shell, rows, row, col)
            shell.type('!')
            rows[4] += '!'
            expect_rows(shell, rows, 4, 11)
            shell.press('Undo')
            rows[4] = rows[4][:-1]
            expect_rows(shell, rows, 4, 10)
            shell.type('?')
            rows[4] += '?'
            expect_rows(shell, rows, 4, 11)
            self.execute(shell, [line, 'x', '', line + '?'])

    def test_wide_tab_and_invalid_byte_clamping_keeps_exact_argument_bytes(self):
        cases = [('wide', '界Z'.encode(), 1), ('tab', b'\tZ', 2), ('invalid', b'\xffZ', 2)]
        for name, middle, goal in cases:
            with self.subTest(name=name), Session(self.id() + '-' + name, init=SAVE) as shell:
                _, rows = self.stage(shell, [b'ABCDE', middle, b'ABCDE'])
                shell.press('Home')
                shell.send(UP)
                shell.press('Home')
                shell.send(b'\x1b[C' * goal)
                expect_rows(shell, rows, 3, 4 + goal)
                shell.send(UP)
                expect_rows(shell, rows, 2, 4)  # Never inside a glyph or an escaped byte.
                shell.send(UP)
                expect_rows(shell, rows, 1, 4 + goal)
                shell.type('!')
                first = b'ABCDE'[:goal] + b'!' + b'ABCDE'[goal:]
                rows[1] = '... ' + shown(first)
                expect_rows(shell, rows, 1, 5 + goal)
                self.execute(shell, [first, middle, b'ABCDE'])

    def test_wrapping_and_resize_do_not_change_logical_vertical_motion(self):
        long = 'abcdefghij界klmnop'
        with Session(self.id(), init=SAVE, columns=80) as shell:
            _, rows = self.stage(shell, [long, 'x', long])
            shell.press('Home')
            shell.send(UP)
            shell.press('End')
            expect_rows(shell, rows, 3, 22)
            shell.resize(20, 24)
            narrow = [rows[0], '... abcdefghij界klm', 'nop', rows[2],
                      '... abcdefghij界klm', 'nop', rows[4]]
            expect_rows(shell, narrow, 5, 3)
            shell.send(UP)
            expect_rows(shell, narrow, 3, 5)  # Skip the preceding soft-wrapped row.
            shell.resize(80, 24)
            expect_rows(shell, rows, 2, 5)
            shell.send(UP)
            expect_rows(shell, rows, 1, 22)
            shell.resize(20, 24)
            expect_rows(shell, narrow, 2, 3)
            shell.send(DOWN)
            expect_rows(shell, narrow, 3, 5)
            shell.send(DOWN)
            expect_rows(shell, narrow, 5, 3)
            shell.type('!')
            narrow[5] += '!'
            expect_rows(shell, narrow, 5, 4)
            self.execute(shell, [long, 'x', long + '!'])

    def test_horizontal_edit_undo_and_redo_reset_the_preferred_column(self):
        with Session(self.id(), init=SAVE) as shell:
            _, rows = self.stage(shell, ['abcdef', 'x', 'abcdef'])
            shell.press('Home')
            shell.send(UP)
            shell.press('End')
            shell.send(UP)
            expect_rows(shell, rows, 2, 5)
            shell.press('Left')
            shell.send(DOWN)
            expect_rows(shell, rows, 3, 4)
            shell.press('End')
            shell.send(UP)
            expect_rows(shell, rows, 2, 5)
            shell.type('Y')
            rows[2] += 'Y'
            expect_rows(shell, rows, 2, 6)
            shell.send(DOWN)
            expect_rows(shell, rows, 3, 6)
            shell.press('Undo')
            rows[2] = '... x'
            expect_rows(shell, rows, 2, 5)
            shell.send(DOWN)
            expect_rows(shell, rows, 3, 5)
            shell.send(b'\x1b/')
            rows[2] += 'Y'
            expect_rows(shell, rows, 3, 6)
            shell.send(UP)
            expect_rows(shell, rows, 2, 6)
            shell.send(DOWN)
            expect_rows(shell, rows, 3, 6)
            shell.press('Home')
            shell.send(UP)
            expect_rows(shell, rows, 2, 4)
            shell.send(DOWN)
            expect_rows(shell, rows, 3, 4)
            shell.type('?')
            self.execute(shell, ['abcdef', 'xY', '?abcdef'])

    def test_outer_boundaries_recall_history_and_restore_the_draft_at_its_end(self):
        with Session(self.id(), init=SAVE) as shell:
            shell.type('print OLDER')
            self.assertEqual(shell.submit().status, 0)
            _, rows = self.stage(shell, ['long', 'x', 'long'])
            shell.press('Home')
            shell.send(UP * 4)
            expect_rows(shell, rows, 0, 2)
            shell.send(UP)
            shell.expect_input('print OLDER')
            shell.send(DOWN)
            expect_rows(shell, rows, 4, 5)
            shell.send(UP)
            expect_rows(shell, rows, 3, 5)  # Restored draft starts a new column preference.
            shell.press('End')
            shell.send(UP * 2)
            expect_rows(shell, rows, 1, 8)
            shell.type('!')
            self.execute(shell, ['long!', 'x', 'long'])

    def test_named_actions_bindings_picker_and_boundaries_never_recall_history(self):
        config = 'suggestions=false\n[keybindings]\nalt-o="previous-line"\nalt-j="next-line"\n'
        with Session(self.id(), init=SAVE, config=config) as shell:
            result = shell.capture('rzsh-config bindings')
            self.assertIn(b'previous-line [alt-o]', result.stdout)
            self.assertIn(b'next-line [alt-j]', result.stdout)
            _, rows = self.stage(shell, ['abcdef', 'x', 'abcdef'])
            shell.press('Home')
            shell.send(b'\x1bo')
            shell.press('End')
            shell.send(b'\x1bo')
            expect_rows(shell, rows, 2, 5)
            shell.send(b'\x1bx')
            shell.type('previous-line')
            shell.expect_screen(lambda s: any('actions: previous-line' in row for row in s.display),
                                'logical-line action in picker')
            shell.press('Enter')
            expect_rows(shell, rows, 1, 10)
            shell.send(b'\x1bo' * 2)
            expect_rows(shell, rows, 0, 8)  # At first-line EOL, not history.
            shell.send(b'\x1bj' * 4)
            expect_rows(shell, rows, 4, 5)
            shell.send(b'\x1bj')
            expect_rows(shell, rows, 4, 5)
            self.execute(shell, ['abcdef', 'x', 'abcdef'])


if __name__ == '__main__':
    unittest.main()
