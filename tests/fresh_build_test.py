"""Fresh-build runner contracts, using disposable Git repositories/processes."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location('fresh_build', ROOT / 'scripts/fresh_build.py')
fresh = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(fresh)


class FreshBuild(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name).resolve()
        self.root = self.base / 'repo'
        self.root.mkdir()
        self.output = self.base / 'evidence'
        self.output.mkdir()
        self.report = dict(status='running', steps=[])

    def git(self, root, *args):
        return subprocess.check_output(
            ['git', '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
             '-c', 'commit.gpgsign=false', '-C', str(root), *args], stderr=subprocess.STDOUT)

    def repository(self):
        self.git(self.root, 'init')
        (self.root / '.gitignore').write_text('target/\nignored\n')
        for name in ('edited', 'deleted', 'executable'):
            (self.root / name).write_text('original')
        self.git(self.root, 'add', '.')
        self.git(self.root, 'commit', '-m', 'baseline')
        upstream = self.base / 'upstream'
        upstream.mkdir()
        self.git(upstream, 'init')
        (upstream / 'pinned').write_text('pinned content')
        self.git(upstream, 'add', '.')
        self.git(upstream, 'commit', '-m', 'pinned')
        self.git(self.root, '-c', 'protocol.file.allow=always', 'submodule',
                 'add', str(upstream), 'vendor/zsh')
        self.git(self.root, 'commit', '-m', 'pin submodule')
        return self.git(upstream, 'rev-parse', 'HEAD').decode().strip()

    def test_snapshot_includes_intended_changes_but_not_outputs_or_submodule_dirt(self):
        revision = self.repository()
        (self.root / 'edited').write_text('uncommitted change')
        (self.root / 'deleted').unlink()
        (self.root / 'new file').write_text('untracked source')
        (self.root / 'executable').chmod(0o755)
        (self.root / 'ignored').write_text('not source')
        (self.root / 'target').mkdir()
        (self.root / 'target/preexisting').write_text('keep me')
        zsh = self.root / 'vendor/zsh'
        (zsh / 'pinned').write_text('a different commit')
        self.git(zsh, 'commit', '-am', 'advance working submodule')
        (zsh / 'pinned').write_text('dirty content')
        destination = self.output / 'snapshot'
        fresh.snapshot(self.root, destination, self.output, self.report)
        self.assertEqual((destination / 'edited').read_text(), 'uncommitted change')
        self.assertEqual((destination / 'new file').read_text(), 'untracked source')
        self.assertFalse((destination / 'deleted').exists())
        self.assertFalse((destination / 'ignored').exists())
        self.assertFalse((destination / 'target').exists())
        self.assertTrue(os.access(destination / 'executable', os.X_OK))
        self.assertEqual((destination / 'vendor/zsh/pinned').read_text(), 'pinned content')
        self.assertEqual(self.report['source']['zsh_revision'], revision)
        self.assertEqual(self.report['source']['deleted'], ['deleted'])
        self.assertFalse((destination / 'vendor/zsh/.git/objects/info/alternates').exists())
        self.assertEqual((self.root / 'target/preexisting').read_text(), 'keep me')
        self.assertEqual((zsh / 'pinned').read_text(), 'dirty content')
        first = self.report['source']['sha256']
        (self.root / 'target/preexisting').write_text('output changes do not change identity')
        fresh.snapshot(self.root, self.output / 'second', self.output, self.report)
        self.assertEqual(first, self.report['source']['sha256'])
        (self.root / 'edited').write_text('another source change')
        fresh.snapshot(self.root, self.output / 'third', self.output, self.report)
        self.assertNotEqual(first, self.report['source']['sha256'])

    def test_escaping_source_symlink_is_rejected(self):
        self.repository()
        (self.root / 'escape').symlink_to('../outside')
        with self.assertRaisesRegex(RuntimeError, 'symlink escapes'):
            fresh.snapshot(self.root, self.output / 'snapshot', self.output, self.report)

    def test_step_failure_and_missing_executable_retain_logs_without_retry(self):
        for name, command, error in (
            ('nonzero', [sys.executable, '-c', 'print("FAILURE DIAGNOSTIC"); exit(7)'], RuntimeError),
            ('missing', [str(self.base / 'missing-command')], FileNotFoundError),
        ):
            with self.subTest(name=name), self.assertRaises(error):
                fresh.run_step(self.output, self.report, name, command, self.root)
            report = json.loads((self.output / 'report.json').read_text())
            self.assertEqual(report['steps'][-1]['status'], 'failed')
            self.assertTrue((self.output / report['steps'][-1]['log']).read_text())
        self.assertEqual(len(self.report['steps']), 2)
        self.assertIn('FAILURE DIAGNOSTIC', (self.output / 'logs/nonzero.log').read_text())
        self.assertEqual(self.report['steps'][0]['returncode'], 7)

    def test_deadline_failure_is_recorded_and_process_is_reaped(self):
        pidfile = self.root / 'child.pid'
        with self.assertRaises(subprocess.TimeoutExpired):
            fresh.run_step(self.output, self.report, 'timeout',
                           [sys.executable, '-c',
                            'import os, pathlib, time; pathlib.Path("child.pid").write_text(str(os.getpid())); time.sleep(60)'],
                           self.root, timeout=.2)
        self.assertEqual(self.report['steps'][0]['status'], 'failed')
        self.assertIn('timed out', (self.output / 'logs/timeout.log').read_text())
        with self.assertRaises(ProcessLookupError):
            os.kill(int(pidfile.read_text()), 0)

    def test_environment_does_not_inherit_shell_config_worker_or_build_flags(self):
        cargo_store = self.base / 'cargo-store'
        (cargo_store / 'registry').mkdir(parents=True)
        (cargo_store / 'config.toml').write_text('personal configuration')
        with patch.dict(os.environ, dict(RZSH_WORKER='/bad/worker', RZSH_CONFIG_DIR='/personal',
                                        RUSTFLAGS='bad-flags', CARGO_TARGET_DIR='/old/outputs',
                                        CARGO_HOME=str(cargo_store),
                                        PYTHONPATH='/personal/python')):
            env = fresh.environment(self.output / 'debug', self.output / 'source', 'debug')
        for name in ('RZSH_WORKER', 'RZSH_CONFIG_DIR', 'RUSTFLAGS', 'PYTHONPATH'):
            self.assertNotIn(name, env)
        self.assertEqual(env['CARGO_TARGET_DIR'], str(self.output / 'source/target'))
        self.assertEqual(env['RZSH_BUILD_PROFILE'], 'debug')
        self.assertNotEqual(env['HOME'], str(Path.home()))
        self.assertTrue(Path(env['HOME']).is_dir())
        self.assertEqual((Path(env['CARGO_HOME']) / 'registry').resolve(), cargo_store / 'registry')
        self.assertFalse((Path(env['CARGO_HOME']) / 'config.toml').exists())
        self.assertEqual(env['GIT_CEILING_DIRECTORIES'], str(self.output))

    def test_preflight_failure_retains_report(self):
        with patch.object(fresh, 'prerequisites', side_effect=RuntimeError('Missing prerequisite: fixture')):
            self.assertEqual(fresh.validate(self.root, self.output, ['debug']), 1)
        report = json.loads((self.output / 'report.json').read_text())
        self.assertEqual(report['status'], 'failed')
        self.assertIn('Missing prerequisite', report['error'])
        self.assertFalse((self.output / 'snapshot').exists())

    def test_build_and_failure_artifacts_are_retained_separately(self):
        target = self.root / 'target'
        artifacts = target / 'test-artifacts/failure'
        artifacts.mkdir(parents=True)
        (artifacts / 'screen.txt').write_text('failure screen')
        (artifacts / 'terminal.bin').write_bytes(b'\x1b[31mfailure')
        (target / 'build-info.json').write_text('{"profile":"debug"}')
        configure = target / 'zsh/fixture-build/config.log'
        configure.parent.mkdir(parents=True)
        configure.write_text('configure diagnostics')
        fresh.retain_evidence(self.root, self.output, 'debug')
        evidence = self.output / 'evidence/debug'
        self.assertEqual((evidence / 'build-info.json').read_bytes(),
                         (target / 'build-info.json').read_bytes())
        self.assertEqual((evidence / 'test-artifacts/failure/terminal.bin').read_bytes(),
                         b'\x1b[31mfailure')
        self.assertEqual((evidence / 'fixture-build-config.log').read_text(), 'configure diagnostics')
        self.assertTrue(artifacts.exists(), 'retention must not move or remove originals')

    def test_existing_output_is_never_overwritten(self):
        sentinel = self.output / 'report.json'
        sentinel.write_text('user data')
        result = subprocess.run([sys.executable, str(ROOT / 'scripts/fresh_build.py'),
                                 '--output-dir', str(self.output)], capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('already exists', result.stderr)
        self.assertEqual(sentinel.read_text(), 'user data')


if __name__ == '__main__':
    unittest.main()
