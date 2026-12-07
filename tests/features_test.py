"""Feature contracts through actual Zsh processes and controlling PTYs."""
import concurrent.futures
import os
import pathlib
import signal
import subprocess
import tempfile
import unittest

from support.session import ROOT, Session


def module(script, directory):
    env = dict(os.environ, RZSH_CONFIG_DIR=str(directory))
    return subprocess.run(
        [str(ROOT / 'target/zsh-dev'), '-fc',
         'module_path=("$1" $module_path); zmodload rzsh/editor; ' + script,
         'test', str(ROOT / 'target/modules')],
        env=env, capture_output=True, timeout=10)


class ActionsAndAbbreviations(unittest.TestCase):
    def test_binding_does_not_intercept_running_program_input(self):
        with Session(self.id(), config='suggestions=false\n[keybindings]\nctrl-f="beginning-of-line"\n') as shell:
            shell.type('stty -icanon -echo min 1 time 0; print PROGRAM_READY; dd bs=1 count=1 > program-byte 2>/dev/null; stty icanon echo')
            sequence = shell.events[-1][0]
            shell.press('Enter')
            shell.expect_output('PROGRAM_READY')
            shell.send(b'\x06')
            shell.wait(lambda: shell.events[-1][0] > sequence, 'program finished')
            shell.expect_input('')
            self.assertEqual((shell.cwd / 'program-byte').read_bytes(), b'\x06')

    def test_binding_picker_help_and_failed_reload(self):
        config = 'suggestions=false\n[keybindings]\nalt-o="backward-char"\n'
        with Session(self.id(), config=config) as shell:
            shell.type('print ABC')
            shell.send(b'\x1bo')
            shell.expect_input('print ABC', cursor_column=10)
            shell.send(b'\x1bx')
            shell.type('external-editor')
            shell.expect_screen(lambda s: any('actions: external-editor' in x for x in s.display), 'filtered action picker')
            shell.press('Escape')
            shell.expect_screen(lambda s: all('actions:' not in x for x in s.display), 'action picker dismissed')
            shell.expect_input('print ABC', cursor_column=10)
            shell.send(b'\x1bx')
            shell.type('backward-char')
            shell.press('Enter')
            shell.expect_input('print ABC', cursor_column=9)
            shell.press('Ctrl-C')
            shell.expect_input('')
            result = shell.capture('rzsh-config bindings')
            self.assertEqual(result.status, 0)
            self.assertIn(b'backward-char [alt-o, ctrl-b, left]', result.stdout)
            path = shell.root / 'config/rzsh/config.toml'
            path.write_text('suggestions=false\n[keybindings]\nctrl-i="undo"\ntab="redo"\n')
            result = shell.capture('rzsh-config reload')
            self.assertEqual(result.status, 1)
            self.assertIn(b'binding conflict', result.stderr)
            shell.type('print ABC')
            shell.send(b'\x1bo')
            shell.expect_input('print ABC', cursor_column=10)
            shell.press('Ctrl-C')
            shell.expect_input('')
            path.write_text('suggestions=false\n[keybindings]\nalt-o="unknown-action"\n')
            self.assertEqual(shell.capture('rzsh-config reload').status, 1)
            path.write_text('suggestions=false\n[keybindings]\n"ctrl-x ctrl-f"="external-editor"\n')
            self.assertEqual(shell.capture('rzsh-config reload').status, 1)

    def test_saved_precedence_restart_and_named_removal(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = pathlib.Path(tmp)
            original = '# keep my comments\n[abbreviations.zz]\nexpansion="print CONFIG"\n'
            (directory / 'config.toml').write_text(original)
            result = module("abbr add zz 'print SAVED'; abbr save zz; abbr add local 'print LOCAL'", directory)
            self.assertEqual(result.returncode, 0, result.stderr)
            saved = (directory / 'abbreviations.toml').read_text()
            self.assertNotIn('LOCAL', saved)
            self.assertIn(b'SAVED', module('abbr show zz', directory).stdout)
            result = module("abbr add zz 'print SESSION'; rzsh-config reload; abbr show zz; abbr erase zz; rzsh-config reload; abbr show zz", directory)
            self.assertEqual(result.returncode, 1)
            self.assertIn(b'SESSION', result.stdout)
            self.assertIn(b'unknown abbreviation', result.stderr)
            with Session(self.id(), config=original) as shell:
                (shell.root / 'config/rzsh/abbreviations.toml').write_text(saved)
                self.assertEqual(shell.capture('rzsh-config reload').status, 0)
                shell.type('zz')
                self.assertEqual(shell.submit().status, 0)
                shell.expect_output('SAVED')
            self.assertEqual(module('abbr remove-saved zz', directory).returncode, 0)
            self.assertIn(b'CONFIG', module('abbr show zz', directory).stdout)
            self.assertEqual((directory / 'config.toml').read_text(), original)

    def test_concurrent_saves_and_malformed_file_preservation(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = pathlib.Path(tmp)
            with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
                results = list(pool.map(lambda i: module(f"abbr add n{i} 'print {i}'; abbr save n{i}", directory), range(12)))
            self.assertTrue(all(r.returncode == 0 for r in results), [r.stderr for r in results])
            saved = (directory / 'abbreviations.toml').read_text()
            for i in range(12):
                self.assertIn(f'[abbreviations.n{i}]', saved)
            malformed = '[broken'
            (directory / 'abbreviations.toml').write_text(malformed)
            result = module("abbr add x 'print X'; abbr save x", directory)
            self.assertEqual(result.returncode, 1)
            self.assertEqual((directory / 'abbreviations.toml').read_text(), malformed)


class HistoryPicker(unittest.TestCase):
    def test_preview_scroll_and_immediately_queued_selection(self):
        init = "print -s -- $'print SCROLL_ONE\\nprint SCROLL_TWO\\nprint SCROLL_THREE\\nprint SCROLL_FOUR'\n"
        with Session(self.id(), init=init) as shell:
            shell.send(b'\x12SCROLL_ONE')
            shell.expect_screen(lambda s: any('Preview 1/4' in x for x in s.display), 'first preview page')
            shell.send(b'\x1bn')
            shell.expect_screen(lambda s: any('Preview 3/4' in x for x in s.display)
                                and any(x.strip() == 'print SCROLL_FOUR' for x in s.display), 'later preview lines')
            shell.press('Ctrl-G')
            shell.expect_screen(lambda s: all('history:' not in x for x in s.display), 'picker dismissed')
            sequence = shell.events[-1][0]
            shell.send(b'\x12SCROLL_ONE\r')
            shell.expect_screen(lambda s: s.display[s.cursor.y].rstrip() == '... print SCROLL_FOUR', 'queued Enter selects fresh results')
            self.assertEqual(shell.events[-1][0], sequence)
            self.assertEqual(shell.submit().status, 0)
            shell.expect_output('SCROLL_ONE', 'SCROLL_TWO', 'SCROLL_THREE', 'SCROLL_FOUR')

    def test_multiline_selection_cancel_and_fuzzy(self):
        init = "print -s -- 'print HISTORY_ALPHA'; print -s -- $'print HISTORY_BETA\\nprint SECOND_LINE'\n"
        with Session(self.id(), init=init) as shell:
            shell.type('print DRAFT')
            shell.press('Left')
            shell.send(b'\x12')
            shell.type('HISTORY')
            shell.expect_screen(lambda s: any('SECOND_LINE' in x for x in s.display), 'multiline preview')
            shell.press('Escape')
            shell.expect_screen(lambda s: all('history:' not in x for x in s.display), 'history picker dismissed')
            shell.expect_input('print DRAFT', cursor_column=12)
            sequence = shell.events[-1][0]
            shell.send(b'\x12')
            shell.type('HRYBA')
            shell.expect_screen(lambda s: any('No matching history' in x for x in s.display), 'substring has no match')
            shell.send(b'\x1bf')
            shell.expect_screen(lambda s: any('fuzzy' in x and 'matches' in x for x in s.display)
                                and any('SECOND_LINE' in x for x in s.display), 'fuzzy multiline result')
            shell.press('Enter')
            shell.expect_screen(lambda s: s.display[s.cursor.y].rstrip() == '... print SECOND_LINE', 'selection remains editable')
            self.assertEqual(shell.events[-1][0], sequence)
            self.assertEqual(shell.submit().status, 0)
            shell.expect_output('HISTORY_BETA', 'SECOND_LINE')

    def test_shared_refresh_keeps_selection_and_directory_filter(self):
        with tempfile.TemporaryDirectory() as state:
            env = {'XDG_STATE_HOME': state}
            with Session(self.id() + '-a', env_override=env) as a, Session(self.id() + '-b', env_override=env) as b:
                a.type('print SHARED_OLD')
                a.submit()
                a.send(b'\x12SHARED')
                a.expect_screen(lambda s: any(x.strip() == '> print SHARED_OLD' for x in s.display), 'old selection')
                b.type('print SHARED_NEW')
                b.submit()
                a.expect_screen(lambda s: any('2 matches' in x for x in s.display)
                                and any(x.strip() == '> print SHARED_OLD' for x in s.display),
                                'shared update preserves selection')
                a.send(b'\x1bd')
                a.expect_screen(lambda s: any('current directory' in x and '1 matches' in x for x in s.display),
                                'directory filter includes only recorded local command')
                a.press('Enter')
                a.expect_input('print SHARED_OLD')
                a.press('Ctrl-C')
                a.expect_input('')

    def test_ten_thousand_entries_and_exact_draft_restore(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = pathlib.Path(tmp) / 'rzsh'
            state.mkdir()
            (state / 'history').write_text(''.join(
                ': 1788988800:0;print OLD_ITEM_%05d\n' % i for i in range(10000)))
            with Session(self.id(), env_override={'XDG_STATE_HOME': tmp}) as shell:
                shell.type('print 界DRAFT')
                shell.press('Left')
                shell.send(b'\x12OLD_ITEM_00001')
                shell.expect_screen(lambda s: any(x.strip() == '> print OLD_ITEM_00001' for x in s.display), 'oldest retained history result')
                shell.press('Escape')
                shell.expect_screen(lambda s: all('history:' not in x for x in s.display), 'history picker dismissed')
                shell.expect_input('print 界DRAFT', cursor_column=14)
                shell.press('Ctrl-C')
                shell.expect_input('')
                sequence = shell.events[-1][0]
                shell.send(b'\x12OLD_ITEM_00001')
                shell.expect_screen(lambda s: any(x.strip() == '> print OLD_ITEM_00001' for x in s.display),
                                    'oldest retained result selected again')
                shell.press('Enter')
                shell.expect_input('print OLD_ITEM_00001')
                self.assertEqual(shell.events[-1][0], sequence, 'history selection executed a command')
                shell.check_result(shell.submit())
                shell.expect_output('OLD_ITEM_00001')
                shell.exit()


class InlineInspection(unittest.TestCase):
    def test_inspection_preserves_status_and_trap_redraw(self):
        with Session(self.id(), init="trap 'print TRAP_DURING_INSPECTION' USR1\n") as shell:
            shell.type('false')
            self.assertEqual(shell.submit().status, 1)
            shell.type('print $?')
            shell.send(b'\x1bi')
            shell.expect_screen(lambda s: any('Syntax complete' in x for x in s.display), 'inspection complete')
            os.kill(shell.pid, signal.SIGUSR1)
            shell.expect_output('TRAP_DURING_INSPECTION')
            shell.expect_screen(lambda s: any('Syntax complete' in x for x in s.display), 'inspection survives trap redraw')
            self.assertEqual(shell.submit().status, 0)
            shell.expect_output('1')

    def test_invalid_unicode_line_highlight_and_stale_message(self):
        with Session(self.id(), columns=36) as shell:
            shell.paste('print 界\n)')
            shell.send(b'\x1bi')
            shell.expect_screen(lambda s: any('Invalid (line)' in x for x in s.display), 'invalid line diagnostic')
            row = next(i for i, x in enumerate(shell.screen.display) if x.rstrip() == '... )')
            self.assertTrue(shell.screen.buffer[row][4].underscore)
            self.assertEqual(shell.screen.buffer[row][4].fg, 'red')
            shell.press('Backspace')
            shell.expect_screen(lambda s: all('Invalid (line)' not in x for x in s.display), 'edit clears stale diagnostic')
            shell.send(b'\x1bi')
            shell.expect_screen(lambda s: any('Syntax complete' in x for x in s.display), 'corrected input is complete')
            shell.press('Ctrl-C')
            shell.expect_input('')

    def test_incomplete_constructs_and_no_evaluation(self):
        with Session(self.id(), init='x=original\n') as shell:
            for text in ['print "unterminated', 'cat <<EOF\nbody\n', 'if true; then', 'print $(print nested']:
                with self.subTest(text=text):
                    shell.paste(text)
                    shell.send(b'\x1bi')
                    shell.expect_screen(lambda s: any('Incomplete (EOF)' in x for x in s.display), 'incomplete at EOF')
                    shell.press('Ctrl-C')
                    shell.expect_input('')
            shell.paste('print $(touch INSPECT_EXECUTED); x=changed; cd /; function injected { true }')
            sequence = shell.events[-1][0]
            shell.send(b'\x1bi')
            shell.expect_screen(lambda s: any('Syntax complete' in x for x in s.display), 'parse-only inspection')
            self.assertEqual(shell.events[-1][0], sequence)
            self.assertFalse((shell.cwd / 'INSPECT_EXECUTED').exists())
            shell.press('Ctrl-C')
            shell.expect_input('')
            result = shell.capture('print -r -- "$x" "$PWD" $+functions[injected]')
            self.assertEqual(result.stdout, f'original {shell.cwd.resolve()} 0\n'.encode())


if __name__ == '__main__':
    unittest.main()
