# rzsh: Zsh syntax, a Rust editor

A development shell that keeps Zsh 5.9's parser, execution, history and job
control, and replaces ZLE with a Rust module. It provides Fish-style editing,
a two-line prompt, literal abbreviations, suggestions, lexical highlighting and
a searchable completion menu. Apple Silicon macOS is the first validation target.

This is an experimental development bundle. The implementation and remaining
acceptance gates are recorded in [the milestones](docs/MILESTONES.md); the
architecture and compatibility decisions are in [the design](docs/DESIGN.md).

## Build and run

Requires Rust/Cargo (edition 2024), Clang and the macOS SDK, Make, Git, Autoconf
and tar. With Homebrew, `brew install autoconf` supplies Autoconf/autoheader.
Cargo dependencies are pinned in `Cargo.lock`.

```sh
git submodule update --init --recursive
bash scripts/build.sh
./target/bin/rzsh doctor
./target/bin/rzsh
```

For an optimized build, run `RZSH_BUILD_PROFILE=release bash scripts/build.sh`.
The launcher, native module and worker always come from that selected build.
All generated files stay under `target/`. Nothing is installed system-wide and
no login shell is changed. Keep the repository at its built location, or rebuild
after moving it. Linux support in the build script is unvalidated.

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
abbr erase C
```

Builtin changes are session-local. Save persistent definitions in `config.toml`
or use `abbr add` in `init.zsh`. Space or Enter expands a literal abbreviation;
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
| Up / Down, Ctrl-P / Ctrl-N | Move through multiline input, then history |
| Ctrl-R | Search history; repeat for older matches; Enter selects for editing |
| Ctrl-U / Ctrl-K / Ctrl-W, Ctrl-Y | Kill before/after cursor or previous word; yank |
| Ctrl-_ or Ctrl-Z / Alt-/ | Undo / redo in the editor |
| Tab / Shift-Tab | Open or navigate completions; typing filters the menu |
| Enter / Right in menu | Insert selected completion; press Enter again to execute |
| Escape / Ctrl-G | Dismiss menu or history search |
| Alt-Enter | Insert a newline; Enter also continues incomplete Zsh syntax |
| Alt-E | Edit through `$VISUAL` or `$EDITOR` (default `vi`) |
| Ctrl-L / Ctrl-C / Ctrl-D | Redraw / cancel / exit on an empty buffer |

Bracketed paste is inserted as one undoable edit and never automatically
executed. CRLF and CR are normalized to newlines; pastes above 1 MiB are
discarded. Ordinary programs still receive normal terminal modes and job-control
keys: Ctrl-Z suspends a running job, and `fg` resumes it.

The prompt shows directory, Git branch/tracked changes, nonzero exit status,
commands taking at least one second, root and SSH indicators. Themes target
dark/light terminals; `ascii = true` changes the prompt marker. Wide input wraps;
long prompt headers and menu descriptions are clipped to the terminal width.
`rzsh-probe --json 'echo )'` exposes parse diagnostics for development tools.

Completion uses shell command/variable names, executable PATH entries, files,
Git refs/remotes/paths, Cargo metadata, rustup lists, installed Homebrew formulae
and SSH aliases/known hosts. A bounded 750 ms cache accelerates repeated requests.
It runs explicit provider commands in a separate
worker with a one-second deadline. It never evaluates the command being edited.
Providers are an initial subset, not the full Fish completion collection.

## Development and validation

```sh
bash scripts/test.sh
python3 scripts/bench.py --samples 30   # after a release build
python3 scripts/bench.py --samples 30 --history-count 10000
python3 scripts/asan.py                 # targeted macOS C bridge check
```

The suite checks Rust formatting/lints/unit tests, the original native module,
parse-only classification, PTY interaction, lifecycle failures and completion
fixtures. APFS rejects non-UTF-8 filenames; that filesystem test is skipped on
macOS, while Rust byte quoting and PTY byte preservation are tested.

| Location | Responsibility |
|---|---|
| `vendor/zsh/` | Upstream Zsh submodule pinned to `zsh-5.9` |
| `patches/` | Editor selection/exclusivity and parse-only continuation/diagnostic hooks |
| `native/editor.c` | Zsh allocation/metafication, module lifecycle, host callbacks |
| `crates/rzsh-core/` | Buffer, terminal, editor, syntax context, config, providers |
| `src/bridge.rs`, `src/bin/worker.rs` | Rust ABI boundary and separate worker executable |
| `profile/`, `scripts/`, `tests/` | Isolated startup, reproducible build and validation |

`target/build-info.json` records the upstream revision, patch/build-script
identity, Rust profile and worker protocol. The build archives the pinned
submodule into `target/zsh/<identity>/` and applies local patches there; it does
not modify upstream files. Uncommitted changes inside the submodule are ignored.
Use a matching bundled executable and module, not the system Zsh ABI.

The initial module experiment remains available:

```zsh
# Inside target/zsh-dev -f from the project root:
module_path=("$PWD/target/modules" $module_path)
zmodload rustdemo
rust-add 20 22                    # 42
zmodload -u rustdemo
```
