"""F6c: literal comma-list feature identities, exact replacement and PTY argv."""
import copy
import json
import os
from pathlib import Path
import shlex
import tempfile
import unittest

from wcwidth import wcswidth

from completion_context_test import METADATA
from completion_options_test import marked
from support.session import Session
from worker_test import request


DATA = copy.deepcopy(METADATA)
DATA['packages'][0]['features']['éclair'] = []
DATA['packages'][1]['features']['serde'] = []

# source, raw active token, expected labels, preserved logical head/tail
COMPONENTS = [
    ('cargo test -p alpha --features fast,<CURSOR>', 'fast,',
     ['serde', 'tail', 'éclair'], 'fast,', ''),
    ('cargo test -p alpha --features fa<CURSOR>OLD,serde', 'faOLD,serde',
     ['fast'], '', ',serde'),
    ('cargo test -p alpha --features fast,se<CURSOR>OLD,tail', 'fast,seOLD,tail',
     ['serde'], 'fast,', ',tail'),
    ('cargo test -p alpha --features fast,se<CURSOR>OLD,serde', 'fast,seOLD,serde',
     [], 'fast,', ',serde'),
    ('cargo test -p alpha --features serde<CURSOR>', 'serde',
     ['serde'], '', ''),
    ('cargo test -p alpha --features ser<CURSOR>OLD,fast', 'serOLD,fast',
     ['serde'], '', ',fast'),
    ('cargo test -p alpha --features fast,fast<CURSOR>', 'fast,fast',
     [], 'fast,', ''),
    ('cargo test -p alpha --features <CURSOR>fast,serde', 'fast,serde',
     ['fast', 'tail', 'éclair'], '', ',serde'),
    ('cargo test -p alpha --features fast,<CURSOR>serde,tail', 'fast,serde,tail',
     ['serde', 'éclair'], 'fast,', ',tail'),
    ('cargo test -p alpha --features ,fa<CURSOR>OLD,,tail', ',faOLD,,tail',
     ['fast'], ',', ',,tail'),
    ('cargo test -p alpha --features fast,tail,<CURSOR>', 'fast,tail,',
     ['serde', 'éclair'], 'fast,tail,', ''),
    ('cargo test -p alpha --features fast,,fa<CURSOR>OLD,tail', 'fast,,faOLD,tail',
     [], 'fast,,', ',tail'),
]
QUOTING = [
    ('cargo test --features=fast,se<CURSOR>OLD,tail -p alpha', '--features=fast,seOLD,tail',
     ['serde'], '--features=fast,', ',tail'),
    ('cargo test -F=fast,se<CURSOR>OLD,tail -p alpha', '-F=fast,seOLD,tail',
     ['serde'], '-F=fast,', ',tail'),
    ("cargo test --features 'fast,se<CURSOR>OLD,tail' -p alpha", "'fast,seOLD,tail'",
     ['serde'], 'fast,', ',tail'),
    ('cargo test --features="fast,se<CURSOR>OLD,tail" -p alpha', '--features="fast,seOLD,tail"',
     ['serde'], '--features=fast,', ',tail'),
    ('env NOTE=界 cargo test --features=fast,se<CURSOR>OLD,tail --package alpha',
     '--features=fast,seOLD,tail', ['serde'], '--features=fast,', ',tail'),
    ("cargo test -F 'éclair,se<CURSOR>OLD,tail' -p alpha", "'éclair,seOLD,tail'",
     ['serde'], 'éclair,', ',tail'),
    ('cargo test --features fast\\,se<CURSOR>OLD,tail -p alpha', 'fast\\,seOLD,tail',
     ['serde'], 'fast,', ',tail'),
    ("cargo test --features='fast',se<CURSOR>OLD,tail -p alpha", "--features='fast',seOLD,tail",
     ['serde'], '--features=fast,', ',tail'),
]
OTHER_ARGUMENTS = [
    ('cargo test -p alpha --features=fast -F fa<CURSOR>OLD', 'faOLD', [], '', ''),
    ('cargo test -p alpha --features=fast,serde -F <CURSOR>', '',
     ['tail', 'éclair'], '', ''),
    ('cargo test -p alpha -F ser<CURSOR>OLD --features=serde', 'serOLD', [], '', ''),
    ('cargo test -p alpha --features ser<CURSOR>OLD -F=serde', 'serOLD', [], '', ''),
    ('cargo test -p alpha -F fast,se<CURSOR>OLD -F serde,tail', 'fast,seOLD', [], 'fast,', ''),
    ('cargo test -p alpha --manifest-path --features=serde -F ser<CURSOR>OLD', 'serOLD',
     ['serde'], '', ''),
    ('cargo test -p alpha -F ser<CURSOR>OLD -- --features serde', 'serOLD',
     ['serde'], '', ''),
    ('cargo test -p alpha -F ser<CURSOR>OLD ; cargo test -F serde', 'serOLD',
     ['serde'], '', ''),
    ('cargo test -p alpha -F ser<CURSOR>OLD | print --features=serde', 'serOLD',
     ['serde'], '', ''),
    ('cargo test -p alpha -F ser<CURSOR>OLD > --features=serde', 'serOLD',
     ['serde'], '', ''),
    ('print --features=serde | cargo test -p alpha -F ser<CURSOR>OLD', 'serOLD',
     ['serde'], '', ''),
    ('cargo test -p alpha -F ser<CURSOR>OLD --features="$UNKNOWN"', 'serOLD',
     ['serde'], '', ''),
    ('cargo test -p alpha -F ser<CURSOR>OLD --features="$(touch SHOULD_NOT_RUN)"', 'serOLD',
     ['serde'], '', ''),
]
IDENTITIES = [
    ('cargo test -p alpha -F alpha/serde,se<CURSOR>OLD', 'alpha/serde,seOLD',
     [], 'alpha/serde,', ''),
    ('cargo test -p alpha -F serde,alpha/se<CURSOR>OLD', 'serde,alpha/seOLD',
     [], 'serde,', ''),
    ('cargo test -p beta -F alpha/serde,se<CURSOR>OLD', 'alpha/serde,seOLD',
     ['serde', 'serde-extra'], 'alpha/serde,', ''),
    ('cargo test -F alpha/serde,se<CURSOR>OLD', 'alpha/serde,seOLD',
     ['serde', 'serde-extra'], 'alpha/serde,', ''),
    ('cargo test -F serde,alpha/se<CURSOR>OLD', 'serde,alpha/seOLD',
     ['alpha/serde'], 'serde,', ''),
    ('cargo test -p alpha -p beta -F serde,alpha/se<CURSOR>OLD', 'serde,alpha/seOLD',
     ['alpha/serde'], 'serde,', ''),
    ('cargo test -F alpha/serde,alpha/se<CURSOR>OLD', 'alpha/serde,alpha/seOLD',
     [], 'alpha/serde,', ''),
    ('cargo test -F beta/serde,alpha/se<CURSOR>OLD', 'beta/serde,alpha/seOLD',
     ['alpha/serde'], 'beta/serde,', ''),
    ("cargo test -p alpha -F 'dep?/serde,se<CURSOR>OLD'", "'dep?/serde,seOLD'",
     ['serde'], 'dep?/serde,', ''),
    ('cargo test -p alpha -F dep:serde,se<CURSOR>OLD', 'dep:serde,seOLD',
     ['serde'], 'dep:serde,', ''),
    ('cargo test -p alpha -F SERDE,se<CURSOR>OLD', 'SERDE,seOLD',
     ['serde'], 'SERDE,', ''),
    ('cargo test -F alpha/serde,se<CURSOR>OLD --package alpha', 'alpha/serde,seOLD',
     [], 'alpha/serde,', ''),
]


class CargoFeatureDuplicates(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='rzsh-feature-duplicates-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        tool = self.bin / 'cargo'
        tool.write_text('#!/bin/sh\nprintf "%s\\0" "$@" >> '
                        + shlex.quote(str(self.root / 'cargo.log'))
                        + '\nprintf "%s\\n" ' + shlex.quote(json.dumps(DATA)) + '\n')
        tool.chmod(0o755)
        self.env = dict(os.environ, PATH=str(self.bin) + ':/usr/bin:/bin')

    def exact(self, case):
        source, token, labels, head, tail = case
        line, cursor = marked(source.encode())
        raw = token.encode()
        starts = [at for at in range(cursor + 1)
                  if line.startswith(raw, at) and cursor <= at + len(raw)]
        self.assertEqual(len(starts), 1, case)
        start = starts[0]
        result = request(self.root, line, env=self.env, cursor=cursor)
        self.assertEqual(result['outcome'], 'success' if labels else 'no_matches', case)
        expected = [(label, start, start + len(raw),
                     shlex.quote(head + label + tail).encode(), 'value') for label in sorted(labels)]
        actual = [(c['label'], c['start'], c['end'], bytes(c['insert']), c['kind'])
                  for c in result['candidates']]
        self.assertEqual(actual, expected, case)
        for candidate in result['candidates']:
            insert = bytes(candidate['insert'])
            self.assertEqual(line[:candidate['start']] + insert + line[candidate['end']:],
                             line[:start] + insert + line[start + len(raw):])
        self.assertFalse((self.root / 'SHOULD_NOT_RUN').exists())
        return result

    def matrix(self, cases):
        for case in cases:
            with self.subTest(source=case[0]):
                self.exact(case)

    def test_components_before_after_and_at_cursor_have_exact_exclusion_sets(self):
        self.matrix(COMPONENTS)

    def test_aliases_quotes_escapes_and_unicode_preserve_whole_token_ranges(self):
        self.matrix(QUOTING)

    def test_other_literal_feature_arguments_respect_command_and_value_boundaries(self):
        self.matrix(OTHER_ARGUMENTS)

    def test_qualified_identity_is_only_merged_for_one_eligible_package(self):
        self.matrix(IDENTITIES)

    def test_disabled_provider_and_ended_options_do_not_discover_metadata(self):
        for source in ('cargo test -p alpha -F fast,<CURSOR>',
                       'cargo test -p alpha --features=fast,<CURSOR>'):
            line, cursor = marked(source.encode())
            result = request(self.root, line, env=self.env, cursor=cursor,
                             disabled_providers=['cargo'])
            self.assertEqual(result['candidates'], [])
        line = b'cargo run -- -F fast,'
        result = request(self.root, line, env=self.env)
        self.assertEqual(result['candidates'], [])
        self.assertFalse((self.root / 'cargo.log').exists())

    def test_real_selection_retains_unique_features_cursor_undo_and_exact_argv(self):
        init = '''function cargo { printf '%s\\0' "$@" > ../stdout 2> ../stderr }
'''
        cases = [
            ('cargo test -p alpha --features=fast,se<CURSOR>OLD,tail --release',
             '--features=fast,seOLD,tail', '--features=fast,serde,tail',
             ['test', '-p', 'alpha', '--features=fast,serde,tail', '--release']),
            ("cargo test -p alpha --features 'éclair,se<CURSOR>OLD,tail' --release",
             "'éclair,seOLD,tail'", "'éclair,serde,tail'",
             ['test', '-p', 'alpha', '--features', 'éclair,serde,tail', '--release']),
            ('cargo test --features=serde -F fa<CURSOR>OLD,tail -p alpha',
             'faOLD,tail', 'fast,tail',
             ['test', '--features=serde', '-F', 'fast,tail', '-p', 'alpha']),
            ('cargo test -F alpha/serde,alpha/fa<CURSOR>OLD -p alpha tail',
             'alpha/serde,alpha/faOLD', 'alpha/serde,alpha/fast',
             ['test', '-F', 'alpha/serde,alpha/fast', '-p', 'alpha', 'tail']),
            ('cargo test -p alpha -F ser<CURSOR>de tail',
             'serde', 'serde', ['test', '-p', 'alpha', '-F', 'serde', 'tail']),
        ]
        for index, (source, token, insert, args) in enumerate(cases):
            with self.subTest(source=source), Session(
                    self.id() + f'-{index}', init=init,
                    env_override={'PATH': self.env['PATH']}) as shell:
                line, cursor = marked(source.encode())
                raw = token.encode()
                start = line.index(raw)
                completed = line[:start] + insert.encode() + line[start + len(raw):]
                shell.type(line.decode())
                shell.send(b'\x1b[D' * len(line[cursor:].decode()))
                shell.press('Tab')
                shell.expect_screen(lambda s: any('feature · alpha' in row
                                                  or 'workspace feature · alpha' in row
                                                  for row in s.display), 'unique remaining feature candidate')
                shell.press('Enter')
                cell = wcswidth('❯ ' + line[:start].decode() + insert)
                shell.expect_input(completed.decode(), cursor_column=cell)
                self.assertEqual(len(shell.events), 1, 'selection executed a command')
                self.assertFalse((shell.root / 'stdout').exists())
                shell.press('Undo')
                shell.expect_input(line.decode(), cursor_column=wcswidth('❯ ' + line[:cursor].decode()))
                shell.send(b'\x1b/')
                shell.expect_input(completed.decode(), cursor_column=cell)
                result = shell.submit()
                result.stdout = (shell.root / 'stdout').read_bytes()
                result.stderr = (shell.root / 'stderr').read_bytes()
                shell.check_result(result, stdout=b''.join(arg.encode() + b'\0' for arg in args),
                                   stderr=b'')
                stock = shell.stock("printf '%s\\0' " + ' '.join(map(shlex.quote, args)))
                self.assertEqual((result.stdout, result.stderr, result.status),
                                 (stock.stdout, stock.stderr, stock.returncode))
                shell.exit()

    def test_all_matching_candidates_used_reports_no_matches_and_recovers(self):
        init = '''function cargo { printf '%s\\0' "$@" > ../stdout 2> ../stderr }
'''
        with Session(self.id(), init=init, env_override={'PATH': self.env['PATH']}) as shell:
            line = 'cargo test -p alpha -F serde,seOLD tail'
            prefix = 'cargo test -p alpha -F serde,se'
            shell.type(line)
            shell.send(b'\x1b[D' * (len(line) - len(prefix)))
            shell.press('Tab')
            shell.expect_screen(lambda s: any('No completions;' in row for row in s.display),
                                'duplicate-only completion has no matches')
            shell.expect_input(line, cursor_column=len(prefix) + 2)
            self.assertEqual(len(shell.events), 1)
            self.assertFalse((shell.root / 'stdout').exists())
            shell.press('Ctrl-G')
            shell.press('Ctrl-C')
            shell.expect_input('')
            shell.type("cargo test -p alpha -F fast")
            shell.check_result(shell.submit())
            self.assertEqual((shell.root / 'stdout').read_bytes(), b'test\0-p\0alpha\0-F\0fast\0')
            self.assertEqual((shell.root / 'stderr').read_bytes(), b'')
            shell.exit()


if __name__ == '__main__':
    unittest.main()
