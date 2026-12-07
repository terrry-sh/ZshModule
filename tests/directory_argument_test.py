"""F7b: literal-argument insertion, exact bytes/argv and non-executing picker edits."""
import json
from pathlib import Path
import tempfile
import unicodedata
import unittest

from wcwidth import wcswidth

from completion_options_test import marked
from support.session import Session


CONFIG = 'suggestions=false\nrecord_directories=false\n[keybindings]\nalt-o="recent-directory-insert"\n'
INIT = '''function _f7b_pwd { print -rn -- "$PWD" > "$RZSH_CONFIG_DIR/pwd" }
precmd_functions+=(_f7b_pwd)
'''
PLAIN = b'/recorded/plain-path'
QUOTED = "/recorded/space'界e\u0301".encode()
HOSTILE = b'/recorded/$(touch UNINTENDED)-\xff\t\x1b'


def shell_quote(value):
    safe = b'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_./-:@%+=,'
    return value if value and all(byte in safe for byte in value) else (
        b"'" + value.replace(b"'", b"'\\''") + b"'")


def shown_bytes(value):
    text = value.decode('utf-8', 'surrogateescape')
    display = ''.join(f'\\x{ord(char) - 0xdc00:02x}' if 0xdc80 <= ord(char) <= 0xdcff
                      else f'\\x{ord(char):02x}' if ord(char) < 32 or ord(char) == 127
                      else char for char in text)
    return unicodedata.normalize('NFC', display)


class DirectoryArgument(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='rzsh-directory-argument-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.state = self.root / 'state'
        self.state.mkdir()
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        save = self.bin / 'save'
        save.write_text('#!/bin/sh\nprintf "%s\\0" "$@" > ../stdout 2> ../stderr\n')
        save.chmod(0o755)
        self.store([PLAIN, QUOTED, HOSTILE])

    def store(self, paths):
        self.data = self.state / 'recent-directories.json'
        self.data.write_text(json.dumps(dict(version=1, paths=[list(path) for path in paths])))

    def session(self, suffix='', config=CONFIG):
        return Session(self.id() + suffix, config=config, init=INIT, columns=220,
                       env_override={'RZSH_STATE_DIR': str(self.state),
                                     'PATH': str(self.bin) + ':/usr/bin:/bin'})

    def input(self, shell, line, cursor=None):
        prefix = line if cursor is None else line[:cursor]
        shell.expect_input(shown_bytes(line), cursor_column=wcswidth('❯ ' + shown_bytes(prefix)))

    def prepare(self, shell, source):
        line, cursor = marked(source.encode())
        shell.paste(line.decode())
        shell.send(b'\x1b[D' * len(line[cursor:].decode()))
        self.input(shell, line, cursor)
        return line, cursor

    def shown(self, shell, text):
        shell.expect_screen(lambda s: any(text in row for row in s.display), text)

    def open(self, shell, action=b'\x1bo'):
        shell.send(action)
        self.shown(shell, 'Enter inserts argument')

    def closed(self, shell, line, cursor):
        shell.expect_screen(lambda s: all('directories:' not in row for row in s.display),
                            'directory overlay erased')
        self.input(shell, line, cursor)

    def invariant(self, shell, sequence, pwd):
        self.assertEqual(shell.events[-1][0], sequence, 'picker submitted a command')
        self.assertEqual((shell.root / 'config/rzsh/pwd').read_bytes(), pwd)
        self.assertFalse((shell.root / 'stdout').exists(), 'picker executed the argv recorder')
        self.assertFalse((shell.cwd / 'UNINTENDED').exists())

    def recover_and_exit(self, shell):
        shell.type(':')
        shell.check_result(shell.submit())
        shell.exit()

    def selected(self, shell, source, token, path, expected_args, *, action=b'\x1bo'):
        line, cursor = self.prepare(shell, source)
        raw = token.encode()
        start = cursor if not raw else next(
            at for at in range(cursor + 1)
            if line.startswith(raw, at) and cursor <= at + len(raw))
        insert = shell_quote(path)
        completed = line[:start] + insert + line[start + len(raw):]
        end = start + len(insert)
        sequence = shell.events[-1][0]
        pwd = (shell.root / 'config/rzsh/pwd').read_bytes()
        store_before = self.data.read_bytes()
        self.open(shell, action)
        query = b'plain-path' if path == PLAIN else b'space' if path == QUOTED else b'UNINTENDED'
        # Filtering and Enter queued together must resolve to the filtered row.
        shell.send(query + b'\r')
        self.closed(shell, completed, end)
        self.invariant(shell, sequence, pwd)
        self.assertEqual(self.data.read_bytes(), store_before)
        shell.press('Undo')
        self.input(shell, line, cursor)
        shell.send(b'\x1b/')
        self.input(shell, completed, end)
        self.invariant(shell, sequence, pwd)
        result = shell.submit()
        result.stdout = (shell.root / 'stdout').read_bytes()
        result.stderr = (shell.root / 'stderr').read_bytes()
        expected = b''.join(arg + b'\0' for arg in expected_args)
        shell.check_result(result, stdout=expected, stderr=b'')
        stock = shell.stock(b"printf '%s\\0' " + b' '.join(shell_quote(arg) for arg in expected_args))
        self.assertEqual((result.stdout, result.stderr, result.status),
                         (stock.stdout, stock.stderr, stock.returncode))
        self.assertEqual((shell.root / 'config/rzsh/pwd').read_bytes(), pwd)
        self.assertFalse((shell.cwd / 'UNINTENDED').exists())

    def test_whole_literal_token_ranges_preserve_prefix_suffix_and_exact_argv(self):
        cases = [
            ('save before OL<CURSOR>D tail', 'OLD', [b'before', PLAIN, b'tail']),
            ('save before "OL<CURSOR>D space" tail', '"OLD space"', [b'before', PLAIN, b'tail']),
            ("save before 'OL<CURSOR>D space' tail", "'OLD space'", [b'before', PLAIN, b'tail']),
            ("save before mixed'OL<CURSOR>D'token tail", "mixed'OLD'token", [b'before', PLAIN, b'tail']),
            ('save before old\\ s<CURSOR>pace tail', 'old\\ space', [b'before', PLAIN, b'tail']),
            ('save before <CURSOR> tail', '', [b'before', PLAIN, b'tail']),
            ('save <CURSOR>OLD tail', 'OLD', [PLAIN, b'tail']),
            ('save OLD<CURSOR> tail', 'OLD', [PLAIN, b'tail']),
            ('save before <CURSOR>', '', [b'before', PLAIN]),
            ('save before "<CURSOR>" tail', '""', [b'before', PLAIN, b'tail']),
            ('save --target=OL<CURSOR>D tail', '--target=OLD', [PLAIN, b'tail']),
            ('save -- before OL<CURSOR>D tail', 'OLD', [b'--', b'before', PLAIN, b'tail']),
        ]
        for index, (source, token, args) in enumerate(cases):
            with self.subTest(source=source), self.session(f'-{index}') as shell:
                self.selected(shell, source, token, PLAIN, args)
                shell.exit()

    def test_literal_wrappers_and_unicode_prefix_leave_command_bytes_intact(self):
        cases = [
            ('MODE=literal env save before OL<CURSOR>D tail', 'OLD',
             [b'before', QUOTED, b'tail']),
            ('save 界e\u0301 "OL<CURSOR>D" tail', '"OLD"',
             ['界e\u0301'.encode(), QUOTED, b'tail']),
        ]
        for index, (source, token, args) in enumerate(cases):
            with self.subTest(source=source), self.session(f'-{index}') as shell:
                self.selected(shell, source, token, QUOTED, args)
                shell.exit()

    def test_hostile_raw_path_is_quoted_without_evaluation_or_terminal_injection(self):
        with self.session() as shell:
            self.selected(shell, 'save before OL<CURSOR>D tail', 'OLD', HOSTILE,
                          [b'before', HOSTILE, b'tail'])
            shell.exit()

    def test_escape_ctrl_g_and_no_match_leave_cursor_and_undo_stack_untouched(self):
        for index, key in enumerate(('Escape', 'Ctrl-G', 'Enter')):
            with self.subTest(key=key), self.session(f'-{index}') as shell:
                line, cursor = self.prepare(shell, 'save before "OL<CURSOR>D space" tail')
                sequence = shell.events[-1][0]
                pwd = (shell.root / 'config/rzsh/pwd').read_bytes()
                self.open(shell)
                shell.type('NOT_RECORDED' if key == 'Enter' else 'space')
                self.shown(shell, 'No matching recent directories' if key == 'Enter'
                           else '> ' + shown_bytes(QUOTED))
                shell.press(key)
                self.closed(shell, line, cursor)
                self.invariant(shell, sequence, pwd)
                # The pasted draft is one edit. A cancelled query must not add
                # edits or destroy the draft's redo/cursor state.
                shell.press('Undo')
                self.input(shell, b'')
                shell.send(b'\x1b/')
                self.input(shell, line, cursor)
                shell.press('Ctrl-C')
                shell.expect_input('')
                self.recover_and_exit(shell)

    def test_dynamic_ambiguous_and_command_slots_are_rejected_without_mutation(self):
        cases = [
            'sa<CURSOR>ve tail', 'save $HO<CURSOR>ME tail', 'save OL<CURSOR>D $HOME',
            'save OL<CURSOR>D $(touch UNINTENDED)', 'save $(touch UNINTENDED) OL<CURSOR>D',
            'save *.r<CURSOR>s tail', 'save {a,b}<CURSOR> tail', 'save ~/OL<CURSOR>D tail',
            'save "OL<CURSOR>D tail', "save 'OL<CURSOR>D tail", 'save OL<CURSOR>D tail\\',
            'save > OL<CURSOR>D', 'save OL<CURSOR>D > out',
            'print x | save OL<CURSOR>D', 'save OL<CURSOR>D; print x',
            'save OL<CURSOR>D # comment', 'repeat 2 save OL<CURSOR>D',
            'command save OL<CURSOR>D', 'env --unknown save OL<CURSOR>D',
            'env -i sa<CURSOR>ve tail', 'sudo -u roo<CURSOR>t save tail',
        ]
        with self.session() as shell:
            for source in cases:
                with self.subTest(source=source):
                    line, cursor = self.prepare(shell, source)
                    sequence = shell.events[-1][0]
                    pwd = (shell.root / 'config/rzsh/pwd').read_bytes()
                    shell.send(b'\x1bo')
                    self.shown(shell, 'insertion needs a literal argument')
                    self.input(shell, line, cursor)
                    self.invariant(shell, sequence, pwd)
                    shell.press('Undo')
                    self.input(shell, b'')
                    shell.send(b'\x1b/')
                    self.input(shell, line, cursor)
                    shell.press('Ctrl-C')
                    shell.expect_input('')
            self.recover_and_exit(shell)

    def test_empty_malformed_store_and_snapshot_changes_preserve_draft(self):
        with self.session() as shell:
            line, cursor = self.prepare(shell, 'save before OL<CURSOR>D tail')
            self.store([])
            self.open(shell)
            self.shown(shell, 'No matching recent directories')
            shell.press('Enter')
            self.closed(shell, line, cursor)
            self.data.write_text('malformed user state')
            shell.send(b'\x1bo')
            self.shown(shell, 'Recent directories unavailable:')
            self.input(shell, line, cursor)
            self.assertEqual(self.data.read_text(), 'malformed user state')
            self.store([PLAIN])
            self.open(shell)
            self.store([QUOTED])
            self.shown(shell, '> ' + PLAIN.decode())
            shell.press('Ctrl-G')
            self.closed(shell, line, cursor)
            self.open(shell)
            self.shown(shell, '> ' + shown_bytes(QUOTED))
            shell.press('Ctrl-G')
            self.closed(shell, line, cursor)
            shell.press('Undo')
            self.input(shell, b'')
            shell.send(b'\x1b/')
            self.input(shell, line, cursor)
            shell.press('Ctrl-C')
            shell.expect_input('')
            self.recover_and_exit(shell)

    def test_unbound_action_picker_inserts_without_enabling_recording(self):
        with self.session(config='suggestions=false\n') as shell:
            result = shell.capture('rzsh-config bindings; rzsh-config help')
            shell.check_result(result)
            self.assertIn(b'recent-directory-insert [] (editing)', result.stdout)
            (shell.root / 'stdout').unlink()
            self.selected(shell, 'save before OL<CURSOR>D tail', 'OLD', PLAIN,
                          [b'before', PLAIN, b'tail'],
                          action=b'\x1bxrecent-directory-insert\r')
            shell.exit()

    def test_500_missing_paths_are_searchable_navigable_and_one_undoable_edit(self):
        paths = [f'/not-required-to-exist/directory-{i:04d}'.encode() for i in range(500)]
        self.store(paths)
        with self.session() as shell:
            line, cursor = self.prepare(shell, 'save before OL<CURSOR>D tail')
            self.open(shell)
            shell.press('Tab')
            self.shown(shell, '> ' + paths[1].decode())
            shell.send(b'directory-0499\r')
            completed = b'save before ' + paths[-1] + b' tail'
            self.closed(shell, completed, len(completed) - 5)
            self.assertFalse((shell.root / 'stdout').exists())
            self.assertEqual(len(shell.events), 1)
            shell.press('Undo')
            self.input(shell, line, cursor)
            shell.press('Ctrl-C')
            shell.expect_input('')
            self.assertEqual([bytes(p) for p in json.loads(self.data.read_text())['paths']], paths)
            self.recover_and_exit(shell)


if __name__ == '__main__':
    unittest.main()
