# Development feature guide

Implemented September 2026. Zsh remains the parser and executor. Native-terminal
visual acceptance and longer daily use remain separate release gates.

## F1: contextual completion

The completion pager fits candidates into the rows left below the prompt and
draft. Resizing keeps the selected candidate and recalculates the page size.
On short screens, the pager gives the input cursor and a candidate priority
over its heading. Page Up/Down moves
through matching candidates; Ctrl-S opens or closes explicit search, and
Shift-Tab from the editor opens completion with search already active. Typing
filters candidates without editing the command, as does pasting in explicit
search. Both initial Tab matches and pager search rank exact labels before
prefixes, preferring matching case within each tier. Pager search then ranks
label substrings, subsequences and description-only matches. Ties preserve
the unfiltered order. If you move the selection, it stays on that candidate
through search changes as long as the candidate still matches. Closing search
clears the filter; Escape dismisses the pager and leaves the command unchanged.

With `completion_auto_insert = true`, Tab inserts a sole match at the end of
the replacement range, or extends a shared unquoted ASCII prefix and keeps the
pager open. Tab falls back to the pager for mid-token edits, ambiguous quoting,
and provider errors. Shift-Tab and `complete-refresh` always go through the
pager. Prefix insertion and subsequent selection are separate undo steps.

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
| git worktree move … / git worktree lock … | Registered linked worktree paths | Complete only the source operand |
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
user config unless a supported literal `-F` selects another file (see below).
Include traversal is limited to depth 8, 64 files, 256 KiB/file, 1 MiB total and
8,192 directory entries. Conditional Host includes are conservative; Match
includes are skipped. No Match/exec evaluation occurs.

`git worktree` offers subcommands and absolute linked worktree paths for
`lock`, `unlock`, `remove`, and the source operand of `move`. Discovery uses
`git worktree list --porcelain -z` in the selected repository; it excludes the
main worktree and respects lock state for `lock` and `unlock`. The destination
of `move` and operands after unsupported flags use ordinary path completion.

tests/completion_context_test.py checks candidates, ranges and arguments parsed
or executed by the built Zsh. Existing worker tests cover cancellation, timeouts,
cache behavior, malformed replies and raw-byte quoting.

### User-defined completion rules

Add one `[[completion_rules]]` table per candidate to `config.toml`. Use
`option` to declare a flag or supply a value for a named option:

```toml
[[completion_rules]]
command = "deployctl"
after = ["deploy"]
option = "--target"
value = "staging blue"
description = "Staging environment"

[[completion_rules]]
command = "deployctl"
after = ["deploy"]
option = "--dry-run"
description = "Preview the deployment"
```

Here, `deployctl deploy --ta<Tab>` offers `--target`, and both `--target sta<Tab>`
and `--target=sta<Tab>` offer `staging blue`. A short option such as `-t` supports
both `-t sta<Tab>` and `-tsta<Tab>`. Use one table per spelling and value.
Options with values require an argument by default and offer the configured
choices in that position. Omit `value` and `path` to declare a flag.

For a long option whose argument is optional, set `optional_value = true` on
each of its value or path rules. Tab completes `--color=da` from those rules,
while a bare `--color` does not consume the next word. Rules for one option in
the same scope must agree on whether the value is required or optional.

Declared short flags can be grouped. If `-q` and `-v` are flags and `-t`
takes a value, `-qv<Tab>` offers extensions to that group and `-qvtsta<Tab>`
completes the value for `-t` while keeping `-qvt`. `-qvt sta<Tab>` also works.
The first value-taking option ends the group; any attached text, including
`=`, belongs to its value. An unknown flag or the `--` separator stops grouped
option completion. This applies to user-defined rules.

For option rules, `after` matches the exact preceding positional words, such as
a subcommand path. Options and recognized option values can occur between those
words. Omit `option` to supply a positional candidate using the original rule
format, where `after` matches all preceding arguments, including options.
Omit `after` or set it to `[]` for the first position. Both forms exclude shell
redirections and any supported wrapper. Option rules stop at `--`, and options
defined in the built-in option schema keep their own behavior.

Use `after_prefix` instead of `after` to apply a rule at multiple positions:

```toml
[[completion_rules]]
command = "deployctl"
after_prefix = ["deploy"]
value = "staging blue"
```

This rule applies at both `deployctl deploy sta<Tab>` and
`deployctl deploy project sta<Tab>`. `after_prefix` matches the exact leading
sequence of **positional words**, so `deployer` does not match `deploy`, and
`deploy` later in a different subcommand does not match. Flags and recognized
option values are omitted from the positional sequence. The condition works
for positional, option and path rules. It accepts one to eight words and
cannot be combined with a nonempty `after`. Overlapping option scopes must
agree on whether the option is a flag, requires a value, or takes an optional
value.

Use `wrappers = ["env"]` to enable a rule only through `env`, or `["sudo"]`
to enable it only through `sudo`. Chains match exactly from outermost to
innermost: `wrappers = ["sudo", "env"]` matches `sudo -n env …`. Use `[]` for
direct invocations. Omitting `wrappers` keeps the rule available through any
supported chain. Leading environment assignments do not count as wrappers.
Rules still name the effective command, and completion never runs a wrapper.
A condition can name up to eight wrappers, using the supported
[wrapper forms](#f1-contextual-completion).

`description` is optional. The editor quotes a configured value as one literal
Zsh argument, including spaces and metacharacters, and leaves arguments after
the edited token in place. Rules are static data. Rebuild the editor and worker
together to use the option rule format.

To complete paths instead of a fixed `value`, set `path = "file"` or
`path = "directory"` on an argument or option rule. File rules also show
directories so you can navigate into them. To filter files by their final
extension, add `extensions = ["toml", "json"]` to a file rule. Extension matching
is case-sensitive and the names omit the dot. For example:

```toml
[[completion_rules]]
command = "deployctl"
after = ["deploy"]
option = "--manifest"
path = "file"
extensions = ["toml"]
```

Redirection targets still use ordinary file completion.

To share definitions independently of your settings, put the same
`[[completion_rules]]` tables in `completions.d/*.toml` next to `config.toml`.
For example, put the `deployctl` tables above in `completions.d/deployctl.toml`.
Files are loaded in filename order after inline rules at startup and on
`rzsh-config reload`. Definition files accept only completion tables and can
contain rules for any command. Both sources share the same validation and limits:
duplicates or conflicting option roles across files reject the reload.
The directory is limited to 256 entries, 32 TOML files, and 64 KiB per file.
`rzsh-config show` includes the combined rules; removing a definition file
takes effect on reload.

Use `rzsh-config reload` to apply changes. Invalid rules leave the last good
configuration active. Rules are limited to 128 entries and 32 KiB of text.
Command names are at most 64 ASCII letters, digits, dots, underscores or
hyphens and cannot start with `-`. Each rule accepts up to eight preceding
arguments of 128 bytes each, a nonempty value of at most 256 bytes, and an
optional description of at most 160 bytes. An option is either a dash and one
ASCII letter or digit, or a double dash followed by an ASCII letter or digit
and then letters, digits, underscores or hyphens, up to 64 bytes total.
Control characters, duplicate definitions and conflicting flag and value
definitions for the same option in one scope are rejected.

### Previewing flags from manual pages

From a source checkout, run `python3 scripts/import_man_options.py COMMAND PAGE`
with a local, uncompressed UTF-8 roff source file (up to 256 KiB). The preview
prints TOML to stdout. Review the output before placing it in
`completions.d` and reloading the configuration.

This experiment handles a deliberately small subset: `.It Fl` tags in mdoc
and `.TP` tags followed by `.B` or `.BR` in man, inside an `OPTIONS` section.
Use `--section DESCRIPTION` when a page lists options under that heading.
The preview recognizes simple comma-separated aliases and skips signatures with
explicit operands. It does not render roff, follow includes, or infer option
values or subcommand scopes. It stops scanning at macro definitions or
conditionals. Generated flags use the ordinary rule scope
before the first positional argument. Verify against the tool's help before
using a generated rule: for example, the local macOS `grep` manual's tag for
`--label` omits its required value, so the preview alone cannot infer its role.

### Docker completion

The `docker` provider offers static first arguments (including `compose`,
`container` and `image`), common subcommands, and selected flags. For example,
`docker compose up --de<Tab>` offers `--detach` without requiring Docker.

In supported `inspect` operand positions, the worker completes resource names
using one of these read-only queries:

| Command being edited | Discovery command |
|---|---|
| `docker container inspect` | `docker container ls --all --format '{{json .Names}}'` |
| `docker image inspect` | `docker image ls --all --digests --no-trunc --format json` |
| `docker network inspect` | `docker network ls --format '{{json .Name}}'` |
| `docker volume inspect` | `docker volume ls --format '{{json .Name}}'` |

Image candidates include `repository:tag`, full `sha256:` image IDs, and
`repository@sha256:…` digests known to the daemon. A bare hexadecimal prefix
completes to a bare full ID. Untagged images are available by ID. The worker
preserves registry hosts and ports in references and does not query registries.

The queries use the configured Docker context and the usual worker deadline.
The worker never runs `inspect` or forwards draft options. It skips discovery
when editing a flag or a `--format` value, or when the draft contains unsupported
options (including explicit Docker host/context overrides). Already typed names
on either side of the cursor are skipped. File candidates remain available
through the normal fallback. Disable both static and discovery candidates with
`disabled_completion_providers = ["docker"]`; user rules for `docker` remain
available.

### npm script completion

`npm run` and `npm run-script` complete the script-name argument by reading
the `scripts` object in the nearest `package.json`, starting in the current
directory and looking up at most 32 directories. The manifest must be a regular
file at most 1 MiB. Only names with string-valued script definitions are offered;
the worker does not run npm or evaluate script bodies.

For a workspace, `npm run --workspace <Tab>` offers declared member package
names. After you choose one, the next Tab completes scripts from that member's
manifest. Start the selector with `./` to complete a member directory, for
example `npm run --workspace ./packages/ap<Tab>`. Relative selectors resolve
from the current working directory; exact absolute member paths are also
supported. The provider accepts `-w` and `--workspace=...` too. It finds the
nearest ancestor manifest with a `workspaces` array or `workspaces.packages`
array, and supports explicit member directories and single-level patterns such
as `packages/*`. It scans up to 64 patterns, 4,096 directory entries, and 128
candidate member directories beneath the root. With repeated `--workspace` or
`-w` selectors, script completion offers only scripts defined in every selected
member. Up to 32 exact selectors can appear before or after the script name,
before the `--` that introduces forwarded arguments. Unresolved selectors yield
no script candidates. Recursive globs, exclusions, parent-directory selectors
that select groups of workspaces, and `--prefix` overrides are outside this scope.

Selection inserts one quoted argument and leaves any trailing `--` and
forwarded script arguments in place. An invalid manifest leaves file completions
available. Disable with `disabled_completion_providers = ["npm"]`.

### Make target completion

`make` completes literal targets and `.PHONY` names from the first Makefile
found in the working directory, in this order: `GNUmakefile`, `makefile`,
`Makefile`. Use a literal `-f FILE` (or `--file FILE`/`--makefile FILE`) to
select one file explicitly. The worker reads up to 1 MiB from a regular file
and never invokes make. It skips recipes, pattern targets, conditional blocks,
macro bodies and continued lines. It does not follow `include` directives.
Already typed targets are skipped; unsupported options such as `-C` leave
ordinary file completion available. Disable the provider with
`disabled_completion_providers = ["make"]`.

### CMake completion

`cmake` completes directories for `-S`, `-B`, `--build`, `--install`, `--open`,
and installation prefix options. `-S` and `-B` also accept joined completions
such as `-Bbuild`. For `-C`, `-P`, and `--toolchain`, it completes file paths.
After `--build` or `--install`, `--config` suggests `Debug`, `Release`,
`RelWithDebInfo`, and `MinSizeRel`; custom names can still be typed. Completion
uses local paths and static values without invoking CMake.

### ripgrep completion

`rg` completes built-in file types for `-t`/`--type` and `-T`/`--type-not`,
including joined short values (`-trust`) and long `=` forms. The worker runs
the installed `rg --no-config --type-list` with the normal completion deadline.
It does not pass draft patterns, paths, or custom type declarations to ripgrep.
The `--color` option offers its fixed modes, and `-f`/`--file` and `--ignore-file`
offer local paths. Disable the built-in provider with
`disabled_completion_providers = ["rg"]`.

### Go completion

`go` completes common commands and the subcommands of `go mod` and `go work`.
For `build`, `install`, `list`, `run`, `test`, and `vet`, `-mod` offers `mod`,
`readonly`, and `vendor`; `-modfile` and `-overlay` offer local paths. The
global `-C` option completes directories, and `go build -o` and `go test -o`
complete output paths. Completion does not invoke Go. Disable its built-in
provider with `disabled_completion_providers = ["go"]`.

### curl completion

`curl` completes common HTTP methods for `--request METHOD` and `-XMETHOD`.
It offers local paths for output, config, cookie-jar, header-dump, and CA-bundle
options. `--output-dir` and `--capath` offer directories. Headers and request
bodies stay free-form. Completion does not invoke curl or make a request.
Disable the built-in provider with `disabled_completion_providers = ["curl"]`.

### tar completion

`tar` completes paths for `-f`/`--file`, `-T`/`--files-from`, and
`-X`/`--exclude-from`. `-C`/`--directory` offers directories. Common dashed flag
groups such as `-xvf` or `-czf` accept a separate or joined archive path.
Traditional dashless option groups and archive member names use ordinary
completion. The provider does not run tar or inspect archives. Disable its
built-in options with `disabled_completion_providers = ["tar"]`.

### jq completion

`jq` completes filter files for `-f`/`--from-file`, module directories for `-L`,
and indentation widths from 0 to 7 for `--indent`. For `--rawfile NAME FILE`
and `--slurpfile NAME FILE`, path completion starts after the variable name.
`--arg` and `--argjson` accept their names and values as typed. Completion does
not run jq or evaluate filters. Disable the built-in provider with
`disabled_completion_providers = ["jq"]`.

### kubectl completion

`kubectl` offers common subcommands and resource types for `get`, `describe`,
and `explain`. `kubectl get -o`/`--output` suggests `json`, `yaml`, `wide`, and
`name`. `--kubeconfig` and `get`/`describe` manifest options offer local paths.
The provider does not invoke kubectl, read kubeconfig contents, or query the
cluster for namespaces, resource names, or custom resource types. Disable it
with `disabled_completion_providers = ["kubectl"]`.

### Python, rustc, and grep completion

- `python` and `python3` share interpreter options, warning actions for `-W`,
  and a curated set of runnable standard-library modules for `-m`. Interpreter
  flags stop after a script, module, command string, stdin marker, or `--`.
- `rustc` suggests editions (including 2024), individual crate and emission
  types, and paths for `-o`, `--out-dir`, and `--sysroot`.
- `grep` suggests binary-file and directory handling modes and paths for
  `-f`/`--file` and `--exclude-from`. Patterns stay free-form.

These providers do not invoke the commands during completion. The shared
disable ID for `python` and `python3` is `python`.

### uv, pytest, Cargo, find, and rsync completion

- `uv` offers project commands, `pip`/`python`/`tool` subcommands and paths for
  project directories and requirements files. `uv run` leaves the executed
  program's arguments to ordinary completion.
- `pytest` offers import and capture modes, configuration and report paths,
  and root and temporary directories. Selection expressions stay free-form.
- Cargo recognizes compiler message formats and offers flags scoped to `test`
  or `doc`, such as `--no-run` and `--document-private-items`.
- `find` offers file types for `-type` and reference paths for `-newer`.
  Find-specific suggestions pause inside `-exec` and related commands and
  resume after an escaped `;` or `{}` followed by `+`.
- `rsync` offers local paths for operands, file lists, pattern files, and
  directory options. Remote operands do not invoke rsync or SSH.

### Dynamic completion helpers

To opt in, add a `discover` rule to your `config.toml`. It can supply
positional arguments or option values and uses the same context conditions as
literal rules. It cannot be combined with `value` or `path` in the same rule.

```toml
[[completion_rules]]
command = "deployctl"
after = ["publish"]
option = "--target"
discover = ["/opt/team/bin/list-deploy-targets", "--local"]
description = "Deployment target"
```

Declare only helpers you trust. rzsh launches the absolute executable with
the configured arguments, in the current directory, as the current user, with
an empty environment and input redirected from `/dev/null`. Draft text and
wrapper options aren't passed to it. Rules in `completions.d` cannot declare
helpers. Discovery runs for explicit completion (Tab, Shift-Tab, or
`complete-refresh`), and successful results use the ordinary short-lived
cache. Configure up to eight helper rules, each with up to eight fixed
arguments. The executable path and each argument are limited to 1,024 bytes.

Print one UTF-8 candidate per line. Spaces and punctuation in a line become
part of a single argument. Blank lines are ignored. Each helper is limited to
16 KiB of output, 64 candidates, and 256 bytes per candidate. Control
characters, invalid UTF-8, and oversized output discard that helper's results.
Completion shares a one-second deadline with the other discovery providers;
if it times out, rzsh stops the worker process group and shows the local
candidates already available.

### Inspecting completion candidates

Run `rzsh completions inspect LINE`, or `rzsh-complete LINE` in a running
rzsh session, to see completion candidates without inserting them. Pass
`--cursor BYTE` to query a position inside the draft; otherwise the cursor
is at the end. The JSON includes the outcome, candidate descriptions,
byte replacement ranges, and the literal bytes Tab would insert. The query
uses the same worker deadline and explicit providers as Tab. It does not
execute the draft.

### Completion feedback and refresh (F6a)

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
respects `completions = false`.

`completion_refresh_test` checks a newly created file within the cache interval,
picker/custom binding, exact executed argument bytes, cancelled-cache invalidation,
editing during a request and timeout recovery.

Completion distinguishes no matches, a missing executable, provider failure,
invalid provider data and timeout. Short fixed notices explain recovery without
displaying arbitrary provider stderr. Notices remain visible beside surviving
candidates while filtering; cancellation dismisses both silently.

Protocol 3 sends one preliminary local-candidate frame before command-specific
discovery, then a final merged result. A timeout, crash or malformed final frame
retains only validated preliminary candidates. Neither frame resets the original
one-second deadline; blocked local filesystem discovery can still time out before
fallback candidates exist. Only successful final results (including no matches)
are cached. Module, worker and build-info protocol versions must match; rebuild
them together after upgrading.

`completion_outcomes_test` covers executable fixtures for each outcome, mixed
provider/file results, exact quoted mid-command argv, uncached failure recovery,
cancellation/edits, and stale, truncated, oversized and repeated protocol frames.

## F6b: per-provider completion control

In the top-level `config.toml`, set:

```toml
disabled_completion_providers = ["brew", "ssh"]
```

The default `[]` enables all built-ins. IDs are case-sensitive `git`,
`cargo`, `rustup`, `brew`, `ssh`, `docker`, `npm`, `make`, `cmake`, `rg`, `go`,
`curl`, `tar`, `jq`, `kubectl`, `python`, `rustc`, `grep`, `uv`, `pytest`,
`find`, `rsync`;
unknown IDs, duplicates and non-array/non-string
values are rejected. `rzsh-config show` includes the canonical policy and
`rzsh-config help` lists each provider's effective state, including the global
`completions = false` override. Invalid reloads preserve the last-good settings;
invalid startup configuration retains the existing defaults-with-warning behavior.

Disabling a provider prevents both static candidates and discovery for that
command, including suggestion-triggered requests. SSH disable skips alias/config
and known-host reads; it is not merely a switch for spawning the `ssh` executable.
Shell commands/variables and files remain available subject to the existing
context restrictions and global completion switch. Other providers remain usable.
There are no configurable shell-command hooks. These switches neither restrict
commands explicitly executed by Zsh nor disable separate Git prompt discovery.
Ordinary history suggestions remain independent of provider completion.

Requests carry the validated policy; canonical policy is part of cache identity.
A successful completion-policy change clears the cache. A reload from a host trap
also retires pending discovery, completion menus and provider-derived ghost text
before polling old results, while preserving history/action menus and Git prompt
work. New completion requests use the new state; invalid reloads do not change it.

Protocol 3 requires the policy field. Old requests are rejected as protocol
mismatches before discovery, and the module rejects protocol-2 replies.
Module, worker, build metadata and smoke checks were updated together; rebuild the
bundle rather than mixing binaries. The one-second deadline and 2 MiB framing
bound are unchanged. `rzsh doctor` checks module/worker compatibility.

`provider_controls_test` covers external sentinels for Tab and automatic
suggestions, SSH FIFO read prevention, unaffected providers and quoted local
selection, last-good reloads with cached/in-flight data, ghost retirement,
effective help, independent Git prompt discovery and protocol-2 incompatibility.

## F6c: shared option-name schema — first slice

The option schema in `completion_context.rs` now supplies both names/descriptions
and value roles for the Git/Cargo/SSH subset. Git global options apply before the
subcommand; subcommand options are scoped rather than inferred from the next
word. Notably, `git -C` takes a directory, while `git branch -C` copies a branch
and must not consume the next token as a directory value.

| Context | Declared option-name subset (long names and aliases) |
|---|---|
| Git before the subcommand | `-C`, `-c`, `--git-dir`, `--work-tree`, `--no-pager`, `--help`, `--version` |
| `git restore` | `--source/-s`, `--staged/-S`, `--worktree/-W`, `--ours`, `--theirs`, `--patch/-p`, `--quiet/-q`, `--help` |
| `git rebase` | `--onto`, `--interactive/-i`, `--continue`, `--abort`, `--skip`, `--quit`, `--rebase-merges`, `--quiet/-q`, `--verbose/-v`, `--help` |
| `git branch` | `--set-upstream-to/-u`, `--unset-upstream`, `--delete/-d/-D`, `--move/-m/-M`, `--copy/-c/-C`, `--list/-l`, `--format`, `--quiet/-q`, `--verbose/-v`, `--help` |
| Existing Cargo contexts | `--package/-p`, `--exclude`, `--bin`, `--features/-F`, `--manifest-path`, `--target-dir`, `--target`, `--profile`, `--jobs/-j`, `--color`, `--config`, `--release`, `--workspace`, `--all-features`, `--no-default-features`, `--help` |

This is a finite built-in subset, not a claim to enumerate every installed tool's
options or validate every option/subcommand combination. Cargo retains its
existing generic option subset; exact name-set tests cover build/check/test/run/
clippy/doc. SSH's existing names/value roles also use the schema; selecting an
alternate SSH `-F` file for alias discovery is described in the later slice below.

An option-name prefix starting with `-` avoids ref/metadata/alias discovery;
file fallback remains separate. Pending value roles and redirection paths take
precedence over names, and `--` suppresses option candidates. Opaque values do not
invent option or file candidates. The F6b disable policy still gates all provider
names. Unsupported wrappers/dynamic contexts remain conservative, with no shell
evaluation.

Completion replaces the entire active token, preserving surrounding suffix
arguments. When the cursor is within an option name before an existing `=value`,
it preserves that literal value and reconstructs quoting for the whole token;
only value-taking names are offered in that case. Completing a known value after
`=` keeps the option head. Short aliases use the same roles as their long forms;
combined short-option forms and speculative recovery of unknown value roles are
not added.

`completion_options_test` compares exact candidate sets, byte ranges, insertion
bytes and kinds, including wrappers, quotes, redirections, `--`, inline values,
later Cargo package constraints and preserved comma-list suffixes. External
sentinels prove name-prefix requests do not invoke provider tools. Real menu
selection checks no premature execution, cursor preservation, undo/redo and
exact NUL-separated argv against stock Zsh.
Cargo feature de-duplication and alternate SSH `-F` discovery are described below.
Protocol 3, the one-second deadline and 2 MiB frame bound are unchanged.

## F6c: Cargo feature de-duplication

Feature candidates already present in **other** literal comma-list components
are suppressed. The component containing the cursor is excluded from that used
set, so an existing feature remains completable while editing it. Components
before and after the cursor, plus other recognized literal `--features`/`-F`
arguments in the same parsed command, contribute to the used set.

- Identity comparisons are case-sensitive, even though candidate prefix matching
  remains case-insensitive. Empty components do not suppress anything; existing
  commas, quoting semantics, option heads and suffix arguments are preserved.
- Exact qualified identifiers such as `alpha/serde` suppress the same identifier.
  Bare `serde` and `alpha/serde` are equivalent only when metadata and package
  selection identify exactly one eligible workspace package, `alpha`.
  With multiple eligible packages, ambiguous bare/qualified spellings remain
  available rather than guessing which package a bare name refers to.
- Literal dependency/weak-dependency spellings are not resolved into workspace
  feature aliases. No default-feature, feature-implication or `--all-features`
  expansion is inferred. Quoted whitespace-separated feature sets are not
  normalized by this comma-list slice.
- Another command, arguments after `--`, redirection filenames and dynamic
  values do not provide feature exclusions. No input is evaluated. Existing
  conservative context boundaries and offline metadata discovery are unchanged.

Suppression changes only the offered candidates; it does not rewrite pre-existing
duplicates or validate the whole list. A duplicate-only match reports the existing
no-completions notice without changing the draft or executing anything.
Selection still replaces the whole active token with the updated active component,
retaining other components. Undo/redo and explicitly submitted argv remain exact.

`cargo_feature_duplicates_test` covers forward/backward/current components,
long/short and separate/inline flags, repeated feature arguments, quoted/escaped
lists, Unicode byte offsets, package identity ambiguity, disabled discovery,
no-match recovery and real-shell selection. SSH `-F` alias discovery is described
below. No protocol, cache policy, deadline or frame-bound change is required.

## F6c: literal SSH `-F` discovery

Alias completion uses the last supported literal `-F` in the current SSH command,
including flags immediately after the destination, but not flags belonging to
its remote command. The same selection applies to literal jump-host values.
SSH and wrappers are not launched by discovery; no configuration conditions,
Match/exec, command substitutions or arbitrary options are evaluated.

| Input / path | Discovery rule |
|---|---|
| No `-F` | Read the request home's `.ssh/config` |
| `-F selected` or `-Fselected` | Read `selected` relative to the request working directory |
| `-F /absolute/path` | Read that absolute file |
| `-F=selected` | Attached short argument: read the file literally named `=selected`, **not** `selected` |
| Repeated `-F` | Last parsed value wins |
| `-F none` / `-Fnone` | Skip config alias discovery; `-F ./none` can still read a file named `none` |
| Separate, unquoted `-F ~/selected` | Expand the word-initial `~/` using the request home, including forms such as `~/"config space"` |
| Quoted `-F "~/selected"` or attached `-F~/selected` | No tilde expansion: use a literal `~/selected` path relative to the working directory |
| Missing/unreadable/empty, dynamic, or unsupported root | Do not fall back to default config aliases; unquoted `~other-user` is unsupported rather than querying account databases |

These rules model literal arguments, not general shell evaluation. Wrapper
assignments are not applied to discovery; the request's home/cwd remain its base.
The finite SSH option schema handles known value-taking flags; this is not a
complete OpenSSH parser or support for arbitrary combined short options.
`--` ends option parsing, redirection operands are not selectors, and parsing
stops at the first remote-command word or shell command boundary. Completing an
attached `-F` file argument follows the same literal short-argument semantics.

**Include resolution is independent of the selected root's directory.** Absolute
Include paths stay absolute; `~/...` uses the request home; other relative
Include paths (including nested ones) use `<home>/.ssh`, not the alternate root's
parent. `~other-user`, `$`/`%`/backtick expansion and condition evaluation are
unsupported. Globs traverse path components without a shell, sort matches,
exclude hidden names unless explicitly matched and retain the existing budgets:
root depth 0 with at most 8 Include edges, 64 canonical files including the root,
256 KiB per config, 1 MiB aggregate config bytes and 8,192 enumerated directory
entries. Canonical visits break cycles; oversize configs contribute no aliases.
Conditional Host Includes remain conservative and Match Includes are skipped.
Blocked filesystems remain subject to the outer one-second worker deadline.

Default unhashed `<home>/.ssh/known_hosts` discovery remains independent, including
with `-F none` or a missing selected file. The provider does not follow a selected
config's `UserKnownHostsFile` directive or read system SSH config automatically.
F6b SSH disablement skips both config and known-host discovery entirely.
No network connections are made.

`ssh_config_selection_test` checks exact candidate sets, byte ranges and insertion,
cwd/home/absolute/quoted/attached paths, selector ordering, Includes, conditions,
cycles, depth/file/byte budgets, disabled FIFO reads, dynamic-root rejection and
real-menu selection/undo/redo with exact argv. A separate self-contained
`/usr/bin/ssh -G` fixture verifies the core short-`-F`/last-selector rules without
connections or Match/exec directives; this test invocation is not provider
execution. Protocol 3, cache identity, framing and worker deadlines are unchanged.

## F7a: recent directories

Directory recording is **off by default**. To opt in, set the top-level config:

```toml
record_directories = true

[keybindings]
# Optional; recent-directory has no default key.
alt-d = "recent-directory"
```

At each primary prompt, the editor observes Zsh's logical PWD bytes. A changed,
actually observed path is added to a separate recent-directory store; startup
and enabling recording also observe the current path. This does not parse `cd`
commands, infer visits from command history, traverse directories or canonicalize
symlinks. A failed `cd` does not invent a visit. Changes made by a function are
recorded at the next prompt; intermediate directories within one running command
are not sampled.

Invoke `recent-directory` through Alt-X or a configured binding. It starts only
from an empty **primary** prompt; a nonempty draft or continuation is left intact
with an explanation. Type a case-sensitive byte-substring query, move with
arrows/Tab/Backtab, and press Enter to stage:

```sh
builtin cd -- <shell-quoted recorded path>
```

The picker does **not** execute the command. A second Enter submits it to Zsh.
Escape/Ctrl-G restores the original buffer and cursor; selecting is one undoable
edit. Literal spaces, apostrophes, Unicode, control/raw bytes and logical symlink
paths are quoted without shell evaluation. Staging uses `builtin cd`, bypassing
a function named `cd` while retaining Zsh's normal directory hooks and errors.
Removed or inaccessible paths remain visible; only explicit submission asks Zsh
to access them. Opening/filtering/selecting performs no stat on candidate paths.
The picker snapshots the store on opening; reopen to see another session's visits.

The private state is `$RZSH_STATE_DIR/recent-directories.json`, version 1, with
newest-first raw byte arrays in `paths`. It is separate from command-affinity
metadata. At most 500 unique byte paths are kept, further bounded by 4 MiB serialized
state and 64 KiB per path. Recency is serialized update order under a lock, with no
wall-clock ties or unstable per-query ranking. New data/lock files use mode 0600.
Concurrent updates read/merge under the lock and replace the complete store
atomically; readers see the old or new snapshot.
The recording switch does not disable the existing command-affinity metadata.

Recording is optional local metadata. Lock acquisition waits at most 25 ms;
on contention, malformed state or another I/O failure the prompt remains usable.
A failed observation can be retried at a later prompt if PWD is unchanged;
transient visits may be missed after failures. Existing malformed data is not
silently overwritten. Reads are bounded and reject symlink/non-regular state
files. Atomic rename provides normal restart persistence, not an fsync-backed
power-loss journal or a deadline for arbitrary blocked filesystems.

Disabling recording preserves existing entries and leaves search usable.
Inspect them with `rzsh-config directories list` (safe JSON byte arrays).
Only `rzsh-config directories clear` explicitly clears the list; configuration
reload/disablement is not a clear operation. `rzsh-config help` shows the recording
setting and action. Optional recording failure does not change command status.

`recent_directories_test` covers opt-in/out and clear, actual/function/failed
visits, concurrent shells/restart, spaces/apostrophes/Unicode, a logical symlink,
a removed path, cancellation, exact staged bytes, undo/redo and explicit submission
against stock Zsh, plus malformed/locked/FIFO state and a 500-entry fixture.
Raw invalid path bytes are also covered by Rust store/quoting tests.
F7b insertion into an existing argument has its own action and rules below.

## F7b: insert a recent-directory argument

Use Alt-X → `recent-directory-insert` while editing a literal argument in a
simple primary-prompt command. This action has **no default binding**. An optional
binding in the existing `[keybindings]` table is:

```toml
alt-o = "recent-directory-insert"
```

The picker searches the same snapshot/store as F7a, with the same recency,
substring matching and navigation. Selection inserts the chosen path using
completion's whole-token byte replacement range, safely reconstructing quoting.
Command bytes before and after that range are unchanged, and the cursor ends
immediately after the inserted token. No trailing space is added.

- Bare, single/double-quoted, mixed-quoted and escaped literal argument tokens
  are supported, including an empty quoted argument. A whitespace slot between
  arguments or after a command can insert a new argument without replacing text.
- At a token's start/end, the token under that boundary is replaced, consistent
  with completion. At a genuine whitespace slot, the replacement range is empty.
  The command word itself cannot be replaced.
- This is **whole argument** replacement, not a guess at an option's `=value` or
  a comma-list component. For example, selecting within `--target=old` replaces
  that entire token; use a separate value argument when retaining a flag matters.
- Literal assignment prefixes and the existing recognized `env`/`sudo` wrappers
  are supported. Wrapper command/value slots are not insertion arguments.
  Wrapper assignments are not evaluated by the picker.
- This first slice rejects a draft containing dynamic expansion, globs,
  redirections, pipelines, comments, shell operators/grammar, unquoted newlines,
  unfinished quoting/escapes, unquoted tilde/equals-command expansion or unknown
  wrapper syntax. It also rejects continuation prompts. Rejection preserves the
  full draft/cursor/undo state and explains the restriction rather than guessing.
  Conservative rejection can include forms that Zsh would interpret literally.

Enter in the picker only edits the argument: PWD and command status are not
changed by selection. A later explicit submission executes the edited command
normally under Zsh. Escape/Ctrl-G and no-match Enter restore the exact original
draft/cursor without adding an undo step or changing redo history. A selection
is one undoable edit; one Undo restores all replaced quoting, bytes and cursor,
and Redo restores the insertion. Queries are separate from the draft.

Stored raw bytes are quoted as data, including spaces, apostrophes, Unicode and
terminal-control/invalid bytes. Candidate display escapes controls; neither
selection nor filtering evaluates shell-looking path text. Removed/nonexistent
paths remain insertable without candidate stat/traversal; the eventual command
decides whether and how to access them.

Insertion remains usable with recording disabled and does not record or clear
visits itself. F7a's opt-in recording and explicit clear/privacy rules are
unchanged. `rzsh-config bindings`/`help` expose both distinct actions.
`directory_argument_test` checks whole-token byte preservation through exact
submitted argv, cancellation/no-match/rejection, atomic undo/redo, snapshot/error
handling, a 500-entry fixture, Unicode and hostile raw path bytes. F8b logical-line
operations are described below; bookmarks and recursive project discovery remain
separate work.

## F8a: predictable multiline movement

Up/Down and Ctrl-P/N move between **logical lines**, preserving the preferred
display-cell column across consecutive vertical moves. A short or empty line
clamps the cursor without losing that preference; the next longer line restores
it. Soft-wrapped screen rows are not separate logical lines, and resizing does
not change the preferred column. Columns start at the input text, excluding the
prompt and continuation markers.

Motion uses the same safe input display as rendering: wide/combining graphemes
keep their cell widths; tabs remain the visible four-cell `\x09`, not tab stops;
invalid bytes remain four-cell escapes such as `\xff`. A target inside a wide
grapheme or escape clamps **before** it, never into a UTF-8 sequence. Grapheme
widths remain natural widths even in a terminal too narrow to draw a wide glyph,
where rendering already substitutes `?`.

Horizontal movement (including Home/End or a no-op at a boundary), edits,
undo/redo and replacing the buffer from history start a new column preference.
Opening/cancelling an overlay without changing the draft preserves it.

At the first/last logical line, ordinary Up/Down retain chronological history
behavior: Up recalls an older command; Down goes forward or restores the saved
draft. Recalled commands and restored drafts place the cursor at the end, as
before. `previous-line` and `next-line` are also available in Alt-X and optional
bindings. These pure line actions stop at the buffer boundaries and **never**
recall history. They have no new default keys. For example:

```toml
[keybindings]
alt-o = "previous-line"
alt-j = "next-line"
```

`multiline_test` checks screen cells/cursors and the exact bytes delivered to Zsh,
including short/empty lines, wide and combining Unicode, escaped tabs/invalid
bytes, wrap/resize, history transitions, undo/redo and picker/custom bindings.
Atomic line edits (F8b) have their own action set below; vi mode is not added.

## F8b: atomic logical-line operations

Five named actions are available through Alt-X and optional bindings, with
**no default keys**. They edit the current draft only; they never submit it.
They operate on newline-delimited logical lines, not soft-wrapped screen rows,
and do not infer syntax, indentation or selections.

| Action | Edit | Resulting cursor |
|---|---|---|
| `duplicate-line` | Copy the entire current line immediately below it | Follow the copy at the same byte offset |
| `move-line-up` | Swap current line contents with the preceding line | Follow moved contents at the same byte offset |
| `move-line-down` | Swap current line contents with the following line | Follow moved contents at the same byte offset |
| `insert-line-above` | Add an empty logical line above | Column zero of the new empty line |
| `insert-line-below` | Add an empty logical line below | Column zero of the new empty line |

These actions include the full current line even when the cursor is in its
middle. Newline ownership is explicit: a cursor **on** a newline belongs to the
line before it; a cursor after it belongs to the next line. An empty draft is one
empty line. A trailing newline creates an empty final logical line, which can be
duplicated, moved or used as the insertion target like any other line.

Duplicate and insert add exactly one newline. Duplicating an unterminated last
line produces `original\ncopy`, with no trailing newline invented after the copy.
Inserting below that last line creates an empty final line and therefore a
trailing newline. Move swaps contents across the existing separator, preserving
the number of newlines. Moving the empty final line of `a\n` upward yields `\na`;
moving it back yields `a\n`. First-line up and last-line down are complete
no-ops: no history recall, cursor movement, undo checkpoint, redo loss or preferred
column reset. Moving equal-content adjacent lines still follows the logical line
to the neighboring position and is an undoable operation.

Successful edits reset the preferred vertical column. Existing grapheme-safe
byte offsets travel with duplicated/moved contents, including wide/combining
Unicode, joined emoji, tabs and invalid bytes. If an EOF line ending in raw CR
is moved beside LF, forming a new CRLF grapheme, the cursor clamps before CR
rather than inside that grapheme. Inserted empty lines are not auto-indented.

Each successful operation is exactly **one undoable edit**, restoring the prior
bytes and cursor with one Undo; Redo reapplies it. The earlier paste remains its
own single undo step. Action/history overlay cancellation leaves the original
draft, cursor and undo stack intact. Custom bindings are editing-only: overlay
keys retain their own meanings, and running programs keep normal terminal input.

Operations are literal source edits, including inside quoted strings and
heredocs; they do not automatically repair delimiters or rewrite heredoc syntax.
They may leave a draft syntactically incomplete. Only later explicit submission
asks Zsh to parse/execute it, with the normal incomplete-input behavior.
For example, in an existing `[keybindings]` table:

```toml
alt-d = "duplicate-line"
alt-k = "move-line-up"
alt-j = "move-line-down"
alt-o = "insert-line-above"
alt-u = "insert-line-below"
```

`line_operations_test` checks literal multiline bytes and executed stdout/status,
post-operation cursor insertion, one-step undo/redo and paste undo, final/empty
lines, raw bytes/Unicode, preferred-column reset, wrap/resize, no-history
boundaries, overlay cancellation and unbound action discovery. Rust tests compare
every grapheme boundary in a varied fixture set with an independent split/join
oracle. `scripts/line_operations_bench.py` separately measures middle-of-buffer
edits in a 64 KiB draft rather than conflating them with append-only input.
Hosted/native-terminal acceptance remains separate; no vi mode is required.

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

Live highlighting flags unfinished simple single or double quotes in primary
drafts. It uses the existing lexer and does not attempt to diagnose nested
substitutions or other complex Zsh syntax while typing. The explicit inspection
below still delegates to Zsh's parser.

After a short idle pause, the initial literal command in a simple primary
draft is underlined if clearly missing. Zsh's alias, builtin, function,
reserved-word and command-hash tables are checked first. A bounded worker
checks Zsh's own `path` array, including relative and current-directory
entries, without running the command. With `AUTO_CD`, it also checks the
working directory and `cdpath`. Ambiguous drafts, existing but nonexecutable
paths, failed worker requests, and sessions with named-variable directory
changes (`AUTO_CD` plus `CDABLE_VARS`), spelling correction, or a
command-not-found handler remain unmarked by this check.

Simple `<`, `>` and `>>` redirections are checked in the same idle worker.
The target is underlined for a missing input file, an output whose parent is
missing or not a directory, or an attempt to write to a directory. A new
output file in an existing directory is left unmarked. The worker checks
metadata and never opens or creates the target. Expansions, aliases that can
rewrite the draft, descriptor operations, heredocs, and compound drafts are
left to Zsh. This check does not predict permissions or `CLOBBER` behavior.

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

F1–F4 validation on 2026-09-14: formatting, Clippy, optimized build and existing Rust
tests pass; 70 integration cases pass with one APFS-specific skip. Thirty samples
per performance fixture report zero failures. The 10k-entry history query is
0.495 ms at p95; see PERFORMANCE.md for fixture definitions and limitations.

F8a validation on 2026-11-05: formatting, Clippy, 22 Rust tests and fresh debug /
release integration pass (108 cases plus one APFS-specific skip in each profile).
The declared 64 KiB motion fixture meets its 16 ms p95 target; see PERFORMANCE.md
and MILESTONES.md for evidence and remaining hosted/real-terminal gates.
