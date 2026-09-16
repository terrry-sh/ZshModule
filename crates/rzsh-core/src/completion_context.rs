//! Lexical argument roles for completion. Never evaluate shell input.
use crate::{protocol::Request, syntax};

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
}

pub fn option(command: &[u8], subcommand: &[u8], name: &[u8]) -> Option<Value> {
    use Value::*;
    match (command, name) {
        (b"git", b"-C" | b"--git-dir" | b"--work-tree") => Some(Directory),
        (b"git", b"--source" | b"-s") if subcommand == b"restore" => Some(Ref),
        (b"git", b"--onto") if subcommand == b"rebase" => Some(Ref),
        (b"git", b"--set-upstream-to" | b"-u") if subcommand == b"branch" => Some(Ref),
        (b"git", b"-m" | b"--message" | b"--author")
            if matches!(subcommand, b"commit" | b"tag") =>
        {
            Some(Opaque)
        }
        (b"git", b"-c" | b"--format") => Some(Opaque),
        (b"cargo", b"--package" | b"-p" | b"--exclude") => Some(Package),
        (b"cargo", b"--bin") => Some(Binary),
        (b"cargo", b"--features" | b"-F") => Some(Features),
        (b"cargo", b"--manifest-path") | (b"ssh", b"-i" | b"-F") => Some(File),
        (b"cargo", b"--target-dir") => Some(Directory),
        (b"cargo", b"--target" | b"--profile" | b"--jobs" | b"-j" | b"--color" | b"--config") => {
            Some(Opaque)
        }
        (b"ssh", b"-J") => Some(Host),
        (b"ssh", b"-p" | b"-l" | b"-L" | b"-R" | b"-D" | b"-o") => Some(Opaque),
        _ => None,
    }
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
    pub options_ended: bool,
    pub unsafe_context: bool,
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
        options_ended: false,
        unsafe_context,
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
            if option(
                cmd,
                c.positionals.first().map(Vec::as_slice).unwrap_or(b""),
                name,
            )
            .is_some()
            {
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
    c.value = pending.as_deref().and_then(|name| option(cmd, sub, name));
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
            if option(cmd, sub, name).is_some() {
                if let Some(value) = inline {
                    c.values.push((name.to_vec(), value.to_vec()));
                } else {
                    later_pending = Some(name.to_vec());
                }
            }
        }
    }
    if c.value.is_none() && !c.options_ended {
        let (name, inline) = c.prefix.split_once_byte(b'=');
        if let Some(value) = inline
            && let Some(kind) = option(cmd, sub, name)
        {
            c.value = Some(kind);
            c.head = [name, b"="].concat();
            c.prefix = value.to_vec();
        }
    }
    if redirection {
        c.value = Some(Value::File);
    }
    if c.value == Some(Value::Features) {
        let split = c
            .prefix
            .iter()
            .rposition(|&b| b == b',')
            .map_or(0, |i| i + 1);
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
            }
        }
    }
    c
}
