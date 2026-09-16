# Implementation and acceptance ledger

Updated 2026-09-15. The working development bundle now includes the M0–M6
baseline. v1 is not signed off: M7 still requires real terminal validation and
ten working days of personal use. Nonmodal Fish-style editing is the default;
vi mode and ZLE plugin compatibility are outside this baseline.

| Milestone | Current state | Evidence / remaining gate |
|---|---|---|
| M0 Reproducible foundation | Automated gate passed on arm64 macOS | Pinned pristine submodule, Rust workspace, disposable native snapshots, isolated launcher, matching module/worker smoke loads, stock and noninteractive fallback |
| M1 Editor boundary | Automated gate passed; broader validation continues | Parser corpus/isolation, structured diagnostics, heredoc/backslash continuation, signal/trap key reads, bytes, job control, exclusive lifecycle and targeted C AddressSanitizer checks |
| M2 Rust editor | Implemented; automated coverage passed | Grapheme editing, undo/redo, multiline input, paste, resize, history, external editor; 84 KiB buffer regression; terminal paint/reflow matrix remains M7 |
| M3 Prompt/profile | Implemented; automated coverage passed | Async Git, status/duration, dark/light palette, independent TOML/init, last-good reload, doctor/init, worker timeout/crash/stale-result checks |
| M4 Abbreviations/highlighting | Implemented; automated coverage passed | Literal rules, command/anywhere contexts, cursor template, bypass, paste/heredoc suppression and undo; highlighting is conservative lexical coloring |
| M5 Suggestions/history | Implemented; automated coverage passed | Explicit whole/word acceptance, substring search including no matches, independent affinity ranking, shared Zsh history; retained 10,000-entry range and startup/input workload checked |
| M6 Completion | Initial providers implemented; automated coverage passed | Searchable menu, quoting, shell/files, Git, Cargo, rustup, Homebrew, SSH; bounded completion cache and 5,000-file fixture; richer provider coverage remains incremental work |
| M7 Daily-use v1 | Open; combined local workload targets passed | Ghostty, Kitty and tmux matrix; broader workloads; ten working days of personal use with no unresolved critical failures |

## Recorded checks

- 2026-09-15, M7.1 plus the first F6a delivery: rebuilt the release bundle with
  `env RZSH_BUILD_PROFILE=release bash scripts/build.sh`. Formatting, Clippy and
  all 16 existing Rust tests passed. `bash scripts/integration.sh` passed native
  module checks and ran 90 Python cases: 89 passed, one APFS-specific skip.
  Three new refresh tests cover five scenarios, including real filesystem cache
  bypass, exact argv, cancellation invalidation, editing and timeout recovery.
  Native build ID/profile/protocol match the M7.1 entry below; the native snapshot
  ID does not identify Rust source changes. Provider outcome/fallback work remains
  open. This run does not replace fresh-build/CI or real-terminal evidence.

- The final F1–F4 optimized run on 2026-09-14 passes formatting, Clippy, the
  existing 16 Rust tests and native module checks. Of 71 Python integration
  cases, 70 pass and one APFS-specific case is skipped. The feature and general
  performance fixtures each pass 30 samples with zero failures. This remains
  local automated evidence; M7's fresh-build/CI, terminal and elapsed-use gates
  are still open. Earlier entries below are historical run counts.

- The guided real-terminal acceptance runner adds an 11-checkpoint shared input
  sequence and three shell-protocol integration checks, including deliberate
  rejection cases. The full integration run now has 53 Python cases (52 passed,
  one existing APFS skip), plus the original native module integration check.
  Actual Ghostty/Kitty input, rendering and screenshots remain unverified: app
  access was denied for Ghostty, and Kitty/tmux were absent. See the
  [guided workflow](REAL_TERMINALS.md). This does not close M7.1 or M7.5.
- The initial screen/input-output harness ran against the existing development
  bundle: 50 Python integration cases (49 passed, one existing APFS skip), plus
  the original native module integration check. Six new scenarios cover screen
  cells/cursors, stream/status comparisons, paste/undo, completion and clean exit.
  This run does not establish a fresh-build or CI gate. See the
  [harness guide](INTEGRATION_TESTS.md).
- `RZSH_BUILD_PROFILE=release bash scripts/test.sh`: formatting and Clippy clean,
  16 Rust unit tests passed and original module lifecycle tests passed. The suite
  ran 45 integration cases (44 passed, one platform skip). Paste coverage includes CRLF normalization,
  oversized discard and signals during partial delivery. Long-word motion and
  highlighting avoid repeated scans of the entire boundary/token snapshot.
- Complete worker replies survive immediate EOF. Malformed/truncated replies
  retire the worker, fragmented replies are assembled correctly, and Ctrl-G
  cancels pending completion. A deterministic regression reproduced the EOF bug
  before the fix. Typeahead after Enter reaches the running command even when
  redraws are coalesced.
- Debug-to-release switching smoke-loaded both modules. The build regression
  test checks explicit archive and profile-stamp prerequisites for native links.
- `python3 scripts/asan.py`: four parser/bridge cases passed with C adapter
  AddressSanitizer instrumentation. The Zsh host and Rust archive are not
  instrumented; leak detection is disabled. This is a targeted boundary check.
- `target/bin/rzsh doctor`: host/module/probe, worker protocol and configuration
  checks passed; all five external provider executables are available here.
- Release benchmarks include 100 empty-profile samples and 30 combined samples
  with 10,000 history entries, a 64 KiB buffer and 5,000 files. Combined input
  latency is 11.388 ms at p95; initial startup/input/cached-completion targets met.
  See [measurement details](PERFORMANCE.md), including limits of the fixtures.
- One earlier completion timeout remains unexplained. The final 100-sample
  benchmark recorded zero failures. The EOF fix is not established as that
  timeout's cause. Failed benchmark samples now retain their stage/diagnostics
  and produce a nonzero exit status.
- APFS rejects non-UTF-8 filenames, so the actual filesystem fixture is skipped
  on macOS. Raw byte quoting, buffer preservation and PTY-to-Zsh byte transport
  are tested. Linux has not been validated.

The M1 gate is based on exercised behavior, not merely a displayed prompt.
Diagnostic ranges currently identify a line or EOF, not precise tokens through
alias expansion. Grammar fuzzing, full-program sanitization and more combinations
of nested traps/readers remain useful validation beyond the current gate.

## M7 testing and acceptance roadmap

These are the next implementation milestones within the existing M7 gate.
M7.1 passed its local automated gate on 2026-09-15; M7.2–M7.5 remain open.
Implement this roadmap in separate,
reviewable changes and record build identity, commands and results at each gate.

| Milestone | Outcome | Completion gate |
|---|---|---|
| M7.1 Trust the harness | Failures are detected, diagnosable and contained | Deliberate failure scenarios pass their expected-failure checks; owned processes are cleaned up |
| M7.2 Build and test from scratch | Results are reproducible without the current bundle | Fresh debug/release builds pass integration checks; CI runs them and retains diagnostics |
| M7.3 Migrate critical interactions | High-risk behavior uses explicit readiness and assertions | Selected legacy coverage is preserved with no fixed sleeps used for synchronization |
| M7.4 Exercise input boundaries | Fragmentation and event ordering preserve behavior | Deterministic boundary corpus passes and failures can be replayed |
| M7.5 Validate daily use | The development shell meets the existing v1 acceptance bar | Real-terminal matrix and ten-day log completed; no unresolved critical failures |

### M7.1 — Trust the harness

**Local gate passed, 2026-09-15:** `bash scripts/integration.sh` ran 87 Python
cases: 86 passed and one APFS-specific filename case was skipped. Native module
checks passed. This includes 16 harness tests (18 deliberate rejection scenarios)
with artifact, cleanup and healthy-recovery assertions. The release bundle uses
Zsh revision `73d317384c9225e46d66444f93b46f0fbe7084ef`, native build ID
`73d317384c9225e46d66444f93b46f0fbe7084ef-550a3d869590`, worker protocol 1.
This run changed the Python harness, not the previously validated Rust/native
implementation. Actual reports retain original failure snapshots and final
process disposition; the injected cleanup-error case retains its primary
assertion and records test-driver fallback cleanup. See
[the harness contract](INTEGRATION_TESTS.md#coverage-and-failures) for ownership
scope. This closes only M7.1's local gate, not CI or native-terminal acceptance.

Add failure-path integration scenarios around actual shell processes, using
`tests/support/session.py`. Exercise wrong command bytes/status, wrong screen
text/cursor, stale visible output, a hung command, unexpected shell termination,
and completion-pipe closure. A test which expects rejection must itself fail if
the harness accepts the bad result. Keep these checks separate from normal
editor scenarios so expected failures do not look like product regressions.

Harden deadlines and cleanup where those scenarios expose gaps. Cover failure
during startup as well as inside an established session. Track fixture-owned
shells, workers and foreground/background children so cleanup can be checked
without signaling unrelated processes. Ensure cleanup failures cannot hide the
original assertion.

**Gate:** each negative scenario produces the expected failure within its declared
deadline plus bounded cleanup time. Its artifact contains the expectation, actual
screen/streams, input actions, completion events and final process disposition.
Fixtures are removed after diagnostics are retained, owned children do not remain
running, and an immediately following healthy session passes. No editor internals
are mocked to establish this gate.

### M7.2 — Build and test from scratch

Create a fresh-build runner that stages an isolated source copy and starts without
native snapshots, Rust build outputs or a Python environment. For local validation,
include the working tree's intended uncommitted source changes; record that identity
alongside the pinned Zsh revision. Preserve the developer's existing `target/` and
personal shell configuration. Install pinned test dependencies and record compiler,
Python, OS/architecture, build profile and build-info metadata.

Use that runner in CI on the initial supported arm64 macOS target, with debug and
release coverage. Keep integration execution separate from the existing formatting,
lint and unit-test stages so failures have a clear source. Retain build logs and
failure artifacts even if startup fails; missing prerequisites must fail clearly.
The CI service/runner must match the repository's actual hosting setup when this
milestone is implemented. Linux validation remains a separate platform claim.

**Gate:** both profiles pass from an empty build area locally and in a recorded CI
run. A deliberately failing scenario in a temporary validation branch produces a
failed job with downloadable diagnostics; remove that deliberate failure afterward.
Do not use automatic retries to turn a failed gate green. If a suitable CI runner
is unavailable, record that portion as blocked rather than marking M7.2 complete.

### M7.3 — Migrate critical interactions

Extend the new session API only as needed, then migrate these scenario groups:

- Foreground readiness, Ctrl-Z/`fg`/Ctrl-C, `read -k`, timed reads and typeahead.
- Worker timeout/crash, cancellation, fragmented replies and stale results.
- History navigation/search/suggestion acceptance, shared history and trap redraws.

Use explicit fixture readiness events and current screen predicates. Preserve
terminal streams for TTY-sensitive commands. Before replacing an old assertion,
map its behavioral contract to a new assertion, including output, status, side
effects and terminal restoration where applicable. Remove redundant legacy cases
only after their replacement passes. Keep remaining legacy coverage runnable.

**Gate:** every selected contract has a mapped replacement, no fixed sleep is used
to establish readiness in migrated cases, and all migrated scenarios pass 20
consecutive runs plus the full integration suite. Repetition is a stability check,
not proof of race freedom; investigate every failure and retain its artifacts.

### M7.4 — Exercise input boundaries

Add table-driven scenarios for split UTF-8 input, split escape sequences and paste
delimiters, paste-size boundaries, Unicode at wrap edges, and narrow/wide resize
while editing or displaying a completion menu. Include interruption during paste
and terminal hangup during editing and command execution. Define the expected
discard/preservation and process outcome for each termination path.

For short inputs, exercise each byte split; use representative splits for large
pastes. A PTY write boundary does not guarantee an editor read boundary: distinguish
chunked delivery from scenarios that establish an intermediate state before sending
the next chunk. Explicitly model any escape-key timeout semantics. Record input
bytes, event ordering and seeds for any bounded generated cases. Compare equivalent
deliveries for identical execution results and final screen/cursor state. Compare
self-contained Zsh syntax with the bundled stock shell where appropriate.

**Gate:** the declared boundary corpus passes in CI, each failure yields a replayable
scenario, and every discovered product bug gets a minimized regression case. Keep
longer generated runs opt-in; they must not replace deterministic regressions or
silently expand the routine CI time budget.

### M7.5 — Validate daily use

Complete [ACCEPTANCE.md](ACCEPTANCE.md) in Ghostty and Kitty, directly and through
tmux. Record terminal versions, fonts/width settings, build identity and results.
Exercise full-screen programs, external editing, wrapping/reflow, paste, jobs,
signals and restoration. Preserve failures as automated regressions where possible;
retain a manual reproduction when the emulator cannot represent the behavior.

Extend the existing workload measurements to Unicode-heavy buffers, editing in the
middle, larger directories and slow/network filesystems as available. Record fixture
sizes and unavailable environments explicitly. Investigate the previously unexplained
completion timeout using retained diagnostics. Keep latency measurements separate
from correctness deadlines and retain the targets in [PERFORMANCE.md](PERFORMANCE.md).

**Gate:** all required terminal matrix cells have recorded results, workload evidence
meets the applicable targets, and ten actual working days of use are logged with no
unresolved critical failures. Treat lost input/history, unintended command execution,
shell crashes and broken job control/terminal restoration as critical. A later fix
requires rerunning affected scenarios and matrix cells; automated runs cannot fill
the elapsed-use log. Any unresolved timeout must have an explicit release disposition.

### Sequencing and scope

Start with M7.1, then M7.2, then migrate the selected contracts in M7.3 before
expanding the boundary corpus in M7.4. Real-terminal testing and the use log may
start earlier on an identified build; final M7 sign-off requires all five gates.
Do not attach calendar dates until runner access and the first fresh build are
established. Each milestone should end with a small evidence entry in this ledger.

Feature work is tracked separately in [FEATURE_MILESTONES.md](FEATURE_MILESTONES.md).
F1–F4 are implemented in the development bundle. The
[next delivery plan](NEXT_MILESTONES.md) designs completion recovery (F6),
directory navigation (F7), multiline editing (F8), a proposed post-v1 relocatable
bundle (M8), and finally optional vi (F5). These do not add gates to the existing v1 baseline.
Vi editing is the very last priority, after all other selected work including
M8 install/rollback. New milestones precede vi unless explicitly reprioritized.
ZLE plugin compatibility and system-wide installation remain outside this v1 scope.

No elapsed-use days or terminal applications have been marked passed on the
strength of PTY tests alone. The launcher remains a development opt-in and no
account shell or existing personal startup file has been changed.
