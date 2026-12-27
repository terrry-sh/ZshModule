//! Completion definitions. Values are data, not shell source.
use serde::{Deserialize, Serialize};
use std::{
    collections::{BTreeMap, BTreeSet},
    ffi::OsStr,
    fs::{self, OpenOptions},
    io::{ErrorKind, Read},
    os::unix::{ffi::OsStrExt, fs::OpenOptionsExt},
    path::Path,
};

#[derive(Clone, Copy, Debug, Deserialize, Serialize, PartialEq, Eq, PartialOrd, Ord)]
#[serde(rename_all = "lowercase")]
pub enum PathKind {
    File,
    Directory,
}

#[derive(Clone, Copy, Debug, Deserialize, Serialize, PartialEq, Eq, PartialOrd, Ord)]
#[serde(rename_all = "lowercase")]
pub enum Wrapper {
    Env,
    Sudo,
}

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct CompletionRule {
    pub command: String,
    #[serde(default)]
    pub after: Vec<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub after_prefix: Option<Vec<String>>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub wrappers: Option<Vec<Wrapper>>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub option: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub value: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub discover: Option<Vec<String>>,
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    pub optional_value: bool,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub path: Option<PathKind>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub extensions: Vec<String>,
    #[serde(default)]
    pub description: String,
}

impl CompletionRule {
    pub(crate) fn takes_value(&self) -> bool {
        self.value.is_some() || self.path.is_some() || self.discover.is_some()
    }

    pub(crate) fn matches_path(&self, name: &OsStr, directory: bool) -> bool {
        directory
            || (self.path == Some(PathKind::File)
                && (self.extensions.is_empty()
                    || Path::new(name).extension().is_some_and(|extension| {
                        self.extensions
                            .iter()
                            .any(|allowed| allowed.as_bytes() == extension.as_bytes())
                    })))
    }

    pub(crate) fn matches(
        &self,
        command: &[u8],
        exact_after: &[Vec<u8>],
        positionals: &[Vec<u8>],
        wrappers: &[Wrapper],
    ) -> bool {
        if self.command.as_bytes() != command
            || self
                .wrappers
                .as_deref()
                .is_some_and(|expected| expected != wrappers)
        {
            return false;
        }
        let (expected, actual) = match &self.after_prefix {
            Some(prefix) => (prefix, &positionals[..prefix.len().min(positionals.len())]),
            None => (&self.after, exact_after),
        };
        expected
            .iter()
            .map(|word| word.as_bytes())
            .eq(actual.iter().map(Vec::as_slice))
    }

    fn overlaps_option_scope(&self, other: &Self) -> bool {
        if let (Some(left), Some(right)) = (&self.wrappers, &other.wrappers)
            && left != right
        {
            return false;
        }
        match (&self.after_prefix, &other.after_prefix) {
            (Some(left), Some(right)) => left.starts_with(right) || right.starts_with(left),
            (Some(prefix), None) => other.after.starts_with(prefix),
            (None, Some(prefix)) => self.after.starts_with(prefix),
            (None, None) => self.after == other.after,
        }
    }
}

fn plain(text: &str, max: usize) -> bool {
    text.len() <= max && !text.chars().any(char::is_control)
}

fn valid_option(name: &str) -> bool {
    match name.as_bytes() {
        [b'-', letter] => letter.is_ascii_alphanumeric(),
        [b'-', b'-', first, rest @ ..] if first.is_ascii_alphanumeric() => {
            name.len() <= 64
                && rest
                    .iter()
                    .all(|byte| byte.is_ascii_alphanumeric() || b"-_".contains(byte))
        }
        _ => false,
    }
}

pub(crate) fn validate(rules: &[CompletionRule]) -> Result<(), String> {
    if rules.len() > 128 {
        return Err("completion_rules supports at most 128 rules".into());
    }
    if rules.iter().filter(|rule| rule.discover.is_some()).count() > 8 {
        return Err("completion_rules supports at most 8 discover rules".into());
    }
    let mut size = 0;
    let mut seen = BTreeSet::new();
    let mut option_rules: BTreeMap<_, Vec<&CompletionRule>> = BTreeMap::new();
    for (i, rule) in rules.iter().enumerate() {
        if rule.command.is_empty()
            || rule.command.starts_with('-')
            || !plain(&rule.command, 64)
            || !rule
                .command
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || b"._-".contains(&b))
            || rule.after.len() > 8
            || !rule.after.iter().all(|word| plain(word, 128))
            || rule.after_prefix.as_ref().is_some_and(|prefix| {
                !rule.after.is_empty()
                    || prefix.is_empty()
                    || prefix.len() > 8
                    || !prefix
                        .iter()
                        .all(|word| !word.is_empty() && plain(word, 128))
            })
            || rule.wrappers.as_ref().is_some_and(|chain| chain.len() > 8)
            || rule
                .option
                .as_deref()
                .is_some_and(|name| !valid_option(name))
            || (rule.option.is_none() && !rule.takes_value())
            || (rule.optional_value
                && (!rule.takes_value()
                    || !rule
                        .option
                        .as_deref()
                        .is_some_and(|name| name.starts_with("--"))))
            || (rule.value.is_some() && rule.path.is_some())
            || rule.discover.as_ref().is_some_and(|argv| {
                rule.value.is_some()
                    || rule.path.is_some()
                    || argv.len() > 9
                    || !argv
                        .first()
                        .is_some_and(|program| Path::new(program).is_absolute())
                    || !argv.iter().all(|arg| plain(arg, 1024))
            })
            || (!rule.extensions.is_empty() && rule.path != Some(PathKind::File))
            || rule.extensions.len() > 16
            || rule.extensions.iter().any(|extension| {
                extension.is_empty()
                    || extension.len() > 32
                    || !extension
                        .bytes()
                        .all(|byte| byte.is_ascii_alphanumeric() || b"_-".contains(&byte))
            })
            || rule
                .value
                .as_deref()
                .is_some_and(|value| value.is_empty() || !plain(value, 256))
            || !plain(&rule.description, 160)
        {
            return Err(format!("invalid completion_rules entry {}", i + 1));
        }
        if !seen.insert((
            &rule.command,
            &rule.after,
            &rule.after_prefix,
            &rule.wrappers,
            &rule.option,
            &rule.value,
            &rule.discover,
            rule.optional_value,
            rule.path,
            &rule.extensions,
        )) {
            return Err(format!("duplicate completion_rules entry {}", i + 1));
        }
        if let Some(name) = &rule.option {
            let previous = option_rules.entry((&rule.command, name)).or_default();
            if previous.iter().any(|other| {
                rule.overlaps_option_scope(other)
                    && (rule.takes_value(), rule.optional_value)
                        != (other.takes_value(), other.optional_value)
            }) {
                return Err(format!(
                    "conflicting option roles in completion_rules entry {}",
                    i + 1
                ));
            }
            previous.push(rule);
        }
        size += rule.command.len()
            + rule.after.iter().map(String::len).sum::<usize>()
            + rule
                .after_prefix
                .iter()
                .flatten()
                .map(String::len)
                .sum::<usize>()
            + rule.option.as_ref().map_or(0, String::len)
            + rule.value.as_ref().map_or(0, String::len)
            + rule
                .discover
                .iter()
                .flatten()
                .map(String::len)
                .sum::<usize>()
            + rule.extensions.iter().map(String::len).sum::<usize>()
            + rule.description.len();
    }
    if size > 32 * 1024 {
        return Err("completion_rules exceeds 32 KiB of text".into());
    }
    Ok(())
}

pub(crate) fn load_directory(
    directory: &Path,
    rules: &mut Vec<CompletionRule>,
) -> Result<(), String> {
    #[derive(Default, Deserialize)]
    #[serde(default, deny_unknown_fields)]
    struct Definitions {
        completion_rules: Vec<CompletionRule>,
    }

    const MAX_ENTRIES: usize = 256;
    const MAX_FILES: usize = 32;
    const MAX_FILE_BYTES: u64 = 64 * 1024;
    let entries = match fs::read_dir(directory) {
        Ok(entries) => entries,
        Err(error) if error.kind() == ErrorKind::NotFound => return Ok(()),
        Err(error) => return Err(format!("{}: {error}", directory.display())),
    };
    let mut files = Vec::new();
    for (index, entry) in entries.enumerate() {
        if index == MAX_ENTRIES {
            return Err(format!(
                "{}: more than {MAX_ENTRIES} entries",
                directory.display()
            ));
        }
        let file = entry
            .map_err(|error| format!("{}: {error}", directory.display()))?
            .path();
        if file.extension() == Some(OsStr::new("toml")) {
            files.push(file);
            if files.len() > MAX_FILES {
                return Err(format!(
                    "{}: more than {MAX_FILES} TOML files",
                    directory.display()
                ));
            }
        }
    }
    files.sort_unstable();
    for path in files {
        let error = |message: &dyn std::fmt::Display| format!("{}: {message}", path.display());
        let file = OpenOptions::new()
            .read(true)
            .custom_flags(libc::O_NONBLOCK)
            .open(&path)
            .map_err(|err| error(&err))?;
        let metadata = file.metadata().map_err(|err| error(&err))?;
        if !metadata.is_file() || metadata.len() > MAX_FILE_BYTES {
            return Err(error(&"expected a regular TOML file of at most 64 KiB"));
        }
        let mut text = String::new();
        file.take(MAX_FILE_BYTES + 1)
            .read_to_string(&mut text)
            .map_err(|err| error(&err))?;
        if text.len() as u64 > MAX_FILE_BYTES {
            return Err(error(&"TOML file exceeds 64 KiB"));
        }
        let definitions: Definitions = toml::from_str(&text).map_err(|err| error(&err))?;
        if definitions
            .completion_rules
            .iter()
            .any(|rule| rule.discover.is_some())
        {
            return Err(error(&"discover rules must be declared in config.toml"));
        }
        rules.extend(definitions.completion_rules);
        validate(rules).map_err(|err| error(&err))?;
    }
    Ok(())
}

pub(crate) const DOCKER: &[(&[&str], &str, &str)] = &[
    (&[], "build", "Build an image"),
    (&[], "compose", "Manage Compose applications"),
    (&[], "container", "Manage containers"),
    (&[], "image", "Manage images"),
    (&[], "network", "Manage networks"),
    (&[], "ps", "List containers"),
    (&[], "run", "Create and start a container"),
    (&[], "version", "Show Docker version information"),
    (&[], "volume", "Manage volumes"),
    (&["compose"], "build", "Build services"),
    (&["compose"], "down", "Stop and remove the application"),
    (&["compose"], "logs", "Show service output"),
    (&["compose"], "ps", "List application containers"),
    (&["compose"], "up", "Create and start services"),
    (
        &["compose", "up"],
        "--build",
        "Build images before starting",
    ),
    (
        &["compose", "up"],
        "--detach",
        "Run services in the background",
    ),
    (&["container"], "inspect", "Show container details"),
    (&["container"], "ls", "List containers"),
    (&["container", "inspect"], "--format", "Format the output"),
    (&["container", "inspect"], "--size", "Show file sizes"),
    (&["image"], "inspect", "Show image details"),
    (&["image"], "ls", "List images"),
    (&["image", "inspect"], "--format", "Format the output"),
    (&["network"], "inspect", "Show network details"),
    (&["network"], "ls", "List networks"),
    (&["network", "inspect"], "--format", "Format the output"),
    (
        &["network", "inspect"],
        "--verbose",
        "Show diagnostic details",
    ),
    (&["volume"], "inspect", "Show volume details"),
    (&["volume"], "ls", "List volumes"),
    (&["volume", "inspect"], "--format", "Format the output"),
    (&["ps"], "--all", "Show stopped containers as well"),
    (&["ps"], "--quiet", "Display only container IDs"),
];
