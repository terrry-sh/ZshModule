# Performance baseline

Measured 2026-09-10 on macOS 26.6.2, arm64, release Rust build. Thirty samples
per measurement; native snapshot `73d317384c9225e46d66444f93b46f0fbe7084ef-550a3d869590`.

| History entries | Measurement | Median | p95 | Maximum |
|---|---|---|---|---|
| 0 | Startup to first prompt | 28.665 ms | 29.676 ms | 30.550 ms |
| 0 | Eight-character input burst | 0.231 ms | 0.272 ms | 0.280 ms |
| 0 | Static completion, uncached | 32.628 ms | 32.655 ms | 32.665 ms |
| 0 | Static completion, cached | 0.135 ms | 0.143 ms | 0.182 ms |
| 10,000 | Startup to first prompt | 35.418 ms | 35.949 ms | 36.284 ms |
| 10,000 | Eight-character input burst | 0.589 ms | 0.607 ms | 0.640 ms |
| 10,000 | Static completion, uncached | 33.025 ms | 33.076 ms | 33.078 ms |
| 10,000 | Static completion, cached | 0.130 ms | 0.142 ms | 0.157 ms |

The fixtures use a fresh isolated profile with empty or seeded history in the
repository working directory, with a controlling PTY and `TERM=xterm-256color`. Input is
eight ASCII bytes. Completion is the static `git sw` candidate list, then a
repeat lookup within the 750 ms cache window. Startup includes the launcher.

These measurements meet the initial fixture targets of 150 ms startup, 16 ms
key echo and 50 ms cached completion at p95. They measure PTY output receipt,
not pixels painted by Ghostty or Kitty. OS caches are warm. Large editable
buffers, slow providers, network filesystems and tmux need separate timing runs.
No terminal-application or daily-use acceptance is implied by these numbers.

An earlier benchmark batch aborted on one completion timeout. A subsequent
100-cycle prompt/cancel/completion stress run had zero failures, and the final
two batches above completed. The timeout's cause is unresolved; these successful
latency samples do not establish a zero failure rate. Keep this observation open
during M7. `target/worker-stress.json` records that follow-up run.

Functional stress coverage also passes for an 84 KiB editable command containing
4,096 tokens and a 64 KiB word, an oversized paste discarded above 1 MiB, and a
5,000-file directory whose completion list is capped at 500 candidates. These
checks verify behavior, not the 16 ms input target at those sizes. Word motion
and token-to-grapheme highlighting now traverse their snapshots once per action.

Reproduce after an optimized build:

```sh
RZSH_BUILD_PROFILE=release bash scripts/build.sh
python3 scripts/bench.py --samples 30
python3 scripts/bench.py --samples 30 --history-count 10000
```

Raw output is written to `target/bench.json` and
`target/bench-history-10000.json`. Record future comparisons against the same
fixtures and profile; a build ID identifies the native snapshot, not a complete
digest of Rust source or compiled binaries.
