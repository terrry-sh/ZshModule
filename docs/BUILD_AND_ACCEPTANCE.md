# Build, run and collect terminal acceptance

Replace `/path/to/ZshModule` with your checkout location; all paths and settings
shown here are generic placeholders.

Run these commands from your existing shell. They build locally and use
disposable homes; they do **not** change your login shell or personal startup
files. Nothing is published.

The validated platform is Apple Silicon macOS. You need Rust/Cargo supporting
edition 2024, Python 3.9+, Git, Make, Clang/the macOS SDK, and Autoconf/autoheader.
The packaged archive records its minimum macOS version.

## 1. Build and try the development shell

```sh
cd /path/to/ZshModule

# Run only if these prerequisites are missing:
# xcode-select --install
# brew install autoconf

git submodule update --init --recursive
RZSH_BUILD_PROFILE=release bash scripts/build.sh

./target/bin/rzsh doctor
```

Continue only after a successful build. To try the shell with disposable config
and history:

```sh
sandbox=$(mktemp -d "$PWD/target/try-rzsh.XXXXXX")

env -u RZSH_WORKER \
  HOME="$sandbox" \
  RZSH_CONFIG_DIR="$sandbox/config" \
  RZSH_STATE_DIR="$sandbox/state" \
  XDG_CACHE_HOME="$sandbox/cache" \
  ./target/bin/rzsh
```

Use `exit` or Ctrl-D to return to your original shell. Keep that original shell
open for the remaining commands.

## 2. Build a managed bundle for acceptance

Prepare the test dependencies, then build a new isolated archive:

```sh
python3 -m venv target/test-venv
target/test-venv/bin/python -m pip install -r tests/requirements.txt

package_dir="$PWD/target/accept-package-$(date +%Y%m%d-%H%M%S)"

target/test-venv/bin/python scripts/package_bundle.py \
  --output-dir "$package_dir"
```

This is a separate fresh build and relocation check, not a copy of the existing
development build. Continue **only if packaging succeeds**. Read its archive path:

```sh
archive=$(target/test-venv/bin/python -c '
import json, pathlib, sys
p = pathlib.Path(sys.argv[1])
r = json.loads((p / "report.json").read_text())
assert r["status"] == "passed"
print(p / r["archive"]["path"])
' "$package_dir")
```

Install only into a newly created disposable home:

```sh
test_home=$(mktemp -d "$PWD/target/accept-home.XXXXXX")

target/test-venv/bin/python scripts/install_bundle.py \
  --home "$test_home" install "$archive"

launcher="$test_home/.local/bin/rzsh"
```

Keep these variables in the controller shell. Do not substitute your real home
for `test_home`. Build/package commands do not install automatically.
See [bundle prerequisites, management and licensing limits](BUNDLES.md).

## 3. Prepare a real-terminal acceptance run

Use **two windows**:

- **Controller:** your existing shell, in the repository directory.
- **Test:** a new Ghostty or Kitty window where you will operate rzsh.

In the controller, enter the actual version and font settings of the terminal
you will test. Get the version from the application's About window or version
command; include font family, size and any width/ligature overrides.

```sh
printf 'Terminal version: '
IFS= read -r terminal_version

printf 'Font family, size, and width settings: '
IFS= read -r terminal_font

target/test-venv/bin/python scripts/terminal_acceptance.py prepare \
  --terminal ghostty \
  --version "$terminal_version" \
  --font "$terminal_font" \
  --launcher "$launcher"
```

For Kitty, replace `ghostty` with `kitty`. To test through tmux, prepare a
**separate** run with `--tmux` and launch it from a new window outside any
existing tmux session. Tmux must already be available.

Preparation prints:

- The run directory.
- The selected launcher and **full bundle ID**.
- A `sh .../launch.sh` command.

Copy that exact launch command into the **test window**, then wait for the rzsh
prompt. No repository-directory change is needed in that window.

The runner creates another private HOME/config/history/cache inside the run
directory. It checks the actual shell identity and refuses a managed selection
change between preparation and launch. If that happens, prepare a new run rather
than editing the recorded identity.

## 4. Perform and review every checkpoint

In the **controller**, set the run directory printed by preparation:

```sh
run_dir='/absolute/run/directory/printed/by/prepare'

target/test-venv/bin/python scripts/terminal_acceptance.py next "$run_dir"
```

Perform only the displayed actions in the **test window**. The eleven checkpoints
cover:

1. Mid-command editing.
2. Executing that command.
3. Unicode deletion and narrowing.
4. Widening/reflow.
5. Unicode command execution.
6. Multiline paste held without execution.
7. Single-step paste undo.
8. A fresh command after undo.
9. Explicit multiline-paste execution.
10. Ctrl-C cancellation and recovery.
11. Ctrl-D exit and terminal restoration.

For `type` actions, type through the keyboard. For `paste` actions, copy the
**exact payload file shown by `next`**, preserving its bytes:

```sh
pbcopy < '/exact/payload/path/shown/by/next'
```

Then use the terminal's normal paste shortcut in the test window. Do not type
the clipboard payload or substitute scripted input for physical actions.

At **every checkpoint**:

1. Inspect the stated expected appearance: text, cursor, wrapping and stale or
   erased rows.
2. Capture a PNG screenshot of the test window. On macOS, Cmd-Shift-4 followed
   by Space can capture a window.
3. In the controller, record what you actually observed:

```sh
target/test-venv/bin/python scripts/terminal_acceptance.py check "$run_dir" \
  --visual pass \
  --screenshot '/absolute/path/to/this-checkpoint.png' \
  --notes 'Describe what you checked'

target/test-venv/bin/python scripts/terminal_acceptance.py next "$run_dir"
```

Use `--visual fail` if anything is wrong. Use a fresh screenshot for each
checkpoint; do not reuse an earlier image. Do not continue past a failed result
as though it passed, or retry within the run to erase a failure. Retain the
failed evidence and investigate before preparing a fresh run.

For the exit checkpoint, also verify that the outer shell echoes and edits
normally, and try a normal clipboard paste there.

## 5. Read and share the report

After reviewing the exit checkpoint:

```sh
target/test-venv/bin/python scripts/terminal_acceptance.py report "$run_dir"
```

The target result is **`subset-passed`**. Missing screenshots, visual verdicts
or terminal-version information leave acceptance incomplete. A nonzero report
exit status means the subset has not passed.

Keep the entire run directory and share its path for review. It retains the
bundle identity, doctor results, actual shell identity, manifest snapshot,
command results, screenshots and explicit verdicts.
Before sharing evidence, review it for private paths, machine metadata or
personal information visible in screenshots.

This establishes only the guided subset for that terminal/build. It does **not**
establish hosted CI, all terminal-matrix checks, performance acceptance or ten
actual working days of usage. Do not record automated PTY replays as native
terminal passes or working days.

For the detailed workflow and supplemental feature checks, see
[guided real-terminal acceptance](REAL_TERMINALS.md). For the remaining matrix
and working-day log, see [manual acceptance](ACCEPTANCE.md).
