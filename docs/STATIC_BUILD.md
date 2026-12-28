# Building and extending rzsh

`just setup` initializes the pinned submodule and installs the Python PTY test
dependencies under `target/`. `just dev` rebuilds and starts the debug shell;
`just dev -c 'print $ZSH_VERSION'` passes arguments unchanged. `just stock`
starts stock ZLE with `-f`. `just release` creates **`target/release/rzsh`**.
Copy that file to another compatible machine under the name `rzsh`.
The managed archive is optional. `cargo build` alone builds the Rust archive.

## Linking and startup

`scripts/build.py` exports the submodule commit, checks and applies patches in
`target/zsh/<identity>`, injects `native/editor.{c,mdd}` and runs Zsh's own
configure and make. Build from a checkout path without spaces (upstream Make);
the resulting executable supports spaces and Unicode in its path.
`target/zsh-work` points at the selected build tree. Rust-only edits use Cargo's
incremental cache and relink through the archive prerequisite on `Src/zsh`.

`--disable-dynamic` removes the native shared-object loader. The configure
patch treats `dynamic` as `either` **after** upstream platform checks. This
preserves `link=no` for unavailable features and upstream `load` settings.
PCRE and GDBM are explicitly disabled to avoid extra third-party libraries.
Use `just modules` to see the actual list. `module_path` starts empty.
`just audit` compares the selected build tree with the pinned `Src/**/*.c`
and `.h` sources and verifies static linkage and executable identity. Its
retention metric counts original lines, not the proportion of new Rust code
or the fraction of upstream features exercised at runtime.
`zmodload` still registers features from the static table. Zsh shell scripts
such as `compinit` are a separate resource, not native modules.

### Terminal support

The default (`ansi`) build uses built-in xterm-compatible capabilities for native Zsh
prompts and `--stock` ZLE. It needs no curses, termcap or terminfo library,
headers, or terminal database. The Rust editor already uses terminal escape
sequences directly. `zsh/curses`, `zsh/termcap` and `zsh/terminfo` are omitted,
so `zcurses`, `echotc`, `echoti`, `$termcap` and `$terminfo` are unavailable.
Use `RZSH_TERMINAL=system just release` to build with the system terminal library
and its available modules. The terminal choice is recorded in
`target/build-info.json` and uses a separate native build tree. Use `just deps`
to check the release binary's system-library dependencies. For Linux
deployments, build with a toolchain that matches the target CPU architecture
and libc.

### Startup

`Src/main.c` calls `src/startup.rs` before entering the shell. Rust handles CLI
commands, configuration paths and `--internal-worker`, then returns to C.
Native invocation as `zsh`, `sh`, `ksh` or `bash` preserves upstream startup
and emulation. For `rzsh`, the adapter supplies writable argv strings and
normalizes the name before Zsh tests for restricted mode. Interactive startup
selects the editor and datetime module before evaluating embedded `profile/.zshrc`.
Noninteractive use skips the profile. `configure` materializes the offline form
under the XDG cache directory on demand. Completion runs a separate process
using the same executable; `RZSH_WORKER` supports external protocol fixtures.

## Where to change behavior

* Add editor features in `crates/rzsh-core`. `shell::Host` is the safe boundary
  for parser inspections, events, line updates and typed shell snapshots.
  `src/bridge.rs` owns the ABI declarations. `native/editor.c` owns Zsh's
  heap, signal queue and parser state. Pass byte slices and owned snapshots,
  never Zsh pointers to worker processes.
* `src/spelling.rs` replaces recursive `spdist` scoring with an iterative
  byte-slice algorithm. The C shim selects the upstream keyboard layout.
  `scripts/compare.py` extracts both functions from the actual source trees,
  then checks both layouts and multiple thresholds against upstream.
* Diagnostic ranges and presentation live in Rust. The C probe returns one
  owned message and line number, avoiding shared diagnostic buffers.
* Keep parsing, expansion, jobs, signals, history storage and execution upstream:
  moving them would expose shared mutable internals across the ABI. Keep
  `nearcolor` and date formatting upstream until a shared Rust implementation
  would remove duplication. Neither is needed to render the Rust editor.

## Updating Zsh

1. Start with a clean submodule. `just upgrade zsh-5.9.3` (substitute the new
   tag) fetches and checks out the tag detached, builds both variants and
   compares them. `just reference` builds the unpatched checkout independently.
2. Resolve any failed hunks against the new source in `patches/`. Review
   `config.modules` and `just deps`. Check `git -C vendor/zsh status --short`
   is empty. Run `just test` and `just validate-release`. `just upstream A01`
   runs a selected upstream suite; `just asan` instruments the native code
   in a separate build tree. `just bench` measures interactive latency.
3. Stage `vendor/zsh` along with patches and updated documentation. The
   isolated `just fresh release` uses the **indexed gitlink** and current
   first-party sources. Inspect `target/fresh-build/` for logs. Commit the
   gitlink and changes together after review.
