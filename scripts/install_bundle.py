#!/usr/bin/env python3
"""Explicit owned M8b staging/rollback. --home is required; no shell/account edits."""
import argparse
import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tarfile
import uuid

import bundle_runtime as runtime
import package_bundle as packaging
from installed_launcher import regular, lock, identity, validate_record, validate_state

ROOT = Path(__file__).resolve().parents[1]
IDENTITY = re.compile('[0-9a-f]{64}')
TRANSACTION = re.compile('[0-9a-f]{32}')
ROOT_NAMES = {'owner.json', 'selection.json', 'selector.py', '.lock', 'versions', 'leases', 'staging'}
MAX_VERSIONS = 32


def encoded(value):
    return (json.dumps(value, sort_keys=True, indent=2) + '\n').encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def write_new(path, data, mode=0o600):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    with os.fdopen(fd, 'wb') as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    path.chmod(mode)


def directory(path, private=False):
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
        raise ValueError('not an owned non-symlink directory: ' + str(path))
    if private and stat.S_IMODE(info.st_mode) != 0o700:
        raise ValueError('owned control directory must have mode 0700: ' + str(path))


def child_directories(home, names, create=False):
    path = home
    for name in names:
        path /= name
        if create and not path.exists() and not path.is_symlink():
            path.mkdir(mode=0o700)
        directory(path)
    return path


def public_bytes(token):
    return ('''#!/bin/bash
# rzsh-owned-installation: ''' + token + '''
set -euo pipefail
root=$(cd -- "$(dirname -- "$0")/../share/rzsh" && pwd)
if ! command -v python3 >/dev/null 2>&1; then
    echo 'rzsh installed launcher: Python 3.9+ is required on PATH.' >&2
    exit 1
fi
exec python3 -I -B "$root/selector.py" "$@"
''').encode()


def manifest(path, record, partial=False):
    raw = regular(path / 'manifest.json', 16 * 1024 * 1024)
    if sha(raw) != record['manifest_sha256']:
        raise ValueError('recorded version manifest changed: ' + path.name)
    value = json.loads(raw)
    identity = value.pop('bundle_id')
    if identity != runtime.digest(value) or identity != record['bundle_id']:
        raise ValueError('recorded version identity mismatch')
    value['bundle_id'] = identity
    if not partial:
        runtime.verify(path)
    return value


def remove_payload(path, record, partial=False, dry_run=False):
    """Delete only exact manifest-owned files; keep the manifest until last."""
    directory(path)
    if partial and not (path / 'manifest.json').exists():
        if list(path.iterdir()):
            raise ValueError('unverifiable partially removed version: ' + str(path))
        if not dry_run:
            path.rmdir()
        return
    value = manifest(path, record, partial)
    expected = {entry['path']: entry for entry in value['inventory']['files']}
    expected['manifest.json'] = dict(sha256=record['manifest_sha256'],
                                     size=(path / 'manifest.json').stat().st_size,
                                     mode=0o644)
    actual = runtime.inventory(path)
    for entry in actual['files']:
        if entry['path'] not in expected or entry != dict(expected[entry['path']], path=entry['path']):
            raise ValueError('foreign/modified version file: ' + entry['path'])
    if not set(actual['directories']) <= set(value['inventory']['directories']):
        raise ValueError('foreign version directory')
    if dry_run:
        return
    for entry in actual['files']:
        (path / entry['path']).unlink()
    for name in sorted(actual['directories'], key=lambda item: (item.count('/'), item), reverse=True):
        (path / name).rmdir()
    (path / 'manifest.json').unlink()
    path.rmdir()


def archive_info(archive):
    if archive.stat().st_size > 256 * 1024 * 1024:
        raise ValueError('compressed archive exceeds 256 MiB')
    entries = {}
    with tarfile.open(archive, 'r:gz') as stream:
        members = stream.getmembers()
        if len(members) > 20000 or sum(item.size for item in members) > 512 * 1024 * 1024:
            raise ValueError('archive exceeds extraction limits')
        for item in members:
            name = Path(item.name)
            if (name.is_absolute() or '..' in name.parts or not name.parts or name.parts[0] != 'rzsh'
                    or name.as_posix() != item.name or item.name in entries
                    or not (item.isdir() or item.isfile())):
                raise ValueError('unsafe/duplicate archive component: ' + item.name)
            entries[item.name] = item
        item = entries.get('rzsh/manifest.json')
        if item is None or not item.isfile() or item.size > 16 * 1024 * 1024:
            raise ValueError('missing/oversize archive manifest')
        raw = stream.extractfile(item).read()
    value = json.loads(raw)
    identity = value.pop('bundle_id')
    if not isinstance(identity, str) or not IDENTITY.fullmatch(identity) or runtime.digest(value) != identity:
        raise ValueError('invalid archive identity')
    return dict(bundle_id=identity, manifest_sha256=sha(raw),
                archive_sha256=packaging.sha(archive)), entries


def validate_staged(bundle, validation):
    value = runtime.verify(bundle)
    validation.mkdir(mode=0o700)
    (validation / 'home').mkdir(mode=0o700)
    env = dict(HOME=str(validation / 'home'), PATH=os.environ.get('PATH', '/usr/bin:/bin'),
               RZSH_CONFIG_DIR=str(validation / 'config'), RZSH_STATE_DIR=str(validation / 'state'),
               TERM='xterm-256color', LANG='en_US.UTF-8', LC_ALL='en_US.UTF-8')
    result = subprocess.run([str(bundle / 'bin/rzsh'), 'doctor', '--json'], env=env,
                            capture_output=True, timeout=45)
    if result.returncode or not all(check['passed'] for check in json.loads(result.stdout)['checks']):
        raise ValueError('staged bundle doctor failed: ' + (result.stdout + result.stderr).decode(errors='replace')[:2048])
    return value


class Installation:
    def __init__(self, home, create=False):
        self.home = Path(home).resolve()
        if self.home == Path('/'):
            raise ValueError('a specific existing user home is required')
        directory(self.home)
        if os.getuid() != os.geteuid() or os.getgid() != os.getegid():
            raise ValueError('elevated installation is unsupported')
        local = child_directories(self.home, ['.local'], create)
        share = child_directories(local, ['share'], create)
        self.bin = child_directories(local, ['bin'], create)
        self.root = share / 'rzsh'
        self.public = self.bin / 'rzsh'
        if not self.root.exists() and not self.root.is_symlink():
            if not create:
                raise ValueError('no owned rzsh installation')
            if self.public.exists() or self.public.is_symlink():
                raise ValueError('refusing unrelated launcher: ' + str(self.public))
            self.root.mkdir(mode=0o700)
            token = uuid.uuid4().hex
            selector = (ROOT / 'scripts/installed_launcher.py').read_bytes()
            owner = dict(schema=1, installation_id=token, selector_sha256=sha(selector),
                         launcher_sha256=sha(public_bytes(token)))
            write_new(self.root / 'owner.json', encoded(owner))
            write_new(self.root / 'selector.py', selector, 0o644)
            write_new(self.root / '.lock', b'')
            for name in ('versions', 'leases', 'staging'):
                (self.root / name).mkdir(mode=0o700)
            state = dict(schema=1, installation_id=token, current=None, previous=None, versions={})
            write_new(self.root / 'selection.json', encoded(state))
        directory(self.root, private=True)
        if self.root.stat().st_dev != self.bin.stat().st_dev:
            raise ValueError('owned prefix and public launcher must be on the same filesystem')
        self.owner = json.loads(regular(self.root / 'owner.json', mode=0o600))
        if (set(self.owner) != {'schema', 'installation_id', 'selector_sha256', 'launcher_sha256'}
                or self.owner['schema'] != 1
                or not isinstance(self.owner['installation_id'], str)
                or not TRANSACTION.fullmatch(self.owner['installation_id'])
                or not identity(self.owner['selector_sha256'])
                or self.owner['launcher_sha256'] != sha(public_bytes(self.owner['installation_id']))):
            raise ValueError('unrecognized installation ownership marker')

    @contextlib.contextmanager
    def locked(self):
        regular(self.root / '.lock', 0, 0o600)
        fd = os.open(self.root / '.lock', os.O_RDWR | os.O_NOFOLLOW)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise ValueError('invalid installation lock')
            lock(fd, fcntl.LOCK_EX)
            self.load()
            yield
        finally:
            os.close(fd)

    def load(self):
        if json.loads(regular(self.root / 'owner.json', mode=0o600)) != self.owner:
            raise ValueError('ownership marker changed')
        if {path.name for path in self.root.iterdir()} != ROOT_NAMES:
            raise ValueError('foreign/missing installation-root entries')
        if sha(regular(self.root / 'selector.py', mode=0o644)) != self.owner['selector_sha256']:
            raise ValueError('owned selector changed')
        for name in ('versions', 'leases', 'staging'):
            directory(self.root / name, private=True)
        if self.public.exists() or self.public.is_symlink():
            if sha(regular(self.public, mode=0o755)) != self.owner['launcher_sha256']:
                raise ValueError('refusing changed/unrelated launcher')
        self.state_raw = regular(self.root / 'selection.json', mode=0o600)
        self.state = json.loads(self.state_raw)
        validate_state(self.state, self.owner['installation_id'])
        for path in (self.root / 'versions').iterdir():
            directory(path)
            if not IDENTITY.fullmatch(path.name):
                raise ValueError('foreign version directory')
        for path in (self.root / 'leases').iterdir():
            if not IDENTITY.fullmatch(path.name):
                raise ValueError('foreign lease file')
            regular(path, 0, 0o600)

    def pending(self):
        return sorted((self.root / 'staging').iterdir())

    def require_clean(self):
        if self.pending():
            raise ValueError('pending transaction; run recover explicitly')
        if {p.name for p in (self.root / 'versions').iterdir()} != set(self.state['versions']):
            raise ValueError('unregistered/foreign version directory')
        if {p.name for p in (self.root / 'leases').iterdir()} != set(self.state['versions']):
            raise ValueError('unregistered/foreign lease file')

    def transaction(self, operation, candidate, **fields):
        path = self.root / 'staging' / uuid.uuid4().hex
        path.mkdir(mode=0o700)
        journal = dict(schema=1, installation_id=self.owner['installation_id'], operation=operation,
                       base_sha256=sha(self.state_raw), base_state=self.state,
                       next_state=candidate, **fields)
        write_new(path / 'journal.json', encoded(journal))
        return path, journal

    def commit(self, path, state):
        if regular(self.root / 'selection.json') != self.state_raw:
            raise ValueError('selection changed outside the manager')
        write_new(path / 'next-selection.json', encoded(state))
        os.replace(path / 'next-selection.json', self.root / 'selection.json')
        self.state, self.state_raw = state, encoded(state)

    def ensure_public(self, path):
        data = public_bytes(self.owner['installation_id'])
        if self.public.exists() or self.public.is_symlink():
            if sha(regular(self.public, mode=0o755)) != sha(data):
                raise ValueError('refusing changed/unrelated launcher')
            return
        temporary = path / 'public-launcher'
        if not temporary.exists():
            write_new(temporary, data, 0o755)
        os.link(temporary, self.public)  # Atomic, same-filesystem, never replaces.

    @contextlib.contextmanager
    def exclusive_lease(self, identity):
        fd = os.open(self.root / 'leases' / identity, os.O_RDWR | os.O_NOFOLLOW)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ValueError('version is in use; keep matching components until sessions/jobs exit')
            yield
        finally:
            os.close(fd)

    def activate(self, identity):
        self.require_clean()
        if identity not in self.state['versions']:
            raise ValueError('version is not installed')
        manifest(self.root / 'versions' / identity, self.state['versions'][identity])
        if identity == self.state['current']:
            return
        candidate = dict(self.state, current=identity, previous=self.state['current'])
        path, journal = self.transaction('select', candidate)
        self.commit(path, candidate)
        self.ensure_public(path)
        self.clean_transaction(path, journal)

    def uninstall(self):
        self.require_clean()
        for identity, record in self.state['versions'].items():
            manifest(self.root / 'versions' / identity, record)
        with contextlib.ExitStack() as leases:
            for identity in sorted(self.state['versions']):
                leases.enter_context(self.exclusive_lease(identity))
            candidate = dict(self.state, current=None, previous=None, versions={})
            path, journal = self.transaction('uninstall', candidate, records=self.state['versions'])
            self.commit(path, candidate)
            self.finish_uninstall(path, journal)

    def finish_uninstall(self, path, journal):
        self.clean_transaction(path, journal, dry_run=True)
        for key, record in journal['records'].items():
            target = self.root / 'versions' / key
            if target.exists() or target.is_symlink():
                remove_payload(target, record, partial=True, dry_run=True)
        if self.public.exists() or self.public.is_symlink():
            if sha(regular(self.public, mode=0o755)) != self.owner['launcher_sha256']:
                raise ValueError('refusing changed/unrelated launcher')
            self.public.unlink()
        for identity, record in journal['records'].items():
            target = self.root / 'versions' / identity
            if target.exists():
                remove_payload(target, record, partial=True)
            lease = self.root / 'leases' / identity
            if lease.exists():
                regular(lease, 0)
                lease.unlink()
        self.clean_transaction(path, journal)
        for name in ('versions', 'leases', 'staging'):
            (self.root / name).rmdir()
        for name in ('selection.json', 'selector.py', '.lock', 'owner.json'):
            (self.root / name).unlink()
        self.root.rmdir()

    def install(self, archive):
        self.require_clean()
        archive = Path(archive).resolve()
        record, entries = archive_info(archive)
        identity = record['bundle_id']
        if identity not in self.state['versions'] and len(self.state['versions']) >= MAX_VERSIONS:
            raise ValueError('at most 32 retained versions; remove an unselected unused version explicitly')
        old = self.state['versions'].get(identity)
        if old and old['manifest_sha256'] != record['manifest_sha256']:
            raise ValueError('same bundle ID has different manifest bytes; refusing replacement')
        versions = dict(self.state['versions'], **{identity: old or record})
        candidate = dict(self.state, versions=versions, current=identity,
                         previous=self.state['current'] if identity != self.state['current'] else self.state['previous'])
        path, journal = self.transaction('install', candidate, version=identity, new_version=old is None,
                                         archive_sha256=record['archive_sha256'], archive_size=archive.stat().st_size,
                                         source_archive=str(archive),
                                         archive_directories=[name for name, entry in entries.items() if entry.isdir()])
        try:
            with archive.open('rb') as source, (path / 'archive.tar.gz').open('xb') as target:
                while True:
                    data = source.read(1024 * 1024)
                    if not data:
                        break
                    target.write(data)
            if packaging.sha(path / 'archive.tar.gz') != journal['archive_sha256']:
                raise ValueError('archive changed while staging')
            bundle = packaging.extract_archive(path / 'archive.tar.gz', path / 'unpack')
            validate_staged(bundle, path / 'validation')
            if old:
                manifest(self.root / 'versions' / identity, old)
            else:
                target = self.root / 'versions' / identity
                if target.exists() or target.is_symlink():
                    raise ValueError('refusing existing version path')
                bundle.rename(target)
                write_new(self.root / 'leases' / identity, b'')
            self.commit(path, candidate)
            self.ensure_public(path)
            self.clean_transaction(path, journal)
        except Exception:
            # Leave journalled state for explicit recovery; never guess away
            # foreign/modified contents, and never activate incomplete payloads.
            raise
        return identity

    def remove(self, identity):
        self.require_clean()
        if identity not in self.state['versions']:
            raise ValueError('version is not installed')
        if identity == self.state['current']:
            raise ValueError('selected version cannot be removed; select another or uninstall')
        record = self.state['versions'][identity]
        manifest(self.root / 'versions' / identity, record)
        with self.exclusive_lease(identity):
            versions = dict(self.state['versions'])
            del versions[identity]
            candidate = dict(self.state, versions=versions,
                             previous=None if self.state['previous'] == identity else self.state['previous'])
            path, journal = self.transaction('remove', candidate, version=identity, record=record)
            self.commit(path, candidate)
            remove_payload(self.root / 'versions' / identity, record)
            (self.root / 'leases' / identity).unlink()
            self.clean_transaction(path, journal)

    def clean_transaction(self, path, journal, dry_run=False):
        """Validate the entire remaining private staging tree before deleting."""
        directory(path)
        if not TRANSACTION.fullmatch(path.name) or journal['installation_id'] != self.owner['installation_id']:
            raise ValueError('foreign transaction')
        allowed = {'journal.json', 'archive.tar.gz', 'unpack', 'validation',
                   'next-selection.json', 'public-launcher'}
        if not {p.name for p in path.iterdir()} <= allowed:
            raise ValueError('foreign transaction entries; preserved')
        files, dirs = [], []
        for item in path.rglob('*'):
            if item.is_symlink() or not (item.is_file() or item.is_dir()):
                raise ValueError('non-regular transaction entry; preserved')
        archive = path / 'archive.tar.gz'
        if archive.exists():
            original = archive
            if packaging.sha(archive) != journal['archive_sha256']:
                original = Path(journal['source_archive'])
                if packaging.sha(original) != journal['archive_sha256'] or not prefix_file(archive, original):
                    raise ValueError('unverifiable partial archive; preserved')
            if (path / 'unpack').exists():
                _, entries = archive_info(original)
                with tarfile.open(original, 'r:gz') as stream:
                    for item in (path / 'unpack').rglob('*'):
                        name = item.relative_to(path / 'unpack').as_posix()
                        expected = entries.get(name)
                        if expected is None or expected.isdir() != item.is_dir():
                            raise ValueError('foreign extraction entry; preserved')
                        if item.is_file():
                            with stream.extractfile(expected) as source, item.open('rb') as actual:
                                if not prefix_stream(actual, source):
                                    raise ValueError('modified extraction file; preserved')
                        (dirs if item.is_dir() else files).append(item)
                dirs.append(path / 'unpack')
            files.append(archive)
        elif (path / 'unpack').exists():
            # A process can stop after deleting the archive but before removing
            # already-empty extraction directories. Their names were journalled
            # before extraction; unknown names or any remaining files survive.
            for item in (path / 'unpack').rglob('*'):
                name = item.relative_to(path / 'unpack').as_posix()
                if not item.is_dir() or name not in journal.get('archive_directories', []):
                    raise ValueError('unverifiable extraction without archive; preserved')
                dirs.append(item)
            dirs.append(path / 'unpack')
        validation = path / 'validation'
        if validation.exists():
            directory(validation)
            home = validation / 'home'
            if {p.name for p in validation.iterdir()} - {'home'} or (home.exists() and any(home.iterdir())):
                raise ValueError('foreign validation data; preserved')
            if home.exists():
                dirs.append(home)
            dirs.append(validation)
        for name, expected in [('next-selection.json', encoded(journal['next_state'])),
                               ('public-launcher', public_bytes(self.owner['installation_id']))]:
            item = path / name
            if item.exists():
                if not expected.startswith(regular(item)):
                    raise ValueError('modified transaction metadata; preserved')
                files.append(item)
        if dry_run:
            return
        for item in files:
            item.unlink()
        for item in sorted(dirs, key=lambda p: len(p.parts), reverse=True):
            item.rmdir()
        (path / 'journal.json').unlink()
        path.rmdir()

    def validate_journal(self, path, journal):
        """No journal may authorize deletion until its whole transition is checked."""
        common = {'schema', 'installation_id', 'operation', 'base_sha256', 'base_state', 'next_state'}
        extras = {
            'install': {'version', 'new_version', 'archive_sha256', 'archive_size',
                        'source_archive', 'archive_directories'},
            'remove': {'version', 'record'}, 'select': set(), 'uninstall': {'records'},
        }
        if (not isinstance(journal, dict) or not isinstance(journal.get('operation'), str)
                or journal['operation'] not in extras
                or set(journal) != common | extras[journal['operation']]
                or not TRANSACTION.fullmatch(path.name)
                or type(journal['schema']) is not int or journal['schema'] != 1
                or journal['installation_id'] != self.owner['installation_id']):
            raise ValueError('unrecognized transaction; preserved')
        before, after = journal['base_state'], journal['next_state']
        validate_state(before, self.owner['installation_id'])
        validate_state(after, self.owner['installation_id'])
        if journal['base_sha256'] != sha(encoded(before)):
            raise ValueError('transaction base fingerprint mismatch; preserved')
        operation = journal['operation']
        key = journal.get('version')
        if operation in ('install', 'remove') and not identity(key):
            raise ValueError('unsafe transaction version; preserved')
        expected = dict(before)
        if operation == 'install':
            if (type(journal['new_version']) is not bool
                    or journal['new_version'] != (key not in before['versions'])
                    or not identity(journal['archive_sha256'])
                    or type(journal['archive_size']) is not int
                    or not 0 < journal['archive_size'] <= 256 * 1024 * 1024
                    or not isinstance(journal['source_archive'], str)
                    or not Path(journal['source_archive']).is_absolute()
                    or not isinstance(journal['archive_directories'], list)):
                raise ValueError('invalid staging journal; preserved')
            for name in journal['archive_directories']:
                if (not isinstance(name, str) or Path(name).is_absolute()
                        or '..' in Path(name).parts or Path(name).parts[:1] != ('rzsh',)
                        or Path(name).as_posix() != name):
                    raise ValueError('unsafe extraction directory journal; preserved')
            record = after['versions'].get(key)
            validate_record(key, record)
            if key in before['versions'] and record != before['versions'][key]:
                raise ValueError('staging changed a registered fingerprint; preserved')
            if key not in before['versions'] and record['archive_sha256'] != journal['archive_sha256']:
                raise ValueError('staging archive fingerprint mismatch; preserved')
            expected.update(versions=dict(before['versions'], **{key: record}), current=key,
                            previous=before['current'] if key != before['current'] else before['previous'])
        elif operation == 'remove':
            if key == before['current'] or before['versions'].get(key) != journal['record']:
                raise ValueError('invalid removal transition; preserved')
            versions = dict(before['versions'])
            del versions[key]
            expected.update(versions=versions, previous=None if before['previous'] == key else before['previous'])
        elif operation == 'select':
            if after['current'] not in before['versions']:
                raise ValueError('unregistered selection transition; preserved')
            expected.update(current=after['current'], previous=before['current'])
        else:
            if journal['records'] != before['versions']:
                raise ValueError('invalid uninstall fingerprints; preserved')
            expected.update(current=None, previous=None, versions={})
        if expected != after:
            raise ValueError('invalid transaction state transition; preserved')

    def recover(self):
        for path in self.pending():
            directory(path, private=True)
            journal = json.loads(regular(path / 'journal.json', 4 * 1024 * 1024, 0o600))
            self.validate_journal(path, journal)
            self.clean_transaction(path, journal, dry_run=True)
            identity = journal.get('version')
            if identity is not None and (not isinstance(identity, str) or not IDENTITY.fullmatch(identity)):
                raise ValueError('unsafe transaction version; preserved')
            current = sha(regular(self.root / 'selection.json'))
            committed = current == sha(encoded(journal['next_state']))
            if not committed and current != journal['base_sha256']:
                raise ValueError('selection differs from both transaction states; preserved')
            if journal['operation'] == 'install' and not committed and journal['new_version']:
                if identity in self.state['versions']:
                    raise ValueError('uncommitted staging cannot own a registered version')
                target = self.root / 'versions' / identity
                if target.exists():
                    record = journal['next_state']['versions'][identity]
                    remove_payload(target, record, partial=True)
                lease = self.root / 'leases' / identity
                if lease.exists():
                    regular(lease, 0)
                    lease.unlink()
            elif journal['operation'] == 'remove' and committed:
                if identity in self.state['versions']:
                    raise ValueError('removal transaction still references a registered version')
                target = self.root / 'versions' / identity
                lease = self.root / 'leases' / identity
                if target.exists():
                    with self.exclusive_lease(identity):
                        remove_payload(target, journal['record'], partial=True)
                if lease.exists():
                    regular(lease, 0)
                    lease.unlink()
            elif journal['operation'] == 'uninstall':
                if committed:
                    if self.state['versions'] or self.state['current'] is not None:
                        raise ValueError('uninstall transaction did not deactivate versions')
                    with contextlib.ExitStack() as leases:
                        for item, record in journal['records'].items():
                            if not IDENTITY.fullmatch(item) or record['bundle_id'] != item:
                                raise ValueError('unsafe uninstall record')
                            if (self.root / 'leases' / item).exists():
                                leases.enter_context(self.exclusive_lease(item))
                        self.finish_uninstall(path, journal)
                    return
            elif journal['operation'] not in ('install', 'remove', 'select'):
                raise ValueError('unknown transaction; preserved')
            if committed and self.state['current'] is not None:
                self.ensure_public(path)
            self.clean_transaction(path, journal)
        self.load()
        self.require_clean()


def prefix_stream(actual, source):
    while True:
        chunk = actual.read(1024 * 1024)
        if not chunk:
            return True
        if chunk != source.read(len(chunk)):
            return False


def prefix_file(actual, source):
    with actual.open('rb') as left, source.open('rb') as right:
        return prefix_stream(left, right)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--home', required=True, type=Path, help='Explicit existing home; never inferred')
    sub = parser.add_subparsers(dest='command', required=True)
    install = sub.add_parser('install')
    install.add_argument('archive', type=Path)
    activate = sub.add_parser('activate')
    activate.add_argument('version')
    remove = sub.add_parser('remove')
    remove.add_argument('version')
    sub.add_parser('rollback')
    sub.add_parser('status')
    sub.add_parser('recover')
    sub.add_parser('uninstall')
    args = parser.parse_args()
    try:
        area = Installation(args.home, create=args.command == 'install')
        with area.locked():
            if args.command == 'install':
                area.install(args.archive)
            elif args.command == 'activate':
                area.activate(args.version)
            elif args.command == 'rollback':
                if area.state['previous'] is None:
                    raise ValueError('no previous version is available')
                area.activate(area.state['previous'])
            elif args.command == 'remove':
                area.remove(args.version)
            elif args.command == 'recover':
                area.recover()
            elif args.command == 'uninstall':
                area.uninstall()
            print(json.dumps(dict(home=str(area.home), pending_transactions=[
                p.name for p in area.pending()] if area.root.exists() else [], **area.state), indent=2))
        return 0
    except (OSError, ValueError, KeyError, TypeError, tarfile.TarError, subprocess.SubprocessError) as error:
        print('rzsh install: ' + str(error), file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
