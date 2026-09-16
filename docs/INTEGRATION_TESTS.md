# Input/output integration tests

These tests start the built Zsh executable, load the real native/Rust module,
and drive its controlling pseudo-terminal. They do not call Rust editor methods
or substitute a mock editor. Python's `unittest` is only the test runner.

## Running

Prepare the pinned test dependencies once, then build:

```sh
python3 -m venv target/test-venv
target/test-venv/bin/python -m pip install -r tests/requirements.txt
bash scripts/build.sh
```

Run all integration tests without running Rust unit tests or rebuilding:

```sh
bash scripts/integration.sh
```

Select the screen scenarios, or one scenario:

```sh
bash scripts/integration.sh scenario_test
bash scripts/integration.sh scenario_test.Scenarios.test_wrapping_resize_and_cursor
```

`bash scripts/test.sh` still runs formatting, Clippy, Rust unit tests and a build,
then invokes the integration runner. Missing integration dependencies fail with
setup instructions; screen tests are never silently skipped.

## Writing scenarios

`tests/support/session.py` provides the new `Session` API. Each session owns a
temporary HOME, config, history/state, cache and working directory, a controlled
PATH/locale, and explicit terminal dimensions. Config and `init.zsh` fixtures can
be supplied at construction; suggestions default off so history does not alter
screen expectations. Use a context manager so assertion failures retain artifacts
and the child shell is always cleaned up.

```python
with Session('edit-middle') as shell:
    shell.type('print ACB')
    shell.expect_input('print ACB')
    shell.press('Left')
    shell.press('Backspace')
    shell.expect_input('print AB', cursor_column=9)
    result = shell.submit()
    assert result.status == 0
    shell.expect_output('AB')
```

Cursor columns are zero-based terminal cells and include the two-cell prompt
prefix. `expect_input` checks one complete visible row, including erased tails,
and cursor position. For wrapping, menus or styles, use `expect_screen(predicate,
description)` and inspect the independent pyte screen's rows, cursor or cell
attributes. The model consumes actual output bytes and interprets cursor motion
and erasure; searching ANSI-stripped transcripts does not establish these facts.
The editor currently reserves the rightmost column when wrapping.

`expect_output` matches consecutive complete visible rows. It describes the
current screen, not an execution event: use `submit` first to establish completion,
and use unique output or captured streams when repeated output could be ambiguous.

`submit` sends Enter and waits for the next numbered completion event. A fixture
`precmd` hook reports the sequence and saved command status over an inherited
pipe, preserving status for the prompt. Text echoed on the PTY cannot be mistaken
for these events. The harness separately waits for an empty input
row and its cursor position. Continuations and completion-menu selection do not
complete a command: use `press('Enter')` with an appropriate screen predicate for
those actions. All waits have deadlines; scenario synchronization uses no fixed
sleeps.

## Terminal output versus command streams

`submit().terminal` contains raw PTY bytes, including drawing escapes, echo and
merged program streams. It is not stdout. For commands that do not need their
stdout/stderr to be terminals, use explicit capture:

```python
result = shell.capture('print -rn hello; print -ru2 problem; false')
shell.check_result(result, stdout=b'hello', stderr=b'problem\n', status=1)
```

Capture brackets the script in a Zsh group with file redirections, pastes it into
the real editor, submits it and reads the files after completion. This preserves
output bytes, including NUL, invalid UTF-8 and missing trailing newlines. It
changes whether the streams are terminals; use the PTY and screen for `read`,
job control and full-screen programs. `stock(script)` runs the matching bundled
stock Zsh noninteractively for byte/status comparisons of self-contained syntax
fixtures; it does not reproduce the interactive shell's accumulated state.

## Coverage and failures

`tests/scenario_test.py` covers cursor movement and erasure, Unicode deletion,
wrapping and resize, paste/undo, exact output/status comparisons, abbreviation and
completion selection, interruption recovery, and clean exit with canonical mode,
echo and bracketed paste restoration. Existing PTY and lifecycle scenarios retain
coverage of history, signals, job control, external editing and worker failures.
Their original transcript helper now lives in `tests/support/legacy.py`; it remains
compatible while scenarios are migrated incrementally.

On failure, new sessions write a unique directory under `target/test-artifacts/`:

- `terminal.bin`: raw output at the first failure, including escape sequences.
- `screen.txt`: the visible terminal grid at that failure.
- `terminal-final.bin` / `screen-final.txt`: output and screen after cleanup.
- `report.json`: expected condition/error, sent input in hex with timestamps,
  resize actions, completion events, cursor, dimensions and observed exit status.
  `failure_state` preserves the original event/cursor snapshot; process records,
  signals, survivors, cleanup errors and build metadata record final disposition.
- `stdout` / `stderr`: captured command streams, if that scenario used capture.

Sessions remove their fixtures after retaining failure diagnostics. The default
assertion deadline is five seconds and cleanup has a separate two-second budget;
both can be supplied to `Session`, and assertions can override their timeout.
Cleanup attempts interrupt/EOF, then TERM and KILL, with bounded shell reaping.
It uses `/bin/ps` metadata and session IDs to track fixture descendants and PTY
session members, including background jobs in separate process groups. Observed
descendants remain tracked after reparenting or creating a separate session.
This does not guarantee discovery of a daemon that detaches before observation.
Processes are revalidated by PID/start metadata and session before signaling;
cleanup does not select processes by executable name. This is locally validated
on macOS; other runners need their own process-inspection evidence.

`check_result` records expected and actual bytes/status before raising. A dead
shell cannot satisfy a stale screen predicate; malformed, duplicate, partial or
closed completion events fail explicitly. Cleanup errors retain the original
assertion. Explicit `exit()` checks normal EOF termination and terminal restoration.

Run `bash scripts/integration.sh harness_test` for the 16 harness failure tests.
They deliberately reject wrong streams/status, screen/cursor, stale results,
startup failures, hangs, dead shells and broken completion pipes. They verify
retained artifacts, fixture removal, process cleanup and a healthy next session.
The orphan-child case also verifies an unrelated process remains alive. One
case injects an OS-signaling error in harness cleanup; editor internals are not
mocked. Passing negative tests intentionally print artifact paths: those paths
are evidence of expected rejection, not product regressions.

The emulator does not establish font rendering or terminal-specific grapheme and
reflow behavior. Keep the Ghostty/Kitty/tmux checks in [ACCEPTANCE.md](ACCEPTANCE.md).
Use the [guided real-terminal runner](REAL_TERMINALS.md) to collect initial GUI
evidence. Its shared scenario protocol is checked by `terminal_acceptance_test`;
those automated cases are explicitly not real-terminal acceptance.
