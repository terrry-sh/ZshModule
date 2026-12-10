//! Static completion definitions. Values are data, not shell source.
use serde::{Deserialize, Serialize};
use std::collections::BTreeSet;

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct CompletionRule {
    pub command: String,
    #[serde(default)]
    pub after: Vec<String>,
    pub value: String,
    #[serde(default)]
    pub description: String,
}

fn plain(text: &str, max: usize) -> bool {
    text.len() <= max && !text.chars().any(char::is_control)
}

pub(crate) fn validate(rules: &[CompletionRule]) -> Result<(), String> {
    if rules.len() > 128 {
        return Err("completion_rules supports at most 128 rules".into());
    }
    let mut size = 0;
    let mut seen = BTreeSet::new();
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
            || rule.value.is_empty()
            || !plain(&rule.value, 256)
            || !plain(&rule.description, 160)
        {
            return Err(format!("invalid completion_rules entry {}", i + 1));
        }
        if !seen.insert((&rule.command, &rule.after, &rule.value)) {
            return Err(format!("duplicate completion_rules entry {}", i + 1));
        }
        size += rule.command.len()
            + rule.after.iter().map(String::len).sum::<usize>()
            + rule.value.len()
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
