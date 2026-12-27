#!/usr/bin/env python3
"""Relocatable local-bundle entry point. Integrity is consistency, not authenticity."""
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import stat
import subprocess
import sys


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
                                     ensure_ascii=True).encode()).hexdigest()


def inventory(root):
    files, directories = [], []
    for path in sorted(root.rglob('*')):
        name = path.relative_to(root).as_posix()
        mode = path.lstat().st_mode
        if stat.S_ISLNK(mode):
            raise ValueError('symlink is not a bundle component: ' + name)
        if stat.S_ISDIR(mode):
            directories.append(name)
        elif stat.S_ISREG(mode):
            if name != 'manifest.json':
                files.append(dict(path=name, mode=stat.S_IMODE(mode), size=path.stat().st_size,
                                  sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
        else:
            raise ValueError('non-regular bundle component: ' + name)
    return dict(files=files, directories=directories)


def verify(root):
    path = root / 'manifest.json'
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 16 * 1024 * 1024:
        raise ValueError('missing/invalid manifest.json')
    manifest = json.loads(path.read_text())
    identity = manifest.pop('bundle_id')
    if manifest.get('schema') != 1 or identity != digest(manifest):
        raise ValueError('manifest schema or identity mismatch')
    actual = inventory(root)
    expected = manifest['inventory']
    expected_files = {entry['path']: entry for entry in expected['files']}
    if len(expected_files) != len(expected['files']):
        raise ValueError('duplicate manifest file path')
    actual_files = {entry['path']: entry for entry in actual['files']}
    for name in sorted(expected_files.keys() | actual_files.keys()):
        if name not in actual_files:
            raise ValueError('missing component: ' + name)
        if name not in expected_files:
            raise ValueError('unexpected component: ' + name)
        if actual_files[name] != expected_files[name]:
            raise ValueError('component hash/size/mode mismatch: ' + name)
    if actual['directories'] != expected['directories']:
        raise ValueError('bundle directory inventory mismatch')
    required = {'bin/rzsh', 'libexec/bundle_runtime.py', 'libexec/zsh', 'libexec/rzsh-worker',
                'lib/zsh/rzsh/editor.so', 'lib/zsh/zsh/zle.so', 'lib/zsh/zsh/datetime.so',
                'profile/.zshenv', 'profile/.zshrc', 'share/config.toml',
                'share/licenses/NOTICE.txt', 'share/licenses/zsh/LICENCE'}
    if not required <= actual_files.keys():
        raise ValueError('manifest omits required runtime components')
    if manifest['build']['worker_protocol'] != 3:
        raise ValueError('unsupported bundle worker protocol')
    runtime = manifest['runtime']
    if sys.version_info < (3, 9):
        raise ValueError('Python 3.9 or newer is required')
    if os.getuid() != os.geteuid() or os.getgid() != os.getegid():
        raise ValueError('elevated bundle execution is unsupported')
    if sys.platform != runtime['platform'] or platform.machine() != runtime['architecture']:
        raise ValueError('bundle requires ' + runtime['platform'] + '/' + runtime['architecture'])
    def version(value):
        parts = [int(part) for part in value.split('.')]
        return tuple((parts + [0, 0, 0])[:3])
    if version(platform.mac_ver()[0]) < version(runtime['minimum_macos']):
        raise ValueError('bundle requires macOS ' + runtime['minimum_macos'] + ' or newer')
    manifest['bundle_id'] = identity
    return manifest


def environment(root):
    env = dict(os.environ)
    worker = str(root / 'libexec/rzsh-worker')
    if env.get('RZSH_WORKER') and Path(env['RZSH_WORKER']).resolve() != Path(worker):
        raise ValueError('RZSH_WORKER override would mix bundle components')
    home = Path(env['HOME'])
    env.update(RZSH_ROOT=str(root), RZSH_EDITOR='rust', RZSH_WORKER=worker,
               PATH=str(root / 'bin') + os.pathsep + env.get('PATH', '/usr/bin:/bin'),
               FPATH=str(root / 'share/zsh/functions'),
               ZDOTDIR=str(root / 'profile'),
               RZSH_CONFIG_DIR=env.get('RZSH_CONFIG_DIR') or str(Path(
                   env.get('XDG_CONFIG_HOME', home / '.config')) / 'rzsh'),
               RZSH_STATE_DIR=env.get('RZSH_STATE_DIR') or str(Path(
                   env.get('XDG_STATE_HOME', home / '.local/state')) / 'rzsh'))
    return env


def doctor(root, manifest, env):
    checks = [dict(name='Bundle manifest', passed=True, detail=manifest['bundle_id'])]
    host, worker = str(root / 'libexec/zsh'), str(root / 'libexec/rzsh-worker')
    commands = [
        ('Bundled Zsh', [host, '-dfc', 'print -r -- $ZSH_VERSION'], None),
        ('Editor ABI and parse-only bridge', [host, '-dfc',
         'zmodload rzsh/editor || exit; rzsh-probe "print ok"'], 'complete'),
        ('Module protocol', [host, '-dfc', 'zmodload rzsh/editor || exit; rzsh-config protocol'], '3'),
        ('Worker protocol', [worker, '--version'], 'rzsh-worker 0.1.0 protocol 3'),
        ('Configuration', [worker, '--check-config'], None),
        ('Stock ZLE', [host, '-dfc', 'zmodload zsh/zle && print STOCK_OK'], 'STOCK_OK'),
    ]
    for name, command, expected in commands:
        try:
            result = subprocess.run(command, env=env, capture_output=True, timeout=5)
            text = (result.stdout + result.stderr).decode(errors='replace').strip()
            passed = result.returncode == 0 and (expected is None or text == expected)
        except (OSError, subprocess.TimeoutExpired) as error:
            passed, text = False, str(error)
        checks.append(dict(name=name, passed=passed, detail=text))
    return dict(bundle_id=manifest['bundle_id'], build=manifest['build'],
                runtime=manifest['runtime'], checks=checks,
                providers={name: shutil.which(name, path=env.get('PATH'))
                           for name in ('git', 'cargo', 'rustup', 'brew', 'ssh', 'docker')},
                config_dir=env['RZSH_CONFIG_DIR'], state_dir=env['RZSH_STATE_DIR'])


HELP = """rzsh local development bundle (not an installed or published release)
  rzsh                          Isolated interactive Rust editor
  rzsh --stock [args]           Bundled Zsh with stock ZLE and -f
  rzsh doctor [--json]          Verify complete bundle and runtime compatibility
  rzsh init                     Explicitly create example config; never overwrite
  rzsh configure [--print-path] Open the offline settings form or print its path
  rzsh completions inspect [--cursor BYTE] [--] LINE  Inspect completion candidates as JSON
  rzsh [Zsh arguments]          Noninteractive/other Zsh modes
Requires arm64 macOS and Python >=3.9 on PATH; see manifest.json for minimum OS.
Providers are optional. Native-terminal/daily-use acceptance remains separate.
"""


def main():
    root = Path(__file__).resolve().parent.parent
    args = sys.argv[1:]
    try:
        manifest = verify(root)
        env = environment(root)
        command = args[0] if args else ''
        if command in ('help', '--help'):
            print(HELP, end='')
            return 0
        if command == 'doctor':
            report = doctor(root, manifest, env)
            if '--json' in args[1:]:
                print(json.dumps(report, indent=2))
            else:
                for check in report['checks']:
                    print(('OK' if check['passed'] else 'FAIL') + ' ' + check['name'] + ': ' + check['detail'])
            return 0 if all(check['passed'] for check in report['checks']) else 1
        if command == 'completions':
            if args[1:2] != ['inspect']:
                print('Usage: rzsh completions inspect [--cursor BYTE] [--] LINE', file=sys.stderr)
                return 2
            os.execve(str(root / 'libexec/zsh'),
                      ['zsh', '-dfc', 'zmodload rzsh/editor || exit; rzsh-complete "$@"', 'rzsh'] + args[2:],
                      env)
        if command == 'configure':
            if args[1:] not in ([], ['--print-path']):
                print('Usage: rzsh configure [--print-path]', file=sys.stderr)
                return 2
            page = root / 'share/configure.html'
            if not page.is_file():
                raise ValueError('this bundle does not include the settings form')
            if args[1:]:
                print(page)
                return 0
            return subprocess.run(['/usr/bin/open', str(page)], env=env).returncode
        if command == 'init':
            destination = Path(env['RZSH_CONFIG_DIR']) / 'config.toml'
            destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            try:
                with destination.open('xb') as stream:
                    os.chmod(destination, 0o600)
                    stream.write((root / 'share/config.toml').read_bytes())
            except FileExistsError:
                print('Existing configuration kept: ' + str(destination))
            else:
                print('Created ' + str(destination))
            return 0
        if command == '--stock':
            env.pop('RZSH_EDITOR', None)
            args = ['-f'] + args[1:]
        # Zsh treats an argv[0] beginning with "r" as restricted-shell mode.
        # Keep the public launcher name rzsh, but never pass that host argv[0].
        os.execve(str(root / 'libexec/zsh'), ['zsh'] + args, env)
    except (OSError, ValueError, KeyError, TypeError) as error:
        message = 'rzsh bundle: ' + str(error)
        if args and args[0] == 'doctor' and '--json' in args:
            print(json.dumps(dict(checks=[dict(name='Bundle integrity/runtime', passed=False, detail=message)])))
        else:
            print(message, file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
