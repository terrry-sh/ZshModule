"""Pure M8a identity/extraction contracts; no native build or install required."""
import hashlib
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import bundle_runtime as runtime
import package_bundle as packaging


class BundleContracts(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='rzsh-bundle-contract-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_source_identity_detects_bytes_modes_extra_files_and_revision_changes(self):
        source = self.root / 'source'
        source.mkdir()
        path = source / 'edited'
        path.write_bytes(b'complete input')
        entry = dict(path='edited', kind='file', mode=stat.S_IMODE(path.stat().st_mode),
                     sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        identity = dict(files=[entry], zsh_revision='pinned')
        def checked(revision=b'pinned\n'):
            with patch.object(packaging.fresh, 'git', side_effect=[revision, b'archive bytes']):
                return packaging.verify_source(source, identity)
        result = checked()
        self.assertEqual(result['zsh_archive_sha256'], hashlib.sha256(b'archive bytes').hexdigest())
        path.write_bytes(b'different Rust inputs')
        with self.assertRaisesRegex(RuntimeError, 'Source changed'):
            checked()
        path.write_bytes(b'complete input')
        path.chmod(0o755 if entry['mode'] != 0o755 else 0o644)
        with self.assertRaisesRegex(RuntimeError, 'Source changed'):
            checked()
        path.chmod(entry['mode'])
        (source / 'unrecorded').write_text('must not be silently omitted')
        with self.assertRaisesRegex(RuntimeError, 'inventory changed'):
            checked()
        (source / 'unrecorded').unlink()
        with self.assertRaisesRegex(RuntimeError, 'Zsh source revision changed'):
            checked(b'other\n')

    def test_inventory_digest_includes_modes_bytes_and_relative_names_not_location(self):
        source = self.root / 'first'
        source.mkdir()
        (source / 'file').write_text('data')
        before = runtime.inventory(source)
        moved = self.root / 'moved space 界'
        source.rename(moved)
        self.assertEqual(runtime.inventory(moved), before)
        (moved / 'file').chmod(0o755)
        self.assertNotEqual(runtime.digest(runtime.inventory(moved)), runtime.digest(before))
        (moved / 'link').symlink_to('/outside')
        with self.assertRaisesRegex(ValueError, 'symlink'):
            runtime.inventory(moved)

    def test_lockfile_registry_checksums_are_strict_and_standard_library_only(self):
        values = packaging.registry_checksums(ROOT / 'Cargo.lock')
        self.assertGreater(len(values), 10)
        self.assertTrue(all(len(checksum) == 64 for checksum in values.values()))
        lock = self.root / 'Cargo.lock'
        base = '[[package]]\nname = "fixture"\nversion = "1.0"\nsource = "registry+fixture"\n'
        for content in (base, base + 'checksum = "bad"\n',
                        base.replace('registry+fixture', 'registry+fixture\\escape'),
                        base + 'name = "duplicate"\nchecksum = "' + 'a' * 64 + '"\n'):
            lock.write_text(content)
            with self.assertRaises(RuntimeError):
                packaging.registry_checksums(lock)

    def test_runtime_bootstrap_does_not_allow_ambient_worker_overrides(self):
        home = str(self.root)
        with patch.dict(os.environ, dict(HOME=home, RZSH_WORKER='/foreign/worker')):
            with self.assertRaisesRegex(ValueError, 'override would mix'):
                runtime.environment(self.root)
        with patch.dict(os.environ, dict(HOME=home, RZSH_WORKER=''), clear=True):
            env = runtime.environment(self.root)
        self.assertEqual(env['ZDOTDIR'], str(self.root / 'profile'))
        self.assertEqual(env['RZSH_WORKER'], str(self.root / 'libexec/rzsh-worker'))
        self.assertNotIn('MODULE_PATH', env, 'never import security-sensitive module_path through environment')
        self.assertEqual(env['RZSH_CONFIG_DIR'], str(self.root / '.config/rzsh'))

    def test_unsafe_native_build_paths_fail_before_tools_or_shell_interpolation(self):
        for name in ('with space', 'literal;command', 'literal$variable', 'literal`command`', '界'):
            with self.subTest(name=name):
                output = self.root / name
                output.mkdir()
                with patch.object(packaging.fresh, 'prerequisites') as preflight:
                    self.assertEqual(packaging.package(ROOT, output), 1)
                    preflight.assert_not_called()
                report = json.loads((output / 'report.json').read_text())
                self.assertEqual(report['status'], 'failed')
                self.assertIn('ASCII letters/digits', report['error'])
                self.assertEqual(report['steps'], [])


if __name__ == '__main__':
    unittest.main()
