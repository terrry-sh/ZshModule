"""Discover fixture descendants and PTY-session members; never signal by name."""
import os
import signal
import subprocess
import time


def snapshot():
    result = subprocess.run(
        ['/bin/ps', '-axo', 'pid=,ppid=,pgid=,stat=,lstart='],
        capture_output=True, text=True, timeout=1, check=True)
    rows = {}
    for line in result.stdout.splitlines():
        parts = line.split(None, 4)
        if len(parts) != 5:
            continue
        pid, parent, group = map(int, parts[:3])
        try:
            session = os.getsid(pid)
        except (ProcessLookupError, PermissionError):
            continue
        rows[pid] = dict(pid=pid, parent=parent, group=group, session=session,
                         state=parts[3], started=parts[4].strip())
    return rows


def identity(row):
    return row['pid'], row['started']


class OwnedProcesses:
    def __init__(self, root):
        self.root = root
        self.root_identity = None
        self.records = {}
        self.signals = []
        self.checked = 0

    def refresh(self):
        rows = snapshot()
        root = rows.get(self.root)
        if root and self.root_identity is None:
            self.root_identity = identity(root)
        # Retain observed descendants even if reparented or in a new session.
        owned = {pid for pid, row in rows.items() if identity(row) in self.records}
        if root and identity(root) == self.root_identity:
            owned.add(self.root)
        # The pty.fork child is a session leader. Jobs and worker process groups
        # retain that session even when the shell unexpectedly exits.
        if not root or identity(root) == self.root_identity:
            owned.update(pid for pid, row in rows.items() if row['session'] == self.root)
        while True:
            children = {pid for pid, row in rows.items() if row['parent'] in owned}
            if children <= owned:
                break
            owned.update(children)
        now = time.monotonic()
        for record in self.records.values():
            record['present'] = False
        for pid in owned:
            row = rows[pid]
            key = identity(row)
            first = self.records.get(key, {}).get('first_seen', now)
            self.records[key] = dict(row, present=True, first_seen=first, last_seen=now)
        self.checked = now
        return self.live()

    def live(self):
        return [row for row in self.records.values()
                if row['present'] and not row['state'].startswith('Z')]

    def signal(self, number):
        self.refresh()
        # Children first, so the shell has a chance to reap them. Each target
        # was just revalidated; never kill an entire unverified process group.
        for row in sorted(self.live(), key=lambda r: r['pid'] == self.root):
            try:
                if os.getsid(row['pid']) != row['session']:
                    continue
                os.kill(row['pid'], number)
                self.signals.append(dict(pid=row['pid'], started=row['started'],
                                         signal=signal.Signals(number).name))
            except ProcessLookupError:
                pass

    def report(self):
        return dict(root=self.root, processes=list(self.records.values()),
                    signals=self.signals, survivors=self.live())
