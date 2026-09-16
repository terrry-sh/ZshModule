# Next milestones and delivery plan

Planning revision: 2026-09-15. Unless marked delivered, these are proposed work items, not implemented
features or a release commitment. Default priority is the everyday Git/Rust
workflow. Milestone numbers are stable identifiers, not execution order.

Priority decision: vi editing is the very last work we do. Complete all other
selected milestones, including M7, F6–F8 and M8, before starting F5a. Schedule any
newly selected work ahead of vi unless the user explicitly changes this priority.
Do not start vi-specific preparatory refactors early; shared improvements should
serve the nonmodal features currently being delivered.

## Starting point and ownership

F1–F4 and explicit completion refresh are implemented in the development bundle.
The latest full run has 89 passing integration cases and one APFS-specific skip;
the recorded F1–F4 performance fixtures
pass. Native-terminal visual acceptance remains pending.

| Document | Owns |
|---|---|
| [FEATURES.md](FEATURES.md) | Current interfaces and limitations |
| [FEATURE_MILESTONES.md](FEATURE_MILESTONES.md) | Feature scope and stable F identifiers |
| [MILESTONES.md](MILESTONES.md) | M0–M7 evidence and existing v1 release gates |
| This plan | New milestone designs, dependencies and delivery order |
| [ACCEPTANCE.md](ACCEPTANCE.md) | Actual terminal results and working-day log |

Keep the v1 scope fixed. M7.1 passed its local automated gate; M7.2–M7.5 remain open. New feature milestones do not
silently become additional v1 requirements. A changed candidate build needs
affected acceptance checks rerun. An unavailable GUI or CI runner is recorded as
unverified/blocked evidence, never replaced by a passing PTY test.

## Ordered backlog

| Priority | ID | User outcome | First delivery | Size / prerequisite |
|---|---|---|---|---|
| Delivered locally | M7.1 | Trust a red or green integration result | 16 failure tests verify rejection, diagnostics, cleanup and recovery | Full integration run: 86 passed, 1 skip |
| Now | F6 | Understand and recover from completion failures | Distinguish no matches, unavailable tool and timeout; explicit refresh | Medium; F1/F2 |
| Next | M7.2–M7.4 | Reproduce failures and test real input boundaries | Fresh builds/CI, interaction migration, deterministic byte splits | Existing scope; runner access for CI |
| Next | F8 | Edit multiline commands without cursor surprises | Consistent logical-line movement across Unicode and short lines | Medium; F2 and M7.4 boundary fixtures |
| Next | F7 | Reuse a recently visited directory | Search recent directories and stage a quoted cd command | Medium; F2/F3 patterns |
| Ongoing | M7.5 | Use an identified build confidently | Terminal matrix, workloads and ten actual working days | External terminal access and elapsed use |
| Later | M8 | Run a versioned bundle outside the source tree | Relocatable archive first; user-local install/rollback second | Medium/large; M7 release sign-off and M7.2 |
| Very last | F5a / F5b | Optional vi editing | Modes/motions first; operators/counts/repeat separately | Large; all other selected work complete, including M8 |

Only one feature slice and one validation slice should be active at a time.
There are no calendar promises until M7.1 and the first fresh build establish
the cost. Sizes describe uncertainty and review scope, not person-day estimates.
Independent planning can proceed while terminal or CI access is unavailable.

## F6 — Completion feedback and recovery

**Problem:** an empty menu is not enough information to distinguish no matching
values from a missing tool, unavailable Cargo metadata or a failed provider.
The current cache also has no explicit user refresh action.

**Interaction:** Tab retains existing insertion behavior. The result can explain
why command-specific values are unavailable while still showing usable path
candidates. A named complete-refresh action retries the current context without
using its cached result. It preserves draft bytes and cursor until selection.

### F6a: explain outcomes and refresh

**Delivery status, 2026-09-15:** explicit `complete-refresh` is implemented through
the action picker and optional bindings. It invalidates the matching cache value,
uses the ordinary deadline/request checks and never restores the old value after
cancellation. Real-shell scenarios cover cache-window file creation, exact argv,
picker/binding, cancellation, edits and timeout recovery. Detailed provider
outcomes and file fallback on provider failure are the remaining F6a slice.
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

**Next implementation design:** keep all discovery in the killable worker.
Its current blocking provider read relies on the client's one-second deadline;
timeout kills the whole worker group before any file candidates can be returned.
Simply adding an error message cannot satisfy the fallback gate. Split candidate
discovery into local candidates and command-specific candidates. In protocol 2,
allow one bounded preliminary response containing local candidates, followed by
the final response with merged candidates and a structured provider outcome.
The client retains the preliminary candidates without resetting the deadline or
caching them. On timeout, crash or malformed final response, it returns those
validated candidates with a short failure notice. Cache only successful final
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

Propose disabled_completion_providers = [] in the main config. Disabling one
provider must leave shell/files and other providers usable. Validate provider
names; invalid reloads keep the last good configuration. Propagate configuration
to worker requests and cache identity so reload cannot revive disabled results.
Help lists effective provider state. Do not add configurable shell command hooks.

**Gate:** use an executable sentinel to prove a disabled provider never starts,
including suggestion-triggered requests. Reload while cached data exists, then
verify unaffected providers still work. Shell/module/worker mismatches must fail
clearly if the protocol changes; update its version and smoke check together.

### F6c: finish the common Git/Rust/SSH contexts

Add option-name candidates from the same schema that classifies option values.
Cover Git restore/rebase/branch and the existing Cargo package/bin/features
contexts; suppress duplicate comma-list features where their identity is known.
Use a selected literal SSH -F file for alias discovery, retaining Include limits
and publishing tested path-resolution rules.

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

Reuse completion replacement ranges to insert a selected path into one literal
argument, keeping prefix/suffix arguments intact. Contexts involving dynamic
expansion or ambiguous replacement are unsupported and leave the draft intact.
This is a separate delivery from staging cd; no implicit command execution.

**Gate:** exact argv checks for paths inserted mid-command, plus Escape and
single-step undo restoring bytes and cursor. Measure a 500-entry fixture; adopt
the 16 ms p95 input target for this declared workload before enabling by default.
Bookmarks, recursive project discovery and repository switching stay in backlog.

## F8 — Predictable multiline editing

**Problem:** current vertical movement uses byte offsets between logical lines.
Unicode, tabs, short intermediate lines and wrapping need explicit cursor rules.
Line operations should also share semantics with future vi actions.

### F8a: line movement with a preferred display column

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
to M7 or authorize publishing/installing anything during this planning task.
Initial platform remains validated arm64 macOS; other platforms need their own
evidence.

### M8a: relocate and identify a bundle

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
| 5 | F6b/F6c provider controls and context coverage | Sentinel execution checks and published command matrix |
| 6 | F7a recent directories | Two-session/restart/argv checks and prompt responsiveness |

These are implementation slices, not promises that each fits one commit. Continue
M7.3/M7.4 as affected interactions are migrated. Start M7.5's actual-use log on an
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
