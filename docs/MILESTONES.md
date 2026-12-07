# Implementation and acceptance ledger

Updated 2026-12-08. The working development bundle now includes the M0–M6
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

- 2026-12-08, managed-launcher guided-acceptance extension verified locally:
  `terminal_acceptance.py prepare --launcher ABSOLUTE_ENTRY` selects an existing
  managed public or relocated bundle entry explicitly, records its own doctor
  result/full bundle ID and build provenance, and never falls back to checkout
  artifacts. The run has private HOME/config/state/cache and exposes only the
  controller's Python interpreter plus OS tools. Existing malformed operator
  config/startup files are not used or changed.
  Launch repeats doctor; changed selection requires a new run. A real shell
  startup guard catches the post-preflight race. Startup root/version/worker/PID/
  directory values are validated and retained with a manifest snapshot; every
  checkpoint/report verifies identity evidence. Running A stays evidence for A
  after selection changes to B, and retained identity survives post-exit removal.
  Schema-1 runs require recreation, not silent relabelling.
  Ten initial protocol groups passed in 21.912 s, including a full managed-entry
  shared replay, default development regressions, no-checkout explicit selection,
  isolation, two selection-drift boundaries and tamper/refusal cases. An additional
  tmux command-construction fixture is not an actual tmux pass.
  Final validation passed five consecutive eleven-group protocol runs (55 groups,
  no retries), formatting, strict locked Clippy and 36 Rust tests. Full integration
  passed native checks and 212 Python cases (211 passed, one APFS-specific skip)
  in 208.873 s. Evidence: `target/managed-terminal-validation-mfb37c7h.log`;
  all six tested implementation/harness hashes match.
  Actual CLI preparation evidence:
  `target/managed-terminal-prepare-example-dh0i9l8o/evidence.json` and
  `target/terminal-runs/ghostty-lntgo9fb/`, using retained archive
  `66d48825c9dc7637a4e0864d06457031f9df8b8963031c63822fefcb160da471`
  installed only into a newly created disposable home. The prepared run is
  **pending**, was never launched in a native window and has no screenshots.
  No hosted CI, native-terminal acceptance or working-day usage is inferred.

- 2026-12-08, M8b versioned management verified in disposable homes:
  `scripts/install_bundle.py --home EXPLICIT_HOME` creates an owned mode-0700
  prefix and a fingerprinted public regular launcher, stages M8a archives and
  privately validates doctor before atomically committing selection. Current,
  previous and retained full-ID bundles support explicit activate/rollback.
  User config, saved abbreviations, history and personal startup files are
  preserved byte-for-byte/mode-for-mode in tests; no account-shell edits occur.
  Ownership, mode, exact payload fingerprints and journal transition checks
  refuse unrelated/modified/symlinked data. Manifest-owned removal is guarded
  by shared process leases inherited through the real Bash/Python/Zsh chain.
  Real-shell tests establish that old sessions retain root/worker, new public
  launches (including from an old shell) use the new selection, and live
  sessions block removal/uninstall.
  Readiness pipes and SIGSTOP/SIGKILL, not timing sleeps, interrupt extraction,
  staged validation and pre-/post-commit boundaries. Explicit recovery aborts
  uncommitted staging, retains committed installs, resumes committed removal,
  and preserves malformed/foreign staging data. Arbitrary-instruction/power-loss
  and incomplete final control-teardown recovery are not claimed.
  The first focused run passed nine groups; its refusal-fixture assertion
  expected a missing ownership marker but hit the stricter 0700 mode guard first.
  Correcting the test-owned foreign-prefix mode exercised the intended missing-
  marker path without changing production behavior. The expanded focused corpus
  passed 11 groups in 35.302 s. A twelfth corrupt-payload group is included in the
  final repeated/archive/integration gate.
  All five consecutive 12-group lifecycle runs passed (60 groups, no retries);
  the new corrupt-payload case passed in every run. The separately built
  old/new-archive corpus passed all twelve groups in 39.283 s.
  Full integration passed native checks and 204 Python cases (203 passed, one
  APFS-specific skip) in 184.075 s. Formatting, strict locked Clippy and 36 Rust
  tests pass. Evidence: `target/m8b-validation-a4vjop6v.log`; all six tested
  implementation/harness hashes match.
  Actual archive A is the verified M8a bundle
  `37066bad54e6effb66253f24915225f0861b4ce38d99bf8a4a2f2001a56dde1b`.
  New isolated-build evidence: `target/m8b-package-0e1d8cb639/report.json`, with
  a 68.055 s fresh release build and 3.528 s source-hidden relocation pass.
  Archive B bundle ID:
  `66d48825c9dc7637a4e0864d06457031f9df8b8963031c63822fefcb160da471`;
  frozen source ID:
  `9a25b3f672511574f8c0b4a83bf14d3b1f2c35ef1d922a5dff013f05b346ce03`.
  Local archive: `target/m8b-package-0e1d8cb639/rzsh-66d48825c9dc7637-darwin-arm64.tar.gz`;
  SHA-256 `5f0cf69a1a6d87365e9dd9310b244d3b2114e0f1ccdc2b476de2bd7d3b677841`.
  Archive B identifies 110 source files and 109 hashed payload files plus its
  manifest. Source, manifest and archive hashes were independently rechecked.
  Default A/B fixtures are explicitly metadata-only (same runtime binaries);
  actual distinct isolated-build archives passed the separate compatibility gate.
  No real-home install, publication, runtime-performance or external-acceptance
  result is implied.

- 2026-12-04, M8a local packaging/source-identity gate verified:
  `scripts/package_bundle.py` uses the isolated M7.2 snapshot/build flow and
  assembles matching release host/modules/worker/profile/launcher resources,
  never installing or publishing. A versioned manifest records frozen project
  files/modes/hashes/deletions, Zsh commit/archive hash, Cargo.lock/dependency
  identities and notices, Python/build-host/toolchain/SDK/environment provenance,
  required system libraries/minimum OS and exact shipped inventory/aggregate ID.
  The runtime verifies component consistency before launching and pins its worker.
  A macOS executable-relative module hook supports stock/noninteractive startup
  without importing environment MODULE_PATH, preserves elevated-execution guards
  and metafies Unicode paths. The host argv[0] is `zsh`, avoiding restricted mode.
  Real relocation tests extract/move space/Unicode paths with the entire fresh
  source/build tree hidden, then test doctor, stock/noninteractive and a PTY
  edit/completion/paste/line-action/undo/argv subset without developer tools or
  providers. Missing/changed/extra/symlink files, protocol/worker mismatches,
  nonoverwriting init and safe extraction are covered, as are source drift and
  pre-tool rejection of unsafe native build paths.
  Initial development evidence exposed argv[0], MODULE_PATH and native Unicode
  encoding issues (`target/m8a-native-2yrxp5rg.log`, `-_rqee7j0` PTY artifact).
  The Unicode byte assertion was retained; fixture root canonicalization handles
  macOS's /var versus /private/var alias. Python/cache compatibility assumptions
  were removed rather than adding runtime Python package dependencies.
  The first isolated package passed (`target/m8a-package-7241d8e22e/report.json`),
  identifying 106 source files, 109 hashed payload files (plus the manifest) and
  23 registry notice sets,
  with macOS minimum 27.0 and native ID
  `73d317384c9225e46d66444f93b46f0fbe7084ef-edfb7fbea6a1`.
  Its log `target/m8a-validation-p3qll3xd.log` records 10 consecutive 11-group
  runs and full integration: 190 passed, one APFS-specific skip in 163.963 s.
  Final validation follows build-path/host-metadata hardening and adds the fifth
  identity-contract group; the earlier source hashes are not asserted as final.
  Final formatting, strict locked Clippy and 36 Rust tests pass. The 23-group
  focused corpus and an independent isolated release/archive/relocation run pass,
  followed by ten consecutive 12-group bundle/identity runs (120 groups, no
  retries). Full integration passed native checks and 192 Python cases
  (191 passed, one APFS-specific skip) in 147.969 s.
  Evidence: `target/m8a-final-yhmyyaks.log`; all eight final implementation/harness
  source hashes match. Final package evidence:
  `target/m8a-final-package-0d9c3bdf4a/report.json`.
  The fresh release build took 68.297 s and source-hidden relocation gate 3.634 s.
  Bundle ID: `37066bad54e6effb66253f24915225f0861b4ce38d99bf8a4a2f2001a56dde1b`;
  frozen source ID: `22aa1cc620d87404e7c42a78bf3aacde9db491c28787209f7c3eda18e3556e23`.
  The manifest identifies 107 source files, 109 hashed payload files plus itself,
  23 registry notice sets, release/protocol 3 and minimum arm64 macOS 27.0.
  Local archive: `target/m8a-final-package-0d9c3bdf4a/rzsh-37066bad54e6effb-darwin-arm64.tar.gz`;
  SHA-256 `56cc261d9e1a4a1a5d8c60b021a2b09747f4bd616799693f4e3ceb5538e7dedd`.
  Archive/manifest/source hashes were independently rechecked after validation.
  No runtime performance or GUI pass is inferred from this packaging gate.
  Required upstream/Rust notices are included, but no first-party distribution
  license is declared; the archive explicitly remains local-validation-only.
  This does not grant redistribution rights or waive hosted/native-terminal/
  elapsed-use release gates. M8b was not implemented by this M8a checkpoint.

- 2026-12-04, F8b atomic logical-line operations verified locally:
  unbound `duplicate-line`, `move-line-up/down` and `insert-line-above/below`
  actions share byte-buffer primitives with one checkpoint per successful edit.
  Duplicate follows the copied line, moves swap adjacent contents and follow the
  same byte offset, and inserts create an empty line at column zero.
  Trailing newlines define empty final lines; no-op moves at outer boundaries
  preserve undo/redo/preferred column and never recall history. Successful edits
  reset preferred column; raw CRLF joins clamp to a safe grapheme boundary.
  Eight real-shell groups check exact multiline bytes/stdout/status, post-edit
  cursor insertion, atomic undo/redo and paste undo, empty/final/equal-content
  lines, tabs/raw bytes/Unicode, wrap/resize, no-history boundaries, overlay
  cancellation and discoverability without default keys.
  Two Rust tests compare all operations with a split/join oracle at every
  grapheme boundary and check terminal-newline/paste-stack contracts.
  Initial focused evidence (`target/f8b-initial-e0nlf9ap.log` and six artifacts)
  caught a pyte joined-emoji screen limitation and a stale-empty-row cancellation
  barrier. The corrected local screen projection retains full raw PTY and
  executed-byte assertions; cancellation waits for its numbered completion.
  No production behavior or byte assertion was relaxed. The corrected focused
  corpus passed 25 groups in 10.972 s; 36 Rust tests and strict locked Clippy pass.
  Final-source formatting, strict locked Clippy, Rust tests and release build/
  smoke checks passed, followed by 20 consecutive F8b runs (160 groups, no
  retries). Evidence: `target/f8b-validation-jgbnpnqn.log`; all seven tested source
  hashes match the manifest.
  Full integration passed native checks and 180 Python cases (179 passed,
  one existing APFS-specific skip) in 139.781 s.
  `scripts/line_operations_bench.py` measures middle-of-buffer edits separately
  from append-only input. The final 30-sample 64-KiB/513-line run reports zero
  failures and duplicate/up/down/above/below p95
  10.958/11.683/11.772/11.815/10.863 ms, all meeting the declared 16-ms p95 target.
  The maximum insert-above sample was 20.935 ms; this is a p95, not maximum,
  acceptance target. Raw report: `target/bench-f8b-lines.json`.
  F8a navigation regression also meets its 16-ms p95 target with zero failures
  (`target/bench-f8b-navigation.json`). The subsequent combined fixture has zero
  failures and startup/input/cached-completion p95 26.872/4.354/0.123 ms, meeting
  existing targets (`target/bench-f8b-combined.json`). These are warm-cache PTY
  receipt measurements, not GUI paint or arbitrary-draft latency guarantees.
  No native ABI or protocol change was needed; source hashes distinguish this
  implementation beyond the unchanged native snapshot ID. Hosted/native-terminal
  acceptance, elapsed working-day use and packaging remain separate gates.

- 2026-12-04, F7b recent-directory argument insertion verified locally:
  the new unbound `recent-directory-insert` action reuses the snapshot picker
  and completion-derived whole-token ranges for one literal argument.
  Quoting, prefix/suffix preservation and cursor placement are explicit;
  option-value/component heuristics are not inferred. A conservative
  primary-prompt/simple-command check rejects dynamic/ambiguous contexts
  before reading state. Selection edits without submission; cancellation and
  no-match preserve the complete original draft and undo/redo stacks.
  Eight real-shell groups cover twelve literal token/argv forms, wrapper/Unicode
  prefixes, hostile raw path bytes, cancellation, 21 unsupported contexts,
  malformed/empty/snapshot state, unbound action discovery and a 500-path fixture.
  Each positive selection checks one-step undo/redo and exact submitted stdout/
  stderr/status against expected argv and stock Zsh, with no earlier PWD change
  or execution. Three new Rust tests cover exact shared ranges, conservative
  rejection and full buffer-stack preservation.
  Initial focused evidence (`target/f7b-initial-5lcp56gg.log` and six artifacts)
  caught fixtures expecting zero from bare exit after Ctrl-C; they now submit
  a successful recovery command before normal exit. No product assertion was
  weakened. The corrected 28-group focused regression run passed in 12.366 s;
  34 Rust tests and strict locked Clippy passed.
  The final release-validation run passed formatting, strict locked Clippy,
  Rust tests and release build/smoke checks, then 20 consecutive F7b runs
  (160 groups, no retries). Evidence: `target/f7b-validation-r2qhfpqp.log`;
  all eight source hashes match the manifest.
  Full integration passed native checks and 172 Python cases (171 passed,
  one existing APFS-specific skip) in 133.750 s. The 30-sample 500-entry insertion
  benchmark reports zero failures and open/query/insert/Ctrl-G-cancel p95
  1.808/2.144/1.537/2.217 ms, all within the declared 16 ms target
  (`target/bench-f7b-arguments.json`). The default F7a `cd` benchmark regression
  also meets that target with zero failures (`target/bench-f7b-cd-regression.json`).
  The subsequent combined fixture has zero failures and startup/input/cached-
  completion p95 27.462/4.707/0.139 ms, meeting existing targets
  (`target/bench-f7b-combined.json`). These timings are warm-store PTY receipt,
  not GUI paint, recording/lock latency or arbitrary filesystem guarantees.
  Recording remains opt-in; no state-format, worker-protocol or native-ABI change
  was needed. F8b and hosted/native-terminal acceptance remain separate.

- 2026-12-04, F7a recent-directory local gate passed:
  `record_directories` defaults to false; enabling opts into logical PWD recording, not
  parsed commands/history. A separate mode-0600 versioned byte-path store merges
  under a bounded-wait lock and is replaced atomically, with 500-entry, 4-MiB
  serialized and 64-KiB/path bounds. Optional failure preserves prompt operation
  and malformed state; disabling recording preserves data. Explicit
  `rzsh-config directories list|clear` provides inspection/clearing.
  The unbound `recent-directory` action searches a store snapshot at an empty
  primary prompt and stages safely quoted `builtin cd --`; selection never
  executes. Nonempty drafts retain exact bytes/cursor with an explanation.
  Six real-shell groups check opt-in/out, actual/function/failed visits, concurrent
  shells/restart, five path/quoting/symlink/removed cases, cancellation, queued
  selection, undo/redo, stock-Zsh PWD/status equivalence and normal hooks only on
  explicit submission. Malformed/locked/FIFO state and a 500-entry no-stat fixture
  pass. Rust tests cover raw bytes, recency bounds and atomic merging.
  Initial unit validation exposed fsync causing lock-budget failures; atomic
  writes/rename replace that durability claim. Initial PTY evidence is retained
  in `target/f7a-initial-co4vpt46.log` and artifacts; the corrected fixture observes
  overlay dismissal and fresh post-recording redraws, not stale empty input.
  The corrected focused suite passed all six groups in 3.177 s; strict locked
  Clippy passed. The final release-validation run passed 31 Rust tests,
  formatting, strict locked Clippy and release build/smoke checks, followed by
  20 consecutive directory-suite runs (120 groups, no retries).
  Evidence: `target/f7a-validation-dl0908xv.log`; all eight source hashes match
  the tested manifest. Full integration then passed native checks and 164 Python
  cases (163 passed, one existing APFS-specific skip) in 129.200 s.
  The 30-sample 500-entry picker benchmark had zero failures and open/query/stage/
  Ctrl-G-cancel p95 1.812/2.003/1.626/2.159 ms, all within the declared 16 ms target.
  Raw report: `target/bench-f7a-directories.json`. The subsequent 30-sample combined
  fixture also had zero failures, with startup/input/cached-completion p95
  28.549/4.838/0.126 ms meeting existing targets
  (`target/bench-f7a-combined.json`). Neither report establishes GUI paint,
  recording/lock latency or arbitrary filesystem responsiveness.
  The 500-entry picker performance runner is
  `scripts/directory_bench.py`. No native ABI or worker protocol change was needed;
  Rust source hashes distinguish the rebuilt implementation from the unchanged
  native snapshot ID. F7b and hosted/native-terminal acceptance remain separate.

- 2026-12-04, F6c local gate passed with literal SSH `-F` discovery: separate/attached
  short arguments, last-selector ordering, explicit `none`, cwd/absolute paths and
  provenance-aware `~/` handling select a config without evaluating input. The
  selector scanner recognizes known value-taking flags and stops at the remote
  command; root-relative paths never silently fall back to default config.
  Relative Includes retain `<home>/.ssh` as their base, with unchanged depth,
  canonical-file, per-file/aggregate byte and directory-enumeration limits.
  Match/exec and SSH/wrapper execution remain prohibited in discovery.
  Nine groups / 64 scenarios in `ssh_config_selection_test.py` check literal
  roots, quoted/Unicode paths, ordering/wrappers/remote commands, exact candidate
  sets/insertion/ranges, separate/attached file completion, disabled FIFO reads,
  cycles/Include bases, depth/file/byte bounds and five real-menu argv/undo cases.
  Four self-contained stock `/usr/bin/ssh -G` cases verify short `-F` semantics
  without network or Match/exec actions; they are tests, not provider execution.
  Focused validation passed all 32 new/context/option/provider-control groups
  in 13.963 s after correcting an apostrophe-escaping screen oracle. The initial
  failure log (`target/f6c-ssh-initial-6liwlzry.log`) and `-owpmuwa3` artifact
  remain retained. Python and rzsh used different valid quote forms; the final
  screen oracle uses explicit expected bytes and a separate exact-worker check.
  Final-source validation passed 29 Rust tests, strict locked Clippy and formatting.
  Twenty consecutive SSH-corpus runs passed (180 groups / 1,280 scenarios, no
  retries); full integration then passed native checks and 158 Python cases
  (157 passed, one existing APFS-specific skip) in 125.802 s.
  Evidence: `target/f6c-ssh-final-uyes8rgd.log`, including source hashes and runtime/
  build identity. The subsequent 30-sample combined performance fixture has zero
  failures and startup/input/cached-completion p95 27.325/4.722/0.133 ms, meeting
  existing targets; raw report: `target/bench-f6c-ssh.json`.
  All three selected F6c slices are locally implemented and verified.
  Release native snapshot remains
  `73d317384c9225e46d66444f93b46f0fbe7084ef-be21f38334e3`, protocol 3;
  source hashes identify this Rust implementation beyond the unchanged native ID.
  No deadline/frame/cache-policy change or hosted/native-terminal pass is inferred.

- 2026-12-02, F6c Cargo duplicate-feature slice verified locally:
  other literal comma-list components and recognized repeated feature flags
  suppress already-used candidates, while the active component remains editable.
  Case-sensitive identity is literal unless exactly one eligible workspace package
  makes bare/qualified names equivalent. Ambiguous workspace names and dependency/
  dynamic forms are not guessed; existing delimiters/other components, option
  heads, quoting semantics and suffix argv are preserved.
  `cargo_feature_duplicates_test.py` adds seven groups / 54 scenarios: exact
  candidate sets, whole-token byte ranges/insertion, Unicode/quoted/escaped lists,
  repeated flags, identity ambiguity, provider non-execution and five real-menu
  selection/undo/redo/argv cases plus no-match recovery. The new suite and existing
  option/context/provider-control regressions passed all 30 groups in 15.996 s
  after a release rebuild; evidence: `target/f6c-features-initial-7hrffnxj.log`.
  Rust unit validation passed 27 core tests plus one bridge test, including
  identity equivalence/conservatism checks. Final formatting and strict locked
  Clippy pass. Twenty consecutive new-corpus runs passed (140 groups / 1,080
  scenarios, no retries); full integration then passed native checks and 149 Python
  cases (148 passed, one existing APFS-specific skip) in 121.622 s.
  Evidence: `target/f6c-feature-duplicates-6jm0nl67.log`, including source hashes
  and runtime/build identity. The following 30-sample combined performance run
  reports zero failures and startup/input/cached-completion p95
  26.585/4.395/0.122 ms, meeting existing targets; raw report:
  `target/bench-f6c-feature-duplicates.json`.
  No protocol, frame, deadline or cache
  policy change was needed. The native snapshot remains
  `73d317384c9225e46d66444f93b46f0fbe7084ef-be21f38334e3`, release/protocol 3;
  tested Rust source hashes identify this slice beyond that unchanged snapshot ID.
  SSH `-F` discovery remained open at that checkpoint; hosted/native-terminal
  acceptance remains separate.

- 2026-12-02, first F6c option-schema slice verified locally: `completion_context.rs`
  now declares option aliases, descriptions, scope and optional value roles once;
  Git/Cargo/SSH name generation consumes that same schema. Git restore/rebase/
  branch names have scoped exact sets, including the distinction between global
  `git -C/-c` values and branch copy flags. Cargo retains its generic subset.
  A dash-prefixed option-name request does not launch provider discovery;
  ordinary file fallback and F6b gating remain independent.
  Replacing a partial option name before `=value` preserves the literal value;
  flag-only options are excluded for such tokens. Full-token quoting, later
  arguments, existing feature-list component suffixes and separate/inline value
  roles remain intact. No protocol/frame/deadline changes or shell hooks were added.
  Seven groups / 78 declared scenarios in `completion_options_test.py` compare
  exact candidate sets, insertion bytes, kinds and byte ranges, plus provider
  non-execution, wrappers/redirections/quotes/`--`, short-flag collisions and
  seven real-menu selection/undo/redo/argv contracts. Initial targeted validation
  passed the new, existing-context and provider-control suites (23 groups) in
  12.103 s after correcting two test-oracle errors; strict Clippy's test-module
  placement issue was fixed by moving the module, without suppressing its lint.
  Final-source validation passed formatting, strict locked Clippy, 27 Rust tests,
  release build/smoke checks and the 23-group focused regression corpus.
  Twenty consecutive new-corpus runs passed (140 groups / 1,560 scenarios,
  no retries); full integration then passed native checks and 142 Python cases
  (141 passed, one existing APFS-specific skip) in 120.890 s.
  Evidence: `target/f6c-options-bruu71lq.log`, including source hashes and runtime/
  build identity. The 30-sample combined performance fixture ran afterward with
  zero failures and startup/input/cached-completion p95 27.217/4.363/0.138 ms,
  meeting existing targets. Raw report: `target/bench-f6c-options.json`.
  Release native snapshot remains
  `73d317384c9225e46d66444f93b46f0fbe7084ef-be21f38334e3`, protocol 3;
  the Rust source hashes, not this unchanged native ID alone, distinguish the
  schema implementation. Duplicate-feature suppression and selected SSH `-F`
  alias discovery remained open at that checkpoint; this was not complete F6c
  or GUI acceptance.

- 2026-12-02, F6b local gate passed: typed, case-sensitive built-ins
  `git`, `cargo`, `rustup`, `brew`, `ssh`; omitted/empty disabled policy enables all.
  Unknown IDs, duplicate IDs and invalid types are rejected. Requests require a
  policy under protocol 3; version-first decoding rejects protocol-2 requests
  before discovery. Canonical policy isolates cache entries, successful changes
  clear cache and active trap reloads retire pending completion/menus/ghosts.
  Effective help includes the global completion switch. Git prompt discovery,
  shell/files under existing context restrictions, ordinary history suggestions
  and explicit command execution remain separate.
  `cargo test --locked --workspace` passed 24 core tests plus one bridge test;
  strict locked Clippy and formatting checks passed. Release bundle rebuilt with
  matching protocol-3 module/worker smoke checks; native build ID:
  `73d317384c9225e46d66444f93b46f0fbe7084ef-be21f38334e3`.
  Nine sentinel groups plus worker/outcome/refresh regressions passed all 23 tests
  in 28.318 s after fixing an asynchronous prompt-readiness assertion. The earlier
  stop-on-failure stability attempt failed on that newly added assertion (eight
  groups passed, one failed); it is not a passing repeated-run result. Its log
  `target/f6b-validation-cv662qqx.log` and `-3lwa3z4g` artifact are retained. The
  first correction awaited the interactive startup Git final event; that run
  stopped at iteration 16 after no final event arrived (`target/f6b-stability-jfdjntuy.log`,
  `-gp9x4lf2` artifact). Its preceding 15 passes do not close the gate. The final
  fixture instead directly verifies the independent real-worker Git prompt
  request with all providers disabled before opening the interactive test;
  best-effort prompt completion is not an interactive readiness contract.
  No product deadline or completion sentinel assertion was relaxed.
  The corrected final corpus passed 20 consecutive runs (180 groups, no retries).
  Full integration then passed native checks and 135 Python cases (134 passed,
  one existing APFS-specific skip) in 114.084 s. Both are recorded in
  `target/f6b-final-j_n2vqnd.log` with tested source hashes and build identity.
  The 30-sample combined performance fixture ran afterward, without simultaneous
  validation: zero failures, startup/input/cached-completion p95
  30.519/4.819/0.164 ms, meeting the existing 150/16/50 ms targets.
  Raw report: `target/bench-f6b-combined.json`; see [performance scope](PERFORMANCE.md).
  Isolated positive doctor reports module protocol `3`, matching worker protocol
  and valid configuration (`target/f6b-doctor.json`); incompatibility fixtures
  separately prove protocol-2 failures. No hosted/native-terminal acceptance is
  inferred from this local development evidence.

- 2026-12-02, M7.4 partial-paste/termination slice delivered locally:
  `tests/termination_boundaries_test.py` adds four groups / seven scenarios.
  Ctrl-C/Ctrl-G/Escape inside recognized paste remain literal, atomic payload
  bytes; an actual untrapped SIGINT discards received paste and the draft, reports
  status 130 and permits exact-byte recovery from a fresh paste. The SIGINT
  fixture stops its producer at cancellation; it does not claim to drain future
  bytes a producer sends after the new prompt. Readiness checks input-queue drain,
  new trap output and raw-mode restoration, not just an earlier screen or sleep.
  Actual PTY-master closure during editing, partial paste and foreground execution
  must not submit pending input; the initial macOS target exits with status 1.
  A real TTY-owning foreground child records kernel SIGHUP. Shell reaping and
  absence of live owned processes are checked before harness cleanup, with no
  driver TERM/KILL signals. New sessions demonstrate healthy recovery.
  The session API now records explicit hangup, rejects stale-screen/input use
  afterward and supports predicate/deadline checks after shell exit. Three new
  harness-negative cases prove those rejection/wait contracts; the current
  harness-negative corpus has 19 top-level cases.
  Twenty consecutive final-source runs passed (140 groups, 200 termination/
  harness scenarios, no retries); evidence:
  `target/m7-4-termination-stability-vr13epg0.log`, including six source hashes
  and runtime/build identity. Full integration passed native checks and 126 Python
  cases (125 passed, one existing APFS-specific skip) in 107.383 s; evidence:
  `target/m7-4-termination-integration-qw1r2lvx.log`.
  The declared local M7.4 corpus now comprises 15 positive test groups / 91
  scenarios across split input, paste limits, resize/wrap and termination.
  This completes the selected local implementation, not the hosted-CI gate.
  The initial combined termination/all-harness run
  passed 23 cases in 14.022 s; repeated checks remain opt-in.
  This is test/harness-only work against existing release native ID
  `73d317384c9225e46d66444f93b46f0fbe7084ef-bb185a3210bc`, protocol 2;
  no product fix/build, new platform or real-terminal pass is inferred.
  Hosted CI and the separate native-terminal/working-day acceptance remain open.

- 2026-12-02, M7.4 Unicode wrap/resize slice delivered locally:
  `tests/resize_boundaries_test.py` adds four groups / ten scenarios with literal
  independent screen/cursor tables. Seven widths (20–26 columns) place CJK,
  decomposed accents and emoji at the usable margin; whole-grapheme motion and
  deletion/insertion must execute identical bytes at every width. A separate
  80→20→21→24→80 editing cycle preserves the cursor and decomposed input through
  insertion/undo/redo. Controlled completion fixtures exercise 80/20/24-column,
  8–24-row menus: clipped descriptions, stable second selection, Unicode filtering,
  narrow-screen selection/cancellation, erased overlays, exact byte replacement
  ranges and preserved suffix arguments. Resizing must not restart discovery.
  No interaction submits a command before explicit submission; actual output/error
  bytes and status match stock Zsh. Failure artifacts retain streams, worker
  responses and input/resize ordering.
  Twenty consecutive final-source runs passed (80 groups, 200 scenarios), with
  no retries. Evidence: `target/m7-4-resize-stability-sv0d8zkw.log`, including
  source hashes and runtime/build identity. Full integration passed native checks
  and 119 Python cases (118 passed, one existing APFS-specific skip) in 102.248 s;
  evidence: `target/m7-4-resize-integration-hhlwvrkh.log`.
  The initial targeted run took 3.124 s;
  these bounded cases join normal discovery, while repetition stays opt-in.
  This is test-only work against existing release native ID
  `73d317384c9225e46d66444f93b46f0fbe7084ef-bb185a3210bc`, protocol 2;
  no product build, performance target or native-terminal pass is inferred.
  Paste interruption, terminal hangups and hosted CI remained open at that checkpoint.

- 2026-12-02, M7.4 paste-size slice delivered locally:
  `tests/paste_boundaries_test.py` adds three cases at 1,048,575 / 1,048,576 /
  1,048,577 raw payload bytes. Accepted pastes preserve exact Unicode/multiline
  argument bytes, remain one undo/redo edit restoring the original draft/cursor,
  and produce output only after explicit submission. Their output/error bytes and
  status match stock Zsh fed through stdin, avoiding the OS exec argument limit.
  The oversized case discards newline-terminated sentinel commands, preserves
  draft/cursor and undo history, and recovers with a fresh valid paste at the
  preserved cursor. No delivery, discard, undo or redo may execute a command.
  Fixed live-stream chunks (at most 64 KiB), terminal input-queue drain and a
  new host-trap acknowledgement establish readiness before the end delimiter;
  no driver sleep or stopped-shell megabyte write is used.
  Three consecutive final-source runs passed (nine boundary cases, no retries);
  evidence: `target/m7-4-paste-size-stability-vfqthqza.log`, including source hashes,
  runtime and existing release build identity. Full integration then passed native
  checks and 115 Python cases (114 passed, one existing APFS-specific skip) in
  99.192 s; evidence: `target/m7-4-paste-size-integration-j2myb_ip.log`.
  An initial targeted run took
  36.916 s; these three bounded cases now join normal integration discovery,
  while repetition stays opt-in. Actual output/stderr are retained by the harness
  on failure, alongside payload/chunk metadata and output hashes.
  This is test-only work against native ID
  `73d317384c9225e46d66444f93b46f0fbe7084ef-bb185a3210bc`, release, protocol 2.
  No product fix/build, performance target or real-terminal pass is inferred.
  Wrap/resize, paste interruption, hangups and hosted CI remained open at that checkpoint.

- 2026-12-02, M7.4's first input-split corpus delivered locally:
  `tests/input_boundaries_test.py` adds four groups / 71 delivery scenarios:
  21 UTF-8 baseline/split deliveries, 27 queued escape-key deliveries, 12
  explicitly resolved incomplete-escape cases and 11 paste-delimiter cases.
  UTF-8 prefix screen assertions and partial paste-end queue-drain/trap handshakes
  establish intermediate states. Queued escape/start-marker cases explicitly do
  not claim a write boundary is a read boundary. Expired prefixes observe the
  decoder's Escape action instead of depending on a driver sleep. Each case checks
  final screen/cursor, submission behavior and exact argument output/error bytes
  and status against unsplit/stock-Zsh fixtures as applicable; fragmented paste
  remains one undo/redo edit with CRLF/CR normalization.
  Ten consecutive corpus runs passed (40 test groups, 710 delivery scenarios),
  with no retries. Evidence: `target/m7-4-input-splits-stability-0ltaj2rg.log`,
  including source-file SHA-256 values, Python/platform and existing build identity.
  The final `bash scripts/integration.sh` passed native checks and 112 Python cases
  (111 passed, one existing APFS-specific skip) in 63.670 s; evidence:
  `target/m7-4-input-splits-integration-o5rbe3va.log`. The four new Python cases each
  contain their declared deterministic subcases; 71 deliveries are not 71 new
  top-level unittest cases.
  The initial corpus run took 15.480 s; this bounded workload is now part of normal
  test discovery, not a longer generated/fuzz run. No product bug was found or
  product source changed. Existing release native ID:
  `73d317384c9225e46d66444f93b46f0fbe7084ef-bb185a3210bc`, protocol 2.
  Paste-size/discard boundaries, wrap/resize cases, paste interruption, terminal
  hangups and hosted CI remained open at that checkpoint. This does not close M7.4
  or infer real-terminal acceptance. See [the declared corpus and replay instructions](INTEGRATION_TESTS.md#m74-input-split-corpus--first-local-slice).

- 2026-12-02, M7.3 local gate passed with the final history/trap-redraw slice: four new
  `tests/history_interactions_test.py` cases and the extended existing F3
  10,000-entry case replace five legacy PTY/lifecycle cases. Checks cover explicit
  suggestion acceptance, isolated shared history and restart, no-match draft/cursor
  restoration, chronological navigation across directories, signal redraw and
  literal invalid-byte transport. The F3 stress case now also executes the oldest
  retained selection rather than only checking cancellation/restoration.
  All migrated groups plus retained F3/inspection interactions passed 20 consecutive
  runs: 18 cases per run, 360 cases total, no retries. Evidence:
  `target/m7-3-complete-stability-u_mk6kv7.log`. Only after this gate passed were
  the five mapped legacy cases removed; all other legacy cases remain runnable.
  The final `bash scripts/integration.sh` passed native checks and 108 Python
  cases (107 passed, one APFS-specific skip) in 46.367 s; evidence:
  `target/m7-3-complete-integration-ae96n249.log`. The total is one below the
  earlier 109-case suite because the legacy history stress case is now covered
  by the extended existing F3 stress case instead of a duplicate fixture.
  Initial history test development had an incorrect zero-exit assumption directly
  after Ctrl-C; adding a successful recovery command before EOF corrected the
  assertion and strengthens recovery coverage, without a product change. Its
  retained artifact ends in `-fssmoe52` under `target/test-artifacts/`.
  This remains test-only work against the existing release bundle, native ID
  `73d317384c9225e46d66444f93b46f0fbe7084ef-bb185a3210bc`, protocol 2;
  no new product build, platform, performance or real-terminal acceptance is inferred.
  All selected M7.3 contracts now have mapped replacements without fixed readiness
  sleeps. M7.2's hosted evidence, M7.4 and M7.5 remain open; M7 is not signed off.

- 2026-12-02, M7.3 worker migration slice: six cases in
  `tests/worker_interactions_test.py` replace six legacy lifecycle cases for
  timeout, crash, Ctrl-G/Escape cancellation, stale IDs, fragmented replies and
  caching. A real external worker blocks on per-PID FIFO gates; request/reply
  acknowledgements and fresh screen redraws replace timed readiness sleeps.
  Checks include draft/cursor and command-sequence preservation, worker retirement
  before cleanup, new request IDs, wrong-ID rejection, immediate EOF after a valid
  reply, exact editable insertion and executed output. An extra edit-cancellation
  subcase checks that typing remains usable while a provider is blocked.
  All six cases and the first slice's three cases passed 20 consecutive runs
  (180 test cases, no retries), recorded in
  `target/m7-3-worker-stability-o7oj6upa.log`, before legacy removal.
  The post-removal full integration run passed native checks and 109 Python
  cases (108 passed, one APFS-specific skip) in 45.646 s; evidence:
  `target/m7-3-worker-integration-yfeo4azt.log`.
  This is test-only validation of the existing release bundle, native ID
  `73d317384c9225e46d66444f93b46f0fbe7084ef-bb185a3210bc`, protocol 2;
  no product defaults, protocol, platform or performance claims changed.
  History/shared-history/trap-redraw migration remained open at that checkpoint.
  Hosted CI is still blocked: `gh run list --limit 5` returned HTTP 404 and
  `gh auth status` reports an invalid token (HTTP 401). The CLI is now installed,
  but user re-authentication is required before hosted results can be inspected.
  No credentials were changed and nothing was pushed.

- 2026-11-10, first M7.3 migration slice: `tests/interactions_test.py` replaces
  three legacy PTY scenarios for foreground stop/resume/interrupt, key reads and
  Enter-following typeahead, and reentrant trap reads/timeouts. Readiness now uses
  new fixture output or Zsh's read prompt, not fixed sleeps. Assertions include
  foreground terminal ownership/modes, command statuses, exact restored draft and
  cursor, and clean EOF terminal restoration. The shared session API now splits
  command submission into start/finish for interactive commands; ordinary submit
  retains the same completion checks. The three replacements passed 20 consecutive
  runs (60 scenarios, no retries), recorded in
  `target/m7-3-interactions-stability-rxrww0ii.log`; the combined interaction,
  harness-negative and screen corpus passed all 25 cases. After removing the three
  replaced legacy cases, `bash scripts/integration.sh` passed native module checks
  and 109 Python cases (108 passed, one existing APFS-specific skip) in 43.567 s.
  Initial test-development
  failures were assertion errors (PTY escapes between newline/output and an
  end-of-line expectation after mid-line insertion), not observed shell bugs;
  retained artifacts end in `-ki49kvap` and `-8ecp0i2h` under `target/test-artifacts/`.
  This is test-only work against the existing release bundle, native ID
  `73d317384c9225e46d66444f93b46f0fbe7084ef-bb185a3210bc`, protocol 2; no new
  product build or performance claim. See [the contract mapping](INTEGRATION_TESTS.md#m73-interaction-migration).
  Remaining M7.3 groups, M7.4 and M7.5 stay open. Hosted CI could not be inspected
  because `gh` is unavailable; no branch was pushed or CI gate marked passed.

- 2026-11-05, F8a delivered locally: logical-line motion now preserves a preferred
  input-cell column through Unicode, short/empty lines and resize. Horizontal
  movement, edits and undo/redo reset the preference. Up/Down retain their history
  boundary behavior; new `previous-line` / `next-line` actions stop at buffer
  boundaries and have no default bindings. No protocol/default key changes,
  automatic indentation, atomic line operations or vi work are included.
  `cargo fmt --all -- --check`, locked Clippy and all 22 Rust tests passed.
  Existing-build debug/release integration and a new `python3 scripts/fresh_build.py`
  run each passed native checks and 109 Python cases per profile (108 passed,
  one APFS-specific skip). Final fresh evidence:
  `target/fresh-build/run-lvyn4rbt/report.json`; source SHA-256
  `8a227598784efb0969c85da89e8513945122648d3071a004fba749bfd59d84bc`.
  Native build ID remains `73d317384c9225e46d66444f93b46f0fbe7084ef-bb185a3210bc`,
  protocol 2; the source manifest, not that native ID, identifies the F8a changes.
  Only delivery notes changed after this snapshot.
  Six new `multiline_test` scenarios also passed 20 consecutive corpus runs
  (`target/f8a-stability-xdoq_03k.log`). The old empty-line column-loss regression
  was reproduced before rebuilding; its retained artifact is
  `target/test-artifacts/multiline_test_Multiline_test_preferred_unicode_column_survives_short_and_empty_lines_and_undo-4y7iit0s/`.
  The release 64 KiB Unicode-heavy motion fixture has zero failures and p95
  12.617/12.346/12.533/12.347 ms for up-short/up-long/down-short/down-long,
  meeting the declared 16 ms target. General combined workload targets also
  remain met. See [the workload record](PERFORMANCE.md) for raw reports, the
  measured harness-housekeeping correction and limits. Hosted CI, supplemental
  Ghostty/Kitty/tmux checks, the broader M7.3/M7.4 corpus and actual-use acceptance
  remain open; F8a's targeted tests do not close those gates.

- 2026-11-05, M7.2 local fresh-build gate passed: `python3 scripts/fresh_build.py`
  built debug and release independently from empty output areas. Each profile
  passed native module checks and 103 Python cases (102 passed, one APFS-specific
  skip), including eight new runner regressions. Those eight regressions also
  passed 20 consecutive standalone runs, stopping on any failure rather than retrying.
  Final evidence: `target/fresh-build/run-3uhslmwb/report.json`; source SHA-256
  `d51299ffa320b7a2fbc0903a9c2c6c532aef5a1c5e8c2bab344ad78b4b45421b`.
  Both profiles used native build ID
  `73d317384c9225e46d66444f93b46f0fbe7084ef-bb185a3210bc`, protocol 2,
  Rust 1.98.1, Apple Clang 21 and macOS SDK 27 on arm64 macOS. Full tool/Python
  versions, inputs, logs, configure diagnostics and failure artifacts remain in
  that run directory. The developer's existing debug bundle was unchanged.
  Only delivery notes changed after this snapshot. Hosted positive/negative CI
  evidence, real-terminal acceptance and elapsed-use gates remain unverified.

- 2026-11-05, existing F6a implementation revalidated: `bash scripts/test.sh`
  passed formatting, Clippy, 18 Rust tests and native module checks. Python ran
  95 integration cases: 94 passed, one APFS-specific skip. Provider outcomes,
  preliminary file fallback, protocol failures, cancellation and recovery already
  existed in the source; their delivery notes were stale and are now corrected.
  Native build ID `73d317384c9225e46d66444f93b46f0fbe7084ef-b193adf288fb`, debug
  profile, worker protocol 2. This baseline run used existing build outputs and
  does not establish M7.2 or real-terminal acceptance.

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
M7.1 passed its local automated gate on 2026-09-15; M7.2 passed its local
fresh debug/release gate on 2026-11-05 but still needs hosted CI evidence.
M7.3 passed its local migration gate on 2026-12-02. M7.4's declared deterministic
corpus is implemented and passes locally; its hosted-CI gate and M7.5 remain open.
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

**Local gate passed, 2026-11-05:** `scripts/fresh_build.py` snapshots current source
and the indexed Zsh pin, builds each profile in independent empty output areas,
and retains source hashes, tool/SDK versions, phase logs and failure artifacts.
Both fresh profiles passed 102 integration tests plus one APFS-specific skip;
eight runner regression tests also passed 20 consecutive standalone runs.
The GitHub Actions configuration separates Rust checks from a fresh debug/release
matrix on arm64 `macos-15`, with artifact
upload attempted even on failure. See [the runner contract](INTEGRATION_TESTS.md#fresh-build-validation).
Recorded hosted passes and the deliberately failing hosted diagnostics check
remain unverified; configuring a workflow does not close this milestone.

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

**Local gate passed, 2026-12-02:** all selected contract groups below have mapped
`Session` replacements. The complete 18-case corpus passed 20 consecutive runs
(360 cases, no retries), including retained F3 picker and inspection/trap coverage.
The post-removal full integration run passed native checks and 108 Python cases
(107 passed, one APFS-specific skip). Fourteen mapped legacy cases have been
replaced across the slices, with the existing F3 stress case reused rather than
duplicated. See [the contract mapping](INTEGRATION_TESTS.md#m73-interaction-migration)
and the retained evidence paths above. This closes M7.3's local gate only, not
M7.2's hosted evidence, M7.4 boundaries or M7.5 terminal/elapsed-use acceptance.

**First slice delivered locally, 2026-11-10:** foreground stop/resume/interrupt,
key/timed reads, immediate typeahead and reentrant trap reads now use the new
session API. Three replacement cases passed 20 consecutive corpus runs before
their legacy counterparts were removed. [The mapping](INTEGRATION_TESTS.md#m73-interaction-migration)
records preserved contracts and readiness signals. Worker and history/shared-history
groups, trap-redraw migration and the full milestone gate remained open at that
checkpoint.

**Worker slice delivered locally, 2026-12-02:** six worker lifecycle replacements
and the first slice's three cases passed 20 consecutive runs (180 cases, no
retries). Their [contract mapping](INTEGRATION_TESTS.md#worker-lifecycle-contracts)
records gated request/reply readiness and process-retirement checks. The six
legacy worker cases were removed only after that stability gate passed.
History/shared-history and trap-redraw migration remained open at that checkpoint.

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

**First slice delivered locally, 2026-12-02:** four test groups cover 71 declared
UTF-8, escape-key and paste-delimiter deliveries, including observed intermediate
states and explicitly modeled escape resolution. Ten consecutive corpus runs
passed without retries. [The corpus guide](INTEGRATION_TESTS.md#m74-input-split-corpus--first-local-slice)
records the split matrix, queue/read-boundary limits and replay command.
**Paste-size slice delivered locally, 2026-12-02:** below/at/above-1-MiB byte-limit
fixtures check exact output, atomic undo, discard/no-execution and fresh-paste
recovery. Three consecutive runs passed (nine cases, no retries). See the
[paste-size contracts](INTEGRATION_TESTS.md#m74-paste-size-boundaries).

**Wrap/resize slice delivered locally, 2026-12-02:** literal row/cursor fixtures
cover Unicode margins, mid-command editing reflow and completion selection/filter/
cancellation across 20–80-column, 8–24-row surfaces. Twenty consecutive runs passed
(200 scenarios, no retries); [the matrix](INTEGRATION_TESTS.md#m74-unicode-wrap-edges-and-resize)
records the exact scope and byte/stream assertions.

**Termination slice delivered locally, 2026-12-02:** literal controls in partial
paste, actual SIGINT cancellation, and real PTY closure during editing, partial
paste and foreground execution have explicit byte/process/recovery contracts.
Twenty consecutive runs of the seven new scenario and harness test groups passed
(200 scenarios, no retries). [The contracts](INTEGRATION_TESTS.md#m74-partial-paste-interruption-and-terminal-hangup)
record cancellation scope, terminal-mode barriers and natural-exit assertions.

**Local corpus implemented and verified:** all selected groups below now have
routine deterministic coverage: 15 positive groups / 91 scenarios, plus the
harness-negative corpus. The full release integration run passed 125 cases with
one existing APFS-specific skip. Hosted CI evidence remains a separate, currently
blocked part of M7.4's final gate; no native-terminal or working-day pass is inferred.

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
