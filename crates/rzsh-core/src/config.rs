use serde::{Deserialize, Serialize};
use std::{cell::RefCell, collections::BTreeMap, path::PathBuf};
#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(default, deny_unknown_fields)]
pub struct Config {
    pub theme: String,
    pub ascii: bool,
    pub suggestions: bool,
    pub highlighting: bool,
    pub completions: bool,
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
            ascii: false,
            suggestions: true,
            highlighting: true,
            completions: true,
            abbreviations: BTreeMap::new(),
            keybindings: BTreeMap::new(),
        }
    }
}
impl Config {
    pub fn validate(&self) -> Result<(), String> {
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
        for (key, action) in &self.keybindings {
            if !["ctrl-r", "ctrl-f", "ctrl-e", "alt-f", "alt-e", "tab"].contains(&key.as_str()) {
                return Err(format!("unsupported binding: {key}"));
            }
            if ![
                "history-search",
                "accept-suggestion",
                "accept-word",
                "external-editor",
                "complete",
                "end-of-line",
            ]
            .contains(&action.as_str())
            {
                return Err(format!("unknown action: {action}"));
            }
        }
        Ok(())
    }
    pub fn load() -> Result<Self, String> {
        let path = config_dir().join("config.toml");
        match std::fs::read_to_string(&path) {
            Ok(text) => {
                let c: Self = toml::from_str(&text).map_err(|e| e.to_string())?;
                c.validate()?;
                Ok(c)
            }
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(Self::default()),
            Err(e) => Err(e.to_string()),
        }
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
pub fn command(kind: i32, args: &[String]) -> Result<String, String> {
    if kind == 1 {
        return match args.first().map(String::as_str).unwrap_or("show"){
            "reload"=>{let c=Config::load()?;CURRENT.with(|s|*s.borrow_mut()=Some(c));Ok("Configuration reloaded.".into())},
            "show"=>toml::to_string_pretty(&current()).map_err(|e|e.to_string()),
            "help"=>Ok("Fish-style editing: Tab completion, Ctrl-R history, Right/Ctrl-F accept suggestion, Alt-F accept word, Ctrl-Space literal space, Ctrl-_ undo, Alt-/ redo, Alt-Enter newline, Alt-E external editor.\nabbr add NAME EXPANSION [--anywhere]; abbr erase NAME; abbr list\nUse {{cursor}} once in an abbreviation. Save definitions explicitly in config.toml.\nrzsh-config show|reload|help".into()),
            _=>Err("usage: rzsh-config show|reload|help".into())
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
            String::new()
        }
        "erase" if args.len() == 2 => {
            c.abbreviations
                .remove(&args[1])
                .ok_or("unknown abbreviation")?;
            String::new()
        }
        _ => {
            return Err(
                "usage: abbr add NAME EXPANSION [--anywhere] | erase NAME | show NAME | list"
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
        let mut c = Config::default();
        c.abbreviations.insert(
            "g".into(),
            Abbreviation {
                expansion: "{{cursor}}{{cursor}}".into(),
                position: command_position(),
            },
        );
        assert!(c.validate().is_err());
    }
}
