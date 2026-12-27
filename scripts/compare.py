"""Differential checks against pristine Zsh, including its private spdist()."""
import os
from pathlib import Path
import shutil
import subprocess as sp
import tempfile

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / 'target'


def compare_shells(directory):
    env = dict(HOME=str(directory), PATH='/usr/bin:/bin', LC_ALL='C')
    shell = directory / 'rzsh'
    shutil.copy2(TARGET / 'bin/rzsh', shell)
    programs = [
        'print $ZSH_VERSION; print $((6*7))',
        'a=(one "two  three"); print -rl -- "${a[@]}"',
        'typeset -A a; a=(k value); print $a[k]',
        'print -rl -- {a,b}{1..3} ${(U):-hello}',
        'f() { local v=foo; print $v; return 7 }; f',
        'print -r -- $(print nested); print -u2 diagnostic',
        'cat <<EOF\n$((4+5))\nEOF',
        'print pipe | tr a-z A-Z; print $pipestatus',
        'setopt pipefail; false | true',
        'print -rn -- $\'\\xff\\x00\\x80\'',
        '[[ foobar = f* ]] && print yes',
        'if true; then',
        'print )',
    ]
    for program in programs:
        def run(exe):
            result = sp.run([exe, '-dfc', program, 'test'], env=env, cwd=directory,
                            capture_output=True, timeout=5)
            return result.returncode, result.stdout, result.stderr
        original, current = run(TARGET / 'reference/zsh'), run(shell)
        if current != original or current[0] < 0:
            raise SystemExit(f'{program!r}: upstream={original!r} rzsh={current!r}')
    print(f'{len(programs)} shell comparisons passed')
    sp.run([shell, 'doctor'], env=dict(env, PATH=''), cwd=directory, check=True)
    sp.run([shell, '-dfc', 'module_path=(); zmodload zsh/datetime zsh/regex zsh/stat '
            'zsh/zutil rzsh/editor && [[ $EPOCHSECONDS -gt 0 ]] && ! zmodload foreign/module 2>/dev/null'],
           env=env, cwd=directory, check=True)
    print('Relocated shell, built-in modules and self-worker passed')


def compare_spelling(directory):
    def function(path):
        source = path.read_text()
        start = source.index('static int\nspdist(char *s, char *t, int thresh)')
        return source[start:source.index('\n}', start) + 2]

    # Compile both actual C entry points in one process. Only Zsh's option
    # lookup and case conversion need substitutes for this isolated function.
    oracle = function(ROOT / 'vendor/zsh/Src/utils.c').replace('spdist(', 'original(')
    adapter = function(TARGET / 'zsh-work/Src/utils.c')
    harness = r'''
#include <stdio.h>
#include <string.h>
#include <ctype.h>
static int dvorak;
#define isset(option) dvorak
#define tulower(c) tolower((unsigned char)(c))
''' + oracle + '\n' + adapter + r'''
int main(void) {
    const char alphabet[] = "asSd\t\n'!x\xff";
    const int n = sizeof(alphabet)-1;
    int count = 0;
    for (dvorak=0; dvorak<2; ++dvorak)
    for (int i=0; i<=n*n+n; ++i)
    for (int j=0; j<=n*n+n; ++j)
    for (int k=0; k<4; ++k) {
        char a[] = {alphabet[i%n], alphabet[i/n % (n+1)], 0};
        char b[] = {alphabet[j%n], alphabet[j/n % (n+1)], 0};
        if (i==n*n+n) a[0]=0;
        if (j==n*n+n) b[0]=0;
        int expected=original(a,b,k), actual=spdist(a,b,k);
        if (expected!=actual) {
            fprintf(stderr,"layout=%d i=%d j=%d limit=%d: %d != %d\n",dvorak,i,j,k,expected,actual);
            return 1;
        }
        ++count;
    }
    printf("%d spelling comparisons passed\n",count);
}
'''
    sp.run(['rustc', '--edition=2024', '--crate-type=staticlib', ROOT / 'src/spelling.rs',
            '-o', 'libdistance.a'], cwd=directory, check=True)
    sp.run(['cc', '-x', 'c', '-', '-x', 'none', 'libdistance.a', '-o', 'compare',
            *(['-liconv'] if os.uname().sysname == 'Darwin' else ['-lm', '-ldl', '-lpthread'])],
           input=harness, text=True, cwd=directory, check=True)
    sp.run([directory / 'compare'], check=True)


with tempfile.TemporaryDirectory(dir=TARGET, prefix='relocated shell ') as tmp:
    compare_shells(Path(tmp))
    compare_spelling(Path(tmp))
