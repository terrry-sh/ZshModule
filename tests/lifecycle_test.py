#!/usr/bin/env python3
"""Startup isolation, diagnostics and module lifecycle."""
import json
import os
import pathlib
import shutil
import subprocess
import tempfile
import unittest
from support.legacy import ROOT, Shell
from support.session import Session


class Lifecycle(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.temp.name)
        self.env = dict(os.environ, XDG_CONFIG_HOME=str(self.root/'config'), XDG_STATE_HOME=str(self.root/'state'))
        for name in ('RZSH_CONFIG_DIR', 'RZSH_STATE_DIR', 'RZSH_WORKER'):
            self.env.pop(name, None)

    def tearDown(self):
        self.temp.cleanup()

    def run_cli(self, *args):
        return subprocess.run([str(ROOT/'target/bin/rzsh'), *args], env=self.env,
                              capture_output=True, timeout=5)

    def test_noninteractive_and_stock_isolation(self):
        result = self.run_cli('-c', 'zmodload; print RESULT:$((6*7))')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn(b'rzsh/editor', result.stdout)
        self.assertIn(b'RESULT:42', result.stdout)
        result = self.run_cli('--stock', '-c', 'zmodload zsh/zle; zmodload')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b'zsh/zle', result.stdout)
        self.assertNotIn(b'rzsh/editor', result.stdout)

    def test_relocated_single_file_interactive_and_worker(self):
        directory = self.root / 'standalone shell 界'
        directory.mkdir()
        exe = directory / 'rzsh'
        shutil.copy2(ROOT/'target/bin/rzsh', exe)
        with Session(self.id(), launcher=exe, config='suggestions=false\n') as shell:
            shell.check_result(shell.capture(
                '[[ ! -o restricted && $#module_path == 0 ]] && '
                'zmodload -e rzsh/editor zsh/datetime && print BUILTIN'),
                stdout=b'BUILTIN\n', stderr=b'')
            (shell.cwd/'relocated-file').touch()
            shell.type('cat relocated-f')
            shell.press('Tab')
            shell.expect_screen(lambda s: any('relocated-file' in row for row in s.display),
                                'self-spawned completion worker')
            shell.press('Enter')
            shell.expect_input('cat relocated-file ')
            shell.check_result(shell.submit())
            shell.exit()
        self.assertEqual(list(directory.iterdir()), [exe])

    def test_editor_cannot_be_replaced_or_unloaded_mid_session(self):
        shell = Shell(self.root)
        try:
            shell.command('zmodload zsh/zle; print LOAD_STATUS:$?', b'\r\nLOAD_STATUS:1\r\n')
            shell.command('zmodload -u rzsh/editor; print UNLOAD_STATUS:$?', b'\r\nUNLOAD_STATUS:1\r\n')
            shell.command('print EDITOR_ALIVE', b'\r\nEDITOR_ALIVE\r\n')
        finally:
            shell.close()

    def test_doctor_and_nonoverwriting_initializer(self):
        result = self.run_cli('doctor', '--json')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(all(c['passed'] for c in json.loads(result.stdout)['checks']))
        self.assertFalse((self.root/'config').exists())
        self.assertEqual(self.run_cli('init').returncode, 0)
        config = self.root/'config/rzsh/config.toml'
        config.write_text('ascii=true\n')
        self.assertEqual(self.run_cli('init').returncode, 0)
        self.assertEqual(config.read_text(), 'ascii=true\n')
        config.write_text('unsupported=true\n')
        self.assertEqual(self.run_cli('doctor').returncode, 1)

    def test_configure_prints_the_local_page_without_writing_settings(self):
        self.env['XDG_CACHE_HOME'] = str(self.root/'cache')
        result = self.run_cli('configure', '--print-path')
        self.assertEqual(result.returncode, 0, result.stderr)
        page = self.root / 'cache/rzsh/configure.html'
        self.assertEqual(result.stdout, os.fsencode(page) + b'\n')
        self.assertEqual(page.read_bytes(), (ROOT/'examples/configure.html').read_bytes())
        result = self.run_cli('configure', '--unknown')
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn(b'Usage: rzsh configure', result.stderr)
        self.assertFalse((self.root/'config').exists())
        self.assertFalse((self.root/'state').exists())


if __name__ == '__main__':
    unittest.main()
