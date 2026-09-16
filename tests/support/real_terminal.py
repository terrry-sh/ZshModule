"""Guided acceptance fixtures using the terminal application's own PTY.

No GUI automation is performed here. The operator supplies physical key/paste/
resize actions and screenshot evidence. Shell hooks report machine-checkable
results through files in the private run directory.
"""
from __future__ import annotations

import argparse
import datetime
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


def prepare(terminal, font, version='unrecorded', through_tmux=False, *, base=None,
            evidence_kind='real-terminal'):
    if not (ROOT / 'target/bin/rzsh').is_file():
        raise RuntimeError('Build first: bash scripts/build.sh')
    if through_tmux and not shutil.which('tmux'):
        raise RuntimeError('tmux is unavailable; direct runs remain available')
    base = Path(base or ROOT / 'target/terminal-runs')
    base.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix=terminal + '-', dir=base)).resolve()
    for name in ('home', 'config/rzsh', 'state', 'cache', 'work', 'results', 'events', 'screenshots', 'inputs'):
        (run / name).mkdir(parents=True, exist_ok=True)
    (run / 'config/rzsh/config.toml').write_text('suggestions=false\n')
    # Test-only helpers preserve command status. No editor implementation hooks.
    init = '''
zmodload -e rzsh/editor || return 1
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
    build = ROOT / 'target/build-info.json'
    if build.exists():
        shutil.copyfile(build, run / 'build-info.json')
    write_json(run / 'run.json', dict(
        schema=1, created=datetime.datetime.now(datetime.timezone.utc).isoformat(),
        terminal=terminal, terminal_version=version, font=font, through_tmux=through_tmux,
        tmux_version=tmux_version, evidence_kind=evidence_kind, host=platform.platform(),
        python=sys.version, launch_command=shlex.join(['sh', str(run / 'launch.sh')]),
        scope='guided editing/Unicode/resize/paste/interrupt/exit subset',
        status='pending', step_count=len(STEPS), completed=[],
    ))
    write_json(run / 'scenarios.json', STEPS)
    for step in STEPS:
        for index, (action, value) in enumerate(step['actions']):
            if action in ('type', 'paste'):
                (run / 'inputs' / f"{step['id']}-{index}.txt").write_text(value)
    return run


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
    env = dict(meta, HOME=str(run / 'home'), PATH='/usr/bin:/bin:/usr/sbin:/sbin',
               LANG='en_US.UTF-8', LC_ALL='en_US.UTF-8', TZ='UTC',
               XDG_CONFIG_HOME=str(run / 'config'), XDG_STATE_HOME=str(run / 'state'),
               XDG_CACHE_HOME=str(run / 'cache'), RT_RUN=str(run))
    for key in ('TMUX', 'TMUX_PANE'):
        if key in os.environ:
            env[key] = os.environ[key]
    # Inherit the application's terminal directly: no nested PTY or emulator.
    child = subprocess.Popen([str(ROOT / 'target/bin/rzsh'), '-i'], env=env, cwd=run / 'work')
    write_json(run / 'process.json', dict(launcher_pid=os.getpid(), shell_pid=child.pid))
    try:
        status = child.wait()
    except BaseException:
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
    for name in ('next', 'check', 'report', '_launch'):
        sub = commands.add_parser(name)
        sub.add_argument('run', type=Path)
        if name == 'check':
            sub.add_argument('--visual', choices=['pass', 'fail', 'pending'], default='pending')
            sub.add_argument('--screenshot', type=Path)
            sub.add_argument('--notes', default='')
    args = parser.parse_args(argv)
    if args.command == 'prepare':
        run = prepare(args.terminal, args.font, args.version, args.tmux)
        print('Run directory:', run)
        print('In a NEW window of the named terminal, execute:')
        print(read_json(run / 'run.json')['launch_command'])
        print('Then, from this controller terminal:')
        print(shlex.join([sys.executable, str(CLI), 'next', str(run)]))
        return 0
    run = args.run.resolve()
    if args.command == '_launch':
        return launch(run)
    report = read_json(run / 'run.json')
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
