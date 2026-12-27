"""M7.4: Unicode wrap margins and editing/completion reflow through real PTYs."""
import json
from pathlib import Path
import shlex
import tempfile
import unittest

from multiline_test import expect_rows
from support.controlled_worker import ControlledWorker
from support.session import Session


INIT = r'''
function record {
    printf '%s\0' "$@" > ../stdout 2> ../stderr
}
'''
VALUE = '12345678界e\u0301🙂Z'
COMMAND = "record '" + VALUE + "'"
PREFIX = "❯ record '12345678"
# Literal independent screen oracles: columns, rows, EOL row/cell, and the
# row/cell immediately before the emoji. The rightmost terminal cell is reserved.
EDGES = (
    (20, [PREFIX, "界é🙂Z'"], 1, 7, 1, 3),
    (21, [PREFIX + '界', "é🙂Z'"], 1, 5, 1, 1),
    (22, [PREFIX + '界é', "🙂Z'"], 1, 4, 1, 0),
    (23, [PREFIX + '界é', "🙂Z'"], 1, 4, 1, 0),
    (24, [PREFIX + '界é🙂', "Z'"], 1, 2, 0, 21),
    (25, [PREFIX + '界é🙂Z', "'"], 1, 1, 0, 21),
    (26, [PREFIX + "界é🙂Z'"], 0, 25, 0, 21),
)

DRAFT = 'record 12345678界pre tail'
ACTIVE = 'record 12345678界pre'
FIRST = '界alpha🙂 space'
SECOND = '界e\u0301🙂 space'
LABELS = ('界alpha-e\u0301🙂', '界beta-e\u0301🙂')
DESCRIPTIONS = ('first description with wide 界', 'second description with wide 界')
MENU_INPUT = {
    80: (['❯ ' + DRAFT], 0, 22),
    24: (['❯ record 12345678界pre', 'tail'], 0, 22),
    20: (['❯ record 12345678界', 'pre tail'], 1, 3),
}
# The second candidate stays selected throughout the resize cycle.
MENU_ROWS = {
    80: ['complete:', '  界alpha-é🙂  first description with wide 界',
         '> 界beta-é🙂  second description with wide 界'],
    24: ['complete:', '  界alpha-é🙂  first d…', '> 界beta-é🙂  second d…'],
    20: ['complete:', '  界alpha-é🙂  fir…', '> 界beta-é🙂  seco…'],
}


class ResizeBoundaries(unittest.TestCase):
    def session(self, suffix='', **options):
        return Session(self.id() + suffix, init=INIT, **options)

    def untouched(self, shell):
        self.assertEqual(len(shell.events), 1, 'editing/menu interaction submitted a command')
        self.assertFalse((shell.root / 'stdout').exists())
        self.assertFalse((shell.root / 'stderr').exists())

    def execute(self, shell, *args):
        self.untouched(shell)
        result = shell.submit()
        result.stdout = (shell.root / 'stdout').read_bytes()
        result.stderr = (shell.root / 'stderr').read_bytes()
        expected = b''.join(arg.encode() + b'\0' for arg in args)
        shell.check_result(result, stdout=expected, stderr=b'')
        stock = shell.stock("printf '%s\\0' " + ' '.join(map(shlex.quote, args)))
        self.assertEqual((result.stdout, result.stderr, result.status),
                         (stock.stdout, stock.stderr, stock.returncode))
        shell.exit()
        return result.stdout

    def test_unicode_wrap_edges_keep_whole_graphemes_and_exact_edits(self):
        baseline = None
        for columns, rows, end_row, end_cell, edit_row, edit_cell in EDGES:
            with self.subTest(columns=columns), self.session(f'-{columns}', columns=columns, rows=8) as shell:
                shell._record(boundary_case=dict(kind='unicode-wrap-edge', columns=columns,
                                                 command=COMMAND.encode().hex()))
                shell.paste(COMMAND)
                expect_rows(shell, rows, end_row, end_cell)
                shell.press('Left')  # Before the closing quote.
                shell.press('Left')  # Before Z.
                shell.press('Left')  # Before the emoji; never inside it.
                expect_rows(shell, rows, edit_row, edit_cell)
                # Backspace must delete the entire decomposed e+accent grapheme.
                shell.send(b'\x7f!')
                edited_rows = [row.replace('é', '!') for row in rows]
                expect_rows(shell, edited_rows, edit_row, edit_cell)
                self.untouched(shell)
                actual = self.execute(shell, '12345678界!🙂Z')
                if baseline is None:
                    baseline = actual
                else:
                    self.assertEqual(actual, baseline)

    def test_editing_resize_cycle_preserves_cursor_decomposed_bytes_and_undo(self):
        with self.session(columns=80) as shell:
            shell._record(boundary_case=dict(kind='editing-resize-cycle',
                                             command=COMMAND.encode().hex(),
                                             sizes=[[20, 8], [21, 8], [24, 10], [80, 24]]))
            shell.paste(COMMAND)
            shell.expect_input("record '12345678界é🙂Z'")
            shell.send(b'\x1b[D' * 3)
            shell.expect_input("record '12345678界é🙂Z'", cursor_column=21)
            for columns, height in ((20, 8), (21, 8), (24, 10)):
                shell.resize(columns, height)
                _, rows, _, _, row, cell = next(edge for edge in EDGES if edge[0] == columns)
                expect_rows(shell, rows, row, cell)
                self.untouched(shell)
            shell.resize(80, 24)
            shell.expect_input("record '12345678界é🙂Z'", cursor_column=21)
            shell.type('!')
            shell.expect_input("record '12345678界é!🙂Z'", cursor_column=22)
            shell.press('Undo')
            shell.expect_input("record '12345678界é🙂Z'", cursor_column=21)
            shell.send(b'\x1b/')
            shell.expect_input("record '12345678界é!🙂Z'", cursor_column=22)
            self.execute(shell, '12345678界e\u0301!🙂Z')

    def open_menu(self, shell, worker):
        shell.type(DRAFT)
        shell.send(b'\x1b[D' * len(' tail'))
        shell.expect_input(DRAFT, cursor_column=22)
        shell.press('Tab')
        event = worker.request(shell, 1)
        request = event['request']
        self.assertEqual(bytes(request['line']), DRAFT.encode())
        self.assertEqual(request['cursor'], len(ACTIVE.encode()))
        candidates = [
            dict(start=len(b'record '), end=request['cursor'],
                 insert=list(shlex.quote(value).encode()), label=label,
                 description=description, kind='file')
            for value, label, description in zip((FIRST, SECOND), LABELS, DESCRIPTIONS)
        ]
        response = dict(version=request['version'], id=request['id'], stage='final', outcome='success',
                        text='', error=None, candidates=candidates)
        data = json.dumps(response).encode()
        worker.send(shell, event, len(data).to_bytes(4, 'big') + data, final=True)
        expect_rows(shell, ['❯ ' + DRAFT, 'complete:',
                            '> 界alpha-é🙂  first description with wide 界',
                            '  界beta-é🙂  second description with wide 界'], 0, 22)
        self.untouched(shell)

    def menu(self, shell, columns):
        rows, cursor_row, cell = MENU_INPUT[columns]
        expect_rows(shell, rows + MENU_ROWS[columns], cursor_row, cell)
        self.untouched(shell)

    def no_menu(self, shell):
        markers = ('complete:', '界alpha-', '界beta-', 'description')
        shell.expect_screen(lambda screen: all(not any(marker in row for marker in markers)
                                                for row in screen.display),
                            'completion overlay erased, including clipped labels')

    def test_completion_resize_preserves_selection_and_mid_command_replacement(self):
        with tempfile.TemporaryDirectory(prefix='rzsh-resize-') as tmp:
            with ControlledWorker(Path(tmp)) as worker, self.session(
                    env_override={'RZSH_WORKER': str(worker.executable)}) as shell:
                shell._record(boundary_case=dict(kind='completion-resize-select',
                                                 draft=DRAFT.encode().hex(),
                                                 selection=SECOND.encode().hex()))
                self.open_menu(shell, worker)
                shell.press('Tab')
                self.menu(shell, 80)
                for columns, height in ((20, 8), (24, 10), (80, 24), (20, 8)):
                    shell.resize(columns, height)
                    self.menu(shell, columns)
                self.assertEqual(len(worker.events('request')), 1, 'resize restarted discovery')
                shell.press('Enter')
                expect_rows(shell, ["❯ record '界é🙂 spa", "ce' tail"], 1, 3)
                self.no_menu(shell)
                self.untouched(shell)
                shell.resize(80, 24)
                selected = "record '界é🙂 space' tail"
                shell.expect_input(selected, cursor_column=22)
                shell.press('Undo')
                shell.expect_input(DRAFT, cursor_column=22)
                shell.send(b'\x1b/')
                shell.expect_input(selected, cursor_column=22)
                self.execute(shell, SECOND, 'tail')

    def test_pager_height_changes_preserve_selection_and_exact_argument(self):
        with self.session(columns=80, rows=24) as shell:
            target = "./page-20 team's file"
            for index in range(30):
                name = target if index == 20 else f'page-{index:02}'
                (shell.cwd / name).touch()

            def expect_page(size, selected):
                def matches(screen):
                    rows = [row for row in screen.display
                            if row.startswith(('  ./page-', '> ./page-'))]
                    return len(rows) == size and any(row.startswith(f'> ./page-{selected:02}')
                                                     for row in rows)
                shell.expect_screen(matches, f'{size} candidates, page-{selected:02} selected')
                self.untouched(shell)

            draft = 'record ./page- tail'
            shell.type(draft)
            shell.send(b'\x1b[D' * len(' tail'))
            shell.expect_input(draft, cursor_column=2 + len('record ./page-'))
            shell.press('Tab')
            expect_page(20, 0)
            shell.press('PageDown')
            expect_page(10, 20)
            shell.resize(80, 7)
            expect_page(3, 20)
            shell.resize(80, 4)
            expect_page(1, 20)
            shell.resize(80, 10)
            expect_page(6, 20)
            shell.press('PageDown')
            expect_page(6, 26)
            shell.press('PageUp')
            expect_page(6, 20)
            shell.resize(80, 7)
            expect_page(3, 20)
            shell.press('Enter')
            completed = "record './page-20 team'\\''s file'"
            shell.expect_input(completed + ' tail', cursor_column=2 + len(completed))
            self.execute(shell, target, 'tail')

    def test_filtered_completion_resize_and_cancel_restore_original_cursor(self):
        with tempfile.TemporaryDirectory(prefix='rzsh-resize-') as tmp:
            with ControlledWorker(Path(tmp)) as worker, self.session(
                    env_override={'RZSH_WORKER': str(worker.executable)}) as shell:
                shell._record(boundary_case=dict(kind='completion-resize-cancel',
                                                 draft=DRAFT.encode().hex(),
                                                 filter='界beta'))
                self.open_menu(shell, worker)
                shell.type('界beta')
                for columns, height in ((80, 24), (20, 8), (24, 10), (80, 24), (20, 8)):
                    if columns != shell.screen.columns or height != shell.screen.lines:
                        shell.resize(columns, height)
                    rows, cursor_row, cell = MENU_INPUT[columns]
                    selected_row = MENU_ROWS[columns][-1]
                    expect_rows(shell, rows + ['complete: 界beta', selected_row], cursor_row, cell)
                    self.untouched(shell)
                shell.press('Escape')
                rows, cursor_row, cell = MENU_INPUT[20]
                expect_rows(shell, rows, cursor_row, cell)
                self.no_menu(shell)
                self.assertEqual(len(worker.events('request')), 1)
                shell.type('X')
                expect_rows(shell, ['❯ record 12345678界', 'preX tail'], 1, 4)
                shell.resize(80, 24)
                shell.expect_input('record 12345678界preX tail', cursor_column=23)
                self.execute(shell, '12345678界preX', 'tail')


if __name__ == '__main__':
    unittest.main()
