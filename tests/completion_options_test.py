"""F6c option-schema names and value roles: exact sets/ranges and real selection."""
import json
import os
from pathlib import Path
import shlex
import tempfile
import unittest

from completion_context_test import METADATA
from support.session import Session
from worker_test import request


GIT_LONG = {
    '': ['--git-dir', '--help', '--no-pager', '--version', '--work-tree'],
    'restore': ['--help', '--ours', '--patch', '--quiet', '--source', '--staged',
                '--theirs', '--worktree'],
    'rebase': ['--abort', '--continue', '--help', '--interactive', '--onto', '--quiet',
               '--quit', '--rebase-merges', '--skip', '--verbose'],
    'branch': ['--copy', '--delete', '--format', '--help', '--list', '--move', '--quiet',
               '--set-upstream-to', '--unset-upstream', '--verbose'],
}
CARGO_LONG = ['--all-features', '--bin', '--color', '--config', '--exclude', '--features',
              '--help', '--jobs', '--manifest-path', '--message-format', '--no-default-features', '--package',
              '--profile', '--release', '--target', '--target-dir', '--workspace']
CARGO_SCOPED = {
    'doc': ['--document-private-items', '--no-deps', '--open'],
    'test': ['--doc', '--no-fail-fast', '--no-run'],
}
SHORT = {
    'restore': ['-S', '-W', '-p', '-q', '-s'],
    'rebase': ['-i', '-q', '-v'],
    'branch': ['-C', '-D', '-M', '-c', '-d', '-l', '-m', '-q', '-u', '-v'],
}


def marked(source):
    assert source.count(b'<CURSOR>') == 1
    cursor = source.index(b'<CURSOR>')
    return source.replace(b'<CURSOR>', b''), cursor


class CompletionOptions(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='rzsh-options-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        self.env = dict(os.environ, PATH=str(self.bin) + ':/usr/bin:/bin')
        for name, body in [
            ('git', '''case "$*" in
*for-each-ref*) printf 'feature-a\\nfeature-b\\n';;
*ls-files*) printf 'tracked-file\\0';;
esac'''),
            ('cargo', 'printf "%s\\n" ' + shlex.quote(json.dumps(METADATA))),
            ('sudo', 'touch ' + shlex.quote(str(self.root / 'WRAPPER_EXECUTED'))),
        ]:
            path = self.bin / name
            path.write_text('#!/bin/sh\nprintf "%s\\0" "$@" >> '
                            + shlex.quote(str(self.root / (name + '.log'))) + '\n' + body + '\n')
            path.chmod(0o755)

    def exact(self, source, token, labels, kind='option', inserts=None):
        line, cursor = marked(source)
        starts = [at for at in range(cursor + 1)
                  if line.startswith(token, at) and cursor <= at + len(token)]
        self.assertEqual(len(starts), 1, (source, token))
        start = starts[0]
        self.assertLessEqual(start, cursor)
        self.assertLessEqual(cursor, start + len(token))
        result = request(self.root, line, cursor=cursor, env=self.env)
        self.assertIn(result['outcome'], ('success', 'no_matches'))
        candidates = result['candidates']
        labels = sorted(labels)
        expected = [(label, start, start + len(token),
                     inserts[label] if inserts else label.encode(), kind) for label in labels]
        actual = [(c['label'], c['start'], c['end'], bytes(c['insert']), c['kind'])
                  for c in candidates]
        self.assertEqual(actual, expected, source)
        for candidate in candidates:
            self.assertTrue(candidate['description'])
        return line, candidates

    def no_discovery(self):
        for name in ('git', 'cargo', 'sudo'):
            self.assertFalse((self.root / (name + '.log')).exists(), name + ' ran for option names')
        self.assertFalse((self.root / 'WRAPPER_EXECUTED').exists())

    def test_exact_git_long_and_short_option_sets_are_scoped(self):
        for sub, names in GIT_LONG.items():
            source = ('git ' + (sub + ' ' if sub else '') + '--<CURSOR>').encode()
            with self.subTest(sub=sub):
                self.exact(source, b'--', names)
        for sub, short in SHORT.items():
            with self.subTest(short=sub):
                self.exact(f'git {sub} -<CURSOR>'.encode(), b'-', GIT_LONG[sub] + short)
        self.exact(b'git branch -C --s<CURSOR>', b'--s', ['--set-upstream-to'])
        self.exact(b'git branch -c --s<CURSOR>', b'--s', ['--set-upstream-to'])
        self.exact(b'git status --s<CURSOR>', b'--s', [])
        self.exact(b'git unknown --<CURSOR>', b'--', [])
        self.no_discovery()

    def test_exact_cargo_name_sets_and_value_taking_short_aliases(self):
        for sub in ('build', 'check', 'test', 'run', 'clippy', 'doc'):
            with self.subTest(sub=sub):
                names = CARGO_LONG + CARGO_SCOPED.get(sub, [])
                self.exact(f'cargo {sub} --<CURSOR>'.encode(), b'--', names)
                self.exact(f'cargo {sub} -<CURSOR>'.encode(), b'-',
                           names + ['-F', '-j', '-p'])
        self.no_discovery()

    def test_name_replacement_handles_wrappers_quotes_redirections_and_equal_tail(self):
        cases = [
            (b'git restore --so<CURSOR>OLD tail', b'--soOLD', '--source', b'--source'),
            (b'git rebase "--on<CURSOR>OLD" feature-a', b'"--onOLD"', '--onto', b'--onto'),
            (b'git branch --set-u<CURSOR>OLD feature-a tail', b'--set-uOLD',
             '--set-upstream-to', b'--set-upstream-to'),
            (b'env -i MODE=dev sudo -n -u root -- git -C project restore --so<CURSOR>OLD tail',
             b'--soOLD', '--source', b'--source'),
            (b'print ignored | git restore --so<CURSOR>OLD tail > output',
             b'--soOLD', '--source', b'--source'),
            (b'git restore > output --so<CURSOR>OLD tail', b'--soOLD', '--source', b'--source'),
            (b'git restore --so<CURSOR>OLD=feature-a tail', b'--soOLD=feature-a',
             '--source', b'--source=feature-a'),
            (b'git restore "--so<CURSOR>OLD=feature space" tail', b'"--soOLD=feature space"',
             '--source', b"'--source=feature space'"),
            (b'git rebase "--on<CURSOR>OLD=feature-a" tail', b'"--onOLD=feature-a"',
             '--onto', b'--onto=feature-a'),
            ('env NOTE=界 cargo test --fea<CURSOR>OLD tail'.encode(), b'--feaOLD',
             '--features', b'--features'),
            (b'cargo test --fea<CURSOR>OLD=fast,serde tail', b'--feaOLD=fast,serde',
             '--features', b'--features=fast,serde'),
            (b'cargo run --bi<CURSOR>OLD --package beta tail', b'--biOLD', '--bin', b'--bin'),
            (b'git restore --st<CURSOR>OLD=invalid tail', b'--stOLD=invalid', None, None),
        ]
        for source, token, label, insert in cases:
            with self.subTest(source=source):
                line, candidates = self.exact(source, token, [label] if label else [],
                                              inserts={label: insert} if label else None)
                if label:
                    candidate = candidates[0]
                    self.assertEqual(line[:candidate['start']] + bytes(candidate['insert'])
                                     + line[candidate['end']:], line.replace(token, insert))
        self.no_discovery()

    def test_separate_inline_and_short_git_value_roles_and_flag_collisions(self):
        for option, sub in [('--source', 'restore'), ('-s', 'restore'),
                            ('--onto', 'rebase'), ('--set-upstream-to', 'branch'), ('-u', 'branch')]:
            for inline in (False, True):
                separator = '=' if inline else ' '
                head = (option + '=') if inline else ''
                source = f'git {sub} {option}{separator}fe<CURSOR>OLD suffix'.encode()
                token = (head + 'feOLD').encode()
                with self.subTest(source=source):
                    self.exact(source, token, ['feature-a', 'feature-b'], kind='value',
                               inserts={label: (head + label).encode()
                                        for label in ['feature-a', 'feature-b']})
        for flag in ('-C', '-c', '-m', '--copy', '--move'):
            # Branch flags must not consume the following reference as a global
            # directory/config or commit-message value.
            with self.subTest(flag=flag):
                self.exact(f'git branch {flag} fe<CURSOR>OLD tail'.encode(), b'feOLD',
                           ['feature-a', 'feature-b'], kind='value')
        self.assertTrue((self.root / 'git.log').exists())

    def test_cargo_values_retain_later_constraints_and_inline_component_suffixes(self):
        cases = [
            (b'cargo build --package al<CURSOR>OLD tail', b'alOLD', ['alpha'], {'alpha': b'alpha'}),
            (b'cargo run -p=be<CURSOR>OLD tail', b'-p=beOLD', ['beta'], {'beta': b'-p=beta'}),
            (b'cargo run --bin=ap<CURSOR>OLD --package beta tail', b'--bin=apOLD',
             ['app-beta'], {'app-beta': b'--bin=app-beta'}),
            (b'cargo run --bin ap<CURSOR>OLD -p beta tail', b'apOLD', ['app-beta'],
             {'app-beta': b'app-beta'}),
            (b'cargo test -F fast,se<CURSOR>OLD,tail --package alpha', b'fast,seOLD,tail',
             ['serde'], {'serde': b'fast,serde,tail'}),
            (b'cargo test --features=fast,se<CURSOR>OLD,tail -p alpha', b'--features=fast,seOLD,tail',
             ['serde'], {'serde': b'--features=fast,serde,tail'}),
        ]
        for source, token, labels, inserts in cases:
            with self.subTest(source=source):
                self.exact(source, token, labels, kind='value', inserts=inserts)
        for role in ('--profile', '--jobs', '-j', '--target', '--config'):
            self.exact(f'cargo build {role} --<CURSOR>'.encode(), b'--', [])

    def test_ended_unsafe_and_redirection_roles_never_offer_option_names(self):
        (self.root / '--source-file').touch()
        for source in (b'git restore -- --so<CURSOR>', b'cargo run -- --so<CURSOR>',
                       b'git restore > --so<CURSOR>'):
            with self.subTest(source=source):
                self.exact(source, b'--so', ['--source-file'], kind='file')
        for source in (b'git commit -m --so<CURSOR>', b'git -c --so<CURSOR>',
                       b'env --unknown git restore --so<CURSOR>',
                       b'git restore $(touch SHOULD_NOT_RUN) --so<CURSOR>'):
            with self.subTest(source=source):
                self.exact(source, b'--so', [])
        self.assertFalse((self.root / 'SHOULD_NOT_RUN').exists())
        for command in ('git restore --so', 'cargo test --fea'):
            result = request(self.root, command.encode(), env=self.env,
                             disabled_providers=['git', 'cargo'])
            self.assertEqual([(c['label'], c['kind']) for c in result['candidates']],
                             [('--source-file', 'file')] if command.startswith('git') else [])

    def test_real_menu_name_and_value_selection_preserve_exact_argv(self):
        init = '''function git { printf '%s\\0' "$@" > ../stdout 2> ../stderr }
function cargo { printf '%s\\0' "$@" > ../stdout 2> ../stderr }
'''
        cases = [
            ('git', 'restore --so<CURSOR>OLD=feature-a tail', '--source',
             ['restore', '--source=feature-a', 'tail']),
            ('git', 'rebase "--on<CURSOR>OLD" feature-b tail', '--onto',
             ['rebase', '--onto', 'feature-b', 'tail']),
            ('git', 'branch --set-u<CURSOR>OLD feature-a tail', '--set-upstream-to',
             ['branch', '--set-upstream-to', 'feature-a', 'tail']),
            ('cargo', 'run --bi<CURSOR>OLD --package beta tail', '--bin',
             ['run', '--bin', '--package', 'beta', 'tail']),
            ('cargo', 'test --fea<CURSOR>OLD=fast,serde -p alpha tail', '--features',
             ['test', '--features=fast,serde', '-p', 'alpha', 'tail']),
            ('git', 'restore --source=fea<CURSOR>OLD tail', 'feature-a',
             ['restore', '--source=feature-a', 'tail']),
            ('cargo', 'run --bin ap<CURSOR>OLD -p beta tail', 'app-beta',
             ['run', '--bin', 'app-beta', '-p', 'beta', 'tail']),
        ]
        for index, (command, rest, label, args) in enumerate(cases):
            with self.subTest(command=command, rest=rest), Session(
                    self.id() + f'-{index}', init=init,
                    env_override={'PATH': self.env['PATH']}) as shell:
                source, cursor = marked((command + ' ' + rest).encode())
                # Use the independent worker oracle only to identify the known
                # candidate; assertions below use explicit argv from this table.
                candidates = request(shell.cwd, source, cursor=cursor, env=self.env)['candidates']
                candidate = next(c for c in candidates if c['label'] == label)
                completed = (source[:candidate['start']] + bytes(candidate['insert'])
                             + source[candidate['end']:])
                shell.type(source.decode())
                shell.send(b'\x1b[D' * len(source[cursor:].decode()))
                shell.press('Tab')
                shell.expect_screen(lambda s: any(label in row for row in s.display), label)
                shell.press('Enter')
                shell.expect_input(completed.decode(),
                                   cursor_column=2 + len(source[:candidate['start']].decode())
                                   + len(bytes(candidate['insert']).decode()))
                self.assertEqual(len(shell.events), 1, 'selection executed command')
                self.assertFalse((shell.root / 'stdout').exists())
                shell.press('Undo')
                shell.expect_input(source.decode(), cursor_column=2 + len(source[:cursor].decode()))
                shell.send(b'\x1b/')
                shell.expect_input(completed.decode(),
                                   cursor_column=2 + len(source[:candidate['start']].decode())
                                   + len(bytes(candidate['insert']).decode()))
                result = shell.submit()
                result.stdout = (shell.root / 'stdout').read_bytes()
                result.stderr = (shell.root / 'stderr').read_bytes()
                expected = b''.join(arg.encode() + b'\0' for arg in args)
                shell.check_result(result, stdout=expected, stderr=b'')
                stock = shell.stock("printf '%s\\0' " + ' '.join(map(shlex.quote, args)))
                self.assertEqual((result.stdout, result.stderr, result.status),
                                 (stock.stdout, stock.stderr, stock.returncode))
                shell.exit()


if __name__ == '__main__':
    unittest.main()
