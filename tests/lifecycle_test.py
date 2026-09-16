#!/usr/bin/env python3
"""Startup isolation, diagnostics and worker failure containment."""
import json
import os
import pathlib
import subprocess
import tempfile
import time
import unittest
from support.legacy import ROOT, Shell


class Lifecycle(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.temp.name)
        self.env = dict(os.environ, XDG_CONFIG_HOME=str(self.root/'config'), XDG_STATE_HOME=str(self.root/'state'))
        for name in ('RZSH_CONFIG_DIR', 'RZSH_STATE_DIR', 'RZSH_WORKER'):
            self.env.pop(name, None)

    def tearDown(self):
        self.temp.cleanup()

    def run_cli(self, *args):
        return subprocess.run([str(ROOT/'target/bin/rzsh'), *args], env=self.env,
                              capture_output=True, timeout=5)

    def test_noninteractive_and_stock_isolation(self):
        result = self.run_cli('-c', 'zmodload; print RESULT:$((6*7))')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn(b'rzsh/editor', result.stdout)
        self.assertIn(b'RESULT:42', result.stdout)
        result = self.run_cli('--stock', '-c', 'zmodload zsh/zle; zmodload')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b'zsh/zle', result.stdout)
        self.assertNotIn(b'rzsh/editor', result.stdout)

    def test_editor_cannot_be_replaced_or_unloaded_mid_session(self):
        shell = Shell(self.root)
        try:
            shell.command('zmodload zsh/zle; print LOAD_STATUS:$?', b'\r\nLOAD_STATUS:1\r\n')
            shell.command('zmodload -u rzsh/editor; print UNLOAD_STATUS:$?', b'\r\nUNLOAD_STATUS:1\r\n')
            shell.command('print EDITOR_ALIVE', b'\r\nEDITOR_ALIVE\r\n')
        finally:
            shell.close()

    def test_doctor_and_nonoverwriting_initializer(self):
        result = self.run_cli('doctor', '--json')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(all(c['passed'] for c in json.loads(result.stdout)['checks']))
        self.assertFalse((self.root/'config').exists())
        self.assertEqual(self.run_cli('init').returncode, 0)
        config = self.root/'config/rzsh/config.toml'
        config.write_text('ascii=true\n')
        self.assertEqual(self.run_cli('init').returncode, 0)
        self.assertEqual(config.read_text(), 'ascii=true\n')
        config.write_text('unsupported=true\n')
        self.assertEqual(self.run_cli('doctor').returncode, 1)

    def test_search_reaches_oldest_of_ten_thousand_history_entries(self):
        state = self.root/'state/rzsh'
        state.mkdir(parents=True)
        (state/'history').write_text(''.join(': 1788988800:0;print HISTORY_STRESS_%05d\n' % i for i in range(10000)))
        shell = Shell(self.root)
        try:
            # Zsh reserves one history slot for the current input line.
            shell.send(b'\x12HISTORY_STRESS_00001'); shell.until(b'history: HISTORY_STRESS_00001')
            shell.send(b'\r\r'); shell.until(b'\r\nHISTORY_STRESS_00001\r\n')
        finally:
            shell.close()

    def worker_shell(self, code):
        fake = self.root/'worker'
        fake.write_text('#!/usr/bin/python3\n' + code)
        fake.chmod(0o755)
        config = self.root/'config/rzsh'
        config.mkdir(parents=True)
        (config/'config.toml').write_text('suggestions=false\n')
        return Shell(self.root, env_override={'RZSH_WORKER': str(fake)})

    def test_worker_timeout_does_not_block_typing(self):
        shell = self.worker_shell('import time\ntime.sleep(10)\n')
        try:
            shell.send(b'git sw\t')
            shell.until(b'provider timed out', timeout=3)
            shell.send(b'\x03'); shell.until(b'^C\r\n'); shell.until('❯ '.encode())
            shell.command('print AFTER_TIMEOUT', b'\r\nAFTER_TIMEOUT\r\n')
        finally:
            shell.close()

    def test_worker_crash_does_not_close_shell(self):
        shell = self.worker_shell('raise SystemExit(1)\n')
        try:
            shell.send(b'git sw\t'); shell.until(b'Provider unavailable')
            shell.send(b'\x03'); shell.until(b'^C\r\n'); shell.until('❯ '.encode())
            shell.command('print AFTER_CRASH', b'\r\nAFTER_CRASH\r\n')
        finally:
            shell.close()

    def test_ctrl_g_cancels_pending_completion(self):
        log = self.root/'completed'
        code = '''import json,struct,sys,time,pathlib
while True:
    header=sys.stdin.buffer.read(4)
    if len(header)!=4: break
    request=json.loads(sys.stdin.buffer.read(struct.unpack('>I',header)[0]))
    if request['kind']=='complete':
        time.sleep(.4)
        pathlib.Path(LOG).touch()
    response=dict(stage="final",outcome="success",version=2,id=request['id'],candidates=[],text='',error=None)
    data=json.dumps(response).encode()
    sys.stdout.buffer.write(struct.pack('>I',len(data))+data);sys.stdout.buffer.flush()
'''.replace('LOG', repr(str(log)))
        shell = self.worker_shell(code)
        try:
            shell.send(b'git sw\t'); shell.until(b'Completing')
            shell.send(b'\x07'); time.sleep(.5)
            self.assertFalse(log.exists(), 'cancelled provider continued running')
            shell.send(b'\x03'); shell.until(b'^C\r\n'); shell.until('❯ '.encode())
            shell.command('print CANCEL_RECOVERED', b'\r\nCANCEL_RECOVERED\r\n')
        finally:
            shell.close()

    def test_fragmented_reply_and_recovery_from_invalid_response(self):
        attempted = self.root/'attempted'
        code = '''import json,struct,sys,time,pathlib
while True:
    header=sys.stdin.buffer.read(4)
    if len(header)!=4: break
    request=json.loads(sys.stdin.buffer.read(struct.unpack('>I',header)[0]))
    candidates=[]
    response_id=request['id']
    if request['kind']=='complete':
        if not pathlib.Path(LOG).exists():
            pathlib.Path(LOG).touch()
            response_id+=100
        else:
            candidates=[dict(start=0,end=request['cursor'],insert=list(b'recovered'),label='RECOVERED_CANDIDATE',description='fragmented reply',kind='command')]
    response=dict(stage="final",outcome="success",version=2,id=response_id,candidates=candidates,text='',error=None)
    data=json.dumps(response).encode()
    frame=struct.pack('>I',len(data))+data
    for part in (frame[:2],frame[2:4],frame[4:20],frame[20:]):
        time.sleep(.02)
        sys.stdout.buffer.write(part);sys.stdout.buffer.flush()
'''.replace('LOG', repr(str(attempted)))
        shell = self.worker_shell(code)
        try:
            shell.send(b'rec\t'); shell.until(b'Invalid provider data')
            shell.send(b'\t'); shell.until(b'RECOVERED_CANDIDATE')
            shell.send(b'\r'); shell.until(b'recovered ')
        finally:
            shell.close()

    def test_cancel_and_stale_worker_id(self):
        code = '''import json,struct,sys,time
while True:
    header=sys.stdin.buffer.read(4)
    if len(header)!=4: break
    size=struct.unpack('>I',header)[0]
    request=json.loads(sys.stdin.buffer.read(size))
    time.sleep(.2)
    response=dict(stage="final",outcome="success",version=2,id=request['id']+100,candidates=[],text='STALE_RESPONSE',error=None)
    data=json.dumps(response).encode()
    sys.stdout.buffer.write(struct.pack('>I',len(data))+data);sys.stdout.buffer.flush()
'''
        shell = self.worker_shell(code)
        try:
            shell.send(b'git sw\t'); shell.until(b'Completing')
            shell.send(b'\x1b'); time.sleep(.3)
            shell.send(b'\x03'); shell.until(b'^C\r\n'); shell.until('❯ '.encode())
            shell.command('print STILL_ALIVE', b'\r\nSTILL_ALIVE\r\n')
            self.assertNotIn(b'STALE_RESPONSE', shell.output)
        finally:
            shell.close()

    def test_cached_completion_avoids_second_provider_request(self):
        log = self.root/'requests'
        code = '''import json,struct,sys
while True:
    header=sys.stdin.buffer.read(4)
    if len(header)!=4: break
    size=struct.unpack('>I',header)[0]
    request=json.loads(sys.stdin.buffer.read(size))
    candidates=[]
    if request['kind']=='complete':
        with open(LOG, 'a') as stream: stream.write('complete\\n')
        candidates=[dict(start=0,end=request['cursor'],insert=list(b'cached-command'),label='CACHE_CANDIDATE',description='cached fixture',kind='command')]
    response=dict(stage="final",outcome="success",version=2,id=request['id'],candidates=candidates,text='',error=None)
    data=json.dumps(response).encode()
    sys.stdout.buffer.write(struct.pack('>I',len(data))+data);sys.stdout.buffer.flush()
'''.replace('LOG', repr(str(log)))
        shell = self.worker_shell(code)
        try:
            shell.send(b'cache\t'); shell.until(b'CACHE_CANDIDATE')
            shell.send(b'\x07'); shell.until('❯ '.encode()); shell.until(b'cache')
            shell.send(b'\t'); shell.until(b'CACHE_CANDIDATE')
            self.assertEqual(log.read_text().splitlines(), ['complete'])
        finally:
            shell.close()


if __name__ == '__main__':
    unittest.main()
