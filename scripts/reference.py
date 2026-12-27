"""Build the unpatched submodule as a behavioral oracle."""
import os
from pathlib import Path
import subprocess as sp

root = Path(__file__).resolve().parents[1]
source = root / 'vendor/zsh'
rev = sp.check_output(['git', '-C', source, 'rev-parse', 'HEAD'], text=True).strip()
work = root / 'target/reference' / rev
work.mkdir(parents=True, exist_ok=True)
if not (work / 'Makefile').exists():
    with sp.Popen(['git', '-C', source, 'archive', rev], stdout=sp.PIPE) as archive:
        sp.run(['tar', '-xf', '-'], cwd=work, stdin=archive.stdout, check=True)
        if archive.wait():
            raise SystemExit('git archive failed')
    sp.run(['./Util/preconfig'], cwd=work, check=True)
    sp.run(['./configure', '--disable-dynamic', '--disable-gdbm', '--disable-pcre'], cwd=work, check=True)
header = work / 'Src/patchlevel.h.release'
if not header.exists():
    header.write_text(f'#define ZSH_PATCHLEVEL "{rev[:12]}"\n')
sp.run(['make', '-j' + os.getenv('JOBS', '6'), '-C', 'Src'], cwd=work, check=True)
link = work.parent / 'zsh'
link.unlink(missing_ok=True)
link.symlink_to(work / 'Src/zsh')
sp.run([link, '--version'], check=True)
