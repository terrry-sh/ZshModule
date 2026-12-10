"""Drive the built shell through a controlling PTY; never call editor internals."""
from __future__ import annotations

import dataclasses
import errno
import fcntl
import json
import os
import pathlib
import pty
import select
import shlex
import shutil
import signal
import struct
import subprocess
import tempfile
import termios
import time

import pyte

from support.processes import OwnedProcesses

ROOT = pathlib.Path(__file__).resolve().parents[2]


@dataclasses.dataclass
class Result:
    status: int
    terminal: bytes
    stdout: bytes | None = None
    stderr: bytes | None = None


@dataclasses.dataclass(frozen=True)
class PendingCommand:
    sequence: int
    terminal_offset: int


class HarnessFailure(AssertionError):
    def __init__(self, message, artifact, fixture):
        super().__init__(message)
        self.artifact = artifact
        self.fixture = fixture


class Session:
    KEYS = {
        'Enter': b'\r', 'Left': b'\x1b[D', 'Right': b'\x1b[C',
        'Home': b'\x01', 'End': b'\x05', 'Backspace': b'\x7f',
        'Tab': b'\t', 'Escape': b'\x1b', 'Ctrl-C': b'\x03',
        'Ctrl-D': b'\x04', 'Ctrl-G': b'\x07', 'Undo': b'\x1f',
        'Shift-Tab': b'\x1b[Z', 'Ctrl-S': b'\x13',
        'PageUp': b'\x1b[5~', 'PageDown': b'\x1b[6~',
    }

    def __init__(self, name, *, columns=80, rows=24, config='suggestions=false\n',
                 init='', env_override=None, timeout=5, cleanup_timeout=2, launcher=None):
        self.name = name
        self.launcher = pathlib.Path(launcher) if launcher is not None else ROOT / 'target/bin/rzsh'
        self.timeout = timeout
        self.cleanup_timeout = cleanup_timeout
        self.root = pathlib.Path(tempfile.mkdtemp(prefix='rzsh-integration-'))
        self.cwd = self.root / 'work'
        self.cwd.mkdir()
        for directory in ('home', 'config/rzsh', 'state', 'cache'):
            (self.root / directory).mkdir(parents=True, exist_ok=True)
        (self.root / 'config/rzsh/config.toml').write_text(config)
        self.screen = pyte.Screen(columns, rows)
        self.stream = pyte.ByteStream(self.screen)
        self.raw = bytearray()
        self.actions = []
        self.events = []
        self.pending = b''
        self.returncode = None
        self.closed = False
        self._closing = False
        self.pty_eof = False
        self.terminal_hung_up = False
        self.control_error = None
        self.failure_reason = None
        self.failure_state = None
        self.cleanup_errors = []
        self.cleanup = None
        self.artifact = None
        self.started = time.monotonic()
        self.control, writer = os.pipe()
        os.set_inheritable(writer, True)
        # Preserve $? for both the existing duration hook and prompt renderer.
        hook = '''
typeset -gi _rzsh_test_sequence=0
function _rzsh_test_ready {
    local saved=$?
    (( ++_rzsh_test_sequence ))
    print -r -u $RZSH_TEST_FD -- "$_rzsh_test_sequence $saved"
    return $saved
}
precmd_functions+=(_rzsh_test_ready)
'''
        (self.root / 'config/rzsh/init.zsh').write_text(init + '\n' + hook)
        self.env = {
            'HOME': str(self.root / 'home'),
            'PATH': '/usr/bin:/bin:/usr/sbin:/sbin',
            'TERM': 'xterm-256color', 'LANG': 'en_US.UTF-8', 'LC_ALL': 'en_US.UTF-8',
            'TZ': 'UTC', 'XDG_CONFIG_HOME': str(self.root / 'config'),
            'XDG_STATE_HOME': str(self.root / 'state'),
            'XDG_CACHE_HOME': str(self.root / 'cache'), 'RZSH_TEST_FD': str(writer),
        }
        self.env.update(env_override or {})
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            try:
                os.close(self.control)
                fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack('HHHH', rows, columns, 0, 0))
                os.chdir(self.cwd)
                os.execve(str(self.launcher), ['rzsh', '-i'], self.env)
            finally:
                os._exit(127)
        os.close(writer)
        os.set_blocking(self.fd, False)
        self.processes = OwnedProcesses(self.pid)
        try:
            self.processes.refresh()
            self.wait(lambda: bool(self.events), 'initial command-completion event', require_control=True)
            self.expect_input('')
        except BaseException as exc:
            self._finish(exc)
            raise

    def __enter__(self):
        return self

    def __exit__(self, kind, value, traceback):
        self._finish(value)

    def _finish(self, primary=None):
        try:
            if primary is not None:
                path = self.save_failure(str(primary))
                setattr(primary, 'artifact', path)
                setattr(primary, 'fixture', self.root)
                print(f'\nIntegration artifacts: {path}')
        except Exception as error:
            self.cleanup_errors.append(f'artifact: {error}')
        try:
            self.close()
        except Exception as error:
            if primary is None:
                raise
            # Cleanup is secondary evidence, never a replacement for the
            # assertion or startup failure that caused it.
            note = f'Cleanup also failed: {error}'
            if hasattr(primary, 'add_note'):
                primary.add_note(note)
            else:
                setattr(primary, 'cleanup_note', note)

    def _record(self, **action):
        self.actions.append(dict(seconds=time.monotonic() - self.started, **action))

    def _reap(self):
        if self.returncode is None:
            pid, status = os.waitpid(self.pid, os.WNOHANG)
            if pid:
                self.returncode = os.waitstatus_to_exitcode(status)

    def pump(self, timeout=0):
        if not self._closing and time.monotonic() - self.processes.checked > .1:
            self.processes.refresh()
        descriptors = [fd for fd in (None if self.pty_eof else self.fd, self.control) if fd is not None]
        ready, _, _ = select.select(descriptors, [], [], timeout)
        for fd in ready:
            try:
                data = os.read(fd, 65536)
            except OSError as exc:
                if exc.errno != errno.EIO:
                    raise
                data = b''
            if not data:
                # Keep the PTY open until cleanup for terminal-mode inspection.
                if fd == self.control:
                    os.close(self.control)
                    self.control = None
                    if self.pending:
                        self.control_error = 'completion pipe closed with a partial event'
                else:
                    self.pty_eof = True
                self._reap()
                continue
            if fd == self.fd:
                self.raw.extend(data)
                self.stream.feed(data)
            else:
                if self.control_error:
                    continue
                self.pending += data
                if len(self.pending) > 4096:
                    self.control_error = 'completion event exceeded 4096 bytes'
                    continue
                while b'\n' in self.pending:
                    line, self.pending = self.pending.split(b'\n', 1)
                    try:
                        sequence, status = map(int, line.split())
                        expected = self.events[-1][0] + 1 if self.events else 1
                        if sequence != expected or not 0 <= status <= 255:
                            raise ValueError(f'completion event {(sequence, status)}, expected sequence {expected} and status 0..255')
                    except ValueError as error:
                        self.control_error = f'invalid completion event {line!r}: {error}'
                        break
                    self.events.append((sequence, status))
        self._reap()

    def _fail(self, message):
        path = self.save_failure(message)
        raise HarnessFailure(f'{message}; shell status={self.returncode}; artifacts: {path}\n'
                             + '\n'.join(self.screen.display), path, self.root)

    def wait(self, predicate, expected, timeout=None, *, require_control=False, allow_exit=False):
        timeout = self.timeout if timeout is None else timeout
        end = time.monotonic() + timeout
        self._record(expect=expected, timeout=timeout)
        while True:
            self.pump(0)
            if self.control_error:
                self._fail(f'Expected {expected}: {self.control_error}')
            if self.terminal_hung_up and not allow_exit:
                self._fail(f'Expected {expected}: terminal hung up')
            if self.returncode is not None and not allow_exit:
                self._fail(f'Expected {expected}: shell terminated unexpectedly')
            if predicate():
                return
            if require_control and self.control is None:
                self._fail(f'Expected {expected}: completion pipe closed')
            if time.monotonic() >= end or (self.returncode is not None and not allow_exit):
                self._fail(f'Expected {expected}: deadline expired or shell exited')
            self.pump(min(.05, max(0, end - time.monotonic())))

    def send(self, data):
        self._record(send_hex=data.hex())
        if self.terminal_hung_up:
            self._fail('Cannot send input: terminal hung up')
        end = time.monotonic() + 5
        while data:
            try:
                count = os.write(self.fd, data)
                data = data[count:]
            except BlockingIOError:
                self.pump(.01)
            if time.monotonic() >= end:
                raise TimeoutError('PTY input did not drain')

    def type(self, text):
        self.send(text.encode())

    def press(self, key):
        self.send(self.KEYS[key])

    def paste(self, text):
        self.send(b'\x1b[200~' + text.encode() + b'\x1b[201~')

    def expect_screen(self, predicate, expected, timeout=None):
        self._record(expect=expected)
        self.wait(lambda: predicate(self.screen), expected, timeout)

    def expect_input(self, text, *, cursor_column=None, timeout=None):
        # Single-row assertions are intentionally exact, including erased tails.
        line = '❯ ' + text
        if cursor_column is None:
            from wcwidth import wcswidth
            cursor_column = wcswidth(line)
        self.expect_screen(
            lambda screen: screen.display[screen.cursor.y].rstrip() == line.rstrip()
            and screen.cursor.x == cursor_column,
            f'input {line!r}, cursor column {cursor_column}', timeout=timeout,
        )

    def expect_output(self, *lines, timeout=None):
        def matches(screen):
            visible = [row.rstrip() for row in screen.display]
            return any(visible[i:i + len(lines)] == list(lines)
                       for i in range(len(visible) - len(lines) + 1))
        self.expect_screen(matches, f'consecutive output rows {lines!r}', timeout=timeout)

    def start_command(self, *, typeahead=b''):
        """Send Enter and optional typeahead together, without waiting for exit."""
        self.pump(0)
        command = PendingCommand(self.events[-1][0] + 1, len(self.raw))
        self.send(b'\r' + typeahead)
        return command

    def finish_command(self, command, *, timeout=None):
        self.wait(lambda: any(seq == command.sequence for seq, _ in self.events),
                  f'command completion {command.sequence}', timeout=timeout, require_control=True)
        self.expect_input('')
        status = next(status for seq, status in self.events if seq == command.sequence)
        return Result(status, bytes(self.raw[command.terminal_offset:]))

    def submit(self, *, timeout=None):
        return self.finish_command(self.start_command(), timeout=timeout)

    def capture(self, script, *, timeout=None):
        """For non-TTY commands only: redirect each stream before executing."""
        stdout, stderr = self.root / 'stdout', self.root / 'stderr'
        stdout.unlink(missing_ok=True)
        stderr.unlink(missing_ok=True)
        command = '{\n' + script + '\n} >' + shlex.quote(str(stdout)) + ' 2>' + shlex.quote(str(stderr))
        self.paste(command)
        result = self.submit(timeout=timeout)
        result.stdout, result.stderr = stdout.read_bytes(), stderr.read_bytes()
        return result

    def check_result(self, result, *, stdout=None, stderr=None, status=0):
        expected = dict(status=status)
        actual = dict(status=result.status)
        if stdout is not None:
            expected['stdout'], actual['stdout'] = stdout, result.stdout
        if stderr is not None:
            expected['stderr'], actual['stderr'] = stderr, result.stderr
        self._record(expected_result=repr(expected), actual_result=repr(actual))
        if expected != actual:
            self._fail(f'Command result mismatch: expected {expected!r}, actual {actual!r}')

    def stock(self, script):
        return subprocess.run([str(self.launcher), '--stock', '-c', script],
                              env=self.env, cwd=self.cwd, capture_output=True, timeout=5)

    def resize(self, columns, rows):
        self._record(resize=[columns, rows])
        self.screen.resize(lines=rows, columns=columns)
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack('HHHH', rows, columns, 0, 0))
        os.kill(self.pid, signal.SIGWINCH)

    def hangup(self):
        """Close the owned PTY master, without sending a synthetic process signal."""
        if self.fd is None:
            self._fail('Cannot hang up: terminal master is already closed')
        self.pump(0)
        self.processes.refresh()
        self._record(terminal_hangup=True)
        os.close(self.fd)
        self.fd = None
        self.pty_eof = True
        self.terminal_hung_up = True

    def exit(self, status=0):
        self.press('Ctrl-D')
        self.wait(lambda: self.returncode is not None, f'exit status {status}', allow_exit=True)
        assert self.returncode == status, (self.returncode, status)
        modes = termios.tcgetattr(self.fd)
        assert modes[3] & termios.ICANON, 'canonical terminal mode was not restored'
        assert modes[3] & termios.ECHO, 'terminal echo was not restored'
        assert bytes(self.raw).rfind(b'\x1b[?2004l') > bytes(self.raw).rfind(b'\x1b[?2004h'), \
            'bracketed paste was not disabled'

    def save_failure(self, reason):
        if self.failure_reason is None:
            self.failure_reason = reason
            self.failure_state = dict(events=list(self.events),
                                      cursor=[self.screen.cursor.x, self.screen.cursor.y],
                                      dimensions=[self.screen.columns, self.screen.lines],
                                      process_status=self.returncode, action_count=len(self.actions),
                                      terminal_bytes=len(self.raw))
        if self.artifact is None:
            base = ROOT / 'target/test-artifacts'
            base.mkdir(parents=True, exist_ok=True)
            name = ''.join(c if c.isalnum() or c in '-_' else '_' for c in self.name)
            self.artifact = pathlib.Path(tempfile.mkdtemp(prefix=name + '-', dir=base))
        # Preserve the failing frame. Cleanup may print a prompt or complete an
        # interrupted command; those observations belong in separate artifacts.
        if not (self.artifact / 'terminal.bin').exists():
            (self.artifact / 'terminal.bin').write_bytes(self.raw)
            (self.artifact / 'screen.txt').write_text('\n'.join(self.screen.display))
        (self.artifact / 'terminal-final.bin').write_bytes(self.raw)
        (self.artifact / 'screen-final.txt').write_text('\n'.join(self.screen.display))
        report = dict(reason=self.failure_reason, actions=self.actions, events=self.events,
                      failure_state=self.failure_state, cursor=self.failure_state['cursor'],
                      dimensions=self.failure_state['dimensions'],
                      final_cursor=[self.screen.cursor.x, self.screen.cursor.y],
                      process_status=self.returncode, processes=self.processes.report(),
                      completion_error=self.control_error, completion_pending_hex=self.pending.hex(),
                       completion_pipe_open=self.control is not None, cleanup=self.cleanup,
                       terminal_hung_up=self.terminal_hung_up,
                      cleanup_errors=self.cleanup_errors, fixture=str(self.root),
                       fixture_exists=self.root.exists(), launcher=str(self.launcher))
        build = ROOT / 'target/build-info.json'
        if build.exists():
            report['build'] = json.loads(build.read_text())
        manifest = self.launcher.parent.parent / 'manifest.json'
        if manifest.exists():
            try:
                bundle = json.loads(manifest.read_text())
                report['bundle_id'] = bundle['bundle_id']
                report['build'] = bundle['build']
                report['bundle_source_sha256'] = bundle['source'].get('sha256')
            except (OSError, ValueError, KeyError) as error:
                report['bundle_manifest_error'] = str(error)
        (self.artifact / 'report.json').write_text(json.dumps(report, indent=2))
        for name in ('stdout', 'stderr'):
            if (self.root / name).exists():
                (self.artifact / name).write_bytes((self.root / name).read_bytes())
        return self.artifact

    def close(self):
        if self.closed:
            return
        self._closing = True
        started = time.monotonic()
        deadline = started + self.cleanup_timeout
        try:
            self.processes.refresh()
            self._reap()
            if self.returncode is None and not self.pty_eof:
                try:
                    self._record(cleanup_send_hex='0304')
                    os.write(self.fd, b'\x03\x04')
                except (OSError, BlockingIOError):
                    pass
            for number, end in [(None, min(deadline, started + .25)),
                                (signal.SIGTERM, min(deadline, started + .65)),
                                (signal.SIGKILL, deadline)]:
                if number is not None:
                    self.processes.signal(number)
                while time.monotonic() < end:
                    self.processes.refresh()
                    self._reap()
                    if not self.processes.live() and self.returncode is not None:
                        break
                    self.pump(.02)
                    if number == signal.SIGKILL:
                        self.processes.signal(number)
                if not self.processes.live() and self.returncode is not None:
                    break
            self.processes.refresh()
            self._reap()
            if self.processes.live() or self.returncode is None:
                self.cleanup_errors.append('owned processes remain after cleanup deadline')
        except Exception as error:
            self.cleanup_errors.append(f'process cleanup: {error}')
            # This unreaped PID came directly from pty.fork, not a name search.
            if self.returncode is None:
                try:
                    os.kill(self.pid, signal.SIGKILL)
                    while self.returncode is None and time.monotonic() < deadline:
                        self._reap()
                        if self.returncode is None:
                            time.sleep(.01)
                except (ProcessLookupError, ChildProcessError):
                    pass
        finally:
            self.cleanup = dict(elapsed_seconds=time.monotonic() - started,
                                deadline_seconds=self.cleanup_timeout)
            if self.artifact is not None or self.cleanup_errors:
                try:
                    self.save_failure('cleanup failed')
                except Exception as error:
                    self.cleanup_errors.append(f'artifact before cleanup: {error}')
            for name in ('fd', 'control'):
                descriptor = getattr(self, name)
                if descriptor is not None:
                    try:
                        os.close(descriptor)
                    except OSError as error:
                        self.cleanup_errors.append(f'close {name}: {error}')
                    setattr(self, name, None)
            try:
                shutil.rmtree(self.root)
            except OSError as error:
                self.cleanup_errors.append(f'remove fixture: {error}')
            self.closed = True
            if self.artifact is not None or self.cleanup_errors:
                self.save_failure('cleanup failed')
        if self.cleanup_errors:
            raise HarnessFailure('; '.join(self.cleanup_errors), self.artifact, self.root)
