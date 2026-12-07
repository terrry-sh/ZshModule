"""F6c: literal SSH -F roots, bounded Include scans and exact host insertion."""
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest

from wcwidth import wcswidth

from completion_options_test import marked
from support.session import Session
from worker_test import request


class SshConfigSelection(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='rzsh-ssh-selection-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.home = self.root / 'home'
        self.ssh = self.home / '.ssh'
        self.ssh.mkdir(parents=True)
        self.cwd = self.root / 'work'
        self.cwd.mkdir()
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        self.env = dict(os.environ, PATH=str(self.bin) + ':/usr/bin:/bin')
        for name in ('ssh', 'sudo'):
            exe = self.bin / name
            exe.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> '
                           + shlex.quote(str(self.root / 'EXECUTED')) + '\nexit 91\n')
            exe.chmod(0o755)
        self.write(self.ssh / 'config', 'Host alias-default\n')
        self.write(self.ssh / 'known_hosts',
                   'known-retained ssh-ed25519 AAA\n|1|hashed ssh-ed25519 AAA\n')
        for path, alias in [
            (self.cwd / 'selected', 'alias-selected'),
            (self.cwd / 'other', 'alias-other'),
            (self.cwd / '=selected', 'alias-equals'),
            (self.cwd / 'none', 'alias-named-none'),
            (self.cwd / '~' / 'selected', 'alias-literal-tilde'),
            (self.home / 'selected', 'alias-home'),
            (self.cwd / 'config space界', "alias space'界"),
        ]:
            self.write(path, 'Host "' + alias + '"\n')

    def write(self, path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def exact(self, source, token, labels, *, kind='host', inserts=None, disabled=()):
        line, cursor = marked(source.encode())
        raw = token.encode()
        starts = [at for at in range(cursor + 1)
                  if line.startswith(raw, at) and cursor <= at + len(raw)]
        self.assertEqual(len(starts), 1, (source, token))
        start = starts[0]
        result = request(self.cwd, line, cursor=cursor, home=self.home,
                         env=self.env, disabled_providers=list(disabled))
        self.assertIn(result['outcome'], ('success', 'no_matches'), source)
        actual = [(c['label'], c['start'], c['end'], bytes(c['insert']), c['kind'])
                  for c in result['candidates']]
        expected = [(label, start, start + len(raw),
                     inserts[label].encode() if inserts else shlex.quote(label).encode(), kind)
                    for label in sorted(labels)]
        self.assertEqual(actual, expected, source)
        self.assertFalse((self.root / 'EXECUTED').exists(), 'SSH or wrapper was executed')
        self.assertFalse((self.cwd / 'MATCH_EXECUTED').exists())
        return result

    def test_literal_roots_follow_cwd_absolute_and_shell_tilde_rules(self):
        cases = [
            ('ssh alias-<CURSOR>', ['alias-default']),
            ('ssh -F selected alias-<CURSOR>', ['alias-selected']),
            ('ssh -F ./selected alias-<CURSOR>', ['alias-selected']),
            ('ssh -Fselected alias-<CURSOR>', ['alias-selected']),
            ('ssh -F=selected alias-<CURSOR>', ['alias-equals']),
            ('ssh -F none alias-<CURSOR>', []),
            ('ssh -Fnone alias-<CURSOR>', []),
            ('ssh -F ./none alias-<CURSOR>', ['alias-named-none']),
            ('ssh -F missing alias-<CURSOR>', []),
            ('ssh -F "" alias-<CURSOR>', []),
            ('ssh -F ~/selected alias-<CURSOR>', ['alias-home']),
            ('ssh -F ~/"selected" alias-<CURSOR>', ['alias-home']),
            ('ssh -F "~/selected" alias-<CURSOR>', ['alias-literal-tilde']),
            ('ssh -F~/selected alias-<CURSOR>', ['alias-literal-tilde']),
            ('ssh -F ~unknown_rzsh_user/selected alias-<CURSOR>', []),
            (f'ssh -F {shlex.quote(str(self.cwd / "other"))} alias-<CURSOR>', ['alias-other']),
        ]
        for source, labels in cases:
            with self.subTest(source=source):
                self.exact(source, 'alias-', labels)
        self.exact('ssh -F none known-<CURSOR>', 'known-', ['known-retained'])
        self.exact('ssh -F missing known-<CURSOR>', 'known-', ['known-retained'])
        self.exact('ssh -F "config space界" "alias sp<CURSOR>OLD" tail',
                   '"alias spOLD"', ["alias space'界"],
                   inserts={"alias space'界": "'alias space'\\''界'"})

    def test_last_selector_wrappers_and_remote_command_boundaries(self):
        cases = [
            ('ssh -F selected -F other alias-<CURSOR>OLD tail', ['alias-other']),
            ('ssh -F other -Fselected alias-<CURSOR>OLD tail', ['alias-selected']),
            ('ssh -F selected -F none alias-<CURSOR>OLD tail', []),
            ('ssh -F none alias-<CURSOR>OLD -F selected tail', ['alias-selected']),
            ('ssh alias-<CURSOR>OLD -F selected tail', ['alias-selected']),
            ('ssh -F selected alias-<CURSOR>OLD -F', []),
            ('ssh alias-<CURSOR>OLD echo -F selected', ['alias-default']),
            ('ssh -F other alias-<CURSOR>OLD echo -F selected', ['alias-other']),
            ('ssh -- alias-<CURSOR>OLD -F selected', ['alias-default']),
            ('ssh -F selected -- alias-<CURSOR>OLD', ['alias-selected']),
            ('ssh > "-Fselected" alias-<CURSOR>OLD', ['alias-default']),
            ('ssh alias-<CURSOR>OLD > output -F selected', ['alias-selected']),
            ('print ignored | ssh -F selected alias-<CURSOR>OLD ; print done', ['alias-selected']),
            ('env MODE=dev sudo -n -u root -- ssh -F selected alias-<CURSOR>OLD tail',
             ['alias-selected']),
            ('ssh -F selected -J alias-<CURSOR>OLD server', ['alias-selected']),
            ('ssh -J alias-<CURSOR>OLD server -F selected', ['alias-selected']),
            ('ssh alias-<CURSOR>OLD ; ssh -F selected ignored', ['alias-default']),
        ]
        for source, labels in cases:
            with self.subTest(source=source):
                self.exact(source, 'alias-OLD', labels)

    def test_F_path_completion_uses_the_same_short_argument_semantics(self):
        cases = [
            ('ssh -F sel<CURSOR>OLD tail', 'selOLD', 'selected', 'selected'),
            ('ssh -Fsel<CURSOR>OLD tail', '-FselOLD', 'selected', '-Fselected'),
            ('ssh -F=sel<CURSOR>OLD tail', '-F=selOLD', '=selected', '-F=selected'),
            ('ssh -F =sel<CURSOR>OLD tail', '=selOLD', '=selected', '=selected'),
            ('ssh -F~/sel<CURSOR>OLD tail', '-F~/selOLD', '~/selected', "'-F~/selected'"),
            ('ssh -F "config sp<CURSOR>OLD" tail', '"config spOLD"',
             'config space界', "'config space界'"),
        ]
        for source, token, label, insert in cases:
            with self.subTest(source=source):
                self.exact(source, token, [label], kind='file', inserts={label: insert})

    def test_alternate_include_paths_use_home_ssh_not_alternate_parent(self):
        alternate = self.cwd / 'alternate/root'
        absolute = self.root / 'absolute'
        self.write(absolute, 'Host alias-absolute\nHost *\n')
        self.write(self.ssh / 'parts/a.conf', 'Host alias-glob-a\nHost *\n')
        self.write(self.ssh / 'parts/b.conf', 'Host alias-glob-b\nHost *\n')
        self.write(self.ssh / 'parts/.hidden.conf', 'Host alias-hidden\nHost *\n')
        self.write(self.cwd / 'alternate/parts/wrong.conf', 'Host alias-wrong-parent\n')
        self.write(self.home / 'home-part', 'Host alias-home-include\nHost *\n')
        self.write(self.ssh / 'cycle', 'Include ' + str(alternate) + '\nHost alias-cycle\nHost *\n')
        self.write(self.ssh / 'private', 'Host alias-private\n')
        self.write(alternate, f'''Include parts/*.conf ~/home-part "{absolute}"
Host alias-root !alias-negated alias-wild*
Include private
Match exec "touch MATCH_EXECUTED"
Include private
Host alias-after-match
Host *
Include cycle
''')
        self.exact('ssh -F alternate/root alias-<CURSOR>', 'alias-', [
            'alias-absolute', 'alias-after-match', 'alias-cycle', 'alias-glob-a',
            'alias-glob-b', 'alias-home-include', 'alias-root'])
        # Alternate root must not cause fallback reads of the ordinary config.
        (self.ssh / 'config').unlink()
        os.mkfifo(self.ssh / 'config')
        self.exact('ssh -F alternate/root alias-<CURSOR>', 'alias-', [
            'alias-absolute', 'alias-after-match', 'alias-cycle', 'alias-glob-a',
            'alias-glob-b', 'alias-home-include', 'alias-root'])

    def test_depth_and_canonical_file_count_limits_include_the_selected_root(self):
        for index in range(11):
            self.write(self.ssh / f'depth/{index}',
                       (f'Include depth/{index + 1}\n' if index < 10 else '')
                       + f'Host alias-depth-{index:02d}\nHost *\n')
        self.exact('ssh -F ' + str(self.ssh / 'depth/0') + ' alias-depth-<CURSOR>',
                   'alias-depth-', [f'alias-depth-{i:02d}' for i in range(9)])
        names = []
        for index in range(64):
            names.append(f'many/{index:02d}')
            self.write(self.ssh / names[-1], f'Host alias-file-{index:02d}\nHost *\n')
        self.write(self.cwd / 'many-root', 'Include ' + ' '.join(names) + '\n')
        self.exact('ssh -F many-root alias-file-<CURSOR>', 'alias-file-',
                   [f'alias-file-{i:02d}' for i in range(63)])

    def test_per_file_and_aggregate_byte_limits_remain_bounded(self):
        cap = 256 * 1024
        host = 'Host alias-exact\n'
        self.write(self.cwd / 'exact-cap', '#' + 'x' * (cap - len(host) - 2) + '\n' + host)
        self.assertEqual((self.cwd / 'exact-cap').stat().st_size, cap)
        self.exact('ssh -F exact-cap alias-<CURSOR>', 'alias-', ['alias-exact'])
        self.write(self.cwd / 'oversize', (self.cwd / 'exact-cap').read_text() + '\n')
        self.exact('ssh -F oversize alias-<CURSOR>', 'alias-', [])
        for index in range(4):
            host = f'Host alias-budget-{index}\nHost *\n'
            self.write(self.ssh / f'budget/{index}',
                       '#' + 'x' * (cap - len(host) - 2) + '\n' + host)
        self.write(self.cwd / 'budget-root', 'Include budget/0 budget/1 budget/2 budget/3\n')
        self.exact('ssh -F budget-root alias-budget-<CURSOR>', 'alias-budget-',
                   [f'alias-budget-{i}' for i in range(3)])

    def test_dynamic_or_disabled_selected_files_never_evaluate_or_fall_back(self):
        for source in [
            'ssh alias-<CURSOR>OLD -F "$UNKNOWN"',
            'ssh alias-<CURSOR>OLD -F "$(touch MATCH_EXECUTED)"',
            'ssh -F "$UNKNOWN" alias-<CURSOR>OLD',
            'env --unknown ssh -F selected alias-<CURSOR>OLD',
        ]:
            with self.subTest(source=source):
                self.exact(source, 'alias-OLD', [])
        fifo = self.cwd / 'fifo'
        os.mkfifo(fifo)
        self.exact('ssh -F fifo alias-<CURSOR>', 'alias-', [], disabled=['ssh'])
        self.exact('ssh -F none alias-<CURSOR>', 'alias-', [])

    def test_real_menu_selection_keeps_config_path_suffix_cursor_and_exact_argv(self):
        init = '''function ssh { printf '%s\\0' "$@" > ../stdout 2> ../stderr }
'''
        cases = [
            ('-F selected', 'alias-selected', 'alias-selected'),
            ('-Fselected', 'alias-selected', 'alias-selected'),
            ('-F=selected', 'alias-equals', 'alias-equals'),
            ("-F 'config space界'", "alias space'界", "'alias space'\\''界'"),
            ('-F none', 'known-retained', 'known-retained'),
        ]
        for index, (option, alias, insertion) in enumerate(cases):
            with self.subTest(option=option), Session(
                    self.id() + f'-{index}', init=init,
                    env_override={'PATH': self.env['PATH']}) as shell:
                # Use the session's own HOME/cwd in the real worker request.
                if index == 4:
                    directory = shell.root / 'home/.ssh'
                    directory.mkdir()
                    self.write(directory / 'known_hosts', 'known-retained ssh-ed25519 AAA\n')
                else:
                    for name in ('selected', '=selected', 'config space界'):
                        (shell.cwd / name).write_bytes((self.cwd / name).read_bytes())
                prefix = 'known-' if index == 4 else ('alias sp' if index == 3 else 'alias-')
                target = shlex.quote(prefix + 'OLD') if index == 3 else prefix + 'OLD'
                line = 'ssh ' + option + ' ' + target + ' tail'
                active = line.index(target)
                cursor_text = line[:active] + ("'" if index == 3 else '') + prefix
                shell.type(line)
                shell.send(b'\x1b[D' * (len(line) - len(cursor_text)))
                shell.press('Tab')
                shell.expect_screen(lambda s: any(alias in row for row in s.display), alias)
                shell.press('Enter')
                completed = line[:active] + insertion + line[active + len(target):]
                cell = wcswidth('❯ ' + line[:active] + insertion)
                shell.expect_input(completed, cursor_column=cell)
                self.assertEqual(len(shell.events), 1, 'host selection executed a command')
                self.assertFalse((shell.root / 'stdout').exists())
                shell.press('Undo')
                shell.expect_input(line, cursor_column=wcswidth('❯ ' + cursor_text))
                shell.send(b'\x1b/')
                shell.expect_input(completed, cursor_column=cell)
                result = shell.submit()
                result.stdout = (shell.root / 'stdout').read_bytes()
                result.stderr = (shell.root / 'stderr').read_bytes()
                args = shlex.split(option) + [alias, 'tail']
                shell.check_result(result, stdout=b''.join(arg.encode() + b'\0' for arg in args),
                                   stderr=b'')
                stock = shell.stock("printf '%s\\0' " + ' '.join(map(shlex.quote, args)))
                self.assertEqual((result.stdout, result.stderr, result.status),
                                 (stock.stdout, stock.stderr, stock.returncode))
                shell.exit()
        self.assertFalse((self.root / 'EXECUTED').exists())

    def test_published_short_F_rules_match_stock_openssh_without_connections(self):
        # Self-contained configs have no Match/exec or network actions; -G only
        # prints effective configuration. Never use the caller's SSH config.
        self.write(self.cwd / 'selected', 'Host *\n User selected_user\n')
        self.write(self.cwd / '=selected', 'Host *\n User equals_user\n')
        self.write(self.cwd / 'other', 'Host *\n User other_user\n')
        cases = [
            (['-F', 'selected'], 'selected_user'),
            (['-Fselected'], 'selected_user'),
            (['-F=selected'], 'equals_user'),
            (['-F', 'selected', '-F', 'other'], 'other_user'),
        ]
        for options, user in cases:
            with self.subTest(options=options):
                result = subprocess.run(['/usr/bin/ssh', '-G', *options, 'probe.invalid'],
                                        cwd=self.cwd, capture_output=True, timeout=5)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(('user ' + user + '\n').encode(), result.stdout)


if __name__ == '__main__':
    unittest.main()
