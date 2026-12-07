#!/usr/bin/env python3
"""Owned M8b selector. Copied into an explicit home; standard library only."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
import time


def regular(path, limit=2 * 1024 * 1024, mode=None):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_size > limit:
            raise ValueError('not an owned regular file: ' + str(path))
        if mode is not None and stat.S_IMODE(info.st_mode) != mode:
            raise ValueError('owned file has an unexpected mode: ' + str(path))
        with os.fdopen(fd, 'rb', closefd=False) as stream:
            return stream.read(limit + 1)
    finally:
        os.close(fd)


def identity(value):
    return isinstance(value, str) and re.fullmatch('[0-9a-f]{64}', value) is not None


def validate_record(key, record):
    if (not identity(key) or not isinstance(record, dict)
            or set(record) != {'bundle_id', 'manifest_sha256', 'archive_sha256'}
            or record['bundle_id'] != key
            or not all(identity(record[name]) for name in ('manifest_sha256', 'archive_sha256'))):
        raise ValueError('invalid version fingerprint')


def validate_state(state, token):
    if (not isinstance(state, dict)
            or set(state) != {'schema', 'installation_id', 'current', 'previous', 'versions'}
            or type(state['schema']) is not int or state['schema'] != 1
            or state['installation_id'] != token
            or not isinstance(state['versions'], dict) or len(state['versions']) > 32):
        raise ValueError('invalid owned selection state')
    for key, record in state['versions'].items():
        validate_record(key, record)
    for name in ('current', 'previous'):
        value = state[name]
        if value is not None and (not identity(value) or value not in state['versions']):
            raise ValueError('selection refers to an unregistered version')
    if state['previous'] is not None and state['current'] == state['previous']:
        raise ValueError('current and previous must be distinct')


def lock(fd, operation, seconds=2):
    deadline = time.monotonic() + seconds
    while True:
        try:
            fcntl.flock(fd, operation | fcntl.LOCK_NB)
            return
        except BlockingIOError:
            if time.monotonic() >= deadline:
                raise ValueError('installation is busy; retry explicitly')
            time.sleep(.005)


def main():
    root = Path(__file__).resolve().parent
    try:
        if os.getuid() != os.geteuid() or os.getgid() != os.getegid():
            raise ValueError('elevated execution is unsupported')
        for path in (root, root / 'versions', root / 'leases'):
            if (path.is_symlink() or not path.is_dir() or path.stat().st_uid != os.getuid()
                    or stat.S_IMODE(path.stat().st_mode) != 0o700):
                raise ValueError('not an owned installation directory: ' + str(path))
        regular(root / '.lock', 0, 0o600)
        manager = os.open(root / '.lock', os.O_RDONLY | os.O_NOFOLLOW)
        try:
            lock(manager, fcntl.LOCK_SH)
            owner = json.loads(regular(root / 'owner.json', mode=0o600))
            state = json.loads(regular(root / 'selection.json', mode=0o600))
            if owner['schema'] != 1 or state['schema'] != 1 or state['installation_id'] != owner['installation_id']:
                raise ValueError('installation ownership/selection mismatch')
            validate_state(state, owner['installation_id'])
            if hashlib.sha256(regular(root / 'selector.py', mode=0o644)).hexdigest() != owner['selector_sha256']:
                raise ValueError('installed selector changed')
            public = root.parents[1] / 'bin/rzsh'
            if hashlib.sha256(regular(public, mode=0o755)).hexdigest() != owner['launcher_sha256']:
                raise ValueError('owned public launcher changed')
            version = state['current']
            if not isinstance(version, str) or not re.fullmatch('[0-9a-f]{64}', version) or version not in state['versions']:
                raise ValueError('no validated version is selected')
            bundle = root / 'versions' / version
            if bundle.is_symlink() or not bundle.is_dir():
                raise ValueError('selected version is missing or a symlink')
            if hashlib.sha256(regular(bundle / 'manifest.json', 16 * 1024 * 1024)).hexdigest() != state['versions'][version]['manifest_sha256']:
                raise ValueError('selected manifest changed')
            regular(root / 'leases' / version, 0, 0o600)
            lease = os.open(root / 'leases' / version, os.O_RDONLY | os.O_NOFOLLOW)
            if not stat.S_ISREG(os.fstat(lease).st_mode):
                raise ValueError('invalid version lease')
            lock(lease, fcntl.LOCK_SH)
            inherited = fcntl.fcntl(lease, fcntl.F_DUPFD, 10)
            os.close(lease)
            os.set_inheritable(inherited, True)
        finally:
            os.close(manager)
        env = dict(os.environ)
        # A new managed launch from an old managed shell may inherit its pinned
        # worker. Clear only recognized managed-worker paths, never arbitrary
        # foreign overrides (the bundle runtime still rejects those).
        workers = {str(root / 'versions' / item / 'libexec/rzsh-worker') for item in state['versions']}
        if env.get('RZSH_WORKER') in workers:
            env.pop('RZSH_WORKER')
        env.update(RZSH_INSTALL_ROOT=str(root), RZSH_INSTALL_VERSION=version,
                   RZSH_INSTALL_LEASE_FD=str(inherited))
        os.execve(str(bundle / 'bin/rzsh'), ['rzsh'] + sys.argv[1:], env)
    except (OSError, ValueError, KeyError, TypeError) as error:
        print('rzsh installed launcher: ' + str(error), file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
