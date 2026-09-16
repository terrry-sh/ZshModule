"""Completion refresh through real editor input and process boundaries."""
from pathlib import Path
import shlex
import sys
import tempfile
import time
import unittest

from support.session import Session


class CompletionRefresh(unittest.TestCase):
    def menu(self, shell, text):
        shell.expect_screen(lambda s: any(text in row for row in s.display), text)

    def dismiss(self, shell):
        shell.press('Ctrl-G')
        shell.expect_screen(lambda s: all('complete:' not in row for row in s.display),
                            'completion dismissed')

    def test_picker_refresh_replaces_cached_files_and_preserves_argument_bytes(self):
        init = "function record { printf '%s\\0' \"$@\" > observed-argv }\n"
        with Session(self.id(), init=init) as shell:
            result = shell.capture('rzsh-config bindings')
            self.assertIn(b'complete-refresh [] (editing)', result.stdout)
            (shell.cwd / 'refresh-old').touch()
            line = 'record ./refresh- tail'
            prefix = 'record ./refresh-'
            shell.type(line)
            shell.press('Home')
            shell.send(b'\x1b[C' * len(prefix))
            shell.expect_input(line, cursor_column=len(prefix) + 2)
            started = time.monotonic()
            shell.press('Tab')
            self.menu(shell, 'refresh-old')
            self.dismiss(shell)
            (shell.cwd / 'refresh-new').touch()
            shell.press('Tab')
            self.menu(shell, 'refresh-old')
            self.assertTrue(all('refresh-new' not in row for row in shell.screen.display))
            # Assert that this exercised the real 750 ms cache interval.
            self.assertLess(time.monotonic() - started, .65)
            self.dismiss(shell)
            sequence = shell.events[-1][0]
            shell.send(b'\x1bxcomplete-refresh')
            self.menu(shell, 'actions: complete-refresh')
            shell.press('Enter')
            self.menu(shell, 'refresh-new')
            self.assertLess(time.monotonic() - started, .7)
            shell.expect_input(line, cursor_column=len(prefix) + 2)
            self.assertEqual(shell.events[-1][0], sequence)
            # Ordinary completion now sees the replacement cache value.
            self.dismiss(shell)
            shell.press('Tab')
            self.menu(shell, 'refresh-new')
            shell.type('refresh-new')
            shell.press('Enter')
            shell.expect_input('record ./refresh-new tail', cursor_column=22)
            self.assertEqual(shell.events[-1][0], sequence)
            self.assertEqual(shell.submit().status, 0)
            self.assertEqual((shell.cwd / 'observed-argv').read_bytes(),
                             b'./refresh-new\0tail\0')

    def controlled_worker(self, root):
        implementation = root / 'worker.py'
        implementation.write_text('''import json, pathlib, struct, sys, time
root = pathlib.Path(sys.argv[1])
while True:
    header = sys.stdin.buffer.read(4)
    if len(header) != 4: break
    request = json.loads(sys.stdin.buffer.read(struct.unpack('>I', header)[0]))
    candidates = []
    if request['kind'] == 'complete':
        value = (root / 'value').read_text() if (root / 'value').exists() else 'FRESH'
        with (root / 'requests').open('a') as log:
            log.write(str(request['id']) + '\\n')
        if not (root / 'release').exists():
            # A deliberately blocked external provider. The driver waits for
            # the request log; this delay does not synchronize the assertion.
            while not (root / 'release').exists(): time.sleep(.01)
        candidates = [dict(start=0, end=request['cursor'], insert=list(value.encode()),
                           label=value, description='', kind='command')]
    response = dict(stage="final", outcome="success", version=request['version'], id=request['id'],
                    candidates=candidates, text='', error=None)
    data = json.dumps(response).encode()
    sys.stdout.buffer.write(struct.pack('>I', len(data)) + data)
    sys.stdout.buffer.flush()
''')
        worker = root / 'worker'
        worker.write_text('#!/bin/sh\nexec ' + ' '.join(map(shlex.quote,
                          [sys.executable, str(implementation), str(root)])) + '\n')
        worker.chmod(0o755)
        return worker

    def test_cancelled_refresh_does_not_restore_the_old_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            worker = self.controlled_worker(root)
            (root / 'release').touch()
            (root / 'value').write_text('OLD')
            config = 'suggestions=false\n[keybindings]\nalt-o="complete-refresh"\n'
            with Session(self.id(), config=config,
                         env_override={'RZSH_WORKER': str(worker)}) as shell:
                shell.type('DRAFT')
                shell.press('Tab')
                self.menu(shell, '> OLD')
                started = time.monotonic()
                self.dismiss(shell)
                (root / 'release').unlink()
                (root / 'value').write_text('FRESH')
                shell.send(b'\x1bo')
                shell.wait(lambda: len((root / 'requests').read_text().splitlines()) == 2,
                           'refresh bypassed the old cache')
                shell.send(b'\x07\x1b[D')
                shell.expect_input('DRAFT', cursor_column=6)
                shell.press('Right')
                shell.expect_input('DRAFT')
                (root / 'release').touch()
                shell.press('Tab')
                self.menu(shell, '> FRESH')
                self.assertEqual(len((root / 'requests').read_text().splitlines()), 3)
                self.assertLess(time.monotonic() - started, .7)

    def test_refresh_binding_cancellation_edit_and_deadline_recover(self):
        for interruption in ('dismiss', 'edit', 'timeout'):
            with self.subTest(interruption=interruption), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                worker = self.controlled_worker(root)
                config = 'suggestions=false\n[keybindings]\nalt-o="complete-refresh"\n'
                with Session(self.id() + '-' + interruption, config=config,
                             env_override={'RZSH_WORKER': str(worker)}) as shell:
                    shell.type('DRAFT')
                    shell.send(b'\x1bo')
                    shell.wait(lambda: (root / 'requests').exists(), 'refresh reached worker')
                    if interruption == 'dismiss':
                        shell.press('Ctrl-G')
                        # Changed cursor establishes that the dismissal input
                        # has been processed before releasing the provider.
                        shell.press('Left')
                        shell.expect_input('DRAFT', cursor_column=6)
                    elif interruption == 'edit':
                        shell.type('X')
                        shell.expect_input('DRAFTX')
                    else:
                        self.menu(shell, 'provider timed out')
                        shell.expect_input('DRAFT')
                    (root / 'release').touch()
                    shell.send(b'\x1bo')
                    self.menu(shell, 'FRESH')
                    ids = list(map(int, (root / 'requests').read_text().splitlines()))
                    self.assertEqual(len(ids), 2)
                    self.assertGreater(ids[1], ids[0])
                    self.assertEqual(len(shell.events), 1, 'refresh submitted a command')
                    shell.press('Enter')
                    # A mid-word replacement keeps the trailing byte and does
                    # not add a space; only end-of-input completion adds one.
                    expected = 'FRESHT' if interruption == 'dismiss' else 'FRESH '
                    shell.expect_input(expected, cursor_column=7 if interruption == 'dismiss' else 8)
                    shell.press('Ctrl-C')
                    shell.expect_input('')
                    result = shell.capture('print REFRESH_RECOVERED')
                    shell.check_result(result, stdout=b'REFRESH_RECOVERED\n', stderr=b'')


if __name__ == '__main__':
    unittest.main()
