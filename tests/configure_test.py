"""Exercise Prompt Studio through the URL opened by the real launcher."""
import http.client
import json
import os
from pathlib import Path
import select
import subprocess
import tempfile
import unittest
from urllib.parse import urlsplit

from support.legacy import ROOT


FORM = '''prompt = "compact"
theme = "light"
ascii = true
suggestions = false
highlighting = true
completions = true
prompt_modules = ["directory", "git"]
prompt_right = ["time"]
prompt_timeout_ms = 789
prompt_styles.git = { color = "green", symbol = "⑂" }
'''


class Configure(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.config = self.root / 'custom dir/config.toml'
        for name in ('open', 'xdg-open'):
            opener = self.root / name
            opener.write_text('#!/bin/sh\necho "$1"\n')
            opener.chmod(0o700)
        self.env = dict(os.environ, PATH=str(self.root), RZSH_CONFIG_DIR=str(self.config.parent))
        server = subprocess.Popen([ROOT/'target/bin/rzsh', 'configure'], env=self.env,
                                  stdout=subprocess.PIPE, text=True)
        self.addCleanup(server.stdout.close)
        self.addCleanup(server.wait, timeout=5)
        self.addCleanup(server.kill)
        self.assertTrue(select.select([server.stdout], [], [], 5)[0])
        self.url = urlsplit(server.stdout.readline().strip())
        self.assertEqual(self.url.hostname, '127.0.0.1')
        self.origin = 'http://' + self.url.netloc

    def request(self, body=None, revision=0, status=200, origin=None, route=None):
        connection = http.client.HTTPConnection(self.url.netloc, timeout=5)
        try:
            if body is None:
                connection.request('GET', route or self.url.path)
            else:
                connection.request('POST', route or self.url.path, body.encode(),
                                   {'Origin': origin or self.origin, 'X-Rzsh-Revision': str(revision)})
            response = connection.getresponse()
            text = response.read().decode()
            self.assertEqual(response.status, status, text[:500])
            return text
        finally:
            connection.close()

    def load(self):
        page = self.request()
        self.assertNotIn('private-alias', page)
        return json.loads(page.split('id="session">', 1)[1].split('</script>', 1)[0])

    def test_load_merge_and_reset(self):
        self.config.parent.mkdir()
        unrelated = '''# other settings
history_match = "fuzzy"
aws_profile_aliases = { development = "private-alias" }
[[completion_rules]]
command = "deployctl"
option = "--target"
value = "staging"
[abbreviations.gs]
expansion = "git status"
[keybindings]
ctrl-e = "end-of-line"
'''
        target = self.root/'dotfile'
        target.write_text('theme = "dark" # keep comment\nprompt_marker = "</script>"\n'
                          'prompt_marker_color = "blue"\nprompt_timeout_ms = 789\n'
                          'prompt_styles.directory = { symbol = "" }\n' + unrelated)
        self.config.symlink_to(target)
        session = self.load()
        self.assertEqual(session['settings']['prompt_marker'], '</script>')
        self.assertEqual(session['settings']['prompt_timeout_ms'], 789)
        revision = self.request(FORM, session['revision'])
        self.assertTrue(self.config.is_symlink())
        saved = target.read_text()
        scalars, tables = unrelated.split('[[completion_rules]]')
        self.assertIn(scalars, saved)
        self.assertIn('[[completion_rules]]' + tables, saved)
        self.assertIn('theme = "light" # keep comment', saved)
        self.assertNotIn('prompt_marker', saved)
        self.assertNotIn('prompt_styles.directory', saved)
        self.assertEqual(self.load()['settings']['prompt_styles']['git']['symbol'], '⑂')
        self.request(FORM.split('prompt_styles')[0], revision)
        self.assertNotIn('prompt_styles', target.read_text())
        subprocess.run([ROOT/'target/bin/rzsh', '--internal-worker', '--check-config'],
                       env=self.env, check=True, timeout=5)

    def test_create_and_protect_against_stale_edits(self):
        session = self.load()
        self.assertFalse(self.config.parent.exists())
        self.request(FORM, status=403, origin='https://example.org')
        self.request(FORM, status=404, route='/')
        self.assertFalse(self.config.exists())
        revision = self.request(FORM, session['revision'])
        self.assertEqual(self.config.stat().st_mode & 0o777, 0o600)
        self.assertIn('changed', self.request(FORM, session['revision'], 400))
        self.config.write_text('ascii = true\n')
        self.assertIn('changed', self.request(FORM, revision, 400))
        self.assertEqual(self.config.read_text(), 'ascii = true\n')

    def test_invalid_and_unwritable_configs(self):
        self.config.parent.mkdir()
        self.config.write_text('prompt = "unknown"\n')
        self.assertIn('error', self.load())
        self.assertEqual(self.config.read_text(), 'prompt = "unknown"\n')
        self.config.write_text('theme = "dark"\n')
        revision = self.load()['revision']
        for invalid in (FORM.replace('green', 'nope'), FORM + 'history_match = "fuzzy"\n', 'ascii = true'):
            self.request(invalid, revision, 400)
        self.config.chmod(0o400)
        self.request(FORM, revision, 400)
        self.assertEqual(self.config.read_text(), 'theme = "dark"\n')
