"""Check the generated Make dependency graph without changing build artifacts."""
import json
import pathlib
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent


class Build(unittest.TestCase):
    def test_rust_archive_and_profile_changes_trigger_native_relink(self):
        info = json.loads((ROOT/'target/build-info.json').read_text())
        work = ROOT/'target/zsh'/info['build_id']
        archive = ROOT/'target'/info['profile']/'libzsh_rust_module.a'
        stamp = work/'.rust-link-profile'
        for name, directory in [('editor', 'Rzsh'), ('rustdemo', 'RustDemo')]:
            for changed in [archive, stamp]:
                with self.subTest(module=name, changed=changed.name):
                    result = subprocess.run(['make', '-n', '-W', str(changed), name+'.so',
                                             'RUST_LIB='+str(archive), 'RUST_LINK_STAMP='+str(stamp)],
                                            cwd=work/'Src'/directory, capture_output=True, text=True, timeout=5)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn(' -o '+name+'.so ', result.stdout)


if __name__ == '__main__':
    unittest.main()
