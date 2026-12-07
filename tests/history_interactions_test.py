"""M7.3 history/shared-history and signal redraw contracts through the real shell."""
import os
from pathlib import Path
import signal
import tempfile
import unittest

from support.session import Session


class HistoryInteractions(unittest.TestCase):
    def execute(self, shell, command, *output):
        shell.type(command)
        result = shell.submit()
        shell.check_result(result)
        if output:
            shell.expect_output(*output)
        return result

    def shown(self, shell, text):
        shell.expect_screen(lambda screen: any(text in row for row in screen.display), text)

    def suggestion(self, shell, draft, suffix):
        # The suffix must be on the current row while the cursor remains at the
        # end of the actual draft, not at the end of a previously painted command.
        shell.expect_screen(
            lambda screen: screen.display[screen.cursor.y].rstrip() == '❯ ' + draft + suffix
            and screen.cursor.x == len(draft) + 2,
            f'suggestion {suffix!r} after draft {draft!r}')

    def test_history_suggestion_and_completion_select_without_execution(self):
        with Session(self.id(), config='suggestions=true\n') as shell:
            self.execute(shell, 'print SUGGESTION', 'SUGGESTION')
            shell.type('print SUG')
            self.suggestion(shell, 'print SUG', 'GESTION')
            sequence = shell.events[-1][0]
            shell.send(b'\x06')
            shell.expect_input('print SUGGESTION')
            self.assertEqual(shell.events[-1][0], sequence)
            shell.check_result(shell.submit())
            shell.expect_output('SUGGESTION')
            shell.type('git sw')
            shell.press('Tab')
            self.shown(shell, 'Switch branches')
            sequence = shell.events[-1][0]
            shell.press('Enter')
            shell.expect_input('git switch ')
            self.assertEqual(shell.events[-1][0], sequence, 'completion selection executed git')
            shell.press('Ctrl-C')
            shell.expect_input('')
            self.execute(shell, 'print SUGGESTION_RECOVERED', 'SUGGESTION_RECOVERED')
            shell.exit()

    def test_shared_history_suggestion_acceptance_survives_restart(self):
        with tempfile.TemporaryDirectory(prefix='rzsh-history-') as state:
            env = {'XDG_STATE_HOME': state}
            with Session(self.id() + '-a', config='suggestions=true\n', env_override=env) as a:
                self.execute(a, 'print FROM_FIRST_SESSION', 'FROM_FIRST_SESSION')
                with Session(self.id() + '-b', config='suggestions=true\n', env_override=env) as b:
                    b.type('print FROM_FIRST_')
                    self.suggestion(b, 'print FROM_FIRST_', 'SESSION')
                    sequence = b.events[-1][0]
                    b.send(b'\x06')
                    b.expect_input('print FROM_FIRST_SESSION')
                    self.assertEqual(b.events[-1][0], sequence)
                    b.check_result(b.submit())
                    b.expect_output('FROM_FIRST_SESSION')
                    b.exit()
                a.exit()
            history = (Path(state) / 'rzsh/history').read_text()
            self.assertIn('print FROM_FIRST_SESSION', history)
            with Session(self.id() + '-restart', config='suggestions=true\n', env_override=env) as shell:
                shell.type('print FROM_FIR')
                self.suggestion(shell, 'print FROM_FIR', 'ST_SESSION')
                sequence = shell.events[-1][0]
                shell.press('Right')
                shell.expect_input('print FROM_FIRST_SESSION')
                self.assertEqual(shell.events[-1][0], sequence)
                shell.check_result(shell.submit())
                shell.expect_output('FROM_FIRST_SESSION')
                shell.exit()

    def test_history_search_no_match_and_chronological_navigation(self):
        with Session(self.id()) as shell:
            self.execute(shell, 'print HISTORY_NEEDLE_ONE', 'HISTORY_NEEDLE_ONE')
            self.execute(shell, 'print HISTORY_NEEDLE_TWO', 'HISTORY_NEEDLE_TWO')
            shell.send(b'\x12NEEDLE_ONE')
            self.shown(shell, '> print HISTORY_NEEDLE_ONE')
            sequence = shell.events[-1][0]
            shell.press('Enter')
            shell.expect_input('print HISTORY_NEEDLE_ONE')
            self.assertEqual(shell.events[-1][0], sequence)
            shell.check_result(shell.submit())
            shell.expect_output('HISTORY_NEEDLE_ONE')

            draft = 'print ORIGINAL'
            shell.type(draft)
            shell.press('Left')
            shell.expect_input(draft, cursor_column=len(draft) + 1)
            shell.send(b'\x12NO_SUCH_HISTORY_93847')
            self.shown(shell, 'No matching history')
            sequence = shell.events[-1][0]
            shell.press('Enter')
            shell.expect_input(draft, cursor_column=len(draft) + 1)
            self.assertEqual(shell.events[-1][0], sequence)
            shell.check_result(shell.submit())
            shell.expect_output('ORIGINAL')

            (shell.cwd / 'first').mkdir()
            (shell.cwd / 'second').mkdir()
            self.execute(shell, 'cd first')
            self.execute(shell, 'print OLDER_DIRECTORY_ENTRY', 'OLDER_DIRECTORY_ENTRY')
            self.execute(shell, 'cd ../second')
            recent = 'cd ../first; print RECENT_MOVE'
            self.execute(shell, recent, 'RECENT_MOVE')
            shell.type('print SAVED_DRAFT')
            shell.expect_input('print SAVED_DRAFT')
            sequence = shell.events[-1][0]
            shell.send(b'\x1b[A')
            shell.expect_input(recent)
            shell.send(b'\x1b[B')
            shell.expect_input('print SAVED_DRAFT')
            self.assertEqual(shell.events[-1][0], sequence)
            shell.send(b'\x1b[A')
            shell.expect_input(recent)
            shell.check_result(shell.submit())
            shell.expect_output('RECENT_MOVE')
            result = shell.capture('print -r -- "$PWD"')
            shell.check_result(result, stderr=b'')
            self.assertEqual(Path(result.stdout.decode().strip()).resolve(),
                             (shell.cwd / 'first').resolve())
            shell.exit()

    def test_trap_redraw_preserves_cursor_and_invalid_input_bytes(self):
        with Session(self.id(), init="trap 'print SIGNAL_OK' USR1\n") as shell:
            draft = 'print SURVIVES'
            shell.type(draft)
            shell.press('Left')
            shell.expect_input(draft, cursor_column=len(draft) + 1)
            offset = len(shell.raw)
            sequence = shell.events[-1][0]
            os.kill(shell.pid, signal.SIGUSR1)
            shell.wait(lambda: b'SIGNAL_OK\r\n' in shell.raw[offset:], 'new trap output')
            shell.expect_output('SIGNAL_OK')
            shell.expect_input(draft, cursor_column=len(draft) + 1)
            self.assertEqual(shell.events[-1][0], sequence)
            shell.type('X')
            shell.expect_input('print SURVIVEXS', cursor_column=len(draft) + 2)
            shell.check_result(shell.submit())
            shell.expect_output('SURVIVEXS')
            # Send an actual invalid byte through the PTY/editor/Zsh boundary;
            # do not replace it with a shell escape constructing the byte later.
            shell.send(b"print -rn -- '\xff' > raw-byte; od -An -tx1 raw-byte | tr -d '[:space:]'; print :BYTES")
            shell.check_result(shell.submit())
            shell.expect_output('ff:BYTES')
            self.assertEqual((shell.cwd / 'raw-byte').read_bytes(), b'\xff')
            shell.exit()


if __name__ == '__main__':
    unittest.main()
