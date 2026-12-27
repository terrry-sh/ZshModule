//! Bounded discovery of literal make targets. Do not run make or expand its input.
use crate::{
    completion::Entry,
    completion_context::Context,
    protocol::{Outcome, Request},
    syntax,
};
use std::{
    collections::BTreeSet,
    ffi::OsStr,
    fs::OpenOptions,
    io::{ErrorKind, Read},
    os::unix::{ffi::OsStrExt, fs::OpenOptionsExt},
    path::{Path, PathBuf},
};

fn literal_target(word: &[u8]) -> bool {
    word.first()
        .is_some_and(|b| b.is_ascii_alphanumeric() || *b == b'_')
        && word
            .iter()
            .all(|b| b.is_ascii_alphanumeric() || b"_./-".contains(b))
}

#[derive(Default)]
struct Arguments {
    file: Option<PathBuf>,
    targets: BTreeSet<Vec<u8>>,
    options_ended: bool,
}

impl Arguments {
    fn read<'a>(&mut self, mut words: impl Iterator<Item = &'a [u8]>) -> Option<()> {
        while let Some(word) = words.next() {
            match word {
                b"--" if !self.options_ended => self.options_ended = true,
                b"-n" | b"-s" | b"-k" if !self.options_ended => {}
                b"-f" | b"--file" | b"--makefile" if !self.options_ended => {
                    let name = words.next()?;
                    if name.is_empty()
                        || name == b"-"
                        || self.file.is_some()
                        || name.starts_with(b"~")
                        || name.contains(&0)
                    {
                        return None;
                    }
                    self.file = Some(PathBuf::from(OsStr::from_bytes(name)));
                }
                _ if literal_target(word) => {
                    self.targets.insert(word.to_vec());
                }
                _ => return None,
            }
        }
        Some(())
    }
}

fn read_makefile(path: &Path) -> Result<Option<Vec<u8>>, Outcome> {
    const MAX_BYTES: u64 = 1024 * 1024;
    let file = match OpenOptions::new()
        .read(true)
        .custom_flags(libc::O_NONBLOCK)
        .open(path)
    {
        Ok(file) => file,
        Err(error) if error.kind() == ErrorKind::NotFound => return Ok(None),
        Err(_) => return Err(Outcome::ProviderFailure),
    };
    let metadata = file.metadata().map_err(|_| Outcome::ProviderFailure)?;
    if !metadata.is_file() || metadata.len() > MAX_BYTES {
        return Err(Outcome::InvalidData);
    }
    let mut bytes = Vec::new();
    file.take(MAX_BYTES + 1)
        .read_to_end(&mut bytes)
        .map_err(|_| Outcome::ProviderFailure)?;
    if bytes.len() as u64 > MAX_BYTES {
        return Err(Outcome::InvalidData);
    }
    Ok(Some(bytes))
}

fn targets(bytes: &[u8], used: &BTreeSet<Vec<u8>>) -> Vec<Entry> {
    let mut names = BTreeSet::new();
    let mut continued = false;
    let mut conditional = 0usize;
    let mut definition = 0usize;
    for raw in bytes.split(|&b| b == b'\n') {
        let raw = raw.strip_suffix(b"\r").unwrap_or(raw);
        let was_continued = std::mem::replace(&mut continued, raw.ends_with(b"\\"));
        if was_continued || continued || raw.starts_with(b"\t") {
            continue;
        }
        let line = raw
            .split(|&b| b == b'#')
            .next()
            .unwrap_or_default()
            .trim_ascii();
        let directive = line
            .split(u8::is_ascii_whitespace)
            .filter(|word| !word.is_empty())
            .find(|word| !matches!(*word, b"override" | b"export" | b"private"))
            .unwrap_or_default();
        // A custom recipe prefix changes how subsequent lines must be parsed.
        if definition == 0 && directive.starts_with(b".RECIPEPREFIX") {
            break;
        }
        match directive {
            b"define" => definition += 1,
            b"endef" => definition = definition.saturating_sub(1),
            b"ifdef" | b"ifndef" | b"ifeq" | b"ifneq" if definition == 0 => conditional += 1,
            b"endif" if definition == 0 => conditional = conditional.saturating_sub(1),
            b"else" | b"include" | b"-include" | b"sinclude" => {}
            _ if definition == 0 && conditional == 0 => {
                let Some(at) = line.iter().position(|&b| b == b':') else {
                    continue;
                };
                let (left, right) = line.split_at(at);
                if right.iter().find(|&&b| b != b':') == Some(&b'=') {
                    continue;
                }
                let words = if left.trim_ascii() == b".PHONY" {
                    &right[1..]
                } else {
                    left
                };
                let words: Vec<_> = words
                    .split(u8::is_ascii_whitespace)
                    .filter(|word| !word.is_empty())
                    .collect();
                if words.iter().all(|word| literal_target(word)) {
                    names.extend(words.into_iter().filter(|word| !used.contains(*word)));
                }
            }
            _ => {}
        }
    }
    names
        .into_iter()
        .map(|word| (word.to_vec(), "Make target".into(), "literal"))
        .collect()
}

pub(crate) fn entries(r: &Request, c: &Context, cwd: &Path) -> Option<Result<Vec<Entry>, Outcome>> {
    if c.command || c.value.is_some() || (!c.prefix.is_empty() && !literal_target(&c.prefix)) {
        return None;
    }
    let mut args = Arguments::default();
    args.read(c.words.iter().skip(1).map(Vec::as_slice))?;
    let suffix = &r.line[c.end..];
    let tokens = syntax::tokens(suffix);
    let mut end = 0;
    let mut following = Vec::new();
    for token in &tokens {
        if suffix[end..token.start].contains(&b'\n')
            || token.kind >= 4
            || (token.kind == 3 && matches!(token.value.as_slice(), b";" | b"|" | b"||" | b"&&"))
        {
            break;
        }
        if token.kind == 3 || token.dynamic || token.open_quote.is_some() {
            return None;
        }
        following.push(token.value.as_slice());
        end = token.end;
    }
    args.read(following.into_iter())?;
    let files = match args.file {
        Some(file) => vec![cwd.join(file)],
        None => ["GNUmakefile", "makefile", "Makefile"]
            .into_iter()
            .map(|file| cwd.join(file))
            .collect(),
    };
    for file in files {
        match read_makefile(&file) {
            Ok(Some(bytes)) => return Some(Ok(targets(&bytes, &args.targets))),
            Ok(None) => {}
            Err(outcome) => return Some(Err(outcome)),
        }
    }
    Some(Ok(vec![]))
}
