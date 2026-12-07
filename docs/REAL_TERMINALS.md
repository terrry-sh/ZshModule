# Guided real-terminal acceptance

For an end-to-end command checklist, start with
[Build, run and collect terminal acceptance](BUILD_AND_ACCEPTANCE.md).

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

F8a also needs a supplemental multiline check in each terminal, directly and
through tmux. Paste a quoted multiline argument containing wide/combining text,
a one-character line and an empty line. From a longer line, move Up/Down through
the shorter lines and back, resize while the input wraps, and verify that the
preferred input column returns without stopping on soft-wrapped screen rows.
Move horizontally or edit a short line and verify that the next vertical move
uses the new column. Check Ctrl-P/N, the pure `previous-line`/`next-line` actions,
ordinary history at the outer boundaries and undo after insertion. Save screen
and cursor evidence; `multiline_test` passing does not establish this GUI verdict.

F6b needs supplemental visual checks on the new protocol-3 bundle: open a
completion menu or provider suggestion, disable that provider in the isolated
configuration and reload it, then verify that old candidates/ghost text disappear
and local file selection remains editable. Check `rzsh-config help` for the
effective state and confirm Git prompt status remains independent of Git
completion. Record the new bundle identity; earlier protocol-2 screenshots are
not acceptance evidence for this build. These checks remain pending.

The first F6c option-schema slice also needs visual checks: complete a scoped
`git restore --source` name and a Cargo name in the middle of a command, including
an existing quoted `=value` suffix. Confirm suffix arguments, cursor and undo/redo
before explicit execution. Exact-byte PTY tests do not establish this GUI verdict.
For Cargo feature lists, place the cursor between used components and verify that
the picker omits known duplicates without removing the component being edited.
Check the no-match notice and cancellation when every matching feature is already
used. These supplemental checks remain pending.
For SSH, choose a literal `-F` config outside `.ssh`, complete a quoted
Unicode/apostrophe alias in the middle of a command, then undo/redo before
submission. Check the retained config flag and suffix, and confirm the displayed
selection matches the documented Include/home/cwd rules. These GUI checks remain
pending even when `ssh_config_selection_test` passes.

For F7a, enable `record_directories` only in the isolated test profile, visit paths
with spaces/apostrophes and Unicode, then invoke Alt-X → `recent-directory` from
an empty prompt. Check filtering and selection, confirm that Enter only stages
quoted `builtin cd --`, and undo/redo before explicitly submitting it. Verify
Escape/Ctrl-G leaves PWD unchanged and a nonempty mid-cursor draft is preserved.
Use a logical symlink and a removed path to check displayed/staged bytes and
normal Zsh errors on submission. These visual checks remain pending; the PTY
suite and picker benchmark do not establish GUI paint or working-day acceptance.

For F7b, invoke Alt-X → `recent-directory-insert` while the cursor is inside a
quoted literal argument with prefix/suffix arguments. Check that selection only
edits that token, its cursor lands after the quoted path, and Escape/Ctrl-G or
no-match Enter restores the exact draft/cursor. Verify single-step Undo/Redo
before explicit submission, including Unicode/apostrophe paths and resize while
the picker is open. Dynamic or ambiguous syntax should explain refusal without
altering the draft. These GUI checks remain pending even when the PTY corpus
and 500-entry benchmark pass.

For F8b, use the five unbound logical-line actions through Alt-X or isolated custom
bindings. Check duplicate/move cursor ownership and new empty-line column zero,
including first/last lines, a trailing empty line, Unicode/joined emoji and a
soft-wrapped line before/after resize. One Undo/Redo should restore exact text and
cursor; a second Undo should still undo the original paste. Cancel an open action
or history overlay and verify the draft remains unchanged. Only explicit
submission may execute edited input. These native visual/emoji checks remain
pending; the PTY model cannot establish joined-emoji glyph rendering.

M8a/M8b native-terminal evidence must identify the actual archive/version, not
merely a native snapshot ID or earlier development-launcher screenshots. The
runner still defaults to the development launcher; select a bundle or managed
public entry explicitly as described below. Packaging and runner-protocol tests
do not close these visual gates.

Use one **controller window** for the commands below and a new **test window**
for rzsh. First build the bundle using the normal build instructions. Prepare a
run from the repository root, supplying the actual terminal version and font:

```sh
python3 scripts/terminal_acceptance.py prepare \
  --terminal ghostty --version 1.3.1 --font 'JetBrains Mono, 13 pt, default width'
```

### Select a managed or relocated bundle explicitly

To test an already-installed **disposable-home** M8b version, add its absolute
public entry path:

```sh
python3 scripts/terminal_acceptance.py prepare \
  --terminal ghostty --version YOUR_ACTUAL_VERSION --font 'YOUR_ACTUAL_FONT_SETTINGS' \
  --launcher "$test_home/.local/bin/rzsh"
```

`test_home` must refer to the existing disposable installation, not an instruction
to install into your real home. This runner never installs, upgrades or changes
that installation's selection. For an extracted/moved M8a bundle, use
`--launcher '/absolute/moved bundle path/bin/rzsh'` instead. An explicit entry
must be executable and pass its own bundle `doctor --json` with a full 64-character
bundle ID. Missing/failed/non-bundle entries are refused; there is no fallback to
`target/bin/rzsh`, nor any requirement for a checkout build when selecting a
bundle explicitly.

Preparation prints and records the resolved entry path and full bundle ID. Its
doctor uses the **run's private HOME/config/state/cache**, not the installation
home's settings or the controller's ambient RZSH/worker overrides. A private
`tools/python3` link exposes the controller's Python interpreter as the declared
runtime prerequisite without inheriting its entire PATH. Preparation retains
`prepare-doctor.json` and exact doctor stdout/stderr. `build-info.json` comes from
that doctor's build data, never the checkout's unrelated build metadata.

Launch repeats doctor, retaining `launch-doctor.json`. If selection changed since
preparation, it refuses and requires a **new run**. A startup guard also catches
a managed selection change after preflight. The real shell publishes its root,
worker, managed version, PID and isolated directory paths; the supervisor checks
these against the prepared identity and saves `shell-identity.json` plus a
`bundle-manifest.json` snapshot. Each reviewed checkpoint and `report` rechecks
the identity evidence. Launch failures have `launch-error.json`; neither a
visual pass nor successful command output can override an identity failure.
Once launched, a managed run remains evidence for that pinned version even if
another version is selected later. The retained manifest allows review after the
shell exits and that unused version is removed.

All HOME/config/history/cache/work writes remain inside the new run directory.
The managed prefix is used only for normal launcher checks and its cooperative
lease; the runner does not rewrite its control files or personal startup files.
Run directories are mode 0700. Previous schema-1 preparations must be recreated
to collect the new launcher identity evidence; they are not silently relabelled.

### Launch and review the prepared run

The font above is an example, not an assertion about your settings. Record font
size, width overrides, ligatures or other relevant settings actually in use.
For Kitty, change `--terminal` and `--version`. Each run has a private directory
under `target/terminal-runs/`, its own HOME/config/history/cache/work directory,
a frozen scenario manifest and exact input payload files. The existing build's
`build-info.json` is copied when available for the default development entry;
explicit bundle entries use their own doctor metadata. This is not a fresh-build
check.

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
Explicit bundle runs also retain both doctor records, the full `bundle_id`,
`shell-identity.json` (actual managed version/root/worker and private paths) and
the frozen `bundle-manifest.json`. These are consistency/provenance records, not
signatures or protection from deliberate same-user tampering.

## Automated protocol validation and current status

```sh
bash scripts/integration.sh terminal_acceptance_test
```

These tests replay the shared actions against the real shell in a test-owned PTY,
check result/event transport and restoration, and deliberately exercise wrong
output, missing completion and nonzero exit. Their reports are explicitly
`protocol-only`; they cannot establish Ghostty/Kitty rendering or physical input.

The 2026-12-08 extension adds managed/direct-bundle entry selection and identity
checks without changing those verdict rules. The initial expanded suite passed
ten groups, including a full shared-scenario replay through a disposable managed
entry, private-home checks, preparation/launch selection drift, a real startup
guard failure after simulated preflight, changed-identity rejection and default
development-launcher regressions. A further tmux command-construction test uses a
fake tmux identity; it is not an actual tmux or GUI run.
Final validation passed five consecutive eleven-group protocol runs (**55 groups,
no retries**), full integration (**211 passed, one APFS-specific skip**, 208.873 s),
**36 Rust tests**, formatting and strict locked Clippy.
Evidence: `target/managed-terminal-validation-mfb37c7h.log`; all six tested source
hashes match. These are automated protocol results, not physical-input or native
rendering verdicts; no terminal-matrix cell or working-day entry is completed.

An actual CLI preparation against the retained M8b archive is saved in
`target/managed-terminal-prepare-example-dh0i9l8o/evidence.json` and
`target/terminal-runs/ghostty-lntgo9fb/`. It records bundle
`66d48825c9dc7637a4e0864d06457031f9df8b8963031c63822fefcb160da471`
and isolated doctor paths. Its status is **pending**, version/font are unrecorded,
and it was **not launched** in a native terminal. It is preparation evidence,
not a screenshot, GUI pass or working-day entry.

On 2026-09-14, Ghostty 1.3.1 was present but Computer Use denied app access for
safety reasons. Kitty and tmux were absent. No live terminal window was driven,
no screenshots were collected, and every real-terminal acceptance row remains
unverified. This guided implementation does not bypass that automation restriction.
