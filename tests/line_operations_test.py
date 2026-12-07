"""F8b: atomic logical-line edits, exact multiline execution and safe overlays."""
import unittest

from wcwidth import wcswidth

from multiline_test import expect_rows, shown
from support.session import Session


ACTIONS = {
    'duplicate-line': b'\x1bd',
    'move-line-up': b'\x1bk',
    'move-line-down': b'\x1bj',
    'insert-line-above': b'\x1bo',
    'insert-line-below': b'\x1bu',
}
CONFIG = 'suggestions=false\n[keybindings]\n' + ''.join(
    f'alt-{chr(key[-1])}="{name}"\n' for name, key in ACTIONS.items())
SAVE = '''function save { printf '%s\\0' "$@" >> ../stdout 2>> ../stderr }
'''
UP, RIGHT = b'\x1b[A', b'\x1b[C'


def display(value):
    # pyte 0.8.2 drops the joined suffix on screen. Keep the same two-cell
    # projection here only; raw PTY output and executed bytes assert the full
    # grapheme, and the Rust oracle checks every valid cursor boundary.
    return shown(value).replace('👩\u200d💻', '👩')


def right_moves(value):
    # Independent grouping for the fixtures' combining accent and ZWJ sequence.
    import unicodedata
    count, joined = 0, False
    for char in value.decode('utf-8', 'surrogateescape'):
        if char == '\u200d':
            joined = True
        elif joined:
            joined = False
        elif not unicodedata.combining(char):
            count += 1
    return count


def at_cursor(source, cursor):
    lines = source.split(b'\n')
    row = source[:cursor].count(b'\n')
    start = source.rfind(b'\n', 0, cursor) + 1
    return lines, row, wcswidth(('❯ ' if row == 0 else '... ') + display(source[start:cursor]))


class LineOperations(unittest.TestCase):
    def session(self, suffix='', config=CONFIG):
        return Session(self.id() + suffix, init=SAVE, config=config, columns=100)

    def expect_source(self, shell, source, cursor):
        lines, row, column = at_cursor(source, cursor)
        rows = [('❯ ' if index == 0 else '... ') + display(line)
                for index, line in enumerate(lines)]
        expect_rows(shell, rows, row, column)

    def stage(self, shell, source, cursor):
        shell.send(b'\x1b[200~' + source + b'\x1b[201~')
        self.expect_source(shell, source, len(source))
        if '👩‍💻'.encode() in source:
            self.assertIn('👩‍💻'.encode(), shell.raw, 'renderer dropped joined-emoji bytes')
        lines, row, _ = at_cursor(source, cursor)
        shell.press('Home')
        shell.send(UP * (len(lines) - 1 - row))
        shell.press('Home')
        start = source.rfind(b'\n', 0, cursor) + 1
        shell.send(RIGHT * right_moves(source[start:cursor]))
        self.expect_source(shell, source, cursor)
        self.no_execution(shell)

    def no_execution(self, shell):
        self.assertFalse((shell.root / 'stdout').exists(), 'line action executed save')
        self.assertFalse((shell.root / 'stderr').exists())
        self.assertEqual(len(shell.events), 1, 'line action submitted input')

    def cancel(self, shell):
        sequence = shell.events[-1][0]
        shell.press('Ctrl-C')
        # An empty first logical row can match an old frame. Completion events
        # prove cancellation reached Zsh before recovery guesses the next ID.
        shell.wait(lambda: shell.events[-1][0] > sequence,
                   'numbered cancellation completion', require_control=True)
        shell.expect_input('')

    def undo_redo(self, shell, original, original_cursor, edited, edited_cursor):
        shell.press('Undo')
        self.expect_source(shell, original, original_cursor)
        shell.press('Undo')
        shell.expect_input('')  # The original paste is still one undo step.
        shell.send(b'\x1b/')
        self.expect_source(shell, original, original_cursor)
        shell.send(b'\x1b/')
        self.expect_source(shell, edited, edited_cursor)
        self.no_execution(shell)

    def execute(self, shell, source, expected_stdout):
        self.no_execution(shell)
        result = shell.submit()
        result.stdout = (shell.root / 'stdout').read_bytes()
        result.stderr = (shell.root / 'stderr').read_bytes()
        shell.check_result(result, stdout=expected_stdout, stderr=b'')
        stock = shell.stock(b'''function save { printf '%s\\0' "$@" }\n''' + source)
        self.assertEqual((result.stdout, result.stderr, result.status),
                         (stock.stdout, stock.stderr, stock.returncode))
        shell.exit()

    def test_five_actions_edit_logical_data_lines_and_preserve_cursor_bytes(self):
        u = 'A界e\u0301👩‍💻Z'.encode()
        cases = [
            ('duplicate-line', [b'first', b'AB', b'last'], 1, 1,
             [b'first', b'AB', b'AB', b'last'], 2, 1),
            ('move-line-up', [b'first', b'AB', b'last'], 1, 1,
             [b'AB', b'first', b'last'], 0, 1),
            ('move-line-down', [b'first', b'AB', b'last'], 1, 1,
             [b'first', b'last', b'AB'], 2, 1),
            ('insert-line-above', [b'first', b'AB', b'last'], 1, 1,
             [b'first', b'', b'AB', b'last'], 1, 0),
            ('insert-line-below', [b'first', b'AB', b'last'], 1, 1,
             [b'first', b'AB', b'', b'last'], 2, 0),
            ('duplicate-line', [b'top', b'', b'bottom'], 1, 0,
             [b'top', b'', b'', b'bottom'], 2, 0),
            ('move-line-up', [b'top', b'', b'bottom'], 1, 0,
             [b'', b'top', b'bottom'], 0, 0),
            ('move-line-down', [b'top', b'', b'bottom'], 1, 0,
             [b'top', b'bottom', b''], 2, 0),
            ('duplicate-line', [b'first', u, b'last'], 1, len(u) - 1,
             [b'first', u, u, b'last'], 2, len(u) - 1),
            ('move-line-up', [b'first', u, b'last'], 1, len(u) - 1,
             [u, b'first', b'last'], 0, len(u) - 1),
            ('move-line-down', [b'first', u, b'last'], 1, len(u) - 1,
             [b'first', b'last', u], 2, len(u) - 1),
            ('insert-line-above', [b'first', u, b'last'], 1, len(u) - 1,
             [b'first', b'', u, b'last'], 1, 0),
            ('insert-line-below', [b'first', u, b'last'], 1, len(u) - 1,
             [b'first', u, b'', b'last'], 2, 0),
            ('move-line-up', [b'first', b'A\t\xffZ', b'last'], 1, 3,
             [b'A\t\xffZ', b'first', b'last'], 0, 3),
            ('duplicate-line', [b'first', b'A\t\xffZ', b'last'], 1, 3,
             [b'first', b'A\t\xffZ', b'A\t\xffZ', b'last'], 2, 3),
            ('move-line-up', [b'same', b'same'], 1, 2,
             [b'same', b'same'], 0, 2),
        ]
        for index, (action, before, row, offset, after, new_row, new_offset) in enumerate(cases):
            with self.subTest(action=action, index=index), self.session(f'-{index}') as shell:
                source = b"save '\n" + b'\n'.join(before) + b"\n'"
                cursor = len(b"save '\n") + sum(len(line) + 1 for line in before[:row]) + offset
                edited = b"save '\n" + b'\n'.join(after) + b"\n'"
                caret = len(b"save '\n") + sum(len(line) + 1 for line in after[:new_row]) + new_offset
                self.stage(shell, source, cursor)
                shell.send(ACTIONS[action])
                self.expect_source(shell, edited, caret)
                self.undo_redo(shell, source, cursor, edited, caret)
                # Actual insertion at the operation's resulting cursor is an
                # independent executed-byte oracle, not just a screen position.
                shell.type('!')
                executed = edited[:caret] + b'!' + edited[caret:]
                self.expect_source(shell, executed, caret + 1)
                body = b'\n' + b'\n'.join(after) + b'\n'
                position = caret - len(b"save '")
                expected = body[:position] + b'!' + body[position:] + b'\0'
                self.execute(shell, executed, expected)

    def test_final_unterminated_and_empty_final_lines_have_explicit_separators(self):
        cases = [
            ('duplicate-line', b'save one', 6, b'save one\nsave one', 15, b'one\0one\0'),
            ('duplicate-line', b'save one\n', 9, b'save one\n\n', 10, b'one\0'),
            ('move-line-up', b'save one\n', 9, b'\nsave one', 0, b'one\0'),
            ('move-line-down', b'save one\n', 6, b'\nsave one', 7, b'one\0'),
            ('insert-line-above', b'save one', 6, b'\nsave one', 0, b'one\0'),
            ('insert-line-below', b'save one', 6, b'save one\n', 9, b'one\0'),
            ('move-line-down', b'save one\nsave two', 8, b'save two\nsave one', 17, b'two\0one\0'),
        ]
        for index, (action, source, cursor, edited, caret, output) in enumerate(cases):
            with self.subTest(action=action, index=index), self.session(f'-{index}') as shell:
                self.stage(shell, source, cursor)
                shell.send(ACTIONS[action])
                self.expect_source(shell, edited, caret)
                self.undo_redo(shell, source, cursor, edited, caret)
                self.execute(shell, edited, output)

    def test_outer_move_noops_never_recall_history_or_add_undo_or_destroy_redo(self):
        for index, (action, cursor) in enumerate([('move-line-up', 2), ('move-line-down', 13)]):
            with self.subTest(action=action), self.session(f'-{index}') as shell:
                source = b'save one\nsave two'
                self.stage(shell, source, cursor)
                shell.send(ACTIONS[action] * 2)
                self.expect_source(shell, source, cursor)
                shell.press('Undo')
                shell.expect_input('')
                shell.send(ACTIONS[action])  # No-op must preserve pending redo.
                shell.send(b'\x1b/')
                self.expect_source(shell, source, cursor)
                self.execute(shell, source, b'one\0two\0')
        with self.session('-history') as shell:
            shell.type('print HISTORY')
            shell.check_result(shell.submit())
            shell.paste('draft')
            shell.expect_input('draft')
            shell.send(ACTIONS['move-line-up'] + ACTIONS['move-line-down'])
            shell.expect_input('draft')
            shell.press('Undo')
            shell.expect_input('')
            shell.send(b'\x1b/')
            shell.expect_input('draft')
            self.cancel(shell)
            shell.type(':')
            shell.check_result(shell.submit())
            shell.exit()

    def test_empty_draft_edits_add_one_newline_without_submitting(self):
        for action, caret in [('duplicate-line', 1), ('insert-line-above', 0), ('insert-line-below', 1)]:
            with self.subTest(action=action), self.session('-' + action) as shell:
                shell.send(ACTIONS[action])
                self.expect_source(shell, b'\n', caret)
                self.no_execution(shell)
                shell.press('Undo')
                shell.expect_input('')
                shell.send(b'\x1b/')
                self.expect_source(shell, b'\n', caret)
                self.cancel(shell)
                shell.type(':')
                shell.check_result(shell.submit())
                shell.exit()

    def test_edit_resets_preferred_column_before_subsequent_vertical_motion(self):
        with self.session() as shell:
            source = b"save '\nabcdefgh\nx\nabcdefgh\n'"
            cursor = len(b"save '\nabcdefgh\nx\nabcdefgh")
            self.stage(shell, source, cursor)
            shell.send(UP)
            short_cursor = len(b"save '\nabcdefgh\nx")
            self.expect_source(shell, source, short_cursor)
            shell.send(ACTIONS['move-line-up'])
            edited = b"save '\nx\nabcdefgh\nabcdefgh\n'"
            caret = len(b"save '\nx")
            self.expect_source(shell, edited, caret)
            shell.send(b'\x1b[B')
            caret = len(b"save '\nx\na")
            self.expect_source(shell, edited, caret)  # Column one, not the old eight.
            shell.type('!')
            executed = edited[:caret] + b'!' + edited[caret:]
            self.execute(shell, executed, b'\nx\na!bcdefgh\nabcdefgh\n\0')

    def test_wrapping_and_resize_do_not_turn_logical_edits_into_screen_row_edits(self):
        long = b'abcdefghij' + '界'.encode() + b'klmnop'
        source = b"save '\nfirst\n" + long + b"\nlast\n'"
        cursor = len(b"save '\nfirst\n" + long)
        with self.session() as shell:
            self.stage(shell, source, cursor)
            shell.resize(20, 24)
            rows = ["❯ save '", '... first', '... abcdefghij界klm', 'nop', '... last', "... '"]
            expect_rows(shell, rows, 3, 3)
            shell.send(ACTIONS['duplicate-line'])
            duplicated = rows[:4] + rows[2:]
            expect_rows(shell, duplicated, 5, 3)
            shell.press('Undo')
            expect_rows(shell, rows, 3, 3)
            shell.resize(100, 24)
            self.expect_source(shell, source, cursor)
            shell.send(ACTIONS['move-line-down'])
            edited = b"save '\nfirst\nlast\n" + long + b"\n'"
            caret = len(b"save '\nfirst\nlast\n" + long)
            self.expect_source(shell, edited, caret)
            self.undo_redo(shell, source, cursor, edited, caret)
            self.execute(shell, edited, b'\nfirst\nlast\n' + long + b'\n\0')

    def test_action_and_history_overlay_cancel_preserves_draft_and_paste_undo(self):
        for index, key in enumerate(('Escape', 'Ctrl-G')):
            with self.subTest(key=key), self.session(f'-{index}') as shell:
                source = b"save '\nfirst\nAB\nlast\n'"
                cursor = len(b"save '\nfirst\nA")
                self.stage(shell, source, cursor)
                shell.send(b'\x1bxduplicate-line')
                shell.expect_screen(lambda s: any('actions: duplicate-line' in row for row in s.display),
                                    'line action shown but not invoked')
                shell.press(key)
                shell.expect_screen(lambda s: all('actions:' not in row for row in s.display),
                                    'action overlay dismissed')
                self.expect_source(shell, source, cursor)
                shell.send(b'\x12')
                shell.expect_screen(lambda s: any('history:' in row for row in s.display),
                                    'history overlay open')
                shell.send(ACTIONS['duplicate-line'])  # Raw overlay key, not editing dispatch.
                shell.press(key)
                shell.expect_screen(lambda s: all('history:' not in row for row in s.display),
                                    'history overlay dismissed')
                self.expect_source(shell, source, cursor)
                self.no_execution(shell)
                shell.press('Undo')
                shell.expect_input('')
                shell.send(b'\x1b/')
                self.expect_source(shell, source, cursor)
                self.execute(shell, source, b'\nfirst\nAB\nlast\n\0')

    def test_actions_are_unbound_discoverable_and_invoked_via_alt_x(self):
        with self.session(config='suggestions=false\n') as shell:
            result = shell.capture('rzsh-config bindings; rzsh-config help')
            shell.check_result(result)
            for name in ACTIONS:
                self.assertIn((name + ' [] (editing)').encode(), result.stdout)
            (shell.root / 'stdout').unlink()
            (shell.root / 'stderr').unlink()
            # Use a fresh sequence baseline for the no-execution assertions.
            source = b"save '\nAB\nlast\n'"
            cursor = len(b"save '\nA")
            shell.send(b'\x1b[200~' + source + b'\x1b[201~')
            self.expect_source(shell, source, len(source))
            shell.press('Home')
            shell.send(UP * 2)
            shell.press('Home')
            shell.send(RIGHT)
            self.expect_source(shell, source, cursor)
            sequence = shell.events[-1][0]
            shell.send(b'\x1bxduplicate-line\r')
            edited = b"save '\nAB\nAB\nlast\n'"
            caret = len(b"save '\nAB\nA")
            self.expect_source(shell, edited, caret)
            self.assertEqual(shell.events[-1][0], sequence)
            self.assertFalse((shell.root / 'stdout').exists())
            shell.press('Undo')
            self.expect_source(shell, source, cursor)
            shell.send(b'\x1b/')
            self.expect_source(shell, edited, caret)
            shell.check_result(shell.submit())
            self.assertEqual((shell.root / 'stdout').read_bytes(), b'\nAB\nAB\nlast\n\0')
            shell.exit()


if __name__ == '__main__':
    unittest.main()
