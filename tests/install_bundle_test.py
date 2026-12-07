"""M8b disposable-home lifecycle, ownership, interruption and real-shell leases."""
import copy
import json
import os
from pathlib import Path
import select
import shlex
import signal
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import bundle_runtime as runtime
import install_bundle as manager
import package_bundle as packaging
from support.session import Session

ARCHIVE_A = ARCHIVE_B = None
TEMP = ROOT / 'target'

# Test-only instrumentation in a child process: no production failpoint or
# timing guess. Stop at a named boundary, signal readiness, then SIGKILL from
# the parent. The interrupted process cannot run Python cleanup handlers.
INTERRUPT = r'''
import os, signal, sys
sys.path.insert(0, sys.argv[1])
import install_bundle as m
point, home, argument, writer = sys.argv[2:6]
def stop():
    os.write(int(writer), b'ready')
    os.kill(os.getpid(), signal.SIGSTOP)
if point == 'staged':
    original = m.validate_staged
    def validate(*args):
        result = original(*args)
        stop()
        return result
    m.validate_staged = validate
elif point == 'partial-extract':
    def extract(archive, destination):
        destination.mkdir()
        (destination / 'rzsh').mkdir()
        (destination / 'rzsh/manifest.json').write_bytes(b'{')
        stop()
    m.packaging.extract_archive = extract
else:
    original = m.Installation.commit
    def commit(self, path, state):
        if point == 'before-commit':
            stop()
        original(self, path, state)
        stop()
    m.Installation.commit = commit
area = m.Installation(home)
with area.locked():
    if argument == 'remove':
        area.remove(area.state['previous'])
    elif argument == 'uninstall':
        area.uninstall()
    else:
        area.install(argument)
'''


class Installation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix='m8b-fixtures-', dir=TEMP)
        cls.addClassCleanup(cls.temp.cleanup)
        base = Path(cls.temp.name).resolve()
        if ARCHIVE_A is not None:
            cls.a, cls.b = ARCHIVE_A, ARCHIVE_B
            cls.id_a = manager.archive_info(cls.a)[0]['bundle_id']
            cls.id_b = manager.archive_info(cls.b)[0]['bundle_id']
        else:
            if not (ROOT / 'target/build-info.json').exists() or json.loads(
                    (ROOT / 'target/build-info.json').read_text())['profile'] != 'release':
                raise unittest.SkipTest('Lifecycle assembly fixtures require a release build')
            bundle = base / 'fixture'
            packaging.assemble(ROOT, bundle, dict(
                source=dict(kind='M8b-A/B-metadata-fixtures-not-distinct-builds'),
                build=dict(origin='integration-fixture-not-fresh')), dict(os.environ))
            ids, archives = [], []
            for label in ('A', 'B'):
                marker = bundle / 'share/lifecycle-fixture'
                marker.write_text('Lifecycle metadata fixture ' + label + '\n')
                value = json.loads((bundle / 'manifest.json').read_text())
                value.pop('bundle_id')
                value['source']['lifecycle_fixture'] = label
                value['inventory'] = runtime.inventory(bundle)
                value['bundle_id'] = runtime.digest(value)
                (bundle / 'manifest.json').write_text(json.dumps(value, indent=2) + '\n')
                archive = base / (label + '.tar.gz')
                packaging.archive_bundle(bundle, archive)
                ids.append(value['bundle_id'])
                archives.append(archive)
            cls.a, cls.b = archives
            cls.id_a, cls.id_b = ids
        if cls.id_a == cls.id_b:
            raise AssertionError('Lifecycle requires distinct A/B identities')

    def setUp(self):
        self.area = tempfile.TemporaryDirectory(prefix='m8b-home-', dir=TEMP)
        self.addCleanup(self.area.cleanup)
        self.home = Path(self.area.name).resolve() / 'home space 界'
        self.home.mkdir()
        self.root = self.home / '.local/share/rzsh'
        self.public = self.home / '.local/bin/rzsh'
        self.env = dict(os.environ, HOME=str(self.home))
        for key in ('RZSH_WORKER', 'RZSH_CONFIG_DIR', 'RZSH_STATE_DIR',
                    'XDG_CONFIG_HOME', 'XDG_STATE_HOME', 'PYTHONPATH'):
            self.env.pop(key, None)
        fixtures = {
            '.config/rzsh/config.toml': b'suggestions=false\n',
            '.config/rzsh/abbreviations.toml': b'[abbreviations.keep]\nexpansion="print saved"\n',
            '.local/state/rzsh/history': b': 1700000000:0;print SAVED_HISTORY\n',
            '.zshrc': b'print MUST_NOT_SOURCE_PERSONAL_RC\n',
            '.zshenv': b'# personal startup bytes\n',
            '.profile': b'# personal login bytes\n',
        }
        for name, data in fixtures.items():
            path = self.home / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            path.chmod(0o600)
        self.preserved = {name: (data, 0o600) for name, data in fixtures.items()}

    def preservation(self):
        for name, (data, mode) in self.preserved.items():
            path = self.home / name
            self.assertEqual(path.read_bytes(), data, name)
            self.assertEqual(path.stat().st_mode & 0o777, mode, name)

    def cli(self, *args, fail=None):
        result = subprocess.run(
            [sys.executable, '-B', str(ROOT / 'scripts/install_bundle.py'),
             '--home', str(self.home), *map(str, args)], env=self.env,
            capture_output=True, timeout=60)
        if fail is None:
            self.assertEqual(result.returncode, 0, result.stderr.decode(errors='replace'))
            self.preservation()
            return json.loads(result.stdout)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn(fail, result.stderr.decode(errors='replace'))
        self.preservation()
        return result

    def launch(self, expected):
        result = subprocess.run([str(self.public), '-c',
                                 'print -r -- "$RZSH_INSTALL_VERSION"; print RESULT:$((6*7))'],
                                env=self.env, capture_output=True, timeout=10)
        self.assertEqual((result.returncode, result.stdout), (0, (expected + '\nRESULT:42\n').encode()),
                         result.stderr)

    def interrupted(self, point, argument):
        reader, writer = os.pipe()
        process = subprocess.Popen(
            [sys.executable, '-B', '-c', INTERRUPT, str(ROOT / 'scripts'),
             point, str(self.home), str(argument), str(writer)], env=self.env,
            pass_fds=(writer,), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        os.close(writer)
        try:
            self.assertTrue(select.select([reader], [], [], 50)[0], 'child never reached checkpoint')
            ready = os.read(reader, 5)
            if ready != b'ready':
                out, err = process.communicate(timeout=5)
                self.fail(f'checkpoint failed: {out!r} {err!r}')
            # The child stops itself after readiness; killing it releases flock.
            process.kill()
            out, err = process.communicate(timeout=5)
            self.assertEqual(process.returncode, -signal.SIGKILL, (out, err))
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate(timeout=5)
            os.close(reader)

    def test_install_upgrade_rollback_and_owned_removal_preserve_user_bytes(self):
        first = self.cli('install', self.a)
        self.assertEqual((first['current'], first['previous']), (self.id_a, None))
        self.launch(self.id_a)
        original = runtime.inventory(self.root / 'versions' / self.id_a)
        second = self.cli('install', self.b)
        self.assertEqual((second['current'], second['previous']), (self.id_b, self.id_a))
        self.launch(self.id_b)
        self.assertEqual(runtime.inventory(self.root / 'versions' / self.id_a), original)
        back = self.cli('rollback')
        self.assertEqual((back['current'], back['previous']), (self.id_a, self.id_b))
        self.launch(self.id_a)
        self.assertEqual(self.cli('rollback')['current'], self.id_b)
        self.cli('remove', self.id_b, fail='selected version cannot be removed')
        self.cli('remove', self.id_a)
        self.assertFalse((self.root / 'versions' / self.id_a).exists())
        self.cli('uninstall')
        self.assertFalse(self.root.exists())
        self.assertFalse(self.public.exists())
        self.assertTrue((self.home / '.local/bin').is_dir(), 'uninstall removed unowned parent')

    def test_real_config_is_not_used_for_private_staged_doctor(self):
        path = self.home / '.config/rzsh/config.toml'
        path.write_bytes(b'malformed user configuration [\n')
        self.preserved['.config/rzsh/config.toml'] = (path.read_bytes(), 0o600)
        self.cli('install', self.a)
        self.launch(self.id_a)
        self.cli('uninstall')

    def test_unrelated_launcher_prefix_and_symlinked_parents_are_never_adopted(self):
        self.public.parent.mkdir(parents=True)
        self.public.write_bytes(b'#!/bin/sh\n# unrelated launcher\n')
        self.cli('install', self.a, fail='unrelated launcher')
        self.assertEqual(self.public.read_bytes(), b'#!/bin/sh\n# unrelated launcher\n')
        self.public.unlink()  # This test owns the fixture.
        self.root.mkdir(parents=True, mode=0o700)
        sentinel = self.root / 'foreign'
        sentinel.write_text('keep me')
        self.cli('install', self.a, fail='owner.json')
        self.assertEqual(sentinel.read_text(), 'keep me')
        sentinel.unlink()
        self.root.rmdir()
        outside = self.home.parent / 'outside'
        outside.mkdir()
        self.root.symlink_to(outside, target_is_directory=True)
        self.cli('install', self.a, fail='non-symlink')
        self.assertEqual(list(outside.iterdir()), [])
        self.root.unlink()
        bin_path = self.public.parent
        bin_path.rmdir()
        bin_path.symlink_to(outside, target_is_directory=True)
        self.cli('install', self.a, fail='non-symlink')
        self.assertEqual(list(outside.iterdir()), [])

    def test_modified_public_control_or_payload_files_refuse_removal(self):
        self.cli('install', self.a)
        self.cli('install', self.b)
        for path, message in [(self.public, 'mode'), (self.root / 'selection.json', 'mode')]:
            mode = path.stat().st_mode & 0o777
            path.chmod(0o777)
            self.cli('uninstall', fail=message)
            path.chmod(mode)
        marker = self.root / 'versions' / self.id_a / 'foreign'
        marker.write_text('not installer owned')
        self.cli('remove', self.id_a, fail='unexpected component')
        self.cli('uninstall', fail='unexpected component')
        self.assertEqual(marker.read_text(), 'not installer owned')
        self.assertEqual(self.cli('status')['current'], self.id_b)
        marker.unlink()
        payload = self.root / 'versions' / self.id_a / 'share/config.toml'
        original = payload.read_bytes()
        payload.write_bytes(original + b'# user changed payload\n')
        self.cli('remove', self.id_a, fail='mismatch')
        self.assertTrue(payload.read_bytes().endswith(b'# user changed payload\n'))
        payload.write_bytes(original)
        self.cli('uninstall')

    def test_killed_partial_extraction_staged_validation_and_precommit_keep_old_selection(self):
        self.cli('install', self.a)
        for point in ('partial-extract', 'staged', 'before-commit'):
            with self.subTest(point=point):
                self.interrupted(point, self.b)
                state = self.cli('status')
                self.assertEqual(state['current'], self.id_a)
                self.assertEqual(len(state['pending_transactions']), 1)
                self.launch(self.id_a)
                self.cli('install', self.b, fail='recover explicitly')
                self.cli('recover')
                self.assertFalse((self.root / 'versions' / self.id_b).exists())
                self.launch(self.id_a)
        self.cli('uninstall')

    def test_postcommit_recovery_retains_validated_version_and_resumes_removal(self):
        self.cli('install', self.a)
        self.interrupted('after-commit', self.b)
        self.launch(self.id_b)
        state = self.cli('recover')
        self.assertEqual((state['current'], state['previous']), (self.id_b, self.id_a))
        self.interrupted('after-commit', 'remove')
        self.launch(self.id_b)
        self.cli('recover')
        self.assertFalse((self.root / 'versions' / self.id_a).exists())
        self.interrupted('after-commit', 'uninstall')
        self.cli('recover')
        self.assertFalse(self.root.exists())
        self.assertFalse(self.public.exists())

    def test_recovery_preserves_foreign_staging_data_and_malformed_journals(self):
        self.cli('install', self.a)
        self.interrupted('staged', self.b)
        transaction = next((self.root / 'staging').iterdir())
        path = transaction / 'journal.json'
        original = path.read_bytes()
        path.write_text('malformed JSON')
        self.cli('recover', fail='Expecting value')
        self.assertEqual(path.read_text(), 'malformed JSON')
        path.write_bytes(original)
        journal = json.loads(original)
        bad = copy.deepcopy(journal)
        bad['version'] = '../outside'
        path.write_bytes(manager.encoded(bad))
        self.cli('recover', fail='unsafe transaction version')
        path.write_bytes(original)
        foreign = transaction / 'unpack/rzsh/foreign'
        foreign.write_text('preserve foreign staging bytes')
        self.cli('recover', fail='foreign extraction')
        self.assertEqual(foreign.read_text(), 'preserve foreign staging bytes')
        self.launch(self.id_a)
        foreign.unlink()
        # A schema-valid ID is still not sufficient to authorize a deletion:
        # the journal must describe the exact allowed before/after transition.
        bad = copy.deepcopy(journal)
        bad['next_state']['previous'] = None
        bad['next_state']['versions'].pop(self.id_a)
        path.write_bytes(manager.encoded(bad))
        self.cli('recover', fail='invalid transaction state transition')
        self.assertTrue((self.root / 'versions' / self.id_a).exists())
        path.write_bytes(original)
        self.cli('recover')
        self.cli('uninstall')

    def test_staged_doctor_failure_never_switches_selection(self):
        self.cli('install', self.a)
        area = manager.Installation(self.home)
        with area.locked(), patch.object(manager, 'validate_staged', side_effect=ValueError('fixture doctor failure')):
            with self.assertRaisesRegex(ValueError, 'fixture doctor failure'):
                area.install(self.b)
        self.launch(self.id_a)
        self.cli('recover')
        self.cli('uninstall')

    def test_corrupt_archive_payload_is_never_activated_and_is_explicitly_recoverable(self):
        self.cli('install', self.a)
        extracted = packaging.extract_archive(self.b, Path(self.area.name) / 'corrupt-fixture')
        (extracted / 'libexec/rzsh-worker').write_bytes(b'not the manifested worker')
        archive = Path(self.area.name) / 'corrupt.tar.gz'
        packaging.archive_bundle(extracted, archive)
        self.cli('install', archive, fail='component hash/size/mode mismatch')
        self.assertEqual(self.cli('status')['current'], self.id_a)
        self.launch(self.id_a)
        self.cli('recover')
        self.cli('uninstall')

    def test_running_shell_pins_old_worker_and_lease_blocks_removal_after_upgrade(self):
        self.cli('install', self.a)
        with Session(self.id() + '-old', launcher=self.public, env_override={'HOME': str(self.home)}) as old:
            result = old.capture('print -r -- "$RZSH_INSTALL_VERSION"; print -r -- "$RZSH_WORKER"; print -r -- "$RZSH_INSTALL_LEASE_FD"')
            old.check_result(result)
            lines = result.stdout.splitlines()
            self.assertEqual(lines[:2], [self.id_a.encode(), os.fsencode(
                self.root / 'versions' / self.id_a / 'libexec/rzsh-worker')])
            self.assertGreaterEqual(int(lines[2]), 10)
            self.cli('install', self.b)
            self.cli('remove', self.id_a, fail='version is in use')
            self.cli('uninstall', fail='version is in use')
            nested = shlex.quote(str(self.public)) + ' -c \'print -r -- "$RZSH_INSTALL_VERSION"\''
            result = old.capture(nested)
            old.check_result(result)
            self.assertEqual(result.stdout, (self.id_b + '\n').encode(),
                             'explicit public entry from an old shell must select the new version')
            with Session(self.id() + '-new', launcher=self.public,
                         env_override={'HOME': str(self.home)}) as new:
                result = new.capture('print -r -- "$RZSH_INSTALL_VERSION"; print -r -- "$RZSH_WORKER"')
                new.check_result(result)
                self.assertEqual(result.stdout.splitlines(), [self.id_b.encode(), os.fsencode(
                    self.root / 'versions' / self.id_b / 'libexec/rzsh-worker')])
                new.exit()
            result = old.capture('print -r -- "$RZSH_INSTALL_VERSION"; print -r -- "$RZSH_ROOT"')
            old.check_result(result)
            self.assertEqual(result.stdout.splitlines(), [self.id_a.encode(),
                os.fsencode(self.root / 'versions' / self.id_a)])
            # Force an actual worker request after the upgrade in the old shell.
            old.type('git sw')
            old.press('Tab')
            old.expect_screen(lambda s: any('switch' in row for row in s.display),
                              'old version still serves completion after upgrade')
            old.press('Ctrl-G')
            old.press('Ctrl-C')
            old.expect_input('')
            old.type(':')
            old.check_result(old.submit())
            old.exit()
        self.cli('remove', self.id_a)
        self.cli('uninstall')

    def test_recovery_rejects_foreign_version_data_before_deleting_staging(self):
        self.cli('install', self.a)
        self.interrupted('before-commit', self.b)
        transaction = next((self.root / 'staging').iterdir())
        foreign = self.root / 'versions' / self.id_b / 'foreign'
        foreign.write_text('unregistered version must preserve this')
        self.cli('recover', fail='foreign/modified version file')
        self.assertEqual(foreign.read_text(), 'unregistered version must preserve this')
        self.assertTrue((transaction / 'journal.json').exists())
        self.launch(self.id_a)
        foreign.unlink()
        self.cli('recover')
        self.cli('uninstall')

    def test_cli_requires_explicit_home_and_rollback_requires_a_previous_version(self):
        result = subprocess.run([sys.executable, str(ROOT / 'scripts/install_bundle.py'), 'status'],
                                env=self.env, capture_output=True, timeout=5)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b'--home', result.stderr)
        self.assertFalse(self.root.exists())
        self.cli('install', self.a)
        self.cli('rollback', fail='no previous version')
        self.cli('install', self.a)  # Idempotent install cannot erase rollback state.
        self.assertIsNone(self.cli('status')['previous'])
        self.cli('uninstall')


if __name__ == '__main__':
    for flag, name in (('--archive-a', 'ARCHIVE_A'), ('--archive-b', 'ARCHIVE_B')):
        if flag in sys.argv:
            at = sys.argv.index(flag)
            globals()[name] = Path(sys.argv[at + 1]).resolve()
            del sys.argv[at:at + 2]
    if (ARCHIVE_A is None) != (ARCHIVE_B is None):
        raise SystemExit('Supply both --archive-a and --archive-b')
    unittest.main(verbosity=2)
