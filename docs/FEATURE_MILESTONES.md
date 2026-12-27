# Feature roadmap

The [next-milestone plan](NEXT_MILESTONES.md) organizes release validation,
F6–F8, proposed M8 packaging and finally F5 vi editing into ordered slices.
Feature numbers identify scope; they do not mandate delivery order.

Proposed 2026-09-14. These milestones extend the existing Rust editor over Zsh.
F1–F4 have development implementations and real-shell integration scenarios;
the [feature guide](FEATURES.md) records implemented interfaces and limitations.
Performance and native-terminal acceptance remain explicit gates. F5 is the very
last priority, after all other selected work, including M8 packaging and rollback.
These features are not required to close the existing v1 acceptance ledger.
Feature development can proceed alongside M7, with release scope chosen explicitly
instead of continually expanding the v1 finish line. Zsh remains responsible for
syntax, execution, jobs and history storage.

F6b per-provider completion controls are implemented in the development bundle
with protocol 3; see [the interface and compatibility rules](FEATURES.md#f6b-per-provider-completion-control).
F6c's option-schema, Cargo duplicate-feature and literal SSH `-F` discovery slices
are implemented. F7a opt-in recent-directory search/staged cd is verified locally;
F7b literal-argument insertion and F8b's five unbound logical-line operations are
verified locally, with explicit newline/cursor and single-step undo rules.
Hosted/native-terminal acceptance is not inferred from local feature development.
M8a's local isolated archive/identity/relocation gate is also verified; this is not
publication or installation. See [local bundles and remaining gates](BUNDLES.md).
M8b's owned staging/rollback/removal gate is verified in disposable homes,
including actual A/B archive compatibility and real running-session leases.
No real-home install or external acceptance is inferred.

The initial priority is the everyday Git/Rust shell workflow already represented
by the built-in providers. Each milestone should ship in small vertical slices:
visible behavior, configuration/help, and a real-shell integration scenario.
The sections below retain the milestone intent; the feature guide records the
implemented command names and configuration fields.

### Fish-inspired highlighting and completion parity

Use [Fish's interactive behavior](https://fishshell.com/docs/current/interactive.html)
as the reference while keeping Zsh parsing and quoting. The first slice adds
live feedback for unfinished simple quotes and a completion pager with paging
and explicit search. Opt-in Tab insertion adds sole-match insertion and safe
shared-prefix extension. Idle highlighting for clearly missing initial literal
commands uses Zsh's name tables and a bounded filesystem check.
The same worker flags clearly invalid literal input and output redirections.
The same pager offers Docker candidates and declarative user-defined positional
arguments, subcommand-scoped flags, option values, and extension-filtered paths.
Reusable definitions can be loaded from `completions.d/*.toml`. Declared short
options can be grouped without losing preceding flags, and long options can
complete optional values attached with `=`. Prefix conditions let a rule
apply across argument positions within a subcommand.
Wrapper conditions can restrict a rule to an exact `env`/`sudo` chain.
Inline rules can opt into fixed-argument discovery helpers with bounded output
and the completion worker deadline. Real Zsh PTY tests check exact arguments
and local fallback on timeout.
CMake completes paths for configure/build/install options and offers standard
configuration names for build and install mode without launching CMake.
Git worktree completion adds subcommands and discovers linked source paths
with a read-only porcelain query.
ripgrep completes file types with a fixed `--no-config --type-list` query,
and recognizes color modes and file-valued options.
Go completes commands, module and workspace subcommands, module modes, and
selected path options without launching Go.
curl completes request methods and file and directory options without
invoking curl.
tar completes archive paths and directory options, including common dashed
short-option groups, without opening archives.
jq completes file bindings after the variable name, plus filter paths, module
directories, and indentation widths.
kubectl completes common resource types, output formats, kubeconfig paths, and
manifest paths without contacting a cluster.
The Python, rustc, and grep slices use
[Fish 4.3.0's completion definitions](https://github.com/fish-shell/fish-shell/tree/4.3.0/share/completions)
as behavioral references, with native options and local paths and no Fish
runtime dependency.
An offline roff fixture experiment extracts flag-only declarations into
reviewable TOML. A real Zsh PTY verifies insertion from the generated rules.
Previewing the local macOS `DESCRIPTION` sections yielded 8 flag spellings
for `cat`, 41 for `ls`, and 64 for `grep`. The `grep` preview skipped the
explicit operand for `--after-context` but also surfaced `--label`, whose
required operand is absent from its tag. This supports a review step before
using generated rules.

| Remaining completion work | Acceptance criteria |
|---|---|
| Definition coverage | Broaden common command families and measure manual-page extraction coverage against installed tools. |

Next command families to evaluate, prioritized for Python, Rust, and common
shell utilities:

| Command | First useful completion |
|---|---|
| `uv` | Project, tool, and Python subcommands; environment and requirements-file paths. |
| `pytest` | Test paths, import modes, and output destinations. |
| `cargo` | More test, documentation, and manifest flag coverage. |
| `find` | Predicate values, starting paths, and the boundary before `-exec` commands. |
| `rsync` | Local source and destination paths, plus filter-file and file-list options. |

On 2026-12-27, `bash scripts/integration.sh` ran against the combined release
build through the tar completion slice: 252 passed and one APFS raw-filename
test was skipped (253 total, 244.859 seconds). This includes the real Zsh PTY
checks for exact argument insertion. The local log is
`target/combined-parity-integration.log`.

Development validation on 2026-09-14: optimized build, formatting, Clippy and the
full existing Rust test suite pass. The full integration run contains 71 cases:
70 pass and one APFS raw-filename case is skipped. F1 has seven contextual
completion scenarios; F2–F4 add eleven real-shell feature scenarios, including
running-program keys, preview scrolling, immediate selection and trap/status
preservation. A trap-output erasure found by these tests is fixed.
All three 30-sample performance fixtures report zero failures; see
[measurements](PERFORMANCE.md). Feature-specific native-terminal visual checks
are listed in [the terminal guide](REAL_TERMINALS.md) and remain pending.

| Milestone | User-visible outcome | First useful slice | Relative size |
|---|---|---|---|
| F1 Contextual completion | Tab offers values appropriate to the current argument | Git/Cargo option values and completion while editing mid-command | Large |
| F2 Discoverable controls and saved abbreviations | Find available actions, rebind them and retain chosen abbreviations | Action/binding help and explicit abbreviation persistence | Medium |
| F3 History picker | Find, preview and reuse a previous command without executing it | A selectable results list with a multiline preview | Medium |
| F4 Inline syntax help | See why input needs another line or contains a syntax error | Explicit inspection using the existing Zsh parse-only diagnostics | Medium |
| F6 Completion feedback and recovery | Understand unavailable results and explicitly refresh them | F6a outcomes/fallback/refresh implemented; provider controls and contexts next | Medium; in progress |
| F7 Recent-directory navigation | Reuse a visited path without reconstructing it | Search visits and stage an editable cd command | Medium; proposed |
| F8 Predictable multiline editing | Preserve cursor intent across lines and edit whole lines | F8a preferred display column implemented; atomic line edits remain separate | Medium; in progress |
| F5 Optional vi editing | Use modal motions and edits without changing shell semantics | Insert/normal modes, core motions and an explicit mode indicator | Large; very last, after all other selected work including M8 |

## F1 — Contextual completion

**Experience:** `cargo run --bin <Tab>` offers relevant binaries;
`cargo test --features=ser<Tab>` completes the value after `=`; a command after
`env NAME=value` or a supported `sudo` prefix retains its own completion behavior.
Completing a token in the middle preserves the rest of the command and its quoting.

Some Git directory handling and Cargo metadata values already exist. The new work
is a consistent argument-context model rather than more undifferentiated word lists.

Deliver in three slices:

1. Classify the active command, positional argument, option name and option value.
   Cover space-separated and `--name=value` forms, `--`, quoted values, and a
   documented subset of `env`/`sudo` wrapper options. Unknown syntax falls back
   conservatively; completion never invokes sudo or evaluates an assignment.
2. Apply that model to Git and Cargo first. Filter Cargo targets/features by the
   selected package where known; handle comma-separated feature values and avoid
   offering flags where a value is required. Describe candidate kinds clearly.
3. Expand providers using the same model: SSH identity/config paths and literal
   aliases from bounded Include traversal; installed Homebrew casks as well as
   formulae. Conditional SSH Match evaluation, including executable conditions,
   is deferred rather than approximated as authoritative configuration.

**Done when:** a published command/context matrix has expected candidates and
replacement ranges; selecting each candidate in a real shell produces the intended
argument bytes. Include spaces, apostrophes, `=`, commas, cursor-in-middle and
wrapper cases. Cancellation, quoting and worker deadlines still hold. Preserve
the documented latency targets with representative fixtures. Ship the Git/Cargo
slice before waiting for every provider expansion.

## F2 — Discoverable controls and saved abbreviations

**Experience:** a user can list effective bindings, open a searchable list of
editor actions, and invoke “edit externally” without remembering Alt-E. After
adding an abbreviation interactively, an explicit save retains it on restart.

Create one registry of named editor actions, descriptions, default bindings and
allowed contexts. Extend configuration beyond the current six rebindable keys
to the existing actions that the input decoder can distinguish reliably. Display
conflicts and unsupported bindings as configuration errors; invalid reloads keep
the last good configuration. Reserve arbitrary multi-key sequences for F5's needs.

Add a small action picker using existing menu rendering. It operates on editor
actions, not arbitrary command execution. Expose effective bindings through help
so the picker and documentation stay consistent with customization.

For persistence, use a dedicated rzsh-owned `abbreviations.toml` beside config.
Proposed precedence is config definitions, saved definitions, then `init.zsh` and
session changes. Explicit save/remove operations affect named saved entries;
ordinary `abbr add`/`erase` remain session-local. Write atomically, serialize
concurrent saves, and preserve unrelated saved entries. Do not rewrite comments
or other settings in the user's main config file.

**Done when:** a customized action works from its binding and from the picker;
help reports the same binding; invalid configuration leaves editing usable.
Saving/removing one abbreviation survives restart with the documented precedence
and concurrent saves do not lose another entry. Opening/cancelling the picker
preserves input and cursor. Keybinding changes take effect only inside the editor;
running programs retain their normal keyboard behavior.

## F3 — History picker

**Experience:** Ctrl-R shows several matching commands, a multiline preview and
a clear selection. Enter returns the selection to the editable buffer; a second
Enter executes it. Escape restores the exact draft and cursor that opened search.

Build on current substring search and shared Zsh history. Add a scrollable results
list and selectable substring/fuzzy matching, with substring as the initial default.
Make result ordering deterministic and keep ordinary Up/Down navigation chronological.
Deduplicate only the displayed results, leaving stored history untouched.

Offer an optional current-directory filter using available affinity metadata.
Entries with unknown directories remain available in the all-history view; never
invent directory, exit-status or duration metadata for older entries. Preview
multiline commands without altering the bytes inserted on selection.

**Done when:** a 10,000-entry fixture can find an old command, distinguish similar
matches, navigate a multiline result and restore an abandoned draft. Shared-history
updates remain visible without jumping the user's active selection. Fuzzy matching
does not silently accept a suggestion or execute a result. Filtering and rendering
remain responsive under the documented workload targets.

## F4 — Inline syntax help

**Experience:** an explicit “inspect input” action shows a short explanation for
an incomplete quote or invalid closing token, with the relevant line highlighted.
Correcting the input clears the message. Enter retains its existing Zsh behavior.

Use the existing parse-only diagnostic API as the source of truth. First expose
inspection through a named action and a compact message row. Respect the current
diagnostic precision: line ranges or EOF positions, not invented token-level fixes.
Render messages as text and preserve the input's byte/cell distinction for Unicode.

Add optional idle inspection only after explicit inspection is stable and measured.
Run parser work on the host's safe execution path, not by moving live Zsh parser
state into a worker thread. Bound automatic work for large buffers, associate the
message with the inspected buffer revision, and discard it on edits. The feature
does not evaluate command substitutions, correct commands or block normal submission.

**Done when:** incomplete quotes, heredocs, nested constructs and invalid syntax
produce consistent feedback without changing variables, directory, history, status
or trap behavior. Editing away from an error clears stale feedback. Unicode and
wrapped diagnostic rows render correctly. Explicit inspection can ship on its own;
idle inspection remains disabled until its responsiveness gate passes.

## F5 — Optional vi editing

**Experience:** choosing vi editing enables insert/normal modes with a visible
mode indicator. Default nonmodal behavior remains available. Completion, history,
paste and external editing have documented transitions in both modes.

This is the very last milestone, after all other selected work, including M7,
F6–F8 and M8 packaging/install/rollback. Newly selected work also precedes vi unless
the user explicitly reprioritizes it. Keep vi-specific preparation deferred.
It builds on F2's action registry and ships in two deliveries:

- **F5a:** mode switching; `h/j/k/l`, word and line-boundary motions; `i/a/I/A`;
  `x`, undo/redo; explicit behavior for Enter, Escape, Ctrl-C and multiline input.
- **F5b:** counts, a bounded operator/motion grammar (`d`, `c`, `y`), `p/P`, and dot
  repeat of supported edits. Document the exact supported combinations.

Choose and document mode transitions before adding bindings: accepting a history
or completion result keeps it editable, paste stays one undoable operation, and
leaving the editor restores terminal modes regardless of vi state. Do not claim
full Vim emulation, ZLE vi-widget compatibility, macros or arbitrary registers.

**Done when:** each documented motion/edit has a real-keystroke scenario checking
buffer contents, cursor and executed output, including Unicode and multiline cases.
Nonmodal regressions still pass. Terminal validation specifically covers Escape
versus Alt sequences, mode indicators and restoration after running programs.

## Sequencing and release decisions

F1–F4 now have development implementations. Continue M7 validation while taking
F6a, F8a and F7a as the next useful feature slices. F5 comes last, after M8 and
all other selected work; being post-v1 alone is not enough to start vi.
Detailed F6–F8 designs, dependencies and first changes live in
[NEXT_MILESTONES.md](NEXT_MILESTONES.md). M8 packaging is a separate post-v1
proposal and is not a new requirement for the existing v1 baseline.

For every feature, define the default/opt-in behavior, compatibility impact,
observable scenarios and relevant latency checks before implementation. Extend
the existing harness rather than making a new testing framework per feature.
Real-terminal checks remain explicit where keyboard encoding or rendering matters.

Plugin ecosystems, wholesale ZLE/compsys compatibility, remote/cloud history,
AI command execution and replacing more Zsh internals are outside these milestones.
They would need separate product decisions rather than being prerequisites for
the everyday editing improvements above.
