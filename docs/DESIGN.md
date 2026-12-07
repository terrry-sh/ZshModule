# Design: a Rust interactive layer over Zsh

Status: development implementation, with acceptance gaps tracked separately in
[MILESTONES.md](MILESTONES.md). The intended v1 is a personal daily shell on Apple
Silicon macOS. The repository is principally a Rust workspace; the pinned Zsh
submodule provides the matching host ABI and authoritative language engine.

## Product boundary

Keep Zsh syntax and execution: aliases, functions, arrays, expansions,
redirections, pipelines, substitutions, conditionals, options, traps and job
control belong to Zsh. Interactive comfort comes from Rust: editing, prompt,
abbreviations, suggestions, highlighting and completion selection. No Fish
process or library is a runtime dependency. Completion definitions here are
native implementations, not copied Fish scripts.

Fish-style nonmodal bindings are the default. Vi mode is the very last planned
work, after all other selected milestones including packaging and rollback.
Replacing ZLE
means its widgets and plugins are outside the compatibility contract. Existing
Zsh completion functions and prompt frameworks are also outside the initial
contract. A separate launcher and configuration prevent accidental mixing of
those environments; stock ZLE remains available through an explicit fallback.
The launcher never changes the user's account shell or existing startup files.

The first replacement is the ZLE module. Completion UI/provider logic is also
implemented in Rust instead of loading Zsh's compctl/compsys stack. Other Zsh
modules remain available to the host; wholesale rewriting of Zsh internals is
not part of v1.

## Components and ownership

```mermaid
flowchart LR
    T[Terminal] <--> E[Rust editor]
    E <--> A[Small C ABI adapter]
    A <--> Z[Pinned Zsh host]
    Z --> X[Parser and execution]
    Z --> H[History and jobs]
    E <-->|Framed requests| W[Rust worker process]
    W --> P[Git, Cargo, rustup, brew and SSH data]
    C[TOML settings] --> E
```

The C adapter compiles against exactly the bundled Zsh headers. It owns Zsh
allocations and object layouts; Rust receives copied byte slices, integer
flags and copied snapshots. Input and filesystem names stay as bytes. Zsh
metafication is converted only at the boundary. Cursor positions in Rust are
raw byte offsets on grapheme boundaries, converted to metafied offsets for the
host's line mirror. Terminal rendering escapes controls and invalid bytes
without changing command bytes.

The editor remains single-threaded. Rust callbacks catch unwinding panics before
returning through C. RAII restores terminal modes during normal returns and
unwinding. Aborting panics and native memory corruption cannot be contained by
that mechanism. No Rust worker thread survives into Zsh's fork paths.

On macOS, Rust modules use a two-level namespace with dynamic lookup for host
symbols. Zsh's older flat-namespace linker mode can leave Rust private symbol
bindings unresolved. Every build smoke-loads both modules before publishing the
launcher. Both modules can coexist; the demo retains independent unload tests.
Native link targets explicitly depend on the Rust archive and a profile stamp,
so Rust-only edits and debug/release switches both relink the modules.

Signals remain owned by Zsh. While Rust runs, native handlers queue signals;
the editor explicitly returns to a C safe point to drain the queue and run traps.
The host must never invoke allocating trap code asynchronously inside Rust's
allocator. The terminal is temporarily restored while host events run. Tests
cover a trap during editing, but the remaining reentrancy/termination matrix is
part of the M1 acceptance gate.

Editor selection occurs at startup. The native module refuses hot unloading
because editor/configuration TLS and callbacks live for the shell process.
The demonstration arithmetic module has no such persistent state and retains
its unload/reload tests.

## Parser contract

The host offers a parse-only probe with three outcomes: complete, incomplete,
invalid. It saves/restores lexer/parser context, temporary heaps, error flags,
line number and exit status and queues signals around parsing. Enter submits
complete or invalid input to Zsh; only incomplete input adds a continuation
line. The probe never evaluates substitutions or executes input.

A small host patch records an unterminated heredoc during probing; normal Zsh
EOF behavior remains unchanged outside the probe. The Rust lexer is deliberately
conservative and supplies only display/abbreviation/completion context. It does
not replace Zsh's grammar or decide what executes.

`rzsh-probe --json INPUT` returns classification, captured Zsh diagnostic text
and a byte range. Invalid input uses a conservative line range; incomplete input
uses an EOF position. It does not claim token-precise ranges through aliases.
A private memory stream captures diagnostics without redirecting shell stderr.
Trailing backslash continuation is recorded by a probe-only lexer flag.
Complex lexer contexts must fail conservatively rather than invent shell
semantics. The automated gate includes a stock-parser corpus and repeated
side-effect checks; broader grammar fuzzing remains ongoing validation.

## Editing and display

A byte buffer and byte cursor support insertion, grapheme motion/deletion,
word/line motion, multiline editing, kill/yank and bounded undo history. A paste
is one undoable edit, at most 1 MiB, with no automatic execution. Oversized pastes
are drained to their end marker and discarded. Decoding yields to host events
between batches. NUL is excluded and CRLF/CR normalize to LF in pasted input.
The renderer models terminal cells separately from
bytes, clips headers/menu rows, wraps input and keeps a viewport around the
cursor. Prompt and provider text cannot inject terminal control sequences.
Queued keystrokes share a redraw, with an 8 ms scheduling interval during
continuous input. Readiness checks do not consume bytes; input after Enter stays
available to the running command. Host events still run between keys, with the
current line mirrored before traps run. Appending at the end needs no scan to
find the cursor's next grapheme boundary.

Unbound logical-line duplicate/move/insert actions share byte-buffer primitives,
not screen-row transformations. They edit whole newline-delimited contents with
one checkpoint; swaps preserve separators and follow the same byte offset, while
insertions create an empty line at column zero. Empty EOF lines are explicit,
boundary move no-ops preserve stacks/preference and never recall history, and
successful edits reset vertical column preference. New CRLF joins clamp cursor
placement to a safe grapheme boundary. No operation submits input or infers
indentation/shell grammar. See [F8b's rules](FEATURES.md#f8b-atomic-logical-line-operations).

The first prompt is two lines, directory and Git context above an input marker.
It adds nonzero status, duration of at least one second, root and SSH indicators.
No special font is required. Dark/light palettes and an ASCII marker are
configurable. Terminal colors use ANSI escapes; full Kitty protocol negotiation,
terminal-reflow behavior and font-specific width choices need the manual matrix.

Abbreviations are literal command-position or anywhere rules. Space and Enter
trigger them; quotes, comments, heredoc bodies and pasted text suppress them.
A single `{{cursor}}` marker places the cursor and keeps the result editable.
Ctrl-Space bypasses expansion. Undo restores the abbreviation and cursor in one
step. Expanded input is what Zsh receives and records.

Suggestions use Zsh history, with optional directory affinity and debounced
native completion fallback. Acceptance is explicit, whole or one word at a
time. Ctrl-R finds substrings and leaves a selected result editable. Zsh owns
cross-session history storage and options. The history picker also supports
optional fuzzy matching, a directory filter and a scrollable multiline preview.
Escape restores the exact draft/cursor. Idle shared-history refresh preserves
the selected command; the supported import limits are recorded in
[FEATURES.md](FEATURES.md).
Affinity stores a command fingerprint
and directory; it is optional ranking metadata, not a second command history.
It uses a private temporary file, atomic rename and a nonblocking advisory lock.
The adapter walks Zsh's history ring once when copying the retained 10,000-entry
snapshot. Suggestion ranking uses a separate copy, so affinity and provider
suggestions cannot reorder Up/Down navigation or invent history-search results.

## Asynchronous work and completion

The worker speaks protocol 3, length-prefixed JSON capped at 2 MiB.
Requests include ID, working directory, input/cursor revision, command names,
variable names, PATH, home and a required validated disabled-provider policy.
Older versions are rejected before decoding the changed fields or starting
discovery. Responses carry replacement ranges, insertion
bytes, labels, descriptions and candidate kinds. Selection replaces a token,
using Zsh-safe quoting, rather than concatenating executable source.

Worker pipes are nonblocking in the editor. A request has a one-second deadline.
Cancellation kills the worker process group, including provider descendants.
Escape and Ctrl-G both cancel a pending completion. Nonblocking setup errors
retire the child. Reads assemble exactly one bounded frame, preserving a complete
reply even if the worker exits immediately afterward. Malformed/truncated replies
retire the worker; the next request starts a fresh child. Fragmented replies and
interrupted system calls are tolerated.
A changed input/cursor invalidates stale results; protocol/version/ID mismatches
are discarded. Provider failures leave editing operational. Git status is
asynchronous and tied to the prompt's directory.

Providers run explicit argument arrays, with no evaluation of the input buffer.
Cargo metadata is offline and excludes dependency resolution. Git status avoids
optional index locks. Provider execution still trusts the user's executable PATH
and local tool configuration, like other shell tools. Initial providers cover:

| Provider | Initial data |
|---|---|
| Shell/files | Builtins, aliases, functions, variables, PATH executables, quoted paths |
| Git | Subcommands/options, refs, remotes, tracked/untracked paths, leading directory options |
| Cargo | Common commands/options, package/bin/feature metadata |
| rustup | Common actions, toolchain/component/target lists |
| Homebrew | Common commands/options and installed formulae/casks |
| SSH | Literal Host aliases, bounded Include traversal and unhashed known hosts |

The menu supports filtering, navigation, insertion and cancellation. Current
providers are a subset. F1 adds contextual option values, literal env/sudo wrapper
recognition, Cargo package/bin/feature filtering and mid-command replacement.
The [feature guide](FEATURES.md) records the supported matrix and limitations;
SSH Match evaluation remains deferred. A 750 ms completion
cache holds at most 32 entries and 4 MiB. Keys include directory, input/cursor,
PATH, home, the shell symbol snapshot and canonical provider policy. A successful
completion-policy reload clears cache; an active editor drops old completion
requests/menus and provider-derived ghosts before polling replies. Git prompt
discovery and ordinary history suggestions remain separate. It stores plain data across prompts,
with no worker handle inherited across shell execution. The worker itself lives
for one editor request (one prompt session). Cache expiry limits stale filesystem
results; edits and request IDs still prevent applying a result to a different
buffer. Provider stdout and protocol frames are capped at 2 MiB.

Recent directories are separate from command history and command-affinity
fingerprints. Opt-in primary-prompt PWD observations preserve logical bytes in a
bounded 500-path/4-MiB store, merged under a short-budget lock and atomically
replaced. Recording failure is optional metadata loss, never a prompt error.
The action snapshots that store without traversing/statting candidate paths;
selection stages quoted `builtin cd --` from an empty draft and never executes
it. Explicit submission returns control to Zsh for hooks, permissions and errors.
See [F7a](FEATURES.md#f7a-recent-directories) for persistence, clear and privacy rules.
The separate `recent-directory-insert` action reuses that picker with an immutable
draft and completion-derived whole-argument range. A conservative lexical check
rejects dynamic/ambiguous grammar rather than evaluating it. Acceptance uses one
buffer replacement with shell-quoted bytes; cancellation/no-match return the full
original buffer, including cursor and undo/redo state. No picker operation submits
input or stats candidate directories. See [F7b](FEATURES.md#f7b-insert-a-recent-directory-argument)
for supported literal contexts and whole-token versus option-value semantics.

## Configuration, build and rollout

TOML uses defaults and rejects unknown settings. An invalid reload keeps the
last good configuration. The action registry supplies named actions, effective
bindings and the searchable action picker. Binding overrides apply only during
editing; overlay navigation and running-program input retain their own rules.
Abbreviation add/erase operations are session-local; explicit save/remove-saved
operations atomically update a dedicated managed file under a lock. Precedence
is main config, saved definitions, then init/session overrides.
Optional `init.zsh` provides shell setup in the isolated profile.
History/settings can be redirected with XDG or RZSH directory overrides.
`rzsh doctor` checks the host, module/probe, worker protocol and configuration;
`rzsh init` creates an example without overwriting it.

The build uses upstream release commit
`73d317384c9225e46d66444f93b46f0fbe7084ef`, a hash of patches/build script and
Cargo's lockfile. The native build snapshot is under target and the submodule
stays pristine. Rust-source changes are tracked by Cargo, not encoded into the
native snapshot directory name; the build ID is not a complete binary digest.

M8a's local packager uses M7.2's frozen-source/isolated-build flow rather than
relabeling existing target outputs. The portable manifest binds complete source
and toolchain/build provenance to all shipped file hashes/modes and system-library
requirements. The bootstrap verifies consistency before launching matching
components; it is not an authentication/signing mechanism. A macOS executable-
relative module-path hook handles stock/noninteractive startup without importing
environment MODULE_PATH or using build-directory paths. The hook is limited to
the packaged libexec/zsh layout and disabled for elevated execution; native paths
are metafied before entering Zsh parameters. See [local bundles](BUNDLES.md).
No publication, account-shell change, installation or rollback is implied.

Milestones are gated by evidence, particularly M1. The validation stack is Rust
unit/property checks, ABI lifecycle tests, parser differential/side-effect tests,
real PTYs, provider fixtures, release performance measurements and a manual
Ghostty/Kitty/tmux matrix. Initial targets are p95 startup under 150 ms, key echo
under 16 ms and cached completion under 50 ms, measured separately with documented
fixtures. Ten working days of personal use with no unresolved critical editing,
syntax, history or terminal-restoration failures is required before v1 is marked
ready. That interval cannot be replaced by an automated test pass.

## Upstream references

The checked-out source is authoritative for this ABI:
[Zsh 5.9 source](https://github.com/zsh-users/zsh/tree/73d317384c9225e46d66444f93b46f0fbe7084ef),
`Src/init.c` editor dispatch, `Src/Zle/zle_main.c` entry contracts,
`Src/input.c` line consumption, `Src/parse.c`/`Src/lex.c` parsing,
`Src/hist.c` history/metafication, `Src/signals.h` signal queue discipline and
`Src/Modules/example.c` module registration.
