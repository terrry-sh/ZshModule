# Performance and workload checks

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
