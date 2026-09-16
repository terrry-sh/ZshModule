"""F1: query the built worker and verify insertion with real Zsh processes."""
import json
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest

from worker_test import ROOT, request
from support.session import Session


METADATA = {'workspace_members': ['alpha-id', 'beta-id'], 'packages': [
    {'id': 'alpha-id', 'name': 'alpha', 'features': {'fast': [], 'serde': [], 'tail': []},
     'targets': [{'name': 'app-alpha', 'kind': ['bin']}, {'name': 'alpha-lib', 'kind': ['lib']}]},
    {'id': 'beta-id', 'name': 'beta', 'features': {'slow': [], 'serde-extra': []},
     'targets': [{'name': 'app-beta', 'kind': ['bin']}]},
    {'id': 'dependency', 'name': 'external', 'features': {'unwanted': []}, 'targets': []},
]}


class ContextualCompletion(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        self.env = dict(os.environ, PATH=str(self.bin) + ':/usr/bin:/bin')
        self.fake('cargo', 'printf "%s\\n" ' + shlex.quote(json.dumps(METADATA)))

    def fake(self, name, body):
        path = self.bin / name
        path.write_text('#!/bin/sh\n' + body + '\n')
        path.chmod(0o755)

    def candidates(self, line, cursor=None):
        return request(self.root, line, env=self.env, cursor=cursor)['candidates']

    def names(self, line):
        return [c['label'] for c in self.candidates(line)]

    def test_cargo_context_matrix(self):
        cases = [
            (b'cargo run --package alpha --bin ap', ['app-alpha']),
            (b'cargo run -p beta --bin=ap', ['app-beta']),
            (b'cargo test --package=alpha --features=ser', ['serde']),
            (b'cargo test -p alpha --features fast,ser', ['serde']),
            (b'cargo test --package=al', ['alpha']),
            (b'env MODE=dev cargo run -p alpha --bin ap', ['app-alpha']),
            (b'env -i -u UNUSED -- cargo run -p alpha --bin ap', ['app-alpha']),
            (b'sudo -n -u root -- cargo run -p alpha --bin ap', ['app-alpha']),
            (b'echo ignored | cargo run -p alpha --bin ap', ['app-alpha']),
        ]
        for line, expected in cases:
            with self.subTest(line=line):
                candidates = self.candidates(line)
                self.assertEqual([c['label'] for c in candidates], expected)
                self.assertTrue(all(c['kind'] == 'value' for c in candidates))
        self.assertEqual(self.names(b'cargo build --profile '), [])
        self.assertNotIn('--release', self.names(b'cargo run -- --re'))
        self.assertEqual(self.names(b'env --unknown cargo run --bin ap'), [])

    def test_feature_component_and_later_arguments_survive(self):
        line = b'cargo test -p alpha --features=fast,seOLD,tail --release'
        cursor = line.index(b'seOLD') + 2
        candidate = self.candidates(line, cursor)[0]
        completed = line[:candidate['start']] + bytes(candidate['insert']) + line[candidate['end']:]
        self.assertEqual(completed, b'cargo test -p alpha --features=fast,serde,tail --release')
        line = b'cargo run --bin apOLD --package beta'
        candidates = self.candidates(line, line.index(b'apOLD') + 2)
        self.assertEqual([c['label'] for c in candidates], ['app-beta'])

    def test_file_values_quoting_and_directory_roles(self):
        name = "a space'quote"
        (self.root / name).touch()
        (self.root / 'a directory').mkdir()
        self.assertEqual(self.names(b'git -C a'), ['a directory/'])
        for line in [b'ssh -i a', b'ssh -F a', b'cargo build --manifest-path=a']:
            with self.subTest(line=line):
                candidate = next(c for c in self.candidates(line) if c['label'] == name)
                insert = bytes(candidate['insert'])
                result = subprocess.run([os.fsencode(ROOT / 'target/zsh-dev'), b'-fc',
                    b'set -- ' + insert + b'; printf "%s\\0" "$@"'], capture_output=True, timeout=5)
                expected = (b'--manifest-path=' if b'--manifest-path=' in line else b'') + name.encode()
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, expected + b'\0')
        self.assertEqual(self.names(b'ssh -p '), [])
        self.assertEqual(self.names(b'git commit -m '), [])

    def test_git_contexts_and_no_wrapper_execution(self):
        log = self.root / 'git-args'
        self.fake('git', 'printf "%s\\n" "$@" > ' + shlex.quote(str(log)) + '\nprintf "feature-a\\n"')
        marker = self.root / 'wrapper-executed'
        self.fake('sudo', 'touch ' + shlex.quote(str(marker)))
        self.assertIn('feature-a', self.names(b'sudo -n git -C project --no-pager switch fe'))
        self.assertEqual(log.read_text().splitlines()[:3], ['-C', 'project', 'for-each-ref'])
        self.assertFalse(marker.exists())
        self.assertIn('feature-a', self.names(b'git restore --source=fe'))
        self.assertFalse(self.candidates(b'cat $(touch ' + os.fsencode(marker) + b')'))
        self.assertFalse(marker.exists())
        self.assertNotIn('feature-a', self.names(b'git status -s fe'))
        self.assertIn('custom-func', self.names(b'echo x | custom'))

    def test_ssh_includes_cycles_conditions_and_known_hosts(self):
        ssh = self.root / '.ssh'
        (ssh / 'conf.d').mkdir(parents=True)
        (ssh / 'config').write_text('Include conf.d/*.conf\nHost top\nHost *\nInclude loop\n'
                                  'Match exec "touch SHOULD_NOT_RUN"\nInclude private\nHost final\n')
        (ssh / 'conf.d/one.conf').write_text('Host included\nHost *\n')
        (ssh / 'loop').write_text('Include config\nHost cycle-host\nHost *\n')
        (ssh / 'private').write_text('Host conditional-host\n')
        (ssh / 'known_hosts').write_text('[port-host]:2222 ssh-ed25519 AAA\n|1|hashed ssh-rsa AAA\n')
        result = self.names(b'ssh ')
        for name in ['top', 'included', 'cycle-host', 'final', 'port-host']:
            self.assertIn(name, result)
        self.assertNotIn('conditional-host', result)
        self.assertFalse((self.root / 'SHOULD_NOT_RUN').exists())

    def test_brew_formula_and_cask_filters(self):
        self.fake('brew', 'case "$*" in "list --formula -1") echo formula-app;; '
                         '"list --cask -1") echo cask-app;; esac')
        self.assertIn('cask-app', self.names(b'brew uninstall --cask cask'))
        self.assertNotIn('formula-app', self.names(b'brew uninstall --cask formula'))
        self.assertIn('formula-app', self.names(b'brew uninstall --formula formula'))

    def test_menu_selection_preserves_mid_command_and_executes_expected_args(self):
        init = 'cargo() { printf "%s\\n" "$@" > "$RZSH_CONFIG_DIR/args"; }\n'
        with Session(self.id(), init=init, env_override={'PATH': self.env['PATH']}) as shell:
            shell.type('cargo test -p alpha --features=ser --release')
            shell.send(b'\x1b[D' * len(' --release'))
            shell.press('Tab')
            shell.expect_screen(lambda s: any('feature · alpha' in row for row in s.display), 'feature candidate')
            shell.press('Enter')
            shell.expect_input('cargo test -p alpha --features=serde --release',
                               cursor_column=len('❯ cargo test -p alpha --features=serde'))
            result = shell.submit()
            self.assertEqual(result.status, 0)
            self.assertEqual((shell.root / 'config/rzsh/args').read_text().splitlines(),
                             ['test', '-p', 'alpha', '--features=serde', '--release'])
