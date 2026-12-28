use serde::{Deserialize, Serialize};
use std::{
    cell::{Cell, RefCell},
    collections::BTreeMap,
    path::PathBuf,
};

#[derive(Clone, Copy, Debug, Default, Deserialize, Serialize, PartialEq, Eq)]
#[serde(rename_all = "lowercase")]
pub enum PromptPreset {
    #[default]
    Classic,
    Compact,
    Plain,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(default, deny_unknown_fields)]
pub struct Config {
    pub theme: String,
    pub prompt: PromptPreset,
    pub prompt_modules: Vec<crate::prompt::Module>,
    pub prompt_right: Vec<crate::prompt::Module>,
    pub prompt_styles: BTreeMap<crate::prompt::Module, crate::prompt::Style>,
    pub prompt_marker: Option<String>,
    pub prompt_marker_color: Option<String>,
    pub aws_profile_aliases: BTreeMap<String, String>,
    pub aws_region_aliases: BTreeMap<String, String>,
    pub prompt_timeout_ms: u64,
    pub ascii: bool,
    pub suggestions: bool,
    pub highlighting: bool,
    pub completions: bool,
    pub completion_auto_insert: bool,
    #[serde(skip_serializing_if = "Vec::is_empty")]
    pub completion_rules: Vec<crate::completion_rules::CompletionRule>,
    pub disabled_completion_providers: Vec<crate::providers::Provider>,
    pub history_match: String,
    pub history_directory: bool,
    pub record_directories: bool,
    pub abbreviations: BTreeMap<String, Abbreviation>,
    pub keybindings: BTreeMap<String, String>,
}
#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Abbreviation {
    pub expansion: String,
    #[serde(default = "command_position")]
    pub position: String,
}
fn command_position() -> String {
    "command".into()
}
impl Default for Config {
    fn default() -> Self {
        Self {
            theme: "dark".into(),
            prompt: PromptPreset::default(),
            prompt_modules: crate::prompt::DEFAULT_MODULES.to_vec(),
            prompt_right: vec![],
            prompt_styles: BTreeMap::new(),
            prompt_marker: None,
            prompt_marker_color: None,
            aws_profile_aliases: BTreeMap::new(),
            aws_region_aliases: BTreeMap::new(),
            prompt_timeout_ms: 1000,
            ascii: false,
            suggestions: true,
            highlighting: true,
            completions: true,
            completion_auto_insert: false,
            completion_rules: vec![],
            disabled_completion_providers: vec![],
            history_match: "substring".into(),
            history_directory: false,
            record_directories: false,
            abbreviations: BTreeMap::new(),
            keybindings: BTreeMap::new(),
        }
    }
}
impl Config {
    pub fn validate(&self) -> Result<(), String> {
        crate::prompt::validate(self)?;
        crate::providers::Provider::validate_disabled(&self.disabled_completion_providers)?;
        crate::completion_rules::validate(&self.completion_rules)?;
        if !["substring", "fuzzy"].contains(&self.history_match.as_str()) {
            return Err("history_match must be substring or fuzzy".into());
        }
        if !["dark", "light"].contains(&self.theme.as_str()) {
            return Err("theme must be dark or light".into());
        }
        for (key, rule) in &self.abbreviations {
            if key.is_empty()
                || key
                    .bytes()
                    .any(|b| !b.is_ascii_alphanumeric() && !b"._-".contains(&b))
            {
                return Err(format!("invalid abbreviation name: {key}"));
            }
            if !["command", "anywhere"].contains(&rule.position.as_str()) {
                return Err(format!("invalid position for {key}"));
            }
            if rule.expansion.matches("{{cursor}}").count() > 1 || rule.expansion.contains('\0') {
                return Err(format!("invalid cursor marker or NUL in {key}"));
            }
        }
        crate::actions::bindings(&self.keybindings)?;
        Ok(())
    }
    pub fn load() -> Result<Self, String> {
        let directory = config_dir();
        let path = directory.join("config.toml");
        let mut c: Self = match std::fs::read_to_string(&path) {
            Ok(text) => toml::from_str(&text).map_err(|e| e.to_string())?,
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => Self::default(),
            Err(e) => return Err(e.to_string()),
        };
        c.abbreviations.extend(saved()?.abbreviations);
        SESSION.with(|s| {
            for (name, rule) in s.borrow().iter() {
                if let Some(rule) = rule {
                    c.abbreviations.insert(name.clone(), rule.clone());
                } else {
                    c.abbreviations.remove(name);
                }
            }
        });
        c.validate()?;
        crate::completion_rules::load_directory(
            &directory.join("completions.d"),
            &mut c.completion_rules,
        )?;
        c.disabled_completion_providers.sort_unstable();
        Ok(c)
    }
}
pub fn config_dir() -> PathBuf {
    std::env::var_os("RZSH_CONFIG_DIR")
        .map(PathBuf::from)
        .unwrap_or_else(|| {
            std::env::var_os("XDG_CONFIG_HOME")
                .map(PathBuf::from)
                .unwrap_or_else(|| {
                    PathBuf::from(std::env::var_os("HOME").unwrap_or_default()).join(".config")
                })
                .join("rzsh")
        })
}
thread_local! {static CURRENT:RefCell<Option<Config>>=const{RefCell::new(None)};}
thread_local! {static COMPLETION_RULES_REVISION: Cell<u64> = const { Cell::new(0) };}
thread_local! {static SESSION:RefCell<BTreeMap<String, Option<Abbreviation>>>=const{RefCell::new(BTreeMap::new())};}

#[derive(Default, Serialize, Deserialize)]
#[serde(default, deny_unknown_fields)]
struct Saved {
    abbreviations: BTreeMap<String, Abbreviation>,
}
fn saved() -> Result<Saved, String> {
    match std::fs::read_to_string(config_dir().join("abbreviations.toml")) {
        Ok(text) => {
            let saved: Saved =
                toml::from_str(&text).map_err(|e| format!("abbreviations.toml: {e}"))?;
            Config {
                abbreviations: saved.abbreviations.clone(),
                ..Config::default()
            }
            .validate()?;
            Ok(saved)
        }
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(Saved::default()),
        Err(e) => Err(e.to_string()),
    }
}
fn persist(name: &str, rule: Option<Abbreviation>) -> Result<(), String> {
    use std::{
        fs,
        io::Write,
        os::unix::{fs::OpenOptionsExt, io::AsRawFd},
        time::{Duration, Instant},
    };
    let dir = config_dir();
    fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
    let lock = fs::OpenOptions::new()
        .write(true)
        .create(true)
        .truncate(false)
        .mode(0o600)
        .open(dir.join("abbreviations.lock"))
        .map_err(|e| e.to_string())?;
    let started = Instant::now();
    while unsafe { libc::flock(lock.as_raw_fd(), libc::LOCK_EX | libc::LOCK_NB) } != 0 {
        let e = std::io::Error::last_os_error();
        if e.kind() != std::io::ErrorKind::WouldBlock || started.elapsed() > Duration::from_secs(2)
        {
            return Err(format!("could not lock saved abbreviations: {e}"));
        }
        std::thread::sleep(Duration::from_millis(10));
    }
    // Read under the lock so another shell's entries cannot be overwritten.
    let mut data = saved()?;
    if let Some(rule) = rule {
        data.abbreviations.insert(name.into(), rule);
    } else {
        data.abbreviations
            .remove(name)
            .ok_or("unknown saved abbreviation")?;
    }
    let text = toml::to_string_pretty(&data).map_err(|e| e.to_string())?;
    let tmp = dir.join(format!(".abbreviations-{}", std::process::id()));
    let mut file = fs::OpenOptions::new()
        .write(true)
        .create_new(true)
        .mode(0o600)
        .open(&tmp)
        .map_err(|e| e.to_string())?;
    let result = file
        .write_all(text.as_bytes())
        .and_then(|_| file.sync_all())
        .and_then(|_| fs::rename(&tmp, dir.join("abbreviations.toml")));
    if result.is_err() {
        let _ = fs::remove_file(tmp);
    }
    result.map_err(|e| e.to_string())
}
pub fn current() -> Config {
    CURRENT.with(|slot| {
        let mut s = slot.borrow_mut();
        if s.is_none() {
            *s = Some(Config::load().unwrap_or_else(|e| {
                eprintln!("rzsh configuration: {e}");
                Config::default()
            }))
        }
        s.as_ref().unwrap().clone()
    })
}
pub(crate) fn inspect_config() -> Result<Config, String> {
    CURRENT
        .with(|slot| slot.borrow().clone())
        .map_or_else(Config::load, Ok)
}

pub fn completion_policy() -> (bool, bool, Vec<crate::providers::Provider>) {
    CURRENT
        .with(|slot| {
            slot.borrow().as_ref().map(|c| {
                (
                    c.completions,
                    c.completion_auto_insert,
                    c.disabled_completion_providers.clone(),
                )
            })
        })
        .unwrap_or_else(|| {
            let c = current();
            (
                c.completions,
                c.completion_auto_insert,
                c.disabled_completion_providers,
            )
        })
}

pub fn completion_rules_revision() -> u64 {
    COMPLETION_RULES_REVISION.with(Cell::get)
}

fn provider_help(c: &Config) -> String {
    let mut lines = vec![
        "Completion providers (effective state):".to_string(),
        format!(
            "  shell/files: {}",
            if c.completions {
                "enabled"
            } else {
                "disabled (completions=false)"
            }
        ),
    ];
    for provider in crate::providers::Provider::ALL {
        let state = if !c.completions {
            "disabled (completions=false)"
        } else if c.disabled_completion_providers.contains(&provider) {
            "disabled"
        } else {
            "enabled"
        };
        lines.push(format!("  {}: {state}", provider.name()));
    }
    lines.push(
        "Set disabled_completion_providers = [\"git\"] in config.toml to disable a provider."
            .into(),
    );
    lines.push("Git prompt discovery is separate from completion controls.".into());
    lines.push("Use prompt_modules (left) and prompt_right for directory, git or git_detailed, git_state, git_metrics, python, rust, rust_toolchain, package, nodejs, go, aws, aws_expiration, kubernetes, docker, jobs, sudo, shlvl, battery, os, time, root, ssh, status, duration.".into());
    lines.push(
        "Set [prompt_styles.NAME] color, background, symbol and format (e.g. \"{symbol} {value}\").".into(),
    );
    lines.push(format!(
        "Prompt worker timeout: {} ms (prompt_timeout_ms).",
        c.prompt_timeout_ms
    ));
    lines.push("Use [[completion_rules]] in config.toml for custom literal candidates.".into());
    lines.join("\n")
}

pub fn command(kind: i32, args: &[String]) -> Result<String, String> {
    if kind == 1 {
        return match args.first().map(String::as_str).unwrap_or("show") {
            "reload" => {
                let c = Config::load()?;
                let old = current();
                let rules_changed = c.completion_rules != old.completion_rules;
                if c.completions != old.completions
                    || c.disabled_completion_providers != old.disabled_completion_providers
                    || rules_changed
                {
                    crate::cache::clear();
                }
                if rules_changed {
                    COMPLETION_RULES_REVISION
                        .with(|revision| revision.set(revision.get().wrapping_add(1)));
                }
                CURRENT.with(|s| *s.borrow_mut() = Some(c));
                Ok("Configuration reloaded.".into())
            }
            "show" => toml::to_string_pretty(&current()).map_err(|e| e.to_string()),
            "protocol" => Ok(crate::protocol::VERSION.to_string()),
            "directories" => crate::recent_directories::command(&args[1..]),
            "bindings" => Ok(crate::actions::help(&current().keybindings)),
            "help" => Ok(format!(
                "{}\n\n{}\n\nRecent directories: record_directories={} (opt-in); recent-directory stages cd from an empty primary prompt.\nrzsh-config directories [list|clear] inspects/clears the separate path store.\n\nabbr add NAME EXPANSION [--anywhere]; abbr erase NAME; abbr list\nabbr save NAME; abbr remove-saved NAME\nUse {{{{cursor}}}} once in an abbreviation. Saved entries live in abbreviations.toml.\nPrecedence: config.toml < saved entries < init/session changes.\nrzsh-config show|reload|bindings|protocol|directories|help\nPicker keys: type to search, arrows/Tab to select, Enter to invoke, Escape to cancel.",
                crate::actions::help(&current().keybindings),
                provider_help(&current()),
                current().record_directories
            )),
            _ => Err("usage: rzsh-config show|reload|bindings|protocol|directories|help".into()),
        };
    }
    let mut c = current();
    let action = args.first().map(String::as_str).unwrap_or("list");
    let result = match action {
        "list" => toml::to_string_pretty(&c.abbreviations).map_err(|e| e.to_string())?,
        "show" if args.len() == 2 => {
            let r = c
                .abbreviations
                .get(&args[1])
                .ok_or("unknown abbreviation")?;
            toml::to_string(r).map_err(|e| e.to_string())?
        }
        "add" if args.len() == 3 || args.len() == 4 => {
            if args.len() == 4 && args[3] != "--anywhere" {
                return Err("expected --anywhere".into());
            }
            c.abbreviations.insert(
                args[1].clone(),
                Abbreviation {
                    expansion: args[2].clone(),
                    position: if args.len() == 4 {
                        "anywhere".into()
                    } else {
                        command_position()
                    },
                },
            );
            c.validate()?;
            SESSION.with(|s| {
                s.borrow_mut()
                    .insert(args[1].clone(), c.abbreviations.get(&args[1]).cloned());
            });
            String::new()
        }
        "erase" if args.len() == 2 => {
            c.abbreviations
                .remove(&args[1])
                .ok_or("unknown abbreviation")?;
            SESSION.with(|s| {
                s.borrow_mut().insert(args[1].clone(), None);
            });
            String::new()
        }
        "save" if args.len() == 2 => {
            let rule = c
                .abbreviations
                .get(&args[1])
                .ok_or("unknown abbreviation")?
                .clone();
            persist(&args[1], Some(rule))?;
            String::new()
        }
        "remove-saved" if args.len() == 2 => {
            Config::load()?;
            persist(&args[1], None)?;
            c = Config::load()?;
            String::new()
        }
        _ => {
            return Err(
                "usage: abbr add NAME EXPANSION [--anywhere] | erase NAME | save NAME | remove-saved NAME | show NAME | list"
                    .into(),
            );
        }
    };
    CURRENT.with(|s| *s.borrow_mut() = Some(c));
    Ok(result)
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn config_rejects_unknown_and_bad_marker() {
        assert!(toml::from_str::<Config>("suprise=true").is_err());
        assert_eq!(
            toml::from_str::<Config>("").unwrap().prompt,
            PromptPreset::Classic
        );
        assert_eq!(
            toml::from_str::<Config>("prompt='compact'").unwrap().prompt,
            PromptPreset::Compact
        );
        assert!(toml::from_str::<Config>("prompt='unknown'").is_err());
        let mut c = Config::default();
        c.abbreviations.insert(
            "g".into(),
            Abbreviation {
                expansion: "{{cursor}}{{cursor}}".into(),
                position: command_position(),
            },
        );
        assert!(c.validate().is_err());
        assert!(!Config::default().record_directories);
        assert!(toml::from_str::<Config>("record_directories='yes'").is_err());
    }

    #[test]
    fn provider_controls_validate_and_report_effective_state() {
        use crate::providers::Provider;
        for text in [
            "disabled_completion_providers=['gti']",
            "disabled_completion_providers=['Git']",
            "disabled_completion_providers=['files']",
            "disabled_completion_providers=true",
        ] {
            assert!(toml::from_str::<Config>(text).is_err(), "{text}");
        }
        let mut c: Config =
            toml::from_str("disabled_completion_providers=['git','cargo']").unwrap();
        c.validate().unwrap();
        assert!(provider_help(&c).contains("  git: disabled\n"));
        assert!(provider_help(&c).contains("  rustup: enabled\n"));
        assert!(provider_help(&c).contains("  shell/files: enabled\n"));
        c.disabled_completion_providers.push(Provider::Git);
        assert!(c.validate().is_err());
        c.completions = false;
        assert!(provider_help(&c).contains("  ssh: disabled (completions=false)\n"));
        assert!(Config::default().disabled_completion_providers.is_empty());
    }
}
