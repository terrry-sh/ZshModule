//! Lexical argument roles for completion. Never evaluate shell input.
use crate::{completion_rules::CompletionRule, protocol::Request, syntax};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Value {
    File,
    Directory,
    Package,
    Binary,
    Features,
    Ref,
    Host,
    Opaque,
    Configured,
}

/// One declaration supplies both name candidates and the following value role.
/// Empty scopes mean all subcommands (used for the existing Cargo/SSH subset);
/// a scope of "" means before a subcommand, not an arbitrary Git subcommand.
pub struct OptionSpec {
    pub command: &'static [u8],
    pub scopes: &'static [&'static str],
    pub names: &'static [&'static str],
    pub value: Option<Value>,
    pub description: &'static str,
}

macro_rules! spec {
    ($command:literal, $scopes:expr, $names:expr, $value:expr, $description:literal) => {
        OptionSpec {
            command: $command,
            scopes: $scopes,
            names: $names,
            value: $value,
            description: $description,
        }
    };
}

use Value::*;
const OPTIONS: &[OptionSpec] = &[
    spec!(
        b"git",
        &[""],
        &["-C"],
        Some(Directory),
        "Repository directory"
    ),
    spec!(
        b"git",
        &[""],
        &["--git-dir"],
        Some(Directory),
        "Git directory"
    ),
    spec!(
        b"git",
        &[""],
        &["--work-tree"],
        Some(Directory),
        "Working tree"
    ),
    spec!(
        b"git",
        &[""],
        &["-c"],
        Some(Opaque),
        "Configuration override"
    ),
    spec!(b"git", &[""], &["--version"], None, "Version"),
    spec!(b"git", &[""], &["--no-pager"], None, "Disable pager"),
    spec!(
        b"git",
        &[
            "", "restore", "rebase", "branch", "commit", "tag", "switch", "checkout", "merge",
            "log", "diff", "push", "pull", "fetch", "remote", "add", "status"
        ],
        &["--help"],
        None,
        "Command help"
    ),
    spec!(
        b"git",
        &["restore"],
        &["--source", "-s"],
        Some(Ref),
        "Restore source reference"
    ),
    spec!(
        b"git",
        &["restore"],
        &["--staged", "-S"],
        None,
        "Restore index"
    ),
    spec!(
        b"git",
        &["restore"],
        &["--worktree", "-W"],
        None,
        "Restore working tree"
    ),
    spec!(
        b"git",
        &["restore"],
        &["--ours"],
        None,
        "Use our unmerged version"
    ),
    spec!(
        b"git",
        &["restore"],
        &["--theirs"],
        None,
        "Use their unmerged version"
    ),
    spec!(
        b"git",
        &["restore"],
        &["--patch", "-p"],
        None,
        "Select changes interactively"
    ),
    spec!(
        b"git",
        &["restore", "rebase", "branch", "commit"],
        &["--quiet", "-q"],
        None,
        "Quiet output"
    ),
    spec!(
        b"git",
        &["rebase", "branch", "commit"],
        &["--verbose", "-v"],
        None,
        "Verbose output"
    ),
    spec!(
        b"git",
        &["rebase"],
        &["--onto"],
        Some(Ref),
        "New base reference"
    ),
    spec!(
        b"git",
        &["rebase"],
        &["--interactive", "-i"],
        None,
        "Interactive rebase"
    ),
    spec!(
        b"git",
        &["rebase"],
        &["--continue"],
        None,
        "Continue rebase"
    ),
    spec!(b"git", &["rebase"], &["--abort"], None, "Abort rebase"),
    spec!(
        b"git",
        &["rebase"],
        &["--skip"],
        None,
        "Skip current commit"
    ),
    spec!(
        b"git",
        &["rebase"],
        &["--quit"],
        None,
        "Stop without resetting"
    ),
    spec!(
        b"git",
        &["rebase"],
        &["--rebase-merges"],
        None,
        "Recreate merges"
    ),
    spec!(
        b"git",
        &["branch"],
        &["--set-upstream-to", "-u"],
        Some(Ref),
        "Set upstream reference"
    ),
    spec!(
        b"git",
        &["branch"],
        &["--unset-upstream"],
        None,
        "Remove upstream"
    ),
    spec!(
        b"git",
        &["branch"],
        &["--delete", "-d", "-D"],
        None,
        "Delete branch"
    ),
    spec!(
        b"git",
        &["branch"],
        &["--move", "-m", "-M"],
        None,
        "Rename branch"
    ),
    spec!(
        b"git",
        &["branch"],
        &["--copy", "-c", "-C"],
        None,
        "Copy branch"
    ),
    spec!(
        b"git",
        &["branch"],
        &["--list", "-l"],
        None,
        "List branches"
    ),
    spec!(
        b"git",
        &["commit", "tag"],
        &["--message", "-m"],
        Some(Opaque),
        "Commit or tag message"
    ),
    spec!(
        b"git",
        &["commit"],
        &["--author"],
        Some(Opaque),
        "Override author"
    ),
    spec!(b"git", &["commit"], &["--amend"], None, "Amend last commit"),
    spec!(
        b"git",
        &["commit"],
        &["--all"],
        None,
        "Stage modified tracked files"
    ),
    spec!(
        b"git",
        &["log", "branch", "tag"],
        &["--format"],
        Some(Opaque),
        "Output format"
    ),
    spec!(
        b"cargo",
        &[],
        &["--package", "-p"],
        Some(Package),
        "Select package"
    ),
    spec!(
        b"cargo",
        &[],
        &["--exclude"],
        Some(Package),
        "Exclude package"
    ),
    spec!(b"cargo", &[], &["--bin"], Some(Binary), "Select binary"),
    spec!(
        b"cargo",
        &[],
        &["--features", "-F"],
        Some(Features),
        "Enable features"
    ),
    spec!(
        b"cargo",
        &[],
        &["--manifest-path"],
        Some(File),
        "Manifest file"
    ),
    spec!(
        b"cargo",
        &[],
        &["--target-dir"],
        Some(Directory),
        "Build output directory"
    ),
    spec!(
        b"cargo",
        &[],
        &["--target"],
        Some(Opaque),
        "Compilation target"
    ),
    spec!(b"cargo", &[], &["--profile"], Some(Opaque), "Build profile"),
    spec!(
        b"cargo",
        &[],
        &["--jobs", "-j"],
        Some(Opaque),
        "Parallel jobs"
    ),
    spec!(b"cargo", &[], &["--color"], Some(Opaque), "Color mode"),
    spec!(
        b"cargo",
        &[],
        &["--config"],
        Some(Opaque),
        "Configuration override"
    ),
    spec!(b"cargo", &[], &["--release"], None, "Release profile"),
    spec!(
        b"cargo",
        &[],
        &["--workspace"],
        None,
        "All workspace members"
    ),
    spec!(b"cargo", &[], &["--all-features"], None, "All features"),
    spec!(
        b"cargo",
        &[],
        &["--no-default-features"],
        None,
        "Disable default features"
    ),
    spec!(b"cargo", &[], &["--help"], None, "Help"),
    spec!(b"ssh", &[], &["-i"], Some(File), "Identity file"),
    spec!(b"ssh", &[], &["-F"], Some(File), "Configuration file"),
    spec!(b"ssh", &[], &["-J"], Some(Host), "Jump host"),
    spec!(b"ssh", &[], &["-p"], Some(Opaque), "Port"),
    spec!(b"ssh", &[], &["-l"], Some(Opaque), "Login name"),
    spec!(b"ssh", &[], &["-L"], Some(Opaque), "Local forwarding"),
    spec!(b"ssh", &[], &["-R"], Some(Opaque), "Remote forwarding"),
    spec!(b"ssh", &[], &["-D"], Some(Opaque), "Dynamic forwarding"),
    spec!(b"ssh", &[], &["-o"], Some(Opaque), "SSH option"),
    spec!(b"ssh", &[], &["-v"], None, "Verbose"),
];

pub fn options(command: &[u8], subcommand: &[u8]) -> impl Iterator<Item = &'static OptionSpec> {
    OPTIONS.iter().filter(move |spec| {
        spec.command == command
            && (spec.scopes.is_empty()
                || spec
                    .scopes
                    .iter()
                    .any(|scope| scope.as_bytes() == subcommand))
    })
}

fn option_spec(command: &[u8], subcommand: &[u8], name: &[u8]) -> Option<&'static OptionSpec> {
    options(command, subcommand)
        .find(|spec| spec.names.iter().any(|alias| alias.as_bytes() == name))
}

pub fn option(command: &[u8], subcommand: &[u8], name: &[u8]) -> Option<Value> {
    option_spec(command, subcommand, name).and_then(|spec| spec.value)
}

pub(crate) fn configured_options<'a>(
    r: &'a Request,
    command: &'a [u8],
    positionals: &'a [Vec<u8>],
) -> impl Iterator<Item = (&'a CompletionRule, &'a [u8])> {
    let subcommand = positionals.first().map(Vec::as_slice).unwrap_or_default();
    r.completion_rules.iter().filter_map(move |rule| {
        let name = rule.option.as_deref()?.as_bytes();
        (rule.matches(command, positionals) && option_spec(command, subcommand, name).is_none())
            .then_some((rule, name))
    })
}

fn option_role(r: &Request, command: &[u8], positionals: &[Vec<u8>], name: &[u8]) -> Option<Value> {
    let subcommand = positionals.first().map(Vec::as_slice).unwrap_or_default();
    option(command, subcommand, name).or_else(|| {
        configured_options(r, command, positionals)
            .any(|(rule, spelling)| spelling == name && rule.value.is_some())
            .then_some(Value::Configured)
    })
}

pub struct Context {
    pub start: usize,
    pub end: usize,
    pub prefix: Vec<u8>,
    pub head: Vec<u8>,
    pub tail: Vec<u8>,
    pub command: bool,
    pub words: Vec<Vec<u8>>,
    pub positionals: Vec<Vec<u8>>,
    pub values: Vec<(Vec<u8>, Vec<u8>)>,
    pub value: Option<Value>,
    pub configured_option: Option<Vec<u8>>,
    pub options_ended: bool,
    pub unsafe_context: bool,
    pub used_features: Vec<Vec<u8>>,
    pub ssh_config: crate::ssh_config::ConfigFile,
}

fn assignment(word: &[u8]) -> bool {
    let Some(at) = word.iter().position(|&b| b == b'=') else {
        return false;
    };
    at > 0
        && (word[0].is_ascii_alphabetic() || word[0] == b'_')
        && word[..at]
            .iter()
            .all(|b| b.is_ascii_alphanumeric() || *b == b'_')
}

/// Return the effective command offset, or None for an unsupported wrapper form.
fn unwrap(words: &[Vec<u8>]) -> Option<usize> {
    let mut i = 0;
    while i < words.len() {
        if assignment(&words[i]) {
            i += 1;
            continue;
        }
        let wrapper = words[i].as_slice();
        if wrapper != b"env" && wrapper != b"sudo" {
            break;
        }
        i += 1;
        while i < words.len() {
            let word = words[i].as_slice();
            if word == b"--" {
                i += 1;
                break;
            }
            if wrapper == b"env" && assignment(word) {
                i += 1;
                continue;
            }
            if !word.starts_with(b"-") {
                break;
            }
            let (name, inline) = word.split_once_byte(b'=');
            let takes_value = match wrapper {
                b"env" => matches!(name, b"-u" | b"--unset"),
                _ => matches!(name, b"-u" | b"--user" | b"-g" | b"--group"),
            };
            if takes_value {
                i += if inline.is_some() { 1 } else { 2 };
                if i > words.len() {
                    return None;
                }
            } else if inline.is_none()
                && match wrapper {
                    b"env" => matches!(name, b"-i" | b"--ignore-environment"),
                    _ => matches!(
                        name,
                        b"-n" | b"--non-interactive" | b"-E" | b"-H" | b"--set-home"
                    ),
                }
            {
                i += 1;
            } else {
                return None;
            }
        }
    }
    Some(i)
}

trait SplitByte {
    fn split_once_byte(&self, needle: u8) -> (&[u8], Option<&[u8]>);
}
impl SplitByte for [u8] {
    fn split_once_byte(&self, needle: u8) -> (&[u8], Option<&[u8]>) {
        self.iter()
            .position(|&b| b == needle)
            .map_or((self, None), |i| (&self[..i], Some(&self[i + 1..])))
    }
}

fn ssh_file(
    r: &Request,
    token: &syntax::Token,
    value: &[u8],
    attached: bool,
) -> crate::ssh_config::ConfigFile {
    use crate::ssh_config::ConfigFile;
    if token.dynamic || value.is_empty() {
        return ConfigFile::Unsupported;
    }
    if value == b"none" {
        return ConfigFile::Disabled;
    }
    let raw = &r.line[token.start..token.end];
    if !attached && raw.starts_with(b"~/") {
        return ConfigFile::File([&r.home[..], &value[1..]].concat());
    }
    if !attached && raw.starts_with(b"~") {
        // Do not consult account databases to guess ~other-user expansion.
        return ConfigFile::Unsupported;
    }
    ConfigFile::File(value.to_vec())
}

/// Parse literal -F choices in source order, including options immediately after
/// the destination, but never options belonging to the remote command.
fn ssh_config(
    r: &Request,
    command: &syntax::Token,
    tokens: &[syntax::Token],
) -> crate::ssh_config::ConfigFile {
    use crate::ssh_config::ConfigFile;
    let mut config = ConfigFile::Default;
    let mut pending: Option<Vec<u8>> = None;
    let mut destination = false;
    let mut ended = false;
    let mut redirect = false;
    for token in tokens.iter().filter(|token| token.start > command.start) {
        if token.command || token.kind >= 4 {
            break;
        }
        if token.kind == 3 {
            if token.value.first().is_some_and(|byte| b"<>".contains(byte)) {
                redirect = true;
                continue;
            }
            break;
        }
        if redirect {
            redirect = false;
            continue;
        }
        if let Some(name) = pending.take() {
            if name == b"-F" {
                config = ssh_file(r, token, &token.value, false);
            }
        } else if !ended && token.value == b"--" {
            ended = true;
        } else if !ended && token.value.starts_with(b"-") && token.value.len() > 1 {
            if let Some(file) = token
                .value
                .strip_prefix(b"-F")
                .filter(|file| !file.is_empty())
            {
                config = ssh_file(r, token, file, true);
            } else {
                let (name, inline) = token.value.split_once_byte(b'=');
                if option(b"ssh", b"", name).is_some() && inline.is_none() {
                    pending = Some(name.to_vec());
                }
            }
        } else if destination {
            break;
        } else {
            destination = true;
        }
    }
    if pending.as_deref() == Some(b"-F") {
        ConfigFile::Unsupported
    } else {
        config
    }
}

pub fn context(r: &Request) -> Context {
    let cursor = r.cursor.min(r.line.len());
    let ts = syntax::tokens(&r.line[..cursor]);
    let active = ts.last().filter(|t| t.end == cursor && t.kind < 3);
    let start = active.map_or(cursor, |t| t.start);
    let prefix = active.map_or(vec![], |t| t.value.clone());
    let all = syntax::tokens(&r.line);
    let full = all.iter().find(|t| t.start == start && t.kind < 3);
    let end = full.as_ref().map_or(cursor, |t| t.end);
    let mut first = ts.iter().rposition(|t| t.command).unwrap_or(0);
    if let Some(separator) = ts
        .iter()
        .rposition(|t| t.kind == 3 && t.value.first().is_some_and(|b| b";|&".contains(b)))
    {
        first = first.max(separator + 1);
    }
    if ts
        .last()
        .is_some_and(|t| r.line[t.end..cursor].contains(&b'\n'))
    {
        first = ts.len();
    }
    let prior: Vec<_> = ts[first..]
        .iter()
        .enumerate()
        .filter(|(i, t)| {
            t.kind < 3
                && t.start < start
                && !ts.get(first + i.saturating_sub(1)).is_some_and(|previous| {
                    *i > 0
                        && previous.kind == 3
                        && previous.value.first().is_some_and(|b| b"<>".contains(b))
                })
        })
        .map(|(_, t)| t)
        .collect();
    let mut unsafe_context = ts
        .iter()
        .any(|t| t.kind >= 4 && t.start <= cursor && cursor <= t.end)
        || active.is_some_and(|t| {
            t.dynamic
                && !(t.value.starts_with(b"$")
                    && t.value[1..]
                        .iter()
                        .all(|b| b.is_ascii_alphanumeric() || *b == b'_'))
        })
        || prior.iter().any(|t| t.dynamic)
        || full.is_some_and(|t| t.dynamic && t.end > cursor);
    let mut words: Vec<_> = prior.iter().map(|t| t.value.clone()).collect();
    let offset = unwrap(&words);
    if let Some(i) = offset {
        words.drain(..i);
    } else {
        unsafe_context = true;
    }
    let redirection = ts
        .last()
        .is_some_and(|t| t.kind == 3 && t.value.first().is_some_and(|b| b"<>".contains(b)))
        || ts.iter().rev().nth(1).is_some_and(|t| {
            active.is_some()
                && t.kind == 3
                && (t.value.starts_with(b"<") || t.value.starts_with(b">"))
        });
    let command = words.is_empty() && !redirection;
    if command && assignment(&prefix) {
        unsafe_context = true;
    }
    let mut c = Context {
        start,
        end,
        prefix,
        head: vec![],
        tail: vec![],
        command,
        words,
        positionals: vec![],
        values: vec![],
        value: None,
        configured_option: None,
        options_ended: false,
        unsafe_context,
        used_features: vec![],
        ssh_config: crate::ssh_config::ConfigFile::Default,
    };
    let cmd = c.words.first().map(Vec::as_slice).unwrap_or(b"");
    let mut pending: Option<Vec<u8>> = None;
    for word in c.words.iter().skip(1) {
        if let Some(name) = pending.take() {
            c.values.push((name, word.clone()));
        } else if !c.options_ended && word == b"--" {
            c.options_ended = true;
        } else if !c.options_ended && word.starts_with(b"-") {
            let (name, inline) = word.split_once_byte(b'=');
            if option_role(r, cmd, &c.positionals, name).is_some() {
                if let Some(value) = inline {
                    c.values.push((name.to_vec(), value.to_vec()));
                } else {
                    pending = Some(name.to_vec());
                }
            }
        } else {
            c.positionals.push(word.clone());
        }
    }
    let sub = c.positionals.first().map(Vec::as_slice).unwrap_or(b"");
    if let Some(name) = pending {
        c.value = option_role(r, cmd, &c.positionals, &name);
        if c.value == Some(Value::Configured) {
            c.configured_option = Some(name);
        }
    }
    if cmd == b"ssh"
        && c.value.is_none()
        && !c.options_ended
        && c.prefix.starts_with(b"-F")
        && c.prefix.len() > 2
    {
        // SSH short-option arguments are attached verbatim: -F=file selects
        // "=file", not "file". File completion must use that same prefix.
        c.value = Some(Value::File);
        c.head = b"-F".to_vec();
        c.prefix.drain(..2);
    }
    // Later options constrain candidates too, without changing the active role.
    // Stop at shell operators; neither another command nor a redirect is an
    // argument to this command. Dynamic values are never passed to providers.
    let mut later_pending = None;
    let mut ended = c.options_ended;
    for token in all.iter().filter(|t| t.start >= end && t.start > start) {
        if token.kind >= 3 || token.command {
            break;
        }
        if let Some(name) = later_pending.take() {
            if !token.dynamic {
                c.values.push((name, token.value.clone()));
            }
        } else if token.value == b"--" {
            ended = true;
        } else if !ended && !token.dynamic {
            let (name, inline) = token.value.split_once_byte(b'=');
            if option_role(r, cmd, &c.positionals, name).is_some() {
                if let Some(value) = inline {
                    c.values.push((name.to_vec(), value.to_vec()));
                } else {
                    later_pending = Some(name.to_vec());
                }
            }
        }
    }
    if c.value.is_none() && !c.options_ended && !redirection {
        let (name, inline) = c.prefix.split_once_byte(b'=');
        if let Some(value) = inline
            && let Some(kind) = option_role(r, cmd, &c.positionals, name)
            && (kind != Value::Configured || name.starts_with(b"--"))
        {
            c.value = Some(kind);
            if kind == Value::Configured {
                c.configured_option = Some(name.to_vec());
            }
            c.head = [name, b"="].concat();
            c.prefix = value.to_vec();
        } else if c.prefix.len() > 2
            && c.prefix[0] == b'-'
            && c.prefix[1].is_ascii_alphanumeric()
            && option_role(r, cmd, &c.positionals, &c.prefix[..2]) == Some(Value::Configured)
        {
            // Short options take an attached value verbatim, including '='.
            c.value = Some(Value::Configured);
            c.head = c.prefix.drain(..2).collect();
            c.configured_option = Some(c.head.clone());
        }
    }
    if redirection {
        c.value = Some(Value::File);
    }
    if c.value.is_none()
        && !c.options_ended
        && c.prefix.starts_with(b"-")
        && let Some(token) = full
        && let Some(at) = token.value.iter().position(|&b| b == b'=')
        && at >= c.prefix.len()
    {
        // Editing an option name before an existing =value replaces the name,
        // not the literal value. Quotes are reconstructed for the whole token.
        c.tail = token.value[at..].to_vec();
    }
    if c.value == Some(Value::Features) {
        for (name, value) in &c.values {
            if option(cmd, sub, name) == Some(Value::Features) {
                c.used_features.extend(
                    value
                        .split(|&byte| byte == b',')
                        .filter(|part| !part.is_empty())
                        .map(Vec::from),
                );
            }
        }
        let split = c
            .prefix
            .iter()
            .rposition(|&b| b == b',')
            .map_or(0, |i| i + 1);
        c.used_features.extend(
            c.prefix[..split]
                .split(|&byte| byte == b',')
                .filter(|part| !part.is_empty())
                .map(Vec::from),
        );
        c.head.extend_from_slice(&c.prefix[..split]);
        c.prefix.drain(..split);
        if let Some(t) = full {
            let consumed = c.head.len() + c.prefix.len();
            if let Some(at) = t
                .value
                .get(consumed..)
                .and_then(|s| s.iter().position(|&b| b == b','))
            {
                c.tail = t.value[consumed + at..].to_vec();
                c.used_features.extend(
                    c.tail
                        .split(|&byte| byte == b',')
                        .filter(|part| !part.is_empty())
                        .map(Vec::from),
                );
            }
        }
    }
    if cmd == b"ssh"
        && let Some(command) = prior.get(offset.unwrap_or(0))
    {
        c.ssh_config = ssh_config(r, command, &all);
    }
    c
}

/// A deliberately narrow subset of completion ranges for whole-argument edits.
/// Unlike ordinary completion, do not attempt recovery inside dynamic input,
/// shell grammar, redirects, comments, or unfinished quoting.
pub fn literal_argument_range(r: &Request) -> Option<std::ops::Range<usize>> {
    if r.cursor > r.line.len() || r.line.contains(&0) {
        return None;
    }
    let tokens = syntax::tokens(&r.line);
    if tokens.iter().any(|token| token.kind >= 3 || token.dynamic) {
        return None;
    }
    let mut quote = 0;
    let mut escaped = false;
    for &byte in &r.line {
        if escaped {
            if byte == b'\n' || byte == b'\r' {
                return None;
            }
            escaped = false;
        } else if byte == b'\\' && quote != b'\'' {
            escaped = true;
        } else if quote == b'\'' {
            if byte == b'\'' {
                quote = 0;
            }
        } else if byte == b'"' {
            quote = if quote == b'"' { 0 } else { b'"' };
        } else if quote == 0 && byte == b'\'' {
            quote = b'\'';
        } else if byte == 0 || byte == b'!' || (quote == 0 && b"\n\r~^#".contains(&byte)) {
            return None;
        }
    }
    if quote != 0 || escaped || tokens.iter().any(|token| r.line[token.start] == b'=') {
        return None;
    }
    let c = context(r);
    let command = c.words.first()?.as_slice();
    // These are shell grammar/command modifiers, not an ordinary executable
    // followed by literal arguments. Recognized env/sudo wrappers are already
    // unwrapped by context(); their executable/value slots are not arguments.
    if c.command
        || c.unsafe_context
        || matches!(
            command,
            b"if"
                | b"then"
                | b"else"
                | b"elif"
                | b"fi"
                | b"for"
                | b"foreach"
                | b"while"
                | b"until"
                | b"repeat"
                | b"do"
                | b"done"
                | b"end"
                | b"case"
                | b"esac"
                | b"select"
                | b"function"
                | b"time"
                | b"coproc"
                | b"noglob"
                | b"nocorrect"
                | b"exec"
                | b"command"
                | b"builtin"
        )
    {
        return None;
    }
    Some(c.start..c.end)
}

#[cfg(test)]
mod schema_tests {
    use super::*;

    fn marked_request(source: &str) -> Request {
        Request {
            version: crate::protocol::VERSION,
            id: 1,
            kind: "complete".into(),
            cwd: b"/work".to_vec(),
            home: b"/home".to_vec(),
            cursor: source.find("<CURSOR>").unwrap(),
            line: source.replace("<CURSOR>", "").into_bytes(),
            commands: vec![],
            variables: vec![],
            path: vec![],
            disabled_completion_providers: vec![],
            completion_rules: vec![],
        }
    }

    #[test]
    fn literal_argument_ranges_share_completion_whole_token_boundaries() {
        for (source, token) in [
            ("save before OL<CURSOR>D tail", "OLD"),
            ("save before \"OL<CURSOR>D space\" tail", "\"OLD space\""),
            ("save before 'OL<CURSOR>D' tail", "'OLD'"),
            (
                "save before mixed'OL<CURSOR>D'token tail",
                "mixed'OLD'token",
            ),
            ("save before old\\ s<CURSOR>pace tail", "old\\ space"),
            ("save before <CURSOR> tail", ""),
            ("save <CURSOR>OLD tail", "OLD"),
            ("save OLD<CURSOR> tail", "OLD"),
            ("save <CURSOR>", ""),
            ("MODE=ok env -i sudo -n save OL<CURSOR>D tail", "OLD"),
            ("save --target=OL<CURSOR>D tail", "--target=OLD"),
            ("save 界 'lité<CURSOR>ral' tail", "'litéral'"),
        ] {
            let r = marked_request(source);
            let start = if token.is_empty() {
                r.cursor
            } else {
                r.line
                    .windows(token.len())
                    .position(|part| part == token.as_bytes())
                    .unwrap()
            };
            let range = literal_argument_range(&r).unwrap_or_else(|| panic!("{source}"));
            assert_eq!(range, start..start + token.len(), "{source}");
            let c = context(&r);
            assert_eq!(range, c.start..c.end, "{source}");
        }
    }

    #[test]
    fn literal_argument_rejects_dynamic_grammar_and_incomplete_drafts() {
        for source in [
            "<CURSOR>",
            "sa<CURSOR>ve tail",
            "MODE=va<CURSOR>l save tail",
            "save $HO<CURSOR>ME tail",
            "save OL<CURSOR>D $HOME",
            "save OL<CURSOR>D $(touch NEVER)",
            "save $(touch NEVER) OL<CURSOR>D",
            "save *.r<CURSOR>s tail",
            "save {a,b}<CURSOR> tail",
            "save ~/OL<CURSOR>D tail",
            "save =ls OL<CURSOR>D",
            "save ^OL<CURSOR>D tail",
            "save OL<CURSOR>D# tail",
            "save !OLD<CURSOR> tail",
            "save \"!OLD<CURSOR>\" tail",
            "save 'OL<CURSOR>D tail",
            "save \"OL<CURSOR>D tail",
            "save OL<CURSOR>D tail\\",
            "save OL<CURSOR>D \\\n tail",
            "save OL<CURSOR>D\nsave next",
            "save OL<CURSOR>D # comment",
            "save > OL<CURSOR>D",
            "save OL<CURSOR>D > out",
            "print x | save OL<CURSOR>D",
            "save OL<CURSOR>D; print x",
            "save OL<CURSOR>D && print x",
            "if save OL<CURSOR>D; then :; fi",
            "for word in OL<CURSOR>D",
            "repeat 2 save OL<CURSOR>D",
            "command save OL<CURSOR>D",
            "builtin print OL<CURSOR>D",
            "env --unknown save OL<CURSOR>D",
            "sudo -u roo<CURSOR>t save tail",
            "env -i sa<CURSOR>ve tail",
            "cat <<EOF\nOL<CURSOR>D\nEOF",
        ] {
            assert!(
                literal_argument_range(&marked_request(source)).is_none(),
                "{source}"
            );
        }
    }

    #[test]
    fn schema_has_unique_aliases_and_shared_value_roles() {
        for command in [b"git".as_slice(), b"cargo", b"ssh"] {
            for sub in [
                "", "restore", "rebase", "branch", "commit", "tag", "run", "test", "build",
            ] {
                let mut seen = std::collections::BTreeSet::new();
                for spec in options(command, sub.as_bytes()) {
                    for name in spec.names {
                        assert!(seen.insert(name), "{command:?} {sub}: {name}");
                        assert!(name.starts_with('-'));
                        assert!(!spec.description.is_empty());
                        assert_eq!(option(command, sub.as_bytes(), name.as_bytes()), spec.value);
                    }
                }
            }
        }
    }

    #[test]
    fn git_global_and_subcommand_short_names_have_distinct_roles() {
        assert_eq!(option(b"git", b"", b"-C"), Some(Directory));
        assert_eq!(option(b"git", b"branch", b"-C"), None);
        assert_eq!(option(b"git", b"", b"-c"), Some(Opaque));
        assert_eq!(option(b"git", b"branch", b"-c"), None);
        assert_eq!(option(b"git", b"restore", b"-s"), Some(Ref));
        assert_eq!(option(b"git", b"status", b"-s"), None);
        assert_eq!(options(b"git", b"unknown").count(), 0);
    }

    #[test]
    fn ssh_file_selection_is_literal_ordered_and_stops_at_remote_commands() {
        use crate::ssh_config::ConfigFile;
        for (source, expected) in [
            ("ssh a<CURSOR>", ConfigFile::Default),
            (
                "ssh -F selected a<CURSOR>",
                ConfigFile::File(b"selected".to_vec()),
            ),
            (
                "ssh -Fselected a<CURSOR>",
                ConfigFile::File(b"selected".to_vec()),
            ),
            (
                "ssh -F=selected a<CURSOR>",
                ConfigFile::File(b"=selected".to_vec()),
            ),
            (
                "ssh -F ~/selected a<CURSOR>",
                ConfigFile::File(b"/home/selected".to_vec()),
            ),
            (
                "ssh -F '~/selected' a<CURSOR>",
                ConfigFile::File(b"~/selected".to_vec()),
            ),
            (
                "ssh -F~/selected a<CURSOR>",
                ConfigFile::File(b"~/selected".to_vec()),
            ),
            (
                "ssh -F other a<CURSOR> -F selected",
                ConfigFile::File(b"selected".to_vec()),
            ),
            ("ssh a<CURSOR> echo -F selected", ConfigFile::Default),
            ("ssh -F selected a<CURSOR> -F $X", ConfigFile::Unsupported),
            ("ssh -F selected a<CURSOR> -F", ConfigFile::Unsupported),
            ("ssh -F none a<CURSOR>", ConfigFile::Disabled),
            ("ssh -- a<CURSOR> -F selected", ConfigFile::Default),
            (
                "env -i X=1 sudo -n ssh -F selected a<CURSOR>",
                ConfigFile::File(b"selected".to_vec()),
            ),
        ] {
            let r = Request {
                version: crate::protocol::VERSION,
                id: 1,
                kind: "complete".into(),
                cwd: b"/work".to_vec(),
                home: b"/home".to_vec(),
                cursor: source.find("<CURSOR>").unwrap(),
                line: source.replace("<CURSOR>", "").into_bytes(),
                commands: vec![],
                variables: vec![],
                path: vec![],
                disabled_completion_providers: vec![],
                completion_rules: vec![],
            };
            assert_eq!(context(&r).ssh_config, expected, "{source}");
        }
    }
}
