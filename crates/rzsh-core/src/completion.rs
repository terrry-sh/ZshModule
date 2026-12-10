//! Native providers. No Fish scripts or input command lines are evaluated.
use crate::{
    completion_context::{Context, Value, configured_options, context, options},
    protocol::{self, Candidate, Outcome, Request, Response, Stage},
    syntax,
    terminal::visible,
};
use std::{
    collections::BTreeSet,
    ffi::OsString,
    io::Read,
    os::unix::ffi::{OsStrExt, OsStringExt},
    path::{Path, PathBuf},
    process::{Command, Stdio},
};
fn path(bytes: &[u8]) -> PathBuf {
    PathBuf::from(OsString::from_vec(bytes.to_vec()))
}
fn capture(command: &mut Command) -> Result<Vec<u8>, Outcome> {
    let mut child = command
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .map_err(|error| {
            if error.kind() == std::io::ErrorKind::NotFound {
                Outcome::ToolUnavailable
            } else {
                Outcome::ProviderFailure
            }
        })?;
    let mut bytes = vec![];
    let result = child
        .stdout
        .take()
        .unwrap()
        .take(crate::protocol::MAX_FRAME as u64)
        .read_to_end(&mut bytes);
    if result.is_err() || bytes.len() >= crate::protocol::MAX_FRAME {
        let _ = child.kill();
        let _ = child.wait();
        return Err(Outcome::InvalidData);
    }
    if child.wait().is_ok_and(|s| s.success()) {
        Ok(bytes)
    } else {
        Err(Outcome::ProviderFailure)
    }
}

// Preserve the first failure when a provider uses multiple bounded commands.
#[derive(Default)]
struct Discovery {
    outcome: Outcome,
    attempted: bool,
}
impl Discovery {
    fn capture(&mut self, command: &mut Command) -> Vec<u8> {
        self.attempted = true;
        match capture(command) {
            Ok(bytes) => bytes,
            Err(outcome) => {
                if self.outcome == Outcome::Success {
                    self.outcome = outcome;
                }
                vec![]
            }
        }
    }
    fn output(&mut self, cwd: &Path, program: &str, args: &[&str]) -> Vec<u8> {
        self.capture(Command::new(program).args(args).current_dir(cwd))
    }
}
fn output(cwd: &Path, program: &str, args: &[&str]) -> Vec<u8> {
    capture(
        Command::new(program)
            .args(args)
            .current_dir(cwd)
            .env("GIT_OPTIONAL_LOCKS", "0")
            .env("GIT_TERMINAL_PROMPT", "0"),
    )
    .unwrap_or_default()
}
fn lines(bytes: &[u8]) -> Vec<Vec<u8>> {
    bytes
        .split(|&b| b == b'\n')
        .filter(|s| !s.is_empty())
        .map(Vec::from)
        .collect()
}
pub fn git_prompt(cwd: &Path) -> String {
    let bytes = output(
        cwd,
        "git",
        &[
            "status",
            "--porcelain=v2",
            "--branch",
            "--untracked-files=no",
        ],
    );
    let text = String::from_utf8_lossy(&bytes);
    let mut branch = "";
    let mut dirty = false;
    let mut extra = String::new();
    for line in text.lines() {
        if let Some(b) = line.strip_prefix("# branch.head ") {
            branch = b
        } else if let Some(ab) = line.strip_prefix("# branch.ab ") {
            if ab != "+0 -0" {
                extra = format!(" {ab}")
            }
        } else if !line.starts_with('#') {
            dirty = true
        }
    }
    if branch.is_empty() {
        String::new()
    } else {
        format!(
            "{}{}{}",
            visible(branch.as_bytes()),
            if dirty { " *" } else { "" },
            extra
        )
    }
}
fn git_globals(c: &Context) -> Vec<OsString> {
    c.values
        .iter()
        .filter(|(name, _)| matches!(name.as_slice(), b"-C" | b"--git-dir" | b"--work-tree"))
        .flat_map(|(name, value)| {
            [
                OsString::from_vec(name.clone()),
                OsString::from_vec(value.clone()),
            ]
        })
        .collect()
}

fn feature_identity<'a>(value: &'a [u8], sole_package: Option<&[u8]>) -> &'a [u8] {
    sole_package
        .and_then(|package| value.strip_prefix(package))
        .and_then(|rest| rest.strip_prefix(b"/"))
        .unwrap_or(value)
}

fn cargo_values(
    c: &Context,
    cwd: &Path,
    discovery: &mut Discovery,
) -> Vec<(Vec<u8>, String, &'static str)> {
    let mut command = Command::new("cargo");
    command
        .args([
            "metadata",
            "--no-deps",
            "--offline",
            "--format-version",
            "1",
        ])
        .current_dir(cwd);
    if let Some((_, manifest)) = c
        .values
        .iter()
        .rev()
        .find(|(name, _)| name == b"--manifest-path")
    {
        command
            .arg("--manifest-path")
            .arg(OsString::from_vec(manifest.clone()));
    }
    let bytes = discovery.capture(&mut command);
    if discovery.outcome != Outcome::Success {
        return vec![];
    }
    let Ok(data) = serde_json::from_slice::<serde_json::Value>(&bytes) else {
        discovery.outcome = Outcome::InvalidData;
        return vec![];
    };
    let Some(packages) = data["packages"].as_array() else {
        discovery.outcome = Outcome::InvalidData;
        return vec![];
    };
    if packages.iter().any(|p| {
        p["name"].as_str().is_none()
            || (c.value == Some(Value::Binary) && p["targets"].as_array().is_none())
            || (c.value == Some(Value::Features) && p["features"].as_object().is_none())
    }) {
        discovery.outcome = Outcome::InvalidData;
        return vec![];
    }
    let selected: Vec<_> = c
        .values
        .iter()
        .filter(|(name, _)| matches!(name.as_slice(), b"-p" | b"--package"))
        .map(|(_, name)| name.as_slice())
        .collect();
    let members = data["workspace_members"].as_array();
    let eligible: Vec<_> = packages
        .iter()
        .filter(|package| {
            members.is_none_or(|ids| ids.contains(&package["id"]))
                && (c.value == Some(Value::Package)
                    || selected.is_empty()
                    || selected.contains(&package["name"].as_str().unwrap().as_bytes()))
        })
        .collect();
    let sole_package = if eligible.len() == 1 {
        eligible[0]["name"].as_str().map(str::as_bytes)
    } else {
        None
    };
    let mut entries = vec![];
    for package in eligible {
        let Some(name) = package["name"].as_str() else {
            continue;
        };
        match c.value {
            Some(Value::Package) => entries.push((
                name.as_bytes().to_vec(),
                "workspace package".into(),
                "value",
            )),
            Some(Value::Binary) => {
                for target in package["targets"].as_array().into_iter().flatten() {
                    if target["kind"]
                        .as_array()
                        .is_some_and(|k| k.iter().any(|v| v == "bin"))
                        && let Some(binary) = target["name"].as_str()
                    {
                        entries.push((
                            binary.as_bytes().to_vec(),
                            format!("binary · {name}"),
                            "value",
                        ));
                    }
                }
            }
            Some(Value::Features) => {
                for feature in package["features"]
                    .as_object()
                    .into_iter()
                    .flat_map(|m| m.keys())
                {
                    entries.push((
                        feature.as_bytes().to_vec(),
                        format!("feature · {name}"),
                        "value",
                    ));
                    if c.prefix.contains(&b'/') {
                        entries.push((
                            format!("{name}/{feature}").into_bytes(),
                            format!("workspace feature · {name}"),
                            "value",
                        ));
                    }
                }
            }
            _ => {}
        }
    }
    if c.value == Some(Value::Features) {
        let used: BTreeSet<_> = c
            .used_features
            .iter()
            .map(|feature| feature_identity(feature, sole_package))
            .collect();
        entries.retain(|(name, _, _)| !used.contains(feature_identity(name, sole_package)));
    }
    entries
}
type Entry = (Vec<u8>, String, &'static str);

fn docker_container_name(name: &[u8]) -> bool {
    name.len() <= 255
        && name.first().is_some_and(u8::is_ascii_alphanumeric)
        && name
            .iter()
            .all(|b| b.is_ascii_alphanumeric() || b"_.-".contains(b))
}

fn docker_inspect_containers(
    r: &Request,
    c: &Context,
    cwd: &Path,
    discovery: &mut Discovery,
) -> Vec<Entry> {
    let [_, group, subcommand, prior @ ..] = c.words.as_slice() else {
        return vec![];
    };
    if group != b"container"
        || subcommand != b"inspect"
        || (!c.prefix.is_empty() && !docker_container_name(&c.prefix))
    {
        return vec![];
    }
    // Persistent Docker flags may appear after the edited operand, too.
    // Do not query a different context from the one the draft will use.
    let suffix = &r.line[c.end..];
    let tokens = syntax::tokens(suffix);
    let mut following = Vec::new();
    let mut end = 0;
    for token in &tokens {
        if suffix[end..token.start].contains(&b'\n')
            || token.kind >= 4
            || (token.kind == 3 && b";|&".contains(&token.value[0]))
        {
            break;
        }
        if token.kind == 3 || token.dynamic || token.open_quote.is_some() {
            return vec![];
        }
        following.push(token.value.as_slice());
        end = token.end;
    }
    let mut args = prior
        .iter()
        .map(|word| Some(word.as_slice()))
        .chain(std::iter::once(None))
        .chain(following.into_iter().map(Some));
    let mut options = true;
    let mut used = BTreeSet::new();
    while let Some(arg) = args.next() {
        let Some(arg) = arg else { continue };
        match arg {
            b"--" if options => options = false,
            b"--size" | b"-s" if options => {}
            b"--format" | b"-f" if options => {
                if args.next().flatten().is_none() {
                    return vec![];
                }
            }
            _ if options && (arg.starts_with(b"--format=") || arg.starts_with(b"-f=")) => {}
            _ if docker_container_name(arg) => {
                used.insert(arg);
            }
            _ => return vec![],
        }
    }
    let output = discovery.output(
        cwd,
        "docker",
        &["container", "ls", "--all", "--format", "{{json .Names}}"],
    );
    let mut matches = BTreeSet::new();
    for line in output
        .split(|&b| b == b'\n')
        .filter(|line| !line.is_empty())
    {
        let Ok(names) = serde_json::from_slice::<String>(line) else {
            discovery.outcome = Outcome::InvalidData;
            return vec![];
        };
        for name in names.split(',').map(str::trim).map(str::as_bytes) {
            if docker_container_name(name)
                && !used.contains(name)
                && name
                    .get(..c.prefix.len())
                    .is_some_and(|prefix| prefix.eq_ignore_ascii_case(&c.prefix))
            {
                matches.insert(name.to_vec());
                if matches.len() > 500 {
                    matches.pop_last();
                }
            }
        }
    }
    matches
        .into_iter()
        .map(|name| (name, "Docker container".into(), "value"))
        .collect()
}

fn literal_entries(r: &Request, c: &Context) -> Vec<Entry> {
    let Some((command, after)) = c.words.split_first() else {
        return vec![];
    };
    if c.command || c.prefix.starts_with(b"$") {
        return vec![];
    }
    let configured = configured_options(r, command, &c.positionals);
    if c.value == Some(Value::Configured) {
        return configured
            .filter(|(_, name)| Some(*name) == c.configured_option.as_deref())
            .filter_map(|(rule, _)| {
                Some((
                    rule.value.as_ref()?.as_bytes().to_vec(),
                    rule.description.clone(),
                    "literal",
                ))
            })
            .collect();
    }
    if c.value.is_some() {
        return vec![];
    }
    let mut entries = vec![];
    if !c.options_ended {
        entries.extend(
            configured
                .filter(|(rule, _)| c.tail.is_empty() || rule.value.is_some())
                .map(|(rule, name)| {
                    let description = if rule.value.is_some() {
                        "Configured option".into()
                    } else {
                        rule.description.clone()
                    };
                    (name.to_vec(), description, "option")
                }),
        );
    }
    if !c.head.is_empty() || !c.tail.is_empty() {
        return entries;
    }
    entries.extend(
        r.completion_rules
            .iter()
            .filter(|rule| rule.option.is_none() && rule.matches(command, after))
            .filter_map(|rule| {
                Some((
                    rule.value.as_ref()?.as_bytes().to_vec(),
                    rule.description.clone(),
                    "literal",
                ))
            }),
    );
    if command == b"docker"
        && !r
            .disabled_completion_providers
            .contains(&crate::providers::Provider::Docker)
    {
        entries.extend(
            crate::completion_rules::DOCKER
                .iter()
                .filter(|(scope, _, _)| {
                    scope
                        .iter()
                        .map(|s| s.as_bytes())
                        .eq(after.iter().map(Vec::as_slice))
                })
                .map(|(_, value, desc)| (value.as_bytes().to_vec(), (*desc).to_string(), "value")),
        );
    }
    entries
}

fn expand_home(c: &Context) -> bool {
    // -F~/file is an attached literal argument, not shell word-initial tilde.
    !(c.head == b"-F" && c.words.first().is_some_and(|command| command == b"ssh"))
}

fn local_candidates(r: &Request, c: &Context) -> Vec<Candidate> {
    if c.unsafe_context {
        return vec![];
    }
    let cwd = path(&r.cwd);
    let mut entries = literal_entries(r, c);
    if c.command && !c.prefix.starts_with(b"$") {
        for name in &r.commands {
            entries.push((name.clone(), "shell command".into(), "command"));
        }
        for dir in r.path.split(|&b| b == b':') {
            let dir = if dir.is_empty() {
                cwd.clone()
            } else {
                path(dir)
            };
            if let Ok(items) = std::fs::read_dir(dir) {
                for item in items.flatten() {
                    use std::os::unix::fs::PermissionsExt;
                    if item
                        .metadata()
                        .is_ok_and(|m| m.is_file() && m.permissions().mode() & 0o111 != 0)
                    {
                        entries.push((
                            item.file_name().as_bytes().to_vec(),
                            "executable".into(),
                            "command",
                        ));
                    }
                }
            }
        }
    }
    if c.prefix.starts_with(b"$") {
        for name in &r.variables {
            let mut n = vec![b'$'];
            n.extend(name);
            entries.push((n, "shell variable".into(), "variable"));
        }
    } else if c.value.is_none() || matches!(c.value, Some(Value::File | Value::Directory)) {
        let expanded = if c.prefix.starts_with(b"~/") && expand_home(c) {
            let mut p = r.home.clone();
            p.extend_from_slice(&c.prefix[1..]);
            p
        } else {
            c.prefix.clone()
        };
        let split = expanded
            .iter()
            .rposition(|&b| b == b'/')
            .map_or(0, |i| i + 1);
        let directory = if split == 0 {
            cwd.clone()
        } else {
            cwd.join(path(&expanded[..split]))
        };
        let typed_split = c
            .prefix
            .iter()
            .rposition(|&b| b == b'/')
            .map_or(0, |i| i + 1);
        if let Ok(items) = std::fs::read_dir(directory) {
            for item in items.flatten() {
                let name = item.file_name();
                let n = name.as_bytes();
                if n.starts_with(b".") && !expanded[split..].starts_with(b".") {
                    continue;
                }
                let dir = item.file_type().is_ok_and(|t| t.is_dir()) || item.path().is_dir();
                if (c.value == Some(Value::Directory)
                    || c.words.first().is_some_and(|w| w == b"cd"))
                    && !dir
                {
                    continue;
                }
                let mut insertion = c.prefix[..typed_split].to_vec();
                insertion.extend_from_slice(n);
                if dir {
                    insertion.push(b'/')
                }
                entries.push((
                    insertion,
                    if dir { "directory" } else { "file" }.into(),
                    if dir { "directory" } else { "file" },
                ));
            }
        }
    }
    candidates(r, c, entries)
}

fn provider_candidates(r: &Request, c: &Context, discovery: &mut Discovery) -> Vec<Candidate> {
    if c.unsafe_context || c.prefix.starts_with(b"$") {
        return vec![];
    }
    if c.words
        .first()
        .and_then(|command| crate::providers::Provider::for_command(command))
        .is_some_and(|provider| r.disabled_completion_providers.contains(&provider))
    {
        return vec![];
    }
    let cwd = path(&r.cwd);
    let mut entries: Vec<Entry> = vec![];
    if !c.command && c.value.is_none() && !c.options_ended {
        let command = c.words.first().map(Vec::as_slice).unwrap_or(b"");
        let sub = c.positionals.first().map(Vec::as_slice).unwrap_or(b"");
        for spec in options(command, sub) {
            if !c.tail.is_empty() && spec.value.is_none() {
                continue;
            }
            for name in spec.names {
                entries.push((name.as_bytes().to_vec(), spec.description.into(), "option"));
            }
        }
        // An option-name prefix requires no refs, metadata or alias discovery.
        // Local files remain handled separately, under the existing rules.
        if c.prefix.starts_with(b"-") && matches!(command, b"git" | b"cargo" | b"ssh") {
            return candidates(r, c, entries);
        }
    }
    let mut add = |values: &[(&str, &str)], kind| {
        for (name, desc) in values {
            entries.push((name.as_bytes().to_vec(), (*desc).into(), kind))
        }
    };
    if let Some(value) = c.value {
        match value {
            Value::Package | Value::Binary | Value::Features => {
                entries.extend(cargo_values(c, &cwd, discovery))
            }
            Value::Ref => {
                for item in lines(
                    &discovery.capture(
                        Command::new("git")
                            .args(git_globals(c))
                            .args([
                                "for-each-ref",
                                "--format=%(refname:short)",
                                "refs/heads",
                                "refs/remotes",
                                "refs/tags",
                            ])
                            .current_dir(&cwd)
                            .env("GIT_OPTIONAL_LOCKS", "0"),
                    ),
                ) {
                    entries.push((item, "Git reference".into(), "value"));
                }
            }
            Value::Host => entries.extend(crate::ssh_config::hosts(
                &path(&r.home),
                &cwd,
                &c.ssh_config,
            )),
            _ => {}
        }
    } else if !c.command {
        let command = c
            .words
            .first()
            .map_or("", |s| std::str::from_utf8(s).unwrap_or(""));
        match command {
            "git" => {
                if c.positionals.is_empty() {
                    add(
                        &[
                            ("add", "Stage changes"),
                            ("branch", "List or create branches"),
                            ("checkout", "Switch branches or restore files"),
                            ("switch", "Switch branches"),
                            ("commit", "Record staged changes"),
                            ("diff", "Compare changes"),
                            ("fetch", "Download remote references"),
                            ("log", "Show commits"),
                            ("merge", "Merge histories"),
                            ("pull", "Fetch and integrate"),
                            ("push", "Update remote references"),
                            ("rebase", "Reapply commits"),
                            ("restore", "Restore working-tree files"),
                            ("status", "Show working-tree state"),
                            ("tag", "List or create tags"),
                            ("remote", "Manage remotes"),
                        ],
                        "option",
                    );
                }
                let globals = git_globals(c);
                let sub = c
                    .positionals
                    .first()
                    .map_or("", |w| std::str::from_utf8(w).unwrap_or(""));
                let args = match sub {
                    _ if c.options_ended => vec![
                        "ls-files",
                        "-z",
                        "--cached",
                        "--others",
                        "--exclude-standard",
                    ],
                    "switch" | "checkout" | "merge" | "rebase" | "branch" | "log" | "diff" => vec![
                        "for-each-ref",
                        "--format=%(refname:short)",
                        "refs/heads",
                        "refs/remotes",
                        "refs/tags",
                    ],
                    "push" | "pull" | "fetch" if c.positionals.len() > 1 => {
                        vec!["for-each-ref", "--format=%(refname:short)", "refs/heads"]
                    }
                    "push" | "pull" | "fetch" | "remote" => vec!["remote"],
                    "add" | "restore" => vec![
                        "ls-files",
                        "-z",
                        "--cached",
                        "--others",
                        "--exclude-standard",
                    ],
                    _ => vec![],
                };
                if !args.is_empty() {
                    let data = discovery.capture(
                        Command::new("git")
                            .args(&globals)
                            .args(&args)
                            .current_dir(&cwd)
                            .env("GIT_OPTIONAL_LOCKS", "0")
                            .env("GIT_TERMINAL_PROMPT", "0"),
                    );
                    for item in data
                        .split(|&b| b == if args.contains(&"-z") { 0 } else { b'\n' })
                        .filter(|s| !s.is_empty())
                    {
                        entries.push((item.to_vec(), format!("git {sub}"), "value"))
                    }
                }
            }
            "cargo" => {
                if c.positionals.is_empty() {
                    add(
                        &[
                            ("build", "Compile package"),
                            ("check", "Type-check package"),
                            ("test", "Run tests"),
                            ("run", "Run binary"),
                            ("clippy", "Run lints"),
                            ("fmt", "Format source"),
                            ("doc", "Build documentation"),
                            ("new", "Create package"),
                            ("add", "Add dependency"),
                            ("remove", "Remove dependency"),
                            ("update", "Update dependencies"),
                            ("clean", "Remove artifacts"),
                        ],
                        "option",
                    );
                }
            }
            "rustup" => {
                add(
                    &[
                        ("update", "Update toolchains"),
                        ("default", "Set default toolchain"),
                        ("toolchain", "Manage toolchains"),
                        ("target", "Manage targets"),
                        ("component", "Manage components"),
                        ("show", "Active toolchain"),
                        ("override", "Directory overrides"),
                        ("run", "Run with a toolchain"),
                        ("which", "Locate a tool"),
                        ("--help", "Help"),
                    ],
                    "option",
                );
                let sub = c.words.get(1).map(Vec::as_slice).unwrap_or(b"");
                if !sub.is_empty() {
                    entries.clear();
                    for name in ["list", "add", "remove", "install", "uninstall"] {
                        entries.push((name.as_bytes().to_vec(), "rustup action".into(), "option"));
                    }
                    let args = if sub == b"target" {
                        vec!["target", "list"]
                    } else if sub == b"component" {
                        vec!["component", "list"]
                    } else {
                        vec!["toolchain", "list"]
                    };
                    for item in lines(&discovery.output(&cwd, "rustup", &args)) {
                        let name = item.split(|&b| b == b' ').next().unwrap_or(&item);
                        entries.push((name.to_vec(), "rustup item".into(), "value"));
                    }
                }
            }
            "brew" => {
                add(
                    &[
                        ("install", "Install package"),
                        ("uninstall", "Remove package"),
                        ("upgrade", "Upgrade packages"),
                        ("update", "Update metadata"),
                        ("list", "Installed packages"),
                        ("info", "Package information"),
                        ("search", "Find packages"),
                        ("services", "Manage services"),
                        ("doctor", "Diagnose installation"),
                        ("--cask", "Cask packages"),
                        ("--formula", "Formula packages"),
                        ("--help", "Help"),
                    ],
                    "option",
                );
                if c.words.len() > 1 {
                    entries.retain(|(n, _, _)| n.starts_with(b"-"));
                    for (flag, description) in [
                        ("--formula", "installed formula"),
                        ("--cask", "installed cask"),
                    ] {
                        if (flag == "--formula" && c.words.iter().any(|w| w == b"--cask"))
                            || (flag == "--cask" && c.words.iter().any(|w| w == b"--formula"))
                        {
                            continue;
                        }
                        for item in lines(&discovery.output(&cwd, "brew", &["list", flag, "-1"])) {
                            entries.push((item, description.into(), "value"));
                        }
                    }
                }
            }
            "ssh" => {
                if c.positionals.is_empty() {
                    entries.extend(crate::ssh_config::hosts(
                        &path(&r.home),
                        &cwd,
                        &c.ssh_config,
                    ));
                } else {
                    entries.clear();
                }
            }
            "docker" => entries.extend(docker_inspect_containers(r, c, &cwd, discovery)),
            _ => {}
        }
    }
    if c.options_ended {
        entries.retain(|(_, _, kind)| *kind != "option");
        if c.words.first().is_some_and(|w| w == b"cargo") {
            entries.clear();
        }
    }
    candidates(r, c, entries)
}

fn candidates(r: &Request, c: &Context, entries: Vec<Entry>) -> Vec<Candidate> {
    let needle = String::from_utf8_lossy(&c.prefix).to_lowercase();
    let mut seen = BTreeSet::new();
    let mut result = Vec::new();
    for (name, description, kind) in entries {
        if !String::from_utf8_lossy(&name)
            .to_lowercase()
            .starts_with(&needle)
            || !seen.insert(name.clone())
        {
            continue;
        }
        let label = visible(&name);
        let value =
            if kind != "literal" && !c.head.is_empty() && name.starts_with(b"~/") && expand_home(c)
            {
                [&r.home[..], &name[1..]].concat()
            } else {
                name.clone()
            };
        let word = [&c.head[..], &value[..], &c.tail[..]].concat();
        let insert = if kind == "variable" {
            [&c.head[..], &name[..], &c.tail[..]].concat()
        } else if kind == "literal" {
            syntax::quote_literal(&word)
        } else if word.starts_with(b"~/") {
            [b"~/".as_slice(), syntax::quote(&word[2..]).as_slice()].concat()
        } else {
            syntax::quote(&word)
        };
        result.push(Candidate {
            start: c.start,
            end: c.end,
            insert,
            label,
            description,
            kind: kind.into(),
        });
    }
    result.sort_by(|a, b| a.label.cmp(&b.label));
    result.truncate(500);
    result
}
fn command_presence(r: &Request) -> Outcome {
    let Some(range) = syntax::literal_command(&r.line) else {
        return Outcome::InvalidData;
    };
    let word = &r.line[range];
    let name = Path::new(std::ffi::OsStr::from_bytes(word));
    let cwd = path(&r.cwd);
    // Search roots here are NUL-separated Zsh array elements. A colon can be
    // part of a directory name when the user sets the `path` array directly.
    let search = r
        .path
        .split(|&byte| byte == 0)
        .filter(|dir| !dir.is_empty())
        .map(|dir| cwd.join(path(dir)).join(name));
    let explicit = name.is_absolute() || name.starts_with(".") || name.starts_with("..");
    let lookup = |file: PathBuf| match file.metadata() {
        // Existing but nonexecutable files are not clearly missing.
        Ok(_) => Some(Outcome::Success),
        Err(error)
            if matches!(
                error.kind(),
                std::io::ErrorKind::NotFound | std::io::ErrorKind::NotADirectory
            ) =>
        {
            None
        }
        Err(_) => Some(Outcome::ProviderFailure),
    };
    if explicit {
        lookup(cwd.join(name)).unwrap_or(Outcome::NoMatches)
    } else {
        // For relative names containing a slash, allow either the working
        // directory or PATH (the latter is possible under Zsh's PATH_DIRS).
        word.contains(&b'/')
            .then(|| cwd.join(name))
            .into_iter()
            .chain(search)
            .find_map(lookup)
            .unwrap_or(Outcome::NoMatches)
    }
}

fn invalid_redirection(cwd: &Path, target: &syntax::LiteralRedirection<'_>) -> bool {
    use std::io::ErrorKind::{NotADirectory, NotFound};

    if target.path.is_empty() {
        return true;
    }
    let file = cwd.join(path(target.path));
    // These can resolve to different descriptors in the shell and worker.
    if file.starts_with("/dev/fd") || file.starts_with("/proc") {
        return false;
    }
    match file.metadata() {
        Ok(metadata) => target.output && metadata.is_dir(),
        Err(error) if error.kind() == NotADirectory => true,
        Err(error) if error.kind() == NotFound => {
            if !target.output || target.path.ends_with(b"/") {
                return true;
            }
            // A missing output is normally creatable. A dangling symlink can
            // point to a different parent, so leave that case neutral.
            if file.symlink_metadata().is_ok() {
                return false;
            }
            file.parent().is_some_and(|parent| match parent.metadata() {
                Ok(metadata) => !metadata.is_dir(),
                Err(error) => matches!(error.kind(), NotFound | NotADirectory),
            })
        }
        Err(_) => false,
    }
}

fn highlight_ranges(r: &Request) -> Vec<std::ops::Range<usize>> {
    let mut ranges = Vec::new();
    if r.kind != "redirection-check"
        && let Some(range) = syntax::literal_command(&r.line)
        && command_presence(r) == Outcome::NoMatches
    {
        ranges.push(range);
    }
    if r.kind != "command-check" {
        let cwd = path(&r.cwd);
        ranges.extend(
            syntax::literal_redirections(&r.line, |_| false)
                .into_iter()
                .filter(|target| invalid_redirection(&cwd, target))
                .map(|target| target.range),
        );
    }
    ranges
}

// Flush exactly one preliminary frame before command-specific discovery. All
// filesystem and subprocess work remains inside the killable worker group.
pub fn handle(r: Request, output: &mut impl std::io::Write) -> std::io::Result<()> {
    let mut response = Response {
        stage: Stage::Final,
        outcome: Outcome::Success,
        version: protocol::VERSION,
        id: r.id,
        candidates: vec![],
        text: String::new(),
        error: None,
    };
    if r.version != protocol::VERSION {
        response.outcome = Outcome::ProtocolMismatch;
    } else if crate::providers::Provider::validate_disabled(&r.disabled_completion_providers)
        .is_err()
    {
        response.outcome = Outcome::InvalidData;
    } else if r.kind == "git" {
        response.text = git_prompt(&path(&r.cwd));
    } else if matches!(
        r.kind.as_str(),
        "command-check" | "redirection-check" | "highlight-check"
    ) {
        response.text = serde_json::to_string(&highlight_ranges(&r))?;
    } else if r.kind == "complete" {
        let c = context(&r);
        response.candidates = local_candidates(&r, &c);
        response.stage = Stage::Preliminary;
        protocol::write(output, &response)?;
        let mut discovery = Discovery::default();
        let mut providers = provider_candidates(&r, &c, &mut discovery);
        response.outcome = discovery.outcome;
        if response.outcome == Outcome::Success
            && providers.is_empty()
            && (discovery.attempted || response.candidates.is_empty())
        {
            response.outcome = Outcome::NoMatches;
        }
        // Provider labels win duplicate insertions, as before protocol 2.
        providers.append(&mut response.candidates);
        let mut seen = BTreeSet::new();
        providers.retain(|c| seen.insert(c.insert.clone()));
        providers.sort_by(|a, b| a.label.cmp(&b.label));
        providers.truncate(500);
        response.candidates = providers;
        response.stage = Stage::Final;
    } else {
        response.outcome = Outcome::InvalidData;
        response.error = Some("Unknown worker request".into());
    }
    protocol::write(output, &response)
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn quote_insertion_roundtrip_bytes() {
        assert_eq!(syntax::quote(b"a b'c"), b"'a b'\\''c'");
        assert_eq!(syntax::quote(&[255, b' ']), vec![b'\'', 255, b' ', b'\'']);
    }
    #[test]
    fn feature_identity_requires_literal_equality_or_one_known_package() {
        let same_feature = |candidate: &[u8], used: &[u8], sole_package: Option<&[u8]>| {
            feature_identity(candidate, sole_package) == feature_identity(used, sole_package)
        };
        assert!(same_feature(b"serde", b"serde", None));
        assert!(same_feature(b"alpha/serde", b"alpha/serde", None));
        assert!(!same_feature(b"serde", b"Serde", Some(b"alpha")));
        assert!(!same_feature(b"serde", b"alpha/serde", None));
        assert!(!same_feature(b"alpha/serde", b"serde", None));
        assert!(same_feature(b"serde", b"alpha/serde", Some(b"alpha")));
        assert!(same_feature(b"alpha/serde", b"serde", Some(b"alpha")));
        assert!(!same_feature(b"beta/serde", b"serde", Some(b"alpha")));
        assert!(!same_feature(b"serde", b"dep?/serde", Some(b"alpha")));
        assert!(!same_feature(b"serde", b"dep:serde", Some(b"alpha")));
    }
    #[test]
    fn context_after_pipe() {
        let r = Request {
            version: protocol::VERSION,
            id: 1,
            kind: "complete".into(),
            cwd: b"/".to_vec(),
            line: b"echo x | gi".to_vec(),
            cursor: 11,
            commands: vec![],
            variables: vec![],
            path: vec![],
            home: vec![],
            disabled_completion_providers: vec![],
            completion_rules: vec![],
        };
        let c = context(&r);
        assert!(c.command);
        assert_eq!(c.prefix, b"gi");
    }
}
