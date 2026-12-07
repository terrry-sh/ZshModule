"""F7a: prompt-observed visits, safe staged cd, persistence and cancellation."""
import fcntl
import json
import os
from pathlib import Path
import shlex
import stat
import tempfile
import unicodedata
import unittest

from wcwidth import wcswidth

from support.session import Session


CONFIG = 'suggestions=false\nrecord_directories=true\n[keybindings]\nalt-d="recent-directory"\n'
INIT = r'''
function _f7_pwd { print -rn -- "$PWD" > "$RZSH_CONFIG_DIR/pwd" }
precmd_functions+=(_f7_pwd)
function _f7_changed { printf '%s\0' "$PWD" >> "$RZSH_CONFIG_DIR/changed" }
chpwd_functions+=(_f7_changed)
function warp { builtin cd -- "$1" }
function cd { print SHADOW_CD > "$RZSH_CONFIG_DIR/SHADOW"; builtin cd "$@" }
'''


def quote(path):
    data = os.fsencode(path)
    if all(byte in b"abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_./-:@%+=,"
           for byte in data):
        return data.decode()
    return "'" + data.decode().replace("'", "'\\''") + "'"


class RecentDirectories(unittest.TestCase):
    def session(self, suffix='', config=CONFIG, env=None):
        return Session(self.id() + suffix, config=config, init=INIT, columns=220,
                       env_override=env)

    def pwd(self, shell):
        return (shell.root / 'config/rzsh/pwd').read_bytes()

    def hooks(self, shell):
        path = shell.root / 'config/rzsh/changed'
        return path.read_bytes() if path.exists() else b''

    def state(self, shell, shared=None):
        return (shared if shared else shell.root / 'state/rzsh') / 'recent-directories.json'

    def paths(self, shell, shared=None):
        path = self.state(shell, shared)
        if not path.exists():
            return []
        store = json.loads(path.read_text())
        self.assertEqual(store['version'], 1)
        return [bytes(value) for value in store['paths']]

    def shown(self, shell, text):
        shell.expect_screen(lambda screen: any(text in row for row in screen.display), text)

    def execute(self, shell, source, *, status=0):
        result = shell.capture(source)
        shell.check_result(result, status=status)
        self.ready(shell)
        return result

    def ready(self, shell):
        # Completion events precede prompt observation. A fresh editor redraw
        # proves the optional store update finished before inspecting its bytes.
        offset = len(shell.raw)
        shell.send(b'\x0c')
        shell.wait(lambda: b'\x1b[2J' in shell.raw[offset:],
                   'new prompt redraw after directory observation')
        self.input(shell, '')

    def open(self, shell):
        shell.send(b'\x1bd')
        self.shown(shell, 'directories:')

    def closed(self, shell):
        shell.expect_screen(lambda screen: all('directories:' not in row
                                                for row in screen.display),
                            'recent-directory picker erased')
        self.input(shell, '')

    def input(self, shell, text, *, cursor=None):
        normalized = unicodedata.normalize('NFC', text)
        shell.expect_input(normalized, cursor_column=cursor if cursor is not None
                           else wcswidth('❯ ' + normalized))

    def test_opt_in_records_actual_prompt_pwd_not_commands_and_disable_preserves_state(self):
        with self.session(config='suggestions=false\n') as shell:
            initial = self.pwd(shell)
            self.assertFalse(self.state(shell).exists())
            (shell.root / 'config/rzsh/config.toml').write_text(CONFIG)
            self.execute(shell, 'rzsh-config reload')
            self.assertEqual(self.paths(shell), [initial])
            first, second, third = [shell.cwd / name for name in ('first', 'second', 'third')]
            for path in (first, second, third):
                path.mkdir()
            self.execute(shell, 'builtin cd -- ' + shlex.quote(str(first)))
            self.assertEqual(self.paths(shell)[:2], [os.fsencode(first), initial])
            before = self.paths(shell)
            self.execute(shell, 'builtin cd -- ' + shlex.quote(str(shell.cwd / 'never-visited')),
                         status=1)
            self.assertEqual(self.paths(shell), before)
            self.execute(shell, 'warp ' + shlex.quote(str(second)))
            self.assertEqual(self.paths(shell)[:3], [os.fsencode(second), os.fsencode(first), initial])
            self.execute(shell, 'builtin cd -- ' + shlex.quote(str(first)))
            self.assertEqual(self.paths(shell)[0], os.fsencode(first))
            self.assertEqual(self.paths(shell).count(os.fsencode(first)), 1)
            self.assertEqual(stat.S_IMODE(self.state(shell).stat().st_mode), 0o600)
            before = self.paths(shell)
            self.execute(shell, 'print NO_DIRECTORY_CHANGE')
            self.assertEqual(self.paths(shell), before, 'same-PWD prompt changed recency')
            (shell.root / 'config/rzsh/config.toml').write_text(CONFIG.replace('=true', '=false'))
            self.execute(shell, 'rzsh-config reload')
            self.execute(shell, 'warp ' + shlex.quote(str(third)))
            self.assertEqual(self.paths(shell), before)
            result = self.execute(shell, 'rzsh-config directories list')
            self.assertEqual([bytes(p) for p in json.loads(result.stdout)['paths']], before)
            self.execute(shell, 'rzsh-config directories clear')
            self.assertEqual(self.paths(shell), [])
            self.execute(shell, ':')
            self.assertEqual(self.paths(shell), [])
            shell.exit()

    def test_two_shells_merge_concurrent_visits_and_restart_keeps_paths(self):
        with tempfile.TemporaryDirectory(prefix='rzsh-shared-directories-') as tmp:
            shared = Path(tmp) / 'state'
            env = {'RZSH_STATE_DIR': str(shared)}
            targets = [Path(tmp) / name for name in ('visit-from-a', 'visit-from-b')]
            for target in targets:
                target.mkdir()
            with self.session('-a', env=env) as a, self.session('-b', env=env) as b:
                a.type('builtin cd -- ' + shlex.quote(str(targets[0])))
                b.type('warp ' + shlex.quote(str(targets[1])))
                pa, pb = a.start_command(), b.start_command()
                a.check_result(a.finish_command(pa))
                b.check_result(b.finish_command(pb))
                self.ready(a)
                self.ready(b)
                paths = self.paths(a, shared)
                self.assertEqual(set(paths[:2]), set(map(os.fsencode, targets)))
                self.assertEqual(len(paths), len(set(paths)))
                a.exit()
                b.exit()
            before = (shared / 'recent-directories.json').read_bytes()
            with self.session('-restart', config=CONFIG.replace('=true', '=false'), env=env) as shell:
                self.assertEqual(self.paths(shell, shared)[:2], paths[:2])
                pwd, hooks, sequence = self.pwd(shell), self.hooks(shell), shell.events[-1][0]
                self.open(shell)
                shell.type('visit-from-a')
                self.shown(shell, '> ' + str(targets[0]))
                shell.press('Escape')
                self.closed(shell)
                self.assertEqual((self.pwd(shell), self.hooks(shell), shell.events[-1][0]),
                                 (pwd, hooks, sequence))
                self.assertEqual((shared / 'recent-directories.json').read_bytes(), before)
                shell.exit()

    def test_selection_stages_quoted_cd_and_only_submission_changes_pwd(self):
        names = ['plain-visit', "visit space'界e\u0301", 'visit $(touch UNINTENDED)',
                 'logical-link', 'removed-visit']
        for index, name in enumerate(names):
            with self.subTest(name=name), self.session(f'-{index}') as shell:
                origin = self.pwd(shell)
                target = shell.cwd / name
                if name == 'logical-link':
                    physical = shell.cwd / 'physical'
                    physical.mkdir()
                    target.symlink_to(physical, target_is_directory=True)
                else:
                    target.mkdir()
                self.execute(shell, 'warp ' + shlex.quote(str(target)))
                self.assertEqual(self.pwd(shell), os.fsencode(target), 'logical PWD was canonicalized')
                self.execute(shell, 'builtin cd -- ' + shlex.quote(os.fsdecode(origin)))
                if name == 'removed-visit':
                    target.rmdir()
                before = self.hooks(shell)
                sequence = shell.events[-1][0]
                self.open(shell)
                shell.type(name.split()[0])
                self.shown(shell, '> ' + unicodedata.normalize('NFC', str(target)))
                self.assertEqual(self.pwd(shell), origin)
                shell.press('Escape')
                self.closed(shell)
                self.assertEqual((self.pwd(shell), self.hooks(shell), shell.events[-1][0]),
                                 (origin, before, sequence))
                self.open(shell)
                # Query plus Enter in one write checks coalesced filtering before acceptance.
                shell.send(name.split()[0].encode() + b'\r')
                staged = 'builtin cd -- ' + quote(target)
                self.input(shell, staged)
                self.assertEqual((self.pwd(shell), self.hooks(shell), shell.events[-1][0]),
                                 (origin, before, sequence), 'selection executed cd')
                shell.press('Undo')
                self.input(shell, '')
                shell.send(b'\x1b/')
                self.input(shell, staged)
                result = shell.submit()
                expected = 1 if name == 'removed-visit' else 0
                shell.check_result(result, status=expected)
                stock = shell.stock(staged + '; code=$?; print -rn -- "$PWD"; exit $code')
                self.assertEqual(result.status, stock.returncode)
                self.assertEqual(self.pwd(shell), stock.stdout)
                self.assertEqual(self.pwd(shell), origin if expected else os.fsencode(target))
                self.assertEqual(self.hooks(shell), before if expected
                                 else before + os.fsencode(target) + b'\0')
                self.assertFalse((shell.root / 'config/rzsh/SHADOW').exists())
                self.assertFalse((shell.cwd / 'UNINTENDED').exists())
                self.execute(shell, 'print RECOVERED')
                shell.exit()

    def test_nonempty_draft_is_untouched_and_action_has_no_default_key(self):
        with self.session() as shell:
            result = self.execute(shell, 'rzsh-config bindings; rzsh-config help')
            self.assertIn(b'recent-directory [alt-d] (editing)', result.stdout)
            self.assertIn(b'record_directories=true', result.stdout)
            draft = 'print KEPT界'
            shell.type(draft)
            shell.press('Left')
            cursor = wcswidth('❯ print KEPT')
            self.input(shell, draft, cursor=cursor)
            sequence, pwd = shell.events[-1][0], self.pwd(shell)
            shell.send(b'\x1bd')
            self.shown(shell, 'starts from an empty primary prompt')
            self.input(shell, draft, cursor=cursor)
            self.assertEqual((shell.events[-1][0], self.pwd(shell)), (sequence, pwd))
            shell.type('X')
            self.input(shell, 'print KEPTX界', cursor=cursor + 1)
            shell.check_result(shell.submit())
            shell.expect_output('KEPTX界')
            shell.exit()
        with self.session('-default', config='suggestions=false\n') as shell:
            result = self.execute(shell, 'rzsh-config bindings')
            self.assertIn(b'recent-directory [] (editing)', result.stdout)
            sequence = shell.events[-1][0]
            shell.send(b'\x1bxrecent-directory\r')
            self.shown(shell, 'directories:')
            self.shown(shell, 'No matching recent directories')
            shell.press('Enter')
            self.closed(shell)
            self.assertEqual(shell.events[-1][0], sequence)
            shell.exit()

    def test_500_recorded_paths_are_searchable_without_path_validation_or_execution(self):
        with tempfile.TemporaryDirectory(prefix='rzsh-directory-fixture-') as tmp:
            state = Path(tmp)
            paths = [f'/not-required-to-exist/visit-{i:04d}'.encode() for i in range(500)]
            (state / 'recent-directories.json').write_text(json.dumps(
                dict(version=1, paths=[list(p) for p in paths])))
            with self.session(config=CONFIG.replace('=true', '=false'),
                              env={'RZSH_STATE_DIR': str(state)}) as shell:
                sequence, pwd = shell.events[-1][0], self.pwd(shell)
                self.open(shell)
                self.shown(shell, '> ' + paths[0].decode())
                shell.send(b'visit-0499\r')
                self.input(shell, 'builtin cd -- ' + paths[-1].decode())
                self.assertEqual((shell.events[-1][0], self.pwd(shell)), (sequence, pwd))
                shell.press('Undo')
                self.input(shell, '')
                self.open(shell)
                shell.type('ABSENT_DIRECTORY_9384')
                self.shown(shell, 'No matching recent directories')
                shell.press('Enter')
                self.closed(shell)
                self.assertEqual((shell.events[-1][0], self.pwd(shell)), (sequence, pwd))
                self.assertEqual(self.paths(shell, state), paths)
                shell.exit()

    def test_optional_recording_failure_lock_contention_and_bad_state_do_not_block_prompt(self):
        with tempfile.TemporaryDirectory(prefix='rzsh-directory-errors-') as tmp:
            state = Path(tmp)
            data = state / 'recent-directories.json'
            data.write_bytes(b'malformed user state')
            with self.session(env={'RZSH_STATE_DIR': str(state)}) as shell:
                self.assertEqual(data.read_bytes(), b'malformed user state')
                shell.send(b'\x1bd')
                self.shown(shell, 'Recent directories unavailable:')
                self.input(shell, '')
                self.execute(shell, 'print HEALTHY')
                self.assertEqual(data.read_bytes(), b'malformed user state')
                data.write_text(json.dumps(dict(version=1, paths=[])))
                first, second = shell.cwd / 'first', shell.cwd / 'second'
                first.mkdir()
                second.mkdir()
                with (state / 'recent-directories.lock').open('a') as held:
                    fcntl.flock(held, fcntl.LOCK_EX)
                    self.execute(shell, 'warp ' + shlex.quote(str(first)))
                    self.assertEqual(self.paths(shell, state), [])
                self.execute(shell, ':')  # Same actual PWD is retried after optional failure.
                self.assertEqual(self.paths(shell, state), [os.fsencode(first)])
                data.unlink()
                os.mkfifo(data)
                self.execute(shell, 'warp ' + shlex.quote(str(second)))
                self.assertTrue(stat.S_ISFIFO(data.stat().st_mode))
                shell.send(b'\x1bd')
                self.shown(shell, 'Recent directories unavailable:')
                self.execute(shell, 'print STILL_HEALTHY')
                shell.exit()


if __name__ == '__main__':
    unittest.main()
