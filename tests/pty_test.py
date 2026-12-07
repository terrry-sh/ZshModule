#!/usr/bin/env python3
"""Interactive integration checks using an isolated profile and controlling PTY."""
import fcntl, os, pathlib, signal, struct, tempfile, termios, unittest
from support.legacy import ROOT, Shell

class Interactive(unittest.TestCase):
    def setUp(self): self.temp=tempfile.TemporaryDirectory(); self.shell=Shell(pathlib.Path(self.temp.name))
    def tearDown(self): self.shell.close(); self.temp.cleanup()
    def test_execution_and_continuation(self):
        self.shell.command("print -- $((20+22))",b'\r\n42\r\n')
        self.shell.send(b"for n in a b; do\r")
        self.shell.until(b'... ')
        self.shell.send(b'print -- X$n; done\r')
        self.shell.until(b'Xa\r\nXb\r\n')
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
