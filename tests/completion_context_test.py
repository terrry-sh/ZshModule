"""F1: query the built worker and verify insertion with real Zsh processes."""
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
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

    def test_user_rules_insert_one_literal_argument_and_reload_last_good(self):
        config = '''
suggestions = false
[[completion_rules]]
command = "deployctl"
after = ["deploy", "--target"]
value = "staging 'blue' $(print SUBSTITUTION)"
description = "Configured target"
'''
        init = r'''deployctl() { printf '%s\0' "$@" > "$RZSH_CONFIG_DIR/user-argv"; }
alias -g SIMPLE=EXPANDED
'''
        with Session(self.id(), config=config, init=init) as shell:
            config_dir = shell.root / 'config/rzsh'
            argv = config_dir / 'user-argv'
            draft = 'deployctl deploy --target sta'
            shell.type(draft + ' --keep')
            shell.send(b'\x1b[D' * len(' --keep'))
            shell.expect_input(draft + ' --keep', cursor_column=2 + len(draft))
            shell.press('Tab')
            shell.expect_screen(lambda s: any('Configured target' in row for row in s.display),
                                'user-defined completion candidate')
            shell.press('Enter')
            shell.expect_screen(lambda s: all('complete:' not in row for row in s.display),
                                'candidate inserted into command line')
            self.assertFalse(argv.exists())
            self.assertEqual(shell.submit().status, 0)
            self.assertEqual(argv.read_bytes(),
                             b"deploy\0--target\0staging 'blue' $(print SUBSTITUTION)\0--keep\0")

            (config_dir / 'config.toml').write_text(config.replace(
                "staging 'blue' $(print SUBSTITUTION)", 'SIMPLE'))
            self.assertEqual(shell.capture('rzsh-config reload').status, 0)
            (config_dir / 'config.toml').write_text(config.replace('deployctl', 'invalid command'))
            self.assertNotEqual(shell.capture('rzsh-config reload').status, 0)
            shell.type('deployctl status --target SI')
            shell.press('Tab')
            shell.expect_screen(lambda s: any('No completions' in row for row in s.display),
                                'completion rule not applied outside its exact scope')
            shell.press('Ctrl-C')
            shell.expect_input('')
            shell.type('deployctl deploy --target SI')
            shell.press('Tab')
            shell.expect_screen(lambda s: any('SIMPLE' in row and 'Configured target' in row
                                             for row in s.display), 'last good rule retained')
            shell.press('Enter')
            shell.expect_input("deployctl deploy --target 'SIMPLE' ")
            self.assertEqual(shell.submit().status, 0)
            self.assertEqual(argv.read_bytes(), b'deploy\0--target\0SIMPLE\0')

    def test_configured_options_scope_file_fallback_and_replacement(self):
        rules = [
            dict(command='deployctl', after=['deploy'], option='--dry-run',
                 description='Preview deployment'),
            *(dict(command='deployctl', after=['deploy'], option=name, value='staging blue')
              for name in ('--target', '-t')),
            dict(command='deployctl', after=['deploy'], option='--target', value='~/staging'),
            dict(command='git', after=['commit'], option='-m', value='staging message'),
        ]
        (self.root / 'stage-file').touch()
        cases = [
            (b'deployctl deploy --d<@>', ['--dry-run'], b'--dry-run'),
            (b'env MODE=dev deployctl deploy --dry-run --ta<@>OLD=old next',
             ['--target'], b'--target=old'),
            (b'deployctl deploy -t staging --ta<@>', ['--target'], b'--target'),
            (b'deployctl deploy --target st<@>OLD next', ['staging blue'], b"'staging blue'"),
            (b'deployctl deploy --target=st<@>OLD next', ['staging blue'], b"'--target=staging blue'"),
            (b'deployctl deploy -tst<@>OLD next', ['staging blue'], b"'-tstaging blue'"),
            (b'deployctl deploy -t st<@>', ['staging blue'], b"'staging blue'"),
            (b"deployctl deploy '--target=~/st<@>'", ['~/staging'], b"'--target=~/staging'"),
            (b'deployctl status --ta<@>', [], None),
            (b'deployctl deploy -- --ta<@>', [], None),
            (b'deployctl deploy --dry-run=st<@>', [], None),
            (b'deployctl deploy --target nosuch<@>', [], None),
            (b'deployctl deploy --dry-run st<@>', ['stage-file'], b'stage-file'),
            (b'deployctl deploy --target blue > st<@>', ['stage-file'], b'stage-file'),
            (b'git commit -m st<@>', [], None),
        ]
        for marked, labels, insert in cases:
            with self.subTest(line=marked):
                cursor = marked.index(b'<@>')
                line = marked.replace(b'<@>', b'')
                result = request(self.root, line, env=self.env, cursor=cursor,
                                 completion_rules=rules)
                candidates = result['candidates']
                self.assertEqual([c['label'] for c in candidates], labels)
                if insert is not None:
                    (candidate,) = candidates
                    start = line.rfind(b' ', 0, cursor) + 1
                    end = line.find(b' ', cursor)
                    self.assertEqual((candidate['start'], candidate['end']),
                                     (start, len(line) if end == -1 else end))
                    self.assertEqual(bytes(candidate['insert']), insert)

    def test_configured_option_inserts_literal_argv_and_rejects_conflicting_reload(self):
        config = '''
suggestions = false
[[completion_rules]]
command = "deployctl"
after = ["deploy"]
option = "--target"
value = "staging 'blue' $(print SUBSTITUTION)"
description = "Configured target"
'''
        init = r'''deployctl() { printf '%s\0' "$@" > "$RZSH_CONFIG_DIR/option-argv"; }'''
        with Session(self.id(), config=config, init=init) as shell:
            config_dir = shell.root / 'config/rzsh'
            (config_dir / 'config.toml').write_text(config + '''
[[completion_rules]]
command = "deployctl"
after = ["deploy"]
option = "--target"
''')
            result = shell.capture('rzsh-config reload')
            self.assertNotEqual(result.status, 0)
            self.assertIn(b'conflicting option roles', result.stderr)
            draft = 'deployctl deploy --target=st'
            shell.type(draft + 'OLD --keep')
            shell.send(b'\x1b[D' * len('OLD --keep'))
            shell.press('Tab')
            shell.expect_screen(lambda s: any('Configured target' in row for row in s.display),
                                'last good configured option value')
            shell.press('Enter')
            argv = config_dir / 'option-argv'
            self.assertFalse(argv.exists())
            self.assertEqual(shell.submit().status, 0)
            self.assertEqual(argv.read_bytes(),
                             b"deploy\0--target=staging 'blue' $(print SUBSTITUTION)\0--keep\0")

    def test_configured_path_rules_filter_candidates_and_preserve_exact_argument(self):
        rules = [
            dict(command='deployctl', after=['deploy'], option='--manifest',
                 path='file', extensions=['toml'], description='Deployment manifest'),
            dict(command='deployctl', after=['cache'], path='directory'),
        ]
        config = 'suggestions = false\n'
        for rule in rules:
            config += '\n[[completion_rules]]\n'
            config += ''.join(f'{name} = {json.dumps(value)}\n' for name, value in rule.items())
        init = r'''deployctl() { printf '%s\0' "$@" > "$RZSH_CONFIG_DIR/path-argv"; }'''
        filename = "app team's.toml"
        with Session(self.id(), config=config, init=init) as shell:
            (shell.cwd / filename).touch()
            (shell.cwd / 'app.txt').touch()
            (shell.cwd / 'assets').mkdir()
            argv = shell.root / 'config/rzsh/path-argv'
            prefix = 'deployctl deploy --manifest=app'
            suffix = ' --watch'
            draft = prefix + 'OLD' + suffix
            shell.type(draft)
            shell.send(b'\x1b[D' * (len(draft) - len(prefix)))
            shell.expect_input(draft, cursor_column=2 + len(prefix))
            shell.press('Tab')
            shell.expect_screen(lambda s: any(filename in row and 'Deployment manifest' in row
                                              for row in s.display), 'filtered manifest candidate')
            self.assertFalse(any('app.txt' in row for row in shell.screen.display))
            self.assertFalse(argv.exists())
            shell.press('Enter')
            completed = "deployctl deploy '--manifest=app team'\\''s.toml'"
            shell.expect_input(completed + suffix, cursor_column=2 + len(completed))
            self.assertFalse(argv.exists())
            self.assertEqual(shell.submit().status, 0)
            self.assertEqual(argv.read_bytes(), b'deploy\0--manifest=' + filename.encode() + b'\0--watch\0')

        (self.root / filename).touch()
        (self.root / 'app.txt').touch()
        (self.root / 'assets').mkdir()
        for draft, expected in (
            (b'deployctl deploy --ma', ['--manifest']),
            (b'deployctl deploy --manifest a', [filename, 'assets/']),
            (b'deployctl cache a', ['assets/']),
            (b'deployctl cache > app', [filename, 'app.txt']),
        ):
            with self.subTest(draft=draft):
                response = request(self.root, draft, completion_rules=rules)
                self.assertEqual([c['label'] for c in response['candidates']], expected)

    def test_grouped_short_options_preserve_flags_and_pass_exact_value(self):
        rules = [
            dict(command='deployctl', after=['deploy'], option='-q'),
            dict(command='deployctl', after=['deploy'], option='-v'),
            dict(command='deployctl', after=['deploy'], option='-t', value="staging 'blue'",
                 description='Deployment target'),
            dict(command='deployctl', after=['deploy'], option='-t', value='=literal'),
            dict(command='deployctl', after=['deploy'], option='--dry-run'),
        ]
        config = 'suggestions = false\n'
        for rule in rules:
            config += '\n[[completion_rules]]\n'
            config += ''.join(f'{name} = {json.dumps(value)}\n' for name, value in rule.items())
        init = r'''deployctl() { printf '%s\0' "$@" > "$RZSH_CONFIG_DIR/grouped-argv"; }'''
        with Session(self.id(), config=config, init=init) as shell:
            prefix = 'deployctl deploy -qvtsta'
            suffix = ' --dry-run'
            draft = prefix + 'OLD' + suffix
            shell.type(draft)
            shell.send(b'\x1b[D' * (len(draft) - len(prefix)))
            shell.expect_input(draft, cursor_column=2 + len(prefix))
            shell.press('Tab')
            shell.expect_screen(lambda s: any("staging 'blue'" in row and 'Deployment target' in row
                                              for row in s.display), 'grouped option value')
            argv = shell.root / 'config/rzsh/grouped-argv'
            self.assertFalse(argv.exists())
            shell.press('Enter')
            completed = "deployctl deploy '-qvtstaging '\\''blue'\\'''"
            shell.expect_input(completed + suffix, cursor_column=2 + len(completed))
            self.assertFalse(argv.exists())
            self.assertEqual(shell.submit().status, 0)
            self.assertEqual(argv.read_bytes(), b"deploy\0-qvtstaging 'blue'\0--dry-run\0")

        for draft, expected in (
            (b'deployctl deploy -qv', ['-qvq', '-qvt', '-qvv']),
            (b'deployctl deploy -qvt sta', ["staging 'blue'"]),
            (b'deployctl deploy -qvt=lit', ['=literal']),
            (b'deployctl deploy -qztsta', []),
            (b'deployctl deploy -- -qvtsta', []),
        ):
            with self.subTest(draft=draft):
                response = request(self.root, draft, completion_rules=rules)
                self.assertEqual([c['label'] for c in response['candidates']], expected)

    def test_optional_long_option_preserves_following_positional_argument(self):
        rules = [
            dict(command='deployctl', after=['deploy'], option='--color',
                 optional_value=True, value='dark mode', description='Optional color scheme'),
            dict(command='deployctl', after=['deploy', 'project'], option='--details'),
        ]
        config = 'suggestions = false\n'
        for rule in rules:
            config += '\n[[completion_rules]]\n'
            config += ''.join(f'{name} = {json.dumps(value)}\n' for name, value in rule.items())
        init = r'''deployctl() { printf '%s\0' "$@" > "$RZSH_CONFIG_DIR/optional-argv"; }'''
        with Session(self.id(), config=config, init=init) as shell:
            prefix = 'deployctl deploy --color=da'
            suffix = ' project'
            draft = prefix + 'OLD' + suffix
            shell.type(draft)
            shell.send(b'\x1b[D' * (len(draft) - len(prefix)))
            shell.expect_input(draft, cursor_column=2 + len(prefix))
            shell.press('Tab')
            shell.expect_screen(lambda s: any('dark mode' in row and 'Optional color scheme' in row
                                              for row in s.display), 'attached optional value')
            argv = shell.root / 'config/rzsh/optional-argv'
            self.assertFalse(argv.exists())
            shell.press('Enter')
            completed = "deployctl deploy '--color=dark mode'"
            shell.expect_input(completed + suffix, cursor_column=2 + len(completed))
            self.assertFalse(argv.exists())
            self.assertEqual(shell.submit().status, 0)
            self.assertEqual(argv.read_bytes(), b'deploy\0--color=dark mode\0project\0')
            conflicting_rule = '''
[[completion_rules]]
command = "deployctl"
after = ["deploy"]
option = "--color"
value = "light"
'''
            (shell.root / 'config/rzsh/config.toml').write_text(config + conflicting_rule)
            reload = shell.capture('rzsh-config reload')
            self.assertNotEqual(reload.status, 0)
            self.assertIn(b'conflicting option roles', reload.stderr)

        for draft, expected in (
            (b'deployctl deploy --color=', ['dark mode']),
            (b'deployctl deploy --color da', []),
            (b'deployctl deploy --color project --de', ['--details']),
            (b'deployctl deploy --color=dark project --de', ['--details']),
            (b'deployctl deploy -- --color=da', []),
        ):
            with self.subTest(draft=draft):
                result = request(self.root, draft, completion_rules=rules)
                self.assertEqual([c['label'] for c in result['candidates']], expected)

    def test_prefix_condition_applies_at_multiple_positions_with_exact_insertion(self):
        rules = [
            dict(command='deployctl', after_prefix=['deploy'], value='staging blue',
                 description='Deployment environment'),
            dict(command='deployctl', after_prefix=['deploy'], option='--color', value='blue'),
            dict(command='deployctl', after=['deploy'], value='exact-only'),
        ]
        config = 'suggestions = false\n'
        for rule in rules:
            config += '\n[[completion_rules]]\n'
            config += ''.join(f'{name} = {json.dumps(value)}\n' for name, value in rule.items())
        init = r'''deployctl() { printf '%s\0' "$@" > "$RZSH_CONFIG_DIR/prefix-argv"; }'''
        with Session(self.id(), columns=100, config=config, init=init) as shell:
            shell.type('deployctl status deploy project sta')
            shell.press('Tab')
            shell.expect_screen(lambda s: any('No completions' in row for row in s.display),
                                'candidate absent outside the leading subcommand scope')
            self.assertFalse(any('Deployment environment' in row for row in shell.screen.display))
            shell.press('Ctrl-C')
            shell.expect_input('')

            prefix = 'deployctl deploy --quiet project sta'
            suffix = ' --watch'
            draft = prefix + 'OLD' + suffix
            shell.type(draft)
            shell.send(b'\x1b[D' * (len(draft) - len(prefix)))
            shell.expect_input(draft, cursor_column=2 + len(prefix))
            shell.press('Tab')
            shell.expect_screen(lambda s: any('staging blue' in row and 'Deployment environment' in row
                                              for row in s.display), 'prefix-scoped candidate')
            argv = shell.root / 'config/rzsh/prefix-argv'
            self.assertFalse(argv.exists())
            shell.press('Enter')
            completed = "deployctl deploy --quiet project 'staging blue'"
            shell.expect_input(completed + suffix, cursor_column=2 + len(completed))
            self.assertFalse(argv.exists())
            self.assertEqual(shell.submit().status, 0)
            self.assertEqual(argv.read_bytes(), b'deploy\0--quiet\0project\0staging blue\0--watch\0')

            conflicting_rule = '''
[[completion_rules]]
command = "deployctl"
after = ["deploy", "project"]
option = "--color"
'''
            (shell.root / 'config/rzsh/config.toml').write_text(config + conflicting_rule)
            reload = shell.capture('rzsh-config reload')
            self.assertNotEqual(reload.status, 0)
            self.assertIn(b'conflicting option roles', reload.stderr)

        for draft, expected in (
            (b'deployctl deploy sta', ['staging blue']),
            (b'deployctl deploy project another sta', ['staging blue']),
            (b'deployctl deployer sta', []),
            (b'deployctl deploy ex', ['exact-only']),
            (b'deployctl deploy project ex', []),
            (b'deployctl deploy project --color=bl', ['blue']),
            (b'deployctl status project --color=bl', []),
        ):
            with self.subTest(draft=draft):
                response = request(self.root, draft, completion_rules=rules)
                self.assertEqual([c['label'] for c in response['candidates']], expected)

    def test_wrapper_conditions_preserve_wrapper_and_command_arguments(self):
        rules = [
            dict(command='deployctl', after_prefix=['deploy'], wrappers=['env'],
                 option='--target', value='staging blue', description='Environment target'),
            dict(command='deployctl', after_prefix=['deploy'], wrappers=['sudo'],
                 option='--target'),
            dict(command='deployctl', after=['deploy'], wrappers=[], value='direct-only'),
            dict(command='deployctl', after=['deploy'], wrappers=['sudo', 'env'], value='nested-only'),
            dict(command='deployctl', after=['deploy'], value='any-wrapper'),
        ]
        config = 'suggestions = false\n'
        for rule in rules:
            config += '\n[[completion_rules]]\n'
            config += ''.join(f'{name} = {json.dumps(value)}\n' for name, value in rule.items())
        init = r'''env() { printf '%s\0' "$@" > "$RZSH_CONFIG_DIR/wrapper-argv"; }'''
        with Session(self.id(), columns=100, config=config, init=init) as shell:
            argv = shell.root / 'config/rzsh/wrapper-argv'
            for command in ('deployctl', 'sudo -n deployctl', 'sudo -n env deployctl'):
                shell.type(f'{command} deploy --target=sta')
                shell.press('Tab')
                shell.expect_screen(lambda s: any('No completions' in row for row in s.display),
                                    'condition does not match this wrapper chain')
                self.assertFalse(any('Environment target' in row for row in shell.screen.display))
                shell.press('Ctrl-C')
                shell.expect_input('')

            prefix = 'env -i MODE=dev deployctl deploy --target=sta'
            suffix = ' --watch'
            draft = prefix + 'OLD' + suffix
            shell.type(draft)
            shell.send(b'\x1b[D' * (len(draft) - len(prefix)))
            shell.expect_input(draft, cursor_column=2 + len(prefix))
            shell.press('Tab')
            shell.expect_screen(lambda s: any('staging blue' in row and 'Environment target' in row
                                              for row in s.display), 'env-only completion')
            self.assertFalse(argv.exists())
            shell.press('Enter')
            completed = "env -i MODE=dev deployctl deploy '--target=staging blue'"
            shell.expect_input(completed + suffix, cursor_column=2 + len(completed))
            self.assertFalse(argv.exists())
            self.assertEqual(shell.submit().status, 0)
            self.assertEqual(argv.read_bytes(),
                             b'-i\0MODE=dev\0deployctl\0deploy\0--target=staging blue\0--watch\0')

        cases = (
            (b'MODE=dev deployctl deploy dir', ['direct-only']),
            (b'env deployctl deploy dir', []),
            (b'sudo -n env deployctl deploy nest', ['nested-only']),
            (b'env sudo -n deployctl deploy nest', []),
            (b'env --unknown deployctl deploy --target=sta', []),
            (b'sudo -n deployctl deploy any', ['any-wrapper']),
            (b'env deployctl deploy --target sta', ['staging blue']),
        )
        for draft, expected in cases:
            with self.subTest(draft=draft):
                result = request(self.root, draft, completion_rules=rules)
                self.assertEqual([c['label'] for c in result['candidates']], expected)

    def test_completion_ranking_and_paging_preserve_the_selected_argument(self):
        last_prefix = 'release-05 team'
        prefix_names = [f'release-{index:02}' for index in range(5)] + [last_prefix]
        rules = [
            dict(command='deployctl', after=['publish'], value=value, description=description)
            for value, description in [
                *[(value, 'Deployment target') for value in ['release', *prefix_names]],
                ('r_e_l_e_a_s_e', 'Alternate target'),
                ('00-other', 'Related release job'),
            ]
        ]
        config = 'suggestions = false\n'
        for rule in rules:
            config += '\n[[completion_rules]]\n'
            config += ''.join(f'{name} = {json.dumps(value)}\n' for name, value in rule.items())
        init = r'''deployctl() { printf '%s\0' "$@" > "$RZSH_CONFIG_DIR/ranked-argv"; }'''
        with Session(self.id(), columns=100, rows=10, config=config, init=init) as shell:
            (shell.cwd / 'pre-release').touch()
            argv = shell.root / 'config/rzsh/ranked-argv'
            known = {'release', *prefix_names, 'pre-release', 'r_e_l_e_a_s_e', '00-other'}

            def labels(screen):
                return [label for row in screen.display
                        if row[:2] in ('  ', '> ')
                        and (label := row[2:].split('  ', 1)[0]) in known]

            def expect_selected(value):
                shell.expect_screen(lambda s: any(row.startswith(f'> {value}  ') for row in s.display),
                                    f'{value!r} selected')

            shell.type('deployctl publish ')
            shell.press('Shift-Tab')
            shell.expect_screen(lambda s: any('complete: /' in row for row in s.display),
                                'completion search opened')
            shell.paste('release')
            shell.expect_screen(lambda s: labels(s) == ['release', *prefix_names[:5]],
                                'exact and prefix matches on the first page')
            expect_selected('release')
            shell.press('PageDown')
            shell.expect_screen(
                lambda s: labels(s) == [last_prefix, 'pre-release', 'r_e_l_e_a_s_e', '00-other'],
                'substring, subsequence and description matches follow prefix matches',
            )
            expect_selected(last_prefix)
            shell.type('-0')
            shell.expect_screen(lambda s: labels(s) == prefix_names, 'narrowed ranked results')
            expect_selected(last_prefix)
            shell.press('Backspace')
            shell.press('Backspace')
            shell.expect_screen(lambda s: labels(s)[0:1] == [last_prefix],
                                'selection returns to the second page when search is widened')
            expect_selected(last_prefix)
            self.assertFalse(argv.exists())
            shell.press('Enter')
            shell.expect_input(f"deployctl publish '{last_prefix}' ")
            self.assertFalse(argv.exists())
            self.assertEqual(shell.submit().status, 0)
            self.assertEqual(argv.read_bytes(), b'publish\0release-05 team\0')

        rules = [dict(command='deployctl', after=['publish'], value=value)
                 for value in ('RE', 'Release', 'rebase', 're')]
        response = request(self.root, b'deployctl publish re', completion_rules=rules)
        self.assertEqual([c['label'] for c in response['candidates']],
                         ['re', 'RE', 'rebase', 'Release'])

    def test_dynamic_completion_preserves_exact_argument_and_fixed_helper_inputs(self):
        self.fake('targets', r'''
[ "$#" = 1 ] && [ "$1" = 'fixed argument' ] && [ -z "${DYNAMIC_TEST_SECRET+x}" ] || exit 1
printf '%s\n' "stage team's blue" > discovery-ran
/bin/cat discovery-ran
''')
        discover = json.dumps([str(self.bin / 'targets'), 'fixed argument'])
        config = f'''
suggestions = false
[[completion_rules]]
command = "deployctl"
after = ["publish"]
option = "--target"
discover = {discover}
description = "Discovered target"
'''
        init = r'''deployctl() { printf '%s\0' "$@" > execution-argv; }'''
        with Session(self.id(), config=config, init=init,
                     env_override={'DYNAMIC_TEST_SECRET': 'fixture-only'}) as shell:
            prefix = 'deployctl publish --target=stage'
            draft = prefix + 'OLD'
            shell.type(draft)
            shell.send(b'\x1b[D' * 3)
            shell.expect_input(draft, cursor_column=2 + len(prefix))
            discovered = shell.cwd / 'discovery-ran'
            executed = shell.cwd / 'execution-argv'
            self.assertFalse(discovered.exists())
            shell.press('Tab')
            shell.expect_screen(lambda s: any("stage team's blue  Discovered target" in row
                                              for row in s.display), 'discovered option value')
            self.assertEqual(discovered.read_text(), "stage team's blue\n")
            self.assertFalse(executed.exists())
            shell.press('Enter')
            shell.expect_input("deployctl publish '--target=stage team'\\''s blue' ")
            self.assertEqual(shell.submit().status, 0)
            self.assertEqual(executed.read_bytes(), b"publish\0--target=stage team's blue\0")

            config_dir = shell.root / 'config/rzsh'
            definitions = config_dir / 'completions.d'
            definitions.mkdir(exist_ok=True)
            (definitions / 'dynamic.toml').write_text(f'''
[[completion_rules]]
command = "otherctl"
discover = {discover}
''')
            self.assertNotEqual(shell.capture('rzsh-config reload').status, 0)

        rule = dict(command='deployctl', discover=[str(self.bin / 'targets'), 'fixed argument'])
        self.assertEqual(request(self.root, b'deployctl stage', completion_rules=[rule])['candidates'], [])
        self.assertFalse((self.root / 'discovery-ran').exists())

    def test_dynamic_completion_bounds_and_timeout_keep_local_candidates(self):
        static = dict(command='deployctl', value='stage-local')
        dynamic = dict(command='deployctl', discover=[str(self.bin / 'targets')])
        for body in (
            "printf 'stage-good\\nstage-bad\\000value\\n'",
            'i=0; while [ "$i" -lt 65 ]; do printf "stage-%s\\n" "$i"; i=$((i+1)); done',
            '/usr/bin/head -c 16385 /dev/zero',
        ):
            with self.subTest(body=body):
                self.fake('targets', body)
                response = request(self.root, b'deployctl stage', kind='complete-dynamic',
                                   completion_rules=[static, dynamic])
                self.assertEqual(response['outcome'], 'invalid_data')
                self.assertEqual([c['label'] for c in response['candidates']], ['stage-local'])

        self.fake('targets', r'''
printf 'started\n' > helper-started
(/bin/sleep 2; printf 'escaped\n' > helper-finished) &
wait
''')
        config = f'''
[[completion_rules]]
command = "deployctl"
value = "stage-local"
[[completion_rules]]
command = "deployctl"
discover = {json.dumps(dynamic['discover'])}
'''
        init = 'deployctl() { [ "$1" = stage-local ] && /bin/sleep 2; }'
        with Session(self.id(), config=config, init=init) as shell:
            shell.type('deployctl stage')
            shell.press('Tab')
            shell.expect_screen(lambda s: any('provider timed out' in row for row in s.display)
                                and any('> stage-local' in row for row in s.display),
                                'timed-out discovery retains local completion')
            self.assertTrue((shell.cwd / 'helper-started').exists())
            shell.press('Enter')
            shell.expect_input("deployctl 'stage-local' ")
            self.assertEqual(shell.submit().status, 0)
            self.assertFalse((shell.cwd / 'helper-finished').exists())

    def test_manual_preview_loads_flag_rules_and_inserts_exact_argv(self):
        importer = ROOT / 'scripts/import_man_options.py'

        def preview(source, *options):
            fixture = self.root / 'previewctl.1'
            fixture.write_text(source)
            return subprocess.run([sys.executable, str(importer), *options, 'previewctl', str(fixture)],
                                  cwd=self.root, capture_output=True, text=True, check=True).stdout

        rules = preview(r'''
.TH PREVIEWCTL 1
.SH SYNOPSIS
.TP
.B \-\-outside-options
.SH "OPTIONS"
.TP
.B "\-q, \-\-quiet"
Suppress progress messages.
.TP
.B \-\-no-color
Disable color.
.TP
.BI \-\-output " FILE"
Select an output file.
.TP
.B "\-\-format FORMAT"
Choose a format.
.so other.1
.SH EXAMPLES
.TP
.B \-\-example
''')
        self.assertEqual([line for line in rules.splitlines() if line.startswith('option =')],
                         ['option = "-q"', 'option = "--quiet"', 'option = "--no-color"'])
        mdoc = preview('''
.Sh DESCRIPTION
.It Fl v , Fl Fl verbose
Enable progress output.
.It Fl o Ar file
Select a file.
.It Fl -verbose
Repeated declaration.
''', '--section', 'DESCRIPTION')
        self.assertEqual([line for line in mdoc.splitlines() if line.startswith('option =')],
                         ['option = "-v"', 'option = "--verbose"'])

        init = r'''previewctl() { printf '%s\0' "$@" > imported-argv; }'''
        with Session(self.id(), init=init) as shell:
            definitions = shell.root / 'config/rzsh/completions.d'
            definitions.mkdir(exist_ok=True)
            (definitions / 'previewctl.toml').write_text(rules)
            self.assertEqual(shell.capture('rzsh-config reload').status, 0)

            active = 'previewctl --no-co'
            suffix = " 'input team'\\''s file'"
            draft = active + 'OLD' + suffix
            shell.type(draft)
            shell.send(b'\x1b[D' * (len(draft) - len(active)))
            shell.expect_input(draft, cursor_column=2 + len(active))
            shell.press('Tab')
            shell.expect_screen(lambda s: any('> --no-color  From manual options' in row
                                              for row in s.display), 'option from manual fixture')
            argv = shell.cwd / 'imported-argv'
            self.assertFalse(argv.exists())
            shell.press('Enter')
            completed = 'previewctl --no-color'
            shell.expect_input(completed + suffix, cursor_column=2 + len(completed))
            self.assertEqual(shell.submit().status, 0)
            self.assertEqual(argv.read_bytes(), b"--no-color\0input team's file\0")

    def test_completion_definition_files_load_and_reload_atomically(self):
        definitions = '''
[[completion_rules]]
command = "deployctl"
after = ["deploy"]
option = "--env"
value = "staging blue"
description = "Deployment from file"
'''
        inline_rule = '''
[[completion_rules]]
command = "deployctl"
after = ["deploy"]
option = "--dry-run"
'''
        config = 'suggestions = false\n' + inline_rule
        init = r'''
deployctl() { printf '%s\0' "$@" > "$RZSH_CONFIG_DIR/drop-in-argv"; }
mkdir -p -- "$RZSH_CONFIG_DIR/completions.d"
'''
        init += (f"printf '%s' {shlex.quote(definitions)} > "
                 '"$RZSH_CONFIG_DIR/completions.d/deployctl.toml"\n')
        with Session(self.id(), config=config, init=init) as shell:
            config_dir = shell.root / 'config/rzsh'
            definition_file = config_dir / 'completions.d/deployctl.toml'
            argv = config_dir / 'drop-in-argv'

            def select(prefix, value):
                shell.type(f'deployctl deploy --env={prefix}')
                shell.press('Tab')
                shell.expect_screen(
                    lambda s: any(value in row and 'Deployment from file' in row for row in s.display),
                    'candidate from completion definition file',
                )
                shell.press('Enter')
                shell.expect_input(f"deployctl deploy '--env={value}' ")
                self.assertFalse(argv.exists())
                self.assertEqual(shell.submit().status, 0)
                self.assertEqual(argv.read_bytes(), b'deploy\0--env=' + value.encode() + b'\0')
                argv.unlink()

            select('sta', 'staging blue')
            definition_file.write_text(definitions.replace('staging blue', 'production east'))
            self.assertEqual(shell.capture('rzsh-config reload').status, 0)
            # A duplicate of the inline rule is invalid across sources, too.
            definition_file.write_text(inline_rule)
            self.assertNotEqual(shell.capture('rzsh-config reload').status, 0)
            select('pro', 'production east')
            shown = shell.capture('rzsh-config show')
            self.assertIn(b'--dry-run', shown.stdout)
            self.assertIn(b'production east', shown.stdout)
            definition_file.unlink()
            self.assertEqual(shell.capture('rzsh-config reload').status, 0)
            self.assertNotIn(b'production east', shell.capture('rzsh-config show').stdout)

    def test_docker_static_completion_stages_exact_arguments_without_running_docker(self):
        worker_call = self.root / 'docker-worker-call'
        self.fake('docker', 'touch ' + shlex.quote(str(worker_call)))
        init = r'''docker() { printf '%s\0' "$@" > "$RZSH_CONFIG_DIR/docker-argv"; }'''
        with Session(self.id(), init=init, env_override={'PATH': self.env['PATH']}) as shell:
            draft = 'docker compose up --de'
            shell.type(draft)
            shell.press('Tab')
            shell.expect_screen(lambda s: any('Run services in the background' in row
                                             for row in s.display), 'static Docker flag')
            argv = shell.root / 'config/rzsh/docker-argv'
            self.assertFalse(argv.exists())
            shell.press('Enter')
            shell.expect_input('docker compose up --detach ')
            self.assertFalse(argv.exists())
            self.assertEqual(shell.submit().status, 0)
            self.assertEqual(argv.read_bytes(), b'compose\0up\0--detach\0')

        self.assertEqual(self.names(b'docker container in'), ['inspect'])
        self.assertEqual(self.names(b'docker compose up --de'), ['--detach'])
        self.assertEqual(request(self.root, b'docker compose up --de', env=self.env,
                                 disabled_providers=['docker'])['candidates'], [])
        self.assertFalse(worker_call.exists())

    def test_docker_inspect_completes_container_name_and_preserves_exact_arguments(self):
        query_argv = self.root / 'docker-query'
        inspect_argv = self.root / 'docker-inspect'
        self.fake('docker', f'''
case "$1 $2" in
    "container ls")
        printf '%s\\0' "$@" > {shlex.quote(str(query_argv))}
        printf '%s\\n' '"api-prod"' '"web,web-old"' '"--unexpected"'
        ;;
    "container inspect")
        printf '%s\\0' "$@" > {shlex.quote(str(inspect_argv))}
        ;;
    *) exit 99 ;;
esac''')
        with Session(self.id(), env_override={'PATH': self.env['PATH']}) as shell:
            draft = 'docker container inspect --size apiOLD sidecar'
            prefix = 'docker container inspect --size api'
            shell.type(draft)
            shell.send(b'\x1b[D' * (len(draft) - len(prefix)))
            shell.expect_input(draft, cursor_column=2 + len(prefix))
            shell.press('Tab')
            shell.expect_screen(lambda s: any('api-prod' in row and 'Docker container' in row
                                             for row in s.display), 'discovered Docker container')
            self.assertEqual(query_argv.read_bytes(),
                             b'container\0ls\0--all\0--format\0{{json .Names}}\0')
            self.assertFalse(inspect_argv.exists())
            shell.press('Enter')
            completed = 'docker container inspect --size api-prod'
            shell.expect_input(completed + ' sidecar', cursor_column=2 + len(completed))
            self.assertFalse(inspect_argv.exists())
            self.assertEqual(shell.submit().status, 0)
            self.assertEqual(inspect_argv.read_bytes(),
                             b'container\0inspect\0--size\0api-prod\0sidecar\0')

        self.assertEqual(self.names(b'docker container inspect --format=table -- api'), ['api-prod'])
        self.assertEqual(self.names(b'docker container inspect web web'), ['web-old'])
        self.assertEqual([c['label'] for c in self.candidates(b'docker container inspect ')
                          if c['description'] == 'Docker container'],
                         ['api-prod', 'web', 'web-old'])
        draft = b'docker container inspect web web-old'
        self.assertEqual([c['label'] for c in self.candidates(draft, draft.index(b' web-old'))],
                         ['web'])
        query_argv.unlink()
        for draft in (b'docker container inspect --format api',
                      b'docker container inspect --format ',
                      b'docker container inspect --si',
                      b'docker --context other container inspect api',
                      b'docker image inspect api'):
            with self.subTest(draft=draft):
                self.assertNotIn('api-prod', self.names(draft))
                self.assertFalse(query_argv.exists())
        draft = b'docker container inspect api --context other'
        self.assertEqual(self.candidates(draft, draft.index(b' --context')), [])
        self.assertFalse(query_argv.exists())
        self.assertEqual(request(self.root, b'docker container inspect api', env=self.env,
                                 disabled_providers=['docker'])['candidates'], [])
        self.assertFalse(query_argv.exists())

    def test_docker_network_and_volume_inspect_complete_exact_arguments(self):
        query_argv = self.root / 'docker-resource-query'
        inspect_argv = self.root / 'docker-resource-inspect'
        self.fake('docker', f'''
case "$2" in
    ls)
        printf '%s\\0' "$@" > {shlex.quote(str(query_argv))}
        case "$1" in
            network) printf '%s\\n' '"net-prod"' '"net-shared"' ;;
            volume) printf '%s\\n' '"vol_data"' '"vol_cache"' ;;
            *) exit 99 ;;
        esac
        ;;
    inspect) printf '%s\\0' "$@" > {shlex.quote(str(inspect_argv))} ;;
    *) exit 99 ;;
esac''')
        cases = (
            ('network', '--verbose net-p', 'net-prod', 'net-shared',
             b'network\0inspect\0--verbose\0net-prod\0net-shared\0'),
            ('volume', 'vol_d', 'vol_data', '--format json',
             b'volume\0inspect\0vol_data\0--format\0json\0'),
        )
        for group, typed, resource, suffix, expected in cases:
            with self.subTest(group=group), Session(
                f'{self.id()}-{group}', env_override={'PATH': self.env['PATH']}
            ) as shell:
                prefix = f'docker {group} inspect {typed}'
                draft = f'{prefix}OLD {suffix}'
                shell.type(draft)
                shell.send(b'\x1b[D' * (len(draft) - len(prefix)))
                shell.expect_input(draft, cursor_column=2 + len(prefix))
                shell.press('Tab')
                shell.expect_screen(lambda s: any(resource in row and f'Docker {group}' in row
                                                 for row in s.display),
                                    f'discovered Docker {group}')
                self.assertEqual(query_argv.read_bytes(),
                                 group.encode() + b'\0ls\0--format\0{{json .Name}}\0')
                self.assertFalse(inspect_argv.exists())
                shell.press('Enter')
                completed = f'{prefix.rsplit(" ", 1)[0]} {resource}'
                shell.expect_input(f'{completed} {suffix}', cursor_column=2 + len(completed))
                self.assertFalse(inspect_argv.exists())
                self.assertEqual(shell.submit().status, 0)
                self.assertEqual(inspect_argv.read_bytes(), expected)
                inspect_argv.unlink()

        query_argv.unlink()
        self.assertEqual(self.names(b'docker network in'), ['inspect'])
        self.assertEqual(self.names(b'docker volume in'), ['inspect'])
        self.assertEqual(self.names(b'docker network inspect --ve'), ['--verbose'])
        self.assertEqual(self.names(b'docker volume inspect --fo'), ['--format'])
        self.assertEqual(self.names(b'docker volume inspect --verbose vol'), [])
        draft = b'docker network inspect net --context other'
        self.assertEqual(self.candidates(draft, draft.index(b' --context')), [])
        self.assertEqual(request(self.root, b'docker volume inspect vol', env=self.env,
                                 disabled_providers=['docker'])['candidates'], [])
        self.assertFalse(query_argv.exists())

    def test_docker_image_inspect_inserts_each_reference_as_one_argument(self):
        query_argv = self.root / 'docker-image-query'
        inspect_argv = self.root / 'docker-image-inspect'
        repository = 'registry.example:5000/team/worker'
        image = f'{repository}:stable'
        hex_id = 'a1' + '2' * 62
        image_id = f'sha256:{hex_id}'
        digest = 'sha256:f9' + '3' * 62
        qualified_digest = f'{repository}@{digest}'
        untagged_id = 'sha256:' + 'd' * 64
        rows = [
            {'Repository': repository, 'Tag': 'stable', 'ID': image_id, 'Digest': digest},
            {'Repository': repository, 'Tag': 'canary', 'ID': image_id, 'Digest': digest},
            {'Repository': 'alpine', 'Tag': 'latest'},
            {'Repository': 'alpine', 'Tag': 'latest'},
            {'Repository': 'alpine', 'Tag': '<none>', 'ID': 'sha256:123', 'Digest': '<none>'},
            {'Repository': '<none>', 'Tag': '<none>', 'ID': untagged_id, 'Digest': '<none>'},
            {'Repository': 'not-a-registry:tag', 'Tag': 'stable'},
        ]
        output = ' '.join(shlex.quote(json.dumps(row)) for row in rows)
        self.fake('docker', f'''
case "$1 $2" in
    "image ls")
        printf '%s\\0' "$@" > {shlex.quote(str(query_argv))}
        printf '%s\\n' {output}
        ;;
    "image inspect") printf '%s\\0' "$@" > {shlex.quote(str(inspect_argv))} ;;
    *) exit 99 ;;
esac''')
        with Session(self.id(), columns=160, env_override={'PATH': self.env['PATH']}) as shell:
            for typed, chosen in (
                (f'{repository}:sta', image),
                ('sha256:a1', image_id),
                ('a1', hex_id),
                (f'{repository}@sha256:f9', qualified_digest),
            ):
                query_argv.unlink(missing_ok=True)
                prefix = f'docker image inspect {typed}'
                draft = prefix + 'OLD --format json'
                shell.type(draft)
                shell.send(b'\x1b[D' * (len(draft) - len(prefix)))
                shell.expect_input(draft, cursor_column=2 + len(prefix))
                shell.press('Tab')
                shell.expect_screen(lambda s: any(chosen in row and 'Docker image' in row
                                                  for row in s.display), 'image reference candidate')
                self.assertEqual(query_argv.read_bytes(),
                                 b'image\0ls\0--all\0--digests\0--no-trunc\0--format\0json\0')
                self.assertFalse(inspect_argv.exists())
                shell.press('Enter')
                completed = f'docker image inspect {chosen}'
                shell.expect_input(completed + ' --format json', cursor_column=2 + len(completed))
                self.assertFalse(inspect_argv.exists())
                self.assertEqual(shell.submit().status, 0)
                self.assertEqual(inspect_argv.read_bytes(),
                                 b'image\0inspect\0' + chosen.encode() + b'\0--format\0json\0')
                inspect_argv.unlink()

        self.assertEqual([c['label'] for c in self.candidates(b'docker image inspect ')
                          if c['description'] == 'Docker image'],
                         ['alpine:latest', f'{repository}:canary', image, qualified_digest,
                          image_id, untagged_id])
        self.assertEqual(self.names(f'docker image inspect {image} {repository}:'.encode()),
                         [f'{repository}:canary'])
        self.assertEqual(self.names(f'docker image inspect {image_id} a1'.encode()), [])
        query_argv.unlink()
        self.assertEqual(self.names(b'docker image inspect --format alpine'), [])
        draft = b'docker image inspect alpine --context other'
        self.assertEqual(self.candidates(draft, draft.index(b' --context')), [])
        self.assertEqual(request(self.root, b'docker image inspect alpine', env=self.env,
                                 disabled_providers=['docker'])['candidates'], [])
        self.assertFalse(query_argv.exists())

    def test_npm_run_completes_local_script_without_running_npm(self):
        argv = self.root / 'npm-argv'
        self.fake('npm', f"printf '%s\\0' \"$@\" > {shlex.quote(str(argv))}")
        script = "serve 'blue' $(print UNEXPECTED)"
        with Session(self.id(), env_override={'PATH': self.env['PATH']}) as shell:
            package = shell.cwd / 'package.json'
            package.write_text(json.dumps({
                'scripts': {script: 'exit 99', 'lint:fix': 'exit 99'},
            }))
            nested = shell.cwd / 'src'
            nested.mkdir()
            self.assertEqual(shell.capture('cd src').status, 0)
            prefix = 'npm run ser'
            suffix = ' -- --watch'
            draft = prefix + 'OLD' + suffix
            shell.type(draft)
            shell.send(b'\x1b[D' * (len(draft) - len(prefix)))
            shell.expect_input(draft, cursor_column=2 + len(prefix))
            shell.press('Tab')
            shell.expect_screen(lambda s: any('npm script' in row and 'UNEXPECTED' in row
                                              for row in s.display), 'local npm script candidate')
            self.assertFalse(argv.exists())
            shell.press('Enter')
            completed = "npm run 'serve '\\''blue'\\'' $(print UNEXPECTED)'"
            shell.expect_input(completed + suffix, cursor_column=2 + len(completed))
            self.assertFalse(argv.exists())
            self.assertEqual(shell.submit().status, 0)
            self.assertEqual(argv.read_bytes(), b'run\0' + script.encode() + b'\0--\0--watch\0')

    def test_npm_scripts_use_nearest_manifest_and_skip_other_operand_positions(self):
        argv = self.root / 'unexpected-npm'
        self.fake('npm', f"touch {shlex.quote(str(argv))}")
        (self.root / 'package.json').write_text(json.dumps({'scripts': {'lint:root': 'true'}}))
        nested = self.root / 'project'
        nested.mkdir()
        manifest = nested / 'package.json'
        manifest.write_text('\ufeff' + json.dumps({
            'scripts': {'lint:local': 'true', 'lint:invalid': False, '-lint': 'true'},
        }))
        for draft in (b'npm run lint', b'npm run-script lint'):
            response = request(nested, draft, env=self.env)
            self.assertEqual([c['label'] for c in response['candidates']], ['lint:local'])
        for draft, cursor in (
            (b'npm --prefix elsewhere run lint', None),
            (b'npm run lint:local -- lint', None),
            (b'npm run lint --workspace elsewhere', len(b'npm run lint')),
        ):
            response = request(nested, draft, env=self.env, cursor=cursor)
            self.assertFalse(any(c['description'] == 'npm script' for c in response['candidates']))
        self.assertEqual(request(nested, b'npm run lint', env=self.env,
                                 disabled_providers=['npm'])['candidates'], [])
        manifest.write_text('{}')
        self.assertEqual(request(nested, b'npm run lint', env=self.env)['candidates'], [])
        manifest.write_text('invalid JSON')
        (nested / 'lint-file').touch()
        for source in ('malformed', 'oversized', 'fifo'):
            with self.subTest(source=source):
                if source == 'oversized':
                    manifest.write_bytes(b' ' * (1024 * 1024 + 1))
                elif source == 'fifo':
                    manifest.unlink()
                    os.mkfifo(manifest)
                response = request(nested, b'npm run lint', env=self.env)
                self.assertEqual(response['outcome'], 'invalid_data')
                self.assertEqual([c['label'] for c in response['candidates']], ['lint-file'])
        self.assertFalse(argv.exists())

    def test_npm_workspace_completion_preserves_exact_workspace_and_script_arguments(self):
        argv = self.root / 'npm-workspace-argv'
        self.fake('npm', f"printf '%s\\0' \"$@\" > {shlex.quote(str(argv))}")
        with Session(self.id(), env_override={'PATH': self.env['PATH']}) as shell:
            (shell.cwd / 'package.json').write_text(json.dumps({
                'workspaces': ['packages/*'], 'scripts': {'start:root': 'exit 99'},
            }))
            for member, script in (('browser', 'start:web'), ('api', 'start:api')):
                directory = shell.cwd / 'packages' / member
                directory.mkdir(parents=True)
                (directory / 'package.json').write_text(json.dumps({
                    'name': f'@demo/{member}', 'scripts': {script: 'exit 99'},
                }))
            (shell.cwd / 'packages/browser/src').mkdir()
            self.assertEqual(shell.capture('cd packages/browser/src').status, 0)

            shell.type('npm run --workspace @demo/ap')
            shell.press('Tab')
            shell.expect_screen(lambda s: any('@demo/api' in row and 'npm workspace' in row
                                              for row in s.display), 'npm workspace candidate')
            self.assertFalse(argv.exists())
            shell.press('Enter')
            workspace = "npm run --workspace '@demo/api' "
            shell.expect_input(workspace)
            self.assertFalse(argv.exists())

            prefix = workspace + 'sta'
            suffix = ' -- --port 4000'
            draft = prefix + 'OLD' + suffix
            shell.type('staOLD' + suffix)
            shell.send(b'\x1b[D' * (len(draft) - len(prefix)))
            shell.expect_input(draft, cursor_column=2 + len(prefix))
            shell.press('Tab')
            shell.expect_screen(lambda s: any('start:api' in row and 'npm script' in row
                                              for row in s.display), 'selected workspace script')
            self.assertFalse(any('start:root' in row or 'start:web' in row for row in shell.screen.display))
            self.assertFalse(argv.exists())
            shell.press('Enter')
            completed = workspace + "'start:api'"
            shell.expect_input(completed + suffix, cursor_column=2 + len(completed))
            self.assertFalse(argv.exists())
            self.assertEqual(shell.submit().status, 0)
            self.assertEqual(argv.read_bytes(),
                             b'run\0--workspace\0@demo/api\0start:api\0--\0--port\0' + b'4000\0')

    def test_npm_workspace_aliases_inline_values_and_unsupported_layouts(self):
        marker = self.root / 'unexpected-npm'
        self.fake('npm', f"touch {shlex.quote(str(marker))}")
        workspace_root = self.root / 'package.json'
        workspace_root.write_text(json.dumps({'workspaces': {'packages': ['tools/build']}}))
        package = self.root / 'tools/build'
        package.mkdir(parents=True)
        (package / 'package.json').write_text(json.dumps({
            'name': '@lab/build', 'scripts': {'bundle': 'exit 99'},
        }))
        (package / 'src').mkdir()
        draft = b'npm run --workspace=@lab/bOLD bundle -- --watch'
        cursor = len(b'npm run --workspace=@lab/b')
        candidate, = self.candidates(draft, cursor)
        completed = draft[:candidate['start']] + bytes(candidate['insert']) + draft[candidate['end']:]
        self.assertEqual(completed, b"npm run '--workspace=@lab/build' bundle -- --watch")
        for draft in (b'npm run -w @lab/build bun', b'npm run-script --workspace=@lab/build bun'):
            self.assertEqual([c['label'] for c in request(package / 'src', draft, env=self.env)
                              ['candidates']], ['bundle'])
        self.assertEqual(self.names(b'npm run --workspace @lab/build --workspace other bun'), [])
        self.assertEqual(request(self.root, b'npm run --workspace @lab/b', env=self.env,
                                 disabled_providers=['npm'])['candidates'], [])
        workspace_root.write_text(json.dumps({'workspaces': ['tools/**']}))
        response = request(self.root, b'npm run --workspace @lab/b', env=self.env)
        self.assertEqual(response['outcome'], 'invalid_data')
        self.assertEqual(response['candidates'], [])
        self.assertFalse(marker.exists())

    def test_npm_workspace_directory_and_script_reach_npm_only_on_submit(self):
        argv = self.root / 'npm-directory-argv'
        self.fake('npm', f"printf '%s\\0' \"$@\" > {shlex.quote(str(argv))}")
        with Session(self.id(), env_override={'PATH': self.env['PATH']}) as shell:
            (shell.cwd / 'package.json').write_text(json.dumps({
                'workspaces': ['packages/*'], 'scripts': {'release:root': 'exit 99'},
            }))
            for directory, script in (('api', 'release:api'), ('ui', 'release:ui')):
                member = shell.cwd / 'packages' / directory
                member.mkdir(parents=True)
                (member / 'package.json').write_text(json.dumps({
                    'name': f'@demo/{directory}', 'scripts': {script: 'exit 99'},
                }))
            (shell.cwd / 'packages/ap-local-only').mkdir()

            shell.type('npm run --workspace ./packages/ap')
            shell.press('Tab')
            shell.expect_screen(lambda s: any('./packages/api' in row and 'npm workspace directory' in row
                                              for row in s.display), 'declared workspace directory')
            self.assertFalse(argv.exists())
            shell.type('npm workspace directory')
            shell.expect_screen(lambda s: any(row.lstrip().startswith('> ./packages/api ')
                                              for row in s.display), 'workspace directory selected')
            shell.press('Enter')
            workspace = "npm run --workspace './packages/api' "
            shell.expect_input(workspace)
            self.assertFalse(argv.exists())

            prefix = workspace + 'rel'
            suffix = ' -- --check'
            draft = prefix + 'OLD' + suffix
            shell.type('relOLD' + suffix)
            shell.send(b'\x1b[D' * (len(draft) - len(prefix)))
            shell.expect_input(draft, cursor_column=2 + len(prefix))
            shell.press('Tab')
            shell.expect_screen(lambda s: any('release:api' in row and 'npm script' in row
                                              for row in s.display), 'directory-selected workspace script')
            self.assertFalse(any('release:root' in row or 'release:ui' in row for row in shell.screen.display))
            shell.press('Enter')
            completed = workspace + "'release:api'"
            shell.expect_input(completed + suffix, cursor_column=2 + len(completed))
            self.assertFalse(argv.exists())
            self.assertEqual(shell.submit().status, 0)
            self.assertEqual(argv.read_bytes(), b'run\0--workspace\0./packages/api\0release:api\0--\0--check\0')

    def test_npm_workspace_paths_resolve_relative_to_working_directory(self):
        (self.root / 'package.json').write_text(json.dumps({
            'workspaces': ['packages/*'],
        }))
        packages = self.root / 'packages'
        current = packages / 'web'
        target = packages / 'api tools'
        for directory, name in ((current, 'web'), (target, 'api-tools')):
            directory.mkdir(parents=True)
            (directory / 'package.json').write_text(json.dumps({
                'name': name, 'scripts': {f'build:{name}': 'exit 99'},
            }))
        draft = b'npm run --workspace=../api'
        candidates = request(current, draft, env=self.env)['candidates']
        self.assertIn(b"'--workspace=../api tools'",
                      [bytes(c['insert']) for c in candidates if c['description'] == 'npm workspace directory'])
        for cwd, selector in ((current, '../api tools'), (self.root, str(target.resolve()))):
            draft = f"npm run -w '{selector}' build".encode()
            response = request(cwd, draft, env=self.env)
            self.assertEqual([c['label'] for c in response['candidates']], ['build:api-tools'])
        draft = b'npm run -w ./packages/ build'
        self.assertEqual(self.names(draft), [])

    def test_npm_repeated_workspace_selectors_complete_only_shared_scripts(self):
        argv = self.root / 'npm-shared-argv'
        self.fake('npm', f"printf '%s\\0' \"$@\" > {shlex.quote(str(argv))}")

        def make_workspace(root):
            (root / 'package.json').write_text(json.dumps({
                'workspaces': ['packages/*'], 'scripts': {'build:root': 'exit 99'},
            }))
            for name, other in (('api', 'api'), ('web', 'web')):
                member = root / 'packages' / name
                member.mkdir(parents=True)
                (member / 'package.json').write_text(json.dumps({
                    'name': f'@demo/{name}',
                    'scripts': {'build:shared': 'exit 99', f'build:{other}': 'exit 99'},
                }))

        with Session(self.id(), columns=120, env_override={'PATH': self.env['PATH']}) as shell:
            make_workspace(shell.cwd)
            prefix = "npm run --workspace '@demo/api' bu"
            suffix = ' --workspace=./packages/web -- --check'
            draft = prefix + 'OLD' + suffix
            shell.type(draft)
            shell.send(b'\x1b[D' * (len(draft) - len(prefix)))
            shell.expect_input(draft, cursor_column=2 + len(prefix))
            shell.press('Tab')
            shell.expect_screen(lambda s: any('build:shared' in row and 'npm script' in row
                                              for row in s.display), 'shared workspace script')
            self.assertFalse(any(other in row for row in shell.screen.display
                                 for other in ('build:root', 'build:api', 'build:web')))
            self.assertFalse(argv.exists())
            shell.press('Enter')
            completed = "npm run --workspace '@demo/api' 'build:shared'"
            shell.expect_input(completed + suffix, cursor_column=2 + len(completed))
            self.assertFalse(argv.exists())
            self.assertEqual(shell.submit().status, 0)
            self.assertEqual(argv.read_bytes(),
                             b'run\0--workspace\0@demo/api\0build:shared\0'
                             b'--workspace=./packages/web\0--\0--check\0')

        make_workspace(self.root)
        cases = (
            (b'npm run -w @demo/api --workspace=./packages/web bu', ['build:shared']),
            (b'npm run -w @demo/api -w ./packages/api bu', ['build:api', 'build:shared']),
            (b'npm run -w @demo/api -w @demo/missing bu', []),
            (b'npm run -w @demo/api -w ./packages bu', []),
        )
        for draft, expected in cases:
            with self.subTest(draft=draft):
                self.assertEqual(self.names(draft), expected)
        workspace_draft = b'npm run --workspace @demo/api --workspace @demo/we'
        self.assertEqual(self.names(workspace_draft), ['@demo/web'])
        (self.root / 'packages/web/package.json').write_text(json.dumps({
            'name': '@demo/web', 'scripts': {'build:web': 'exit 99'},
        }))
        self.assertEqual(self.names(cases[0][0]), [])

    def test_completion_inspection_reports_the_same_literal_edit_as_tab(self):
        config = '''
suggestions = false
[[completion_rules]]
command = "deployctl"
option = "--target"
value = "team's build"
description = "Fixture target"
'''
        config_dir = self.root / 'config'
        config_dir.mkdir()
        (config_dir / 'config.toml').write_text(config)
        env = dict(self.env, HOME=str(self.root), RZSH_CONFIG_DIR=str(config_dir))
        prefix = 'print 界 | deployctl --target=te'
        suffix = ' --keep'
        draft = prefix + 'OLD' + suffix
        cursor = len(prefix.encode())
        args = ['--cursor', str(cursor), draft]
        launcher = str(ROOT / 'target/bin/rzsh')

        def query(*arguments):
            return subprocess.run([launcher, 'completions', 'inspect', *arguments],
                                  cwd=self.root, env=env, capture_output=True, timeout=5)

        report = query(*args)
        self.assertEqual(report.returncode, 0, report.stderr)
        report = json.loads(report.stdout)
        self.assertEqual((report['cursor'], report['outcome']), (cursor, 'success'))
        candidate, = report['candidates']
        raw = draft.encode()
        self.assertEqual(raw[candidate['start']:candidate['end']], b'--target=teOLD')
        completed = raw[:candidate['start']] + bytes(candidate['insert']) + raw[candidate['end']:]
        self.assertEqual(completed.decode(), "print 界 | deployctl '--target=team'\\''s build'" + suffix)
        self.assertNotEqual(query('--cursor', '1', '界').returncode, 0)
        marker = self.root / 'must-not-run'
        avoided = query('print $(touch ' + shlex.quote(str(marker)) + ')')
        self.assertEqual(avoided.returncode, 0, avoided.stderr)
        self.assertEqual(json.loads(avoided.stdout)['candidates'], [])
        self.assertFalse(marker.exists())

        with Session(self.id(), columns=100, config=config) as shell:
            builtin = shell.capture('rzsh-complete ' + shlex.join(args))
            self.assertEqual(builtin.status, 0, builtin.stderr)
            self.assertEqual(json.loads(builtin.stdout), report)
            shell.type(draft)
            shell.send(b'\x1b[D' * len('OLD' + suffix))
            shell.press('Tab')
            shell.expect_screen(lambda s: any("team's build  Fixture target" in row for row in s.display),
                                'inspected completion selected by Tab')
            shell.press('Enter')
            shell.expect_input(completed.decode(),
                               cursor_column=2 + len(completed.decode().removesuffix(suffix)) + 1)

    def test_uv_pytest_cargo_find_and_rsync_complete_exact_arguments(self):
        for name in ('requirements dev.txt', 'pytest settings.ini', 'reference file', 'host:files'):
            (self.root / name).touch()
        self.assertEqual(self.names(b'uv tool up'), ['upgrade'])
        self.assertEqual(self.names(b'uv add -r req'), ['requirements dev.txt'])
        self.assertEqual(self.names(b'uv run python --with-req'), [])
        self.assertEqual(self.names(b'pytest -c pyt'), ['pytest settings.ini'])
        self.assertEqual(self.names(b'pytest --capture te'), ['tee-sys'])
        self.assertEqual(self.names(b'cargo doc --document-pri'), ['--document-private-items'])
        self.assertEqual(self.names(b'cargo build --document-pri'), [])
        self.assertEqual(self.names(b'cargo test --no-fail'), ['--no-fail-fast'])
        self.assertEqual(self.names(b'find . -newer ref'), ['reference file'])
        self.assertEqual(self.names(b'find . -exec print -type f'), [])
        self.assertEqual(self.names(br'find . -exec print {} \; -type f'), ['f'])
        self.assertEqual(self.names(b"find . -exec print '{}' + -type f"), ['f'])
        self.assertEqual(self.names(b'rsync host:fi'), [])
        self.assertEqual(self.names(b'rsync --files-from=host:fi'), [])
        self.assertEqual(self.names(b'rsync ./host:fi'), ['./host:files'])

        argv = self.root / 'tool-argv'
        cases = [
            ('uv', 'uv add -r req', "uv add -r 'requirements dev.txt'", ' --no-sync',
             'requirements dev.txt', b'add\0-r\0requirements dev.txt\0--no-sync\0'),
            ('pytest', 'pytest --import-mode=imp', 'pytest --import-mode=importlib', " 'test dir'",
             'importlib', b'--import-mode=importlib\0test dir\0'),
            ('cargo', 'cargo test --message-format=js', 'cargo test --message-format=json', ' --no-run',
             'json', b'test\0--message-format=json\0--no-run\0'),
            ('find', 'find . -type f', 'find . -type f', ' -print0',
             'f', b'.\0-type\0f\0-print0\0'),
            ('rsync', 'rsync --files-from=tra', "rsync '--files-from=transfer list'", " './source dir/' dest/",
             'transfer list', b'--files-from=transfer list\0./source dir/\0dest/\0'),
        ]
        for tool, *_ in cases:
            self.fake(tool, f"printf '%s\\0' \"$@\" > {shlex.quote(str(argv))}")
        with Session(self.id(), columns=100, env_override={'PATH': self.env['PATH']}) as shell:
            (shell.cwd / 'requirements dev.txt').touch()
            (shell.cwd / 'transfer list').touch()
            for tool, prefix, completed, suffix, label, expected in cases:
                with self.subTest(tool=tool):
                    draft = prefix + 'OLD' + suffix
                    shell.type(draft)
                    shell.send(b'\x1b[D' * (len(draft) - len(prefix)))
                    shell.expect_input(draft, cursor_column=2 + len(prefix))
                    shell.press('Tab')
                    shell.expect_screen(
                        lambda screen: any(row.startswith(f'> {label}  ') for row in screen.display),
                        f'{tool} completion selected',
                    )
                    self.assertFalse(argv.exists())
                    shell.press('Enter')
                    shell.expect_input(completed + suffix, cursor_column=2 + len(completed))
                    self.assertEqual(shell.submit().status, 0)
                    self.assertEqual(argv.read_bytes(), expected)
                    argv.unlink()

    def test_python_rustc_and_grep_complete_exact_arguments_without_running_tools(self):
        (self.root / 'patterns list').touch()
        (self.root / 'build directory').mkdir()
        (self.root / 'build-file').touch()
        self.assertEqual(self.names(b'python -m json.'), ['json.tool'])
        self.assertEqual(self.names(b'python3 -W ig'), ['ignore'])
        self.assertEqual(self.names(b'python3 -mjson.'), ['json.tool'])
        self.assertEqual(self.names(b'python3 -Imjson.'), ['json.tool'])
        for line in (
            b'python3 -m unittest --ver',
            b'python3 -munittest --ver',
            b'python3 -Imunittest --ver',
            b'python3 -c "pass" --ver',
            b'python3 script.py --ver',
            b'python3 - --ver',
        ):
            with self.subTest(line=line):
                self.assertEqual(self.names(line), [])
        self.assertEqual(request(self.root, b'python3 -m json.',
                                 disabled_providers=['python'])['candidates'], [])
        self.assertEqual(self.names(b'rustc --edition=202'), ['2021', '2024'])
        self.assertEqual(self.names(b'rustc --emit llvm-'), ['llvm-bc', 'llvm-ir'])
        self.assertEqual(self.names(b'rustc --out-dir build'), ['build directory/'])
        self.assertEqual(self.names(b'grep --directories rec'), ['recurse'])
        self.assertEqual(self.names(b'grep -f patt'), ['patterns list'])
        self.assertEqual(self.names(b'grep -e patt'), [])

        argv = self.root / 'tool-argv'
        cases = [
            ('python3', 'python3 -m json.t', 'ool', " 'input file.json'",
             'json.tool', b'-m\0json.tool\0input file.json\0'),
            ('rustc', 'rustc --crate-type=cd', 'ylib', " 'team source.rs'",
             'cdylib', b'--crate-type=cdylib\0team source.rs\0'),
            ('grep', 'grep --binary-files=with', 'out-match', " needle 'input file'",
             'without-match', b'--binary-files=without-match\0needle\0input file\0'),
        ]
        for tool, *_ in cases:
            self.fake(tool, f"printf '%s\\0' \"$@\" > {shlex.quote(str(argv))}")
        with Session(self.id(), columns=100, env_override={'PATH': self.env['PATH']}) as shell:
            for tool, prefix, expansion, suffix, label, expected in cases:
                with self.subTest(tool=tool):
                    draft = prefix + 'OLD' + suffix
                    shell.type(draft)
                    shell.send(b'\x1b[D' * (len(draft) - len(prefix)))
                    shell.expect_input(draft, cursor_column=2 + len(prefix))
                    shell.press('Tab')
                    shell.expect_screen(
                        lambda screen: any(row.startswith(f'> {label}  ') for row in screen.display),
                        f'{tool} completion selected',
                    )
                    self.assertFalse(argv.exists())
                    shell.press('Enter')
                    completed = prefix + expansion
                    shell.expect_input(completed + suffix, cursor_column=2 + len(completed))
                    self.assertEqual(shell.submit().status, 0)
                    self.assertEqual(argv.read_bytes(), expected)
                    argv.unlink()

    def test_kubectl_config_and_output_complete_exact_arguments_without_running_kubectl(self):
        (self.root / 'local manifest.yaml').touch()
        self.assertEqual(self.names(b'kubectl ge'), ['get'])
        self.assertEqual(self.names(b'kubectl get deplo'), ['deployments'])
        self.assertEqual(self.names(b'kubectl describe services deplo'), [])
        self.assertEqual(self.names(b'kubectl explain serv'), ['serviceaccounts', 'services'])
        self.assertEqual(self.names(b'kubectl get -f local'), ['local manifest.yaml'])
        self.assertEqual(self.names(b'kubectl get -f "local manifest.yaml" deplo'), [])
        self.assertEqual(self.names(b'kubectl get --raw deplo'), [])
        self.assertEqual(self.names(b'kubectl get --output=ya'), ['yaml'])
        self.assertEqual(self.names(b'kubectl describe -oya'), [])
        self.assertEqual(request(self.root, b'kubectl get deplo',
                                 disabled_providers=['kubectl'])['candidates'], [])

        argv = self.root / 'kubectl-argv'
        self.fake('kubectl', f"printf '%s\\0' \"$@\" > {shlex.quote(str(argv))}")
        with Session(self.id(), columns=100, env_override={'PATH': self.env['PATH']}) as shell:
            (shell.cwd / "team's kubeconfig.yaml").touch()
            active = 'kubectl --kubeconfig team'
            suffix = ' get deployments -oya'
            draft = active + 'OLD' + suffix
            shell.type(draft)
            shell.send(b'\x1b[D' * (len(draft) - len(active)))
            shell.expect_input(draft, cursor_column=2 + len(active))
            shell.press('Tab')
            shell.expect_screen(lambda s: any("> team's kubeconfig.yaml" in row for row in s.display),
                                'kubeconfig path selected')
            self.assertFalse(argv.exists())
            shell.press('Enter')
            completed = "kubectl --kubeconfig 'team'\\''s kubeconfig.yaml'"
            shell.expect_input(completed + suffix, cursor_column=2 + len(completed))
            shell.press('End')
            shell.press('Tab')
            shell.expect_screen(lambda s: any('> yaml  YAML resource data' in row for row in s.display),
                                'kubectl output format selected')
            shell.press('Enter')
            shell.expect_input(completed + ' get deployments -oyaml ')
            self.assertFalse(argv.exists())
            self.assertEqual(shell.submit().status, 0)
            self.assertEqual(argv.read_bytes(),
                             b"--kubeconfig\0team's kubeconfig.yaml\0get\0deployments\0-oyaml\0")

    def test_jq_binding_completes_the_file_and_preserves_exact_arguments(self):
        (self.root / 'team rows.json').touch()
        (self.root / 'team modules').mkdir()
        self.assertEqual(self.names(b'jq --slurpfile te'), [])
        self.assertEqual(self.names(b'jq --rawfile rows te'), ['team modules/', 'team rows.json'])
        self.assertEqual(self.names(b'jq --arg rows te'), [])
        self.assertEqual(self.names(b'jq --argjson rows te'), [])
        self.assertEqual(self.names(b'jq -L te'), ['team modules/'])
        self.assertEqual(self.names(b'jq --arg value -- --indent 3'), ['3'])
        self.assertEqual(self.names(b'jq --indent '), [str(width) for width in range(8)])
        self.assertEqual(request(self.root, b'jq --indent 3', disabled_providers=['jq'])['candidates'], [])

        argv = self.root / 'jq-argv'
        self.fake('jq', f"printf '%s\\0' \"$@\" > {shlex.quote(str(argv))}")
        with Session(self.id(), columns=100, env_override={'PATH': self.env['PATH']}) as shell:
            (shell.cwd / "team's rows.json").touch()
            active = 'jq --slurpfile rows te'
            suffix = " '$rows' 'input file.json'"
            draft = active + 'OLD' + suffix
            shell.type(draft)
            shell.send(b'\x1b[D' * (len(draft) - len(active)))
            shell.expect_input(draft, cursor_column=2 + len(active))
            shell.press('Tab')
            shell.expect_screen(lambda s: any("> team's rows.json" in row for row in s.display),
                                'jq slurpfile path selected')
            self.assertFalse(argv.exists())
            shell.press('Enter')
            completed = "jq --slurpfile rows 'team'\\''s rows.json'"
            shell.expect_input(completed + suffix, cursor_column=2 + len(completed))
            self.assertEqual(shell.submit().status, 0)
            self.assertEqual(argv.read_bytes(),
                             b"--slurpfile\0rows\0team's rows.json\0$rows\0input file.json\0")

    def test_tar_grouped_archive_and_directory_complete_exact_arguments(self):
        (self.root / 'bundle archive').touch()
        (self.root / 'destination dir').mkdir()
        (self.root / 'destination-file').touch()
        (self.root / 'manifest list').touch()
        self.assertEqual(self.names(b'tar -xvf bun'), ['bundle archive'])
        self.assertEqual(self.names(b'tar -xvfbun'), ['bundle archive'])
        self.assertEqual(self.names(b'tar --file=bun'), ['bundle archive'])
        self.assertEqual(self.names(b'tar -cvT man'), ['manifest list'])
        self.assertEqual(self.names(b'tar -xvC dest'), ['destination dir/'])
        self.assertEqual(self.names(b'tar --exclude bun'), [])
        self.assertEqual(self.names(b'tar -- -xvfbun'), [])
        self.assertEqual(request(self.root, b'tar --extr',
                                 disabled_providers=['tar'])['candidates'], [])

        argv = self.root / 'tar-argv'
        self.fake('tar', f"printf '%s\\0' \"$@\" > {shlex.quote(str(argv))}")
        with Session(self.id(), columns=100, env_override={'PATH': self.env['PATH']}) as shell:
            (shell.cwd / "team's archive.tar").touch()
            (shell.cwd / 'destination folder').mkdir()
            (shell.cwd / 'destination-file').touch()
            active = 'tar -xvf team'
            suffix = ' -C dest'
            draft = active + 'OLD' + suffix
            shell.type(draft)
            shell.send(b'\x1b[D' * (len(draft) - len(active)))
            shell.expect_input(draft, cursor_column=2 + len(active))
            shell.press('Tab')
            shell.expect_screen(lambda s: any("> team's archive.tar" in row for row in s.display),
                                'tar archive selected')
            self.assertFalse(argv.exists())
            shell.press('Enter')
            completed = "tar -xvf 'team'\\''s archive.tar'"
            shell.expect_input(completed + suffix, cursor_column=2 + len(completed))
            shell.press('End')
            shell.press('Tab')
            shell.expect_screen(lambda s: any('> destination folder/' in row for row in s.display),
                                'tar directory selected')
            self.assertFalse(any('destination-file' in row for row in shell.screen.display))
            shell.press('Enter')
            shell.expect_input(completed + " -C 'destination folder/'")
            self.assertFalse(argv.exists())
            self.assertEqual(shell.submit().status, 0)
            self.assertEqual(argv.read_bytes(),
                             b"-xvf\0team's archive.tar\0-C\0destination folder/\0")

    def test_curl_method_and_output_path_complete_exact_arguments(self):
        (self.root / 'cert directory').mkdir()
        (self.root / 'certificate.pem').touch()
        (self.root / 'response log').touch()
        self.assertEqual(self.names(b'curl --request po'), ['POST'])
        self.assertEqual(self.names(b'curl -Xpa'), ['PATCH'])
        self.assertEqual(self.names(b'curl --capath cert'), ['cert directory/'])
        self.assertEqual(self.names(b'curl -oresp'), ['response log'])
        self.assertEqual(self.names(b'curl --header cert'), [])
        self.assertEqual(self.names(b'curl -- -Xpa'), [])
        self.assertEqual(request(self.root, b'curl -Xpa', disabled_providers=['curl'])['candidates'], [])

        argv = self.root / 'curl-argv'
        self.fake('curl', f"printf '%s\\0' \"$@\" > {shlex.quote(str(argv))}")
        with Session(self.id(), columns=100, env_override={'PATH': self.env['PATH']}) as shell:
            (shell.cwd / "team's response.json").touch()
            active = 'curl -XPA'
            suffix = ' https://example.invalid --output team'
            draft = active + 'OLD' + suffix
            shell.type(draft)
            shell.send(b'\x1b[D' * (len(draft) - len(active)))
            shell.expect_input(draft, cursor_column=2 + len(active))
            shell.press('Tab')
            shell.expect_screen(lambda s: any('> PATCH  Partially update a resource' in row
                                              for row in s.display), 'curl HTTP method selected')
            self.assertFalse(argv.exists())
            shell.press('Enter')
            completed = 'curl -XPATCH'
            shell.expect_input(completed + suffix, cursor_column=2 + len(completed))
            shell.press('End')
            shell.press('Tab')
            shell.expect_screen(lambda s: any("> team's response.json" in row for row in s.display),
                                'curl output file selected')
            shell.press('Enter')
            shell.expect_input(completed + " https://example.invalid --output 'team'\\''s response.json' ")
            self.assertFalse(argv.exists())
            self.assertEqual(shell.submit().status, 0)
            self.assertEqual(argv.read_bytes(),
                             b"-XPATCH\0https://example.invalid\0--output\0team's response.json\0")

    def test_go_module_mode_completes_exact_arguments_without_invoking_go(self):
        (self.root / 'project dir').mkdir()
        (self.root / 'project-file').touch()
        (self.root / 'alternate module.mod').touch()
        self.assertEqual(self.names(b'go ver'), ['version'])
        self.assertEqual(self.names(b'go mod ver'), ['verify'])
        self.assertEqual(self.names(b'go work ven'), ['vendor'])
        self.assertEqual(self.names(b'go -C proj'), ['project dir/'])
        self.assertEqual(self.names(b'go test -modfile alt'), ['alternate module.mod'])
        self.assertEqual(self.names(b'go -C "project dir" test -mod ven'), ['vendor'])
        self.assertEqual(self.names(b'go mod tidy -mod=ven'), [])
        self.assertEqual(self.names(b'go test -- -mod=ven'), [])
        self.assertEqual(request(self.root, b'go test -mod=ven', disabled_providers=['go'])['candidates'], [])

        argv = self.root / 'go-argv'
        self.fake('go', f"printf '%s\\0' \"$@\" > {shlex.quote(str(argv))}")
        with Session(self.id(), columns=100, env_override={'PATH': self.env['PATH']}) as shell:
            active = 'go -C "project dir" test -mod=ven'
            suffix = " './package with spaces'"
            draft = active + 'OLD' + suffix
            shell.type(draft)
            shell.send(b'\x1b[D' * (len(draft) - len(active)))
            shell.expect_input(draft, cursor_column=2 + len(active))
            shell.press('Tab')
            shell.expect_screen(lambda s: any('> vendor  Use the vendor directory' in row for row in s.display),
                                'Go module mode selected')
            self.assertFalse(argv.exists())
            shell.press('Enter')
            completed = 'go -C "project dir" test -mod=vendor'
            shell.expect_input(completed + suffix, cursor_column=2 + len(completed))
            self.assertEqual(shell.submit().status, 0)
            self.assertEqual(argv.read_bytes(), b'-C\0project dir\0test\0-mod=vendor\0./package with spaces\0')

    def test_ripgrep_file_type_completion_retains_exact_search_arguments(self):
        query = self.root / 'rg-query'
        argv = self.root / 'rg-argv'
        self.fake('rg', f'''
if [ "$#" = 2 ] && [ "$1" = --no-config ] && [ "$2" = --type-list ]; then
    printf '%s\\0' "$@" > {shlex.quote(str(query))}
    printf '%s\\n' 'ruby: *.rb' 'rust: *.rs, Cargo.toml'
else
    printf '%s\\0' "$@" > {shlex.quote(str(argv))}
fi
''')
        (self.root / 'pattern file').touch()
        self.assertEqual(self.names(b'rg --type-not ru'), ['ruby', 'rust'])
        self.assertEqual(self.names(b'rg -Trus'), ['rust'])
        query.unlink()
        self.assertEqual(self.names(b'rg --color ne'), ['never'])
        self.assertEqual(self.names(b'rg --file pat'), ['pattern file'])
        self.assertEqual(self.names(b'rg -- --type=ru'), [])
        self.assertEqual(request(self.root, b'rg --type=ru', env=self.env,
                                 disabled_providers=['rg'])['candidates'], [])
        self.assertFalse(query.exists())
        self.assertFalse(argv.exists())

        with Session(self.id(), columns=100, env_override={'PATH': self.env['PATH']}) as shell:
            prefix = 'rg --type=rus'
            suffix = """ 'todo?' 'source tree'"""
            draft = prefix + 'OLD' + suffix
            shell.type(draft)
            shell.send(b'\x1b[D' * (len(draft) - len(prefix)))
            shell.expect_input(draft, cursor_column=2 + len(prefix))
            shell.press('Tab')
            shell.expect_screen(lambda s: any('> rust  ripgrep file type' in row for row in s.display),
                                'ripgrep type selected')
            self.assertEqual(query.read_bytes(), b'--no-config\0--type-list\0')
            self.assertFalse(argv.exists())
            shell.press('Enter')
            completed = 'rg --type=rust'
            shell.expect_input(completed + suffix, cursor_column=2 + len(completed))
            self.assertEqual(shell.submit().status, 0)
            self.assertEqual(argv.read_bytes(), b'--type=rust\0todo?\0source tree\0')

        self.fake('rg', "printf '%s\\n' 'rust: *.rs' 'malformed output'")
        response = request(self.root, b'rg --type=ru', env=self.env)
        self.assertEqual(response['outcome'], 'invalid_data')
        self.assertEqual(response['candidates'], [])

    def test_git_worktree_source_completes_exact_arguments_without_moving(self):
        query = self.root / 'worktree-query'
        argv = self.root / 'worktree-argv'
        self.fake('git', f'''
if [ "$1" = -C ] && [ "$3 $4 $5 $6" = "worktree list --porcelain -z" ]; then
    printf '%s\\0' "$@" > {shlex.quote(str(query))}
    printf '%s\\0' "worktree /registered/main" "HEAD 123" "" \\
        "worktree /registered/topic team's tree" "HEAD 123" "detached" "" \\
        "worktree /registered/topic locked" "HEAD 123" "locked reason here" ""
elif [ "$1" = -C ] && [ "$3 $4" = "worktree move" ]; then
    printf '%s\\0' "$@" > {shlex.quote(str(argv))}
fi
''')
        prefix = b'git -C "project repo" worktree '
        self.assertEqual(self.names(b'git workt'), ['worktree'])
        self.assertEqual(self.names(prefix + b'lo'), ['lock'])
        self.assertEqual(self.names(prefix + b'lock /registered/'), ["/registered/topic team's tree"])
        self.assertEqual(self.names(prefix + b'unlock /registered/'), ['/registered/topic locked'])
        query.unlink()
        self.assertEqual(self.names(prefix + b'move /registered/source /registered/'), [])
        self.assertEqual(self.names(prefix + b'lock --reason /registered/'), [])
        self.assertFalse(query.exists())

        with Session(self.id(), columns=120, env_override={'PATH': self.env['PATH']}) as shell:
            active = 'git -C "project repo" worktree move -- /registered/topic\\ team'
            suffix = ' destination'
            draft = active + 'OLD' + suffix
            shell.type(draft)
            shell.send(b'\x1b[D' * (len(draft) - len(active)))
            shell.expect_input(draft, cursor_column=2 + len(active))
            shell.press('Tab')
            shell.expect_screen(lambda s: any("topic team's tree  Linked worktree" in row
                                              for row in s.display), 'registered worktree path')
            self.assertEqual(query.read_bytes(), b'-C\0project repo\0worktree\0list\0--porcelain\0-z\0')
            self.assertFalse(argv.exists())
            shell.press('Enter')
            completed = """git -C "project repo" worktree move -- '/registered/topic team'\\''s tree'"""
            shell.expect_input(completed + suffix, cursor_column=2 + len(completed))
            self.assertFalse(argv.exists())
            self.assertEqual(shell.submit().status, 0)
            self.assertEqual(argv.read_bytes(),
                             b"-C\0project repo\0worktree\0move\0--\0/registered/topic team's tree\0destination\0")

        self.fake('git', r"""printf '%s\0' 'worktree /registered/main' '' 'worktree /registered/truncated'""")
        response = request(self.root, b'git worktree remove /registered/', env=self.env)
        self.assertEqual(response['outcome'], 'invalid_data')
        self.assertEqual(response['candidates'], [])

    def test_cmake_directory_and_configuration_complete_exact_arguments(self):
        (self.root / 'tree directory').mkdir()
        (self.root / 'tree-file.cmake').touch()
        self.assertEqual(self.names(b'cmake -S tr'), ['tree directory/'])
        self.assertEqual(self.names(b'cmake -Btr'), ['tree directory/'])
        self.assertEqual(self.names(b'cmake --install tr'), ['tree directory/'])
        self.assertIn('tree-file.cmake', self.names(b'cmake --toolchain tr'))
        self.assertEqual(self.names(b'cmake --build tree --config Rel'), ['RelWithDebInfo', 'Release'])
        self.assertEqual(self.names(b'cmake --install tree --config De'), ['Debug'])
        self.assertEqual(self.names(b'cmake --build tree --con'), ['--config'])
        self.assertEqual(self.names(b'cmake -S tree --con'), [])
        self.assertEqual(self.names(b'cmake --build tree -- --con'), [])
        self.assertEqual(request(self.root, b'cmake --build tree --config Rel',
                                 disabled_providers=['cmake'])['candidates'], [])

        argv = self.root / 'cmake-argv'
        self.fake('cmake', f"printf '%s\\0' \"$@\" > {shlex.quote(str(argv))}")
        with Session(self.id(), env_override={'PATH': self.env['PATH']}) as shell:
            (shell.cwd / "team's build").mkdir()
            (shell.cwd / 'team-file').touch()
            prefix = 'cmake --build team'
            draft = prefix + 'OLD --config Deb'
            shell.type(draft)
            shell.send(b'\x1b[D' * (len(draft) - len(prefix)))
            shell.expect_input(draft, cursor_column=2 + len(prefix))
            shell.press('Tab')
            shell.expect_screen(lambda s: any("> team's build/" in row for row in s.display),
                                'CMake build directory selected')
            self.assertFalse(any('team-file' in row for row in shell.screen.display))
            shell.press('Enter')
            completed = "cmake --build 'team'\\''s build/'"
            shell.expect_input(completed + ' --config Deb', cursor_column=2 + len(completed))
            shell.press('End')
            shell.press('Tab')
            shell.expect_screen(lambda s: any('> Debug  Debug build' in row for row in s.display),
                                'CMake configuration selected')
            self.assertFalse(argv.exists())
            shell.press('Enter')
            shell.expect_input(completed + ' --config Debug ')
            self.assertFalse(argv.exists())
            self.assertEqual(shell.submit().status, 0)
            self.assertEqual(argv.read_bytes(), b"--build\0team's build/\0--config\0Debug\0")

    def test_make_targets_complete_exact_arguments_without_running_make(self):
        argv = self.root / 'make-argv'
        self.fake('make', f"printf '%s\\0' \"$@\" > {shlex.quote(str(argv))}")
        with Session(self.id(), env_override={'PATH': self.env['PATH']}) as shell:
            (shell.cwd / 'project rules.mk').write_text(
                '.PHONY: build-app test\nbuild-app:\n\tbuild-accidental:\ntest:\n'
            )
            prefix = 'make -f "project rules.mk" build-a'
            suffix = ' test'
            draft = prefix + 'OLD' + suffix
            shell.type(draft)
            shell.send(b'\x1b[D' * (len(draft) - len(prefix)))
            shell.expect_input(draft, cursor_column=2 + len(prefix))
            shell.press('Tab')
            shell.expect_screen(lambda s: any('build-app' in row and 'Make target' in row
                                              for row in s.display), 'literal Makefile target')
            self.assertFalse(any('build-accidental' in row for row in shell.screen.display))
            self.assertFalse(argv.exists())
            shell.press('Enter')
            completed = """make -f "project rules.mk" 'build-app'"""
            shell.expect_input(completed + suffix, cursor_column=2 + len(completed))
            self.assertFalse(argv.exists())
            self.assertEqual(shell.submit().status, 0)
            self.assertEqual(argv.read_bytes(), b'-f\0project rules.mk\0build-app\0test\0')

        (self.root / 'Makefile').write_text('build-fallback:\n')
        (self.root / 'GNUmakefile').write_text(
            'build-first:\n.PHONY: build-phony\n'
            'build-variable := value\nbuild-recurse-%:\n'
            'ifdef OPTIONAL\nbuild-conditional:\nendif\n'
            'define macro\nbuild-macro:\nendef\ninclude other.mk\n'
        )
        (self.root / 'other.mk').write_text('build-included:\n')
        self.assertEqual(self.names(b'make -n build-'), ['build-first', 'build-phony'])
        self.assertEqual(self.names(b'make build-first build-'), ['build-phony'])
        self.assertEqual(self.names(b'make -f Makefile build-'), ['build-fallback'])
        self.assertEqual(self.names(b'make -C elsewhere build-'), [])
        self.assertEqual(request(self.root, b'make build-', env=self.env,
                                 disabled_providers=['make'])['candidates'], [])

    def test_docker_inspect_bad_discovery_data_keeps_local_candidates(self):
        (self.root / 'api-local').touch()
        for group, row in (
            (b'container', '"api-prod"'),
            (b'image', '{"Repository":"api-prod","Tag":"latest"}'),
        ):
            with self.subTest(group=group):
                self.fake('docker', "printf '%s\\n' " + shlex.quote(row) + " 'invalid JSON'")
                response = request(self.root, b'docker ' + group + b' inspect api', env=self.env)
                self.assertEqual(response['outcome'], 'invalid_data')
                self.assertEqual([c['label'] for c in response['candidates']], ['api-local'])
