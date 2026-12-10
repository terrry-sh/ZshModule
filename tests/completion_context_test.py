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

    def test_docker_inspect_bad_discovery_data_keeps_local_candidates(self):
        self.fake('docker', 'printf \'%s\\n\' \'"api-prod"\' \'invalid JSON\'')
        (self.root / 'api-local').touch()
        response = request(self.root, b'docker container inspect api', env=self.env)
        self.assertEqual(response['outcome'], 'invalid_data')
        self.assertEqual([c['label'] for c in response['candidates']], ['api-local'])
