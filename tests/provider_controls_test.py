"""F6b: real-provider sentinels, request/cache policy and last-good reloads."""
import json
import os
from pathlib import Path
import shlex
import signal
import struct
import subprocess
import sys
import tempfile
import termios
import time
import unittest

from support.controlled_worker import ControlledWorker
from support.session import Session
from worker_test import ROOT, WORKER, PROTOCOL, request
from wcwidth import wcswidth


ALL = ['git', 'cargo', 'rustup', 'brew', 'ssh']
CASES = [('git', b'git switch sen', 'sentinel-git'),
         ('cargo', b'cargo build -p sen', 'sentinel-cargo'),
         ('rustup', b'rustup target add sen', 'sentinel-rustup'),
         ('brew', b'brew uninstall sen', 'sentinel-brew')]
INIT = '''
print -r -- "$TTY" > tty-path
function TRAPUSR1 {
    rzsh-config reload > reload-output 2> reload-error
    local code=$?
    print -r -- "RELOAD_DONE:$code"
    return 0
}
'''

PROXY = r'''
import json, os, pathlib, struct, subprocess, sys
events = pathlib.Path(sys.argv[2])
worker = subprocess.Popen([sys.argv[1], '--internal-worker'], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
def event(**values):
    with events.open('a') as log: log.write(json.dumps(values) + '\n')
while True:
    header = sys.stdin.buffer.read(4)
    if len(header) != 4: break
    body = sys.stdin.buffer.read(struct.unpack('>I', header)[0])
    r = json.loads(body)
    details = dict(kind=r['kind'], id=r['id'], line=r['line'],
                   disabled=r['disabled_completion_providers'])
    event(phase='request', **details)
    worker.stdin.write(header + body)
    worker.stdin.flush()
    while True:
        h = worker.stdout.read(4)
        if len(h) != 4: raise SystemExit('real worker closed before final frame')
        data = worker.stdout.read(struct.unpack('>I', h)[0])
        response = json.loads(data)
        sys.stdout.buffer.write(h + data)
        sys.stdout.buffer.flush()
        if response['stage'] == 'final':
            event(phase='final', outcome=response['outcome'], **details)
            break
worker.stdin.close()
worker.wait()
'''


class ProviderControls(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='rzsh-providers-')
        self.root = Path(self.temp.name)
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        self.env = dict(os.environ, PATH=str(self.bin) + ':/usr/bin:/bin')
        self.git()
        metadata = json.dumps({'packages': [{'name': 'sentinel-cargo', 'features': {}, 'targets': []}]})
        self.executable('cargo', "printf '%s\\n' " + shlex.quote(metadata))
        self.executable('rustup', "printf 'sentinel-rustup (installed)\\n'")
        self.executable('brew', "printf 'sentinel-brew\\n'")
        self.executable('ssh', "printf 'SHOULD_NOT_INVOKE_SSH\\n'")
        implementation = self.root / 'proxy.py'
        implementation.write_text(PROXY)
        self.proxy = self.root / 'proxy'
        self.proxy.write_text('#!/bin/sh\nexec ' + ' '.join(map(shlex.quote,
                              [sys.executable, str(implementation), str(WORKER),
                               str(self.root / 'events')])) + '\n')
        self.proxy.chmod(0o755)

    def tearDown(self):
        self.temp.cleanup()

    def executable(self, name, body):
        log = self.root / (name + '.log')
        exe = self.bin / name
        exe.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> ' + shlex.quote(str(log))
                       + '\n' + body + '\n')
        exe.chmod(0o755)
        return exe

    def git(self, value='sentinel-git'):
        exe = self.executable('git', 'printf "%s\\n" ' + shlex.quote(value))
        text = exe.read_text()
        # Prompt discovery is intentionally not a completion provider.
        exe.write_text('#!/bin/sh\nif [ "$1" = status ]; then printf "status\\n" >> '
                       + shlex.quote(str(self.root / 'git-prompt.log')) + '; exit 0; fi\n'
                       + text.split('\n', 1)[1])

    def calls(self, provider):
        path = self.root / (provider + '.log')
        return path.read_text().splitlines() if path.exists() else []

    def events(self, phase='request', kind='complete'):
        path = self.root / 'events'
        if not path.exists():
            return []
        events = [json.loads(line) for line in path.read_bytes().split(b'\n')[:-1]]
        return [event for event in events if event['phase'] == phase and event['kind'] == kind]

    def session(self, config=None, suffix='', extra_init=''):
        return Session(self.id() + suffix, config=config or self.config(),
                       init=INIT + extra_init,
                       env_override={'PATH': self.env['PATH'], 'RZSH_WORKER': str(self.proxy)})

    def config(self, disabled=(), suggestions=False, completions=True):
        return ('suggestions=' + str(suggestions).lower() + '\n'
                'completions=' + str(completions).lower() + '\n'
                'disabled_completion_providers=' + json.dumps(list(disabled)) + '\n'
                '[keybindings]\nalt-o="complete-refresh"\n')

    def reload(self, shell, text, status=0):
        shell._record(config_reload=text, expected_status=status)
        (shell.root / 'config/rzsh/config.toml').write_text(text)
        offset = len(shell.raw)
        shell._record(signal='SIGUSR1', pid=shell.pid)
        os.kill(shell.pid, signal.SIGUSR1)
        marker = f'RELOAD_DONE:{status}\r\n'.encode()
        shell.wait(lambda: marker in shell.raw[offset:], f'live config reload status {status}')
        slave = os.open((shell.cwd / 'tty-path').read_text().strip(),
                        os.O_RDONLY | os.O_NOCTTY | os.O_NONBLOCK)
        try:
            shell.wait(lambda: not termios.tcgetattr(slave)[3]
                       & (termios.ICANON | termios.ECHO | termios.ISIG),
                       'editor modes restored after reload trap')
        finally:
            os.close(slave)
        self.assertEqual(len(shell.events), 1, 'reload submitted a command')

    def shown(self, shell, text):
        shell.expect_screen(lambda screen: any(text in row for row in screen.display), text)

    def dismiss(self, shell, draft):
        shell.press('Ctrl-G')
        shell.expect_screen(lambda screen: all('complete:' not in row for row in screen.display),
                            'completion menu dismissed')
        shell.expect_input(draft)

    def final(self, shell, number):
        shell.wait(lambda: len(self.events('final')) >= number,
                   f'real worker final completion response {number}')
        event = self.events('final')[number - 1]
        shell._record(real_worker_event=event)
        return event

    def test_disabled_external_providers_never_start_and_others_still_work(self):
        (self.root / 'sentinel-file').touch()
        for index, (provider, line, label) in enumerate(CASES):
            with self.subTest(provider=provider):
                enabled = request(self.root, line, env=self.env)
                self.assertIn(label, [c['label'] for c in enabled['candidates']])
                before = self.calls(provider)
                self.assertTrue(before, 'enabled control never invoked its sentinel')
                disabled = request(self.root, line, env=self.env, disabled_providers=[provider])
                self.assertNotIn(label, [c['label'] for c in disabled['candidates']])
                self.assertEqual(self.calls(provider), before)
                self.assertIn(disabled['outcome'], ('success', 'no_matches'))
                if provider != 'cargo':  # Package metadata values do not accept file candidates.
                    self.assertIn('sentinel-file', [c['label'] for c in disabled['candidates']])
                other, other_line, other_label = CASES[(index + 1) % len(CASES)]
                result = request(self.root, other_line, env=self.env, disabled_providers=[provider])
                self.assertIn(other_label, [c['label'] for c in result['candidates']])
                self.assertTrue(self.calls(other))
        for line, label in [(b'git sw', 'switch'), (b'cargo --re', '--release'),
                            (b'rustup tar', 'target'), (b'brew ins', 'install')]:
            result = request(self.root, line, env=self.env, disabled_providers=ALL)
            self.assertNotIn(label, [c['label'] for c in result['candidates']])

    def test_ssh_disable_skips_config_reads_and_keeps_shell_and_files(self):
        home = self.root / 'home'
        (home / '.ssh').mkdir(parents=True)
        config = home / '.ssh/config'
        config.write_text('Host sentinel-ssh\n  HostName localhost\n')
        enabled = request(self.root, b'ssh sen', home=home, env=self.env)
        self.assertIn('sentinel-ssh', [c['label'] for c in enabled['candidates']])
        config.unlink()
        os.mkfifo(config)  # Accidental alias discovery now blocks rather than looking empty.
        disabled = request(self.root, b'ssh sen', home=home, env=self.env,
                           disabled_providers=['ssh'])
        self.assertEqual(disabled['candidates'], [])
        self.assertEqual(self.calls('ssh'), [])
        (self.root / 'sentinel-file').touch()
        for line, label in [(b'cat sentinel-', 'sentinel-file'),
                            (b'custom-', 'custom-func'), (b'echo $F', '$FOO')]:
            result = request(self.root, line, env=self.env, disabled_providers=ALL)
            self.assertIn(label, [c['label'] for c in result['candidates']])

    def test_invalid_or_old_requests_fail_before_any_discovery(self):
        base = dict(version=PROTOCOL, id=7, kind='git', cwd=list(os.fsencode(self.root)),
                    line=[], cursor=0, commands=[], variables=[], path=[], home=[],
                    disabled_completion_providers=[])
        cases = [(2, None, 'protocol_mismatch'), (PROTOCOL, None, 'invalid_data'),
                 (PROTOCOL, ['gti'], 'invalid_data'),
                 (PROTOCOL, ['git', 'git'], 'invalid_data')]
        for version, policy, outcome in cases:
            with self.subTest(version=version, policy=policy):
                value = dict(base, version=version)
                if policy is None:
                    del value['disabled_completion_providers']
                else:
                    value['disabled_completion_providers'] = policy
                data = json.dumps(value).encode()
                result = subprocess.run([str(WORKER), '--internal-worker'], input=struct.pack('>I', len(data)) + data,
                                        env=self.env, capture_output=True, timeout=3)
                self.assertEqual(result.returncode, 0)
                size = struct.unpack('>I', result.stdout[:4])[0]
                self.assertEqual(len(result.stdout), size + 4)
                response = json.loads(result.stdout[4:])
                self.assertEqual((response['version'], response['id'], response['stage'],
                                  response['outcome'], response['candidates']),
                                 (PROTOCOL, 7, 'final', outcome, []))
        self.assertTrue(all(not self.calls(provider) for provider in ALL))
        self.assertFalse((self.root / 'git-prompt.log').exists())

    def test_automatic_suggestion_requests_cannot_start_disabled_providers(self):
        for provider, line, _ in CASES + [('ssh', b'ssh sen', 'sentinel-ssh')]:
            # Each session has no history match and the driver never presses Tab.
            with self.subTest(provider=provider), self.session(
                    self.config([provider], suggestions=True), '-' + provider) as shell:
                before = len(self.events('final'))
                calls = self.calls(provider)
                if provider == 'ssh':
                    directory = shell.root / 'home/.ssh'
                    directory.mkdir()
                    os.mkfifo(directory / 'config')
                shell.type(line.decode())
                event = self.final(shell, before + 1)
                self.assertEqual(bytes(event['line']), line)
                self.assertEqual(event['disabled'], [provider])
                self.assertEqual(self.calls(provider), calls)
                shell.expect_input(line.decode())
                self.assertEqual(len(shell.events), 1)
                shell.press('Ctrl-C')
                shell.expect_input('')
                shell.check_result(shell.capture('print SUGGEST_RECOVERED'),
                                   stdout=b'SUGGEST_RECOVERED\n', stderr=b'')
                shell.exit()

    def test_disabled_providers_keep_quoted_local_selection_and_effective_help(self):
        # Exercise the separate prompt request directly. An editor's best-effort
        # startup prompt request may be cancelled or hit its one-second deadline;
        # that is not a readiness contract for interactive completion.
        prompt = request(self.root, b'', kind='git', env=self.env,
                         disabled_providers=ALL)
        self.assertEqual(prompt['outcome'], 'success')
        self.assertTrue((self.root / 'git-prompt.log').exists())
        self.assertTrue(all(not self.calls(provider) for provider in ALL))
        init = 'function git { printf "%s\\0" "$@" > ../stdout 2> ../stderr }\n'
        with self.session(self.config(ALL), extra_init=init) as shell:
            shell._record(independent_git_prompt=prompt)
            name = "sentinel space'界"
            (shell.cwd / name).touch()
            draft = 'git switch sen tail'
            prefix = 'git switch sen'
            shell.type(draft)
            shell.send(b'\x1b[D' * len(' tail'))
            shell.expect_input(draft, cursor_column=len(prefix) + 2)
            shell.press('Tab')
            self.shown(shell, name)
            event = self.final(shell, 1)
            self.assertEqual(event['disabled'], ALL)
            shell.press('Enter')
            quoted = "'" + name.replace("'", "'\\''") + "'"
            shell.expect_input('git switch ' + quoted + ' tail',
                               cursor_column=wcswidth('❯ git switch ' + quoted))
            self.assertEqual(len(shell.events), 1)
            result = shell.submit()
            result.stdout = (shell.root / 'stdout').read_bytes()
            result.stderr = (shell.root / 'stderr').read_bytes()
            shell.check_result(result, stdout=b'switch\0' + name.encode() + b'\0tail\0', stderr=b'')
            self.assertTrue(all(not self.calls(provider) for provider in ALL))
            self.assertTrue((self.root / 'git-prompt.log').exists())
            shell.exit()
        with self.session(self.config(completions=False), suffix='-global-off') as shell:
            result = shell.capture('rzsh-config help')
            for provider in ['shell/files'] + ALL:
                self.assertIn(f'  {provider}: disabled (completions=false)'.encode(), result.stdout)
            shell.check_result(result, stderr=b'')
            shell.exit()

    def test_live_reload_retires_cached_results_and_keeps_last_good_policy(self):
        draft = 'git switch sen'
        with self.session() as shell:
            (shell.cwd / 'sentinel-file').touch()
            shell.type(draft)
            shell.press('Tab')
            self.shown(shell, 'sentinel-git')
            self.final(shell, 1)
            started = time.monotonic()
            self.dismiss(shell, draft)
            shell.press('Tab')
            self.shown(shell, 'sentinel-git')
            self.assertEqual(len(self.events()), 1, 'control did not exercise the cache')
            calls = self.calls('git')
            self.reload(shell, self.config(['git']))
            shell.expect_input(draft)
            shell.expect_screen(lambda screen: all('sentinel-git' not in row for row in screen.display),
                                'old provider menu retired on reload')
            shell.press('Tab')
            event = self.final(shell, 2)
            self.shown(shell, 'sentinel-file')
            self.assertEqual(event['disabled'], ['git'])
            self.assertEqual(self.calls('git'), calls)
            self.assertLess(time.monotonic() - started, .7, 'did not exercise the old cache window')
            for invalid in ['disabled_completion_providers=["gti"]\n',
                            'disabled_completion_providers=["git","git"]\n',
                            'disabled_completion_providers=true\n']:
                self.reload(shell, invalid, status=1)
                self.dismiss(shell, draft)
                number = len(self.events()) + 1
                shell.send(b'\x1bo')  # Explicit refresh proves last-good request propagation.
                event = self.final(shell, number)
                self.assertEqual(event['disabled'], ['git'])
                self.assertEqual(self.calls('git'), calls)
                self.shown(shell, 'sentinel-file')
            self.dismiss(shell, draft)
            self.reload(shell, self.config())
            self.git('sentinel-git-new')
            shell.press('Tab')
            self.shown(shell, 'sentinel-git-new')
            self.assertGreater(len(self.calls('git')), len(calls))
            shell.press('Ctrl-C')
            shell.expect_input('')
            result = shell.capture('rzsh-config help')
            self.assertIn(b'shell/files: enabled', result.stdout)
            for provider in ALL:
                self.assertIn(f'  {provider}: enabled'.encode(), result.stdout)
            shell.check_result(result, stderr=b'')
            shell.exit()

    def test_live_reload_drops_provider_ghost_and_preserves_local_suggestions(self):
        draft = 'git switch sen'
        with self.session(self.config(suggestions=True)) as shell:
            shell.type(draft)
            self.final(shell, 1)
            shell.expect_screen(lambda screen: screen.display[screen.cursor.y].rstrip()
                                == '❯ git switch sentinel-git' and screen.cursor.x == len(draft) + 2,
                                'provider-derived suggestion visible')
            calls = self.calls('git')
            self.reload(shell, self.config(suggestions=True, completions=False))
            shell.expect_input(draft)
            self.assertEqual(len(self.events()), 1)
            (shell.cwd / 'sentinel-file').touch()
            self.reload(shell, self.config(['git'], suggestions=True))
            event = self.final(shell, 2)
            self.assertEqual(event['disabled'], ['git'])
            shell.expect_screen(lambda screen: screen.display[screen.cursor.y].rstrip()
                                == '❯ git switch sentinel-file' and screen.cursor.x == len(draft) + 2,
                                'local suggestion survives disabled Git completion')
            self.assertEqual(self.calls('git'), calls)
            shell.press('Ctrl-C')
            shell.expect_input('')
            result = shell.capture('rzsh-config help; rzsh-config show')
            self.assertIn(b'  git: disabled', result.stdout)
            self.assertIn(b'  cargo: enabled', result.stdout)
            self.assertIn(b'disabled_completion_providers = ["git"]', result.stdout)
            shell.check_result(result, stderr=b'')
            shell.exit()

    def test_inflight_reload_cancels_old_request_before_accepting_new_policy(self):
        with ControlledWorker(self.root) as worker, Session(
                self.id(), config=self.config(), init=INIT,
                env_override={'RZSH_WORKER': str(worker.executable)}) as shell:
            shell.type('DRAFT')
            shell.press('Tab')
            old = worker.request(shell, 1)
            self.assertEqual(old['request']['disabled_completion_providers'], [])
            self.reload(shell, self.config(['git']))
            shell.wait(lambda: not any(row['pid'] == old['pid']
                                       for row in shell.processes.refresh()), 'old in-flight worker retired')
            worker.send(shell, old, worker.response(old, label='STALE_DISABLED'), final=True, wait=False)
            shell.press('Tab')
            fresh = worker.request(shell, 2)
            self.assertEqual(fresh['request']['disabled_completion_providers'], ['git'])
            worker.send(shell, fresh, worker.response(fresh, insert=b'print FRESH_POLICY',
                                                      label='FRESH_LOCAL'), final=True)
            self.shown(shell, 'FRESH_LOCAL')
            self.assertNotIn(b'STALE_DISABLED', shell.raw)
            shell.press('Enter')
            shell.expect_input('print FRESH_POLICY ')
            shell.check_result(shell.submit())
            shell.expect_output('FRESH_POLICY')
            shell.exit()

    def test_protocol_two_worker_is_rejected_by_module_and_doctor(self):
        old = self.root / 'old-worker'
        old.write_text('#!' + sys.executable + '\n' + r'''
import json, struct, sys
if len(sys.argv) > 1:
    print('rzsh-worker 0.1.0 protocol 2' if sys.argv[1] == '--version' else 'Configuration valid.')
    raise SystemExit(0)
while True:
    h = sys.stdin.buffer.read(4)
    if len(h) != 4: break
    r = json.loads(sys.stdin.buffer.read(struct.unpack('>I', h)[0]))
    response = dict(version=2, id=r['id'], stage='final', outcome='success',
                    candidates=[], text='', error=None)
    data = json.dumps(response).encode()
    sys.stdout.buffer.write(struct.pack('>I',len(data)) + data)
    sys.stdout.buffer.flush()
''')
        old.chmod(0o755)
        with Session(self.id(), env_override={'RZSH_WORKER': str(old)}) as shell:
            shell.type('git sw')
            shell.press('Tab')
            self.shown(shell, 'Worker protocol mismatch')
            shell.press('Ctrl-C')
            shell.expect_input('')
            shell.check_result(shell.capture('print MISMATCH_RECOVERED'),
                               stdout=b'MISMATCH_RECOVERED\n', stderr=b'')
            doctor = subprocess.run([str(ROOT / 'target/bin/rzsh'), 'doctor', '--json'],
                                    env=shell.env, capture_output=True, timeout=10)
            self.assertEqual(doctor.returncode, 1)
            checks = {check['name']: check for check in json.loads(doctor.stdout)['checks']}
            self.assertTrue(checks['Module protocol']['passed'])
            self.assertFalse(checks['Worker protocol']['passed'])
            shell.exit()


if __name__ == '__main__':
    unittest.main()
