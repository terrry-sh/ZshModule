#!/usr/bin/env python3
"""Build an isolated local M8a archive; never install, publish or reuse target outputs."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile

import bundle_runtime as runtime
import fresh_build as fresh

ROOT = Path(__file__).resolve().parents[1]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_source(source, identity):
    expected = {entry['path'] for entry in identity['files']}
    actual = {path.relative_to(source).as_posix() for path in source.rglob('*')
              if (path.is_file() or path.is_symlink())
              and path.relative_to(source).parts[0] not in ('target', '.git')
              and path.relative_to(source).parts[:2] != ('vendor', 'zsh')}
    if actual != expected:
        raise RuntimeError('Source file inventory changed after snapshot')
    for entry in identity['files']:
        relative = Path(entry['path'])
        if relative.is_absolute() or '..' in relative.parts:
            raise RuntimeError('Unsafe source identity path')
        path = source / entry['path']
        data = os.fsencode(os.readlink(path)) if entry['kind'] == 'symlink' else path.read_bytes()
        if hashlib.sha256(data).hexdigest() != entry['sha256'] or stat.S_IMODE(
                path.lstat().st_mode) != entry['mode']:
            raise RuntimeError('Source changed after snapshot: ' + entry['path'])
    revision = fresh.git(source / 'vendor/zsh', 'rev-parse', 'HEAD').decode().strip()
    if revision != identity['zsh_revision']:
        raise RuntimeError('Zsh source revision changed after snapshot')
    archive = fresh.git(source / 'vendor/zsh', 'archive', 'HEAD')
    return dict(identity, zsh_archive_sha256=hashlib.sha256(archive).hexdigest())


def copy_file(source, target, mode=None):
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)
    target.chmod(mode if mode is not None else stat.S_IMODE(source.stat().st_mode))


def registry_checksums(lockfile):
    """Read scalar identities from Cargo's generated lock format, not general TOML.
    No evaluation or third-party Python parser; reject escaped/duplicate scalars.
    Cargo --locked remains the authoritative dependency resolver.
    """
    packages = {}
    for block in lockfile.read_text().split('[[package]]')[1:]:
        fields = {}
        for line in block.splitlines():
            match = re.fullmatch(r'(name|version|source|checksum) = "([^"\\]*)"', line)
            if not match and re.match(r'^(name|version|source|checksum)\s*=', line):
                raise RuntimeError('Unsupported escaped/noncanonical Cargo.lock identity scalar')
            if match:
                if match[1] in fields:
                    raise RuntimeError('Duplicate Cargo.lock identity scalar')
                fields[match[1]] = match[2]
        if 'source' in fields:
            if not all(name in fields for name in ('name', 'version', 'checksum')) or not re.fullmatch(
                    '[0-9a-f]{64}', fields['checksum']):
                raise RuntimeError('Unsupported Cargo.lock registry identity')
            key = (fields['name'], fields['version'], fields['source'])
            if key in packages:
                raise RuntimeError('Duplicate Cargo.lock package identity')
            packages[key] = fields['checksum']
    return packages


def notices(source, bundle, env):
    directory = bundle / 'share/licenses'
    directory.mkdir(parents=True)
    (directory / 'NOTICE.txt').write_text(
        'Local development/validation bundle only; not a published release.\n'
        'No first-party distribution license is declared by this repository.\n'
        'This archive does not grant redistribution rights; resolve licensing before publication.\n'
        'Zsh core/module notices and Rust toolchain/dependency licenses follow.\n'
        'Upstream Zsh shell functions (including GPL functions) are not shipped.\n'
        'Rust dependency notices include build-time crates for completeness.\n')
    zsh = source / 'vendor/zsh'
    copy_file(zsh / 'LICENCE', directory / 'zsh/LICENCE', 0o644)
    headers = []
    for path in sorted((zsh / 'Src').rglob('*')):
        if path.suffix not in ('.c', '.h') or not path.is_file():
            continue
        text = path.read_bytes()
        start, end = text.find(b'/*'), text.find(b'*/')
        if start >= 0 and end > start:
            header = text[start:end + 2]
            if any(word in header.lower() for word in (b'copyright', b'permission', b'licence', b'license')):
                headers.append(os.fsencode(path.relative_to(zsh)) + b'\n' + header)
    (directory / 'zsh/source-notices.txt').write_bytes(b'\n\n'.join(headers) + b'\n')
    metadata = json.loads(subprocess.check_output(
        ['cargo', 'metadata', '--locked', '--offline', '--format-version', '1'], cwd=source, env=env))
    checksums = registry_checksums(source / 'Cargo.lock')
    packages = []
    for package in sorted(metadata['packages'], key=lambda p: (p['name'], p['version'])):
        if package['source'] is None:
            continue
        crate = Path(package['manifest_path']).parent
        checksum = checksums[(package['name'], package['version'], package['source'])]
        files = [path for path in sorted(crate.iterdir()) if path.is_file() and any(
            word in path.name.upper() for word in ('LICENSE', 'LICENCE', 'COPYRIGHT', 'NOTICE'))]
        if not files or not package['license']:
            raise RuntimeError('Missing dependency license notice: ' + package['name'])
        name = package['name'] + '-' + package['version']
        for path in files:
            copy_file(path, directory / 'rust-crates' / name / path.name, 0o644)
        packages.append(dict(name=package['name'], version=package['version'],
                             source=package['source'], checksum=checksum,
                             license=package['license'],
                             notices=[path.name for path in files]))
    sysroot = Path(subprocess.check_output(['rustc', '--print', 'sysroot'], env=env, text=True).strip())
    rust_docs = sysroot / 'share/doc/rust'
    copy_file(rust_docs / 'COPYRIGHT-library.html', directory / 'rust-toolchain/COPYRIGHT-library.html', 0o644)
    shutil.copytree(rust_docs / 'licenses', directory / 'rust-toolchain/licenses')
    (directory / 'rust-crates.json').write_text(json.dumps(packages, indent=2) + '\n')
    return packages


def macho_requirements(bundle):
    components, dependencies, minimums = [], set(), []
    paths = [bundle / 'libexec/zsh', bundle / 'libexec/rzsh-worker',
             *sorted((bundle / 'lib/zsh').rglob('*.so'))]
    for path in paths:
        arch = subprocess.check_output(['lipo', '-archs', str(path)], text=True).strip()
        if arch != 'arm64':
            raise RuntimeError('Unsupported Mach-O architecture: ' + str(path))
        linked = subprocess.check_output(['otool', '-L', str(path)], text=True)
        libraries = [line.strip().split(' (', 1)[0] for line in linked.splitlines()[1:]]
        if any(not library.startswith(('/usr/lib/', '/System/Library/')) for library in libraries):
            raise RuntimeError('Non-system runtime dependency: ' + str(path))
        load = subprocess.check_output(['otool', '-l', str(path)], text=True)
        versions = re.findall(r'\bminos\s+([0-9.]+)', load)
        if len(versions) != 1:
            raise RuntimeError('Missing/ambiguous minimum macOS load command: ' + str(path))
        minimums.extend(versions)
        dependencies.update(libraries)
        components.append(dict(path=path.relative_to(bundle).as_posix(), architecture=arch,
                               minimum_macos=versions[0], system_libraries=libraries))
    minimum = max(minimums, key=lambda s: tuple(int(p) for p in s.split('.')))
    return dict(platform='darwin', architecture='arm64', minimum_macos=minimum,
                python='>=3.9 on PATH (standard library only; installed separately)',
                launcher='/bin/bash', system_libraries=sorted(dependencies),
                optional_providers=['git', 'cargo', 'rustup', 'brew', 'ssh', 'docker'],
                shell_functions='not bundled; FPATH is confined to the empty bundled directory',
                macho_components=components)


def assemble(source, bundle, provenance, env):
    """Assembly primitive; the public CLI always supplies a fresh isolated build."""
    bundle.mkdir()
    info = json.loads((source / 'target/build-info.json').read_text())
    if info['profile'] != 'release' or info['worker_protocol'] != 3:
        raise RuntimeError('A matching protocol-3 release build is required')
    host = (source / 'target/zsh-dev').resolve()
    modules = host.parent.parent / '.prefix/lib/zsh/5.9'
    if not modules.is_dir():
        raise RuntimeError('Missing built/installed Zsh runtime modules')
    copy_file(host, bundle / 'libexec/zsh', 0o755)
    copy_file(source / 'target/release/rzsh-worker', bundle / 'libexec/rzsh-worker', 0o755)
    shutil.copytree(modules, bundle / 'lib/zsh')
    # Pin the editor to the freshly smoke-checked development module, not an
    # unrelated module found through a host's compiled absolute module path.
    copy_file(source / 'target/modules/rzsh/editor.so', bundle / 'lib/zsh/rzsh/editor.so', 0o755)
    for name in ('.zshenv', '.zshrc'):
        copy_file(source / 'profile' / name, bundle / 'profile' / name, 0o644)
    copy_file(source / 'scripts/bundle-launcher', bundle / 'bin/rzsh', 0o755)
    copy_file(source / 'scripts/bundle_runtime.py', bundle / 'libexec/bundle_runtime.py', 0o644)
    copy_file(source / 'examples/config.toml', bundle / 'share/config.toml', 0o644)
    copy_file(source / 'examples/configure.html', bundle / 'share/configure.html', 0o644)
    (bundle / 'share/zsh/functions').mkdir(parents=True)
    dependencies = notices(source, bundle, env)
    manifest = dict(schema=1, distribution='local-validation-only; not authorized for publication',
                    source=provenance['source'], build=dict(info, **provenance['build']),
                    dependencies=dependencies, runtime=macho_requirements(bundle),
                    inventory=runtime.inventory(bundle))
    manifest['bundle_id'] = runtime.digest(manifest)
    (bundle / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    (bundle / 'manifest.json').chmod(0o644)
    runtime.verify(bundle)
    return manifest


def archive_bundle(bundle, destination):
    with destination.open('xb') as stream, tarfile.open(fileobj=stream, mode='w:gz') as archive:
        archive.add(bundle, arcname='rzsh', recursive=True)
    return sha(destination)


def extract_archive(archive, destination):
    """Extract only our regular-file/directory format into a new owned directory."""
    with tarfile.open(archive, 'r:gz') as stream:
        members = stream.getmembers()
        names, total = set(), 0
        for member in members:
            path = Path(member.name)
            if path.is_absolute() or '..' in path.parts or not path.parts or path.parts[0] != 'rzsh':
                raise ValueError('unsafe archive path: ' + member.name)
            if member.name in names or not (member.isdir() or member.isfile()):
                raise ValueError('unsupported/duplicate archive component: ' + member.name)
            names.add(member.name)
            total += member.size
        if len(members) > 20000 or total > 512 * 1024 * 1024:
            raise ValueError('bundle archive exceeds extraction limits')
        destination.mkdir()
        for member in members:
            path = destination / member.name
            if member.isdir():
                path.mkdir(parents=True, exist_ok=True)
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                with stream.extractfile(member) as src, path.open('xb') as dst:
                    shutil.copyfileobj(src, dst)
                path.chmod(stat.S_IMODE(member.mode) & 0o777)
    return destination / 'rzsh'


def package(root, output):
    report = dict(status='running', steps=[], python=sys.version,
                  platform=platform.platform(), architecture=platform.machine())
    fresh.save_report(output, report)
    print('Local bundle evidence: ' + str(output), flush=True)
    try:
        # Existing make fragments interpolate build paths, unlike runtime paths.
        # Reject shell metacharacters as well as whitespace before spawning any
        # tool; do not silently reinterpret a requested literal output path.
        if not re.fullmatch(r'[A-Za-z0-9_./-]+', str(output)):
            raise RuntimeError('Native build evidence path must use only ASCII letters/digits and /._-; extracted bundle paths may contain spaces/Unicode')
        source = output / 'source'
        env = fresh.environment(output / 'build-home', source, 'release')
        tools = fresh.prerequisites(env)
        for tool in ('lipo', 'otool'):
            if not shutil.which(tool, path=env['PATH']):
                raise RuntimeError('Missing prerequisite: ' + tool)
        fresh.snapshot(root, source, output, report)
        fresh.run_step(output, report, 'isolated-release-build', ['bash', 'scripts/build.sh'],
                       source, env, timeout=1800)
        source_identity = verify_source(source, report['source'])
        provenance = dict(source=source_identity,
                          build=dict(origin='isolated-source-build', tools=tools,
                                     python=sys.version, python_executable=sys.executable,
                                     platform=platform.platform(), architecture=platform.machine(),
                                     environment=env, command=['bash', 'scripts/build.sh'],
                                     cargo_lock_sha256=sha(source / 'Cargo.lock')))
        bundle = output / 'bundle'
        manifest = assemble(source, bundle, provenance, env)
        report['bundle_id'] = manifest['bundle_id']
        archive = output / ('rzsh-' + manifest['bundle_id'][:16] + '-darwin-arm64.tar.gz')
        report['archive'] = dict(path=archive.name, sha256=archive_bundle(bundle, archive))
        (output / (archive.name + '.sha256')).write_text(report['archive']['sha256'] + '  ' + archive.name + '\n')
        # The relocation suite runs while the entire freshly built source tree
        # (including its target outputs and compiled-in paths) is unavailable.
        hidden = output / 'unavailable-source'
        source.rename(hidden)
        try:
            fresh.run_step(output, report, 'relocation',
                           [sys.executable, str(root / 'tests/bundle_test.py'),
                            '--archive', str(archive)], output, timeout=300)
        finally:
            hidden.rename(source)
        report['status'] = 'passed'
        return 0
    except (Exception, KeyboardInterrupt) as error:
        report['status'], report['error'] = 'failed', str(error)
        print(str(error), file=sys.stderr)
        return 1
    finally:
        fresh.save_report(output, report)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', type=Path, help='New local evidence directory; never overwritten')
    args = parser.parse_args()
    if args.output_dir is None:
        base = ROOT / 'target/packages'
        base.mkdir(parents=True, exist_ok=True)
        output = Path(tempfile.mkdtemp(prefix='run-', dir=base))
    else:
        output = args.output_dir.resolve()
        if output.is_relative_to(ROOT) and not output.is_relative_to(ROOT / 'target'):
            parser.error('output must be under target/ or outside the source tree')
        try:
            output.mkdir(parents=True)
        except FileExistsError:
            parser.error('output already exists; choose a new directory')
    return package(ROOT, output)


if __name__ == '__main__':
    sys.exit(main())
