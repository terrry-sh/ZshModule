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
bash scripts/integration.sh multiline_test
bash scripts/integration.sh interactions_test
bash scripts/integration.sh worker_interactions_test
bash scripts/integration.sh history_interactions_test features_test.HistoryPicker
bash scripts/integration.sh input_boundaries_test
bash scripts/integration.sh paste_boundaries_test
bash scripts/integration.sh resize_boundaries_test
bash scripts/integration.sh termination_boundaries_test harness_test
bash scripts/integration.sh completion_options_test
bash scripts/integration.sh cargo_feature_duplicates_test
bash scripts/integration.sh ssh_config_selection_test
bash scripts/integration.sh recent_directories_test
bash scripts/integration.sh directory_argument_test
bash scripts/integration.sh line_operations_test
bash scripts/integration.sh bundle_contracts_test bundle_test
bash scripts/integration.sh install_bundle_test
```

`bash scripts/test.sh` still runs formatting, Clippy, Rust unit tests and a build,
then invokes the integration runner. Missing integration dependencies fail with
setup instructions; screen tests are never silently skipped.

## Fresh-build validation

On arm64 macOS, run both profiles from empty build areas:

```sh
python3 scripts/fresh_build.py
python3 scripts/fresh_build.py --profile release
```

Each invocation creates a new `target/fresh-build/run-*/` directory. An optional
`--output-dir PATH` must not exist and must be under `target/` or outside the source
tree. Existing output is never cleared or reused. No automatic retry is performed.

The snapshot includes tracked working-tree contents (including edits/deletions)
and nonignored untracked files. Review `git status` first: new source files are
included, not just committed files. Ignored files and the existing `target/` are
excluded. The indexed `vendor/zsh` gitlink is checked out in a standalone local
clone; dirty submodule contents and a different working submodule HEAD are ignored.
Initialize the submodule before running. Escaping/absolute source symlinks and
unresolved index conflicts are rejected rather than silently changing the inputs.

Debug and release receive independent source copies, initially empty `target/`
directories and newly created Python environments. Test dependencies are installed
from the pinned requirements without resolving extra dependencies; Cargo builds
use `--locked`. Each profile has a separate HOME, XDG config/state/cache and TMPDIR.
The caller's worker override, shell/Git/Cargo configuration and compiler flags are
not inherited. Each profile gets a fresh CARGO_HOME linking only the caller's
registry/Git dependency caches; installed rustup toolchains are reused, not compiled
outputs. Git discovery cannot climb into the developer's enclosing checkout.
This is build-output isolation, not a hermetic compiler or network sandbox.

Evidence is retained even when preflight or startup fails:

- `report.json`: overall/phase statuses, exit codes, commands, durations, compiler,
  SDK, Python, OS/architecture, selected profiles and matching build metadata.
- `source` in that report: repository HEAD, working status, pinned Zsh revision,
  deleted files and a SHA-256 identity over the exported path/type/mode/content
  manifest and submodule pins. The native snapshot build ID alone is not this identity.
- `logs/`: separate clone, checkout, dependency, build and integration logs.
- `evidence/PROFILE/`: build-info, native configure logs and retained test artifacts.
- `snapshot/`, `PROFILE/source/`: actual staged inputs and outputs for investigation.
  These are kept, not automatically removed; they can consume substantial disk space.

`tests/fresh_build_test.py` checks source/dirt/output isolation, identity changes,
environment isolation, failed/missing commands, deadline cleanup, preflight reporting
and refusal to overwrite existing evidence. It uses disposable repositories and
real subprocesses, not the developer's build directory.

### GitHub Actions

`.github/workflows/validate.yml` matches this repository's GitHub origin. A separate
Rust job runs formatting/lints/unit tests; a debug/release matrix runs this fresh
runner on `macos-15` (GitHub's arm64 label). Each integration job always attempts
to upload reports, phase logs, configure logs and test artifacts for 14 days, with
matrix fail-fast disabled. No compiled-output cache is restored.

Configuration is not evidence of a successful hosted run. M7.2 also requires a
recorded hosted pass for both profiles and a deliberate failing integration case
on a temporary validation branch whose failed job has downloadable diagnostics.
For that check, temporarily add a failing `*_test.py` scenario using `Session`,
verify the failed integration job and inspect its uploaded `report.json`, log,
screen/terminal/process artifacts, then remove the deliberate failure. Do not
merge that fixture or enable retries to obtain a green gate. Checkout/setup failures
before the Python runner starts have Actions logs but no fresh-run report.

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

For a command that waits for terminal input or signals, use `start_command()`
and `finish_command(pending)`. The first returns the expected completion sequence
and raw-terminal offset without waiting; the second applies the same numbered
completion and empty-prompt checks as `submit()`. Wait for a fixture's new readiness
bytes after that offset before sending input. `start_command(typeahead=b'Q')`
sends Enter and Q together in one PTY write to exercise immediate typeahead; it
does not promise a particular editor read boundary. Keep TTY-dependent commands
on the PTY rather than redirecting their streams with `capture()`.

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

`tests/multiline_test.py` adds six F8a scenarios: preferred display columns through
Unicode/short/empty lines; safe wide/tab/invalid-byte clamping; logical movement
through wraps and resize; horizontal/edit/undo/redo resets; history boundaries;
and named actions through bindings/the picker. Every case checks screen cells and
cursor positions plus the exact multiline argument written by Zsh. Arrow and
Ctrl-P/N input are exercised without fixed readiness sleeps. This targeted
motion/resize corpus does not close the full M7.3/M7.4 migration or input-split gates.

### M7.3 interaction migration

`tests/interactions_test.py` replaces these three legacy `pty_test.Interactive`
cases after 20 consecutive runs passed (60 scenarios, no retries):

| Removed legacy case | Replacement in `interactions_test.Interactions` | Preserved/strengthened contract and readiness |
|---|---|---|
| `test_terminal_and_job_control` | `test_foreground_stop_resume_interrupt_and_terminal_restoration` | A real foreground child checks TTY streams, ownership, canonical mode and echo before reporting ready; Ctrl-Z suspends it, `fg` produces a new SIGCONT handshake, Ctrl-C returns status 130, `$?` remains 130, no job remains, and EOF restores terminal modes/paste state |
| `test_core_reads` | `test_key_read_timed_read_and_enter_typeahead` | Zsh's own `read -k` prompt signals readiness after key-read mode is installed; check returned character/status, timed-read failure/status, and Q delivered immediately after Enter; finish at an empty draft and verify clean exit |
| `test_reentrant_trap_key_read` | `test_reentrant_trap_key_read_and_timeout_preserve_draft` | New trap read prompts/output, unchanged completion sequence, exact restored draft/cursor, successful execution after a supplied key and after a read timeout; insert at the restored mid-draft cursor and verify output |

The 0.05-second read timeouts are behavior under test, not readiness sleeps.
All synchronization uses numbered completion events, new fixture output or exact
screen/cursor predicates with deadlines. The job fixture replaces an unobserved
`sleep` with a signal-waiting child so both start and resume are observable.
This first M7.3 slice does not establish CI or real-terminal acceptance.
The full integration run
after replacement passed native checks and 108 Python cases with one existing
APFS-specific skip (109 total).

#### Worker lifecycle contracts

`tests/worker_interactions_test.py` replaces these six
`lifecycle_test.Lifecycle` cases using `Session`. All six replacements plus the
three foreground/read/trap-read cases passed 20 consecutive runs (180 test cases,
including an extra edit-cancellation subcase per run), without retries, before
the six legacy worker cases were removed:

| Legacy case | Replacement in `worker_interactions_test.WorkerInteractions` | Contract and readiness |
|---|---|---|
| `test_worker_timeout_does_not_block_typing` | `test_worker_timeout_preserves_draft_and_recovers` | A logged completion request blocks at a private FIFO; a fresh Ctrl-L redraw remains usable, the real one-second deadline reports timeout, draft/cursor and command sequence remain unchanged, the worker is gone before cleanup, and a new request selects/executes the expected command |
| `test_worker_crash_does_not_close_shell` | `test_worker_crash_preserves_shell_and_complete_reply_survives_eof` | Crash only after request readiness; verify the failure notice, unchanged draft/sequence, retired PID and a successful replacement reply immediately followed by EOF |
| `test_ctrl_g_cancels_pending_completion` | `test_ctrl_g_and_edit_cancel_pending_provider` | Ctrl-G and an actual draft edit each retire the observed worker before any reply is released; verify cursor/input, no pending menu, a new worker/request ID, no old reply acknowledgement and successful selection/execution |
| `test_cancel_and_stale_worker_id` | `test_escape_cancels_and_discards_stale_worker` | Escape retires the pending process, a stale reply released to its private gate cannot reach the replacement worker, draft/cursor remain editable, and only the new request replies |
| `test_fragmented_reply_and_recovery_from_invalid_response` | `test_fragmented_reply_and_recovery_from_invalid_request_id` | Reject an actual wrong-ID response without displaying its candidate; on retry, gate split header/body prefixes behind acknowledgements and fresh pending redraws before releasing the final suffix/EOF; check editable insertion and executed output |
| `test_cached_completion_avoids_second_provider_request` | `test_cached_completion_avoids_second_provider_request` | Dismiss the first menu on the current screen, reopen it, prove the fixture received only one completion request, then select without execution and submit normally |

`tests/support/controlled_worker.py` is an external protocol fixture, not a
replacement client/editor. Non-completion startup requests receive ordinary empty
replies. Each worker PID owns a separate FIFO; a recorded completion request is
held there until the driver sends frame bytes or requests a crash. Worker events
and driver commands (including bytes) are added to the session action log for
failure diagnostics. No timed sleeps release replies or establish readiness.
Process checks use the session's observed PID/start identity before harness cleanup.
Fragmented delivery includes an observable incomplete-frame state, but does not
claim a particular OS read syscall size. Cached completion is checked by actual
request count, not inferred from latency.

#### History and trap-redraw contracts

`tests/history_interactions_test.py` and the existing F3 picker corpus cover the
remaining selected history/signal contracts:

| Legacy case | Replacement | Contract and readiness |
|---|---|---|
| `pty_test.Interactive.test_history_suggestion_and_completion` | `history_interactions_test.HistoryInteractions.test_history_suggestion_and_completion_select_without_execution` | Current-row suggestion text with the cursor at the draft's end; explicit Ctrl-F stages the full command without executing; submit checks output/status; Git completion stages an editable command without running it |
| `pty_test.Interactive.test_shared_history` | `history_interactions_test.HistoryInteractions.test_shared_history_suggestion_acceptance_survives_restart` | Separate shell HOME/config/PTYs share only isolated state; accept another shell's history with Ctrl-F, then restart and accept with Right; check stored history and actual execution/output |
| `pty_test.Interactive.test_history_search_and_chronological_navigation` | `history_interactions_test.HistoryInteractions.test_history_search_no_match_and_chronological_navigation` | Select the exact history result without execution; no-match Enter restores draft bytes and mid-line cursor; Up/Down stay chronological across directory changes and restore the scratch draft; submission verifies output and resulting PWD |
| `pty_test.Interactive.test_trap_redraw_and_invalid_bytes` | `history_interactions_test.HistoryInteractions.test_trap_redraw_preserves_cursor_and_invalid_input_bytes` | Wait for new signal output after a recorded offset, verify exact restored draft/cursor and unchanged sequence, insert at that cursor and execute; send a literal invalid input byte and check both executed hex output and the exact resulting file byte |
| `lifecycle_test.Lifecycle.test_search_reaches_oldest_of_ten_thousand_history_entries` | `features_test.HistoryPicker.test_ten_thousand_entries_and_exact_draft_restore` | Existing 10,000-entry fixture still checks Unicode draft/cursor restoration; it now also reopens the oldest retained result, selects without executing and verifies submission/output |

The retained F3 cases additionally check live shared-history refresh without
jumping the selection, current-directory filtering, fuzzy/multiline selection,
preview scrolling and immediately queued Enter. The retained inline-inspection
trap case checks status preservation and diagnostic redraw. All use current
screen/cursor predicates and numbered command events, not fixed readiness sleeps.
The complete selected corpus (three foreground/read cases, six worker cases,
four history/signal cases, four F3 picker cases and the inspection/trap case)
passed 20 consecutive runs: 360 test cases, with no retries. Five legacy history/
signal cases were removed only after that gate passed, reusing the existing
F3 stress fixture instead of retaining duplicate 10,000-entry coverage.

M7.3's local gate is passed as of 2026-12-02. After all replacements/removals,
`bash scripts/integration.sh` passed native checks and 108 Python cases (107 passed,
one existing APFS-specific skip). The count fell from 109 because the old stress
case is covered by the extended existing F3 fixture. Raw evidence is retained in
`target/m7-3-complete-stability-u_mk6kv7.log` and
`target/m7-3-complete-integration-ae96n249.log`. This does not close hosted CI,
the M7.4 boundary corpus, real-terminal acceptance or the working-day log.

### M7.4 input-split corpus — first local slice

`tests/input_boundaries_test.py` adds four table-driven test groups with 71
delivery scenarios. They use the real editor and independent screen/byte oracles,
not decoder calls or mocked editor internals:

| Field / delivery mode | Scenarios | Observable contract |
|---|---:|---|
| UTF-8, unsplit and every interior byte split of `é`, `界`, `🙂`, and `A界é🙂Z` | 21 | Before releasing the suffix, require the exact visible prefix and cursor, including escaped incomplete bytes; the completed command's screen/cursor, argument bytes, streams and status match unsplit delivery and stock Zsh |
| Queued escape keys: CSI/SS3 Left, CSI Right/Delete/Home/End, numeric Home/End; unsplit and every interior split | 27 | All chunks are queued before decoding begins; movement/deletion, a subsequent insertion, final cursor and executed argument bytes match the unsplit baseline |
| Expired prefixes: CSI/SS3 Left, Delete and paste-start marker; every interior split | 12 | The incomplete prefix resolves as Escape and dismisses an open action picker; only after that visible transition is the remaining tail sent, and it must be inserted literally, without submitting a command or entering paste |
| Paste markers: unsplit plus every interior split of the start and end delimiters | 11 | CRLF/CR normalize to LF; no command executes before submission; the entire paste remains one undo/redo edit; resulting multiline screen/cursor and exact argument bytes match the unsplit baseline |

**Read-boundary claims are deliberately different for each mode.** For queued
escape/start-marker deliveries, the driver stops only its owned shell with
SIGSTOP, verifies the stopped process and empty input queue, writes the chunks,
checks their total queued size, and resumes it with SIGCONT in a `finally` block.
The decoder therefore sees a fully available sequence, regardless of scheduling
between driver writes. These are chunked-delivery checks, not a claim that each
write forces a read boundary. Input consumption is observed through `FIONREAD` on
the fixture's owned slave terminal; the driver never reads those input bytes.

UTF-8 prefix screen assertions establish that the prefix has actually been
processed before its suffix arrives, including the decoder's 10 ms continuation
wait when incomplete bytes are present. For partial paste-end markers, the driver
first observes input-queue drain, then sends USR1 and waits for new fixture trap
output. This establishes a live host-loop turn with the end marker still
incomplete; the editable draft is still empty and no side-effect file exists.
Only then is the delimiter suffix released.

The decoder currently gives each escape continuation a 30 ms wait. The expired
prefix tests observe its resolved Escape action; they do not sleep for an assumed
deadline or impose a latency benchmark. A paste-start marker that has already
expired is **not** treated as a recognized bracketed paste. Incomplete UTF-8 and
incomplete paste-end delimiters have different semantics and are tested separately.

Each scenario records its kind, bytes/split point, input writes, signal ordering,
queue observations and screen predicates in the existing session artifact log.
There is no random generation or seed to recover. Reproduce a failed group with,
for example:

```sh
bash scripts/integration.sh input_boundaries_test.InputBoundaries.test_utf8_each_split_has_an_observed_prefix_and_matches_unsplit
```

Each group also checks exact output/error bytes and status against a self-contained
stock-Zsh `printf` fixture. Clean EOF checks terminal restoration. Initial local
cost was about 15.5 seconds for all 71 scenarios; this bounded corpus is included
in ordinary discovery, while repetition remains an explicit stability check.
Ten consecutive runs passed (40 test groups, 710 delivery scenarios, no retries);
`target/m7-4-input-splits-stability-0ltaj2rg.log` retains the results and source/
build/runtime identity. Only these short fixtures are queued while the shell is
stopped; this approach is not suitable for streaming a large paste through a
bounded terminal input queue.
The full post-change integration run passed native checks and 112 Python cases
(111 passed, one existing APFS-specific skip) in 63.670 s; raw output:
`target/m7-4-input-splits-integration-o5rbe3va.log`. The 71 delivery scenarios are
subcases inside the four new top-level Python tests.
This was the first M7.4 slice, not the full milestone. The paste-size,
wrap/resize and termination extensions are described below. Hosted CI evidence
remains a separate gate.

### M7.4 paste-size boundaries

`tests/paste_boundaries_test.py` covers payloads of **1,048,575**, **1,048,576**
and **1,048,577 raw bytes**. The count includes pasted command text/newlines,
but excludes the bracketed-paste markers and the existing editable draft.

- **Below and at the limit:** paste a multiline quoted argument at the start of
  an existing draft. Check that neither payload delivery nor the end marker nor
  undo/redo executes a command. One undo restores the exact original draft and
  cursor; redo restores the whole pasted edit. Only explicit submission produces
  output, which must match the entire expected argument plus NUL and stock Zsh,
  with empty stderr and status zero. The accepted fixtures contain Unicode, so
  payload bytes and displayed cells are not interchangeable.
- **One byte above:** discard the whole payload, including newline-terminated
  commands that would create `PASTE_EXECUTED` and write `LEAKED` if they escaped
  into normal input. Check the discard notice, unchanged draft/cursor and no
  extra completion event or side effect. A single undo removes the original
  seeded edit, proving discard added no phantom undo checkpoint. Redo restores
  the draft; a fresh valid paste at the preserved mid-draft cursor must again be
  one undoable edit and execute exactly `KEPT RECOVERED` only when submitted.

Large payloads stream to the **live** decoder in writes no larger than 64 KiB,
with fixed cuts after byte 1, byte 4,095, each 64 KiB, the midpoint and the
penultimate/final byte. They are not queued behind SIGSTOP. Before sending the
end marker, observe terminal input-queue drain and a new USR1 trap acknowledgement;
the original draft must still be intact and no output/sentinel file may exist.
No fixed sleep establishes readiness.

The stock oracle receives its megabyte script through stdin (`--stock -s`),
not an argv element that would exceed macOS's exec argument limit. Actual output
and stderr use the harness's retained `stdout`/`stderr` artifact paths. Payload
sizes/hashes, chunk ends, input bytes, signals and actual output hashes are logged.
The 15-second per-assertion budget is a large-fixture correctness deadline, not
an interactive latency target. Initial local cost was about 37 seconds for the
three cases; these bounded cases join normal discovery, while repetition remains
opt-in. Three consecutive final-source runs passed (nine boundary cases, no
retries); evidence: `target/m7-4-paste-size-stability-vfqthqza.log`, including source
hashes and runtime/build identity. Later slices supply resize and termination
coverage; those results and hosted CI are not inferred from this paste-size run.
The post-change full integration run passed native checks and 115 Python cases
(114 passed, one existing APFS-specific skip) in 99.192 s; raw output:
`target/m7-4-paste-size-integration-j2myb_ip.log`.

### M7.4 Unicode wrap edges and resize

`tests/resize_boundaries_test.py` adds four groups / ten scenarios. Expected
screen rows, clipped labels and cursor cells are explicit fixture tables, not
output from the product's renderer or a copy of its layout algorithm.

| Scenario | Declared surfaces | Contract |
|---|---|---|
| Unicode margin edits | Seven widths, 20–26 columns / 8 rows | Place `界`, decomposed `é` and `🙂` at successive wrap edges, including a two-cell glyph with only one cell left; assert complete rows and EOL cursor, move before the emoji, delete the entire combining grapheme, insert `!`, and execute identical argument bytes at every width |
| Mid-command editing resize | 80×24 → 20×8 → 21×8 → 24×10 → 80×24 | Preserve the logical cursor before the emoji through changing physical rows; insertion, one-step undo and redo restore the specified screen/cursor and exact decomposed UTF-8 bytes |
| Completion selection/replacement | 80×24 → 20×8 → 24×10 → 80×24 → 20×8 | Keep the second Unicode candidate selected; assert full/clipped descriptions and wrapped input/cursor, select on the narrow screen, erase the overlay, then resize/undo/redo and execute the exact quoted argument with the original suffix argument intact |
| Filtered completion cancellation | Wide/narrow cycle over the same menu widths | Filter with Unicode text, preserve the selected candidate and input cursor, dismiss at narrow width, erase even clipped labels, insert at the original cursor and execute only the original draft plus that explicit edit |

The editor reserves the rightmost terminal cell; these cases target its usable
margin rather than relying on terminal autowrap. NFC-normalized screen text does
not imply normalized input: executed bytes must retain the original decomposed
accent where the scenario does not explicitly delete it.

Completion uses the existing gated external worker fixture to supply two known
Unicode labels/arguments and descriptions. The real protocol client, editor,
renderer and replacement logic remain in use. Tests assert the request's exact
line bytes and byte cursor; no installed-provider discovery or filesystem Unicode
normalization determines the candidates. Resize must not issue a second discovery
request. Selection/filtering/cancellation/resize/undo must neither submit a command
nor create output files. Exact stdout, stderr and status are checked against a
self-contained stock-Zsh fixture after explicit submission; clean EOF verifies
terminal restoration. Failure artifacts retain actual streams, fixture responses,
input/resize ordering and the declared scenario.

An initial local run passed all four groups / ten scenarios in 3.124 seconds.
These bounded fixtures join normal discovery; repeated runs remain opt-in.
Twenty consecutive final-source runs passed (80 groups, 200 scenarios, no retries);
`target/m7-4-resize-stability-sv0d8zkw.log` retains results and source/runtime/build
identity.
Full integration passed native checks and 119 Python cases (118 passed, one
existing APFS-specific skip) in 102.248 s; raw output:
`target/m7-4-resize-integration-hhlwvrkh.log`.
This is PTY/screen-model evidence, not font/emulator acceptance or hosted-CI
evidence. The following slice addresses paste interruption and terminal hangup.

### M7.4 partial-paste interruption and terminal hangup

`tests/termination_boundaries_test.py` adds four groups / seven scenarios with
explicit outcomes:

| Event / phase | Expected preservation or termination |
|---|---|
| Ctrl-C, Ctrl-G or Escape bytes inside a partially delivered recognized paste | Literal payload bytes, not editor actions/signals; no execution, one atomic paste undo/redo, exact control/Unicode bytes after explicit submission |
| Actual untrapped SIGINT after a partial paste | Discard the received paste and old draft; prompt completion reports status 130; undo cannot resurrect either; a fresh valid paste executes exact recovery bytes only after explicit submission |
| Closing the owned PTY master during ordinary editing | Never submit the unexecuted draft; shell exits with status 1 on the initial arm64 macOS target; no owned process remains live before harness cleanup |
| Closing the master with a partially delivered paste | Discard both draft and received paste, create no sentinel/output file, and meet the same exit/process requirements |
| Closing the master during foreground execution | A real foreground child verifies TTY ownership, receives SIGHUP and records it through an atomic side-channel file; shell exits with status 1 and owned processes stop without driver cleanup signals |

Partial-paste readiness uses input-queue drain followed by new USR1 trap output.
Because the trap temporarily uses cooked terminal modes, the driver also waits
until `ICANON`, `ECHO` and `ISIG` are off before sending literal control bytes.
A printed readiness marker alone would race with mode restoration. No driver
sleep establishes any phase.

**Cancellation scope:** the SIGINT fixture stops the producer at cancellation;
it checks discarding the bytes already received, not draining arbitrary future
bytes from a producer that continues after the new prompt. Ctrl-C transmitted
inside a recognized bracketed paste is literal data, so it is intentionally a
different case from `kill(SIGINT)`.

Hangup calls `Session.hangup()`, which closes the actual owned master FD; it does
not simulate hangup by sending SIGHUP/TERM/KILL. The foreground helper keeps all
three streams attached to the TTY and writes readiness/HUP receipts atomically.
Process identity, terminal-close ordering, exit status and helper receipts are
retained in the action/process log. Positive checks finish **before** harness
cleanup and require an empty driver cleanup-signal log. Since the PTY is destroyed,
these cases do not claim to inspect terminal-mode restoration on that dead device;
new isolated sessions verify healthy restart and normal EOF restoration instead.

The session API rejects cached-screen matches and input writes after explicit
hangup. `allow_exit=True` waits may continue waiting for owned-process outcomes
after the shell exits, but still require their predicate and deadline. Three new
expected-failure harness cases verify stale-screen rejection, input rejection and
an impossible post-exit predicate with a 0.15-second deadline. Reports distinguish
an explicit `terminal_hung_up` from ordinary PTY EOF.

The four termination groups (seven scenarios) and three new harness-negative cases
passed twenty consecutive runs (140 groups, 200 scenarios), without retries.
Evidence: `target/m7-4-termination-stability-vr13epg0.log`, including source/
runtime/build identity. Repetition remains opt-in; normal discovery includes
the four termination groups and all 19 harness-negative cases. No product code
or terminal/working-day acceptance claim changed.
Full integration passed native checks and 126 Python cases (125 passed, one
existing APFS-specific skip) in 107.383 s; raw output:
`target/m7-4-termination-integration-qw1r2lvx.log`.

The selected local M7.4 corpus now has 15 positive groups / 91 scenarios: 71 split
deliveries, three paste-size boundaries, ten wrap/resize scenarios and seven
termination scenarios. All are in routine discovery. M7.4 remains open for
recorded hosted-CI evidence; local PTYs do not replace GUI or elapsed-use acceptance.

### F6b provider controls

Run `bash scripts/integration.sh provider_controls_test`. Nine real-shell/worker
groups cover enabled executable controls followed by disabled Git/Cargo/rustup/
Homebrew sentinels, static candidates, unaffected providers and shell/file fallback.
SSH uses a valid alias as the positive control, then a FIFO config: disabled
discovery must not block reading it. Automatic suggestions are observed through
an external proxy's completed real-worker requests without pressing Tab, including
the SSH FIFO case.

The same suite checks exact quoted mid-command local selection, effective help,
required-policy validation, protocol-2 request/reply rejection and doctor mismatch
diagnostics. Cached results, provider ghosts and in-flight responses are retired
on successful live trap reloads; malformed reloads preserve the last-good policy.
An independent real-worker Git prompt request with all providers disabled must
finish successfully. Its separate `git-prompt.log` proves disabling Git completion
does not disable prompt discovery, without mixing that work into completion
sentinels or requiring the best-effort interactive startup request to finish.

The initial final-validation attempt stopped on a premature prompt-log existence
assertion (eight groups passed, one failed). Evidence is retained in
`target/f6b-validation-cv662qqx.log` and the corresponding `-3lwa3z4g` artifact.
A first correction waited for the startup request's final event; its stability
run stopped at run 16 after no final event arrived within the test deadline
(`target/f6b-stability-jfdjntuy.log`, `-gp9x4lf2` artifact). Fifteen preceding passes
are not a passing 20-run gate. Startup prompt discovery is best-effort and subject
to the existing worker deadline/cancellation, so the final fixture uses a dedicated
real-worker positive control before opening the interactive test. Completion
sentinel checks remain unchanged; no timeout or product behavior was relaxed.

Final verification passed 20 consecutive nine-group runs (180 groups, no retries),
then native checks and 135 Python integration cases (134 passed, one existing
APFS-specific skip) in 114.084 s. `target/f6b-final-j_n2vqnd.log` retains source
hashes, release build identity and both results. An isolated positive protocol-3
doctor report is `target/f6b-doctor.json`; the suite's old-worker fixture separately
checks mismatch rejection. Historical protocol-2 evidence remains historical,
not a fresh acceptance claim for this protocol-3 bundle.

### F6c shared-schema option completion

`tests/completion_options_test.py` adds seven groups / 78 declared scenarios:

| Group | Scenarios | Oracle |
|---|---:|---|
| Scoped Git names | 11 | Complete long/short sets for restore/rebase/branch, root names, global/branch short-name collisions and absent unknown-subcommand names |
| Cargo names | 12 | Exact long and long+short sets across build/check/test/run/clippy/doc |
| Name replacement | 13 | Full active-token byte ranges, wrapper/pipeline/redirection contexts, quoted tokens, multibyte text before the token, preserved `=value` suffixes and no flag candidates for a token already containing `=value` |
| Git values and flags | 15 | Separate/inline long/short values, exact ref candidates/ranges/insertion and branch flags that must not consume a following ref |
| Cargo values | 11 | Package/bin/feature sets, later package constraints, inline/short heads, comma suffix preservation and opaque values that must not become names |
| Ended/unsafe/disabled roles | 9 | `--` and redirection remain file contexts; opaque/dynamic/unsupported-wrapper forms stay conservative; F6b disables provider names without disabling file fallback |
| Real menu selection | 7 | Option names and values selected without execution, exact restored cursor/undo/redo, retained suffix argv, NUL-separated stdout/empty stderr/status compared with stock Zsh |

The expected name lists and replacement bytes are literal test fixtures,
independent of the Rust schema. Scripted Git/Cargo tools supply deterministic
refs/metadata. Name-prefix tests require absent provider-execution logs (including
the wrapper sentinel); no installed-tool output determines the expected option
sets. The PTY cases use shell functions only to record explicitly submitted argv,
while discovery still goes through the real external worker.

Two initial test-development failures were oracle mistakes: searching for a short
`--` token matched an earlier option rather than the cursor's token, and expecting
an empty result under disabled Git forgot the required local file fallback. Both
were corrected without weakening provider-name or exact-byte assertions. Strict
Clippy also caught the new test module's placement before production items; it
was moved to the end, without adding a lint exemption.

This option-schema run does not assert duplicate-feature suppression or alternate
SSH `-F` alias discovery. Both have their own corpora below.
Protocol/deadline/framing limits and hosted/native-terminal acceptance
remain unchanged.

Final-source validation passed 27 Rust tests, strict locked Clippy, formatting,
release build/smoke checks and all 23 focused regression groups. Twenty consecutive
new-corpus runs passed (140 groups / 1,560 scenarios, no retries). Full integration
then passed native checks and 142 Python cases (141 passed, one existing
APFS-specific skip) in 120.890 s. `target/f6c-options-bruu71lq.log` retains these
results, source hashes and runtime/build identity. The post-validation 30-sample
combined performance report is `target/bench-f6c-options.json`.

### F6c Cargo feature duplicate suppression

`tests/cargo_feature_duplicates_test.py` adds seven groups / 54 declared scenarios:

| Group | Scenarios | Contract |
|---|---:|---|
| Components around the cursor | 12 | Exclude already-used names before/after the active component; retain the active name while editing; preserve empty components and delimiters |
| Aliases and quoting | 8 | Separate/inline `--features` and `-F`, quoted/mixed-quoted/escaped tokens and Unicode before/within the active token have exact byte replacement ranges and insertion |
| Other literal feature arguments | 13 | Recognized earlier/later feature flags contribute exclusions; other value roles, command separators, `--`, redirection filenames and dynamic values do not create false exclusions or execute input |
| Known package identity | 12 | Exact qualified duplicates are suppressed; bare/qualified aliases merge only for one eligible workspace package, including later package selection; ambiguous names, other packages, case differences and dependency spellings are not conflated |
| Disabled/ended provider | 3 | Disabled Cargo or options after `--` never invoke metadata discovery |
| Real menu selection | 5 | Completion updates only the active component, preserves other argv/suffixes and cursor, selects without execution, and undoes/redoes as one edit; stdout/stderr/status match stock Zsh |
| Duplicate-only no-match recovery | 1 | No-completions notice leaves the draft/cursor intact and creates no output; cancellation followed by explicit input executes healthy recovery |

The deterministic metadata fixture contains two workspace packages sharing a
feature name, an excluded dependency and a Unicode feature. Expected candidate
sets, logical preserved heads/tails and raw active-token ranges are test-owned.
Insertion quoting is checked with Python's independent shell-quoting utility,
not the product renderer or quoting helper. Actual PTY argv has an independent
literal expected-byte table and stock-Zsh oracle, with retained stdout/stderr.
Existing option-schema, context and F6b sentinel suites remain runnable.

This is comma-list candidate suppression, not automatic list cleanup, dependency
resolution or whitespace-list normalization. The active component is not itself
an exclusion; existing duplicates outside it are preserved in the selected token.
Unknown/ambiguous identities remain candidates rather than being guessed away.
Alternate SSH `-F` discovery has its own corpus below; hosted/native-terminal
acceptance remains separate.

Final validation passed 28 Rust tests, strict locked Clippy and formatting, then
20 consecutive feature-corpus runs (140 groups / 1,080 scenarios, no retries).
Full integration passed native checks and 149 Python cases (148 passed, one
existing APFS-specific skip) in 121.622 s. Evidence and source/runtime/build identity:
`target/f6c-feature-duplicates-6jm0nl67.log`. The post-validation 30-sample combined
performance report is `target/bench-f6c-feature-duplicates.json`.

### F6c literal SSH `-F` selection

`tests/ssh_config_selection_test.py` adds nine groups / 64 declared scenarios:

| Group | Scenarios | Contract |
|---|---:|---|
| Literal roots | 19 | Default, cwd-relative, absolute, quoted/attached, `=filename`, `none`, missing/empty and tilde paths; retained known hosts and exact quoted/Unicode alias replacement |
| Selector order and command boundaries | 17 | Last `-F`, post-destination flags, `--`, wrapper/pipeline/redirection handling, remote-command cutoff and jump-host value selection |
| `-F` path completion | 6 | Separate/attached values, literal leading `=`, attached literal `~/` and quoted Unicode file names have exact ranges and insertion |
| Includes and conditions | 2 | Relative Includes use `<home>/.ssh` rather than the alternate root's parent; absolute/home/glob paths, cycles, hidden names, literal aliases and conservative Host/Match handling; a FIFO default config proves no fallback read |
| Depth/file limits | 2 | Root depth 0 plus eight Include edges and 64 canonical files including the root have exact admitted alias sets |
| Config byte limits | 3 | Exactly 256 KiB accepted, one byte above rejected, and aggregate 1 MiB budget admits only the configs that fit |
| Dynamic/disabled roots | 6 | Unknown/dynamic selections do not use default aliases or evaluate input; SSH disablement does not read a selected FIFO |
| Real selection | 5 | Selected config/known-host candidates preserve path flags, quoted Unicode/apostrophe alias bytes, suffix argv, cursor and atomic undo/redo; no execution before submission |
| Stock OpenSSH short-argument check | 4 | Self-contained `ssh -G` files independently verify separate/attached/leading-`=` and repeated-`-F` rules without network or Match/exec |

Expected aliases, ranges and insertion strings are test-owned, not derived from
the scanner. The five PTY cases retain actual stdout/stderr and compare explicit
NUL-separated argv/status with stock Zsh. Executable `ssh` and wrapper sentinels
prove discovery does not start them; only the separate absolute `/usr/bin/ssh -G`
oracle deliberately executes OpenSSH, using its own safe configs.
The existing 8,192-directory-entry Include enumeration budget is unchanged;
the fixture exercises glob traversal, while depth/file/byte boundaries have
explicit admission assertions.

The initial focused run failed one PTY screen assertion because Python's quoting
utility and rzsh used different valid apostrophe escapes. Evidence remains in
`target/f6c-ssh-initial-6liwlzry.log` and the `-owpmuwa3` artifact. The corrected
fixture uses a literal expected insertion and adds an exact worker-byte check;
no production behavior or byte/argv assertion was relaxed.

The [feature guide](FEATURES.md#f6c-literal-ssh--f-discovery) publishes root and
Include resolution independently. Relative Includes deliberately do not follow
the selected file's directory. These tests do not authorize config evaluation,
network discovery or infer hosted/GUI acceptance.

Final validation passed 29 Rust tests, strict locked Clippy/formatting, release
build/smoke checks and 20 consecutive SSH-corpus runs (180 groups / 1,280 scenarios,
no retries). Full integration passed native checks and 158 Python cases (157 passed,
one existing APFS-specific skip) in 125.802 s.
`target/f6c-ssh-final-uyes8rgd.log` retains results and source/runtime/build identity;
the following 30-sample combined performance report is `target/bench-f6c-ssh.json`.
This closes the selected F6c local implementation gate, not hosted/native-terminal
or elapsed-use acceptance.

### F7a recent-directory recording and staging

`tests/recent_directories_test.py` adds six groups. The real-shell contracts are:

- Recording is off by default. Enabling observes actual prompt PWD; visits through
  both a builtin and a function record logical bytes, unchanged prompts do not
  reorder them, and failed `cd` does not invent a visit. Disable preserves state;
  list/clear are explicit operations, and new data files have mode 0600.
- Two live PTYs change directories concurrently using split start/finish command
  handshakes. The merged file retains both paths; a fresh recording-disabled
  session sees the same persisted recency without adding its own initial path.
- Five path cases cover a plain path, spaces/apostrophe/wide+combining Unicode,
  shell-substitution-looking text, a logical symlink and a removed directory.
  Opening, filtering, cancellation and selection leave completion sequence, PWD
  and `chpwd` hook bytes unchanged. Query+Enter is deliberately queued together.
  Selection stages exact safely quoted source, supports one-step undo/redo, and
  only explicit submission invokes Zsh. Resulting logical PWD/status match stock;
  `builtin cd` bypasses a shadow function while normal directory hooks run.
- A nonempty mid-cursor draft is rejected without mutation, while the action is
  discoverable without a default key. Empty/no-match picker Enter does not submit.
- A 500-entry fixture of paths not required to exist is searchable by recency and
  exact substring, with no validation/traversal of candidate directories or
  implicit execution.
- Malformed state is preserved and reported on explicit search. Holding the lock
  prevents optional recording without preventing a prompt; a later prompt retries
  an unchanged PWD after release. A FIFO state file is rejected without blocking.

Store inspection follows a fresh Ctrl-L redraw, not just the numbered command
event: `precmd` events occur before the new editor observes/records PWD. Cancellation
waits for the directory overlay to disappear, not only an unchanged empty input
row. These are readiness predicates, not synchronization sleeps.

Rust tests also cover raw invalid/newline bytes in stored paths and staged source,
deterministic navigation, concurrent locked merging, 500-entry truncation and
preservation of corrupt data. An initial store test exposed disk sync holding the
lock past its optional budget; the final implementation uses complete writes and
atomic rename, without promising power-loss durability. The initial PTY attempt
(`target/f7a-initial-co4vpt46.log` and retained artifacts) exposed stale-overlay
fixture synchronization and an error-path header assumption; both were corrected
without weakening PWD/byte/execution assertions.

`scripts/directory_bench.py --samples 30` measures a declared warm 500-entry store:
open, a ten-byte query, stage and Ctrl-G cancellation, with exact screen/cursor
predicates and no `cd` execution. Ownership scans occur before every timed action
and are separately reported, as in the multiline benchmark. The 16 ms p95 target
applies to this fixture, not arbitrary state files or recording/lock latency.
Recording remains opt-in regardless of benchmark results. F7b argument insertion
has its own action and corpus below.

Final validation passed 31 Rust tests, strict locked Clippy/formatting and release
build/smoke checks, followed by 20 consecutive directory-suite runs (120 groups,
no retries). Full integration passed native checks and 164 Python cases
(163 passed, one existing APFS-specific skip) in 129.200 s.
`target/f7a-validation-dl0908xv.log` retains the results and eight tested source
hashes. The subsequent 30-sample 500-entry picker run reports zero failures and
open/query/stage/Ctrl-G-cancel p95 1.812/2.003/1.626/2.159 ms, meeting the declared
16 ms target (`target/bench-f7a-directories.json`). The following combined fixture
also meets its existing targets with zero failures (`target/bench-f7a-combined.json`).
This closes F7a's selected local gate, not F7b or hosted/native-terminal acceptance.

### F7b recent-directory literal-argument insertion

`tests/directory_argument_test.py` adds eight groups:

- Twelve explicit command/argv fixtures cover bare, quoted, mixed-quoted,
  backslash-escaped and empty arguments, token start/end boundaries, a whitespace
  insertion slot, end-of-command insertion, `--`, and whole-token replacement
  of an inline `--target=old` argument. Surrounding byte strings remain exact.
- Literal assignment/recognized-wrapper prefixes and a wide/combining Unicode
  prefix exercise command preservation and byte versus display-cell offsets.
- A shell-looking path containing invalid UTF-8, a tab and Escape is inserted as
  quoted data. Safe screen escapes cannot become terminal sequences; explicit
  argv is byte-exact and substitution-looking path text never executes.
- Escape, Ctrl-G and no-match Enter restore the full draft/cursor without adding
  undo edits. The draft is pasted as one initial edit, so Undo-to-empty followed
  by Redo independently tests that cancellation did not alter the undo/redo stack.
- Twenty-one unsupported-context cases cover command/wrapper slots, dynamic
  values before/inside/after the target, globs, tilde, open quotes, trailing
  escapes, redirects, pipelines, comments, operators and grammar/modifiers.
  Each refusal preserves input/cursor/undo and executes no recorder or sentinel.
- Empty/malformed state leaves the draft intact; malformed bytes are preserved.
  Changing the on-disk list while open leaves the snapshot unchanged, and
  reopening sees the new list.
- The unbound action is discoverable through Alt-X/help without enabling
  recording, and it has no default key.
- Five hundred nonexistent recorded paths support recency navigation and
  filtering to the last entry. Selection remains a single edit with no candidate
  filesystem access or command execution.

Every positive selection checks no command-completion event, output file or PWD
change before explicit submission. One Undo restores all replaced source bytes
and the original cursor; Redo reapplies the edit. Submitted NUL-separated argv,
empty stderr and exit status match literal expected bytes and a stock-Zsh oracle.
Query+Enter is deliberately queued together. Cancellation waits for the overlay
to disappear, not merely an unchanged underlying input row.

Rust tests independently check that accepted ranges equal completion's whole-token
ranges, reject dynamic/incomplete/grammar contexts, and preserve all buffer stacks
for cancel/no-match. Raw/newline path bytes are covered in the picker replacement
test even where a single-row PTY predicate is inappropriate.

The initial focused run (`target/f7b-initial-5lcp56gg.log` and six retained failure
artifacts) passed edit/argv contracts but failed cleanup assertions: a bare exit
after Ctrl-C inherited Zsh status 1. Fixtures now submit a successful recovery
command before checking normal exit. No product behavior or cancellation/byte
assertion was relaxed. The corrected focused suite passed all 28 F7b/F7a/context/
option groups in 12.366 s, and strict locked Clippy passed.

`scripts/directory_bench.py --mode argument --samples 30` measures open/query/
insertion/Ctrl-G cancellation over the same 500-entry warm-store workload, with
an actual mid-token draft and exact restored cursor. The original default `cd`
mode remains available for F7a regression checks. Both retain the declared
16 ms p95 target and report process-ownership bookkeeping separately.
These tests do not establish hosted/native-terminal acceptance or F8b.

Final-source validation passed 34 Rust tests, strict locked Clippy/formatting,
release build/smoke checks and 20 consecutive F7b runs (160 groups, no retries).
Full integration passed native checks and 172 Python cases (171 passed, one
existing APFS-specific skip) in 133.750 s. Evidence:
`target/f7b-validation-r2qhfpqp.log`, including eight tested source hashes.
The following 30-sample 500-entry insertion benchmark had zero failures and
open/query/insert/Ctrl-G-cancel p95 1.808/2.144/1.537/2.217 ms, all below 16 ms.
The default F7a benchmark regression and combined fixture also had zero failures
and met their targets. Reports: `target/bench-f7b-arguments.json`,
`target/bench-f7b-cd-regression.json` and `target/bench-f7b-combined.json`.
This closes F7b's selected local gate, not F8b or hosted/native-terminal acceptance.

### F8b atomic logical-line edits

`tests/line_operations_test.py` adds eight groups:

- Sixteen literal multiline cases cover all five operations, short/empty and
  equal-content neighbors, wide/combining Unicode, a joined emoji, tabs and
  invalid bytes. Test-owned before/after line arrays specify exact expected
  source and cursor; a further `!` insertion at the resulting cursor is checked
  through exact executed argument bytes rather than only screen coordinates.
- Seven whole-command fixtures cover a sole unterminated line, a trailing
  newline's empty final line, insertion at either boundary and a cursor directly
  on the separator. Explicit submission checks command ordering and output.
- Boundary move no-ops add no undo entry, preserve redo, and never recall
  chronological history. Empty-draft duplicate/above/below add exactly one newline
  without submitting.
- Preferred-column reset is checked through a later vertical move/insertion.
  Narrow/wide resize checks duplication of an entire soft-wrapped logical line,
  then a line swap with the same cursor ownership.
- Escape/Ctrl-G cancel action and history overlays without edits or paste-undo
  loss. Overlay keys retain their own dispatch even when bound to edits outside.
- Help/registry exposes all five names with no default keys; Alt-X invokes the
  selected line action without submission.

Each successful edit is followed by Undo-to-original, Undo-to-empty-paste,
Redo-original and Redo-edit, checking the byte cursor at each step. Recorder files
and command-event sequence prove no edit or query executes the draft. Explicitly
submitted stdout/stderr/status match expected NUL-separated argument bytes and a
stock-Zsh oracle. Buffer-level Rust tests independently split/join line contents
at every grapheme boundary of varied fixtures, compare all five operations,
assert safe cursors and check that boundary no-ops preserve full undo/redo/column
state. CRLF creation at an EOF-line boundary also has an explicit safe-cursor rule.

The initial focused run is retained in `target/f8b-initial-e0nlf9ap.log` and six
artifacts. Five failures occurred before any line edit: pyte 0.8.2 cannot represent
the joined emoji's full glyph. The local expected screen projection now uses its
two-cell base glyph, while raw PTY output must contain the **full** joined sequence
and executed-byte/cursor tests still assert every original byte. This is not GUI
emoji acceptance. The sixth failure came from an empty first logical row matching
an old frame after Ctrl-C; fixtures now wait for the numbered cancellation event
before the recovery command. No production edit behavior or byte assertion was
relaxed. The corrected focused F8b/F8a/feature corpus passed 25 groups in 10.972 s.

`scripts/line_operations_bench.py --samples 30` measures the five operations
separately in the middle of a 65,536-byte, 513-logical-line Unicode-heavy draft
at byte 32,760 / logical-line index 256. A genuine changed-neighbor-row plus
cursor predicate is required, not a stale unchanged current-line row.
Every edit is undone to the exact local baseline before the next measurement.
The declared target is 16 ms p95 per action. Ownership scans run before every
timed action and are separately reported; no draft is executed. This is not the
combined runner's append-only eight-byte burst and does not claim arbitrary
draft/terminal latency or GUI paint. A two-sample development smoke passed
(`target/bench-f8b-smoke.json`); it does not substitute for the final 30-sample run.

Final-source validation passed 36 Rust tests, strict locked Clippy/formatting,
release build/smoke checks and 20 consecutive F8b runs (160 groups, no retries).
Full integration passed native checks and 180 Python cases (179 passed, one
existing APFS-specific skip) in 139.781 s. Evidence:
`target/f8b-validation-jgbnpnqn.log`, including seven tested source hashes.
The following 30-sample middle-edit run has zero failures and all five action
p95 values below 16 ms (`target/bench-f8b-lines.json`); one insert-above maximum
was 20.935 ms, above the p95 threshold but not a maximum-latency acceptance bound.
F8a navigation regression and combined performance also pass with zero failures
(`target/bench-f8b-navigation.json`, `target/bench-f8b-combined.json`).
This closes the selected F8b local gate, not hosted/native-terminal or elapsed-use
acceptance.

### M8a source/build identity and local relocation

Run `target/test-venv/bin/python scripts/package_bundle.py` for the actual isolated
archive gate. It reuses M7.2 snapshot/environment machinery, not existing build
outputs, and retains report/log/source/manifest/archive evidence under a new
directory. The entire fresh source/build directory is renamed out of the way
while the `--archive` relocation suite runs, then restored for evidence. No
installation, account-shell modification or publication occurs.

`bundle_test.py` has seven groups that extract to a path with spaces, exercise
stock mode, move the tree to a space/Unicode path and verify:

- Complete source/toolchain/build identity, Cargo registry checksums/licenses,
  file sizes/modes/SHA-256 and aggregate manifest identity; every required notice
  and runtime component is included. The minimum macOS version comes from all
  shipped Mach-O load commands; non-system dependencies are rejected.
- Noninteractive, stock-ZLE and doctor/probe/module/worker/config checks use only
  the moved bundle's components. PATH contains separately installed Python and
  OS `dirname`/`mkdir` tools, **no developer tools or providers**.
- A real PTY edits a command, completes a quoted Unicode file through the real
  worker, holds multiline paste without execution, duplicates a logical line,
  undoes/redoes it, and submits exact recorder bytes. Personal `.zshrc` remains
  unchanged and unsourced.
- Missing/changed/mode-mismatched/symlink/extra components fail before executing
  input, with named diagnostics and structured doctor failure. Foreign worker
  overrides and protocol mismatches are rejected rather than mixing binaries.
- Explicit init never overwrites a config or modifies the bundle inventory.
  Archive extraction rejects traversal, links, unsupported entries and an
  existing destination; packaging also refuses existing output directories.

`bundle_contracts_test.py` adds five groups: source byte/mode/inventory/revision
changes affect identity, relocation does not affect artifact identity, generated
Cargo.lock identities are parsed conservatively using only the Python standard
library, ambient worker overrides are rejected, and unsafe native build paths
fail **before** tool invocation/shell interpolation.

The regular **release** integration suite uses an explicitly labelled assembly
fixture from current artifacts for quick regression tests. This is not an
isolated-source pass. A debug-only build skips that release-only assembly class;
the identity-contract tests still run. Only `package_bundle.py` creates a fresh
build and supplies the archive gate. The external harness uses `Session`'s
explicit launcher override; saved PTY reports identify that launcher and, when
present, the bundle ID/source hash/build provenance rather than mislabelling it
as the default development build.

Development failures exposed three real relocation details: passing host argv[0]
as `rzsh` inadvertently selects restricted-shell mode; environment `MODULE_PATH`
is deliberately not imported by Zsh; and executable-discovered Unicode paths
must be metafied before insertion into Zsh parameters. The final native patch
uses the actual executable's `libexec/zsh` layout, guards elevated execution,
and leaves `MODULE_PATH`'s security rule intact. The Unicode/space assertion was
not weakened. Initial evidence includes `target/m8a-native-2yrxp5rg.log` and the
`bundle_test...-_rqee7j0` PTY artifact. A separate macOS `/var` versus `/private/var`
fixture alias was corrected by canonicalizing the owned extraction root.
Python 3.9 compatibility also removed assumptions about `tomllib` and optional
Cargo source-cache checksum files; locked registry checksums come from the
strict generated lockfile format.

An initial isolated package and ten-run corpus pass are retained in
`target/m8a-validation-p3qll3xd.log` and `target/m8a-package-7241d8e22e/`.
That checkpoint passed 191 Python integration cases (190 passed, one APFS skip)
in 163.963 s before the final build-path guard/build-host metadata follow-up.
It is historical development evidence, not the final source-hash assertion.
The follow-up adds an explicit no-tool unsafe-path test and records Python/
build-host versions in the manifest; its final validation is retained separately.

Final evidence: `target/m8a-final-yhmyyaks.log`, with eight tested source hashes.
Formatting, strict locked Clippy and 36 Rust tests pass; the 23-group focused
suite passes, followed by an independent isolated release/archive/relocation run
and ten consecutive 12-group bundle/identity runs (120 groups, no retries).
Full integration passed native checks and 192 Python cases (191 passed, one
APFS-specific skip) in 147.969 s.
`target/m8a-final-package-0d9c3bdf4a/report.json` retains the source snapshot,
68.297 s fresh release build and 3.634 s source-hidden relocation pass.
Its final manifest binds 107 source files to 109 hashed payload files plus the
manifest, with 23 registry dependency notice sets. Source, bundle and archive
hashes were rechecked against that evidence; see [the exact bundle identity](BUNDLES.md#recorded-local-validation).

See [local bundles](BUNDLES.md) for runtime prerequisites, inventory consistency
versus authenticity, local-only licensing limits and extraction/build-path scope.
Neither packaging tests nor archive hashes establish signing/notarization,
native-terminal/elapsed-use acceptance or M8b installation/rollback.

### M8b disposable-home install/rollback/removal

`tests/install_bundle_test.py` has twelve groups. It creates unique homes below
`target/`, including spaces/Unicode, never selecting the operator's real HOME.
The default release-only A/B assembly fixtures are labelled metadata variants,
not independent binary builds. `--archive-a A --archive-b B` selects two actual
archives and requires distinct full bundle identities.

The corpus checks:

- Install → upgrade → rollback → rollback → remove → uninstall, checking
  selected/previous IDs, runnable launchers and immutable old payload inventory.
- Config, saved abbreviations, history and three personal startup files retain
  exact bytes and modes after each management operation. Malformed personal
  config does not contaminate staged doctor's private validation profile.
- Unrelated public launchers/prefixes and symlinked prefix/parent directories are
  refused, retaining foreign bytes. Changed control modes and extra/modified
  version files block removal/uninstall.
- Corrupt archived payloads and failed staged validation cannot activate a
  version. Recovery is explicit; a pending transaction blocks further mutations.
- A child signals checkpoint readiness through a pipe, stops itself, and is
  killed with SIGKILL at partial extraction, after staged doctor validation,
  before selection commit, or after commit. No Python exception-cleanup handler
  can make the test pass. Old selection remains launchable after uncommitted
  kills; recovery aborts staging. Committed installs are retained, and committed
  removal/uninstall resumes safely.
- Malformed/unsafe-transition journals, foreign extraction data and modified
  unregistered-version contents cause recovery to refuse and preserve those
  bytes/journals. Tests remove only their own injected fixtures before retrying.
- Two real `Session` instances through the managed public entry verify old root/
  worker pinning, FD >=10 and live shared leases across selector → Bash → Python
  → Zsh. Both remove and uninstall refuse during old-shell use. After upgrade,
  old-shell completion still works; a new session and an explicit public-entry
  launch from the old session select B. After all matching sessions exit,
  removal succeeds.
- CLI cannot infer a home, rollback requires a previous version, and reinstalling
  the selected identity is idempotent.

The first refusal-fixture failure expected the missing owner marker but encountered
the stricter directory-mode check. Giving that test-owned foreign prefix mode
0700 exercises the intended marker refusal; no production safety check was
relaxed. The corrected expanded focused run passed eleven groups in 35.302 s,
before adding the corrupt-archive case.

Final evidence: `target/m8b-validation-a4vjop6v.log`, with six tested source
hashes. All five consecutive 12-group fixture lifecycle runs passed (60 groups,
no retries), followed by a fresh isolated archive build/source-hidden relocation
and the twelve-group actual old/new-archive gate (39.283 s). Full integration
passed native checks and 204 Python cases (203 passed, one APFS-specific skip) in
184.075 s. Formatting, strict locked Clippy and 36 Rust tests pass.
`target/m8b-package-0e1d8cb639/report.json` retains the new isolated build and
archive identity; its frozen source, payload/manifest and archive hashes were
independently rechecked along with the unchanged M8a archive A.
These results close the selected disposable-home lifecycle gate, not an operator
real-home install or external/runtime-performance acceptance.

Leases are cooperative and may be conservatively inherited by descendants.
They do not guard against deliberately closing the FD or same-user filesystem
tampering. The manager holds an exclusive lock through validation; concurrent
launches can report busy after two seconds. Process-checkpoint recovery is not a
claim of arbitrary-instruction/power-loss durability or automatic recovery of
incomplete final control-directory teardown. See [the management contract](BUNDLES.md#m8b-explicit-versioned-management-local-validation).

### Failure artifacts

On failure, new sessions write a unique directory under `target/test-artifacts/`:

- `terminal.bin`: raw output at the first failure, including escape sequences.
- `screen.txt`: the visible terminal grid at that failure.
- `terminal-final.bin` / `screen-final.txt`: output and screen after cleanup.
- `report.json`: expected condition/error, sent input in hex with timestamps,
  resize actions, completion events, cursor, dimensions and observed exit status.
   `failure_state` preserves the original event/cursor snapshot; process records,
  signals, survivors, cleanup errors, explicit terminal-hangup state and build
  metadata record final disposition.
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

Run `bash scripts/integration.sh harness_test` for the 19 harness failure tests.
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

### Explicit managed-launcher acceptance protocol

The 2026-12-08 runner extension accepts `prepare --launcher ABSOLUTE_ENTRY` for
managed public entries or relocated bundles. Preparation uses private
HOME/config/state/cache paths, records the entry's own `doctor --json` and full
bundle ID, and uses its build data rather than the checkout's build-info.
Launch repeats doctor and validates the actual shell's NUL-delimited startup
root/version/worker/PID/private-directory record. A manifest snapshot and
`shell-identity.json` persist the identity independently of later selection or
post-exit removal. Each checkpoint/report requires consistent identity evidence.
Neither successful commands nor visual verdicts can erase an identity failure.

`terminal_acceptance_test` now has eleven groups: the three original development
protocol groups and eight managed/direct-bundle groups. It uses labelled release
assembly fixtures and disposable installation/run homes, including spaces/Unicode.
The managed replay runs all eleven shared scenarios in the terminal protocol and
must still end **protocol-only**. Additional checks cover:

- CLI selection without checkout build outputs and with poisoned ambient config/
  worker overrides; the existing malformed installation-home config and startup
  file remain untouched.
- Prepared full-ID/doctor/build provenance, actual managed root/worker/PID and
  private paths, with stable A identity after selection changes to B and after
  A is removed following shell exit.
- Rejection when selection changes before launch, and a real `-ic` execution
  of the generated startup guard rejecting B when A was expected after preflight.
- Failed behavior review for altered startup identity records.
- Missing/non-bundle explicit-entry refusal without fallback and retained failed
  preparation diagnostics; an explicit direct-bundle entry also records its ID.
- Tmux command construction preserves the selected entry through the private
  run record and correctly quotes the space/Unicode run path. That test supplies
  a fake tmux executable/version and does not claim actual tmux execution.

The initial expanded ten-group suite passed in 21.912 s before adding the tmux
construction case. Final validation passed five consecutive eleven-group runs
(55 groups, no retries), 36 Rust tests, formatting and strict locked Clippy.
Full integration passed native checks and 212 Python cases (211 passed, one
APFS-specific skip) in 208.873 s. Evidence:
`target/managed-terminal-validation-mfb37c7h.log`, including six matching tested
implementation/harness hashes. All guided replays remain **protocol-only**.
A real CLI preparation using the retained M8b archive is saved in
`target/managed-terminal-prepare-example-dh0i9l8o/evidence.json` and
`target/terminal-runs/ghostty-lntgo9fb/`; it remains pending, unlaunched, with no
GUI screenshot or acceptance verdict. All test installations were disposable.
