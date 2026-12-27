#!/usr/bin/env python3
import json, os, pathlib, struct, subprocess, tempfile, unittest
ROOT=pathlib.Path(__file__).resolve().parent.parent
INFO=json.loads((ROOT/'target/build-info.json').read_text())
PROTOCOL=INFO['worker_protocol']
WORKER=ROOT/'target'/INFO['profile']/'rzsh'
def request(cwd,line,kind='complete',home=None,env=None,cursor=None,disabled_providers=None,
            completion_rules=None):
    obj=dict(version=PROTOCOL,id=7,kind=kind,cwd=list(os.fsencode(cwd)),line=list(line),cursor=len(line) if cursor is None else cursor,commands=[list(b'custom-func')],variables=[list(b'FOO')],path=[],home=list(os.fsencode(home or cwd)),disabled_completion_providers=disabled_providers or [])
    if completion_rules is not None:
        obj['completion_rules'] = completion_rules
    data=json.dumps(obj).encode();p=subprocess.run([str(WORKER),'--internal-worker'],input=struct.pack('>I',len(data))+data,capture_output=True,timeout=3,env=env)
    if len(p.stdout)<4: raise AssertionError(p.stderr)
    frames = []
    remaining = p.stdout
    while remaining:
        size = struct.unpack('>I', remaining[:4])[0]
        frames.append(json.loads(remaining[4:4+size]))
        remaining = remaining[4+size:]
    assert all(f['id'] == 7 and f['version'] == PROTOCOL for f in frames)
    assert [f['stage'] for f in frames] == (
        ['preliminary', 'final'] if kind in ('complete', 'complete-dynamic') else ['final']
    )
    return frames[-1]
class Completion(unittest.TestCase):
    def setUp(self):self.temp=tempfile.TemporaryDirectory();self.root=pathlib.Path(self.temp.name)
    def tearDown(self):self.temp.cleanup()
    def test_bytes_and_quoting(self):
        name=b"a space'quote";fd=os.open(os.fsencode(self.root)+b'/'+name,os.O_CREAT|os.O_WRONLY,0o600);os.close(fd)
        result=request(self.root,b'cat a')['candidates'];self.assertTrue(result)
        self.assertEqual(bytes(result[0]['insert']),b"'a space'\\''quote'")
    @unittest.skipIf(os.uname().sysname == 'Darwin', 'APFS rejects non-UTF-8 filenames; raw byte quoting is covered by Rust tests')
    def test_non_utf8_filename(self):
        name=b'a space\xff';fd=os.open(os.fsencode(self.root)+b'/'+name,os.O_CREAT|os.O_WRONLY,0o600);os.close(fd)
        result=request(self.root,b'cat a')['candidates'];self.assertEqual(bytes(result[0]['insert']),b"'"+name+b"'")
    def test_shell_context(self):
        self.assertEqual(request(self.root,b'echo x | custom')['candidates'][0]['label'],'custom-func')
        self.assertEqual(request(self.root,b'echo $F')['candidates'][0]['label'],'$FOO')
        self.assertFalse(request(self.root,b'echo x # custom')['candidates'])
    def test_git_and_cargo_static(self):
        self.assertIn('switch',[c['label'] for c in request(self.root,b'git sw')['candidates']])
        self.assertIn('--release',[c['label'] for c in request(self.root,b'cargo build --re')['candidates']])
    def test_large_directory_candidate_limit_and_narrow_prefix(self):
        for i in range(5000):
            (self.root/('entry-%04d' % i)).touch()
        candidates = request(self.root, b'cat entry-')['candidates']
        self.assertEqual(len(candidates), 500)
        self.assertEqual(candidates[0]['label'], 'entry-0000')
        self.assertEqual(candidates[-1]['label'], 'entry-0499')
        candidates = request(self.root, b'cat entry-4999')['candidates']
        self.assertEqual([c['label'] for c in candidates], ['entry-4999'])
    def test_ssh_config(self):
        (self.root/'.ssh').mkdir();(self.root/'.ssh/config').write_text('Host devbox *.example\n  HostName localhost\n')
        names=[c['label'] for c in request(self.root,b'ssh dev')['candidates']];self.assertIn('devbox',names)
    def test_git_directory_options(self):
        fake=self.root/'git';fake.write_text('#!/bin/sh\n[ "$1" = -C ] && [ "$2" = project ] && [ "$3" = for-each-ref ] && printf "feature-a\\n"\n');fake.chmod(0o755)
        env=dict(os.environ,PATH=str(self.root))
        names=[c['label'] for c in request(self.root,b'git -C project switch fe',env=env)['candidates']];self.assertIn('feature-a',names)
    def fake(self, name, text):
        executable=self.root/name
        executable.write_text('#!/bin/sh\n'+text);executable.chmod(0o755)
        return dict(os.environ, PATH=str(self.root))
    def test_cargo_metadata(self):
        data=json.dumps({'packages':[{'name':'demo-package','features':{'fast':[]},'targets':[{'name':'demo-bin','kind':['bin']},{'name':'library','kind':['lib']}]}]})
        env=self.fake('cargo', "[ \"$*\" = 'metadata --no-deps --offline --format-version 1' ] || exit 1\nprintf '%s\\n' '"+data+"'\n")
        for line,expected in [(b'cargo build -p de','demo-package'),(b'cargo run --bin de','demo-bin'),(b'cargo build --features fa','fast')]:
            with self.subTest(line=line): self.assertIn(expected,[c['label'] for c in request(self.root,line,env=env)['candidates']])
    def test_rustup_and_brew(self):
        env=self.fake('rustup', 'case "$*" in\n"target list") printf "aarch64-apple-darwin (installed)\\n";;\n"component list") printf "rust-src (installed)\\n";;\n"toolchain list") printf "stable-aarch64-apple-darwin (default)\\n";;\nesac\n')
        for line,expected in [(b'rustup target add aar','aarch64-apple-darwin'),(b'rustup component add rust','rust-src'),(b'rustup default sta','stable-aarch64-apple-darwin')]:
            with self.subTest(line=line): self.assertIn(expected,[c['label'] for c in request(self.root,line,env=env)['candidates']])
        env=self.fake('brew', '[ "$*" = "list --formula -1" ] && printf "ripgrep\\n"\n')
        self.assertIn('ripgrep',[c['label'] for c in request(self.root,b'brew uninstall rip',env=env)['candidates']])
    def test_tilde_and_heredoc(self):
        (self.root/'space dir').mkdir()
        result=request(self.root,b'cd ~/spa')['candidates']
        self.assertEqual(bytes(result[0]['insert']),b"~/'space dir/'")
        self.assertFalse(request(self.root,b'cat <<EOF\ncustom')['candidates'])
    def test_input_is_never_evaluated(self):
        marker=self.root/'MUST_NOT_EXIST'
        request(self.root, b'cat $(touch '+os.fsencode(marker)+b')')
        self.assertFalse(marker.exists())
if __name__=='__main__':unittest.main()
