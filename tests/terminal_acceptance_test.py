"""Real-process checks of the guided runner; these do NOT validate GUI terminals."""
import fcntl
import contextlib
import io
import json
import os
from pathlib import Path
import pty
import select
import shlex
import signal
import subprocess
import struct
import sys
import tempfile
import termios
import time
import unittest
from unittest.mock import patch

import pyte

from support.real_terminal import (CLI, STEPS, begin_step, check_step, events,
                                   prepare, read_json, verify_behavior, verify_identity)
import support.real_terminal as acceptance
from support.session import Session


class Fixture:
    def __init__(self, base, *, launcher=None, run=None):
        self.run = run or prepare('ghostty', 'protocol fixture; no real font', 'not-a-GUI',
                                  base=base, evidence_kind='protocol-only', launcher=launcher)
        self.screen = pyte.Screen(80, 24)
        self.stream = pyte.ByteStream(self.screen)
        self.raw = bytearray()
        self.status = None
        self.pid, self.fd = pty.fork()
        if not self.pid:
            fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack('HHHH', 24, 80, 0, 0))
            env = dict(os.environ, TERM='xterm-256color')
            env.pop('TMUX', None)
            os.execve(sys.executable, [sys.executable, str(CLI), '_launch', str(self.run)], env)
        try:
            self.wait(lambda: bool(events(self.run)) and (self.run / 'shell-identity.json').exists())
            self.prompt()
        except BaseException:
            self.close()
            raise

    def pump(self):
        if select.select([self.fd], [], [], .02)[0]:
            try:
                data = os.read(self.fd, 65536)
            except OSError:
                data = b''
            self.raw.extend(data)
            self.stream.feed(data)
        if self.status is None:
            pid, status = os.waitpid(self.pid, os.WNOHANG)
            if pid:
                self.status = os.waitstatus_to_exitcode(status)

    def wait(self, predicate, timeout=5):
        end = time.monotonic() + timeout
        while not predicate():
            self.pump()
            if time.monotonic() > end or (self.status is not None and not predicate()):
                raise AssertionError(f'Fixture wait failed: {bytes(self.raw)!r}')

    def prompt(self):
        self.wait(lambda: self.screen.display[self.screen.cursor.y].rstrip() == '❯'
                  and self.screen.cursor.x == 2)

    def action(self, action, value):
        if action == 'type':
            data = value.encode()
        elif action == 'paste':
            data = b'\x1b[200~' + value.encode() + b'\x1b[201~'
        elif action == 'key':
            data = Session.KEYS[value]
        elif action == 'resize':
            columns, rows = value
            self.screen.resize(lines=rows, columns=columns)
            fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack('HHHH', rows, columns, 0, 0))
            os.kill(read_json(self.run / 'process.json')['shell_pid'], signal.SIGWINCH)
            return
        else:
            raise ValueError(action)
        while data:
            data = data[os.write(self.fd, data):]

    def close(self):
        if self.status is None:
            try:
                os.write(self.fd, b'\x03\x04')
                self.wait(lambda: self.status is not None, timeout=2)
            except (AssertionError, OSError):
                if (self.run / 'process.json').exists():
                    shell_pid = read_json(self.run / 'process.json')['shell_pid']
                    try:
                        os.kill(shell_pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                try:
                    os.kill(self.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                if self.status is None:
                    os.waitpid(self.pid, 0)
        os.close(self.fd)


class TerminalAcceptanceProtocol(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.fixture = Fixture(Path(self.temp.name))
        self.addCleanup(self.fixture.close)

    def test_shared_scenarios_and_terminal_restoration(self):
        replay_scenarios(self, self.fixture)

    def test_wrong_output_is_rejected_with_evidence(self):
        run = self.fixture.run
        begin_step(run, STEPS[0])
        self.fixture.action('type', 'rt-record edit WRONG')
        check_step(run, 'pending')
        begin_step(run, STEPS[1])
        self.fixture.action('key', 'Enter')
        self.fixture.wait(lambda: len(events(run)) > 1)
        result = check_step(run, 'pending')
        self.assertEqual(result['behavior'], 'failed')
        self.assertIn('WRONG', result['error'])
        self.assertEqual(read_json(run / 'run.json')['status'], 'failed')
        self.assertEqual((run / 'events/2.command').read_text(), 'rt-record edit WRONG\n')
        self.assertEqual((run / 'results/edit').read_bytes(), b'WRONG\n')

    def test_missing_completion_and_nonzero_exit_are_rejected(self):
        run = self.fixture.run
        with self.assertRaisesRegex(AssertionError, 'No completion event'):
            verify_behavior(run, STEPS[1], before=1, timeout=.05)
        self.fixture.action('type', 'exit 7')
        self.fixture.action('key', 'Enter')
        self.fixture.wait(lambda: self.fixture.status is not None)
        with self.assertRaisesRegex(AssertionError, 'Bad exit/restoration'):
            verify_behavior(run, STEPS[-1], before=1)
        self.assertEqual(read_json(run / 'exit.json')['status'], 7)


def replay_scenarios(test, fixture):
    for step in STEPS:
        begin_step(fixture.run, step)
        before = len(events(fixture.run))
        for action, value in step['actions']:
            fixture.action(action, value)
        if 'status' in step:
            fixture.wait(lambda: len(events(fixture.run)) > before)
            fixture.prompt()
        elif step.get('exited'):
            fixture.wait(lambda: fixture.status is not None)
        elif step['id'] == 'paste-undone':
            fixture.prompt()
        else:
            # Observe current rendered input before asserting no execution.
            expected = {
                'editing': '❯ rt-record edit AB',
                'unicode-narrow': ' A界',
                'unicode-wide': '❯ rt-record unicode A界',
                'paste-held': '... rt-record paste-two TWO',
            }[step['id']]
            fixture.wait(lambda: fixture.screen.display[fixture.screen.cursor.y].rstrip() == expected)
        result = check_step(fixture.run, 'pending')
        test.assertEqual(result['behavior'], 'passed', result)
    test.assertEqual(read_json(fixture.run / 'run.json')['status'], 'protocol-only')
    test.assertEqual(fixture.status, 0)
    test.assertTrue(read_json(fixture.run / 'exit.json')['modes_restored'])


class ManagedTerminalAcceptance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(acceptance.ROOT / 'scripts'))
        import install_bundle
        import package_bundle
        import bundle_runtime
        cls.manager = install_bundle
        info = acceptance.ROOT / 'target/build-info.json'
        if not info.exists() or read_json(info)['profile'] != 'release':
            raise unittest.SkipTest('Managed acceptance assembly fixtures require a release build')
        cls.temp = tempfile.TemporaryDirectory(prefix='managed-terminal-', dir=acceptance.ROOT / 'target')
        cls.addClassCleanup(cls.temp.cleanup)
        cls.base = Path(cls.temp.name).resolve()
        cls.home = cls.base / 'installation home 界'
        cls.home.mkdir()
        cls.personal = cls.home / '.config/rzsh/config.toml'
        cls.personal.parent.mkdir(parents=True)
        cls.personal.write_bytes(b'malformed operator config [\n')
        (cls.home / '.zshrc').write_bytes(b'print PERSONAL_RC_MUST_NOT_RUN\n')
        cls.bundle = cls.base / 'assembly fixture 界'
        package_bundle.assemble(acceptance.ROOT, cls.bundle, dict(
            source=dict(kind='managed-terminal-metadata-fixture'),
            build=dict(origin='integration-fixture-not-fresh')), dict(os.environ))
        archives, identities = [], []
        for label in ('A', 'B'):
            value = read_json(cls.bundle / 'manifest.json')
            value.pop('bundle_id')
            value['source']['acceptance_fixture'] = label
            value['bundle_id'] = bundle_runtime.digest(value)
            (cls.bundle / 'manifest.json').write_text(json.dumps(value, indent=2) + '\n')
            archive = cls.base / (label + '.tar.gz')
            package_bundle.archive_bundle(cls.bundle, archive)
            archives.append(archive)
            identities.append(value['bundle_id'])
        cls.a, cls.b = archives
        cls.id_a, cls.id_b = identities
        cls.public = cls.home / '.local/bin/rzsh'
        cls.addClassCleanup(cls.uninstall)

    @classmethod
    def uninstall(cls):
        area = cls.manager.Installation(cls.home)
        with area.locked():
            area.uninstall()

    def setUp(self):
        area = self.manager.Installation(self.home, create=True)
        with area.locked():
            area.install(self.a)
        self.runs = tempfile.TemporaryDirectory(prefix='runs space 界-', dir=self.base)
        self.addCleanup(self.runs.cleanup)
        self.run_base = Path(self.runs.name)

    def select_b(self):
        area = self.manager.Installation(self.home)
        with area.locked():
            area.install(self.b)

    def prepare(self, **kwargs):
        return prepare('ghostty', 'protocol fixture', 'not-a-GUI', base=self.run_base,
                       evidence_kind='protocol-only', launcher=kwargs.pop('launcher', self.public), **kwargs)

    def fixture(self, **kwargs):
        fixture = Fixture(self.run_base, launcher=kwargs.get('launcher', self.public))
        self.addCleanup(fixture.close)
        return fixture

    def test_cli_selects_managed_entry_without_checkout_build_and_records_doctor_id(self):
        original = acceptance.prepare
        prepared = []
        def isolated(*args, **kwargs):
            run = original(*args, base=self.run_base, **kwargs)
            prepared.append(run)
            return run
        stdout = io.StringIO()
        # An explicit launcher must not require or label itself with this
        # checkout's target/bin or build-info.json.
        with patch.object(acceptance, 'ROOT', self.base / 'absent-checkout'), \
                patch.object(acceptance, 'prepare', side_effect=isolated), \
                patch.dict(os.environ, HOME=str(self.home), RZSH_WORKER='/foreign/worker',
                           RZSH_CONFIG_DIR=str(self.personal.parent)), contextlib.redirect_stdout(stdout):
            status = acceptance.main(['prepare', '--terminal', 'ghostty', '--version', 'operator-version',
                                      '--font', 'operator-font', '--launcher', str(self.public)])
        self.assertEqual(status, 0)
        run = prepared[0]
        report = read_json(run / 'run.json')
        self.assertEqual(report['launcher']['path'], str(self.public))
        self.assertEqual(report['bundle_id'], self.id_a)
        self.assertIn(self.id_a, stdout.getvalue())
        doctor = read_json(run / 'prepare-doctor.json')
        self.assertEqual(read_json(run / 'build-info.json'), doctor['build'])
        self.assertEqual(doctor['config_dir'], str(run / 'config/rzsh'))
        self.assertEqual(doctor['state_dir'], str(run / 'state/rzsh'))
        self.assertEqual(self.personal.read_bytes(), b'malformed operator config [\n')
        self.assertEqual((self.home / '.zshrc').read_bytes(), b'print PERSONAL_RC_MUST_NOT_RUN\n')
        self.assertEqual(run.stat().st_mode & 0o777, 0o700)

    def test_managed_shared_replay_keeps_full_identity_and_is_protocol_only(self):
        fixture = self.fixture()
        run = fixture.run
        identity = verify_identity(run)
        self.assertEqual((identity['kind'], identity['bundle_id']), ('managed', self.id_a))
        self.assertEqual(identity['home'], str(run / 'home'))
        self.assertEqual(identity['config_dir'], str(run / 'config/rzsh'))
        self.assertEqual(identity['worker'], str(Path(identity['root']) / 'libexec/rzsh-worker'))
        self.assertEqual(read_json(run / 'bundle-manifest.json')['bundle_id'], self.id_a)
        self.assertEqual(read_json(run / 'process.json')['launcher'], str(self.public))
        self.select_b()  # Running A must remain identified as A after selection changes.
        replay_scenarios(self, fixture)
        self.assertEqual(verify_identity(run)['bundle_id'], self.id_a)
        area = self.manager.Installation(self.home)
        with area.locked():
            area.remove(self.id_a)
        # Retained evidence survives removal of that unused version after exit.
        self.assertEqual(verify_identity(run)['bundle_id'], self.id_a)
        self.assertEqual(self.personal.read_bytes(), b'malformed operator config [\n')

    def test_prepare_launch_selection_drift_is_rejected_before_starting_shell(self):
        run = self.prepare()
        self.select_b()
        attrs = [0, 0, 0, termios.ICANON | termios.ECHO, 0, 0, [0] * 32]
        with patch.object(acceptance.os, 'isatty', return_value=True), \
                patch.object(acceptance.termios, 'tcgetattr', return_value=attrs), \
                patch.object(acceptance.os, 'get_terminal_size', return_value=os.terminal_size((80, 24))), \
                patch.object(acceptance.os, 'ttyname', return_value='/dev/test-only'), \
                patch.dict(os.environ, {'TERM': 'xterm-256color'}, clear=True):
            with self.assertRaisesRegex(RuntimeError, 'selection changed'):
                acceptance.launch(run)
        self.assertFalse((run / 'process.json').exists())
        self.assertEqual(read_json(run / 'launch-doctor.json')['bundle_id'], self.id_b)
        self.assertEqual(read_json(run / 'run.json')['bundle_id'], self.id_a)
        self.assertEqual(read_json(run / 'launch-error.json')['phase'], 'preflight')
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            self.assertEqual(acceptance.main(['report', str(run)]), 1)
        self.assertEqual(json.loads(stdout.getvalue())['status'], 'failed')

    def test_startup_guard_rejects_selection_drift_after_preflight(self):
        run = self.prepare()
        self.select_b()
        env = acceptance.fixture_environment(run)
        # Execute the real selected B profile with an A expectation; this is
        # exactly the post-preflight selector race, not a fake startup record.
        result = subprocess.run([str(self.public), '-ic', 'print MUST_NOT_EXECUTE'],
                                env=env, cwd=run / 'work', capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 78, result.stderr)
        self.assertIn(b'selection changed', result.stderr)
        self.assertNotIn(b'MUST_NOT_EXECUTE', result.stdout)
        self.assertEqual((run / 'shell-identity.ready').read_bytes().split(b'\0')[1], self.id_b.encode())
        self.assertEqual(events(run), [])

    def test_identity_tampering_fails_behavior_review_not_just_visual_status(self):
        fixture = self.fixture()
        run = fixture.run
        begin_step(run, STEPS[0])
        raw = (run / 'shell-identity.ready').read_bytes()
        changed = raw.split(b'\0')
        changed[1] = b'f' * 64
        (run / 'shell-identity.ready').write_bytes(b'\0'.join(changed))
        try:
            result = check_step(run, 'pass')
            self.assertEqual(result['behavior'], 'failed')
            self.assertIn('Managed selection differs', result['error'])
            self.assertEqual(read_json(run / 'run.json')['status'], 'failed')
        finally:
            (run / 'shell-identity.ready').write_bytes(raw)

    def test_missing_or_nonbundle_explicit_launcher_cannot_fall_back(self):
        with self.assertRaisesRegex(RuntimeError, 'missing or not executable'):
            self.prepare(launcher=self.base / 'missing')
        before = set(self.run_base.iterdir())
        with self.assertRaisesRegex(RuntimeError, 'doctor did not pass'):
            self.prepare(launcher='/usr/bin/false')
        failed = (set(self.run_base.iterdir()) - before).pop()
        self.assertEqual(read_json(failed / 'run.json')['status'], 'failed')
        self.assertTrue((failed / 'prepare-doctor.stdout').exists())
        self.assertFalse((failed / 'process.json').exists())

    def test_explicit_relocated_bundle_entry_also_records_actual_identity(self):
        fixture = self.fixture(launcher=self.bundle / 'bin/rzsh')
        identity = verify_identity(fixture.run)
        self.assertEqual((identity['kind'], identity['bundle_id']), ('bundle', self.id_b))
        self.assertEqual(identity['install_version'], '')
        self.assertEqual(identity['home'], str(fixture.run / 'home'))

    def test_tmux_preparation_keeps_selected_entry_and_private_run_quoting(self):
        # Command-construction coverage only: do not claim a tmux/native run
        # when this fixture supplies a fake tmux executable/version.
        with patch.object(acceptance.shutil, 'which', return_value='/test-only/tmux'), \
                patch.object(acceptance.subprocess, 'check_output', return_value='tmux fixture\n'):
            run = self.prepare(through_tmux=True)
        report = read_json(run / 'run.json')
        self.assertTrue(report['through_tmux'])
        self.assertEqual(report['bundle_id'], self.id_a)
        self.assertEqual(report['launcher']['path'], str(self.public))
        command = shlex.split((run / 'launch.sh').read_text().split('exec ', 1)[1])
        self.assertEqual(command[:7], ['/test-only/tmux', '-L', run.name, '-f', '/dev/null',
                                       'new-session', '-s'])
        self.assertEqual(shlex.split(command[-1]), [sys.executable, str(CLI), '_launch', str(run)])


if __name__ == '__main__':
    unittest.main()
