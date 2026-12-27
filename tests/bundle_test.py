"""M8a: local archive integrity, relocation and real-shell smoke without build paths."""
import copy
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import bundle_runtime as runtime
import package_bundle as packaging
from support.session import Session

ARCHIVE = None


class Bundle(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.area = tempfile.TemporaryDirectory(prefix='rzsh-bundle-relocation-')
        cls.addClassCleanup(cls.area.cleanup)
        cls.base = Path(cls.area.name).resolve()
        archive = ARCHIVE
        if archive is None:
            # Fast integration fixture only. The public packager has no existing-
            # output mode, and its separate --archive gate uses a fresh build.
            info = json.loads((ROOT / 'target/build-info.json').read_text())
            if info['profile'] != 'release':
                raise unittest.SkipTest('Local bundle assembly fixture requires a release build')
            provenance = dict(source=dict(kind='integration-fixture-not-fresh',
                                          zsh_revision=info['zsh_revision']),
                              build=dict(origin='integration-fixture-not-fresh'))
            staged = cls.base / 'staged'
            packaging.assemble(ROOT, staged, provenance, dict(os.environ))
            archive = cls.base / 'fixture.tar.gz'
            packaging.archive_bundle(staged, archive)
            shutil.rmtree(staged)  # Only this class's newly created fixture.
        extracted = packaging.extract_archive(archive, cls.base / 'extracted path with spaces')
        first = extracted / 'bin/rzsh'
        env = dict(os.environ, HOME=str(cls.base))
        env.pop('RZSH_WORKER', None)
        result = subprocess.run([str(first), '--stock', '-c', 'print BEFORE_MOVE'], env=env,
                                capture_output=True, timeout=10)
        if (result.returncode, result.stdout) != (0, b'BEFORE_MOVE\n'):
            raise AssertionError((result.returncode, result.stdout, result.stderr))
        cls.bundle = cls.base / 'moved bundle 界 with spaces'
        extracted.rename(cls.bundle)
        extracted.parent.rmdir()
        cls.launcher = cls.bundle / 'bin/rzsh'
        cls.shim = cls.base / 'runtime-prerequisites'
        cls.shim.mkdir()
        # A separately installed interpreter and OS tools, but no build tools or
        # providers. Never make the repository's venv a runtime dependency.
        (cls.shim / 'python3').symlink_to(sys._base_executable)
        (cls.shim / 'dirname').symlink_to('/usr/bin/dirname')
        (cls.shim / 'mkdir').symlink_to('/bin/mkdir')

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='rzsh-bundle-home-')
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name)
        self.env = dict(HOME=str(self.home), PATH=str(self.shim), TERM='xterm-256color',
                        LANG='en_US.UTF-8', LC_ALL='en_US.UTF-8')

    def cli(self, *args, **overrides):
        return subprocess.run([str(self.launcher), *args], env=dict(self.env, **overrides),
                              cwd=self.home, capture_output=True, timeout=15)

    def test_manifest_identifies_source_tools_artifacts_and_required_notices(self):
        manifest = runtime.verify(self.bundle)
        self.assertEqual(manifest['bundle_id'], runtime.digest(
            {key: value for key, value in manifest.items() if key != 'bundle_id'}))
        self.assertGreater(len(manifest['inventory']['files']), 30)
        self.assertEqual(manifest['build']['worker_protocol'], 3)
        self.assertEqual(manifest['runtime']['architecture'], 'arm64')
        self.assertTrue(manifest['runtime']['minimum_macos'])
        self.assertTrue(all(lib.startswith(('/usr/lib/', '/System/Library/'))
                            for lib in manifest['runtime']['system_libraries']))
        self.assertTrue(all(p['license'] and p['checksum'] and p['notices']
                            for p in manifest['dependencies']))
        self.assertIn('not grant redistribution', (self.bundle / 'share/licenses/NOTICE.txt').read_text())
        self.assertTrue((self.bundle / 'share/licenses/rust-toolchain/COPYRIGHT-library.html').is_file())
        self.assertIn('Zsh Development Group', (self.bundle / 'share/licenses/zsh/LICENCE').read_text())
        if ARCHIVE is not None:
            self.assertEqual(manifest['build']['origin'], 'isolated-source-build')
            source = manifest['source']
            self.assertTrue(source['head'] and source['sha256'] and source['zsh_archive_sha256'])
            paths = {entry['path'] for entry in source['files']}
            self.assertTrue({'Cargo.lock', 'scripts/build.py', 'src/bridge.rs',
                             'crates/rzsh-core/src/editor.rs', 'scripts/package_bundle.py'} <= paths)
            self.assertFalse(any(path.startswith(('target/', '.git/')) for path in paths))
            self.assertTrue(manifest['build']['tools']['rustc -Vv'])
            self.assertTrue(manifest['build']['python'])
            self.assertTrue(manifest['build']['platform'])
        changed = copy.deepcopy(manifest)
        changed.pop('bundle_id')
        changed['source']['fixture-change'] = True
        self.assertNotEqual(runtime.digest(changed), manifest['bundle_id'])

    def test_configure_prints_the_packaged_page_without_writing_settings(self):
        if ARCHIVE is not None:
            paths = {entry['path'] for entry in runtime.verify(self.bundle)['source']['files']}
            if 'examples/configure.html' not in paths:
                self.skipTest('Archive source predates rzsh configure')
        page = self.bundle / 'share/configure.html'
        result = self.cli('configure', '--print-path')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, os.fsencode(page) + b'\n')
        self.assertIn('Generated TOML', page.read_text(encoding='utf-8'))
        self.assertFalse((self.home / '.config').exists())
        self.assertFalse((self.home / '.local').exists())

    def test_moved_bundle_can_inspect_completions(self):
        if ARCHIVE is not None and 'rzsh completions inspect' not in (
            self.bundle / 'libexec/bundle_runtime.py'
        ).read_text():
            self.skipTest('Archive predates rzsh completions inspect')
        result = self.cli('completions', 'inspect', 'rustc --edition=2024')
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report['outcome'], 'success')
        self.assertEqual([item['label'] for item in report['candidates']], ['2024'])
        self.assertFalse((self.home / '.config').exists())
        self.assertFalse((self.home / '.local').exists())

    def test_moved_stock_noninteractive_and_doctor_use_only_bundle_components(self):
        script = '[[ ! -o restricted ]] || exit 91; print -r -- "$MODULE_PATH"; print -r -- "$FPATH"; print -r -- "$RZSH_WORKER"; print RESULT:$((6*7)); zmodload'
        result = self.cli('-c', script)
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = result.stdout.splitlines()
        self.assertEqual(lines[:4], [
            os.fsencode(self.bundle / 'lib/zsh'),
            os.fsencode(self.bundle / 'share/zsh/functions'),
            os.fsencode(self.bundle / 'libexec/rzsh-worker'), b'RESULT:42'])
        self.assertNotIn(b'rzsh/editor', lines[4:])
        result = self.cli('--stock', '-c', 'zmodload zsh/zle || exit; print STOCK_OK; zmodload')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b'STOCK_OK\n', result.stdout)
        self.assertIn(b'zsh/zle\n', result.stdout)
        self.assertNotIn(b'rzsh/editor', result.stdout)
        result = self.cli('doctor', '--json')
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertTrue(all(check['passed'] for check in report['checks']), report)
        self.assertTrue(all(value is None for value in report['providers'].values()))
        self.assertEqual(report['bundle_id'], runtime.verify(self.bundle)['bundle_id'])
        self.assertFalse((self.home / '.config').exists(), 'doctor wrote user config')

    def test_interactive_edit_completion_paste_and_atomic_line_action_after_move(self):
        (self.home / '.zshrc').write_text('print USER_RC > user-rc-ran\n')
        before = (self.home / '.zshrc').read_bytes()
        config = 'suggestions=false\n[keybindings]\nalt-d="duplicate-line"\n'
        init = '''function save { printf '%s\\0' "$@" > ../stdout 2> ../stderr }
'''
        with Session(self.id(), launcher=self.launcher, config=config, init=init,
                     env_override=dict(self.env), columns=100) as shell:
            shell.type('print MIDDLE')
            shell.press('Left')
            shell.type('X')
            shell.expect_input('print MIDDLXE', cursor_column=len('❯ print MIDDLX'))
            shell.check_result(shell.submit())
            shell.expect_output('MIDDLXE')
            name = "selected space界"
            (shell.cwd / name).touch()
            shell.type('save selected')
            shell.press('Tab')
            shell.expect_screen(lambda s: any(name in row for row in s.display),
                                'relocated real-worker file completion')
            sequence = shell.events[-1][0]
            shell.press('Enter')
            shell.expect_input("save 'selected space界' ")
            self.assertEqual(shell.events[-1][0], sequence)
            shell.check_result(shell.submit())
            self.assertEqual((shell.root / 'stdout').read_bytes(), name.encode() + b'\0')
            (shell.root / 'stdout').unlink()
            payload = b"save '\nA\nB\n'"
            shell.send(b'\x1b[200~' + payload + b'\x1b[201~')
            shell.expect_screen(lambda s: s.display[s.cursor.y].rstrip() == "... '" and s.cursor.x == 5,
                                'relocated complete multiline paste without submission')
            shell.press('Home')
            shell.send(b'\x1b[A')
            shell.press('End')
            shell.send(b'\x1bd')
            shell.expect_screen(lambda s: sum(row.rstrip() == '... B' for row in s.display) == 2,
                                'relocated duplicate-line edit')
            self.assertFalse((shell.root / 'stdout').exists())
            shell.press('Undo')
            shell.expect_screen(lambda s: sum(row.rstrip() == '... B' for row in s.display) == 1,
                                'relocated single-step undo')
            shell.send(b'\x1b/')
            shell.expect_screen(lambda s: sum(row.rstrip() == '... B' for row in s.display) == 2,
                                'relocated redo')
            shell.check_result(shell.submit())
            self.assertEqual((shell.root / 'stdout').read_bytes(), b'\nA\nB\nB\n\0')
            shell.exit()
        self.assertEqual((self.home / '.zshrc').read_bytes(), before)
        self.assertFalse((self.home / 'user-rc-ran').exists())

    def test_missing_mismatched_extra_and_symlink_components_fail_before_execution(self):
        worker = self.bundle / 'libexec/rzsh-worker'
        original, mode = worker.read_bytes(), worker.stat().st_mode & 0o777
        for mutation, message in [('missing', 'missing component'), ('bytes', 'component hash/size/mode mismatch'),
                                  ('mode', 'component hash/size/mode mismatch'), ('symlink', 'symlink')]:
            with self.subTest(mutation=mutation):
                try:
                    worker.unlink()
                    if mutation == 'bytes':
                        worker.write_bytes(b'not a worker')
                        worker.chmod(mode)
                    elif mutation == 'mode':
                        worker.write_bytes(original)
                        worker.chmod(0o644)
                    elif mutation == 'symlink':
                        worker.symlink_to('/bin/false')
                    result = self.cli('-c', 'print MUST_NOT_EXECUTE')
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(message.encode(), result.stderr)
                    self.assertNotIn(b'MUST_NOT_EXECUTE', result.stdout)
                    result = self.cli('doctor', '--json')
                    self.assertNotEqual(result.returncode, 0)
                    self.assertFalse(json.loads(result.stdout)['checks'][0]['passed'])
                finally:
                    if worker.exists() or worker.is_symlink():
                        worker.unlink()
                    worker.write_bytes(original)
                    worker.chmod(mode)
        extra = self.bundle / 'unexpected'
        try:
            extra.write_text('foreign component')
            result = self.cli('--stock', '-c', 'print MUST_NOT_EXECUTE')
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b'unexpected component', result.stderr)
        finally:
            extra.unlink()
        result = self.cli('-c', 'print MUST_NOT_EXECUTE', RZSH_WORKER='/bin/false')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b'override would mix', result.stderr)

    def test_manifest_corruption_and_component_protocol_mismatch_are_explicit(self):
        path = self.bundle / 'manifest.json'
        original = path.read_bytes()
        try:
            path.write_bytes(b'malformed')
            result = self.cli('doctor', '--json')
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(json.loads(result.stdout)['checks'][0]['passed'])
            manifest = json.loads(original)
            manifest['build']['worker_protocol'] = 2
            manifest.pop('bundle_id')
            manifest['bundle_id'] = runtime.digest(manifest)
            path.write_text(json.dumps(manifest))
            result = self.cli('--stock')
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b'unsupported bundle worker protocol', result.stderr)
        finally:
            path.write_bytes(original)

    def test_initializer_is_explicit_nonoverwriting_and_bundle_is_read_only(self):
        before = runtime.inventory(self.bundle)
        result = self.cli('init')
        self.assertEqual(result.returncode, 0, result.stderr)
        config = self.home / '.config/rzsh/config.toml'
        self.assertEqual(config.stat().st_mode & 0o777, 0o600)
        config.write_text('ascii=true\n')
        result = self.cli('init')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(config.read_text(), 'ascii=true\n')
        self.assertEqual(runtime.inventory(self.bundle), before)

    def test_archive_rejects_traversal_links_and_existing_destinations(self):
        for index, name in enumerate(('../outside', '/absolute', 'rzsh/link')):
            archive = self.home / f'unsafe-{index}.tar.gz'
            with tarfile.open(archive, 'w:gz') as stream:
                item = tarfile.TarInfo(name)
                if index == 2:
                    item.type, item.linkname = tarfile.SYMTYPE, '/outside'
                else:
                    item.size = 1
                stream.addfile(item, io.BytesIO(b'x') if index != 2 else None)
            with self.assertRaises(ValueError):
                packaging.extract_archive(archive, self.home / f'extracted-{index}')
            self.assertFalse((self.home / f'extracted-{index}').exists())
        result = subprocess.run([sys.executable, str(ROOT / 'scripts/package_bundle.py'),
                                 '--output-dir', str(self.home)], capture_output=True, timeout=10)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b'already exists', result.stderr)
        self.assertFalse((self.home / 'report.json').exists())


if __name__ == '__main__':
    if '--archive' in sys.argv:
        at = sys.argv.index('--archive')
        ARCHIVE = Path(sys.argv[at + 1]).resolve()
        del sys.argv[at:at + 2]
    unittest.main(verbosity=2)
