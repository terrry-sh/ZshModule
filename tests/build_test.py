"""Check the selected native build and its Make dependency graph."""
import json
import pathlib
import platform
import subprocess
import tempfile
import unittest
from support.legacy import Shell
from support.session import Session

ROOT = pathlib.Path(__file__).resolve().parent.parent


class Build(unittest.TestCase):
    def test_rust_archive_and_profile_changes_trigger_native_relink(self):
        info = json.loads((ROOT/'target/build-info.json').read_text())
        work = ROOT/'target/zsh'/info['build_id']
        archive = ROOT/'target'/info['profile']/'libzsh_rust_module.a'
        stamp = work/'.rust-link-profile'
        for changed in [archive, stamp]:
            with self.subTest(changed=changed.name):
                result = subprocess.run(['make', '-n', '-W', str(changed), 'zsh',
                                         'RUST_LIB='+str(archive), 'RUST_LINK_STAMP='+str(stamp)],
                                        cwd=work/'Src', capture_output=True, text=True, timeout=5)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(' -o zsh ', result.stdout)

    def test_ansi_build_has_no_terminal_library_dependency(self):
        info = json.loads((ROOT/'target/build-info.json').read_text())
        if info.get('terminal') != 'ansi':
            self.skipTest('requires an ANSI build')
        executable = ROOT/'target'/info['profile']/'rzsh'
        system = platform.system()
        if system == 'Darwin':
            command = ['otool', '-L', executable]
        elif system == 'Linux':
            command = ['ldd', executable]
        else:
            self.skipTest(f'no dependency inspector configured for {system}')
        dependencies = subprocess.check_output(command, text=True, timeout=5)
        self.assertNotRegex(dependencies, r'\blib(?:n?curses|tinfo|termcap)')
        subprocess.run([
            executable, '--stock', '-c',
            'zmodload zsh/zle || exit 1; '
            'for module in zsh/curses zsh/termcap zsh/terminfo; do '
            '  if zmodload "$module" 2>/dev/null; then exit 1; fi; '
            'done',
        ], check=True, timeout=5)

    def test_ansi_editor_runs_without_a_terminal_description(self):
        info = json.loads((ROOT/'target/build-info.json').read_text())
        if info.get('terminal') != 'ansi':
            self.skipTest('requires an ANSI build')
        with Session(self.id(), env_override={'TERM': 'rzsh-test-ansi-no-entry'}) as shell:
            shell.type('print -- axb')
            shell.press('Left')
            shell.press('Backspace')
            shell.expect_input('print -- ab', cursor_column=len('❯ print -- a'))
            shell.check_result(shell.submit())
            shell.expect_output('ab')
            self.assertNotIn(b"can't find terminal definition", shell.raw)
            shell.exit()

    def test_ansi_stock_zle_edits_without_a_terminal_description(self):
        info = json.loads((ROOT/'target/build-info.json').read_text())
        if info.get('terminal') != 'ansi':
            self.skipTest('requires an ANSI build')
        with tempfile.TemporaryDirectory() as directory:
            shell = Shell(
                pathlib.Path(directory),
                args=('--stock', '-ic', "text=; vared -p '❯ ' text; print -r -- VALUE:$text"),
                env_override={'TERM': 'rzsh-test-ansi-no-entry'},
            )
            try:
                shell.send(b'acb\x1b[D\x7f\r')
                shell.until(b'\r\nVALUE:ab\r\n')
                self.assertNotIn(b"can't find terminal definition", shell.output)
            finally:
                shell.close()


if __name__ == '__main__':
    unittest.main()
