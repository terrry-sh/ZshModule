# Development prompts

Set `prompt_modules` at the top level of `config.toml`, or use `rzsh configure`
to preview and save your settings. Run `rzsh-config reload` to
apply it and `rzsh-config show` to check the active configuration.

```toml
prompt = "classic"
prompt_modules = [
  "directory", "git_detailed", "git_state", "python", "rust", "root", "ssh", "status",
]
prompt_right = ["aws", "aws_expiration", "kubernetes", "jobs", "duration", "time"]
prompt_timeout_ms = 1000
prompt_marker = "❯"
prompt_styles.git_detailed = { color = "green", symbol = "git" }
prompt_styles.aws = { color = "#f5ad42", format = "[{value}]" }
aws_profile_aliases = { development = "dev" }
```

For example, in a mixed Python/Rust project:

```text
~/api  git feature +2 ~1  REBASE 2/5  py 3.13 (api)  rust 1.88.0       [dev@eu-west-1]  42m  14:30:05
❯
```

Modules appear in list order, skipping empty results. Omitting a module disables
its lookup; two empty lists give a marker alone. The default left list is
`["directory", "git", "root", "ssh", "status", "duration"]`; the right is empty.
Each module can appear once across both sides. Choose `git` or `git_detailed`;
`git_state` and `git_metrics` can accompany either. Unknown
names, duplicates and invalid timeouts fail reload and preserve the last good
configuration. Completion provider settings are independent.

`classic` and `plain` put a nonempty header above the input; `plain` omits prompt
color. `compact` puts it inline when there is room, so the input can move as
results arrive. In compact mode the right prompt disappears when it would
collide with input, a suggestion or wrapping. On separate rows both sides can
clip from the left. Put important context near the end of each list.

## Prompt gallery

Run `rzsh configure` to compare live examples. Filter by **Single line** for
compact layouts or **Two lines** for a separate header. Select a card to load its
settings, then customize the layout or individual modules. **Reset** restores
the selected design. The **Failed command** switch only affects the preview.
Changing designs keeps the editor preferences and timeout.

| Single line | Best for |
|---|---|
| Relay | Compact blue directory and lime branch blocks |
| Linen | Light inline prompt with a copper lambda |
| Graphite | Understated gray inline prompt with a dollar marker |
| Ember | Detailed Git changes in warm brackets and elapsed time on the right |
| Seaglass | Mint directory badge with the Git branch on the right |
| Blink | Just a double chevron and a clock unless a command fails |
| Circuit | Node.js version badge with the Git branch on the right |
| Blueprint | Blue path brackets, Go version and elapsed time |
| Iris | Lavender path and pink Python environment |
| Fieldnote | Job count and battery level on the right |
| Beacon | SSH and root badges with the operating system on the right |
| Punch | Bold magenta Git branch before the path |

| Two lines | Best for |
|---|---|
| Classic | Default two-line prompt with Git summary |
| Aurora | Mint connected lines, lavender Git details and a clock |
| Petal | Light pink, lilac and teal blocks with Python context |
| Forge | Rust version, Git operations and warm amber accents |
| Harbor | AWS profile, session expiry and Kubernetes on the right |
| Tidepool | Light connected lines, Node.js and a clock |

**Save to current config** writes the prompt, theme, timeout, suggestions,
highlighting and completions to your active `config.toml`. It creates the file
if needed and preserves other settings such as keybindings and abbreviations.
If the file changes while you edit, refresh the page to load those changes
before saving. Press Ctrl-C to stop the local server, then run `rzsh-config reload`.

For manual edits, **Copy TOML** exports ordinary settings, not new `prompt`
names. Replace prior prompt settings (including old `prompt_styles` entries)
with the copied TOML before the first table. The terminal controls its own
background, font and glyph widths. Choose a design that matches your terminal's
light or dark background. Only modules with data appear in the shell.

## Symbols, formats and colors

Set `prompt_marker` to replace the primary input marker and `prompt_marker_color`
for its success color. Failure still uses red in colored layouts. Otherwise
`ascii = true` selects `>` instead of `❯`. Configure modules with inline
tables as above or use ordinary TOML sections after all top-level settings:

```toml
[prompt_styles.kubernetes]
symbol = "K"
color = "magenta"
format = "[{symbol}:{value}]" # [K:dev/payments]
```

`{text}` is the original label, `{value}` removes a standard prefix such as
`py`, `aws`, `k8s`, `docker`, `jobs` or `exit`, and `{symbol}` is the custom
symbol or that prefix. Without `format`, a symbol and value are separated by
one space. `symbol = ""` removes the prefix. `{{` and `}}` give literal braces.
Values are substituted once; no shell expressions are run. An absent module
never prints a symbol or surrounding punctuation. Use `black`, `red`, `green`,
`yellow`, `blue`, `magenta`, `cyan`, `white` or `#RRGGBB` for `color`,
`background` and `prompt_marker_color`. To make a color block, use
`background = "#92baff"`, `color = "#131c35"` and `format = " {value} "`.
The spaces inside the format provide padding. `plain` suppresses
prompt colors. Markers and symbols allow 64 bytes, formats 256; control
characters, unrecognized fields and invalid colors fail validation.

## Compared with Starship

See the [Starship comparison and feature shortlist](STARSHIP_COMPARISON.md)
for the full module inventory, gaps within existing modules and options for
extending the prompt. The rzsh settings above are native to the Rust editor.
They do not require a Starship installation or interpret `starship.toml`.

## What appears and when

- `directory` abbreviates the home directory as `~`. `root` checks the effective
  user ID; `ssh` checks `SSH_CONNECTION`. `status` shows nonzero exit codes and
  `duration` shows commands lasting at least one second.
- `git` runs `git status --porcelain=v2 --branch --untracked-files=no`. `*`
  means tracked changes; `+A -B` means commits ahead/behind the upstream.
  `git_detailed` uses `--untracked-files=normal` and shows `+` staged, `~`
  unstaged, `?` untracked and `!` conflicted counts. A file changed in both
  the index and worktree counts in both columns. Git may group an untracked
  directory into one entry. Divergence is in brackets; detached HEAD uses
  `@` and seven commit digits. `stash:N` uses Git's `--show-stash`.
  Neither variant runs `git fetch`.
- `git_state` looks in the worktree-specific Git directory for `REBASE`
  or `AM` (with progress when available), `MERGE`, `CHERRY-PICK`, `REVERT`
  and `BISECT`. `git_metrics` shows tracked line changes against HEAD, e.g.
  `lines +12 -4`, using `git diff --numstat` with external diffs and text
  conversion disabled. Binary changes, untracked files and zero counts on
  both sides don't contribute. An unborn HEAD has no metrics.
- `python` immediately shows the basename of `VIRTUAL_ENV`, falling back to
  `CONDA_DEFAULT_ENV` then `PYENV_VERSION`. For `.venv` and `venv` paths the
  parent name distinguishes projects. With an environment or a detected project it
  tries `python --version` then `python3 --version` on PATH.
- `rust_toolchain` uses `RUSTUP_TOOLCHAIN` or `rustup show active-toolchain`
  in a detected Rust project. `rust` independently shows the compiler version.
- `package` displays the first static name and version in `Cargo.toml`
  (`[package]`), `pyproject.toml` (`[project]` or `[tool.poetry]`) or
  `package.json`. Each file is limited to 256 KiB. It never runs a build.
- `aws` shows the first nonempty `AWS_PROFILE`, `AWS_DEFAULT_PROFILE` or
  `AWS_VAULT` (then `AWS_SSO_PROFILE`, `AWSUME_PROFILE`, `AWSU_PROFILE`),
  and `AWS_REGION` or `AWS_DEFAULT_REGION`, in that order. With a
  profile but no region it looks for a literal `region` under `[profile NAME]`
  (or `[default]` for `default`) in `AWS_CONFIG_FILE` or `~/.aws/config`
  (UTF-8, up to 64 KiB). This is a context label, not verification of the active
  account. The module never reads the credentials file, executes a credential
  process or calls the AWS CLI or a network service. Set `aws_profile_aliases`
  and `aws_region_aliases` to shorten labels without changing the lookup.
- `aws_expiration` counts down `AWS_CREDENTIAL_EXPIRATION`,
  `AWS_SESSION_EXPIRATION` or `AWSUME_EXPIRATION` (Unix seconds or ISO time
  ending in `Z` or `+00:00`), then shows `expired`.
- `kubernetes` reads the selected context and optional namespace with a
  targeted local `kubectl config view --minify` query. `docker` shows
  `DOCKER_CONTEXT`, a literal `host` indicator for `DOCKER_HOST` (the URL
  is not printed), or `docker context show`. No cluster or daemon query is
  needed.
- `jobs` counts visible running or stopped Zsh jobs, once per pipeline; it
  hides at zero. `shlvl` shows the exported shell nesting level. `sudo` appears
  if `sudo -n -N -v` succeeds without prompting or updating a timestamp.
  This also includes passwordless authorization; older sudo without `-N`
  yields no indicator.
- `os` shows the platform. `battery` uses macOS `pmset -g batt` or Linux
  power-supply sysfs, with a `+` while charging. `time` displays local
  `HH:MM:SS`. Time, jobs and AWS expiry refresh while editing, once per
  second; other values are taken at each new primary prompt.

Language probes check named files in the current directory and look at up to
512 entries for matching source extensions. They do not walk parent directories.
Only a matching context starts the tool.

| Module | Named files | Extensions | Version command |
|---|---|---|---|
| `python` | `.python-version`, `pyproject.toml`, `requirements.txt`, `Pipfile`, `setup.py`, `tox.ini`, `uv.lock` | `py`, `ipynb` | See above |
| `rust` | `Cargo.toml`, `rust-toolchain`, `rust-toolchain.toml` | `rs` | `RUSTUP_AUTO_INSTALL=0 rustc --version` |
| `nodejs` | `package.json`, `.nvmrc`, `.node-version` | `js`, `ts`, `mjs`, `cjs` | `node --version` |
| `go` | `go.mod`, `go.work` | `go` | `GOTOOLCHAIN=local go version` |

## Adding an asynchronous module

The editor owns a `Prompt` for each primary input session. Local values are
available immediately. Each configured probe gets its own process group and
deadline (`prompt_timeout_ms`, 1–5000 ms, default 1000). A timeout, missing
tool or invalid result leaves that slot's local value or nothing. The other
modules, Tab, suggestions and highlighting continue independently. Work is
refreshed at each new prompt, never on each keystroke.

In [`prompt.rs`](../crates/rzsh-core/src/prompt.rs), add a `Module` variant
and register a fixed request kind and `fn(&Path) -> String` in `PROBES`.
For example, the Go registration is `(Module::Go, "prompt-go", go)`. The same
table schedules and dispatches the lookup. Put project detection, file reads
and bounded subprocess calls in that function; return an empty string when
inapplicable. Use `Prompt::new` only for an optional immediate label from shell
or environment data. The common client handles timeouts, cancellation and
reply validation; the editor sanitizes the label and redraws in list order.
No new event-loop branch, shell hook or async runtime is needed.
