"""A gated external worker fixture; the shell still uses its real pipe client."""
import json
import os
import shlex
import sys


IMPLEMENTATION = r'''
import json, os, pathlib, struct, sys

root = pathlib.Path(sys.argv[1])
pid = os.getpid()
gate = root / str(pid)
os.mkfifo(gate)

def event(**values):
    with (root / 'events').open('a') as log:
        log.write(json.dumps(dict(pid=pid, **values)) + '\n')

def frame(response):
    data = json.dumps(response).encode()
    return struct.pack('>I', len(data)) + data

def write(data):
    while data:
        data = data[os.write(1, data):]

while True:
    header = sys.stdin.buffer.read(4)
    if len(header) != 4:
        break
    request = json.loads(sys.stdin.buffer.read(struct.unpack('>I', header)[0]))
    if request['kind'] != 'complete':
        write(frame(dict(version=request['version'], id=request['id'], stage='final',
                         outcome='success', candidates=[], text='', error=None)))
        continue
    event(kind='request', request=request)
    with gate.open('rb') as commands:
        while True:
            line = commands.readline()
            if not line:
                raise SystemExit('fixture gate closed before reply')
            command = json.loads(line)
            if 'crash' in command:
                event(kind='crash', status=command['crash'])
                os._exit(command['crash'])
            write(bytes(command['bytes']))
            event(kind='sent', count=len(command['bytes']))
            if command.get('exit'):
                os._exit(0)
            if command.get('final'):
                break
'''


class ControlledWorker:
    def __init__(self, root):
        self.root = root
        self.gates = {}
        implementation = root / 'worker.py'
        implementation.write_text(IMPLEMENTATION)
        self.executable = root / 'worker'
        self.executable.write_text('#!/bin/sh\nexec ' + ' '.join(map(shlex.quote,
                                   [sys.executable, str(implementation), str(root)])) + '\n')
        self.executable.chmod(0o755)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        for fd in self.gates.values():
            os.close(fd)

    def events(self, kind=None):
        path = self.root / 'events'
        if not path.exists():
            return []
        # A concurrently appended final line is not yet an event.
        lines = path.read_bytes().split(b'\n')[:-1]
        events = [json.loads(line) for line in lines]
        return [event for event in events if kind is None or event['kind'] == kind]

    def request(self, shell, number):
        shell.wait(lambda: len(self.events('request')) >= number,
                   f'controlled worker request {number}')
        event = self.events('request')[number - 1]
        pid = event['pid']
        if pid not in self.gates:
            self.gates[pid] = os.open(self.root / str(pid), os.O_RDWR | os.O_NONBLOCK)
        shell._record(worker_event=event)
        # Record ownership before an intentionally short-lived worker can exit.
        shell.processes.refresh()
        return event

    def send(self, shell, event, data=b'', *, final=False, exit=False, crash=None, wait=True):
        pid = event['pid']
        command = dict(bytes=list(data), final=final, exit=exit)
        if crash is not None:
            command['crash'] = crash
        before = len(self.events())
        shell._record(worker_command=dict(pid=pid, **command))
        encoded = json.dumps(command).encode() + b'\n'
        # Each command fits within PIPE_BUF, including our small final frames.
        written = os.write(self.gates[pid], encoded)
        assert written == len(encoded), 'short fixture gate write'
        if wait:
            shell.wait(lambda: len(self.events()) > before, 'worker acknowledged gated reply')
            acknowledgement = self.events()[before]
            assert acknowledgement['pid'] == pid, acknowledgement
            assert acknowledgement['kind'] == ('crash' if crash is not None else 'sent'), acknowledgement
            shell._record(worker_event=acknowledgement)

    @staticmethod
    def response(event, *, insert=b'print RECOVERED', label='RECOVERED_CANDIDATE', stale=False):
        request = event['request']
        response = dict(version=request['version'], id=request['id'] + (100 if stale else 0),
                        stage='final', outcome='success', text='', error=None,
                        candidates=[dict(start=0, end=request['cursor'], insert=list(insert),
                                         label=label, description='gated fixture', kind='command')])
        data = json.dumps(response).encode()
        return len(data).to_bytes(4, 'big') + data
