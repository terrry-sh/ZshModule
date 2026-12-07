# Local M8a development bundles

This workflow creates and tests a **local archive**, not an installed or published
release. It does not change the account shell, startup files, launcher references
or existing configuration. M7 hosted/native-terminal/elapsed-use acceptance and
M8b installation/rollback remain separate gates.

## Build and validate

From an initialized checkout with the existing native/Rust build prerequisites:

```sh
target/test-venv/bin/python scripts/package_bundle.py
```

The default creates a new evidence directory under `target/packages/`. An optional
`--output-dir target/new-evidence-name` must name a **new** directory; existing
data is never overwritten. Native build evidence paths currently allow only
ASCII letters/digits and `/._-`, rejecting whitespace and shell metacharacters
before any tool runs. Extracted/moved runtime bundle paths may contain spaces and
Unicode.

The command:

1. Uses M7.2's isolated environment and working-source snapshot. It includes
   tracked edits and nonignored new files, excludes prior `target/` outputs,
   records deleted files, and clones/checks out the pinned Zsh gitlink without
   copying submodule dirt or sharing Git objects.
2. Builds a locked release host/module/worker from that snapshot with no inherited
   personal Cargo config, Rust flags or shell state. Cargo download stores and the
   installed toolchain may be reused; **build outputs are not reused**.
3. Rechecks source bytes/modes/file inventory and the Zsh revision, assembles the
   runtime tree, gathers notices, inspects Mach-O dependencies and writes its
   complete identity manifest.
4. Writes a local `rzsh-<identity-prefix>-darwin-arm64.tar.gz` and SHA-256 sidecar.
5. Hides the entire freshly built source tree, including its `target/`, then
   extracts into a path with spaces, moves the extracted tree to another path
   containing spaces/Unicode, and runs the relocation suite. The source tree is
   restored afterward for retained evidence, even if the suite fails.

`report.json` and `logs/` retain commands, phase statuses and diagnostics with no
automatic retries. A failed phase is not an accepted archive. Check the report
status before using its output as validation evidence.

For an already-created local archive, rerun the smoke/relocation gate:

```sh
target/test-venv/bin/python tests/bundle_test.py --archive /absolute/path/to/archive.tar.gz
```

This uses a new private extraction and HOME; it does not install the archive.
The test dependencies are for the harness, not for the runtime bundle.

## Runtime layout and prerequisites

```text
rzsh/
  bin/rzsh
  libexec/zsh
  libexec/rzsh-worker
  libexec/bundle_runtime.py
  lib/zsh/...
  profile/.zshenv
  profile/.zshrc
  share/config.toml
  share/licenses/...
  share/zsh/functions/       # intentionally empty
  manifest.json
```

Use `bin/rzsh` as the supported entry point. Direct `libexec/` execution bypasses
the launcher's manifest checks and is not a supported integrity-checked interface.
The bundle requires:

- **arm64 macOS**, at least the highest minimum OS version recorded in the shipped
  Mach-O load commands. `manifest.json` records that version and all linked system
  libraries. Builds with non-system absolute or `@rpath` dependencies are rejected,
  not silently shipped with a Homebrew/toolchain dependency.
- **Python 3.9+ on PATH**, installed separately, using only its standard library.
  The launcher does not assume macOS provides Python or that Xcode is installed.
- macOS `/bin/bash`, `dirname` and `mkdir` system utilities and the declared
  system libraries. Cargo, rustc, Clang, make, Git and Python test packages are
  **not runtime requirements**.

Git/Cargo/rustup/Homebrew/SSH providers are optional. The relocation fixture runs
with only the Python and OS-tool prerequisites on PATH and no providers.
System Zsh completion functions are not imported: bundled `FPATH` is confined to
the empty directory shown above. This initial bundle ships the built-in worker
completion subset, not upstream's shell-function completion collection.
Elevated setuid/setgid execution is unsupported.

```sh
/path/with\ spaces/rzsh/bin/rzsh doctor --json
/path/with\ spaces/rzsh/bin/rzsh --stock -c 'print $ZSH_VERSION'
/path/with\ spaces/rzsh/bin/rzsh -c 'print RESULT:$((6*7))'
```

The macOS host discovers `lib/zsh` relative to the **actual executable** only in
the explicit `libexec/zsh` layout, not through environment `MODULE_PATH`, which
Zsh intentionally refuses to import. The native hook preserves that restriction,
uses Zsh's internal byte encoding for Unicode paths, and is disabled for elevated
executions. Ordinary development/system layouts retain the configured module path.
Stock `-f` and noninteractive modes therefore do not depend on reading an rc file
to locate modules. The public launcher runs the host with `argv[0] = zsh`;
`argv[0] = rzsh` would incorrectly select Zsh's restricted-shell mode.

The runtime pins its matching worker and refuses foreign `RZSH_WORKER` overrides.
Normal RZSH/XDG config/state-directory overrides remain available. It uses the
bundled profile rather than automatically sourcing personal `.zshrc` files.
`init` is an explicit nonoverwriting operation, not a packaging side effect.
Relocate a bundle before launching it; moving/removing a tree underneath running
sessions is not an M8a guarantee. M8b's versioned manager, described below, retains
active sessions' matching components instead of moving their trees.

## Identity and verification

`manifest.json` schema 1 contains:

- The frozen working-source manifest: project HEAD/status, every source file's
  relative path/type/mode/SHA-256, deleted paths, source aggregate identity, pinned
  Zsh revision and its Git archive SHA-256.
- Release profile, worker protocol, native snapshot ID, build origin/command,
  isolated build environment, Python/build-host identity, toolchain/compiler/SDK
  versions and Cargo.lock hash.
- Cargo-resolved dependency names, versions, sources, locked registry checksums,
  license declarations and included notice names, including build-time crates.
- Required platform/minimum OS, Mach-O architecture/system-library dependencies,
  Python prerequisite and optional provider identities.
- Exact shipped relative file paths, byte sizes, modes and SHA-256 hashes, plus
  directory names. Bundle symlinks and non-regular components are not allowed.

`bundle_id` is the SHA-256 of canonical JSON for the entire manifest excluding its
own `bundle_id` field. The file inventory excludes `manifest.json` to avoid a
self-hash cycle; its content is covered by that aggregate identity. The archive
has a separate sidecar SHA-256. Relocation does not change either identity.
The old native snapshot ID alone still does **not** identify the Rust application.
The source manifest describes a frozen snapshot, not later edits to the checkout.

Before every supported invocation, the standard-library bootstrap checks the
manifest identity, exact inventory, file sizes/modes/hashes, platform and minimum
OS. Missing, changed, extra or symlink components fail with a named diagnostic
before starting the shell. `doctor --json` also reports native editor/probe, module
and worker protocol, configuration and stock-ZLE compatibility.

These are **consistency checks, not signatures or authenticity guarantees**.
The launcher/runtime are not a trust anchor against an attacker who can rewrite
both the files and manifest. No signing, notarization, remote publication or
automatic update facility is implemented.

## Notices and local-only licensing boundary

The bundle includes the Zsh license and individual C/header copyright/license
notices, Cargo dependency licenses/notices and Rust toolchain library notices.
Upstream shell functions, including separately GPL-licensed functions, are not
shipped.

This repository currently declares **no first-party distribution license**.
`share/licenses/NOTICE.txt` records that fact; the packaging tool does not choose
a license or grant redistribution rights. Publication requires an explicit owner
licensing decision and the remaining release/legal/platform gates. That does not
block the requested local build/relocation validation.

## M8b explicit versioned management (local validation)

`scripts/install_bundle.py` manages only an explicitly supplied, existing home.
There is no default home, system install, account-shell change or startup-file
edit. **Use disposable homes for development validation; do not run the examples
against your actual home merely to try them.** For a disposable home whose path
has been stored in `test_home`:

```sh
target/test-venv/bin/python scripts/install_bundle.py --home "$test_home" install /path/to/A.tar.gz
target/test-venv/bin/python scripts/install_bundle.py --home "$test_home" install /path/to/B.tar.gz
target/test-venv/bin/python scripts/install_bundle.py --home "$test_home" status
target/test-venv/bin/python scripts/install_bundle.py --home "$test_home" rollback
target/test-venv/bin/python scripts/install_bundle.py --home "$test_home" activate FULL_BUNDLE_ID
target/test-venv/bin/python scripts/install_bundle.py --home "$test_home" remove UNSELECTED_FULL_BUNDLE_ID
target/test-venv/bin/python scripts/install_bundle.py --home "$test_home" uninstall
```

The owned prefix is `<home>/.local/share/rzsh`, with immutable registered bundles
in `versions/<full-bundle-id>`, `leases/`, transaction-private `staging/` and
ownership/selection/selector/lock files. The public entry is the owned regular
wrapper `<home>/.local/bin/rzsh`. The prefix/launcher must share a filesystem.
Existing unrelated launchers/prefixes and symlinked managed parent directories
are refused. Control directory/file modes and fingerprints are checked; extra or
modified payloads are never silently replaced or removed.

Install copies an archive into a journalled staging area, checks the M8a manifest
and all payload hashes, and runs staged `doctor` in a **private validation HOME,
config and state**, not the user's settings. Only then does it register the
version and atomically replace `selection.json`. The selection records current,
previous and all retained version fingerprints. Rollback validates the previous
version and swaps current/previous without rewriting either bundle. Reinstalling
the selected identity leaves its previous selection intact. Up to 32 versions
are retained; there is no automatic pruning. `remove` requires an unselected,
unchanged and unused version.

Config, saved abbreviations, history and personal startup files are outside the
owned prefix. Manager operations do not read/repair/delete them. A malformed
personal config therefore does not block staged binary validation. Uninstall
removes owned bundles/launcher/controls, not those user files or the shared
`.local/bin` and `.local/share` parents.

### Interrupted operations and explicit recovery

Failed/killed operations leave private journals and do not silently clean up.
Inspect `status`, then explicitly run:

```sh
target/test-venv/bin/python scripts/install_bundle.py --home "$test_home" recover
```

Recovery validates the entire before/after state transition and staging contents
before deletion. Uncommitted installs are aborted, including a version moved into
place before selection committed. Committed installs keep their validated version;
committed removals/uninstalls resume removal of manifest-owned files. Partial
extraction files must match archive byte prefixes. Unknown, malformed, modified,
symlinked or otherwise unverifiable data is preserved with a refusal, not adopted.
A partial archive may require the unchanged original archive to verify its prefix.
An interruption before an ownership marker/journal is complete, or during final
control-directory teardown, can require manual inspection; arbitrary-instruction
or power-loss recovery is not established by the process-interruption tests.

While pending, the previous committed selection remains launchable; new mutations
require recovery first. A manager holds an exclusive control lock through staged
validation, so concurrent launches may report busy after two seconds and must be
retried explicitly. No automatic background retry or upgrade is performed.

### Running sessions and selection

Each launch through the public entry pins the selected bundle and holds a shared
version lease inherited through Bash/Python/Zsh on an FD >=10. Removal/uninstall
requires exclusive leases and refuses while a matching session/job is alive.
Existing shells keep their old root and worker after an upgrade; new public-entry
launches use the new selection. The selector clears only a recognized inherited
managed-worker path, never an arbitrary foreign override. Old shell PATH still
starts with its own bundle's `bin`: **use the explicit managed public entry** for
a nested launch that should follow the new selection. Descendants may
conservatively retain a lease until they exit.

These are cooperative process leases, not protection from a shell deliberately
closing its inherited FD, same-user tampering or deleting the tree manually.
Only install trusted local archives: manifest consistency is not authenticity,
and staged `doctor` executes archive binaries, not a security sandbox.

`install_bundle_test` uses disposable homes only. Its default A/B archives are
clearly labelled metadata fixtures with identical runtime binaries, not claims of
two independently built releases. It checks byte/mode preservation, refusal,
SIGKILL at extraction/validation/pre-/post-commit checkpoints, recovery and real
old/new-shell worker pinning/lease protection. Optional `--archive-a` and
`--archive-b` inputs run that corpus against actual distinct local archives.
The selected local gate passed; exact evidence follows. This implementation does
not publish anything or establish external acceptance.

### Recorded M8b lifecycle validation

2026-12-08: **five consecutive twelve-group runs passed (60 groups, no retries)**.
All twelve groups also passed against actual separately built archives A/B
(39.283 s), not just metadata fixtures. Full integration passed **203 cases,
one APFS-specific skip**, in 184.075 s. Formatting, strict locked Clippy and
**36 Rust tests** pass.

- Lifecycle/integration log: `target/m8b-validation-a4vjop6v.log`
- Archive A: the verified M8a bundle `37066bad54e6effb66253f24915225f0861b4ce38d99bf8a4a2f2001a56dde1b`
- New isolated-build/relocation report: `target/m8b-package-0e1d8cb639/report.json`
- Archive B: `target/m8b-package-0e1d8cb639/rzsh-66d48825c9dc7637-darwin-arm64.tar.gz`
- Bundle B ID: `66d48825c9dc7637a4e0864d06457031f9df8b8963031c63822fefcb160da471`
- Frozen source B: `9a25b3f672511574f8c0b4a83bf14d3b1f2c35ef1d922a5dff013f05b346ce03`
- Archive B SHA-256: `5f0cf69a1a6d87365e9dd9310b244d3b2114e0f1ccdc2b476de2bd7d3b677841`

Archive B's independent release build took 68.055 s and source-hidden relocation
3.528 s. It records 110 source files and 109 hashed payload files plus its
manifest. All six manager/runtime/harness source hashes match the test log, and
source/manifest/archive identities were rechecked. Later documentation edits do
not alter that frozen snapshot. **All installations were into disposable homes**;
no real-home startup files, account shell or publication targets were changed.
No performance equivalence or GUI/hosted/working-day acceptance is inferred.

## Test scope

`bundle_contracts_test` checks source/artifact identity sensitivity, strict locked
registry identity extraction and ambient-worker rejection.
`bundle_test` checks space/Unicode extraction and move, manifests/notices,
doctor/stock/noninteractive modes, a real interactive editing/completion/paste/
atomic-line-action smoke scenario, corruption/missing/mixed components,
nonoverwriting initialization and safe extraction.

The normal release integration run uses a clearly labelled assembly fixture from
existing build outputs for fast regression coverage. It is **not** fresh-build
evidence. Only the public packaging command builds from an isolated snapshot and
runs the `--archive` gate while that source/build tree is unavailable.
Passing these tests does not establish native GUI paint, working-day use,
performance equivalence to the development launcher, installation or rollback.

## Recorded local validation

2026-12-04: final isolated release/archive/source-hidden relocation passed, followed
by ten consecutive bundle/identity runs (120 groups, no retries) and full
integration: **191 passed, one APFS-specific skip**, in 147.969 s.
Formatting, strict locked Clippy and **36 Rust tests** also pass.
The fresh release build took 68.297 s; the relocation subset took 3.634 s.

- Evidence log: `target/m8a-final-yhmyyaks.log`
- Build/relocation report: `target/m8a-final-package-0d9c3bdf4a/report.json`
- Manifest: `target/m8a-final-package-0d9c3bdf4a/bundle/manifest.json`
- Local archive: `target/m8a-final-package-0d9c3bdf4a/rzsh-37066bad54e6effb-darwin-arm64.tar.gz`
- Bundle ID: `37066bad54e6effb66253f24915225f0861b4ce38d99bf8a4a2f2001a56dde1b`
- Frozen source ID: `22aa1cc620d87404e7c42a78bf3aacde9db491c28787209f7c3eda18e3556e23`
- Archive SHA-256: `56cc261d9e1a4a1a5d8c60b021a2b09747f4bd616799693f4e3ceb5538e7dedd`

This candidate has 107 frozen source files, 109 hashed payload files plus its
manifest, and 23 registry dependency notice sets. It requires **arm64 macOS 27.0+**
and separately installed Python 3.9+ on PATH.
The eight final implementation/harness hashes match the validation log, and
source/manifest/archive hashes were independently rechecked. Later documentation
edits do not alter the retained frozen source snapshot.
Nothing was installed or published; licensing and external acceptance gates above
remain open.
