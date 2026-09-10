# Implementation and acceptance ledger

Updated 2026-09-10. The working development bundle now includes the M0–M6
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
| M7 Daily-use v1 | Open | Ghostty, Kitty and tmux matrix; larger workloads; ten working days of personal use with no unresolved critical failures |

## Recorded checks

- `RZSH_BUILD_PROFILE=release bash scripts/test.sh`: formatting and Clippy clean,
  14 Rust unit tests passed and original module lifecycle tests passed. The final
  `python3 -m unittest discover -s tests -p '*_test.py' -v` ran 43 integration
  cases (42 passed, one platform skip). Paste coverage includes CRLF normalization,
  oversized discard and signals during partial delivery. Long-word motion and
  highlighting avoid repeated scans of the entire boundary/token snapshot.
- Debug-to-release switching smoke-loaded both modules. The build regression
  test checks explicit archive and profile-stamp prerequisites for native links.
- `python3 scripts/asan.py`: four parser/bridge cases passed with C adapter
  AddressSanitizer instrumentation. The Zsh host and Rust archive are not
  instrumented; leak detection is disabled. This is a targeted boundary check.
- `target/bin/rzsh doctor`: host/module/probe, worker protocol and configuration
  checks passed; all five external provider executables are available here.
- `python3 scripts/bench.py --samples 30`, with both empty and 10,000-entry
  histories: initial release fixture targets met in the completed batches.
  See [measurement details](PERFORMANCE.md), including limits of the fixtures.
- One earlier completion timeout remains unexplained. A subsequent 100-cycle
  prompt/cancel/completion stress run passed without recurrence. Track further
  occurrences during M7; this has not been declared fixed.
- APFS rejects non-UTF-8 filenames, so the actual filesystem fixture is skipped
  on macOS. Raw byte quoting, buffer preservation and PTY-to-Zsh byte transport
  are tested. Linux has not been validated.

The M1 gate is based on exercised behavior, not merely a displayed prompt.
Diagnostic ranges currently identify a line or EOF, not precise tokens through
alias expansion. Grammar fuzzing, full-program sanitization and more combinations
of nested traps/readers remain useful validation beyond the current gate.

## Next acceptance work

1. Run the matrix in [ACCEPTANCE.md](ACCEPTANCE.md) in Ghostty and Kitty, directly
   and through tmux. Record terminal versions, font/width settings and failures.
2. Extend the recorded 10,000-entry history, 84 KiB editable buffer, oversized
   paste and 5,000-file directory checks to combined workloads and slow/network
   filesystems. Measure input latency at those sizes and investigate any further
   completion timeouts.
3. Extend provider fixtures for command wrappers and option values, SSH
   Include/Match, Homebrew casks and additional Git/Cargo flags as needed.
4. Record ten working days of real personal use, fixing and retesting critical
   editing, syntax, history, signal and terminal-restoration failures before v1.

No elapsed-use days or terminal applications have been marked passed on the
strength of PTY tests alone. The launcher remains a development opt-in and no
account shell or existing personal startup file has been changed.
