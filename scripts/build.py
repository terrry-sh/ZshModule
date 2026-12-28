#!/usr/bin/env python3
"""Reproducible native build. All generated state is below target/."""
import hashlib, json, os, pathlib, shutil, subprocess
ROOT = pathlib.Path(__file__).resolve().parent.parent
os.chdir(ROOT)
os.environ['PATH'] = os.pathsep.join(['/opt/homebrew/bin', '/usr/local/bin', os.environ['PATH']])
os.environ['CARGO_TARGET_DIR'] = str(ROOT / 'target')
for tool in ['cargo', 'git', 'autoconf', 'autoheader', 'make', 'tar']:
    if not shutil.which(tool): raise SystemExit(f'Missing prerequisite: {tool}')
if not (ROOT / 'vendor/zsh/Src/zsh.h').exists():
    raise SystemExit('Run git submodule update --init --recursive first.')
profile = os.environ.get('RZSH_BUILD_PROFILE', 'debug')
if profile not in ('debug', 'release'): raise SystemExit('RZSH_BUILD_PROFILE must be debug or release')
terminal = os.environ.get('RZSH_TERMINAL', 'ansi')
if terminal not in ('system', 'ansi'): raise SystemExit('RZSH_TERMINAL must be system or ansi')
revision = subprocess.check_output(['git','-C','vendor/zsh','rev-parse','HEAD'], text=True).strip()
patches = sorted((ROOT/'patches').glob('*.patch'))
asan = os.getenv('RZSH_ASAN') == '1'
hash_input = (pathlib.Path(__file__).read_bytes() + (ROOT/'native/editor.mdd').read_bytes()
              + b''.join(p.read_bytes() for p in patches) + bytes([asan]) + terminal.encode())
identity = revision + '-' + hashlib.sha256(hash_input).hexdigest()[:12]
work = ROOT / 'target/zsh' / identity
work.mkdir(parents=True, exist_ok=True)
if not (work/'.source-ready').exists():
    archive = subprocess.Popen(['git','-C','vendor/zsh','archive','HEAD'], stdout=subprocess.PIPE)
    subprocess.run(['tar','-xf','-','-C',str(work)], stdin=archive.stdout, check=True)
    archive.stdout.close()
    if archive.wait(): raise SystemExit('git archive failed')
    for patch in patches:
        subprocess.run(['git','apply','--no-index','--unidiff-zero',patch], cwd=work, check=True)
    # The exported tree has no upstream .git. Supply the normal release header
    # instead of letting zsh.mdd run git describe on the enclosing application.
    (work/'Src/patchlevel.h.release').write_text(f'#define ZSH_PATCHLEVEL "rzsh-{revision[:12]}"\n')
    (work/'.source-ready').touch()
native_files = {
    'editor.c': 'Rzsh/editor.c',
    'editor.mdd': 'Rzsh/editor.mdd',
    'ansi_terminal.c': 'rzsh_ansi_terminal.c',
    'ansi_terminal.h': 'rzsh_ansi_terminal.h',
}
(work/'Src/Rzsh').mkdir(exist_ok=True)
for filename, destination in native_files.items():
    source = ROOT / 'native' / filename
    target = work / 'Src' / destination
    if not target.exists() or target.read_bytes() != source.read_bytes(): shutil.copyfile(source,target)
if not (work/'configure').exists(): subprocess.run(['./Util/preconfig'],cwd=work,check=True)
if not (work/'Makefile').exists():
    env = dict(os.environ, CFLAGS='-O2 -std=gnu17 -Wno-implicit-int -Wno-implicit-function-declaration')
    terminal_flag = '--enable-ansi-terminal' if terminal == 'ansi' else '--disable-ansi-terminal'
    subprocess.run(['./configure','--disable-dynamic','--disable-gdbm','--disable-pcre',
                    terminal_flag, '--enable-custom-patchlevel=rzsh-'+identity[:12],
                    '--prefix=/usr/local'],cwd=work,env=env,check=True)
modules = (work/'config.modules').read_text().splitlines()
static = [line.split()[0][5:] for line in modules if line.startswith('name=') and ' link=static ' in line]
if any(' link=dynamic ' in line for line in modules) or not {
        'rzsh/editor', 'zsh/zle', 'zsh/datetime', 'zsh/complete', 'zsh/parameter'} <= set(static):
    raise SystemExit('Unexpected module selection; inspect ' + str(work/'config.modules'))
libs = '' if os.uname().sysname == 'Darwin' else '-ldl -lpthread -lm'
subprocess.run(['cargo','build','--locked','--lib'] + (['--release'] if profile == 'release' else []),
               env=dict(os.environ, RZSH_BUILD_ID=identity, RZSH_BUILD_PROFILE=profile), check=True)
link_stamp = work/'.rust-link-profile'
if not link_stamp.exists() or link_stamp.read_text() != profile:
    link_stamp.write_text(profile)
variables = ['RUST_LINK_STAMP='+str(link_stamp), 'RUST_LIB='+str(ROOT/'target'/profile/'libzsh_rust_module.a'), 'RUST_NATIVE_LIBS='+libs]
if asan:
    variables += ['CFLAGS=-O1 -g -std=gnu17 -fno-omit-frame-pointer -fsanitize=address',
                  'EXTRA_LDFLAGS=-fsanitize=address']
subprocess.run(['make','-j'+os.environ.get('JOBS','4'),'-C','Src',*variables],cwd=work,check=True)
subprocess.run([str(work/'Src/zsh'), '-dfc',
                 'module_path=(); zmodload rzsh/editor || exit; '
                 '[[ $(rzsh-config protocol) == 3 && $(rzsh-probe "print ok") == complete ]]',
                 'build-check'],check=True)
worker_version = subprocess.check_output([work/'Src/zsh', '--internal-worker', '--version'], text=True).strip()
if worker_version != 'rzsh-worker 0.1.0 protocol 3': raise SystemExit('Worker protocol does not match this build')
if asan:
    subprocess.run([ROOT/'target/test-venv/bin/python','-m','unittest','-v','probe_test'],
                   cwd=ROOT/'tests',env=dict(os.environ, RZSH_TEST_SHELL=str(work/'Src/zsh')),check=True)
    raise SystemExit(0)
binary = ROOT/'target'/profile/'rzsh'
shutil.copy2(work/'Src/zsh', binary.with_suffix('.new'))
binary.with_suffix('.new').replace(binary)
link = ROOT/'target/zsh-dev'
if link.is_symlink(): link.unlink()
link.symlink_to(binary)
work_link = ROOT/'target/zsh-work'
work_link.unlink(missing_ok=True)
work_link.symlink_to(work)
(ROOT/'target/bin').mkdir(exist_ok=True)
launcher = ROOT/'target/bin/rzsh'
launcher.unlink(missing_ok=True)
launcher.symlink_to('../'+profile+'/rzsh')
(ROOT/'target/build-info.json').write_text(json.dumps({'zsh_revision':revision,'build_id':identity,'profile':profile,
                                                       'terminal':terminal,'worker_protocol':3},indent=2)+'\n')
print(f'Built target/{profile}/rzsh ({len(static)} statically linked entries including zsh/main).')
