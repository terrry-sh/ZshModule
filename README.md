# rzsh: Zsh syntax, a Rust editor

A single executable that keeps Zsh 5.9.3's parser, execution, history and job
control, and links the Rust editor and native modules into the shell. It provides Fish-style editing,
prompt presets, literal abbreviations, suggestions, lexical highlighting and
a searchable completion menu. Apple Silicon macOS is the first validation target.

This is an experimental shell. The implementation and remaining
acceptance gates are recorded in [the milestones](docs/MILESTONES.md); the
architecture and compatibility decisions are in [the design](docs/DESIGN.md).
Feature scope is in the [roadmap](docs/FEATURE_MILESTONES.md), with implemented
interfaces and limits in the [feature guide](docs/FEATURES.md).
The [next delivery plan](docs/NEXT_MILESTONES.md) orders upcoming feature slices
alongside the remaining release-validation work.

## Build and run

For a copy-and-paste walkthrough from building to screenshots and visual review,
see [Build, run and collect terminal acceptance](docs/BUILD_AND_ACCEPTANCE.md).

Requires Rust/Cargo (edition 2024), a C toolchain, Make, Git, Python 3,
Autoconf and tar. On macOS, use Clang and the macOS SDK; Homebrew can supply
Autoconf and `just` with `brew install autoconf just`.
Cargo dependencies are pinned in `Cargo.lock`.

```sh
git submodule update --init --recursive
just build
./target/debug/rzsh doctor
just dev
just release
./target/release/rzsh --version
```

Copy **`target/release/rzsh`** by itself to a compatible machine. The editor,
worker mode, startup profile and example settings are embedded. `just deps`
shows system libraries. `just modules` lists the configured native modules.
`zmodload` activates built-ins only; there is no external module search.
The upstream shell-function collection is not embedded.

Without `just`, run `RZSH_BUILD_PROFILE=release bash scripts/build.sh`.
The default build uses built-in capabilities for xterm-compatible terminals
and needs no ncurses or terminfo. Use `RZSH_TERMINAL=system just release` to
build against the system terminal library.
`target/bin/rzsh` points to the most recent build. Nothing is installed.
See [the build and upgrade guide](docs/STATIC_BUILD.md) for the Rust/C boundary.

`./target/bin/rzsh --stock` starts the matching bundled Zsh with stock ZLE and
`-f`. Rust mode uses an independent profile; it does not automatically load your
existing `.zshrc`, ZLE widgets, Oh My Zsh, completion functions or prompt framework.
Editor selection lasts for the process lifetime; hot unloading is refused.
Noninteractive commands continue to use Zsh without loading the editor.

## Configuration

Defaults work without a configuration file. Create an example explicitly:

```sh
./target/bin/rzsh init
```

This creates `$XDG_CONFIG_HOME/rzsh/config.toml` (default
`~/.config/rzsh/config.toml`) without overwriting an existing file. The
[example](examples/config.toml) shows themes, feature switches, abbreviations and
supported binding overrides. `rzsh-config reload` validates changes and keeps
the last good configuration on failure. `rzsh-config show` prints active settings.

Run `./target/bin/rzsh configure` (or `rzsh configure` from a bundle) to open
the local [prompt gallery](docs/PROMPT.md#prompt-gallery). Choose from 12
single-line and six two-line designs, preview success and failure, and adjust
the colors, symbols and modules on either side. The page loads your current
settings or the defaults if there is no file. **Save to current config**
validates and updates `config.toml`
while keeping unrelated settings. Press Ctrl-C in the terminal when done, then
run `rzsh-config reload` in each open rzsh session.

The configurator listens only on loopback and stops after 30 minutes of
inactivity. `rzsh configure --print-path` prints the path to a standalone
page that starts from defaults and supports **Copy TOML** without running a
server. The workflow is inspired by
[fish_config](https://fishshell.com/docs/current/cmds/fish_config.html).

Optional shell setup goes in `init.zsh` beside `config.toml`. It uses ordinary
Zsh syntax and can call `abbr`. Zsh history lives in
`$XDG_STATE_HOME/rzsh/history` (default `~/.local/state/rzsh/history`); optional
command fingerprints and directories provide suggestion affinity. Zsh remains
the source of history. `RZSH_CONFIG_DIR` and `RZSH_STATE_DIR` override these paths.

```zsh
abbr add gs 'git status'
abbr add gc "git commit -m '{{cursor}}'"
abbr add C '--color=always' --anywhere
abbr list
abbr save gs
abbr erase C
```

`abbr add`/`erase` are session-local. `abbr save NAME` persists an entry in
`abbreviations.toml`; `abbr remove-saved NAME` removes a saved entry. Precedence is
main config, saved definitions, then init/session changes.
Space or Enter expands a literal abbreviation;
Ctrl-Space inserts a space without expansion. Quotes, comments, heredoc bodies
and pasted text suppress expansion. A cursor template stays editable on Enter.
Expansion is undoable and expanded commands enter Zsh history.

## Editing

| Keys | Behavior |
|---|---|
| Left / Right, Ctrl-B / Ctrl-F | Move; Right/Ctrl-F accepts a suggestion at the end |
| Alt-B / Alt-F | Move by word; Alt-F accepts one suggested word |
| Home / End, Ctrl-A / Ctrl-E | Line boundaries; Ctrl-E also accepts a visible suggestion |
| Backspace / Delete | Delete a grapheme |
| Up / Down, Ctrl-P / Ctrl-N | Move by logical line, retaining display column across short lines; then history |
| Ctrl-R | Search history; repeat for older matches; Enter selects for editing |
| Alt-X | Search and invoke editor actions; `rzsh-config bindings` lists effective keys |
| Alt-I | Inspect input with Zsh's parser; edits clear the diagnostic |
| Ctrl-U / Ctrl-K / Ctrl-W, Ctrl-Y | Kill before/after cursor or previous word; yank |
| Ctrl-_ or Ctrl-Z / Alt-/ | Undo / redo in the editor |
| Tab / Shift-Tab | Open completions (Shift-Tab starts with search open) or cycle candidates |
| Page Up / Page Down, Ctrl-S | Page through completions or toggle explicit search; typing also filters |
| Enter / Right in menu | Insert selected completion; press Enter again to execute |
| Escape / Ctrl-G | Dismiss menu/history search or cancel pending completion |
| Alt-Enter | Insert a newline; Enter also continues incomplete Zsh syntax |
| Alt-E | Edit through `$VISUAL` or `$EDITOR` (default `vi`) |
| Ctrl-L / Ctrl-C / Ctrl-D | Redraw / cancel / exit on an empty buffer |

Inside history search, Alt-F toggles substring/fuzzy matching, Alt-D toggles the
directory filter, and Alt-N/P scroll the preview. Escape restores the exact draft.

Multiline movement ignores soft wraps and preserves its preferred input column
across resize. Horizontal movement or editing resets it. Alt-X also offers
`previous-line`/`next-line`, which stop at the first/last line without recalling
history; these actions have no default bindings.

Whole logical-line edits are available through Alt-X, with no default keys:
`duplicate-line`, `move-line-up`, `move-line-down`, `insert-line-above` and
`insert-line-below`. Each edit is one undo step and never submits input.
See [cursor and newline rules](docs/FEATURES.md#f8b-atomic-logical-line-operations).

Bracketed paste is inserted as one undoable edit and never automatically
executed. CRLF and CR are normalized to newlines; pastes above 1 MiB are
discarded. Ordinary programs still receive normal terminal modes and job-control
keys: Ctrl-Z suspends a running job, and `fg` resumes it.

The prompt shows directory, Git branch/tracked changes, nonzero exit status,
commands taking at least one second, root and SSH indicators. Set `prompt` to
`"classic"` (default, two rows), `"compact"` (inline where space allows), or
`"plain"` (two rows without prompt color). Classic and Compact use light/dark
accents and a red marker after failure. `ascii = true` uses `>`. Wide input wraps;
long prompt headers and menu descriptions are clipped to the terminal width.

For a development prompt, set these top-level keys in `config.toml` and run
`rzsh-config reload`:

```toml
prompt_modules = ["directory", "git_detailed", "git_state", "python", "rust", "root", "ssh", "status"]
prompt_right = ["aws", "aws_expiration", "kubernetes", "jobs", "duration", "time"]
prompt_timeout_ms = 1000
prompt_styles.git_detailed = { color = "green", symbol = "git" }
prompt_styles.aws = { color = "#f5ad42", format = "[{value}]" }
```

Each list sets display order. Add `git_metrics`, `rust_toolchain`, `package`,
`nodejs`, `go`, `docker`, `sudo`, `shlvl`, `battery` or `os` on either side.
Git, tool versions and cloud context lookups update independently while you type.
See [prompt modules](docs/PROMPT.md) for detection, Git symbols, timeouts and
how to add a background module. The [Starship comparison](docs/STARSHIP_COMPARISON.md)
maps the full module catalog to rzsh and suggests what to support next.

`rzsh-probe --json 'echo )'` exposes parse diagnostics for development tools.
Highlighting underlines unfinished simple quotes, clearly missing literal
commands, and clearly invalid literal redirection targets on the primary
prompt. Use `Alt-I` for a Zsh parser diagnostic on more complex drafts.

Completion uses shell command/variable names, executable PATH entries, files,
Git refs/remotes/paths, Cargo metadata, rustup lists, installed Homebrew formulae,
SSH aliases/known hosts, and Docker commands, flags, and resource names for
container, image, network, and volume inspection. `npm run` completes scripts
from the nearest `package.json` or a selected workspace without running npm.
`make` completes literal Makefile targets without running make. A bounded
750 ms cache accelerates repeated requests.
Use Alt-X → `complete-refresh` to bypass cached candidates for the current input
(dismiss an open completion menu first). It has no default binding.
It runs explicit provider commands in a separate
worker with a one-second deadline. It never evaluates the command being edited.
Providers are an initial subset, not the full Fish completion collection.

Set `completion_auto_insert = true` for Fish-style Tab: insert one match or
extend a safe shared prefix before opening the pager. Shift-Tab opens search
without changing the draft. The default is menu-first.

Disable selected built-ins in `config.toml`, for example:

```toml
disabled_completion_providers = ["brew", "ssh"]
```

IDs are `git`, `cargo`, `rustup`, `brew`, `ssh`, `docker`, `npm`, `make`, `cmake`,
`rg`, `go`, `curl`, `tar`, `jq`, `kubectl`, `python` (also `python3`), `rustc`, `grep`,
`uv`, `pytest`, `find`, `rsync`
(all enabled by default).
This applies to completion and provider suggestions, not Git prompt status or
commands you execute. Shell/files remain available under the existing context
rules. `rzsh-config help` lists effective states; reload with `rzsh-config reload`.
The worker is another process running the same executable with protocol 3.
Add `[[completion_rules]]` for custom flags, option values and positional
candidates. See the [rule format](docs/FEATURES.md#user-defined-completion-rules).

Option names and value roles share a schema for Git/Cargo/SSH. The latest
F6c slice adds scoped Git restore/rebase/branch flags and preserves literal
`=value` suffixes when completing an option name. See the
[supported subset](docs/FEATURES.md#f6c-shared-option-name-schema--first-slice).
Cargo completion also suppresses features already present in other literal
comma-list components, retaining the component being edited. SSH alias discovery
uses a selected literal `-F` file with bounded Includes; see the
[path-resolution rules](docs/FEATURES.md#f6c-literal-ssh--f-discovery).

Recent-directory recording is opt-in:

```toml
record_directories = true
```

At an empty primary prompt, use Alt-X → `recent-directory` to search recorded
visits. Enter stages `builtin cd -- <quoted path>`; a second Enter executes it.
Escape cancels. There is no default binding. Use `rzsh-config directories list`
to inspect the separate store, or `rzsh-config directories clear` to clear it.
See [F7a's scope and privacy rules](docs/FEATURES.md#f7a-recent-directories).

To insert a recorded directory into an existing literal argument, use Alt-X →
`recent-directory-insert`. Selection replaces that whole token with a quoted
path, preserving surrounding command bytes; it does not execute anything.
Escape/Ctrl-G cancels, and one Undo restores the original draft and cursor.
There is no default key; see [the supported contexts](docs/FEATURES.md#f7b-insert-a-recent-directory-argument).

## Development and validation

```sh
python3 -m venv target/test-venv
target/test-venv/bin/python -m pip install -r tests/requirements.txt
bash scripts/test.sh
python3 scripts/fresh_build.py          # isolated debug + release builds and integration
bash scripts/integration.sh             # integration only, using the existing build
bash scripts/integration.sh scenario_test # screen and input/output scenarios
python3 scripts/bench.py --samples 30   # after a release build
python3 scripts/bench.py --samples 30 --history-count 10000
python3 scripts/bench.py --samples 30 --history-count 10000 --buffer-bytes 65536 --directory-count 5000
target/test-venv/bin/python scripts/multiline_bench.py --samples 30
just asan                               # native AddressSanitizer parser tests
just compare                            # differential checks against upstream
just upstream                           # Zsh's own test scripts
```

The suite checks Rust formatting/lints/unit tests, the original native module,
parse-only classification, PTY interaction, lifecycle failures and completion
fixtures. The [integration harness](docs/INTEGRATION_TESTS.md) also checks rendered
screen cells/cursors and exact command streams/status, and saves failure artifacts
under `target/test-artifacts/`. APFS rejects non-UTF-8 filenames; that filesystem
test is skipped on macOS, while Rust byte quoting and PTY byte preservation are tested.

The fresh-build runner includes current nonignored source changes, excludes existing
outputs, and retains source identity, tool versions, phase logs and failure artifacts
under `target/fresh-build/`. It does not modify the existing bundle or personal shell
configuration. See [fresh-build validation](docs/INTEGRATION_TESTS.md#fresh-build-validation).

For a local, source-independent M8a archive (no publishing or installation):

```sh
target/test-venv/bin/python scripts/package_bundle.py
```

This builds an isolated release snapshot, writes a complete source/build/file-hash
manifest and tests extraction/move with the source/build tree hidden. The runtime
requires separately installed Python 3.9+ and arm64 macOS at the manifest's minimum
version. See [local bundles, prerequisites and licensing limits](docs/BUNDLES.md).

M8b's explicit manager stages owned versioned bundles and supports rollback,
recovery and safe removal. It requires `--home`; development tests use disposable
homes only. See [management scope and limitations](docs/BUNDLES.md#m8b-explicit-versioned-management-local-validation)
before running it. Nothing is installed automatically by build/package commands.

For actual Ghostty/Kitty windows, the [guided terminal runner](docs/REAL_TERMINALS.md)
provides isolated fixtures, keyboard/paste/resize instructions, automatic result
checks and explicit screenshot review. GUI acceptance remains separate from PTY tests.
Use `prepare --launcher /absolute/disposable-home/.local/bin/rzsh` to select a
managed entry explicitly; the runner records its full bundle ID and checks the
actual shell identity while keeping HOME/config/history isolated.

| Location | Responsibility |
|---|---|
| `vendor/zsh/` | Upstream Zsh submodule pinned to `zsh-5.9.3` |
| `patches/` | Static linking, startup, editor/parse-only hooks and spelling adapter |
| `native/editor.c` | Zsh allocation/metafication, module lifecycle, host callbacks |
| `crates/rzsh-core/` | Buffer, terminal, editor, syntax context, config, providers |
| `src/bridge.rs`, `src/worker.rs`, `src/startup.rs` | Rust ABI boundary, worker mode and CLI |
| `profile/`, `scripts/`, `tests/` | Isolated startup, reproducible build and validation |

`target/build-info.json` records the upstream revision, patch/build-script
identity, Rust profile and worker protocol. The build archives the pinned
submodule into `target/zsh/<identity>/` and applies local patches there; it does
not modify upstream files. Uncommitted changes inside the submodule are ignored.
