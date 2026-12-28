# Starship vs. rzsh: what to support next

The [current rzsh prompt](PROMPT.md) covers Git operations, project versions,
Rust toolchains, Python environments, AWS session lifetime and deployment
contexts. This inventory maps 27 Starship features to partial or equivalent
rzsh behavior and groups the 82 remaining registry entries by workflow.

This compares **prompt output** against [Starship v1.28.1](https://github.com/starship/starship/releases/tag/v1.28.1).
Starship's [registry](https://github.com/starship/starship/blob/v1.28.1/src/module.rs)
lists 109 names including optional `battery`, plus separate support for
`env_var` and `custom` in the [dispatcher](https://github.com/starship/starship/blob/v1.28.1/src/modules/mod.rs).
These are available features, not defaults. rzsh has [25 selectable names](../crates/rzsh-core/src/prompt.rs);
two are mutually exclusive Git modes. A single rzsh module can cover several
Starship modules, and some features are part of the renderer.

## Remaining priorities

For deployment workflows, consider Terraform/OpenTofu workspace and Pulumi
stack indicators. For extensibility, consider named environment variables and
opt-in command modules. To diagnose latency, add timings and skip reasons.
Today an enabled language module starts its own worker even in directories
where detection ultimately skips the version command.

## Existing coverage and remaining options

Each row maps a Starship feature to the closest current rzsh behavior. The last
column highlights options from the [versioned configuration guide](https://github.com/starship/starship/blob/v1.28.1/docs/config/README.md).

| Starship module | rzsh today | What Starship adds |
|---|---|---|
| `git_branch` | `git` / `git_detailed`: branch name | Remote name/branch, truncation, ignore lists, attached-only display |
| `git_commit` | `git_detailed`: seven digits on detached HEAD | Tags, configurable hash length, display while on a branch |
| `git_status` | `*` or staged, unstaged, untracked, conflict and stash counts; ahead/behind | Separate renamed/deleted/type-change indicators, submodule controls, per-state formats |
| `git_state`, `git_metrics` | Worktree operation and rebase progress, added and deleted lines against HEAD | Per-operation labels and per-metric styles |
| `python` | `python` then `python3`, environment or exported pyenv name, parent of generic venv | Configurable interpreters, pyenv lookup and detection overrides |
| `conda` | `CONDA_DEFAULT_ENV` fallback inside `python` | Independent placement, hide `base`, path truncation, environment filters |
| `rust` | `rustc` version and separate `rust_toolchain` | Numeric version fields, version components and detection overrides |
| `package` | Cargo, Python and npm static name and version | More package ecosystems, private-package visibility |
| `nodejs` | Node version | Highlight mismatch with `package.json` engines; configurable detection |
| `golang` | `go`: local Go version | Highlight mismatch with `go.mod`; configurable detection |
| `aws` | Profile/region aliases, config region fallback and exported session expiry | Credential-aware visibility and additional expiration sources |
| `kubernetes`, `docker_context` | Kubernetes context/namespace and Docker context | Cluster, user, context aliases and detection filters |
| `jobs`, `sudo`, `shlvl` | Job count, noninteractive sudo availability and shell level | Module-specific thresholds and display rules |
| `time`, `battery`, `os` | Live local time, battery charge, OS family | Time formats, battery thresholds and platform-specific symbols |
| `directory` | Home abbreviation and left clipping of the entire header | Repository-root truncation, component shortening, substitutions, read-only marker |
| `username`, `hostname` | `root` and `ssh` indicators only | Actual user and host, aliases, SSH-specific display and styles |
| `status` | Nonzero exit code and failure marker | Pipeline statuses, signal names, per-error symbols and formats |
| `cmd_duration` | `duration`: tenths of seconds at one second or longer | Configurable threshold, milliseconds, long-command notifications |
| `character`, `line_break` | Preset layout, ASCII/Unicode marker, success/failure colors | Configurable symbols by editor mode and arbitrary line-break placement |

## Entirely new prompt modules to consider

The remaining 82 registry entries are grouped below using Starship's names.
These are options to choose from, not a proposed requirement for parity.

| Workflow | Starship modules without a corresponding rzsh prompt feature |
|---|---|
| Other version control and selection | `vcs`, `vcsh`, `jj_bookmark`, `jj_change`, `jj_metrics`, `jj_status`, `hg_branch`, `hg_state`, `fossil_branch`, `fossil_metrics`, `pijul_channel` |
| Environment managers | `direnv`, `mise`, `nix_shell`, `guix_shell`, `pixi`, `spack` |
| Containers and deployment targets | `container`, `singularity`, `vagrant` |
| Other cloud providers | `azure`, `gcloud`, `openstack`, `scaleway` |
| Infrastructure and policy | `terraform`, `pulumi`, `helm`, `opa` |
| Builds and schemas | `buf`, `cmake`, `gradle`, `maven`, `meson`, `xmake` |
| Session and layout | `shell`, `fill` |
| System and network | `memory_usage`, `localip`, `netns`, `nats` |
| Additional runtimes and languages | `bun`, `deno`, `java`, `kotlin`, `scala`, `dotnet`, `ruby`, `php`, `swift`, `c`, `cpp`, `zig`, `lua`, `dart`, `elixir`, `erlang`, `haskell`, `julia`, `rlang`, `perl`, `ocaml` |
| Other languages and document tools | `cobol`, `crystal`, `daml`, `elm`, `fennel`, `fortran`, `gleam`, `haxe`, `mojo`, `nim`, `odin`, `purescript`, `quarto`, `raku`, `red`, `solidity`, `typst`, `vlang` |
| Claude Code status-line profile | `claude_context`, `claude_cost`, `claude_model` |

`git_metrics` counts **lines** added/deleted; `git_detailed` counts **entries**.
`package` reports the project's own version, not the installed interpreter or
compiler. `sudo` concerns cached authorization, distinct from running as root.

## Cross-cutting choices

| Capability | rzsh today | Starship v1.28.1 |
|---|---|---|
| Composition | Ordered left/right lists, per-module templates, classic/compact/plain | Conditional groups, profiles, continuation prompts, fill and newlines |
| Appearance | Dark/light accents, custom marker and per-module symbols and colors | Additional styles, palettes and presets |
| Activation | Fixed current-directory file and extension checks, selected environment variables | Configurable file, extension, folder and environment rules including exclusions, depending on module |
| Extending locally | Add a Rust module and register a probe | Named `env_var` entries; `custom` commands with conditions, shell and OS controls |
| Troubleshooting | `rzsh-config show`, `rzsh-config help`, `rzsh doctor`, browser preview | `starship explain`, `starship timings`, `starship module`, `starship print-config` |
| Slow lookups | Immediate local frame, independent worker updates while editing, one shared timeout setting applied separately to each probe (1000 ms default) | Parallel module computation; 30 ms scan and 500 ms command timeout defaults. Standard Zsh prompt expansion waits for the command's output. |

The important distinction is **parallel computation vs. progressive display**.
Starship [computes modules in parallel](https://github.com/starship/starship/blob/v1.28.1/src/print.rs)
but its [standard Zsh integration](https://github.com/starship/starship/blob/v1.28.1/src/init/starship.zsh)
uses command substitution. rzsh owns the editor and can redraw individual results
after typing starts. Preserve that behavior for new probes. Consider separate
timeouts for fast local reads and slower tools, and a short cache for stable
tool versions keyed by project, PATH and active environment. Deployment targets
and Git state need fresh results when the prompt changes.
