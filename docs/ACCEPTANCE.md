# Manual acceptance for v1

Start with a release build and a clean `rzsh doctor`. Launch
`/absolute/path/to/ZshModule/target/bin/rzsh` as a normal child shell. Keep the
existing shell available for recovery. The development launcher does not change
the account's login shell.

## Terminal matrix

The [guided real-terminal runner](REAL_TERMINALS.md) provides isolated fixtures,
step instructions, automatic result checks and screenshot/verdict recording for
the initial editing/paste/resize/exit subset. Complete the remaining checks below
before signing off any matrix row.
For an M8b managed or relocated bundle, use the runner's explicit `--launcher`
option and retain its full `bundle_id`/actual-shell identity records. Preparation
and automated `protocol-only` replays do not validate a matrix row or count as a
working day. The runner always uses an isolated test HOME/config/state.

Record versions and font/width settings. Each row starts unverified.

| Surface | Editing and reflow | Paste | Jobs/signals | Restoration on exit |
|---|---|---|---|---|
| Ghostty | Unverified | Unverified | Unverified | Unverified |
| Kitty | Unverified | Unverified | Unverified | Unverified |
| Ghostty through tmux | Unverified | Unverified | Unverified | Unverified |
| Kitty through tmux | Unverified | Unverified | Unverified | Unverified |

On 2026-09-10, Ghostty was found installed, but Computer Use denied access under
its app safety policy. No real-terminal row was validated by that attempt.

On 2026-09-14, the guided runner was implemented and its shell protocol was
validated under a test-owned PTY. Computer Use again denied Ghostty access; Kitty
and tmux were absent. No GUI result or screenshot was recorded by this run.

For each surface:

1. Edit a wrapped multiline function containing `界`, combining accents and an
   emoji ZWJ sequence. Resize in both directions with the cursor in the middle;
   compare cursor placement, deletions and the eventual output.
2. Paste multiline commands, quoted abbreviations and heredocs. Nothing should
   execute until explicitly submitted. Undo the paste in one step. Try a paste
   above the limit and confirm it is discarded without executing leftover text.
3. Run a full-screen program and an external editor. Run `sleep 60`, suspend with
   Ctrl-Z, resume with `fg`, interrupt with Ctrl-C. Use `read -k`, `read -q` and
   timed reads. Confirm terminal modes and typeahead remain usable afterwards.
4. Interrupt editing; trigger a trap and background job notification while
   typing; test a stopped job on exit. Close a pane and reconnect as applicable.
5. Navigate/filter/cancel completion menus, including paths with spaces and
   apostrophes. Delete or create a matching file, then check after cache expiry.
6. Test prompt clipping, right-edge cursor placement and light/dark colors.
   Check ordinary and ASCII prompt markers. Check command status and duration.

## Workload checks

Use a temporary config/state directory for stress data. Measure fresh and warm
prompts with 10,000 history entries, large command buffers, a directory containing
thousands of files and a slow Git repository. Verify that history search and
suggestion acceptance remain correct. Delay/kill a provider and continue editing.
Keep a raw benchmark report with the fixture size, storage and build profile.

The 2026-09-11 automated local run combined 10,000 history entries, a 64 KiB
buffer and 5,000 files and met the initial latency targets. See
[PERFORMANCE.md](PERFORMANCE.md) for exact fixtures and measurements. This does
not mark the real-terminal rows or working-day log complete.

## Ten working days

Record actual use; do not backfill dates from automated test runs. A critical
failure needs a fix and regression coverage before release sign-off.

| Day | Date | Terminal/workload | Findings and fixes | Result |
|---|---|---|---|---|
| 1 | | | | Not started |
| 2 | | | | Not started |
| 3 | | | | Not started |
| 4 | | | | Not started |
| 5 | | | | Not started |
| 6 | | | | Not started |
| 7 | | | | Not started |
| 8 | | | | Not started |
| 9 | | | | Not started |
| 10 | | | | Not started |
