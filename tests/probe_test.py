#!/usr/bin/env python3
import json, pathlib, subprocess, tempfile, unittest
ROOT = pathlib.Path(__file__).resolve().parent.parent
ZSH = str(ROOT/'target/zsh-dev')
MODULES = str(ROOT/'target/modules')
def run(script):
    return subprocess.run([ZSH,'-fc','module_path=("$1" $module_path); zmodload rzsh/editor; '+script,'probe',MODULES],capture_output=True)
class Probe(unittest.TestCase):
    def test_classification(self):
        cases={
            'echo ok':'complete','':'complete','if true; then':'incomplete',
            'echo "unterminated':'incomplete','for x in a b; do':'incomplete',
            'echo )':'invalid','if )':'invalid','echo |':'incomplete',
            'print ${foo':'incomplete','print $(echo hi':'incomplete',
            'cat <<EOF\nhello\n':'incomplete',
            'cat <<EOF\nhello\nEOF\n':'complete',
            'a=(one two); print $a[2]':'complete',
            '[[ -f file ]] && echo yes':'complete',
            'echo \\\n':'incomplete', 'echo word\\\n':'incomplete',
            '# comment \\\n':'complete', 'echo \\\ncontinued\n':'complete',
        }
        for text,expected in cases.items():
            with self.subTest(text=text):
                quoted="'"+text.replace("'","'\\''")+"'"
                result=run('rzsh-probe '+quoted)
                self.assertEqual(result.stdout.decode().strip(),expected,result.stderr)
    def test_no_execution_or_state_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            sentinel=str(pathlib.Path(tmp)/'executed')
            text=f'print $(touch {sentinel}); x=changed; cd /; function injected {{ true }}'
            q="'"+text+"'"
            script='x=original; before=$PWD; beforehist=$HISTCMD; for i in {1..50}; do rzsh-probe '+q+' >/dev/null; done; [[ $x == original && $PWD == $before && $HISTCMD == $beforehist ]] && (( ! $+functions[injected] ))'
            result=run(script)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertFalse(pathlib.Path(sentinel).exists())
    def test_structured_diagnostics_and_ranges(self):
        for text in ['print ü\n)', 'if true; then', 'echo ok']:
            q="'"+text.replace("'","'\\''")+"'"
            result=run('rzsh-probe --json '+q)
            self.assertEqual(result.returncode,0,result.stderr)
            report=json.loads(result.stdout)
            if text=='echo ok': self.assertIsNone(report['diagnostic']); continue
            diagnostic=report['diagnostic']
            self.assertTrue(diagnostic['message'])
            self.assertLessEqual(diagnostic['start'],diagnostic['end'])
            self.assertLessEqual(diagnostic['end'],len(text.encode()))
            if report['status']=='incomplete': self.assertEqual(diagnostic['start'],len(text.encode()))
            else:
                self.assertEqual(text.encode()[diagnostic['start']:diagnostic['end']],b')')
                self.assertIn('parse error',diagnostic['message'])
    def test_complete_corpus_matches_stock_parser(self):
        cases=['print "a; b"', 'a=(one two); print ${a[2]}', 'f() { print x; }; f',
               'if true; then print yes; else print no; fi', 'for x in a b; do print $x; done',
               'case x in (x) print yes;; (*) print no;; esac',
               'print ${name:-default}', 'print $(print nested)', 'print $((3 + 4))',
               '[[ -n x && x == x ]]', 'cat <(print process)', 'print {1..3}',
               'print "$(print \'nested\')"', 'repeat 2 do print x; done']
        for text in cases:
            with self.subTest(text=text):
                stock=subprocess.run([ZSH,'-fnc',text],capture_output=True)
                self.assertEqual(stock.returncode,0,stock.stderr)
                q="'"+text.replace("'","'\\''")+"'"
                result=run('rzsh-probe '+q)
                self.assertEqual(result.stdout,b'complete\n',result.stderr)
if __name__=='__main__': unittest.main()
