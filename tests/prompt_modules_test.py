"""Development prompt probes through real worker groups and the PTY renderer."""
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
import unittest

from support.session import Session
from worker_test import request


class PromptModules(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='rzsh-prompt-')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.env = {'PATH': str(self.root) + ':/usr/bin:/bin'}

    def tool(self, name, body):
        path = self.root / name
        path.write_text('#!/bin/sh\nset -eu\n' + body + '\n')
        path.chmod(0o755)

    def header(self, shell, text):
        shell.expect_screen(lambda s: s.cursor.y > 0 and
                            s.display[s.cursor.y - 1].rstrip().endswith(text), text)

    def test_detect_before_version_and_bound_output(self):
        cases = [
            ('python', 'python3', 'pyproject.toml', '--version', 'Python 3.13.0', 'py 3.13.0'),
            ('rust', 'rustc', 'src.rs', '--version', 'rustc 1.88.0-nightly (test)', 'rust 1.88.0-nightly'),
            ('nodejs', 'node', 'package.json', '--version', 'v22.5.0', 'node 22.5.0'),
            ('go', 'go', 'go.mod', 'version', 'go version go1.24.1 darwin/arm64', 'go 1.24.1'),
        ]
        env = {'PATH': str(self.root)}
        for module, tool, marker, args, version, expected in cases:
            with self.subTest(module=module):
                kind = 'prompt-' + module
                self.tool(tool, f'[ "$*" = "{args}" ]\n: >called\nprintf "%s\\n" "{version}"')
                self.assertEqual(request(self.root, b'', kind, env=env)['text'], '')
                self.assertFalse((self.root / 'called').exists())
                (self.root / marker).touch()
                self.assertEqual(request(self.root, b'', kind, env=env)['text'], expected)
                (self.root / 'called').unlink()
                (self.root / marker).unlink()
        (self.root / 'Cargo.toml').touch()
        self.tool('rustc', 'printf "rustc 1.2.3 %05000d" 0')
        self.assertEqual(request(self.root, b'', 'prompt-rust', env=env)['text'], '')

    def test_slow_git_does_not_serialize_other_modules_or_tab(self):
        gate = self.root / 'gate'
        os.mkfifo(gate)
        fd = os.open(gate, os.O_RDWR | os.O_NONBLOCK)
        self.addCleanup(os.close, fd)
        self.tool('git', f'''[ "$*" = "status --porcelain=v2 --branch --untracked-files=normal --show-stash" ]
[ "$GIT_OPTIONAL_LOCKS" = 0 ]
: >started
read -r ready < {shlex.quote(str(gate))}
printf '# branch.head topic\\n1 MM file\\n? new\\n'
''')
        self.tool('rustc', 'echo "rustc 1.88.0 (test)"')
        self.tool('python', 'echo "Python 3.13.0"')
        config = ('suggestions=false\nprompt_timeout_ms=5000\n'
                  'prompt_modules=["directory","git_detailed","rust","python","aws"]\n')
        env = dict(self.env, VIRTUAL_ENV='/example/demo', AWS_PROFILE='dev',
                   AWS_REGION='eu-west-1', AWS_DEFAULT_REGION='ignored')
        with Session(self.id(), config=config, columns=200, env_override=env,
                     init=': >Cargo.toml; : >only-target') as shell:
            shell.wait(lambda: (shell.cwd / 'started').exists(), 'Git waiting on FIFO')
            tail = 'rust 1.88.0  py 3.13.0 (demo)  aws dev@eu-west-1'
            self.header(shell, tail)
            shell.type('cat only-t')
            shell.press('Tab')
            shell.expect_screen(lambda s: any('only-target' in row for row in s.display),
                                'file completion before Git is released')
            os.write(fd, b'go\n')
            self.header(shell, 'topic +1 ~1 ?1  ' + tail)
            shell.expect_input('cat only-t')
            shell.press('Enter')
            shell.expect_input('cat only-target ')
            self.assertEqual(len(shell.events), 1)

    def test_timeout_keeps_local_context_and_retires_child(self):
        self.tool('python', 'echo $$ > python.pid\nexec /bin/sleep 30')
        self.tool('aws', ': > aws-was-run')
        config = 'prompt_modules=["python","aws"]\nprompt_timeout_ms=400\nsuggestions=false\n'
        env = dict(self.env, VIRTUAL_ENV='/env/fast', AWS_PROFILE='qa',
                   AWS_CONFIG_FILE='aws-config', AWS_SECRET_ACCESS_KEY='PRIVATE_SENTINEL')
        init = """printf '[profile qa]\\nregion = us-west-2\\ncredential_process = aws\\n' > aws-config"""
        with Session(self.id(), config=config, init=init, env_override=env) as shell:
            self.header(shell, 'py (fast)  aws qa@us-west-2')
            pid_file = shell.cwd / 'python.pid'
            shell.wait(lambda: pid_file.exists() and pid_file.read_text().strip(), 'Python probe')
            pid = int(pid_file.read_text())
            shell.type('draft')
            shell.wait(lambda: all(row['pid'] != pid for row in shell.processes.refresh()),
                       'timed out probe killed', timeout=2)
            shell.expect_input('draft')
            self.header(shell, 'py (fast)  aws qa@us-west-2')
            self.assertFalse((shell.cwd / 'aws-was-run').exists())
            self.assertNotIn(b'PRIVATE_SENTINEL', shell.raw)

    def test_reload_disables_probes_and_escapes_environment(self):
        self.tool('git', 'echo "# branch.head before"')
        with Session(self.id(), env_override=dict(self.env, AWS_PROFILE='qa\x1b[2J',
                                                   AWS_REGION='us-west-1')) as shell:
            self.header(shell, 'before')
            path = shell.root / 'config/rzsh/config.toml'
            path.write_text('prompt_modules=["aws"]\n')
            shell.type('rzsh-config reload')
            shell.check_result(shell.submit())
            self.header(shell, r'aws qa\x1b[2J@us-west-1')
            self.assertNotIn(b'qa\x1b[2J', shell.raw)
            path.write_text('prompt_modules=["unknown"]\n')
            shell.type('rzsh-config reload')
            shell.check_result(shell.submit(), status=1)
            self.header(shell, r'aws qa\x1b[2J@us-west-1')

    def test_git_operations_metrics_and_stash_in_linked_worktree(self):
        def git(path, *args):
            return subprocess.check_output(['git', '-C', str(path), '-c', 'user.name=Test',
                                            '-c', 'user.email=test@example.org', *args],
                                           env=dict(self.env, HOME=str(self.root)), text=True).strip()
        repo = self.root / 'repo'
        repo.mkdir()
        git(repo, 'init', '-q')
        (repo / 'file').write_text('before\n')
        git(repo, 'add', 'file')
        git(repo, 'commit', '-qm', 'first')
        work = self.root / 'linked'
        git(repo, 'worktree', 'add', '-q', '-b', 'topic', str(work))
        (work / 'file').write_text('stashed\n')
        git(work, 'stash', 'push', '-q')
        (work / 'file').write_text('one\ntwo\n')
        self.assertEqual(request(work, b'', 'git-detailed')['text'], 'topic ~1 stash:1')
        self.assertEqual(request(work, b'', 'prompt-git-metrics')['text'], 'lines +2 -1')
        gitdir = Path(git(work, 'rev-parse', '--absolute-git-dir'))
        (gitdir / 'MERGE_HEAD').touch()
        self.assertEqual(request(work, b'', 'prompt-git-state')['text'], 'MERGE')
        self.assertEqual(request(repo, b'', 'prompt-git-state')['text'], '')
        state = gitdir / 'rebase-merge'
        state.mkdir()
        (state / 'msgnum').write_text('3\n')
        (state / 'end').write_text('7\n')
        self.assertEqual(request(work, b'', 'prompt-git-state')['text'], 'REBASE 3/7')

    def test_cloud_contexts_styles_and_right_alignment(self):
        self.tool('kubectl', '''[ "$1 $2 $3 $4" = "config view --minify -o" ]
printf 'dev\\tpayments'
''')
        self.tool('docker', '[ "$*" = "context show" ]\necho desktop-linux')
        self.tool('sudo', '[ "$*" = "-n -N -v" ]')
        cfg = '''prompt_modules=["aws","aws_expiration","kubernetes","docker"]
prompt_right=["sudo","shlvl","os","time"]
aws_region_aliases = { us-west-2 = "oregon" }
aws_profile_aliases = { team = "dev" }
[prompt_styles.kubernetes]
color = "magenta"
symbol = "K"
format = "[{symbol}:{value}]"
'''
        env = dict(self.env, SHLVL='2', AWS_PROFILE='team', AWS_REGION='us-west-2',
                   AWS_CREDENTIAL_EXPIRATION='2000-01-01T00:00:00Z')
        os_name = 'macOS' if sys.platform == 'darwin' else 'Linux'
        with Session(self.id(), columns=120, config=cfg, env_override=env) as shell:
            def ready(screen):
                row = screen.display[screen.cursor.y - 1].rstrip()
                return (row.startswith('aws dev@oregon  expired  [K:dev/payments]  docker desktop-linux')
                        and re.search(r'sudo  lvl 3  ' + os_name + r'  \d\d:\d\d:\d\d$', row)
                        and len(row) == 119)
            shell.expect_screen(ready, 'styled contexts and right-aligned shell information')
            self.assertIn(b'\x1b[35m[K:dev/payments]', shell.raw)
            before = shell.screen.display[shell.screen.cursor.y - 1]
            shell.type('abc')
            shell.press('Left')
            shell.expect_screen(lambda s: ready(s) and s.display[s.cursor.y - 1] != before,
                                'clock refreshed while editing')
            shell.expect_input('abc', cursor_column=4)
            shell.resize(36, 18)
            shell.expect_screen(lambda s: re.search(r'\d\d:\d\d:\d\d $', s.display[s.cursor.y - 1]),
                                'right clock anchored after resize')
            shell.expect_input('abc', cursor_column=4)

    def test_jobs_counts_zsh_pipelines_only(self):
        cfg = 'prompt_modules=["directory","jobs","git"]\nsuggestions=false\n'
        self.tool('git', 'exec /bin/sleep 5')
        with Session(self.id(), config=cfg) as shell:
            shell.type('sleep 20 | cat &')
            shell.check_result(shell.submit())
            self.header(shell, 'jobs 1')
            shell.type('kill %1; wait %1 2>/dev/null; true')
            shell.check_result(shell.submit())
            self.header(shell, '/work')
            shell.expect_input('')

    def test_python_toolchain_package_and_environment_precedence(self):
        self.tool('python', 'echo "Python 3.12.3"')
        self.tool('rustup', '[ "$*" = "show active-toolchain" ]\necho "nightly (override)"')
        self.tool('docker', ': > docker-was-run')
        env = dict(self.env, VIRTUAL_ENV='/work/api/.venv', DOCKER_CONTEXT='local-test',
                   DOCKER_HOST='ssh://PRIVATE_SENTINEL@host')
        config = 'prompt_modules=["python","rust_toolchain","package","docker"]\n'
        init = '''printf '[package]\\nname="app"\\nversion="0.1.0"\\n' > Cargo.toml'''
        with Session(self.id(), config=config, init=init, env_override=env) as shell:
            self.header(shell, 'py 3.12.3 (api)  nightly  app v0.1.0  docker local-test')
            self.assertFalse((shell.cwd / 'docker-was-run').exists())
            self.assertNotIn(b'PRIVATE_SENTINEL', shell.raw)
