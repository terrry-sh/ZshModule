# Performance and workload checks

## Standalone Zsh 5.9.3 release, 2026-12-27

Native snapshot `b028730f2476139d657ff4e329ff5c9a6f9781f7-9e5e9a9cb589`,
arm64 macOS 27.0. Thirty isolated PTY samples in the repository with no
seeded history or paste, zero failures. `just bench --samples 30` reproduces
the workload. Times measure receipt of PTY output, not terminal paint.

| Workload | Median (ms) | p95 (ms) |
|---|---:|---:|
| Startup | 17.116 | 25.438 |
| Eight-byte key burst | 0.182 | 0.415 |
| First `git sw` completion | 31.907 | 34.384 |
| Cached completion | 0.159 | 0.377 |

## F8b atomic middle-of-buffer line operations, 2026-12-04

Release on arm64 macOS 27.0, native snapshot
`73d317384c9225e46d66444f93b46f0fbe7084ef-be21f38334e3`, protocol 3.
Seven source hashes in `target/f8b-validation-jgbnpnqn.log` identify this Rust
implementation. Benchmarks ran sequentially after stability/full integration,
without concurrent heavy validation.

The new workload edits the middle of a 65,536-byte, 513-logical-line Unicode-heavy
draft, with an ASCII target at byte 32,760 / logical-line index 256. One isolated
80×24 PTY session provides 30 samples per action, suggestions off. Changed
neighbor-row and cursor predicates prove an edit frame; each operation is undone
to the baseline before the next sample. No draft is executed. This is distinct
from the combined runner's append-only input burst.

| Middle-of-buffer action | Median | p95 | Maximum |
|---|---|---|---|
| Duplicate line | 10.460 ms | 10.958 ms | 10.978 ms |
| Move line up | 11.117 ms | 11.683 ms | 11.697 ms |
| Move line down | 11.214 ms | 11.772 ms | 11.862 ms |
| Insert line above | 11.134 ms | 11.815 ms | 20.935 ms |
| Insert line below | 10.303 ms | 10.863 ms | 11.697 ms |

Zero failures; all meet the declared **16 ms p95** target. The 20.935 ms
insert-above maximum is retained; meeting p95 does not imply every sample is
under 16 ms. Ownership scans before timed actions are excluded and separately
reported: 150 scans, median/p95/max 22.738/24.546/25.561 ms. Buffer edits and redraw
remain timed. Raw report: `target/bench-f8b-lines.json`.

The existing F8a 64-KiB/512-line navigation fixture followed, with zero failures:
up-short/up-long/down-short/down-long p95 12.768/12.211/12.829/11.730 ms, all
within its 16 ms target. Its 120 excluded ownership scans have median/p95/max
22.486/24.089/25.356 ms. Raw report: `target/bench-f8b-navigation.json`.

The combined fixture then ran 30 samples with 10,000 history entries,
65,536-byte buffer, 5,000 local files and default settings:

| Combined operation | Median | p95 | Maximum |
|---|---|---|---|
| Startup | 25.865 ms | 26.872 ms | 30.663 ms |
| Eight-byte input burst | 4.292 ms | 4.354 ms | 4.357 ms |
| Cold static completion | 32.714 ms | 32.756 ms | 32.758 ms |
| Cached completion | 0.114 ms | 0.123 ms | 0.123 ms |
| 64 KiB paste | 87.042 ms | 89.086 ms | 89.647 ms |

Zero failures; existing 150/16/50 ms p95 startup/input/cached-completion targets
remain met (`target/bench-f8b-combined.json`). These are warm-cache PTY receipt
measurements, not GUI paint, arbitrary draft/line shapes, cold-cache behavior or
a controlled speedup comparison. No default bindings or vi mode are enabled.

Reproduce after a release build:

```sh
target/test-venv/bin/python scripts/line_operations_bench.py --samples 30 \
  --output target/bench-f8b-lines.json
target/test-venv/bin/python scripts/multiline_bench.py --samples 30 \
  --output target/bench-f8b-navigation.json
target/test-venv/bin/python scripts/bench.py --samples 30 \
  --history-count 10000 --buffer-bytes 65536 --directory-count 5000 \
  --output target/bench-f8b-combined.json
```

## F7b recent-directory argument insertion, 2026-12-04

Release on arm64 macOS 27.0, native snapshot
`73d317384c9225e46d66444f93b46f0fbe7084ef-be21f38334e3`, protocol 3.
Eight source hashes in `target/f7b-validation-r2qhfpqp.log` identify this Rust
implementation. The following benchmarks ran sequentially after stability/full
integration, without concurrent heavy validation.

The insertion fixture uses a warm 500-entry local store, one 80×24 PTY session,
recording/suggestions off and 30 samples per operation. The cursor starts inside
`OLDSUFFIX` in `print before OLDSUFFIX tail`; selection replaces that whole
argument and leaves the suffix intact. Each iteration undoes back to the original
draft/cursor; cancellation also restores them. No selection is executed.

| Argument-picker operation | Median | p95 | Maximum |
|---|---|---|---|
| Open 500-entry store | 1.690 ms | 1.808 ms | 1.836 ms |
| Query 500 entries | 1.984 ms | 2.144 ms | 2.220 ms |
| Insert literal argument | 1.470 ms | 1.537 ms | 1.577 ms |
| Ctrl-G cancellation | 2.053 ms | 2.217 ms | 2.223 ms |

Zero failures; all meet the declared 16 ms p95 target. Process-ownership scans
before every timed action are excluded and separately reported: 120 scans,
median/p95/max 22.388/24.656/25.595 ms. Product store reading, context/range
validation and filtering remain inside the measurements.
Raw report: `target/bench-f7b-arguments.json`.

The same runner's default F7a `cd` mode then passed 30 samples per operation with
zero failures and open/query/stage/Ctrl-G-cancel p95
1.696/1.929/1.566/2.069 ms, all below 16 ms
(`target/bench-f7b-cd-regression.json`). Its 120 excluded ownership scans report
median/p95/max 22.419/24.061/24.782 ms.

The combined fixture followed: 30 samples, 10,000 history entries, 65,536-byte
buffer, 5,000 local files and default settings.

| Combined operation | Median | p95 | Maximum |
|---|---|---|---|
| Startup | 25.211 ms | 27.462 ms | 28.054 ms |
| Eight-byte input burst | 4.376 ms | 4.707 ms | 4.751 ms |
| Cold static completion | 32.700 ms | 32.844 ms | 33.677 ms |
| Cached completion | 0.116 ms | 0.139 ms | 0.159 ms |
| 64 KiB paste | 87.070 ms | 91.570 ms | 107.681 ms |

Zero failures; the existing 150/16/50 ms p95 startup/input/cached-completion targets
remain met (`target/bench-f7b-combined.json`). These are warm-cache PTY receipt
measurements, not GUI paint, recording/lock latency, Escape decoding latency,
arbitrary query/draft/filesystem guarantees or a controlled speedup comparison.
Recording remains opt-in and neither directory action receives a default key.

Reproduce after a release build:

```sh
target/test-venv/bin/python scripts/directory_bench.py --mode argument --samples 30 \
  --output target/bench-f7b-arguments.json
target/test-venv/bin/python scripts/directory_bench.py --samples 30 \
  --output target/bench-f7b-cd-regression.json
target/test-venv/bin/python scripts/bench.py --samples 30 \
  --history-count 10000 --buffer-bytes 65536 --directory-count 5000 \
  --output target/bench-f7b-combined.json
```

## F7a recent-directory picker, 2026-12-04

Release on arm64 macOS 27.0, native snapshot
`73d317384c9225e46d66444f93b46f0fbe7084ef-be21f38334e3`, protocol 3.
The eight source hashes in `target/f7a-validation-dl0908xv.log` distinguish this
implementation from earlier Rust bundles sharing that native ID. Benchmarks ran
sequentially after stability/full integration, without concurrent heavy validation.

The dedicated picker fixture uses 500 recorded paths in a warm local store, one
80×24 PTY session, suggestions/recording off and 30 samples per operation.
It searches for `visit-0499`, stages but never executes `cd`, and cancels using
Ctrl-G. Exact screen/cursor predicates verify receipt, not GUI paint.

| Picker operation | Median | p95 | Maximum |
|---|---|---|---|
| Open 500-entry store | 1.637 ms | 1.812 ms | 1.847 ms |
| Query 500 entries | 1.864 ms | 2.003 ms | 2.027 ms |
| Stage quoted cd | 1.505 ms | 1.626 ms | 1.629 ms |
| Ctrl-G cancellation | 1.997 ms | 2.159 ms | 2.202 ms |

Zero failures; all meet the declared 16 ms p95 target. Process-ownership scans
occur before every timed action and are reported separately: 120 scans,
median/p95/max 23.261/25.521/27.833 ms. Store reading and filtering remain inside
the measurements. This does not measure recording/lock contention, cold storage,
arbitrary paths/queries or Escape's decoding delay. Recording remains opt-in.
Raw report: `target/bench-f7a-directories.json`.

The existing combined fixture followed: 30 samples, 10,000 history entries,
65,536-byte buffer, 5,000 local files and default settings.

| Combined operation | Median | p95 | Maximum |
|---|---|---|---|
| Startup | 26.931 ms | 28.549 ms | 29.000 ms |
| Eight-byte input burst | 4.421 ms | 4.838 ms | 4.865 ms |
| Cold static completion | 32.724 ms | 32.762 ms | 32.786 ms |
| Cached completion | 0.118 ms | 0.126 ms | 0.141 ms |
| 64 KiB paste | 88.528 ms | 90.516 ms | 91.189 ms |

Zero failures; the existing 150/16/50 ms p95 startup/input/cached-completion targets
remain met. This is a warm-cache PTY regression check, not a controlled speedup
comparison or a claim about arbitrary filesystems.
Raw report: `target/bench-f7a-combined.json`. Reproduce after a release build:

```sh
target/test-venv/bin/python scripts/directory_bench.py --samples 30 \
  --output target/bench-f7a-directories.json
target/test-venv/bin/python scripts/bench.py --samples 30 \
  --history-count 10000 --buffer-bytes 65536 --directory-count 5000 \
  --output target/bench-f7a-combined.json
```

## F6c SSH selection follow-up, 2026-12-04

The combined fixture ran after SSH stability/full integration, without concurrent
heavy validation: release on arm64 macOS 27.0, 30 samples, 10,000 history entries,
65,536-byte buffer, 5,000 local files and all providers enabled. Native snapshot
remains `73d317384c9225e46d66444f93b46f0fbe7084ef-be21f38334e3`, protocol 3;
source hashes in `target/f6c-ssh-final-uyes8rgd.log` identify this implementation.

| Operation | Median | p95 | Maximum |
|---|---|---|---|
| Startup | 26.152 ms | 27.325 ms | 27.802 ms |
| Eight-byte input burst | 4.309 ms | 4.722 ms | 4.928 ms |
| Cold static completion | 32.711 ms | 32.760 ms | 32.780 ms |
| Cached completion | 0.115 ms | 0.133 ms | 0.146 ms |
| 64 KiB paste | 86.832 ms | 90.261 ms | 90.979 ms |

Zero failures; the existing 150/16/50 ms p95 startup/input/cached-completion targets
remain met. This is the default static-Git combined workload, not a benchmark of
all SSH configs or blocked filesystems, GUI paint or a controlled speedup
comparison. SSH path/Include correctness and provider non-execution come from
the explicit fixtures, not timing. Raw report: `target/bench-f6c-ssh.json`;
reproduce with the combined command below, changing its output path.

## F6c Cargo duplicate-feature follow-up, 2026-12-02

The existing combined fixture ran after feature stability/full integration,
without concurrent heavy validation: release on arm64 macOS 27.0, 30 samples,
10,000 history entries, 65,536-byte buffer, 5,000 local files and all providers
enabled. Native snapshot remains
`73d317384c9225e46d66444f93b46f0fbe7084ef-be21f38334e3`, protocol 3; source hashes
in `target/f6c-feature-duplicates-6jm0nl67.log` identify the tested implementation.

| Operation | Median | p95 | Maximum |
|---|---|---|---|
| Startup | 25.907 ms | 26.585 ms | 27.739 ms |
| Eight-byte input burst | 4.312 ms | 4.395 ms | 4.530 ms |
| Cold static completion | 32.711 ms | 32.757 ms | 32.775 ms |
| Cached completion | 0.111 ms | 0.122 ms | 0.127 ms |
| 64 KiB paste | 86.506 ms | 87.757 ms | 89.124 ms |

Zero failures; the existing 150/16/50 ms p95 startup/input/cached-completion targets
remain met. This checks the default combined workload, not every Cargo metadata
size/list shape, GUI paint or a controlled speedup comparison. Exact feature
suppression is established by the candidate-set and real-shell tests, not timings.
Raw report: `target/bench-f6c-feature-duplicates.json`; reproduce with the combined
command below, changing its output path.

## F6c shared-option-schema follow-up, 2026-12-02

The same combined fixture ran after the option-corpus stability/integration checks,
without concurrent heavy validation: release on arm64 macOS 27.0, 30 samples,
10,000 history entries, 65,536-byte buffer, 5,000 files and all providers enabled.
Native snapshot remains `73d317384c9225e46d66444f93b46f0fbe7084ef-be21f38334e3`,
protocol 3; tested Rust source hashes in `target/f6c-options-bruu71lq.log`
distinguish this implementation from the earlier F6b run.

| Operation | Median | p95 | Maximum |
|---|---|---|---|
| Startup | 26.049 ms | 27.217 ms | 28.193 ms |
| Eight-byte input burst | 4.314 ms | 4.363 ms | 4.519 ms |
| Cold static completion | 32.721 ms | 32.790 ms | 32.796 ms |
| Cached completion | 0.117 ms | 0.138 ms | 0.157 ms |
| 64 KiB paste | 86.836 ms | 89.465 ms | 90.868 ms |

Zero failures; existing 150/16/50 ms p95 startup/input/cached-completion targets
remain met. This is warm-cache PTY receipt, not GUI paint, a controlled speedup
comparison, or a benchmark of every new option-prefix/value context. Sentinel
tests, not timings, establish absence of provider execution for name prefixes.
Raw report: `target/bench-f6c-options.json`; reproduce with the combined command
below, changing its output path.

## F6b provider-policy follow-up, 2026-12-02

Release build on arm64 macOS 27.0, native snapshot
`73d317384c9225e46d66444f93b46f0fbe7084ef-be21f38334e3`, protocol 3.
The existing combined fixture ran after stability/integration validation, without
concurrent heavy validation: 30 samples, 10,000 history entries, a 65,536-byte buffer
and 5,000 local files; default policy enables all providers.

| Operation | Median | p95 | Maximum |
|---|---|---|---|
| Startup | 29.909 ms | 30.519 ms | 30.765 ms |
| Eight-byte input burst | 4.730 ms | 4.819 ms | 5.033 ms |
| Cold static completion | 32.788 ms | 32.854 ms | 32.855 ms |
| Cached completion | 0.148 ms | 0.164 ms | 0.170 ms |
| 64 KiB paste | 90.315 ms | 92.152 ms | 92.717 ms |

Zero failures; the existing 150/16/50 ms p95 startup/input/cached-completion
targets remain met. This is PTY output receipt with warm OS caches, not GUI paint
or a controlled speedup comparison. It does not measure live reload latency,
all disabled-provider combinations or arbitrary filesystem/provider workloads.
Provider non-execution is established by sentinel tests, not latency.

Raw report: `target/bench-f6b-combined.json`. Reproduce after a release build:

```sh
target/test-venv/bin/python scripts/bench.py --samples 30 \
  --history-count 10000 --buffer-bytes 65536 --directory-count 5000 \
  --output target/bench-f6b-combined.json
```

## F8a logical-line navigation, 2026-11-05

Release Rust build on arm64 macOS 27.0, native snapshot
`73d317384c9225e46d66444f93b46f0fbe7084ef-bb185a3210bc`, worker protocol 2.
The new fixture is a 65,536-byte quoted draft with 512 logical lines, predominantly
wide/combining Unicode. Navigation targets near the end are 100 ASCII cells,
one cell and 100 ASCII cells, at 80 columns / 24 rows with suggestions off.
Thirty cycles in one isolated session give 30 samples per direction (120 moves).
The predicate checks the current screen row and cursor, not just output bytes.

| Navigation operation | Median | p95 | Maximum |
|---|---|---|---|
| Up onto the short line | 11.924 ms | 12.617 ms | 12.923 ms |
| Up onto the longer line | 11.435 ms | 12.346 ms | 12.819 ms |
| Down onto the short line | 11.930 ms | 12.533 ms | 12.918 ms |
| Down onto the longer line | 11.643 ms | 12.347 ms | 12.697 ms |

All four operations meet the declared 16 ms p95 input target, with zero failures.
This measures PTY screen-model receipt with warm caches, not actual GUI paint,
every possible long-line shape, middle-of-buffer edits or F8b line operations.
The renderer now shares the safe borrowed/escaped input projection with motion
and no longer clones the complete buffer merely to find grapheme boundaries.

Initial reports (`target/bench-multiline-initial.json` and
`target/bench-multiline-shared-display.json`) exceeded the target. The first also
overlapped Rust compilation; both included periodic harness process-ownership
scans in the timed interval. A separate 20-scan diagnostic measured about 21 ms
per scan. The corrected runner performs a real ownership scan before **every**
timed key and reports that excluded housekeeping separately (120 scans: 22.167 ms
median, 24.406 ms p95). Tracking and cleanup are not disabled; waits exceeding
100 ms still trigger normal in-wait ownership refreshes. The final timing was
run without simultaneous builds/tests, and the earlier reports remain retained.

Raw corrected report: `target/bench-multiline-final.json`. Reproduce after a release build:

```sh
target/test-venv/bin/python scripts/multiline_bench.py --samples 30
```

The existing combined fixture was also rerun for 30 samples, with 10,000 history
entries, a 64 KiB buffer and 5,000 directory entries: zero failures, startup p95
26.422 ms, eight-byte input p95 4.548 ms, cached completion p95 0.132 ms, and paste
p95 88.177 ms. The original 150/16/50 ms targets remain met. Its report is
`target/bench-f8a-combined.json`; this is not a controlled speedup comparison
against the older OS/toolchain measurements below.

## F1–F4 follow-up, 2026-09-14

Optimized build on the same macOS arm64 host, 30 samples per fixture, zero
failures. Measurements are PTY output receipt, not native terminal paint.

| Fixture / operation | Median | p95 | Maximum |
|---|---|---|---|
| Action picker, 10k history loaded | 0.566 ms | 0.634 ms | 0.640 ms |
| Open history picker, 10k entries | 3.375 ms | 3.430 ms | 3.432 ms |
| Enter 19-byte history query, 10k entries | 0.487 ms | 0.495 ms | 0.505 ms |
| Inspect invalid Unicode input | 0.087 ms | 0.094 ms | 0.108 ms |
| Combined workload startup | 34.430 ms | 34.908 ms | 34.980 ms |
| Combined workload eight-byte input | 10.824 ms | 11.022 ms | 11.195 ms |
| Combined workload cold completion | 33.046 ms | 33.231 ms | 33.244 ms |
| Combined workload cached completion | 0.185 ms | 0.200 ms | 0.206 ms |
| Combined workload 64 KiB paste | 145.719 ms | 146.105 ms | 146.190 ms |
| Empty profile startup | 27.391 ms | 28.270 ms | 28.397 ms |
| Empty profile eight-byte input | 0.130 ms | 0.142 ms | 0.147 ms |
| Empty profile cold completion | 32.654 ms | 32.702 ms | 32.715 ms |
| Empty profile cached completion | 0.176 ms | 0.185 ms | 0.185 ms |

The combined workload remains 10,000 history entries, a 65,536-byte pasted buffer
and 5,000 local files. Startup/input/cached-completion retain the 150/16/50 ms p95
targets. Feature timings use substring search with a 19-byte queued query and
short invalid Unicode input. They do not cover every fuzzy query, network history
file or arbitrarily large explicit parse.

The first feature run rescanned history after every queued query key: 18.886 ms
p95 for the full query. Coalescing queued query edits reduced this to 0.495 ms.
Navigation and Enter force pending matching first so batching cannot select stale
results. Raw reports: target/bench-features.json (before),
target/bench-features-final.json, target/bench-features-combined.json and
target/bench-features-baseline.json. Reproduce with scripts/feature_bench.py and the
existing scripts/bench.py commands below.

## Earlier baseline

Measured 2026-09-11 (Australia/Sydney) on macOS 26.6.2, arm64, release Rust
build; native snapshot 73d317384c9225e46d66444f93b46f0fbe7084ef-550a3d869590.

| Fixture | Samples | Measurement | Median | p95 | Maximum |
|---|---|---|---|---|---|
| Empty profile | 100 | Startup to first prompt | 29.457 ms | 30.021 ms | 30.206 ms |
| Empty profile | 100 | Eight-character input burst | 0.143 ms | 0.168 ms | 0.181 ms |
| Empty profile | 100 | Static completion, uncached | 32.653 ms | 32.693 ms | 32.715 ms |
| Empty profile | 100 | Static completion, cached | 0.174 ms | 0.191 ms | 0.213 ms |
| Combined workload | 30 | Startup to first prompt | 37.513 ms | 37.939 ms | 39.072 ms |
| Combined workload | 30 | Eight-character input burst | 11.193 ms | 11.388 ms | 11.398 ms |
| Combined workload | 30 | Static completion, uncached | 33.136 ms | 33.204 ms | 33.241 ms |
| Combined workload | 30 | Static completion, cached | 0.190 ms | 0.222 ms | 0.228 ms |
| Combined workload | 30 | Paste to visible final line | 144.935 ms | 146.570 ms | 146.619 ms |

The empty fixture uses a fresh isolated profile in the repository directory.
The combined fixture seeds 10,000 history entries, creates a local directory
with 5,000 files, and pastes a 65,536-byte command before measuring input.
Each uses a controlling PTY and TERM=xterm-256color. Input is eight ASCII
bytes. Completion is the static git sw candidate list after clearing input,
then a repeat lookup within the 750 ms cache window. It includes file discovery
in the fixture directory. Startup includes the launcher but excludes fixture
creation; the large buffer is pasted after startup.

The combined workload initially measured 93.144 ms input latency at p95 in a
five-sample diagnostic run. Coalescing redraws for queued keystrokes and skipping
boundary scans when appending brought the final 30-sample p95 to 11.388 ms.
The before report is target/bench-combined-before.json; the final report is
target/bench-combined.json. Input is still read one key at a time, preserving
typeahead for commands and returning to host events between keys.

These measurements meet the initial fixture targets of 150 ms startup, 16 ms
input echo and 50 ms cached completion at p95. They measure PTY output receipt,
not pixels painted by Ghostty or Kitty. OS caches are warm. Continuous editing
at other positions, larger or Unicode-heavy buffers, slow/network filesystems
and tmux need further timing runs. Real-terminal and daily-use acceptance remain
separate gates.

The final 100-sample reliability run recorded zero failures in
target/bench-reliability.json. An earlier completion timeout remains unexplained.
A separately reproduced bug that discarded complete replies on worker EOF is
fixed and regression-tested, but has not been established as the timeout's
cause. Keep the earlier observation open during M7.

Functional stress coverage also passes for an 84 KiB command containing 4,096
tokens and a 64 KiB word, a paste discarded above 1 MiB, and a 5,000-file directory
whose completion list is capped at 500 candidates. These checks verify behavior;
they do not extend the latency claim to every buffer shape or operation.

Reproduce after an optimized build:

    RZSH_BUILD_PROFILE=release bash scripts/build.sh
    python3 scripts/bench.py --samples 100 --output target/bench-reliability.json
    python3 scripts/bench.py --samples 30 --history-count 10000 --buffer-bytes 65536 --directory-count 5000 --output target/bench-combined.json

The runner records each failed sample's stage and bounded diagnostic text and
exits nonzero if any sample fails. Statistics include only completed measurements;
inspect the failures array and per-measurement sample counts alongside p95.
An injected startup failure verified this reporting path. --output chooses a
report path; the default name includes workload sizes for combined fixtures.
Raw reports stay under target/. Compare the same fixture and build profile;
the build ID identifies the native snapshot, not a complete binary digest.
