//! Static completion definitions. Values are data, not shell source.
use serde::{Deserialize, Serialize};
use std::collections::{BTreeMap, BTreeSet};

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct CompletionRule {
    pub command: String,
    #[serde(default)]
    pub after: Vec<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub option: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub value: Option<String>,
    #[serde(default)]
    pub description: String,
}

impl CompletionRule {
    pub(crate) fn matches(&self, command: &[u8], after: &[Vec<u8>]) -> bool {
        self.command.as_bytes() == command
            && self
                .after
                .iter()
                .map(|word| word.as_bytes())
                .eq(after.iter().map(Vec::as_slice))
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
    let mut size = 0;
    let mut seen = BTreeSet::new();
    let mut option_roles = BTreeMap::new();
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
            || rule
                .option
                .as_deref()
                .is_some_and(|name| !valid_option(name))
            || (rule.option.is_none() && rule.value.is_none())
            || rule
                .value
                .as_deref()
                .is_some_and(|value| value.is_empty() || !plain(value, 256))
            || !plain(&rule.description, 160)
        {
            return Err(format!("invalid completion_rules entry {}", i + 1));
        }
        if !seen.insert((&rule.command, &rule.after, &rule.option, &rule.value)) {
            return Err(format!("duplicate completion_rules entry {}", i + 1));
        }
        if let Some(name) = &rule.option {
            let takes_value = rule.value.is_some();
            let key = (&rule.command, &rule.after, name);
            if option_roles
                .insert(key, takes_value)
                .is_some_and(|previous| previous != takes_value)
            {
                return Err(format!(
                    "conflicting option roles in completion_rules entry {}",
                    i + 1
                ));
            }
        }
        size += rule.command.len()
            + rule.after.iter().map(String::len).sum::<usize>()
            + rule.option.as_ref().map_or(0, String::len)
            + rule.value.as_ref().map_or(0, String::len)
            + rule.description.len();
    }
    if size > 32 * 1024 {
        return Err("completion_rules exceeds 32 KiB of text".into());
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
    (&["network"], "ls", "List networks"),
    (&["volume"], "ls", "List volumes"),
    (&["ps"], "--all", "Show stopped containers as well"),
    (&["ps"], "--quiet", "Display only container IDs"),
];
