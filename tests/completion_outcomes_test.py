"""F6a provider outcomes and protocol recovery through the real shell."""
from pathlib import Path
import shlex
import sys
import tempfile
import time
import unittest

from support.session import Session
from worker_test import request


class CompletionOutcomes(unittest.TestCase):
    def shown(self, shell, text):
        shell.expect_screen(lambda s: any(text in row for row in s.display), text)

    def dismiss(self, shell):
        shell.press('Ctrl-G')
        shell.expect_screen(lambda s: all('complete:' not in row for row in s.display),
                            'completion dismissed')

    def executable(self, root, body, name='git'):
        exe = root / name
        exe.write_text('#!/bin/sh\n[ "$1" = status ] && exit 0\n' + body + '\n')
        exe.chmod(0o755)
        return exe

    def test_provider_outcomes_keep_files_and_select_exact_mid_command_argv(self):
        cases = [
            ('empty', 'exit 0', 'No provider matches'),
            ('missing', None, 'Completion tool unavailable'),
            ('failed', "printf '\\033[2JUNTRUSTED_STDERR' >&2; exit 9", 'Provider unavailable or failed'),
            ('oversized', 'exec /usr/bin/yes x', 'Invalid provider data'),
            ('timeout', 'exec /bin/sleep 10', 'provider timed out'),
            ('mixed', "printf 'fallback-provider\\n'", 'fallback-provider'),
        ]
        for name, body, notice in cases:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                if body is not None:
                    self.executable(root, body)
                init = ('export PATH=' + shlex.quote(str(root)) + '\n'
                        'function git { printf "%s\\0" "$@" > observed-argv }\n')
                with Session(self.id() + '-' + name, init=init) as shell:
                    filename = "fallback space'界"
                    (shell.cwd / filename).touch()
                    line, prefix = 'git switch fall tail', 'git switch fall'
                    shell.type(line)
                    shell.press('Home')
                    shell.send(b'\x1b[C' * len(prefix))
                    shell.expect_input(line, cursor_column=len(prefix) + 2)
                    started = time.monotonic()
                    shell.press('Tab')
                    self.shown(shell, notice)
                    self.shown(shell, filename)
                    self.assertLess(time.monotonic() - started, 2)
                    self.assertNotIn(b'UNTRUSTED_STDERR', shell.raw)
                    self.assertEqual(len(shell.events), 1)
                    shell.type(filename)
                    self.shown(shell, '> ' + filename)
                    if name != 'mixed':
                        self.shown(shell, notice)  # Notice survives filtering.
                    shell.press('Enter')
                    staged = "git switch '" + filename.replace("'", "'\\''") + "' tail"
                    # Use screen text here: the filename includes a wide glyph.
                    self.shown(shell, staged)
                    self.assertEqual(len(shell.events), 1, 'selection executed the command')
                    self.assertEqual(shell.submit().status, 0)
                    self.assertEqual((shell.cwd / 'observed-argv').read_bytes(),
                                     b'switch\0' + filename.encode() + b'\0tail\0')

    def test_failed_results_are_not_cached_and_repair_recovers(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.executable(root, 'exit 4')
            with Session(self.id(), init='export PATH=' + shlex.quote(str(root))) as shell:
                (shell.cwd / 'fallback-file').touch()
                shell.type('git switch fall')
                started = time.monotonic()
                shell.press('Tab')
                self.shown(shell, 'Provider unavailable or failed')
                self.dismiss(shell)
                self.executable(root, "printf 'fallback-repaired\\n'")
                shell.press('Tab')
                self.shown(shell, 'fallback-repaired')
                self.assertLess(time.monotonic() - started, .7)
                self.assertTrue(all('Provider unavailable' not in row for row in shell.screen.display))

    def test_cargo_invalid_and_empty_metadata_are_distinct(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for data, outcome in [('garbage', 'invalid_data'), ('{}', 'invalid_data'),
                                  ('{"packages":[]}', 'no_matches'),
                                  ('{"packages":[{"name":3}]}', 'invalid_data')]:
                with self.subTest(data=data):
                    self.executable(root, 'printf %s ' + shlex.quote(data), name='cargo')
                    result = request(root, b'cargo build -p dem', env={'PATH': str(root)})
                    self.assertEqual(result['outcome'], outcome)
                    self.assertEqual(result['candidates'], [])

    def worker(self, root):
        implementation = root / 'worker.py'
        implementation.write_text(r"""import json, pathlib, struct, sys, time
root = pathlib.Path(sys.argv[1])
def write(response):
    data = json.dumps(response).encode()
    frame = struct.pack('>I', len(data)) + data
    for part in (frame[:2], frame[2:4], frame[4:20], frame[20:]):
        sys.stdout.buffer.write(part)
        sys.stdout.buffer.flush()
while True:
    header = sys.stdin.buffer.read(4)
    if len(header) != 4: break
    r = json.loads(sys.stdin.buffer.read(struct.unpack('>I', header)[0]))
    response = dict(version=r['version'], id=r['id'], stage='final', outcome='success',
                    candidates=[], text='', error=None)
    if r['kind'] != 'complete':
        write(response)
        continue
    mode = (root / 'mode').read_text()
    with (root / 'requests').open('a') as log: log.write(str(r['id']) + '\n')
    response['candidates'] = [dict(start=0, end=r['cursor'], insert=list(b'print RECOVERED'),
        label='SAFE_LOCAL', description='fixture local candidate', kind='file')]
    response['stage'] = 'preliminary'
    if mode == 'old':
        write(dict(version=1, id=r['id'], candidates=[], text='', error=None))
        continue
    if mode == 'stale-pre': response['id'] += 100
    if mode == 'range-pre': response['candidates'][0]['end'] = len(r['line']) + 1
    write(response)
    (root / 'preliminary').touch()
    if mode == 'repeat': write(response)
    if mode in ('timeout', 'blocked'):
        while not (root / 'release').exists(): time.sleep(.01)
    if mode == 'oversized':
        sys.stdout.buffer.write(struct.pack('>I', 2 * 1024 * 1024 + 1))
        sys.stdout.buffer.flush()
        break
    if mode == 'truncated':
        sys.stdout.buffer.write(b'\x00\x00\x00\x20{')
        sys.stdout.buffer.flush()
        break
    if mode == 'crash': break
    response['stage'] = 'final'
    if mode == 'stale-final': response['id'] += 100
    if mode == 'range-final': response['candidates'][0]['end'] = len(r['line']) + 1
    write(response)
""")
        worker = root / 'worker'
        worker.write_text('#!/bin/sh\nexec ' + ' '.join(map(shlex.quote,
                          [sys.executable, str(implementation), str(root)])) + '\n')
        worker.chmod(0o755)
        return worker

    def test_frame_failures_keep_only_validated_local_results_and_recover(self):
        cases = [('crash', 'Provider unavailable', True),
                 ('truncated', 'Invalid provider data', True),
                 ('oversized', 'Invalid provider data', True),
                 ('stale-final', 'Invalid provider data', True),
                 ('range-final', 'Invalid provider data', True),
                 ('repeat', 'Invalid provider data', True),
                 ('timeout', 'provider timed out', True),
                 ('stale-pre', 'Invalid provider data', False),
                 ('range-pre', 'Invalid provider data', False),
                 ('old', 'Worker protocol mismatch', False)]
        for mode, notice, fallback in cases:
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / 'mode').write_text(mode)
                worker = self.worker(root)
                with Session(self.id() + '-' + mode,
                             env_override={'RZSH_WORKER': str(worker)}) as shell:
                    shell.type('DRAFT')
                    shell.press('Tab')
                    self.shown(shell, notice)
                    shell.expect_input('DRAFT')
                    if fallback:
                        self.shown(shell, 'SAFE_LOCAL')
                        shell.press('Enter')
                        shell.expect_input('print RECOVERED ')
                        result = shell.submit()
                        self.assertEqual(result.status, 0)
                        shell.expect_output('RECOVERED')
                        shell.type('DRAFT')
                    else:
                        self.assertTrue(all('SAFE_LOCAL' not in row for row in shell.screen.display))
                    (root / 'mode').write_text('healthy')
                    shell.press('Tab')
                    self.shown(shell, 'SAFE_LOCAL')
                    self.assertEqual(len((root / 'requests').read_text().splitlines()), 2)

    def test_cancel_and_edit_drop_preliminary_candidates_and_notice(self):
        for action in ('cancel', 'edit'):
            with self.subTest(action=action), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / 'mode').write_text('blocked')
                worker = self.worker(root)
                with Session(self.id() + '-' + action,
                             env_override={'RZSH_WORKER': str(worker)}) as shell:
                    shell.type('DRAFT')
                    shell.press('Tab')
                    shell.wait(lambda: (root / 'preliminary').exists(), 'preliminary frame emitted')
                    self.shown(shell, 'Completing')
                    if action == 'cancel':
                        shell.send(b'\x07\x1b[D')
                        shell.expect_input('DRAFT', cursor_column=6)
                    else:
                        shell.type('X')
                        shell.expect_input('DRAFTX')
                    (root / 'release').touch()
                    # A new action menu establishes a current screen, not a sleep.
                    shell.send(b'\x1bx')
                    self.shown(shell, 'actions:')
                    self.assertTrue(all('SAFE_LOCAL' not in row and 'timed out' not in row
                                        for row in shell.screen.display))
                    self.assertEqual(len(shell.events), 1)
                    self.dismiss(shell)
                    shell.press('Tab')
                    self.shown(shell, 'SAFE_LOCAL')
                    self.assertEqual(len((root / 'requests').read_text().splitlines()), 2)


if __name__ == '__main__':
    unittest.main()
