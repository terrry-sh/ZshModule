"""End-to-end screen, keystroke and execution contracts for the actual module."""
import time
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

    def test_completion_pages_and_explicit_search_preserve_the_draft(self):
        with self.session(rows=10) as shell:
            for index in range(8):
                (shell.cwd / f'pager-{index:02}').touch()
            draft = 'print -r -- ./pager-'
            shell.type(draft)
            shell.press('Tab')
            shell.expect_screen(lambda s: any('> ' in row and 'pager-00' in row for row in s.display),
                                'first completion selected')
            shell.press('PageDown')
            shell.expect_screen(lambda s: any('> ' in row and 'pager-06' in row for row in s.display),
                                'second page selected')
            shell.press('PageUp')
            shell.expect_screen(lambda s: any('> ' in row and 'pager-00' in row for row in s.display),
                                'first page selected again')
            shell.press('Ctrl-S')
            shell.paste('missing')
            shell.expect_screen(lambda s: any('No matching completions' in row for row in s.display),
                                'empty filter result')
            shell.press('Ctrl-S')
            shell.expect_screen(lambda s: any('> ' in row and 'pager-00' in row for row in s.display),
                                'search cleared')
            shell.press('Escape')
            shell.expect_screen(lambda s: all('complete:' not in row for row in s.display),
                                'completion pager dismissed')
            shell.expect_input(draft)
            shell.press('Shift-Tab')
            shell.expect_screen(lambda s: any('complete: /' in row for row in s.display),
                                'completion opens in search mode')
            shell.type('07')
            shell.expect_screen(lambda s: any('> ' in row and 'pager-07' in row for row in s.display),
                                'filtered completion selected')
            shell.press('Enter')
            shell.expect_input(draft + '07 ')
            self.assertEqual(len(shell.events), 1)
            shell.press('Undo')
            shell.expect_input(draft)

    def test_unfinished_quote_highlighting_clears_when_closed(self):
        with self.session() as shell:
            shell.type("print 'draft")
            shell.expect_screen(lambda s: s.buffer[s.cursor.y][8].underscore,
                                'opening quote underlined')
            shell.expect_input("print 'draft")
            shell.type("'")
            shell.expect_screen(lambda s: not s.buffer[s.cursor.y][8].underscore,
                                'closing quote clears underline')
            shell.expect_input("print 'draft'")
            self.assertEqual(len(shell.events), 1)

    def test_live_command_highlighting_respects_zsh_resolution(self):
        init = """
alias check_alias='true'
check_function() { return 0; }
path=("$PWD/tools:local" tools-relative '' /usr/bin /bin)
cdpath=("$PWD/cd-root")
typeset +x PATH
hash check_hash="$PWD/tools:local/check_path"
"""
        with self.session(init=init) as shell:
            for directory, name in (
                ('tools:local', 'check_path'),
                ('tools-relative', 'check_relative'),
                ('.', 'check_here'),
            ):
                target = shell.cwd / directory / name
                target.parent.mkdir(exist_ok=True)
                target.write_text('#!/bin/sh\nexit 0\n')
                target.chmod(0o755)
            destination = shell.cwd / 'cd-root' / 'auto_destination'
            destination.mkdir(parents=True)

            def underlined(screen):
                return screen.buffer[screen.cursor.y][2].underscore

            def expect_neutral_after_idle():
                ready = time.monotonic() + 0.4
                shell.expect_screen(lambda s: time.monotonic() >= ready and not underlined(s),
                                    'command remains unmarked after an idle check')

            shell.type('check_does_not_exist')
            shell.expect_screen(underlined, 'missing literal command underlined after idle')
            self.assertEqual(len(shell.events), 1)
            shell.send(b'\x15true')  # Replace the underlined word in the same draft.
            shell.expect_input('true')
            expect_neutral_after_idle()
            self.assertEqual(len(shell.events), 1)
            self.assertEqual(shell.submit().status, 0)
            for command in ('check_alias', 'check_function', 'check_hash',
                            'check_path', 'check_relative', 'check_here', './check_here'):
                with self.subTest(command=command):
                    shell.type(command)
                    shell.expect_input(command)
                    expect_neutral_after_idle()
                    self.assertEqual(shell.submit().status, 0)
            for draft in ('check_definition () { true; }', '$check_dynamic'):
                shell.type(draft)
                shell.expect_input(draft)
                expect_neutral_after_idle()
                shell.press('Ctrl-C')
                shell.expect_input('')
            shell.type('auto_destination')
            shell.expect_input('auto_destination')
            expect_neutral_after_idle()
            self.assertEqual(shell.submit().status, 0)
            self.assertEqual(shell.capture('pwd').stdout.rstrip(), str(destination.resolve()).encode())

    def test_live_redirections_mark_only_clearly_invalid_literal_targets(self):
        with self.session(init="alias -g VIRTUAL=input.txt\n") as shell:
            (shell.cwd / 'input.txt').write_text('existing input\n')
            (shell.cwd / 'output-dir').mkdir()

            def target_highlighted(screen, position):
                return screen.buffer[screen.cursor.y][position].underscore

            for prefix, target in (
                ('cat < ', 'missing-input'),
                ('cat<', 'missing-adjacent'),
                ('cat < ', "'missing input'"),
                ('true > ', 'missing-parent/out'),
                ('true 2>>', 'input.txt/out'),
                ('true > ', 'output-dir'),
            ):
                draft = prefix + target
                before = shell.events[-1][0]
                shell.type(draft)
                shell.expect_input(draft)
                shell.expect_screen(lambda s: target_highlighted(s, 2 + len(prefix)),
                                    f'invalid redirection target {target!r} underlined')
                self.assertEqual(shell.events[-1][0], before)
                shell.press('Ctrl-C')
                shell.expect_input('')

            for prefix, target in (
                ('cat < ', 'input.txt'),
                ('true > ', 'new-output'),
                ('cat < ', '"$dynamic_path"'),
                ('cat < ', '$dynamic_path'),
                ('cat < ', 'missing-*'),
                ('cat < ', '~/missing'),
                ('cat < ', 'VIRTUAL'),
                ('cat < ', 'missing-input | cat'),
                ('cat << ', 'MISSING_DELIMITER'),
                ('true 2>&', '1'),
            ):
                draft = prefix + target
                shell.type(draft)
                shell.expect_input(draft)
                ready = time.monotonic() + 0.4
                shell.expect_screen(
                    lambda s: time.monotonic() >= ready and not target_highlighted(s, 2 + len(prefix)),
                    f'valid or ambiguous target {target!r} remains unmarked',
                )
                shell.press('Ctrl-C')
                shell.expect_input('')
            self.assertFalse((shell.cwd / 'new-output').exists())
            self.assertFalse((shell.cwd / 'missing-parent').exists())
            shell.type('print -r -- created > new-output')
            self.assertEqual(shell.submit().status, 0)
            self.assertEqual((shell.cwd / 'new-output').read_bytes(), b'created\n')

    def test_tab_auto_inserts_sole_match_with_existing_zsh_quoting(self):
        with self.session(config='suggestions=false\ncompletion_auto_insert=true\n') as shell:
            (shell.cwd / 'solo file').touch()
            draft = 'test -f ./s'
            shell.type(draft)
            shell.press('Tab')
            shell.expect_input("test -f './solo file' ")
            self.assertEqual(len(shell.events), 1)
            shell.press('Undo')
            shell.expect_input(draft)
            shell.press('Left')
            shell.expect_input(draft, cursor_column=1 + len(draft))
            shell.press('Tab')
            shell.expect_screen(lambda s: any('solo file' in row for row in s.display),
                                'sole match remains a choice mid-token')
            shell.expect_input(draft, cursor_column=1 + len(draft))
            shell.press('Escape')
            shell.expect_screen(lambda s: all('complete:' not in row for row in s.display),
                                'completion pager dismissed')
            shell.press('Right')
            shell.expect_input(draft)
            shell.press('Shift-Tab')
            shell.expect_screen(lambda s: any('complete: /' in row for row in s.display),
                                'explicit search with sole match')
            shell.expect_input(draft)
            shell.press('Enter')
            shell.expect_input("test -f './solo file' ")
            self.assertEqual(shell.submit().status, 0)

    def test_tab_extends_safe_prefix_and_preserves_following_arguments(self):
        with self.session(config='suggestions=false\ncompletion_auto_insert=true\n') as shell:
            for suffix in ('a', 'b'):
                (shell.cwd / f'shared-{suffix}').touch()
                (shell.cwd / f'with space {suffix}').touch()
            typed = 'print -r -- ./sha'
            suffix = ' tail'
            shell.type(typed + suffix)
            shell.send(b'\x1b[D' * len(suffix))
            shell.expect_input(typed + suffix, cursor_column=2 + len(typed))
            shell.press('Tab')
            prefix = 'print -r -- ./shared-'
            shell.expect_input(prefix + suffix, cursor_column=2 + len(prefix))
            shell.expect_screen(lambda s: any('complete:' in row for row in s.display),
                                'pager retained after prefix insertion')
            shell.press('Enter')
            shell.expect_input(prefix + 'a' + suffix, cursor_column=3 + len(prefix))
            self.assertEqual(len(shell.events), 1)
            shell.press('Undo')
            shell.expect_input(prefix + suffix, cursor_column=2 + len(prefix))
            shell.press('Undo')
            shell.expect_input(typed + suffix, cursor_column=2 + len(typed))
            shell.press('Left')
            shell.expect_input(typed + suffix, cursor_column=1 + len(typed))
            shell.press('Tab')
            shell.expect_screen(lambda s: any('complete:' in row for row in s.display),
                                'mid-token completion remains a choice')
            shell.expect_input(typed + suffix, cursor_column=1 + len(typed))
            shell.press('Escape')
            shell.expect_screen(lambda s: all('complete:' not in row for row in s.display),
                                'completion pager dismissed')
            shell.press('Ctrl-C')
            shell.expect_input('')
            quoted = 'print -r -- ./wi'
            shell.type(quoted)
            shell.press('Tab')
            shell.expect_screen(lambda s: any('with space b' in row for row in s.display),
                                'quoted candidates shown without partial shell syntax')
            shell.expect_input(quoted)


if __name__ == '__main__':
    unittest.main()
