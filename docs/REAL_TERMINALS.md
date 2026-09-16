# Guided real-terminal acceptance

This runner creates an isolated shell fixture and verifies behavior while you
operate a real Ghostty or Kitty window. The terminal application owns the PTY;
the launcher passes its terminal directly to rzsh and does not insert another
PTY or screen emulator. Keyboard, clipboard, window resizing and screenshots
are manual in this first version. Native GUI automation drivers are not yet
implemented.

The initial shared set has 11 checkpoints: editing in the middle, command output,
Unicode deletion, narrow/wide resize, paste held without execution, paste undo,
paste execution, interruption recovery and normal exit. It is a subset of the
full [acceptance matrix](ACCEPTANCE.md); jobs, full-screen programs, external
editing and the ten-day use log still require the broader checklist.

## Two-window workflow

F1–F4 also need the following supplemental visual checks in each real terminal.
The automated counterparts are in tests/completion_context_test.py and
tests/features_test.py; those PTY runs do not establish these visual verdicts:

- Complete a Cargo feature inside a comma list and in the middle of a command;
  verify cursor placement and retained suffix before executing.
- Open Alt-X from a draft with a middle cursor, filter actions, cancel, and invoke
  a motion from the picker. Verify Alt-key decoding and unchanged draft text.
- Open Ctrl-R, navigate matches and Alt-N/P preview pages, toggle Alt-F/Alt-D,
  cancel to the exact draft, then select a multiline result without executing it.
- Inspect an incomplete quote and an invalid Unicode-containing line with Alt-I.
  Check the message, underline, wrapping and removal after correction.

Record screenshots and terminal/font versions alongside the main acceptance
report. These feature-specific visual checks remain pending.

Use one **controller window** for the commands below and a new **test window**
for rzsh. First build the bundle using the normal build instructions. Prepare a
run from the repository root, supplying the actual terminal version and font:

```sh
python3 scripts/terminal_acceptance.py prepare \
  --terminal ghostty --version 1.3.1 --font 'JetBrains Mono, 13 pt, default width'
```

The font above is an example, not an assertion about your settings. Record font
size, width overrides, ligatures or other relevant settings actually in use.
For Kitty, change `--terminal` and `--version`. Each run has a private directory
under `target/terminal-runs/`, its own HOME/config/history/cache/work directory,
a frozen scenario manifest and exact input payload files. The existing build's
`build-info.json` is copied when available; this is not a fresh-build check.

The command prints a `sh .../launch.sh` command. Open a new window of the named
terminal and execute that command there. Wait for the rzsh prompt. In the
controller, set the path printed by `prepare` and start the first checkpoint:

```sh
run_dir='/absolute/path/printed/by/prepare'
python3 scripts/terminal_acceptance.py next "$run_dir"
```

Perform only the displayed actions in the test window:

- `type`: type through the keyboard; do not substitute paste.
- `key`: press the named key. `Undo` means Ctrl-_ (the underscore binding).
- `paste`: copy the exact contents of the indicated payload file, then use the
  terminal's normal clipboard paste action. Payload files have no extra final
  newline; preserve the combining accent and the internal multiline newline.
- `resize`: resize the test window, approximately to the requested columns/rows.
  Actual dimensions are recorded and the direction of change is checked. For the
  narrow checkpoint, ensure the command visibly wraps; record any minimum-size
  constraint rather than claiming reflow was tested without wrapping.

Inspect the stated expected appearance and save a PNG screenshot of the test
window. Back in the controller, record the visual judgment and attach evidence:

```sh
python3 scripts/terminal_acceptance.py check "$run_dir" \
  --visual pass --screenshot '/path/to/checkpoint.png' --notes 'Cursor and erasure correct'
python3 scripts/terminal_acceptance.py next "$run_dir"
```

Repeat `next` / actions / `check` through the exit checkpoint. `--visual fail`
records a visual defect. Omitting the verdict or screenshot leaves visual
acceptance incomplete; behavioral success cannot supply a visual pass. Capture
evidence at each checkpoint, before proceeding to the next action. If a step
fails, retain that run and begin a fresh run after investigation; do not retry
within it to erase the failure. Only one controller should update a run at a time.

At the end:

```sh
python3 scripts/terminal_acceptance.py report "$run_dir"
```

`report` exits successfully only for `subset-passed`. Other states are `pending`,
`needs-review`, `failed`, or `protocol-only`. A complete real-terminal run requires
all behavioral checks, explicit visual passes, PNG evidence for every checkpoint,
and a recorded terminal version. Terminal identity/version/font are operator
declarations; the report additionally captures the actual TERM-related environment,
TTY, dimensions and tmux presence for review. A subset pass does not automatically
mark an acceptance-matrix cell or M7 complete.

## Running through tmux

Prepare a separate run with `--tmux`, then launch its generated command in a new
Ghostty or Kitty window outside any existing tmux session. It starts an isolated
tmux server using a unique socket name and `/dev/null` config, records the tmux
version, and starts the same fixture inside it. It does not attach to or configure
your existing tmux server. Missing tmux is a clear preparation error. Send all
keys and clipboard paste through the outer terminal; do not replace them with
`tmux send-keys`. The launcher verifies that actual tmux presence matches the run.

## What is verified and retained

Test-only shell functions record exact command results into the run directory.
`preexec` records submitted command text; `precmd` atomically publishes numbered
events with command status and shell PID while preserving the prompt's status.
Editing-only checkpoints require that no command completed. Result checkpoints
require fresh completion events and exact output bytes. Cancellation and undo
also assert that forbidden result files do not exist.

The exit supervisor records shell status and canonical/echo flags before repairing
terminal modes if needed. It cannot infer the terminal application's bracketed
paste state from termios; the outer-shell paste check remains visual/behavioral.
TTY-dependent behavior still uses the real terminal streams; the small `rt-record`
helper duplicates its argument into a result file and prints it normally.

Artifacts include `run.json` (verdicts, failures, dimensions, events, notes),
`scenarios.json`, `terminal.json`, `process.json`, `exit.json`, submitted commands,
result bytes, screenshots and build metadata. The guided runner does not claim to
record raw rendered output; it does not own the application's PTY master. All
fixtures remain under the run directory for diagnosis. After Ctrl-D returns to
the outer shell, the dedicated test window can be closed normally. If the shell
hangs, record the failed step and close only that test window; never broadly kill
terminal applications or unrelated tmux sessions.

## Automated protocol validation and current status

```sh
bash scripts/integration.sh terminal_acceptance_test
```

These tests replay the shared actions against the real shell in a test-owned PTY,
check result/event transport and restoration, and deliberately exercise wrong
output, missing completion and nonzero exit. Their reports are explicitly
`protocol-only`; they cannot establish Ghostty/Kitty rendering or physical input.

On 2026-09-14, Ghostty 1.3.1 was present but Computer Use denied app access for
safety reasons. Kitty and tmux were absent. No live terminal window was driven,
no screenshots were collected, and every real-terminal acceptance row remains
unverified. This guided implementation does not bypass that automation restriction.
