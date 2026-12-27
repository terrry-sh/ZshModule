#!/usr/bin/env python3
"""Explicit setup and read-only diagnostics for the development bundle."""
import json
import os
import pathlib
import platform
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent


def help_text():
    return """rzsh — Zsh 5.9 with a Rust editor (development build)

  rzsh                          Start an isolated interactive shell
  rzsh --stock                  Start the bundled shell with stock ZLE and -f
  rzsh doctor [--json]          Check this bundle, configuration and providers
  rzsh init                     Create example config.toml without overwriting files
  rzsh configure [--print-path] Open the offline settings form or print its path
  rzsh completions inspect [--cursor BYTE] [--] LINE  Inspect completion candidates as JSON
  rzsh [Zsh arguments]          Pass other arguments to the bundled Zsh

Inside the shell: rzsh-config help, rzsh-config reload, abbr list.
Settings: $RZSH_CONFIG_DIR/config.toml; shell setup: $RZSH_CONFIG_DIR/init.zsh.
No existing .zshrc is loaded automatically. See docs/DESIGN.md and README.md.
"""


def doctor():
    info = json.loads((ROOT / 'target/build-info.json').read_text())
    checks = []

    def check(name, args, expected=None, exact=False):
        try:
            result = subprocess.run(args, capture_output=True, timeout=3)
            output = (result.stdout + result.stderr).decode(errors='replace').strip()
            passed = result.returncode == 0 and (expected is None or (output == expected if exact else expected in output))
        except (OSError, subprocess.TimeoutExpired) as error:
            output, passed = str(error), False
        checks.append(dict(name=name, passed=passed, detail=output))

    check('Bundled Zsh', [str(ROOT/'target/zsh-dev'), '-fc', 'print -r -- $ZSH_VERSION'])
    check('Editor ABI and parse-only bridge', [str(ROOT/'target/zsh-dev'), '-fc',
          'module_path=("$1" $module_path); zmodload rzsh/editor || exit; rzsh-probe "print ok"',
          'doctor', str(ROOT/'target/modules')], 'complete')
    worker = os.environ.get('RZSH_WORKER', str(ROOT/'target'/info['profile']/'rzsh-worker'))
    check('Module protocol', [str(ROOT/'target/zsh-dev'), '-fc',
          'module_path=("$1" $module_path); zmodload rzsh/editor || exit; rzsh-config protocol',
          'doctor', str(ROOT/'target/modules')], str(info['worker_protocol']), exact=True)
    check('Worker protocol', [worker, '--version'],
          f"rzsh-worker 0.1.0 protocol {info['worker_protocol']}", exact=True)
    check('Configuration', [worker, '--check-config'])
    return dict(build=info, platform=platform.platform(), architecture=platform.machine(),
                term=os.environ.get('TERM', ''), tmux=bool(os.environ.get('TMUX')),
                config_dir=os.environ.get('RZSH_CONFIG_DIR'),
                state_dir=os.environ.get('RZSH_STATE_DIR'), checks=checks,
                 providers={name: shutil.which(name) for name in ('git', 'cargo', 'rustup', 'brew', 'ssh', 'docker')})


def main():
    command = sys.argv[1] if len(sys.argv) > 1 else 'help'
    if command in ('help', '--help'):
        print(help_text(), end='')
        return 0
    if command == 'configure':
        args = sys.argv[2:]
        if args not in ([], ['--print-path']):
            print('Usage: rzsh configure [--print-path]', file=sys.stderr)
            return 2
        page = ROOT / 'examples/configure.html'
        if not page.is_file():
            print(f'rzsh: settings form is missing: {page}', file=sys.stderr)
            return 1
        if args:
            print(page)
            return 0
        try:
            return subprocess.run(['/usr/bin/open', str(page)]).returncode
        except OSError as error:
            print(f'rzsh: could not open the settings form: {error}', file=sys.stderr)
            return 1
    if command == 'init':
        directory = pathlib.Path(os.environ['RZSH_CONFIG_DIR'])
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        destination = directory / 'config.toml'
        try:
            fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            print(f'Existing configuration kept: {destination}')
            return 0
        with os.fdopen(fd, 'wb') as stream:
            stream.write((ROOT/'examples/config.toml').read_bytes())
        print(f'Created {destination}. Run rzsh-config reload in an existing shell.')
        return 0
    if command == 'doctor':
        report = doctor()
        if '--json' in sys.argv[2:]:
            print(json.dumps(report, indent=2))
        else:
            print(f"rzsh {report['build']['profile']} on {report['architecture']}")
            for check in report['checks']:
                print(f"{'OK' if check['passed'] else 'FAIL'} {check['name']}: {check['detail']}")
            for name, location in report['providers'].items():
                print(f"Provider {name}: {location or 'unavailable; static/file completion remains available'}")
            print(f"Config: {report['config_dir']}\nState: {report['state_dir']}")
            print('Terminal rendering and daily-use acceptance require separate validation.')
        return 0 if all(c['passed'] for c in report['checks']) else 1
    print(help_text(), end='')
    return 2


if __name__ == '__main__':
    sys.exit(main())
