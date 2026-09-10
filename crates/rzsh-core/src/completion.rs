//! Native providers. No Fish scripts or input command lines are evaluated.
use crate::{
    protocol::{Candidate, Request, Response},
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
fn capture(command: &mut Command) -> Vec<u8> {
    let Ok(mut child) = command
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
    else {
        return vec![];
    };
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
        return vec![];
    }
    if child.wait().is_ok_and(|s| s.success()) {
        bytes
    } else {
        vec![]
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
struct Context {
    start: usize,
    end: usize,
    prefix: Vec<u8>,
    command: bool,
    words: Vec<Vec<u8>>,
    unsafe_context: bool,
}
fn context(r: &Request) -> Context {
    let cursor = r.cursor.min(r.line.len());
    let ts = syntax::tokens(&r.line[..cursor]);
    let last = ts.last();
    let active = last.filter(|t| t.end == cursor && t.kind < 3);
    let start = active.map_or(cursor, |t| t.start);
    let prefix = active.map_or(vec![], |t| t.value.clone());
    let command = active.map_or(last.is_none_or(|t| t.kind == 3), |t| t.command);
    let first = ts.iter().rposition(|t| t.command).unwrap_or(0);
    let words = ts[first..]
        .iter()
        .filter(|t| t.kind < 3 && t.start < start)
        .map(|t| t.value.clone())
        .collect();
    let unsafe_context = ts
        .iter()
        .any(|t| t.kind == 4 && t.start <= cursor && cursor <= t.end)
        || ts
            .iter()
            .any(|t| t.kind == 5 && t.start <= cursor && cursor <= t.end)
        || active.is_some_and(|t| t.dynamic && !t.value.starts_with(b"$"));
    let end = syntax::tokens(&r.line)
        .into_iter()
        .find(|t| t.start == start)
        .map_or(cursor, |t| t.end);
    Context {
        start,
        end,
        prefix,
        command,
        words,
        unsafe_context,
    }
}
pub fn complete(r: &Request) -> Vec<Candidate> {
    let c = context(r);
    if c.unsafe_context {
        return vec![];
    }
    let cwd = path(&r.cwd);
    let mut entries: Vec<(Vec<u8>, String, &str)> = vec![];
    let mut add = |values: &[(&str, &str)], kind| {
        for (name, desc) in values {
            entries.push((name.as_bytes().to_vec(), (*desc).into(), kind))
        }
    };
    if c.command {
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
    } else {
        let command = c
            .words
            .first()
            .map_or("", |s| std::str::from_utf8(s).unwrap_or(""));
        match command {
            "git" => {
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
                        ("--help", "Command help"),
                        ("--version", "Version"),
                        ("-C", "Repository directory"),
                        ("--work-tree", "Working tree"),
                        ("--git-dir", "Git directory"),
                    ],
                    "option",
                );
                let mut globals: Vec<OsString> = vec![];
                let mut pos = 1;
                while pos < c.words.len() {
                    let word = &c.words[pos];
                    if [b"-C".as_slice(), b"--git-dir", b"--work-tree", b"-c"]
                        .contains(&word.as_slice())
                        && pos + 1 < c.words.len()
                    {
                        globals.push(OsString::from_vec(word.clone()));
                        globals.push(OsString::from_vec(c.words[pos + 1].clone()));
                        pos += 2;
                    } else {
                        break;
                    }
                }
                let sub = c
                    .words
                    .get(pos)
                    .map_or("", |w| std::str::from_utf8(w).unwrap_or(""));
                if !sub.is_empty() {
                    entries.retain(|(_, _, kind)| *kind != "option");
                }
                let args = match sub {
                    "switch" | "checkout" | "merge" | "rebase" | "branch" | "log" | "diff" => vec![
                        "for-each-ref",
                        "--format=%(refname:short)",
                        "refs/heads",
                        "refs/remotes",
                        "refs/tags",
                    ],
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
                    let data = capture(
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
                if !sub.is_empty() {
                    for flag in ["--help", "--verbose", "--quiet"] {
                        entries.push((flag.as_bytes().to_vec(), "Git option".into(), "option"));
                    }
                }
                if sub == "commit" {
                    for (flag, desc) in [
                        ("-m", "Commit message"),
                        ("--amend", "Amend last commit"),
                        ("--all", "Stage modified tracked files"),
                    ] {
                        entries.push((flag.as_bytes().to_vec(), desc.into(), "option"));
                    }
                }
            }
            "cargo" => {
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
                        ("--release", "Release profile"),
                        ("--workspace", "All workspace members"),
                        ("--package", "Select package"),
                        ("--bin", "Select binary"),
                        ("--features", "Enable features"),
                        ("--all-features", "All features"),
                        ("--no-default-features", "Disable defaults"),
                        ("--help", "Help"),
                    ],
                    "option",
                );
                if c.words.len() > 1 {
                    entries.retain(|(n, _, _)| n.starts_with(b"-"));
                }
                let prev = c.words.last().map(Vec::as_slice).unwrap_or(b"");
                if [b"--package".as_slice(), b"-p", b"--bin", b"--features"].contains(&prev) {
                    let metadata = output(
                        &cwd,
                        "cargo",
                        &[
                            "metadata",
                            "--no-deps",
                            "--offline",
                            "--format-version",
                            "1",
                        ],
                    );
                    if let Ok(data) = serde_json::from_slice::<serde_json::Value>(&metadata) {
                        entries.clear();
                        for package in data["packages"].as_array().into_iter().flatten() {
                            let mut values = vec![];
                            if prev == b"--features" {
                                values.extend(
                                    package["features"]
                                        .as_object()
                                        .into_iter()
                                        .flat_map(|m| m.keys())
                                        .cloned(),
                                )
                            } else if prev == b"--bin" {
                                values.extend(
                                    package["targets"]
                                        .as_array()
                                        .into_iter()
                                        .flatten()
                                        .filter(|t| {
                                            t["kind"]
                                                .as_array()
                                                .is_some_and(|k| k.iter().any(|v| v == "bin"))
                                        })
                                        .filter_map(|t| t["name"].as_str().map(String::from)),
                                )
                            } else if let Some(name) = package["name"].as_str() {
                                values.push(name.into())
                            }
                            for v in values {
                                entries.push((v.into_bytes(), "Cargo metadata".into(), "value"));
                            }
                        }
                    }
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
                    for item in lines(&output(&cwd, "rustup", &args)) {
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
                    for item in lines(&output(&cwd, "brew", &["list", "--formula", "-1"])) {
                        entries.push((item, "installed formula".into(), "value"));
                    }
                }
            }
            "ssh" => {
                add(
                    &[
                        ("-p", "Port"),
                        ("-i", "Identity file"),
                        ("-l", "Login name"),
                        ("-J", "Jump host"),
                        ("-L", "Local forwarding"),
                        ("-R", "Remote forwarding"),
                        ("-v", "Verbose"),
                        ("-F", "Configuration file"),
                        ("-o", "SSH option"),
                    ],
                    "option",
                );
                let home = path(&r.home);
                if let Ok(text) = std::fs::read_to_string(home.join(".ssh/config")) {
                    for line in text.lines() {
                        let mut words = line.split_whitespace();
                        if words.next().is_some_and(|w| w.eq_ignore_ascii_case("host")) {
                            for host in words.filter(|s| !s.contains(['*', '?', '!'])) {
                                entries.push((
                                    host.as_bytes().to_vec(),
                                    "SSH host alias".into(),
                                    "host",
                                ));
                            }
                        }
                    }
                }
                if let Ok(text) = std::fs::read_to_string(home.join(".ssh/known_hosts")) {
                    for line in text.lines() {
                        if let Some(hosts) = line
                            .split_whitespace()
                            .next()
                            .filter(|s| !s.starts_with(['|', '#', '@']))
                        {
                            for host in hosts.split(',') {
                                entries.push((
                                    host.as_bytes().to_vec(),
                                    "known host".into(),
                                    "host",
                                ));
                            }
                        }
                    }
                }
            }
            _ => {}
        }
    }
    if c.prefix.starts_with(b"$") {
        entries.clear();
        for name in &r.variables {
            let mut n = vec![b'$'];
            n.extend(name);
            entries.push((n, "shell variable".into(), "variable"));
        }
    } else {
        let expanded = if c.prefix.starts_with(b"~/") {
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
                if c.words.first().is_some_and(|w| w == b"cd") && !dir {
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
        let insert = if kind == "variable" {
            name.clone()
        } else if name.starts_with(b"~/") {
            [b"~/".as_slice(), syntax::quote(&name[2..]).as_slice()].concat()
        } else {
            syntax::quote(&name)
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
pub fn handle(r: Request) -> Response {
    let mut response = Response {
        version: 1,
        id: r.id,
        candidates: vec![],
        text: String::new(),
        error: None,
    };
    if r.version != 1 {
        response.error = Some("protocol mismatch".into())
    } else if r.kind == "git" {
        response.text = git_prompt(&path(&r.cwd))
    } else if r.kind == "complete" {
        response.candidates = complete(&r)
    } else {
        response.error = Some("unknown request".into())
    }
    response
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
    fn context_after_pipe() {
        let r = Request {
            version: 1,
            id: 1,
            kind: "complete".into(),
            cwd: b"/".to_vec(),
            line: b"echo x | gi".to_vec(),
            cursor: 11,
            commands: vec![],
            variables: vec![],
            path: vec![],
            home: vec![],
        };
        let c = context(&r);
        assert!(c.command);
        assert_eq!(c.prefix, b"gi");
    }
}
