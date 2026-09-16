"""End-to-end screen, keystroke and execution contracts for the actual module."""
import unittest

from support.session import Session


class Scenarios(unittest.TestCase):
    def session(self, **options):
        return Session(self.id(), **options)

    def test_editing_checks_cursor_erasure_and_execution(self):
        with self.session() as shell:
            shell.type('print ACB')
            shell.expect_input('print ACB')
            shell.press('Left')
            shell.press('Backspace')
            shell.expect_input('print AB', cursor_column=9)
            result = shell.submit()
            self.assertEqual(result.status, 0)
            shell.expect_output('AB')
            shell.type('print A界e\u0301')
            shell.expect_input('print A界é')  # Screen model normalizes combining accents.
            shell.press('Backspace')
            shell.expect_input('print A界')
            result = shell.submit()
            self.assertEqual(result.status, 0)
            shell.expect_output('A界')

    def test_paste_waits_for_enter_and_undo_removes_it(self):
        with self.session() as shell:
            sequence = shell.events[-1][0]
            shell.paste('touch PASTE_EXECUTED\nprint PASTE_TWO')
            shell.expect_screen(lambda s: any('print PASTE_TWO' in row for row in s.display),
                                'second pasted line visible')
            self.assertEqual(shell.events[-1][0], sequence)
            self.assertFalse((shell.cwd / 'PASTE_EXECUTED').exists())
            shell.press('Undo')
            shell.expect_input('')
            shell.type('print UNDO_OK')
            result = shell.submit()
            self.assertEqual(result.status, 0)
            shell.expect_output('UNDO_OK')
            self.assertFalse((shell.cwd / 'PASTE_EXECUTED').exists())
            shell.paste('print PASTE_ONE\nprint PASTE_TWO')
            result = shell.submit()
            self.assertEqual(result.status, 0)
            shell.expect_output('PASTE_ONE', 'PASTE_TWO')

    def test_wrapping_resize_and_cursor(self):
        with self.session(columns=20, rows=8) as shell:
            shell.type('print ABCDEFGHIJKLMNOPQRST')
            def wrapped(screen):
                y = screen.cursor.y
                # rzsh reserves the rightmost cell to avoid terminal autowrap.
                return (y > 0 and screen.display[y - 1].rstrip() == '❯ print ABCDEFGHIJK'
                        and screen.display[y].rstrip() == 'LMNOPQRST'
                        and screen.cursor.x == 9)
            shell.expect_screen(wrapped, 'wrapped command with cursor after LMNOPQRST')
            shell.resize(80, 24)
            shell.expect_input('print ABCDEFGHIJKLMNOPQRST')
            result = shell.submit()
            self.assertEqual(result.status, 0)
            shell.expect_output('ABCDEFGHIJKLMNOPQRST')

    def test_exact_streams_and_status_match_stock_zsh(self):
        scripts = [
            'print -rn -- "no trailing newline"; print -ru2 -- ERROR; false',
            'a=(one two); print -r -- $a[2]',
            'for n in a b; do print -r -- "value:$n"; done',
            'print -r -- $(print nested); print $((7*6))',
            'cat <<EOF\nheredoc body\nEOF',
            "printf '\\377\\000x'",
        ]
        for script in scripts:
            with self.subTest(script=script), self.session() as shell:
                actual = shell.capture(script)
                expected = shell.stock(script)
                self.assertEqual((actual.stdout, actual.stderr, actual.status),
                                 (expected.stdout, expected.stderr, expected.returncode))

    def test_interrupt_recovery_and_clean_exit(self):
        with self.session() as shell:
            shell.type('touch SHOULD_NOT_EXIST')
            shell.expect_input('touch SHOULD_NOT_EXIST')
            shell.press('Ctrl-C')
            shell.expect_input('')
            self.assertFalse((shell.cwd / 'SHOULD_NOT_EXIST').exists())
            result = shell.capture('print alive')
            self.assertEqual((result.stdout, result.stderr, result.status), (b'alive\n', b'', 0))
            shell.exit()

    def test_completion_selection_and_abbreviation(self):
        with self.session(init="abbr add zz 'print EXPANDED'\n") as shell:
            shell.type('zz')
            result = shell.submit()
            self.assertEqual(result.status, 0)
            shell.expect_output('EXPANDED')
            shell.type('git sw')
            shell.press('Tab')
            shell.expect_screen(lambda s: any('Switch branches' in row for row in s.display),
                                'completion description visible')
            sequence = shell.events[-1][0]
            shell.press('Enter')
            shell.expect_input('git switch ')
            self.assertEqual(shell.events[-1][0], sequence)
            shell.press('Ctrl-C')
            shell.expect_input('')


if __name__ == '__main__':
    unittest.main()
