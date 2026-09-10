#!/usr/bin/env python3
"""Interactive integration checks using an isolated profile and controlling PTY."""
import fcntl, os, pathlib, pty, re, select, signal, struct, subprocess, tempfile, termios, time, unittest
ROOT = pathlib.Path(__file__).resolve().parent.parent
class Shell:
    def __init__(self, root, args=(), env_override=None):
        self.pid, self.fd = pty.fork()
        if not self.pid:
            env = dict(os.environ, TERM='xterm-256color', XDG_CONFIG_HOME=str(root/'config'), XDG_STATE_HOME=str(root/'state'))
            env.pop('RZSH_CONFIG_DIR', None); env.pop('RZSH_STATE_DIR', None); env.pop('RZSH_WORKER', None)
            env.update(env_override or {})
            os.execve(str(ROOT/'target/bin/rzsh'), ['rzsh',*args,'-i'],env)
        self.output=b''; self.unread=b''
        try: self.until('❯ '.encode())
        except BaseException: self.close(); raise
    def send(self,data): os.write(self.fd,data)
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
class Interactive(unittest.TestCase):
    def setUp(self): self.temp=tempfile.TemporaryDirectory(); self.shell=Shell(pathlib.Path(self.temp.name))
    def tearDown(self): self.shell.close(); self.temp.cleanup()
    def test_execution_and_continuation(self):
        self.shell.command("print -- $((20+22))",b'\r\n42\r\n')
        self.shell.send(b"for n in a b; do\r")
        self.shell.until(b'... ')
        self.shell.send(b'print -- X$n; done\r')
        self.shell.until(b'Xa\r\nXb\r\n')
    def test_interrupt(self):
        self.shell.send(b'never-execute\x03')
        self.shell.until(b'^C\r\n')
        self.shell.command('print alive', b'\r\nalive\r\n')
    def test_large_buffer_word_motion_highlighting_and_undo(self):
        # Many tokens exercise highlighting; a 64 KiB word exercises motion.
        text = b': ' + b'item ' * 4096 + b'x' * 65536
        self.shell.send(b'\x1b[200~' + text + b'\x1b[201~')
        self.shell.until(b'x' * 60)
        self.shell.send(b'\x1bb\x17')  # previous word, then kill its predecessor
        self.shell.send(b'\x1f\x1f')  # restore kill, then undo the entire paste
        self.shell.send(b'print LARGE_BUFFER_OK\r')
        self.shell.until(b'\r\nLARGE_BUFFER_OK\r\n')
    def test_module_selection(self):
        self.shell.command('zmodload', b'rzsh/editor\r\n')
    def test_probe(self):
        self.shell.command("rzsh-probe 'echo $(print NEVER)'",b'\r\ncomplete\r\n')
        self.shell.command("rzsh-probe 'if true; then'",b'\r\nincomplete\r\n')
        self.shell.command("rzsh-probe 'echo )'",b'\r\ninvalid\r\n')
    def test_terminal_and_job_control(self):
        self.shell.command("stty -a; print DONE", b'\r\nDONE\r\n')
        self.shell.send(b'sleep 20\r')
        time.sleep(.1)
        self.shell.send(b'\x1a')
        self.shell.until('❯ '.encode())
        self.shell.send(b'fg\r')
        time.sleep(.1)
        self.shell.send(b'\x03')
        self.shell.until('❯ '.encode())
        self.shell.command('print STATUS:$?', b'\r\nSTATUS:130\r\n')
    def test_core_reads(self):
        self.shell.send(b'read -k 1 answer; print ANSWER:$answer\r')
        time.sleep(.1); self.shell.send(b'y')
        self.shell.until(b'ANSWER:y\r\n')
        self.shell.command('read -t 0.05 answer; print TIMEOUT:$?', b'\r\nTIMEOUT:1\r\n')
    def test_reentrant_trap_key_read(self):
        self.shell.command("trap 'read -k 1 answer; print TRAP_KEY:$answer' USR1", '❯ '.encode())
        self.shell.send(b'print AFTER_TRAP_READ'); self.shell.until(b'AFTER_TRAP_READ')
        os.kill(self.shell.pid, signal.SIGUSR1)
        time.sleep(.05); self.shell.send(b'y')
        self.shell.until(b'TRAP_KEY:y\r\n')
        self.shell.send(b'\r'); self.shell.until(b'\r\nAFTER_TRAP_READ\r\n'); self.shell.until('❯ '.encode())
        self.shell.command("trap 'read -t 0.05 -k 1 answer; print TRAP_TIMEOUT:$?' USR1", '❯ '.encode())
        os.kill(self.shell.pid, signal.SIGUSR1)
        self.shell.until(b'TRAP_TIMEOUT:1\r\n')
    def test_zsh_syntax_corpus(self):
        cases = [
            ('a=(one two); print OUT:$a[2]', b'OUT:two'),
            ('function f { print OUT:$1 }; f yes', b'OUT:yes'),
            ('print OUT:$(print works)', b'OUT:works'),
            ('print -n out | tr a-z A-Z; print :pipe', b'OUT:pipe'),
            ('[[ 1 == 1 ]] && print OUT:true', b'OUT:true'),
            ('print OUT:$((7*6))', b'OUT:42'),
            ('print OUT:<(print x)', b'OUT:/dev/fd/'),
        ]
        for command, marker in cases:
            with self.subTest(command=command): self.shell.command(command, b'\r\n'+marker)
    def test_editing_abbreviations_and_paste(self):
        self.shell.command("abbr add zz 'print EXPANDED'", '❯ '.encode())
        self.shell.send(b'zz\r'); self.shell.until(b'\r\nEXPANDED\r\n')
        self.shell.command("abbr add pp 'print {{cursor}} tail'", '❯ '.encode())
        self.shell.send(b'pp\r'); self.shell.until(b'print ')
        self.shell.send(b'inserted\r'); self.shell.until(b'\r\ninserted tail\r\n'); self.shell.until('❯ '.encode())
        self.shell.send(b'\x1b[200~zz\x1b[201~\r')
        self.shell.until(b'command not found: zz'); self.shell.until('❯ '.encode())
        self.shell.send(b'print ACB\x1b[D\x7f\r'); self.shell.until(b'\r\nAB\r\n')
    def test_history_suggestion_and_completion(self):
        self.shell.command('print SUGGESTION', b'\r\nSUGGESTION\r\n')
        self.shell.send(b'print SUG')
        self.shell.until(b'GESTION')
        self.shell.send(b'\x06\r'); self.shell.until(b'\r\nSUGGESTION\r\n')
        self.shell.send(b'git sw\t')
        self.shell.until(b'Switch branches')
        self.shell.send(b'\r')
        self.shell.until(b'git switch')
        self.shell.send(b'\x03')
    def test_heredoc_paste_and_undo(self):
        self.shell.command("abbr add zz 'print EXPANDED'", '❯ '.encode())
        self.shell.send(b'cat <<EOF\r'); self.shell.until(b'... ')
        self.shell.send(b'zz\r'); self.shell.until(b'... zz')
        self.shell.send(b'EOF\r'); self.shell.until(b'\r\nzz\r\n'); self.shell.until('❯ '.encode())
        self.shell.send(b'zz \x1f\x00')
        self.shell.send(b'\r'); self.shell.until(b'command not found: zz'); self.shell.until('❯ '.encode())
        self.shell.send(b'\x1b[200~print PASTE_ONE\nprint PASTE_TWO\x1b[201~')
        self.shell.until(b'PASTE_TWO')
        self.shell.send(b'\x1fprint UNDO_OK\r'); self.shell.until(b'\r\nUNDO_OK\r\n')
        self.shell.until('❯ '.encode())
        self.shell.send(b"\x1b[200~print -r -- 'a\r\nb'\x1b[201~\r")
        self.shell.until(b'\r\na\r\nb\r\n')
    def test_trap_redraw_and_invalid_bytes(self):
        self.shell.command("trap 'print SIGNAL_OK' USR1", '❯ '.encode())
        self.shell.send(b'print SURVIVES')
        self.shell.until(b'SURVIVES')
        os.kill(self.shell.pid, signal.SIGUSR1)
        self.shell.until(b'SIGNAL_OK\r\n')
        self.shell.send(b'\r'); self.shell.until(b'\r\nSURVIVES\r\n'); self.shell.until('❯ '.encode())
        self.shell.send(b"print -rn -- '\xff' | od -An -tx1 | tr -d '[:space:]'; print :BYTES\r")
        self.shell.until(b'\r\nff:BYTES\r\n')
    def test_config_reload_keeps_last_good_and_init_can_use_abbr(self):
        directory=pathlib.Path(self.temp.name)/'config/rzsh'; directory.mkdir(parents=True)
        config=directory/'config.toml'
        config.write_text('[abbreviations.rr]\nexpansion="print RELOADED"\n')
        self.shell.command('rzsh-config reload', b'Configuration reloaded.')
        config.write_text('unknown_setting=true\n')
        self.shell.command('rzsh-config reload; print RELOAD_STATUS:$?', b'\r\nRELOAD_STATUS:1\r\n')
        self.shell.send(b'rr\r'); self.shell.until(b'\r\nRELOADED\r\n')
        config.unlink()
        (directory/'init.zsh').write_text("abbr add ii 'print INITIALIZED'\n")
        with_shell=Shell(pathlib.Path(self.temp.name))
        try: with_shell.command('ii', b'\r\nINITIALIZED\r\n')
        finally: with_shell.close()
    def test_shared_history(self):
        self.shell.command('print FROM_FIRST_SESSION', b'\r\nFROM_FIRST_SESSION\r\n')
        other=Shell(pathlib.Path(self.temp.name))
        try:
            other.send(b'print FROM_FIRST_'); other.until(b'SESSION')
            other.send(b'\x06\r'); other.until(b'\r\nFROM_FIRST_SESSION\r\n')
        finally: other.close()
    def test_history_search_and_chronological_navigation(self):
        self.shell.command('print HISTORY_NEEDLE_ONE', b'\r\nHISTORY_NEEDLE_ONE\r\n')
        self.shell.command('print HISTORY_NEEDLE_TWO', b'\r\nHISTORY_NEEDLE_TWO\r\n')
        self.shell.send(b'\x12NEEDLE_ONE'); self.shell.until(b'history: NEEDLE_ONE')
        self.shell.send(b'\r\r'); self.shell.until(b'\r\nHISTORY_NEEDLE_ONE\r\n'); self.shell.until('❯ '.encode())
        self.shell.send(b'print ORIGINAL\x12NO_SUCH_HISTORY_93847')
        self.shell.until(b'history: NO_SUCH_HISTORY_93847')
        self.shell.send(b'\r\r'); self.shell.until(b'\r\nORIGINAL\r\n'); self.shell.until('❯ '.encode())
        first=pathlib.Path(self.temp.name)/'first';second=pathlib.Path(self.temp.name)/'second'
        first.mkdir();second.mkdir()
        self.shell.command("cd '"+str(first)+"'",'❯ '.encode())
        self.shell.command('print OLDER_DIRECTORY_ENTRY',b'\r\nOLDER_DIRECTORY_ENTRY\r\n')
        self.shell.command("cd '"+str(second)+"'",'❯ '.encode())
        self.shell.command("cd '"+str(first)+"'; print RECENT_MOVE",b'\r\nRECENT_MOVE\r\n')
        self.shell.send(b'\x1b[A\r');self.shell.until(b'\r\nRECENT_MOVE\r\n')
    def test_backslash_continuation_and_partial_paste_events(self):
        self.shell.send(b'print CONT\\\r'); self.shell.until(b'... ')
        self.shell.send(b'INUED\r'); self.shell.until(b'\r\nCONTINUED\r\n'); self.shell.until('❯ '.encode())
        self.shell.command("trap 'print DURING_PASTE' USR1", '❯ '.encode())
        self.shell.send(b'\x1b[200~print PASTED')
        os.kill(self.shell.pid, signal.SIGUSR1)
        self.shell.until(b'DURING_PASTE\r\n')
        self.shell.send(b'\x1b[201~\r'); self.shell.until(b'\r\nPASTED\r\n')
    def test_oversize_paste_is_discarded_without_losing_input(self):
        self.shell.send(b'print KEPT_INPUT'); self.shell.until(b'KEPT_INPUT')
        self.shell.send(b'\x1b[200~'+b'x'*(1024*1024+1)+b'\x1b[201~')
        self.shell.until(b'Paste discarded.',timeout=10)
        self.shell.send(b'\r'); self.shell.until(b'\r\nKEPT_INPUT\r\n')
    def test_resize_unicode_and_external_editor(self):
        fcntl.ioctl(self.shell.fd, termios.TIOCSWINSZ, struct.pack('HHHH', 8, 20, 0, 0))
        os.kill(self.shell.pid,signal.SIGWINCH)
        self.shell.send('print A界e\u0301'.encode()+b'\x7f\r')
        self.shell.until('\r\nA界\r\n'.encode()); self.shell.until('❯ '.encode())
        fcntl.ioctl(self.shell.fd, termios.TIOCSWINSZ, struct.pack('HHHH', 24, 80, 0, 0))
        os.kill(self.shell.pid,signal.SIGWINCH)
        editor=pathlib.Path(self.temp.name)/'editor'
        editor.write_text('#!/bin/sh\nprintf "print EDITOR_RESULT\\n" > "$1"\n');editor.chmod(0o755)
        self.shell.command("export VISUAL='"+str(editor)+"'", '❯ '.encode())
        self.shell.send(b'old text\x1be'); self.shell.until(b'EDITOR_RESULT')
        self.shell.send(b'\r'); self.shell.until(b'\r\nEDITOR_RESULT\r\n')
if __name__=='__main__': unittest.main()
