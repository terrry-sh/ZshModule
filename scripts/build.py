#!/usr/bin/env python3
"""Reproducible native build. All generated state is below target/."""
import hashlib, json, os, pathlib, shutil, subprocess
ROOT = pathlib.Path(__file__).resolve().parent.parent
os.chdir(ROOT)
os.environ['PATH'] = os.pathsep.join(['/opt/homebrew/bin', '/usr/local/bin', os.environ['PATH']])
os.environ['CARGO_TARGET_DIR'] = str(ROOT / 'target')
for tool in ['cargo', 'git', 'autoconf', 'autoheader', 'make', 'patch']:
    if not shutil.which(tool): raise SystemExit(f'Missing prerequisite: {tool}')
if not (ROOT / 'vendor/zsh/Src/zsh.h').exists():
    raise SystemExit('Run git submodule update --init --recursive first.')
profile = os.environ.get('RZSH_BUILD_PROFILE', 'debug')
if profile not in ('debug', 'release'): raise SystemExit('RZSH_BUILD_PROFILE must be debug or release')
subprocess.run(['cargo','build','--locked','--workspace'] + (['--release'] if profile == 'release' else []), check=True)
revision = subprocess.check_output(['git','-C','vendor/zsh','rev-parse','HEAD'], text=True).strip()
patches = sorted((ROOT/'patches').glob('*.patch'))
hash_input = pathlib.Path(__file__).read_bytes() + b''.join(p.read_bytes() for p in patches)
identity = revision + '-' + hashlib.sha256(hash_input).hexdigest()[:12]
work = ROOT / 'target/zsh' / identity
work.mkdir(parents=True, exist_ok=True)
if not (work/'.source-ready').exists():
    archive = subprocess.Popen(['git','-C','vendor/zsh','archive','HEAD'], stdout=subprocess.PIPE)
    subprocess.run(['tar','-xf','-','-C',str(work)], stdin=archive.stdout, check=True)
    archive.stdout.close()
    if archive.wait(): raise SystemExit('git archive failed')
    for patch in patches:
        with patch.open('rb') as stream: subprocess.run(['patch','-p1'], cwd=work, stdin=stream, check=True)
    (work/'.source-ready').touch()
for module, directory in [('rustdemo','RustDemo'), ('editor','Rzsh')]:
    dest = work / 'Src' / directory
    dest.mkdir(exist_ok=True)
    for suffix in ['.c','.mdd']:
        source = ROOT / 'native' / (module+suffix)
        target = dest / source.name
        if not target.exists() or target.read_bytes() != source.read_bytes(): shutil.copyfile(source,target)
if not (work/'configure').exists(): subprocess.run(['./Util/preconfig'],cwd=work,check=True)
prefix = work / '.prefix'
if not (work/'Makefile').exists():
    env = dict(os.environ, CFLAGS='-O2 -std=gnu17 -Wno-implicit-int -Wno-implicit-function-declaration')
    subprocess.run(['./configure','--enable-dynamic','--disable-gdbm','--disable-pcre','--with-tcsetpgrp',
                    '--enable-custom-patchlevel=rzsh-'+identity[:12], '--prefix='+str(prefix)],cwd=work,env=env,check=True)
libs = '-liconv' if os.uname().sysname == 'Darwin' else '-ldl -lpthread -lm'
# Two-level namespaces bind Rust's private definitions locally while resolving
# the intentionally undefined Zsh host symbols at module load time.
module_ldflags = '-bundle -undefined dynamic_lookup' if os.uname().sysname == 'Darwin' else ''
link_stamp = work/'.rust-link-profile'
if not link_stamp.exists() or link_stamp.read_text() != profile:
    link_stamp.write_text(profile)
variables = ['RUST_LINK_STAMP='+str(link_stamp), 'RUST_MODULE_LDFLAGS='+module_ldflags, 'RUST_LIB='+str(ROOT/'target'/profile/'libzsh_rust_module.a'), 'RUST_NATIVE_LIBS='+libs]
subprocess.run(['make','-j'+os.environ.get('JOBS','4'),'-C','Src',*variables],cwd=work,check=True)
subprocess.run(['make','-C','Src','install.modules',*variables],cwd=work,check=True)
(ROOT/'target/modules/rzsh').mkdir(parents=True,exist_ok=True)
shutil.copyfile(work/'Src/RustDemo/rustdemo.so',ROOT/'target/modules/rustdemo.so')
shutil.copyfile(work/'Src/Rzsh/editor.so',ROOT/'target/modules/rzsh/editor.so')
# Refuse to publish a launcher for an archive that cannot actually load.
subprocess.run([str(work/'Src/zsh'), '-dfc',
                 'module_path=("$1"); zmodload rustdemo || exit; rust-add 20 22; zmodload -u rustdemo || exit; zmodload rzsh/editor || exit; [[ $(rzsh-config protocol) == 3 ]] || exit 1; rzsh-probe "print ok"',
                 'build-check', str(ROOT/'target/modules')],check=True)
worker_version = subprocess.check_output([str(ROOT/'target'/profile/'rzsh-worker'), '--version'], text=True).strip()
if worker_version != 'rzsh-worker 0.1.0 protocol 3': raise SystemExit('Worker protocol does not match this build')
(ROOT/'target/build-profile').write_text(profile+'\n')
link = ROOT/'target/zsh-dev'
if link.is_symlink(): link.unlink()
link.symlink_to(work/'Src/zsh')
(ROOT/'target/bin').mkdir(exist_ok=True)
shutil.copyfile(ROOT/'scripts/rzsh',ROOT/'target/bin/rzsh')
(ROOT/'target/bin/rzsh').chmod(0o755)
(ROOT/'target/build-info.json').write_text(json.dumps({'zsh_revision':revision,'build_id':identity,'profile':profile,'worker_protocol':3},indent=2)+'\n')
print('Built target/bin/rzsh (Rust editor), target/bin/rzsh --stock (ZLE).')
