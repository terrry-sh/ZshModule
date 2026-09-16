"""Compatibility driver for existing transcript-based PTY scenarios."""
import os, pathlib, pty, re, select, signal, time
ROOT = pathlib.Path(__file__).resolve().parents[2]
class Shell:
    def __init__(self, root, args=(), env_override=None, cwd=None):
        self.pid, self.fd = pty.fork()
        if not self.pid:
            env = dict(os.environ, TERM='xterm-256color', XDG_CONFIG_HOME=str(root/'config'), XDG_STATE_HOME=str(root/'state'))
            env.pop('RZSH_CONFIG_DIR', None); env.pop('RZSH_STATE_DIR', None); env.pop('RZSH_WORKER', None)
            env.update(env_override or {})
            if cwd is not None: os.chdir(cwd)
            os.execve(str(ROOT/'target/bin/rzsh'), ['rzsh',*args,'-i'],env)
        self.output=b''; self.unread=b''
        try: self.until('❯ '.encode())
        except BaseException: self.close(); raise
    def send(self,data):
        while data:
            count=os.write(self.fd,data)
            if not count: raise BrokenPipeError('PTY write returned zero')
            data=data[count:]
    def until(self,needle,timeout=5):
        result=self.unread; self.unread=b''; end=time.monotonic()+timeout
        while time.monotonic()<end:
            positions=[]; clean=bytearray(); cursor=0
            for match in re.finditer(rb'\x1b\[[0-?]*[ -/]*[@-~]',result):
                clean.extend(result[cursor:match.start()]); positions.extend(range(cursor,match.start())); cursor=match.end()
            clean.extend(result[cursor:]); positions.extend(range(cursor,len(result)))
            found=bytes(clean).find(needle)
            if found>=0:
                raw_end=positions[found+len(needle)-1]+1
                self.unread=result[raw_end:]; self.output+=result[:raw_end]
                return result[:raw_end]
            if select.select([self.fd],[],[],0.05)[0]:
                try: chunk=os.read(self.fd,65536)
                except OSError: break
                if not chunk: break
                result+=chunk
        self.output+=result
        raise AssertionError(f'missing {needle!r}: {result!r}')
    def command(self,text,marker):
        if marker == '❯ '.encode():
            text += '; print RZSH_TEST_DONE'
            marker = b'\r\nRZSH_TEST_DONE\r\n'
        self.send(text.encode()+b'\r'); result=self.until(marker); self.until('❯ '.encode()); return result
    def close(self):
        os.close(self.fd)
        try: os.kill(self.pid,signal.SIGKILL)
        except ProcessLookupError: pass
        try: os.waitpid(self.pid,0)
        except ChildProcessError: pass
