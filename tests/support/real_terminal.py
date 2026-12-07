"""Guided acceptance fixtures using the terminal application's own PTY.

No GUI automation is performed here. The operator supplies physical key/paste/
resize actions and screenshot evidence. Shell hooks report machine-checkable
results through files in the private run directory.
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import platform
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import termios
import time

from support.terminal_cases import STEPS

ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / 'scripts/terminal_acceptance.py'


def write_json(path, value):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value, indent=2, ensure_ascii=False) + '\n')
    temporary.replace(path)


def read_json(path):
    return json.loads(path.read_text())


def quote(value):
    return shlex.quote(str(value))


def fixture_environment(run, terminal=None):
    """Never inherit the operator's HOME, config, worker or managed-lease vars."""
    env = dict(terminal or {}, HOME=str(run / 'home'),
               PATH=str(run / 'tools') + ':/usr/bin:/bin:/usr/sbin:/sbin',
               LANG='en_US.UTF-8', LC_ALL='en_US.UTF-8', TZ='UTC',
               XDG_CONFIG_HOME=str(run / 'config'), XDG_STATE_HOME=str(run / 'state'),
               XDG_CACHE_HOME=str(run / 'cache'), RT_RUN=str(run),
               RZSH_CONFIG_DIR=str(run / 'config/rzsh'), RZSH_STATE_DIR=str(run / 'state/rzsh'))
    report = read_json(run / 'run.json')
    if report.get('bundle_id'):
        env['RT_EXPECTED_BUNDLE_ID'] = report['bundle_id']
    return env


def inspect_launcher(run, launcher, phase):
    """Retain the explicit entry's own doctor result, not checkout build metadata."""
    result = subprocess.run([str(launcher), 'doctor', '--json'], env=fixture_environment(run),
                            cwd=run / 'work', capture_output=True, timeout=30)
    (run / (phase + '-doctor.stdout')).write_bytes(result.stdout)
    (run / (phase + '-doctor.stderr')).write_bytes(result.stderr)
    try:
        doctor = json.loads(result.stdout)
        identity = doctor['bundle_id']
        checks = doctor['checks']
        if (result.returncode or not isinstance(identity, str) or len(identity) != 64
                or any(char not in '0123456789abcdef' for char in identity)
                or not isinstance(checks, list) or not checks
                or not all(check['passed'] is True for check in checks)
                or not isinstance(doctor['build'], dict)):
            raise ValueError('doctor failed or did not identify a complete bundle')
    except (ValueError, KeyError, TypeError) as error:
        raise RuntimeError(f'Explicit launcher doctor did not pass: {error}; evidence: {run}') from error
    write_json(run / (phase + '-doctor.json'), doctor)
    return doctor


def prepare(terminal, font, version='unrecorded', through_tmux=False, *, base=None,
            evidence_kind='real-terminal', launcher=None):
    explicit = launcher is not None
    selected = Path(launcher).expanduser().resolve() if explicit else ROOT / 'target/bin/rzsh'
    if not selected.is_file() or not os.access(selected, os.X_OK):
        if explicit:
            raise RuntimeError('Explicit launcher is missing or not executable: ' + str(selected))
        raise RuntimeError('Build first: bash scripts/build.sh')
    if through_tmux and not shutil.which('tmux'):
        raise RuntimeError('tmux is unavailable; direct runs remain available')
    base = Path(base or ROOT / 'target/terminal-runs')
    base.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix=terminal + '-', dir=base)).resolve()
    run.chmod(0o700)
    for name in ('home', 'config/rzsh', 'state', 'cache', 'work', 'results', 'events', 'screenshots', 'inputs'):
        (run / name).mkdir(parents=True, exist_ok=True)
    (run / 'tools').mkdir()
    # Python is a declared bundle prerequisite, not assumed to exist in /usr/bin.
    # Expose only the interpreter used by the controller, not its whole bin dir.
    (run / 'tools/python3').symlink_to(Path(sys.executable).resolve())
    (run / 'config/rzsh/config.toml').write_text('suggestions=false\n')
    # Test-only helpers preserve command status. No editor implementation hooks.
    init = '''
zmodload -e rzsh/editor || return 1
# Publish exact startup values before allowing any test command. NUL separators
# preserve spaces/Unicode without relying on shell-to-JSON quoting.
builtin printf '%s\\0' "$RZSH_ROOT" "${RZSH_INSTALL_VERSION-}" "${RZSH_INSTALL_ROOT-}" \\
    "$RZSH_WORKER" "$HOME" "$RZSH_CONFIG_DIR" "$RZSH_STATE_DIR" "$XDG_CACHE_HOME" "$$" \\
    >| "$RT_RUN/shell-identity.tmp"
command mv -- "$RT_RUN/shell-identity.tmp" "$RT_RUN/shell-identity.ready"
if [[ -n ${RT_EXPECTED_BUNDLE_ID-} && -n ${RZSH_INSTALL_VERSION-} &&
      $RZSH_INSTALL_VERSION != $RT_EXPECTED_BUNDLE_ID ]]; then
    print -u2 -- 'Acceptance bundle selection changed; prepare a new run.'
    exit 78
fi
typeset -gi _rt_sequence=0
function rt-record {
    (( $# == 2 )) || return 2
    case $1 in
        edit|unicode|paste-one|paste-two|undo|cancelled|recovery) ;;
        *) return 2 ;;
    esac
    print -r -- "$2" >| "$RT_RUN/results/$1"
    print -r -- "$2"
}
function _rt_preexec {
    print -r -- "$1" >| "$RT_RUN/events/$((_rt_sequence + 1)).command"
}
function _rt_precmd {
    local saved=$?
    (( ++_rt_sequence ))
    # Rename publishes a complete event; observers never read a partial record.
    print -r -- "$_rt_sequence $saved $$" >| "$RT_RUN/events/$_rt_sequence.tmp"
    command mv -- "$RT_RUN/events/$_rt_sequence.tmp" "$RT_RUN/events/$_rt_sequence.ready"
    return $saved
}
preexec_functions+=(_rt_preexec)
precmd_functions+=(_rt_precmd)
'''
    (run / 'config/rzsh/init.zsh').write_text(init)
    launch = [sys.executable, str(CLI), '_launch', str(run)]
    tmux_version = None
    if through_tmux:
        tmux = shutil.which('tmux')
        tmux_version = subprocess.check_output([tmux, '-V'], text=True).strip()
        launch = [tmux, '-L', run.name, '-f', '/dev/null', 'new-session', '-s', 'acceptance',
                  shlex.join(launch)]
    launch_text = '#!/bin/sh\nexec ' + shlex.join(launch) + '\n'
    (run / 'launch.sh').write_text(launch_text)
    (run / 'launch.sh').chmod(0o700)
    write_json(run / 'run.json', dict(
        schema=2, created=datetime.datetime.now(datetime.timezone.utc).isoformat(),
        terminal=terminal, terminal_version=version, font=font, through_tmux=through_tmux,
        tmux_version=tmux_version, evidence_kind=evidence_kind, host=platform.platform(),
        python=sys.version, launch_command=shlex.join(['sh', str(run / 'launch.sh')]),
        scope='guided editing/Unicode/resize/paste/interrupt/exit subset',
        status='pending', step_count=len(STEPS), completed=[],
        launcher=dict(path=str(selected), kind='explicit-bundle' if explicit else 'development'),
        bundle_id=None,
    ))
    if explicit:
        try:
            doctor = inspect_launcher(run, selected, 'prepare')
            report = read_json(run / 'run.json')
            report['bundle_id'] = doctor['bundle_id']
            write_json(run / 'run.json', report)
            write_json(run / 'build-info.json', doctor['build'])
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
            report = read_json(run / 'run.json')
            report.update(status='failed', preparation_error=str(error))
            write_json(run / 'run.json', report)
            raise RuntimeError(f'Launcher preparation failed: {error}; evidence: {run}') from error
    else:
        build = ROOT / 'target/build-info.json'
        if build.exists():
            shutil.copyfile(build, run / 'build-info.json')
    write_json(run / 'scenarios.json', STEPS)
    for step in STEPS:
        for index, (action, value) in enumerate(step['actions']):
            if action in ('type', 'paste'):
                (run / 'inputs' / f"{step['id']}-{index}.txt").write_text(value)
    return run


def shell_identity(run):
    names = ('root', 'install_version', 'install_root', 'worker', 'home', 'config_dir',
             'state_dir', 'cache_dir', 'pid')
    data = (run / 'shell-identity.ready').read_bytes().split(b'\0')
    if len(data) != len(names) + 1 or data[-1]:
        raise AssertionError('Invalid shell startup identity record')
    actual = dict(zip(names, map(os.fsdecode, data[:-1])))
    expected_dirs = dict(home=run / 'home', config_dir=run / 'config/rzsh',
                         state_dir=run / 'state/rzsh', cache_dir=run / 'cache')
    if any(actual[name] != str(path) for name, path in expected_dirs.items()):
        raise AssertionError('Acceptance shell escaped its isolated HOME/config/state/cache')
    process = read_json(run / 'process.json')
    if actual['pid'] != str(process['shell_pid']):
        raise AssertionError('Startup identity does not belong to the launched shell')
    report = read_json(run / 'run.json')
    actual['launcher'] = report['launcher']['path']
    actual['bundle_id'] = None
    if report['bundle_id'] is not None:
        snapshot = run / 'bundle-manifest.json'
        raw = (snapshot if snapshot.exists() else Path(actual['root']) / 'manifest.json').read_bytes()
        manifest = json.loads(raw)
        identity = manifest.pop('bundle_id')
        canonical = json.dumps(manifest, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode()
        if identity != report['bundle_id'] or hashlib.sha256(canonical).hexdigest() != identity:
            raise AssertionError('Launched bundle identity differs from the prepared full bundle ID')
        if actual['worker'] != str(Path(actual['root']) / 'libexec/rzsh-worker'):
            raise AssertionError('Launched worker is not pinned to the recorded bundle')
        if actual['install_version']:
            if (actual['install_version'] != identity
                    or Path(actual['root']) != Path(actual['install_root']) / 'versions' / identity):
                raise AssertionError('Managed selection differs from the prepared full bundle ID')
            actual['kind'] = 'managed'
        else:
            actual['kind'] = 'bundle'
        actual.update(bundle_id=identity, manifest_sha256=hashlib.sha256(raw).hexdigest(),
                      source_sha256=manifest['source'].get('sha256'))
    else:
        actual['kind'] = 'development'
    return actual


def verify_identity(run):
    """Check identity on every reviewed step, not just the initial doctor call."""
    if (run / 'launch-error.json').exists():
        raise AssertionError('Launch failed; inspect launch-error.json and prepare a new run')
    try:
        actual = shell_identity(run)
        recorded = read_json(run / 'shell-identity.json')
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise AssertionError('Missing/invalid launcher identity evidence: ' + str(error)) from error
    if actual != recorded:
        raise AssertionError('Shell identity changed after launch; prepare a new run')
    return actual


def events(run):
    result = []
    for path in sorted((run / 'events').glob('*.ready'), key=lambda p: int(p.stem)):
        sequence, status, pid = map(int, path.read_text().split())
        if sequence != len(result) + 1 or sequence != int(path.stem):
            raise AssertionError('Completion event sequence is missing or invalid')
        result.append(dict(sequence=sequence, status=status, pid=pid))
    return result


def wait_ready(run, after=0, timeout=5):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        observed = events(run)
        if len(observed) > after:
            return observed[-1]
        if (run / 'exit.json').exists():
            raise AssertionError('Shell exited before the expected completion event')
        time.sleep(.02)  # Poll the independent event channel; never assume readiness from elapsed time.
    raise AssertionError(f'No completion event after sequence {after} within {timeout}s')


def terminal_size(run):
    try:
        tty = read_json(run / 'terminal.json')['tty']
        fd = os.open(tty, os.O_RDONLY | os.O_NOCTTY)
        try:
            size = os.get_terminal_size(fd)
            return [size.columns, size.lines]
        finally:
            os.close(fd)
    except OSError:
        return None


def begin_step(run, step):
    report = read_json(run / 'run.json')
    steps = read_json(run / 'scenarios.json')
    if len(report['completed']) >= len(steps) or steps[len(report['completed'])]['id'] != step['id']:
        raise AssertionError('Steps must be performed and reviewed in order')
    if report.get('active'):
        raise AssertionError('This step is already active; check it or start a new run')
    observed = events(run)
    if not observed:
        raise AssertionError('Launch the fixture and wait for its first prompt before starting')
    verify_identity(run)
    report['active'] = dict(id=step['id'], before=len(observed), started=time.time(),
                            terminal_size=terminal_size(run))
    write_json(run / 'run.json', report)


def verify_behavior(run, step, before, timeout=5):
    end = time.monotonic() + timeout
    if not step.get('exited') and (run / 'exit.json').exists():
        raise AssertionError('Shell exited during a step that requires an interactive session')
    if step.get('exited'):
        while not (run / 'exit.json').exists() and time.monotonic() < end:
            time.sleep(.02)
        if not (run / 'exit.json').exists():
            raise AssertionError('No shell exit report within deadline')
        result = read_json(run / 'exit.json')
        if result['status'] != 0 or not result['modes_restored']:
            raise AssertionError(f'Bad exit/restoration: {result}')
    elif 'status' in step:
        event = wait_ready(run, before, timeout)
        if event['status'] != step['status']:
            raise AssertionError(f"Command status {event['status']}, expected {step['status']}")
    elif len(events(run)) != before:
        raise AssertionError('A command completed during an editing-only step')
    for name, expected in step.get('outputs', {}).items():
        path = run / 'results' / name
        actual = path.read_bytes() if path.exists() else None
        if actual != expected.encode():
            raise AssertionError(f'{name}: expected {expected.encode()!r}, actual {actual!r}')
    for name in step.get('absent', []):
        if (run / 'results' / name).exists():
            raise AssertionError(f'{name} executed before it was submitted or after cancellation')


def check_step(run, verdict, screenshot=None, notes='', *, timeout=5):
    report = read_json(run / 'run.json')
    if not report.get('active'):
        raise AssertionError('Start the next step before checking its result')
    step = next(item for item in read_json(run / 'scenarios.json') if item['id'] == report['active']['id'])
    result = dict(id=step['id'], visual=verdict, notes=notes, screenshot=None,
                  terminal_size=terminal_size(run))
    if screenshot:
        source = Path(screenshot).expanduser().resolve()
        signature = source.read_bytes()[:8]
        if signature != b'\x89PNG\r\n\x1a\n':
            raise ValueError('Screenshot evidence must be a PNG file')
        destination = run / 'screenshots' / (step['id'] + '.png')
        if source != destination.resolve():
            shutil.copyfile(source, destination)
        result['screenshot'] = str(destination.relative_to(run))
    try:
        verify_identity(run)
        for action, target in step['actions']:
            if action == 'resize':
                initial, actual = report['active']['terminal_size'], result['terminal_size']
                if not initial or not actual:
                    raise AssertionError('Could not measure actual terminal dimensions')
                narrower = target[0] < initial[0]
                if (narrower and actual[0] >= initial[0]) or (not narrower and actual[0] <= initial[0]):
                    raise AssertionError(f'Terminal did not resize in the expected direction: {initial} -> {actual}')
        verify_behavior(run, step, report['active']['before'], timeout)
        result['behavior'] = 'passed'
    except AssertionError as exc:
        result['behavior'] = 'failed'
        result['error'] = str(exc)
    result['events'] = events(run)
    result['finished'] = time.time()
    report['completed'].append(result)
    report.pop('active')
    report['status'] = summarize(report)
    write_json(run / 'run.json', report)
    return result


def summarize(report):
    if any(item['behavior'] == 'failed' or item['visual'] == 'fail' for item in report['completed']):
        return 'failed'
    if len(report['completed']) != report['step_count']:
        return 'pending'
    if report['evidence_kind'] != 'real-terminal':
        return 'protocol-only'
    if report['terminal_version'] == 'unrecorded':
        return 'needs-review'
    if any(item['visual'] != 'pass' or not item['screenshot'] for item in report['completed']):
        return 'needs-review'
    return 'subset-passed'


def launch(run):
    if not os.isatty(0) or not os.isatty(1):
        raise RuntimeError('Run launch.sh inside the terminal being tested; it requires a real TTY')
    # Exclusive creation prevents a second shell from corrupting this run's events.
    with (run / 'launched').open('x') as stream:
        stream.write(str(os.getpid()))
    baseline = termios.tcgetattr(0)
    flags = termios.ICANON | termios.ECHO
    if baseline[3] & flags != flags:
        raise RuntimeError('The test must start with canonical input and echo enabled')
    size = os.get_terminal_size(0)
    meta = {key: os.environ[key] for key in ('TERM', 'COLORTERM', 'TERM_PROGRAM', 'TERM_PROGRAM_VERSION',
                                           'TERMINFO', 'TERMINFO_DIRS')
            if key in os.environ}
    write_json(run / 'terminal.json', dict(environment=meta, tty=os.ttyname(0),
               columns=size.columns, rows=size.lines, tmux=bool(os.environ.get('TMUX'))))
    report = read_json(run / 'run.json')
    if report['through_tmux'] != bool(os.environ.get('TMUX')):
        raise RuntimeError('Actual tmux presence does not match the prepared run')
    if report.get('schema') != 2 or not report.get('launcher'):
        raise RuntimeError('Prepare a new run to record its explicit launcher identity')
    selected = Path(report['launcher']['path'])
    if report['bundle_id'] is not None:
        try:
            doctor = inspect_launcher(run, selected, 'launch')
            if doctor['bundle_id'] != report['bundle_id']:
                raise RuntimeError('Bundle selection changed since prepare; prepare a new run')
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
            write_json(run / 'launch-error.json', dict(error=str(error), phase='preflight'))
            raise
    env = fixture_environment(run, meta)
    for key in ('TMUX', 'TMUX_PANE'):
        if key in os.environ:
            env[key] = os.environ[key]
    # Inherit the application's terminal directly: no nested PTY or emulator.
    try:
        child = subprocess.Popen([str(selected), '-i'], env=env, cwd=run / 'work')
    except OSError as error:
        write_json(run / 'launch-error.json', dict(error=str(error), phase='spawn'))
        raise
    write_json(run / 'process.json', dict(launcher_pid=os.getpid(), shell_pid=child.pid,
               launcher=str(selected), prepared_bundle_id=report['bundle_id']))
    try:
        deadline = time.monotonic() + 10
        while not (run / 'shell-identity.ready').exists():
            if child.poll() is not None or time.monotonic() >= deadline:
                raise RuntimeError('Shell failed to publish its startup identity')
            time.sleep(.02)
        actual = shell_identity(run)
        write_json(run / 'shell-identity.json', actual)
        if actual['bundle_id'] is not None:
            shutil.copyfile(Path(actual['root']) / 'manifest.json', run / 'bundle-manifest.json')
        status = child.wait()
    except BaseException as error:
        write_json(run / 'launch-error.json', dict(error=str(error), phase='shell-startup-or-wait'))
        if child.poll() is None:
            child.terminate()
        try:
            child.wait(timeout=2)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()
        raise
    finally:
        # Read before repairing so restoration defects are retained in the report.
        after = termios.tcgetattr(0)
        restored = (after[3] & flags) == (baseline[3] & flags)
        write_json(run / 'exit.json', dict(status=child.returncode,
                   modes_restored=restored, baseline_lflag=baseline[3], final_lflag=after[3]))
        old = signal.signal(signal.SIGTTOU, signal.SIG_IGN)
        try:
            termios.tcsetattr(0, termios.TCSANOW, baseline)
        finally:
            signal.signal(signal.SIGTTOU, old)
    print(f'\nAcceptance shell exited: status={status}, terminal modes restored={restored}')
    print('Return to the controller to review the exit step. Evidence:', run)
    return 0 if status == 0 and restored else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    create = commands.add_parser('prepare', help='Create an isolated guided terminal run')
    create.add_argument('--terminal', choices=['ghostty', 'kitty'], required=True)
    create.add_argument('--version', default='unrecorded')
    create.add_argument('--font', required=True, help='Font family, size and relevant width settings')
    create.add_argument('--tmux', action='store_true')
    create.add_argument('--launcher', type=Path,
                        help='Explicit managed public entry or bundle bin/rzsh; records full bundle ID')
    for name in ('next', 'check', 'report', '_launch'):
        sub = commands.add_parser(name)
        sub.add_argument('run', type=Path)
        if name == 'check':
            sub.add_argument('--visual', choices=['pass', 'fail', 'pending'], default='pending')
            sub.add_argument('--screenshot', type=Path)
            sub.add_argument('--notes', default='')
    args = parser.parse_args(argv)
    if args.command == 'prepare':
        run = prepare(args.terminal, args.font, args.version, args.tmux, launcher=args.launcher)
        print('Run directory:', run)
        report = read_json(run / 'run.json')
        print('Launcher:', report['launcher']['path'])
        print('Full bundle ID:', report['bundle_id'] or 'development checkout; no portable bundle identity')
        print('In a NEW window of the named terminal, execute:')
        print(read_json(run / 'run.json')['launch_command'])
        print('Then, from this controller terminal:')
        print(shlex.join([sys.executable, str(CLI), 'next', str(run)]))
        return 0
    run = args.run.resolve()
    if args.command == '_launch':
        return launch(run)
    report = read_json(run / 'run.json')
    if (run / 'launch-error.json').exists():
        report.update(status='failed', launch_error=read_json(run / 'launch-error.json'))
    if (run / 'shell-identity.json').exists():
        report['shell_identity'] = read_json(run / 'shell-identity.json')
    if args.command == 'report' and (events(run) or (run / 'shell-identity.json').exists()):
        try:
            report['shell_identity'] = verify_identity(run)
        except AssertionError as error:
            report.update(status='failed', identity_error=str(error))
    if args.command == 'next':
        steps = read_json(run / 'scenarios.json')
        index = len(report['completed'])
        if index == len(steps):
            print('All steps reviewed. Status:', report['status'])
            return 0
        step = steps[index]
        begin_step(run, step)
        print('Perform these actions in the TEST window:', step['id'])
        for index, (action, value) in enumerate(step['actions']):
            print(f'  {action}: {json.dumps(value, ensure_ascii=False)}')
            if action == 'paste':
                print('    Exact clipboard payload:', run / 'inputs' / f"{step['id']}-{index}.txt")
        print('Inspect:', step['visual'])
        print('Take a PNG screenshot of the test window, then use check with --visual and --screenshot.')
        return 0
    if args.command == 'check':
        result = check_step(run, args.visual, args.screenshot, args.notes)
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 1 if result['behavior'] == 'failed' or result['visual'] == 'fail' else 0
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report['status'] == 'subset-passed' else 1
