# Next milestones and delivery plan

Planning revision: 2026-12-04. Unless marked delivered, these are proposed work items, not implemented
features or a release commitment. Default priority is the everyday Git/Rust
workflow. Milestone numbers are stable identifiers, not execution order.

Priority decision: vi editing is the very last work we do. Complete all other
selected milestones, including M7, F6–F8 and M8, before starting F5a. Schedule any
newly selected work ahead of vi unless the user explicitly changes this priority.
Do not start vi-specific preparatory refactors early; shared improvements should
serve the nonmodal features currently being delivered.

## Starting point and ownership

F1–F4, F6a completion feedback/refresh, F6b provider controls and F8a multiline motion are implemented
in the development bundle. The F8a fresh debug/release runs each have 108 passing integration cases
and one APFS-specific skip;
the recorded F1–F4 performance fixtures
pass. Native-terminal visual acceptance remains pending.

| Document | Owns |
|---|---|
| [FEATURES.md](FEATURES.md) | Current interfaces and limitations |
| [FEATURE_MILESTONES.md](FEATURE_MILESTONES.md) | Feature scope and stable F identifiers |
| [MILESTONES.md](MILESTONES.md) | M0–M7 evidence and existing v1 release gates |
| This plan | New milestone designs, dependencies and delivery order |
| [ACCEPTANCE.md](ACCEPTANCE.md) | Actual terminal results and working-day log |

Keep the v1 scope fixed. M7.1 and M7.2 passed their local automated gates;
M7.3 also passed its local migration gate; M7.2's hosted CI checks and M7.4–M7.5
remain open. New feature milestones do not
silently become additional v1 requirements. A changed candidate build needs
affected acceptance checks rerun. An unavailable GUI or CI runner is recorded as
unverified/blocked evidence, never replaced by a passing PTY test.

M7.3's local gate passed on 2026-12-02: foreground/read/trap-read, worker lifecycle
and history/shared-history/trap-redraw contracts have mapped replacements. The
complete 18-case corpus passed 20 consecutive runs (360 cases, no retries);
post-removal integration passed 107 cases plus one existing APFS-specific skip.
M7.4's first local slice now covers 71 deterministic UTF-8, escape and paste-marker
deliveries; ten consecutive runs passed without retries. The paste-size slice adds
raw byte-limit cases immediately below, at and above 1 MiB, including exact output,
atomic undo, discard/no-execution and recovery. Unicode wrap/resize fixtures now
cover editing and completion menus with literal row/cursor and exact-byte oracles;
twenty consecutive runs passed (200 scenarios, no retries). Partial-paste controls/
SIGINT and actual PTY hangups during editing, partial paste and foreground execution
are also implemented and validated, with explicit preservation/exit/recovery
contracts and three new harness-negative checks. Their 20-run corpus passed 200
scenarios without retries; full integration passed 125 cases plus one existing
APFS-specific skip.
M7.4's selected local corpus is now complete (15 positive groups / 91 scenarios).
Its hosted CI gate remains open. Retained integration logs from Actions run
`48547713116` show that both macOS profiles failed the exact-limit and
one-byte-below-limit paste cases. The decoder now batches reads up to the
earliest possible end marker, leaving subsequent input for Zsh. Local release
PTY tests passed at, below, and above the limit and verified that a foreground
command receives input queued after the paste. Hosted verification of the
decoder change is still pending.

## Ordered backlog

| Priority | ID | User outcome | First delivery | Size / prerequisite |
|---|---|---|---|---|
| Delivered locally | M7.1 | Trust a red or green integration result | 16 failure tests verify rejection, diagnostics, cleanup and recovery | Full integration run: 86 passed, 1 skip |
| Delivered locally | F6a | Understand and recover from completion failures | Structured outcomes, surviving file candidates and explicit refresh | Introduced with protocol 2; current bundle uses 3; native-terminal acceptance pending |
| Delivered locally | M7.3 | Trust critical interaction assertions | Mapped foreground/worker/history replacements; 20 consecutive corpus runs and full integration passed | Hosted CI and real-terminal evidence remain separate |
| Local implementation delivered; hosted gates open | M7.2 / M7.4 | Reproduce failures and trust input-boundary handling | Fresh-build runner and complete selected deterministic corpus implemented; record hosted passes and deliberately failing diagnostics | M7.4 checkpoint: 125 passed, 1 skip; GitHub re-authentication required for hosted evidence |
| Delivered locally | F8a | Move between multiline input lines predictably | Preferred input-cell column across Unicode, short lines and resize | Six real-shell scenarios; GUI acceptance pending |
| Delivered locally | F6b | Control completion discovery | Validated provider switches, live worker/cache policy and effective help | 20 consecutive sentinel runs; protocol 3; hosted/native-terminal acceptance separate |
| Delivered locally | F6c | Finish common contexts | Shared-schema option names, Cargo duplicate suppression and literal SSH `-F` discovery | Final integration: 157 passed, 1 skip; hosted/native-terminal acceptance separate |
| Delivered locally | F7a | Reuse a recently visited directory | Opt-in recording/search/staged cd; 20 consecutive directory-suite runs | Final integration: 163 passed, 1 skip; F7b separate |
| Delivered locally | F7b | Use a recent directory in an existing command | Literal-argument insertion preserving prefix/suffix and one-step undo | 20 consecutive F7b runs; final integration: 171 passed, 1 skip |
| Delivered locally | F8b | Edit whole logical lines atomically | Five unbound actions with explicit boundary/cursor semantics and one-step undo | 20 consecutive F8b runs; final integration: 179 passed, 1 skip |
| Ongoing | M7.5 | Use an identified build confidently | Terminal matrix, workloads and ten actual working days | External terminal access and elapsed use |
| Delivered locally, not a release | M8a | Identify and relocate a local bundle | Isolated build, complete identity/notices, source-hidden space/Unicode relocation | 120 repeated bundle/identity groups; full integration: 191 passed, 1 skip |
| Delivered locally, disposable homes only | M8b | Explicit user-local install/rollback | Owned staging, atomic selection, rollback, leases and explicit recovery | 60 repeated lifecycle groups; actual A/B archive gate; integration: 203 passed, 1 skip |

M7.5 runner follow-up, 2026-12-08: `prepare --launcher ABSOLUTE_ENTRY` now
supports an explicit managed or relocated bundle entry in an isolated test home,
records its full bundle ID and validates the actual shell/root/worker identity.
Selection changes between prepare and launch are refused, rather than
misattributed. Five consecutive eleven-group protocol runs pass (55 groups,
no retries); full integration passes 211 cases with one APFS-specific skip.
Evidence: `target/managed-terminal-validation-mfb37c7h.log`.
Protocol tests do not close native-terminal or working-day gates;
see [the exact workflow](REAL_TERMINALS.md#select-a-managed-or-relocated-bundle-explicitly).
| Very last | F5a / F5b | Optional vi editing | Modes/motions first; operators/counts/repeat separately | Large; all other selected work complete, including M8 |

Only one feature slice and one validation slice should be active at a time.
There are no calendar promises until M7.1 and the first fresh build establish
the cost. Sizes describe uncertainty and review scope, not person-day estimates.
Independent planning can proceed while terminal or CI access is unavailable.

## F6 — Completion feedback and recovery

**Problem:** an empty menu is not enough information to distinguish no matching
values from a missing tool, unavailable Cargo metadata or a failed provider.
Explicit refresh is available; the delivered F6a slice also explains provider outcomes.

**Interaction:** Tab retains existing insertion behavior. The result can explain
why command-specific values are unavailable while still showing usable path
candidates. A named complete-refresh action retries the current context without
using its cached result. It preserves draft bytes and cursor until selection.

### F6a: explain outcomes and refresh

**Delivery status, 2026-11-05:** provider outcomes and local-candidate fallback are
implemented with protocol 2. The baseline `bash scripts/test.sh` run passed
formatting, Clippy, 18 Rust tests, native module checks and 94 integration tests
(one APFS-specific skip). This validates the existing implementation, not GUI
rendering or a fresh build. F6b/F6c remained open at that checkpoint; F6b's later
protocol-3 implementation is recorded below.

**Earlier delivery, 2026-09-15:** explicit `complete-refresh` is implemented through
the action picker and optional bindings. It invalidates the matching cache value,
uses the ordinary deadline/request checks and never restores the old value after
cancellation. Real-shell scenarios cover cache-window file creation, exact argv,
picker/binding, cancellation, edits and timeout recovery. Detailed provider
outcomes and file fallback on provider failure were still open at that checkpoint.
The release integration run passed 89 cases with one APFS-specific skip, plus
native module checks. Formatting, Clippy and all 16 existing Rust tests passed.

1. Carry a bounded provider outcome separately from candidate data: success,
   no matches, tool unavailable, provider failure, timeout and cancellation.
   Cancellation dismisses the operation; it is not displayed as an error.
2. Render a short actionable explanation. Failed command-specific discovery
   must not silently look like a successful empty result. Sanitize provider
   text with the existing terminal display rules.
3. Add complete-refresh to the action registry. First expose it through the
   picker and optional binding; assign no new default key before checking the
   terminal key matrix. Refresh bypasses the matching cache entry, retains the
   request deadline and never accepts a late result from the previous request.

**Gate:** fixture executables exercise empty output, nonzero exit, missing tool,
deadline expiry and mixed file/provider results. Create a candidate during the
cache interval: ordinary cached results may remain old; explicit refresh must
show the new candidate. Cancel/edit during refresh and verify no stale insertion.
Selecting a surviving file candidate must produce the intended Zsh argument bytes.

**Delivered implementation design:** keep all discovery in the killable worker.
The original blocking provider read relied on the client's one-second deadline;
timeout killed the whole worker group before any file candidates could be returned.
Simply adding an error message could not satisfy the fallback gate. Discovery is
now split into local candidates and command-specific candidates. Protocol 2 sends
one bounded preliminary response containing local candidates, followed by
the final response with merged candidates and a structured provider outcome.
The client retains the preliminary candidates without resetting the deadline or
caching them. On timeout, crash or malformed final response, it returns those
validated candidates with a short failure notice. It caches only successful final
responses; cancellation drops both pending candidates and notices silently.

Keep the current request ID and replacement-range validation on both frames,
reject repeated preliminary frames, and display the failure notice alongside
surviving candidates. Use fixed outcome categories (unavailable executable,
nonzero exit, invalid provider data, timeout, successful empty result) rather
than forwarding arbitrary stderr. Update module/worker protocol checks and
fixtures together. Test each outcome with executable fixtures, verify files still
select into exact argv, and test truncated/oversized/stale preliminary/final
frames without extending the original deadline. A blocked filesystem remains
subject to the overall deadline; this design does not promise fallback before
local discovery itself completes.

### F6b: per-provider control

**Local gate passed, 2026-12-02:** `disabled_completion_providers = []` in the
main config accepts the case-sensitive built-in IDs `git`, `cargo`, `rustup`,
`brew`, `ssh`; defaults enable all. Unknown IDs, duplicates and invalid types are
rejected, with last-good reload preservation. Shell/files and unaffected providers
remain available under existing context/global-switch restrictions.
Protocol 3 carries a required validated policy and canonical cache identity;
successful policy changes clear cache and retire old menus, ghosts and in-flight
completion results even during a trap reload. Help lists effective states.
Git prompt discovery and explicit command execution are independent; no shell
command hooks were added. See [the interface](FEATURES.md#f6b-per-provider-completion-control).

**Gate:** use an executable sentinel to prove a disabled provider never starts,
including suggestion-triggered requests. Reload while cached data exists, then
verify unaffected providers still work. Shell/module/worker mismatches must fail
clearly if the protocol changes; update its version and smoke check together.

**Recorded verification:** nine sentinel groups passed 20 consecutive final-source
runs (180 groups, no retries); full integration passed native checks and 134 tests
with one existing APFS-specific skip. Rust tests (25), strict locked Clippy,
formatting, protocol-3 build smoke/doctor and the 30-sample combined performance
fixture pass. The latter reports zero failures and meets existing startup/input/
cached-completion targets. Evidence, including both investigated fixture failures,
is retained in [the ledger](MILESTONES.md#recorded-checks). Hosted CI and native
terminal acceptance remain separate; F6c/F7/F8b are not delivered by this slice.

### F6c: finish the common Git/Rust/SSH contexts

**First slice verified locally, 2026-12-02:** option-name candidates share the
schema used to classify value roles. Scoped Git restore/rebase/branch names and
the existing Cargo subset have exact candidate-set/insertion/range tests, including
short flags that differ from Git globals. Names before an existing `=value`
preserve that value; known separate/inline values preserve their role and suffix
arguments. Real menu selection checks argv, cursor and undo/redo. See
[the supported subset](FEATURES.md#f6c-shared-option-name-schema--first-slice).

Verification: 27 Rust tests, strict locked Clippy and formatting, release smoke
checks, 20 consecutive option-corpus runs (1,560 scenarios, no retries) and full
integration (141 passed, one existing APFS-specific skip). The 30-sample combined
performance fixture has zero failures and meets existing targets.
Evidence: `target/f6c-options-bruu71lq.log` and `target/bench-f6c-options.json`.

**Cargo duplicate-feature slice verified locally, 2026-12-02:** other literal
comma-list components and recognized repeated `--features`/`-F` arguments suppress
known duplicates, while the active component stays editable. Matching is
case-sensitive; bare/qualified equivalence is used only for one eligible workspace
package. Ambiguous workspace names, dynamic values and dependency implications
are not guessed. Exact set/range tests and real-shell selection/undo/argv checks
cover this policy. See [the identity rules](FEATURES.md#f6c-cargo-feature-de-duplication).

Verification: 28 Rust tests, strict locked Clippy/formatting, a release rebuild,
20 consecutive feature-corpus runs (1,080 scenarios, no retries) and full integration
(148 passed, one existing APFS-specific skip). The 30-sample combined performance
fixture reports zero failures and meets existing targets. Evidence:
`target/f6c-feature-duplicates-6jm0nl67.log` and
`target/bench-f6c-feature-duplicates.json`.

**SSH slice verified locally, 2026-12-04:** aliases use a selected literal
`-F` file, including separate/attached arguments, last-selector order and flags
immediately after the destination but not remote-command flags. Root paths use
the request cwd or explicit shell-style home expansion; relative Include paths
keep the existing `<home>/.ssh` base even with an alternate root. Match/exec is
never evaluated. Includes retain depth, canonical-file, byte and enumeration
budgets; known-host discovery stays independent. Exact path/range/alias tests,
disabled FIFO checks, bounded traversal and real-shell selection/undo/argv cases
are implemented. See [the published rules](FEATURES.md#f6c-literal-ssh--f-discovery).
Verification passed 29 Rust tests, strict locked Clippy/formatting, a release
rebuild, 20 consecutive SSH-corpus runs (1,280 scenarios, no retries) and full
integration (157 passed, one existing APFS-specific skip). The following 30-sample
combined performance run reports zero failures and meets existing targets.
Evidence: `target/f6c-ssh-final-uyes8rgd.log` and `target/bench-f6c-ssh.json`.
The three selected F6c slices now pass their local gate. Hosted/native-terminal
acceptance remains separate; continue with F7, then F8b.

**Gate:** extend the command/context matrix with exact candidate sets and byte
replacement ranges. Exercise separate and = values, suffix arguments, quotes,
redirections, -- and wrappers through worker requests and actual shell selection.
Unknown syntax remains conservative. Keep automatic directory watching,
arbitrary provider plugins, network discovery and Match/exec evaluation out.

**Implementation touchpoints:** completion_context.rs, completion.rs, protocol.rs,
cache.rs, worker.rs, actions.rs and the editor menu. Preserve the one-second worker
deadline and 2 MiB framing limit. F6a can ship independently of F6b/F6c.

## F7 — Recent-directory navigation

**Problem:** history can find a command, but it is awkward to revisit a working
directory without reconstructing a path or searching unrelated commands.

**Default:** opt-in local directory recording, with no new default key.
The existing command-affinity file is not a directory history: it stores a
command fingerprint and only its last recorded location.

### F7a: record actual visits and select a directory

**Delivered locally, 2026-12-04:** `record_directories` defaults to false.
Primary-prompt logical PWD observations feed a bounded, locked/atomically replaced
separate store. The unbound `recent-directory` action searches a snapshot from an
empty primary prompt and stages quoted `builtin cd --` without execution.
Nonempty drafts are preserved with an explanation; explicit submission retains
normal Zsh hooks/errors. Malformed/contended optional state cannot prevent a
prompt, and disabling recording preserves entries. `rzsh-config directories
list|clear` makes inspection and clearing explicit. See
[the interface and failure/privacy rules](FEATURES.md#f7a-recent-directories).
Verification passed 31 Rust tests, strict locked Clippy/formatting, release
build/smoke checks, 20 consecutive directory-suite runs (120 groups, no retries)
and full integration (163 passed, one existing APFS-specific skip).
The 30-sample 500-entry picker benchmark meets the 16 ms p95 target for all four
operations; the combined fixture also meets its targets with zero failures.
Evidence: `target/f7a-validation-dl0908xv.log`, `target/bench-f7a-directories.json`
and `target/bench-f7a-combined.json`. F7b and hosted/native-terminal acceptance
remain separate.

Observe Zsh's PWD when a prompt is reached. Record a changed, actually visited
directory; do not infer visits by parsing cd commands or reading old history.
Keep a separate bounded store of 500 recent paths, preserving logical path bytes
reported by Zsh. Concurrent sessions merge under a lock and replace atomically;
optional recording failure must not prevent a prompt.

Add recent-directory to the action picker. At an empty prompt, show searchable
recent paths ordered by recency with deterministic ties. Enter stages
`builtin cd -- <quoted path>` in the editable buffer. A second Enter lets Zsh
execute it normally, including its hooks and errors. Escape leaves the exact
original draft and cursor. For the first slice, an existing nonempty draft is
preserved and the action explains that it starts from an empty prompt.

Do not traverse directories or stat every candidate on the editor thread.
A removed or inaccessible path can be displayed as a recorded visit; Zsh gives
the authoritative error if the user submits it. Clear the list only through a
separate explicit operation; disabling recording leaves existing state intact.

**Gate:** two shells visit directories through cd and through a function; failed
cd does not add a fictitious visit. Restart preserves entries. Test spaces,
apostrophes, Unicode, a removed directory and symlink paths. Opening, filtering
and selecting do not change PWD or execute a command. Submission changes PWD
with the same result as the staged command in stock Zsh.

### F7b: use a directory inside an existing command

**Delivered locally, 2026-12-04:** the unbound `recent-directory-insert` action
uses the shared picker and completion's whole-token byte ranges to replace one
literal argument. Prefix/suffix bytes stay unchanged; quoted/escaped/empty
arguments and whitespace slots are supported. Enter only edits; cancellation
and no-match preserve the full draft/cursor, while selection is one undoable edit.
The supported simple-command subset rejects dynamic/ambiguous shell grammar
before loading a store snapshot. It is not an option-value/component insertion
heuristic. See [the interface and scope](FEATURES.md#f7b-insert-a-recent-directory-argument).
Verification passed 34 Rust tests, strict locked Clippy/formatting, release
build/smoke checks, 20 consecutive F7b runs (160 groups, no retries) and full
integration (171 passed, one existing APFS-specific skip). All operations in the
30-sample 500-entry insertion and F7a benchmark regression meet the declared
16 ms p95 target with zero failures; the combined fixture also meets its targets.
Evidence: `target/f7b-validation-r2qhfpqp.log`, `target/bench-f7b-arguments.json`,
`target/bench-f7b-cd-regression.json` and `target/bench-f7b-combined.json`.
Recording stays opt-in and no default key is added. Hosted/native-terminal
acceptance remains separate; F8b is the next local feature slice.

Reuse completion replacement ranges to insert a selected path into one literal
argument, keeping prefix/suffix arguments intact. Contexts involving dynamic
expansion or ambiguous replacement are unsupported and leave the draft intact.
This is a separate delivery from staging cd; no implicit command execution.

**Gate:** exact argv checks for paths inserted mid-command, plus Escape and
single-step undo restoring bytes and cursor. Measure a 500-entry fixture; adopt
the 16 ms p95 input target for this declared workload before enabling by default.
Bookmarks, recursive project discovery and repository switching stay in backlog.

## F8 — Predictable multiline editing

**Problem:** the original vertical movement used byte offsets between logical lines.
Unicode, tabs, short intermediate lines and wrapping need explicit cursor rules.
Line operations should also share semantics with future vi actions.

### F8a: line movement with a preferred display column

**Delivered locally, 2026-11-05:** preferred input-cell columns, shared safe display
widths and named `previous-line`/`next-line` actions are implemented. Existing
Up/Down history boundaries are retained; the new pure line actions do not enter
history and have no default bindings. The Unicode/short/empty-line regression
reproduced lost column intent against the earlier bundle, and six new real-shell
scenarios pass against the development implementation. Formatting, Clippy and
22 Rust tests pass; fresh debug/release integration each ran 109 cases (108
passed, one APFS-specific skip). The 64 KiB Unicode-heavy motion fixture meets
the 16 ms p95 target in all four directions; see [measurement details](PERFORMANCE.md).
GUI acceptance and M7.4's broader boundary validation remain open; M7.3's local
migration gate passed later on 2026-12-02. F8b is not part of this slice.

Define Up/Down within multiline input as logical-line movement, preserving a
preferred terminal-cell column across consecutive vertical moves. Clamp to a
grapheme boundary on shorter lines; retain the preferred column for the next
longer line. A horizontal move or edit resets that preference. Rendering and
motion must share treatment of wide glyphs, combining marks, tabs and displayed
invalid bytes. Soft wrapping does not create a new logical line.

Keep the current transition to chronological history at the outer logical-line
boundary and document it. Expose logical previous-line/next-line actions for
bindings and the picker. Screen-row movement can be designed later; do not mix
the two models in one action.

**Gate:** move down and back up through wide/combining Unicode, short lines,
empty lines, tabs and wrapped lines. Assert byte cursor via executed insertion
and cell cursor via the screen model. Resize between moves and preserve the
logical rule. Test the transition to/from ordinary history and undo after edit.

### F8b: atomic line operations

**Delivered locally, 2026-12-04:** `duplicate-line`, `move-line-up/down` and
`insert-line-above/below` are distinct unbound actions. Duplicate follows the copy;
move swaps adjacent logical contents and follows the same byte offset; insert
creates an empty line at column zero. Final/empty-line and newline ownership rules
are explicit. Boundary move no-ops preserve undo/redo/preferred column and never
recall history. Successful edits are one checkpoint, resetting the preferred
column; none submits. See [the interface](FEATURES.md#f8b-atomic-logical-line-operations).
Verification passed 36 Rust tests, strict locked Clippy/formatting, release
build/smoke checks, 20 consecutive F8b runs (160 groups, no retries) and full
integration (179 passed, one existing APFS-specific skip).
All five actions in the 30-sample 64-KiB middle-edit benchmark meet the declared
16-ms p95 target with zero failures. The F8a navigation regression and combined
fixture also meet their targets. Evidence: `target/f8b-validation-jgbnpnqn.log`,
`target/bench-f8b-lines.json`, `target/bench-f8b-navigation.json` and
`target/bench-f8b-combined.json`. The selected F6–F8 local feature slices are now
verified; hosted/native-terminal/elapsed-use and M8 release prerequisites remain
separate gates.

Add duplicate-line, move-line-up/down and insert-line-above/below as named
actions without default bindings initially. Each operation is one undoable edit.
Specify final-line/no-trailing-newline behavior, cursor placement and boundaries.
Pasted text remains one undo step and no edit submits a command.

**Gate:** exact resulting multiline bytes and executed stdout/status, one-step
undo/redo, cursor preservation where applicable, and cancellation while an
overlay is open. Benchmark middle-of-buffer edits in the existing 64 KiB workload;
report these separately from the existing append-only input measurement.

**Implementation touchpoints:** buffer.rs, editor.rs, terminal.rs and actions.rs.
This milestone supplies shared movement/edit primitives; it does not require
vi, syntax-driven indentation, selections, system clipboard integration or
automatic rewriting of heredoc contents.

## M8 — Relocatable, versioned development bundle

This is a new post-v1 delivery milestone. It does not add packaging requirements
to M7. Local packaging validation does not authorize publication or installation.
Initial platform remains validated arm64 macOS; other platforms need their own
evidence.

### M8a: relocate and identify a bundle

**Local gate passed, 2026-12-04:** `scripts/package_bundle.py` builds through
M7.2's isolated snapshot/environment, records complete source/toolchain/artifact
identity, includes notices and produces only a local archive. The runtime tree
uses executable-relative modules for all modes, verified inventory/hashes and a
pinned worker. Tests extract/move into space/Unicode paths with the fresh
source/build tree hidden, check doctor/stock/noninteractive and interactive smoke,
and reject missing/changed/extra/symlink components.
Verification: final isolated release/archive/source-hidden relocation pass,
10 consecutive 12-group bundle/identity runs (120 groups, no retries), 36 Rust
tests, strict locked Clippy/formatting and full integration (191 passed, one
APFS-specific skip). Evidence: `target/m8a-final-yhmyyaks.log` and
`target/m8a-final-package-0d9c3bdf4a/report.json`.
See [the workflow, exact identity and prerequisites](BUNDLES.md).
No release, runtime-performance, GUI, installation or publishing pass is inferred.
First-party distribution licensing is undeclared and must be resolved before
publication, without blocking local validation. M8b remains separate.

Package the matching Zsh host, module, worker, profile, launcher and required
runtime resources. Resolve paths relative to the bundle, including stock mode
and doctor. Record complete source/build identity and hashes of shipped files;
the current native snapshot ID is not a digest of the entire application.
Declare runtime prerequisites instead of assuming developer tools exist.

**Gate:** extract into paths containing spaces, move the bundle, and run the
integration/smoke subset without the source tree or preexisting target outputs.
Verify doctor, stock and noninteractive modes. Missing/mismatched components fail
clearly. Include required license notices. Build from M7.2's isolated source flow.

### M8b: explicit user-local install and rollback

**Local gate passed, 2026-12-08:** the manager requires explicit `--home`.
Validated staging commits an atomic selection record, retains prior immutable
versions and provides explicit rollback/activate/remove/uninstall/recover.
Owned-prefix/mode/fingerprint checks refuse unrelated files. User config/saved
abbreviations/history/startup files are never removed. Real-shell tests verify
old root/worker pinning and inherited leases that block live-version removal;
new managed public-entry launches use the new selection. SIGKILL checkpoint
tests cover interrupted staging and committed-operation recovery. Default A/B
archives are labelled metadata fixtures. Five consecutive 12-group lifecycle
runs passed (60 groups, no retries), as did all twelve groups against the retained
M8a archive and a new independently isolated-build archive. Full integration
passed 203 cases with one APFS-specific skip in 184.075 s; 36 Rust tests,
formatting and strict locked Clippy pass. Evidence:
`target/m8b-validation-a4vjop6v.log` and `target/m8b-package-0e1d8cb639/report.json`.
All six tested implementation/harness hashes and both archive fingerprints were
rechecked. See [the scope and limitations](BUNDLES.md#m8b-explicit-versioned-management-local-validation).
Only disposable homes were installed into. No publication, real-home/account-shell
change, GUI/hosted/elapsed-use or runtime-performance acceptance is implied.

Stage versioned owned directories and switch an owned launcher reference only
after validation. Keep the previous version available for explicit rollback.
Refuse to overwrite unrelated files; preserve config, saved abbreviations and
history across install, upgrade, rollback and removal. Never change the account
shell or startup files as an installation side effect.

**Gate:** exercise install, upgrade, interrupted staging, rollback and removal
in an isolated home. Existing running sessions keep their matching components;
new sessions use the selected version. Only manifest-owned artifacts are removed.
Automatic updates, system-wide installers and package-manager publication are
separate proposals, not part of this milestone.

## F5 — Vi editing, very last

Retain [the existing F5 scope](FEATURE_MILESTONES.md#f5--optional-vi-editing).
F5a begins only after all other selected work is complete, including M7 sign-off,
F6–F8 and M8 packaging/install/rollback. Its scope is opt-in insert/normal modes, visible mode state,
basic motions/edits and a published transition table for completion, history,
paste, inspection and the external editor. Start by dispatching named actions
with explicit contexts; the current registry maps back to canonical keys and
must not grow into scattered mode-specific remaps.

F5b adds counts, the bounded d/c/y operator grammar, p/P and dot repeat only after
F5a is stable. Document which edits dot-repeat records. Reuse F8 motion primitives
after F8 is complete. Neither F5a nor vi-specific preparation should delay the
nonmodal roadmap or packaging.
Both deliveries need nonmodal regression coverage and real-terminal Escape/Alt
validation. Full Vim emulation, macros and ZLE widget compatibility remain out.

## First reviewable changes

| Order | Change | Evidence before moving on |
|---|---|---|
| 1 | M7.1 failure/cleanup scenarios | Harness rejects bad outcomes, keeps diagnostics, cleans owned children |
| 2 | F6a provider outcomes and explicit refresh | Real-shell failure/recovery cases plus cache-refresh race cases |
| 3 | M7.2 isolated build runner and CI configuration | Local fresh debug/release runs; recorded CI result when available |
| 4 | F8a vertical motion | Unicode/resize cursor corpus and declared performance fixture |
| 5 | F6b controls and all selected F6c slices implemented | Sentinel execution checks, exact context/range matrix and published SSH path rules |
| 6 | F7a recent directories and F7b argument insertion | Two-session/restart/argv checks, literal ranges/undo and prompt responsiveness |

These are implementation slices, not promises that each fits one commit. M7.3's
selected interaction migration is locally complete; continue M7.4. Start M7.5's actual-use log on an
identified candidate as soon as terminal access is available; record changes and
rerun affected gates rather than treating the log as permission to skip validation.

For every delivered slice, record changed behavior/defaults, compatibility,
integration command and result, retained failure cases, measured workload and
remaining environment gates. Use the existing PTY harness and guided terminal
workflow. No performance or terminal pass is inferred from unit-test results.

## Deliberately uncommitted backlog

Automatic idle inspection still needs its own bounded-parser responsiveness
design. History deletion/private-history modes need a concrete Zsh ownership
and shared-session contract before scheduling. Clipboard/selection, arbitrary
provider plugins, cross-platform releases and remote/cloud features have no
scheduled milestone. Revisit them using daily-use findings rather than expanding
the next delivery by default.
