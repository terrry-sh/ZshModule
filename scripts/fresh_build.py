#!/usr/bin/env python3
"""Build and test a working-tree snapshot without reusing build outputs."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parent.parent


def save_report(output, report):
    temporary = output / 'report.json.tmp'
    temporary.write_text(json.dumps(report, indent=2) + '\n')
    temporary.replace(output / 'report.json')


def run_step(output, report, name, command, cwd, env=None, timeout=600):
    """Retain the command and combined output even when spawning fails."""
    log = output / 'logs' / (name + '.log')
    log.parent.mkdir(parents=True, exist_ok=True)
    step = dict(name=name, command=list(map(str, command)), cwd=str(cwd),
                log=str(log.relative_to(output)), status='running')
    report['steps'].append(step)
    save_report(output, report)
    print(f'{name}: {log}', flush=True)
    started = time.monotonic()
    child = None
    try:
        with log.open('wb') as stream:
            stream.write((shlex.join(step['command']) + '\n').encode())
            stream.flush()
            try:
                child = subprocess.Popen(command, cwd=cwd, env=env, stdout=stream,
                                         stderr=subprocess.STDOUT, start_new_session=True)
                step['returncode'] = child.wait(timeout=timeout)
            except BaseException as error:
                if child is not None:
                    try:
                        os.killpg(child.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    child.wait()
                stream.write((str(error) + '\n').encode())
                raise
        if step['returncode']:
            raise RuntimeError(f'{name} failed with exit {step["returncode"]}; see {log}')
        step['status'] = 'passed'
    except BaseException as error:
        step['status'] = 'failed'
        step['error'] = str(error)
        raise
    finally:
        step['seconds'] = round(time.monotonic() - started, 3)
        save_report(output, report)


def git(root, *args):
    return subprocess.check_output(['git', '-C', str(root), *args])


def snapshot(root, destination, output, report):
    """Export tracked/current files and nonignored new files, never target/."""
    indexed = {}
    for record in git(root, 'ls-files', '--stage', '-z').split(b'\0'):
        if not record:
            continue
        metadata, name = record.split(b'\t', 1)
        mode, revision, stage = metadata.split()
        if stage != b'0':
            raise RuntimeError('Resolve index conflicts before a fresh build')
        indexed[os.fsdecode(name)] = (mode, revision.decode())
    submodules = {name: revision for name, (mode, revision) in indexed.items()
                  if mode == b'160000'}
    if set(submodules) != {'vendor/zsh'}:
        raise RuntimeError('Expected an initialized, pinned vendor/zsh submodule')
    names = {os.fsdecode(name) for name in git(
        root, 'ls-files', '--cached', '--others', '--exclude-standard', '-z').split(b'\0') if name}
    destination.mkdir()
    manifest, deleted = [], []
    for name in sorted(names - submodules.keys()):
        relative = Path(name)
        if relative.is_absolute() or '..' in relative.parts or relative.parts[0] in ('.git', 'target'):
            raise RuntimeError(f'Refusing generated or unsafe source path: {name}')
        source, target = root / name, destination / name
        if not source.exists() and not source.is_symlink():
            deleted.append(name)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        mode = stat.S_IMODE(source.lstat().st_mode)
        if source.is_symlink():
            link = os.readlink(source)
            if os.path.isabs(link) or not (source.parent / link).resolve().is_relative_to(root):
                raise RuntimeError(f'Source symlink escapes snapshot: {name}')
            target.symlink_to(link)
            data, kind = os.fsencode(link), 'symlink'
        elif source.is_file():
            data, kind = source.read_bytes(), 'file'
            target.write_bytes(data)
            target.chmod(mode)
        else:
            raise RuntimeError(f'Unsupported source file: {name}')
        manifest.append(dict(path=name, mode=mode, kind=kind,
                             sha256=hashlib.sha256(data).hexdigest()))
    revision = submodules['vendor/zsh']
    report['source'] = dict(
        head=git(root, 'rev-parse', 'HEAD').decode().strip(),
        status=git(root, 'status', '--porcelain=v1', '--untracked-files=all').decode(errors='replace'),
        zsh_revision=revision, deleted=deleted, files=manifest,
        sha256=hashlib.sha256(json.dumps(
            dict(files=manifest, submodules=submodules), sort_keys=True).encode()).hexdigest())
    save_report(output, report)
    # A standalone clone supplies build.py's git archive without sharing mutable
    # objects, copying submodule dirt, or fetching a different upstream revision.
    zsh = destination / 'vendor/zsh'
    run_step(output, report, 'snapshot-clone',
             ['git', 'clone', '--no-hardlinks', '--no-checkout', '--',
              str(root / 'vendor/zsh'), str(zsh)], root)
    run_step(output, report, 'snapshot-checkout',
             ['git', '-c', 'core.hooksPath=/dev/null', '-C', str(zsh),
              'checkout', '--detach', revision], root)
    if git(zsh, 'rev-parse', 'HEAD').decode().strip() != revision:
        raise RuntimeError('Snapshot Zsh revision does not match the gitlink')


def environment(area, source, profile):
    # Keep toolchain/download stores, not build artifacts or personal shell state.
    original_home = Path.home()
    cargo_store = Path(os.environ.get('CARGO_HOME', original_home / '.cargo')).resolve()
    env = dict(PATH=os.pathsep.join(['/opt/homebrew/bin', '/usr/local/bin', os.environ['PATH']]),
               HOME=str(area / 'home'), TMPDIR=str(area / 'tmp'),
               XDG_CONFIG_HOME=str(area / 'config'), XDG_STATE_HOME=str(area / 'state'),
               XDG_CACHE_HOME=str(area / 'cache'), LANG='en_US.UTF-8', LC_ALL='en_US.UTF-8',
               TERM='xterm-256color', TZ='UTC', PYTHONNOUSERSITE='1',
               CARGO_HOME=str(area / 'cargo'),
               RUSTUP_HOME=os.environ.get('RUSTUP_HOME', str(original_home / '.rustup')),
               CARGO_TARGET_DIR=str(source / 'target'), RZSH_BUILD_PROFILE=profile,
               JOBS=os.environ.get('JOBS', '4'), GIT_CONFIG_NOSYSTEM='1',
               GIT_CONFIG_GLOBAL=os.devnull, GIT_CEILING_DIRECTORIES=str(source.parent))
    if 'RUSTUP_TOOLCHAIN' in os.environ:
        env['RUSTUP_TOOLCHAIN'] = os.environ['RUSTUP_TOOLCHAIN']
    for name in ('HOME', 'TMPDIR', 'XDG_CONFIG_HOME', 'XDG_STATE_HOME', 'XDG_CACHE_HOME', 'CARGO_HOME'):
        Path(env[name]).mkdir(parents=True, exist_ok=True)
    for name in ('registry', 'git'):
        cache = cargo_store / name
        if cache.is_dir():
            (Path(env['CARGO_HOME']) / name).symlink_to(cache, target_is_directory=True)
    return env


def prerequisites(env):
    if platform.system() != 'Darwin' or platform.machine() != 'arm64':
        raise RuntimeError('Fresh-build validation currently requires arm64 macOS')
    tools = ['bash', 'cargo', 'rustc', 'clang', 'git', 'autoconf', 'autoheader',
             'make', 'patch', 'tar', 'xcrun']
    missing = [tool for tool in tools if not shutil.which(tool, path=env['PATH'])]
    if missing:
        raise RuntimeError('Missing prerequisites: ' + ', '.join(missing))
    versions = {}
    for command in (['rustc', '-Vv'], ['cargo', '--version'], ['clang', '--version'],
                    ['git', '--version'], ['autoconf', '--version'], ['autoheader', '--version'],
                    ['make', '--version'], ['xcrun', '--show-sdk-path'],
                    ['xcrun', '--show-sdk-version']):
        try:
            versions[shlex.join(command)] = subprocess.check_output(
                command, env=env, stderr=subprocess.STDOUT, timeout=30).decode(errors='replace').strip()
        except subprocess.CalledProcessError as error:
            raise RuntimeError(f'{shlex.join(command)} failed: '
                               + error.output.decode(errors='replace')) from error
    return versions


def retain_evidence(source, output, profile):
    evidence = output / 'evidence' / profile
    evidence.mkdir(parents=True, exist_ok=True)
    info = source / 'target/build-info.json'
    if info.exists():
        shutil.copy2(info, evidence / info.name)
    artifacts = source / 'target/test-artifacts'
    if artifacts.exists():
        shutil.copytree(artifacts, evidence / 'test-artifacts')
    for config in (source / 'target/zsh').glob('*/config.log'):
        shutil.copy2(config, evidence / (config.parent.name + '-config.log'))


def validate(root, output, profiles):
    report = dict(status='running', profiles=profiles, steps=[],
                  platform=platform.platform(), architecture=platform.machine(),
                  python=sys.version, python_executable=sys.executable)
    save_report(output, report)
    print(f'Fresh-build evidence: {output}', flush=True)
    try:
        check_env = environment(output / 'preflight', output / 'snapshot', profiles[0])
        report['tools'] = prerequisites(check_env)
        snapshot(root, output / 'snapshot', output, report)
        for profile in profiles:
            area = output / profile
            source = area / 'source'
            shutil.copytree(output / 'snapshot', source, symlinks=True)
            env = environment(area, source, profile)
            report.setdefault('environments', {})[profile] = env
            try:
                if (source / 'target').exists():
                    raise RuntimeError('Snapshot unexpectedly contains build outputs')
                run_step(output, report, profile + '-venv',
                         [sys.executable, '-m', 'venv', 'target/test-venv'], source, env)
                python = str(source / 'target/test-venv/bin/python')
                run_step(output, report, profile + '-dependencies',
                         [python, '-m', 'pip', '--isolated', 'install', '--disable-pip-version-check',
                          '--no-input', '--no-deps', '-r', 'tests/requirements.txt'], source, env)
                run_step(output, report, profile + '-build',
                         ['bash', 'scripts/build.sh'], source, env, timeout=1800)
                report.setdefault('builds', {})[profile] = json.loads(
                    (source / 'target/build-info.json').read_text())
                if profile == 'release':
                    run_step(output, report, 'release-reference',
                             [python, 'scripts/reference.py'], source, env, timeout=1800)
                    run_step(output, report, 'release-compare',
                             [python, 'scripts/compare.py'], source, env)
                    run_step(output, report, 'release-upstream',
                             ['make', '-C', 'target/zsh-work/Test', 'check'], source, env)
                run_step(output, report, profile + '-integration',
                         ['bash', 'scripts/integration.sh'], source, env)
            finally:
                retain_evidence(source, output, profile)
        report['status'] = 'passed'
        return 0
    except (Exception, KeyboardInterrupt) as error:
        report['status'] = 'failed'
        report['error'] = str(error) or type(error).__name__
        print(report['error'], file=sys.stderr)
        return 1
    finally:
        save_report(output, report)
        print(f'{report["status"]}: {output / "report.json"}', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile', choices=['debug', 'release', 'both'], default='both')
    parser.add_argument('--output-dir', type=Path, help='New directory; refuses to reuse existing data')
    args = parser.parse_args()
    if args.output_dir is not None:
        output = args.output_dir.resolve()
        if output.is_relative_to(ROOT) and not output.is_relative_to(ROOT / 'target'):
            parser.error('--output-dir must be under target/ or outside the source tree')
    if args.output_dir is None:
        base = ROOT / 'target/fresh-build'
        base.mkdir(parents=True, exist_ok=True)
        output = Path(tempfile.mkdtemp(prefix='run-', dir=base))
    else:
        try:
            output.mkdir(parents=True)
        except FileExistsError:
            parser.error('--output-dir already exists; choose a new directory')
    profiles = ['debug', 'release'] if args.profile == 'both' else [args.profile]
    return validate(ROOT, output, profiles)


if __name__ == '__main__':
    sys.exit(main())
