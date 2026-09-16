# Development feature guide

Implemented September 2026. Zsh remains the parser and executor. Native-terminal
visual acceptance and longer daily use remain separate release gates.

## F1: contextual completion

The worker classifies literal words without evaluating shell input. A candidate
replaces the entire active token (start..end byte offsets), quoting its logical
value for Zsh. Surrounding arguments and whitespace remain intact. Comma feature
completion changes the active list component, preserving neighboring components.
A trailing space is added only when accepting at the end of input.

| Context | Candidates | Replacement / restriction |
|---|---|---|
| cargo test --package al / --package=al | Workspace packages | Active token; retain --package= |
| cargo run -p beta --bin ap | Beta's binary targets | Package options on either side of cursor constrain results |
| cargo test -p alpha --features=fast,ser,tail (cursor after ser) | Alpha features starting ser | Preserve --features=fast, and ,tail |
| cargo test --features=alpha/ser | Qualified workspace features | Retain package prefix |
| cargo test --manifest-path … | Paths | Quote spaces/apostrophes; no flags |
| cargo build --target-dir … | Directories | No regular files |
| cargo build --target / --profile / --jobs … | No speculative values | Opaque values |
| cargo run -- --re | Program arguments | No Cargo flags |
| git -C repo restore --source=ma | Git refs in repo | Retain option prefix |
| git rebase --onto ma / git branch -u ma | Git refs | Argument value |
| git commit -m … | No speculative values | Message remains opaque |
| git … -- … | Tracked paths | No options |
| ssh -i … / ssh -F … | Paths | Shell-quoted values |
| ssh al | Literal aliases and known hosts | Bounded Include traversal |
| brew uninstall --cask … / --formula … | Installed kind requested | Unfiltered offers both kinds |

Supported wrappers: literal NAME=value prefixes; env with -i,
--ignore-environment, -u/--unset NAME, --unset=NAME, assignments and --;
sudo with -n, --non-interactive, -E, -H, --set-home, -u/--user,
-g/--group (separate or = values), and --. Wrappers may nest. The worker neither
runs sudo nor applies assignments. Unknown wrapper flags and dynamic command
expressions suppress completion.

This is a finite option schema, not compsys or a complete CLI model. Git -c and
Cargo --config input are not applied to provider queries. Cargo metadata uses
offline/no-deps and can fail for unavailable workspaces. SSH reads the default
user config: -F completes a path but does not switch alias discovery to that file.
Include traversal is limited to depth 8, 64 files, 256 KiB/file, 1 MiB total and
8,192 directory entries. Conditional Host includes are conservative; Match
includes are skipped. No Match/exec evaluation occurs.

tests/completion_context_test.py checks candidates, ranges and arguments parsed
or executed by the built Zsh. Existing worker tests cover cancellation, timeouts,
cache behavior, malformed replies and raw-byte quoting.

### Completion refresh (first F6a delivery)

Dismiss an open completion menu with Ctrl-G, then use Alt-X and select
`complete-refresh` to recompute candidates for the current draft and cursor.
The action has no default key. For an optional editing-context binding, add
`alt-o = "complete-refresh"` under `[keybindings]` in config.toml.

Refresh removes matching entries from the 750 ms cache before requesting fresh
results. Cancellation or failure does not restore the old entry. A successful
result becomes the ordinary Tab cache value. Draft bytes, cursor and command
status remain unchanged until selection; Enter selects and a subsequent Enter
submits. Refresh uses the existing one-second worker deadline and request-ID /
draft checks. Ctrl-G cancels pending work and typing invalidates it. The action
respects `completions = false` and does not change the worker protocol.

`completion_refresh_test` checks a newly created file within the cache interval,
picker/custom binding, exact executed argument bytes, cancelled-cache invalidation,
editing during a request and timeout recovery. More detailed provider failure
reasons and retaining fallback files through provider failure remain F6a work.

## F2: actions and saved abbreviations

Run rzsh-config bindings or rzsh-config help to see effective keys and named
actions from the dispatch registry. Alt-X opens the action picker. Type to filter;
arrows/Tab select; Enter invokes; Escape/Ctrl-G cancels. Opening/cancellation
preserve input and cursor. Bindings apply in the editing context. Overlay
navigation stays fixed, and running programs receive normal terminal input.

The keybindings table maps keys to action names shown by help. Default keys,
Ctrl-letter and Alt-letter are supported; multi-key sequences are unsupported.
Ctrl-H/I/J/M alias Backspace/Tab/Enter. Configuring both names for one physical
key is a conflict. Unknown actions or invalid bindings fail reload and preserve
the last good configuration. Distinct keys may intentionally invoke one action.

    abbr add gs 'git status'  # session-local
    abbr save gs             # persist just gs
    abbr erase gs            # session-local suppression
    abbr remove-saved gs     # remove just gs from saved definitions

Saved entries live in abbreviations.toml beside config.toml. Precedence is main
config < saved definitions < init/session changes. Session overrides and erasures
survive reload and disappear on restart. Removing a saved entry may reveal a main
config definition; it does not clear a session override. Saving reads under an
exclusive lock and atomically replaces the managed file, preserving other entries.
A busy lock fails after two seconds; malformed files remain untouched. The main
config and its comments are never rewritten.

## F3: history picker

Ctrl-R opens results and a multiline preview. Enter selects into the editable
draft; a second Enter executes. Escape restores the original bytes, cursor and
undo state. Ctrl-R/Down/Tab move forward; Up/Shift-Tab move backward. Alt-N/P scroll
preview lines. history_match = "substring" is the default; "fuzzy" uses a byte
subsequence, preferring compact matches with recency breaking ties. Alt-F toggles
the mode within the picker. Neither mode automatically accepts a result.

Alt-D toggles directory filtering; history_directory = false is the default.
Only recorded matching affinity appears in the directory view. Unknown metadata
remains accessible in all-history. The optional store retains 1,000 distinct
command fingerprints and their last recorded directory, not every execution
location.

Displayed results are deduplicated; Zsh history is untouched. Ordinary arrows
remain chronological, including repeated entries retained by Zsh. With
SHARE_HISTORY, incremental imports occur on opening and once per idle second,
preserving the selected command. HIST_FCNTL_LOCK disables active-picker imports
because Zsh's fcntl path can block; normal prompt imports still apply. Snapshots
are bounded to 10,001 Zsh slots, including the current input slot.

## F4: explicit syntax inspection

Alt-I or inspect-input in the action picker calls the existing parse-only probe
on the host thread. Complete input shows a confirmation row. Invalid input shows
the parser message and underlines the reported line. Incomplete input reports EOF
without inventing a token range. Diagnostic control bytes are escaped for display.
Edits clear the result; cursor motion keeps it. Enter retains its existing
submission and continuation behavior.

Inspection never evaluates, corrects or inserts commands. Idle inspection is not
enabled. Explicit inspections use the synchronous parser; arbitrary large input
has no latency guarantee. tests/features_test.py covers Unicode highlighting,
stale-message removal, quotes/heredocs/nested constructs and absence of execution
or state changes.

Queued traps with handlers start below the editable line, clearing menu rows
before execution. The editor establishes a fresh render origin afterward, so
trap output remains visible and the draft/diagnostic can be restored. Untrapped
resize signals still reflow in place.

## Validation

Run bash scripts/test.sh for compiler checks and the integration suite. After an
optimized build, python3 scripts/feature_bench.py --samples 30 measures picker
opening, a 10,000-entry search and explicit inspection through PTY output.
scripts/bench.py retains general startup/editing/completion workload checks.
These are not measurements of actual Ghostty/Kitty paint latency.

Final automated validation: formatting, Clippy, optimized build and existing Rust
tests pass; 70 integration cases pass with one APFS-specific skip. Thirty samples
per performance fixture report zero failures. The 10k-entry history query is
0.495 ms at p95; see PERFORMANCE.md for fixture definitions and limitations.
