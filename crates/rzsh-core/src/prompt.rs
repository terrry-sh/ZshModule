//! One ordered set of slots per primary prompt. Only environment and shell
//! snapshots are read inline; each probe has its own killable worker group.
mod probes;
mod style;
use crate::{
    config::Config,
    protocol::{self, Outcome, Request},
    shell::{Host, Value},
    terminal::visible,
    worker::{Client, capture_bounded},
};
use serde::{Deserialize, Serialize};
use std::{
    env, fs,
    io::Read,
    os::unix::ffi::OsStrExt,
    path::{Path, PathBuf},
    process::Command,
    time::Duration,
};
pub use style::{Header, Style};

#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Module {
    Directory,
    Git,
    GitDetailed,
    GitState,
    GitMetrics,
    Python,
    Rust,
    RustToolchain,
    Package,
    Nodejs,
    Go,
    Aws,
    AwsExpiration,
    Kubernetes,
    #[serde(alias = "docker_context")]
    Docker,
    Jobs,
    Sudo,
    #[serde(alias = "shell_level")]
    Shlvl,
    Battery,
    Os,
    Time,
    Root,
    Ssh,
    Status,
    Duration,
}

pub(crate) const DEFAULT_MODULES: &[Module] = &[
    Module::Directory,
    Module::Git,
    Module::Root,
    Module::Ssh,
    Module::Status,
    Module::Duration,
];

pub(crate) fn validate(cfg: &Config) -> Result<(), String> {
    let modules = [&cfg.prompt_modules[..], &cfg.prompt_right[..]].concat();
    if !(1..=5000).contains(&cfg.prompt_timeout_ms) {
        return Err("prompt_timeout_ms must be between 1 and 5000".into());
    }
    if cfg
        .prompt_marker
        .as_deref()
        .is_some_and(|s| s.is_empty() || !style::literal(s, 64))
    {
        return Err("prompt_marker must be 1–64 bytes without control characters".into());
    }
    for (module, style) in &cfg.prompt_styles {
        if !style.validate() {
            return Err(format!(
                "invalid prompt style for {module:?}: check color, background, symbol and format"
            ));
        }
    }
    if cfg
        .prompt_marker_color
        .as_deref()
        .is_some_and(|c| style::color(c, false).is_none())
    {
        return Err("invalid prompt_marker_color".into());
    }
    if cfg
        .aws_profile_aliases
        .values()
        .chain(cfg.aws_region_aliases.values())
        .any(|s| s.is_empty() || !style::literal(s, 128))
    {
        return Err("AWS aliases must be 1–128 bytes without control characters".into());
    }
    for (i, module) in modules.iter().enumerate() {
        if modules[..i].contains(module) {
            return Err(format!("duplicate prompt module: {module:?}"));
        }
    }
    if modules.contains(&Module::Git) && modules.contains(&Module::GitDetailed) {
        return Err("choose either git or git_detailed in prompt_modules".into());
    }
    Ok(())
}

// Both ends of the protocol use this table. No user-supplied command strings,
// editor draft, completion rules or symbol lists go into prompt requests.
type Fetch = fn(&Path) -> String;
const PROBES: &[(Module, &str, Fetch)] = &[
    (Module::Git, "git", |cwd| git(cwd, false)),
    (Module::GitDetailed, "git-detailed", |cwd| git(cwd, true)),
    (Module::GitState, "prompt-git-state", probes::git_state),
    (
        Module::GitMetrics,
        "prompt-git-metrics",
        probes::git_metrics,
    ),
    (Module::Python, "prompt-python", python),
    (Module::Rust, "prompt-rust", rust),
    (
        Module::RustToolchain,
        "prompt-rust-toolchain",
        probes::toolchain,
    ),
    (Module::Package, "prompt-package", probes::package),
    (Module::Nodejs, "prompt-nodejs", nodejs),
    (Module::Go, "prompt-go", go),
    (Module::Aws, "prompt-aws", aws_config),
    (Module::Kubernetes, "prompt-kubernetes", probes::kubernetes),
    (Module::Docker, "prompt-docker", probes::docker),
    (Module::Sudo, "prompt-sudo", probes::sudo),
    (Module::Battery, "prompt-battery", probes::battery),
];

pub(crate) fn probe(kind: &str) -> Option<Fetch> {
    PROBES.iter().find(|p| p.1 == kind).map(|p| p.2)
}

struct Job {
    slot: usize,
    kind: &'static str,
    client: Client,
}

#[derive(Default)]
pub(crate) struct Prompt {
    pub header: Header,
    pub right: Header,
    pub marker_color: Option<String>,
    pub cwd: Vec<u8>,
    slots: Vec<String>,
    jobs: Vec<Job>,
    timeout: Duration,
    last_tick: Option<libc::time_t>,
    expiration: Option<libc::time_t>,
}

impl Prompt {
    pub fn new(cfg: &Config, cwd: &[u8], home: &[u8], status: i32, duration: f64) -> Self {
        let mut prompt = Self {
            marker_color: cfg
                .prompt_marker_color
                .as_deref()
                .and_then(|c| style::color(c, false))
                .map(|c| format!("\x1b[1m{c}")),
            cwd: cwd.to_vec(),
            timeout: Duration::from_millis(cfg.prompt_timeout_ms),
            ..Self::default()
        };
        for (slot, &module) in cfg
            .prompt_modules
            .iter()
            .chain(&cfg.prompt_right)
            .enumerate()
        {
            let mut fetch = true;
            let text = match module {
                Module::Directory => {
                    if !home.is_empty() && (cwd == home || cwd.starts_with(&[home, b"/"].concat()))
                    {
                        format!("~{}", visible(&cwd[home.len()..]))
                    } else {
                        visible(cwd)
                    }
                }
                Module::Root if unsafe { libc::geteuid() } == 0 => "root".into(),
                Module::Ssh if env::var_os("SSH_CONNECTION").is_some() => "ssh".into(),
                Module::Status if status != 0 => format!("exit {status}"),
                Module::Duration if duration >= 1.0 => format!("{duration:.1}s"),
                Module::Shlvl => env::var("SHLVL")
                    .ok()
                    .and_then(|s| s.parse::<u32>().ok())
                    .map_or_else(String::new, |n| format!("lvl {n}")),
                Module::Os => match env::consts::OS {
                    "macos" => "macOS",
                    "linux" => "Linux",
                    name => name,
                }
                .into(),
                Module::Time | Module::Jobs => {
                    prompt.last_tick = Some(0);
                    String::new()
                }
                Module::AwsExpiration => {
                    prompt.expiration = first_env(&[
                        "AWS_CREDENTIAL_EXPIRATION",
                        "AWS_SESSION_EXPIRATION",
                        "AWSUME_EXPIRATION",
                    ])
                    .and_then(|s| probes::expiration(&s));
                    if prompt.expiration.is_some() {
                        prompt.last_tick = Some(0);
                    }
                    String::new()
                }
                Module::Docker if first_env(&["DOCKER_CONTEXT", "DOCKER_HOST"]).is_some() => {
                    fetch = false;
                    format!(
                        "docker {}",
                        first_env(&["DOCKER_CONTEXT"]).unwrap_or_else(|| "host".into())
                    )
                }
                Module::Python => python_label(""),
                Module::Aws => {
                    let profile = aws_profile();
                    let region = first_env(&["AWS_REGION", "AWS_DEFAULT_REGION"]);
                    fetch = profile.is_some() && region.is_none();
                    aws_label(cfg, profile.as_deref(), region.as_deref())
                }
                _ => String::new(),
            };
            prompt.slots.push(text);
            if fetch && let Some(&(_, kind, _)) = PROBES.iter().find(|p| p.0 == module) {
                prompt.jobs.push(Job {
                    slot,
                    kind,
                    client: Client::default(),
                });
            }
        }
        prompt.compose(cfg);
        prompt
    }

    fn compose(&mut self, cfg: &Config) {
        self.header = Header::default();
        self.right = Header::default();
        for (index, (&module, text)) in cfg
            .prompt_modules
            .iter()
            .chain(&cfg.prompt_right)
            .zip(&self.slots)
            .enumerate()
        {
            let side = if index < cfg.prompt_modules.len() {
                &mut self.header
            } else {
                &mut self.right
            };
            side.push(module, text, cfg.prompt_styles.get(&module));
        }
    }

    pub fn tick(&mut self, cfg: &Config, host: &impl Host) -> bool {
        let Some(last) = &mut self.last_tick else {
            return false;
        };
        let now = unsafe { libc::time(std::ptr::null_mut()) };
        if now == *last {
            return false;
        }
        *last = now;
        let mut changed = false;
        for (&module, slot) in cfg
            .prompt_modules
            .iter()
            .chain(&cfg.prompt_right)
            .zip(&mut self.slots)
        {
            let label = match module {
                Module::Time => probes::clock(now),
                Module::AwsExpiration => self
                    .expiration
                    .map_or_else(String::new, |end| probes::remaining(end - now)),
                Module::Jobs => {
                    let count = host.value(Value::Jobs, 0);
                    if count.is_empty() {
                        String::new()
                    } else {
                        format!("jobs {}", visible(&count))
                    }
                }
                _ => continue,
            };
            if *slot != label {
                *slot = label;
                changed = true;
            }
        }
        if changed {
            self.compose(cfg);
        }
        changed
    }

    /// Called after the first paint. Drop each client as soon as it finishes;
    /// dropping the prompt also cancels all remaining probes on submit/cancel.
    pub fn poll(&mut self, cfg: &Config) -> bool {
        let mut changed = false;
        self.jobs.retain_mut(|job| {
            if !job.client.busy() {
                let request = Request {
                    version: protocol::VERSION,
                    id: job.slot as u64 + 1,
                    kind: job.kind.into(),
                    cwd: self.cwd.clone(),
                    line: vec![],
                    cursor: 0,
                    commands: vec![],
                    variables: vec![],
                    path: vec![],
                    home: vec![],
                    disabled_completion_providers: vec![],
                    completion_rules: vec![],
                };
                if job.client.request(&request).is_err() {
                    return false;
                }
            }
            let Some(reply) = job.client.poll_with_timeout(self.timeout) else {
                return true;
            };
            if reply.outcome == Outcome::Success
                && reply.error.is_none()
                && reply.candidates.is_empty()
                && (1..=4096).contains(&reply.text.len())
            {
                let text = if job.kind == "prompt-aws" {
                    aws_label(cfg, aws_profile().as_deref(), Some(&reply.text))
                } else {
                    visible(reply.text.as_bytes())
                };
                if self.slots[job.slot] != text {
                    self.slots[job.slot] = text;
                    changed = true;
                }
            }
            false
        });
        if changed {
            self.compose(cfg);
        }
        changed
    }
}

fn git(cwd: &Path, detailed: bool) -> String {
    let mut command = Command::new("git");
    command
        .args(["status", "--porcelain=v2", "--branch"])
        .arg(if detailed {
            "--untracked-files=normal"
        } else {
            "--untracked-files=no"
        })
        .env("GIT_OPTIONAL_LOCKS", "0")
        .env("GIT_TERMINAL_PROMPT", "0")
        .current_dir(cwd);
    if detailed {
        command.arg("--show-stash");
    }
    let output = capture_bounded(&mut command, protocol::MAX_FRAME - 1).unwrap_or_default();
    git_label(&String::from_utf8_lossy(&output), detailed)
}

fn git_label(text: &str, detailed: bool) -> String {
    let (mut branch, mut oid, mut divergence) = ("", "", "");
    let (mut staged, mut modified, mut untracked, mut conflicts) = (0, 0, 0, 0);
    let mut stash = 0;
    for line in text.lines() {
        if let Some(head) = line.strip_prefix("# branch.head ") {
            branch = head;
        } else if let Some(commit) = line.strip_prefix("# branch.oid ") {
            oid = commit;
        } else if let Some(count) = line.strip_prefix("# stash ") {
            stash = count.parse::<u32>().unwrap_or_default();
        } else if let Some(ab) = line.strip_prefix("# branch.ab ") {
            if ab != "+0 -0" {
                divergence = ab;
            }
        } else {
            match line.as_bytes() {
                [b'1' | b'2', b' ', x, y, ..] => {
                    staged += i32::from(*x != b'.');
                    modified += i32::from(*y != b'.');
                }
                [b'u', b' ', ..] => conflicts += 1,
                [b'?', b' ', ..] => untracked += 1,
                _ => {}
            }
        }
    }
    if branch.is_empty() {
        return String::new();
    }
    let mut label = if detailed
        && branch == "(detached)"
        && oid.bytes().all(|b| b.is_ascii_hexdigit())
        && oid.len() >= 7
    {
        format!("@{}", &oid[..7])
    } else {
        branch.to_owned()
    };
    if detailed {
        for (symbol, count) in [
            ("+", staged),
            ("~", modified),
            ("?", untracked),
            ("!", conflicts),
        ] {
            if count > 0 {
                label.push_str(&format!(" {symbol}{count}"));
            }
        }
        if stash > 0 {
            label.push_str(&format!(" stash:{stash}"));
        }
    } else if staged + modified + conflicts > 0 {
        label.push_str(" *");
    }
    if !divergence.is_empty() {
        if detailed {
            label.push_str(&format!(" [{divergence}]"));
        } else {
            label.push_str(&format!(" {divergence}"));
        }
    }
    label
}

fn first_env(keys: &[&str]) -> Option<String> {
    keys.iter().find_map(|k| {
        env::var(k)
            .ok()
            .filter(|v| !v.is_empty() && v.len() <= 1024)
            .map(|s| visible(s.as_bytes()))
    })
}

fn aws_profile() -> Option<String> {
    first_env(&[
        "AWS_PROFILE",
        "AWS_DEFAULT_PROFILE",
        "AWS_VAULT",
        "AWS_SSO_PROFILE",
        "AWSUME_PROFILE",
        "AWSU_PROFILE",
    ])
}

fn aws_label(cfg: &Config, profile: Option<&str>, region: Option<&str>) -> String {
    let profile = profile.map(|s| cfg.aws_profile_aliases.get(s).map_or(s, String::as_str));
    let region = region.map(|s| cfg.aws_region_aliases.get(s).map_or(s, String::as_str));
    let label = match (profile, region) {
        (Some(p), Some(r)) => format!("aws {p}@{r}"),
        (Some(value), None) | (None, Some(value)) => format!("aws {value}"),
        _ => return String::new(),
    };
    visible(label.as_bytes())
}

fn aws_config(cwd: &Path) -> String {
    let Some(profile) = aws_profile() else {
        return String::new();
    };
    let path = env::var_os("AWS_CONFIG_FILE")
        .map(PathBuf::from)
        .or_else(|| env::var_os("HOME").map(|home| Path::new(&home).join(".aws/config")));
    let Some(mut file) = path.and_then(|p| fs::File::open(cwd.join(p)).ok()) else {
        return String::new();
    };
    let mut text = String::new();
    if (&mut file).take(65537).read_to_string(&mut text).is_err() || text.len() > 65536 {
        return String::new();
    }
    aws_region(&text, &profile).unwrap_or_default().to_owned()
}

fn aws_region<'a>(text: &'a str, profile: &str) -> Option<&'a str> {
    let section = if profile == "default" {
        "[default]".into()
    } else {
        format!("[profile {profile}]")
    };
    let mut selected = false;
    for line in text.lines().map(str::trim) {
        if line.starts_with('[') {
            selected = line == section;
        } else if selected
            && let Some((key, value)) = line.split_once('=')
            && key.trim() == "region"
            && !value.trim().is_empty()
            && value
                .trim()
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || b == b'-')
        {
            return Some(value.trim());
        }
    }
    None
}

fn project(cwd: &Path, files: &[&str], extensions: &[&str]) -> bool {
    files.iter().any(|file| cwd.join(file).is_file())
        || fs::read_dir(cwd).is_ok_and(|entries| {
            entries.take(512).flatten().any(|entry| {
                Path::new(&entry.file_name())
                    .extension()
                    .is_some_and(|ext| extensions.iter().any(|e| ext.as_bytes() == e.as_bytes()))
                    && entry.file_type().is_ok_and(|t| t.is_file())
            })
        })
}

fn version(cwd: &Path, program: &str, arg: &str, prefix: &str) -> Option<String> {
    let mut command = Command::new(program);
    command.current_dir(cwd).arg(arg);
    match program {
        "rustc" => {
            command.env("RUSTUP_AUTO_INSTALL", "0");
        }
        "go" => {
            command.env("GOTOOLCHAIN", "local");
        }
        _ => {}
    }
    let output = capture_bounded(&mut command, 4096).ok()?;
    let v = std::str::from_utf8(&output)
        .ok()?
        .strip_prefix(prefix)?
        .split_whitespace()
        .next()?;
    (v.len() <= 64
        && v.as_bytes()[0].is_ascii_digit()
        && v.bytes()
            .all(|c| c.is_ascii_alphanumeric() || b".-+".contains(&c)))
    .then(|| v.to_owned())
}

fn python_label(version: &str) -> String {
    let active = first_env(&["VIRTUAL_ENV", "CONDA_DEFAULT_ENV", "PYENV_VERSION"]);
    let name = active.as_deref().and_then(|s| {
        let path = Path::new(s);
        let name = path.file_name()?;
        if name == ".venv" || name == "venv" {
            path.parent().and_then(Path::file_name).or(Some(name))
        } else {
            Some(name)
        }
    });
    let mut text = String::new();
    if !version.is_empty() {
        text = format!("py {version}");
    }
    if let Some(name) = name {
        if text.is_empty() {
            text.push_str("py");
        }
        text.push_str(&format!(" ({})", visible(name.as_bytes())));
    }
    text
}

fn python(cwd: &Path) -> String {
    if python_label("").is_empty()
        && !project(
            cwd,
            &[
                ".python-version",
                "pyproject.toml",
                "requirements.txt",
                "Pipfile",
                "setup.py",
                "tox.ini",
                "uv.lock",
            ],
            &["py", "ipynb"],
        )
    {
        return String::new();
    }
    ["python", "python3"]
        .into_iter()
        .find_map(|bin| version(cwd, bin, "--version", "Python "))
        .map_or_else(String::new, |v| python_label(&v))
}

fn rust(cwd: &Path) -> String {
    if !project(
        cwd,
        &["Cargo.toml", "rust-toolchain", "rust-toolchain.toml"],
        &["rs"],
    ) {
        return String::new();
    }
    version(cwd, "rustc", "--version", "rustc ").map_or_else(String::new, |v| format!("rust {v}"))
}

fn nodejs(cwd: &Path) -> String {
    if !project(
        cwd,
        &["package.json", ".nvmrc", ".node-version"],
        &["js", "ts", "mjs", "cjs"],
    ) {
        return String::new();
    }
    version(cwd, "node", "--version", "v").map_or_else(String::new, |v| format!("node {v}"))
}

fn go(cwd: &Path) -> String {
    if !project(cwd, &["go.mod", "go.work"], &["go"]) {
        return String::new();
    }
    version(cwd, "go", "version", "go version go").map_or_else(String::new, |v| format!("go {v}"))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn ordered_header_and_validated_config() {
        let cfg: Config = toml::from_str(
            "prompt_modules = ['duration', 'directory', 'status']\nprompt_timeout_ms = 500",
        )
        .unwrap();
        cfg.validate().unwrap();
        let prompt = Prompt::new(&cfg, b"/home/me/project", b"/home/me", 1, 1.25);
        assert_eq!(prompt.header.text, "1.2s  ~/project  exit 1");
        assert!(prompt.jobs.is_empty());
        assert_eq!(
            Prompt::new(&cfg, b"/home/me2", b"/home/me", 0, 0.9)
                .header
                .text,
            "/home/me2"
        );
        assert!(toml::from_str::<Config>("prompt_modules = ['gti']").is_err());
        for settings in [
            "prompt_modules = ['git', 'git_detailed']",
            "prompt_modules = ['aws', 'aws']",
            "prompt_timeout_ms = 0",
            "prompt_timeout_ms = 5001",
        ] {
            assert!(
                toml::from_str::<Config>(settings)
                    .unwrap()
                    .validate()
                    .is_err()
            );
        }
    }

    #[test]
    fn style_config_round_trip_and_literal_replacement() {
        let cfg: Config = toml::from_str(
            r##"
prompt_modules = ["directory"]
prompt_right = ["status"]
prompt_marker_color = "cyan"
[prompt_styles.directory]
color = "#fea500"
background = "#203040"
symbol = "◆"
format = "[{symbol} {value}]"
[prompt_styles.status]
symbol = "!"
"##,
        )
        .unwrap();
        cfg.validate().unwrap();
        let text = toml::to_string_pretty(&cfg).unwrap();
        let cfg: Config = toml::from_str(&text).unwrap();
        let prompt = Prompt::new(&cfg, b"/{symbol}", b"", 7, 0.0);
        assert_eq!(prompt.header.text, "[◆ /{symbol}]");
        assert_eq!(prompt.right.text, "! 7");
        assert_eq!(prompt.marker_color.as_deref(), Some("\x1b[1m\x1b[36m"));
        assert_eq!(prompt.header.paint("…bol}]", ""), "…bol}]");
        assert!(
            prompt
                .header
                .paint("…bol}]", "\x1b[1m")
                .contains("\x1b[38;2;254;165;0m\x1b[48;2;32;48;64mbol}]\x1b[0m")
        );
        for text in [
            "prompt_right=['git']",
            "[prompt_styles.git]\ncolor='oops'",
            "[prompt_styles.git]\nbackground='#ffee'",
            "prompt_marker_color='not-a-color'",
            "[prompt_styles.aws]\nformat='{unknown}'",
            "prompt_marker=\"\\u001b[2J\"",
        ] {
            assert!(toml::from_str::<Config>(text).unwrap().validate().is_err());
        }
    }

    #[test]
    fn git_preserves_summary_and_counts_both_sides_of_index() {
        let records = "# branch.head topic\n# branch.ab +2 -3\n1 MM file\n2 R. rename\nu UU conflict\n? new\n";
        assert_eq!(git_label(records, false), "topic * +2 -3");
        assert_eq!(git_label(records, true), "topic +2 ~1 ?1 !1 [+2 -3]");
        assert_eq!(
            git_label("# branch.head main\n# branch.ab +0 -0\n", true),
            "main"
        );
        assert_eq!(
            git_label("# branch.oid 0123456789\n# branch.head (detached)\n", true),
            "@0123456"
        );
        assert!(git_label("", true).is_empty());
    }

    #[test]
    fn aws_region_is_scoped_to_exact_profile() {
        let config = "[default]\nregion=us-east-1\n[profile qa]\ncredential_process = secret\n[profile qa2]\nregion = eu-west-1\n";
        assert_eq!(aws_region(config, "default"), Some("us-east-1"));
        assert_eq!(aws_region(config, "qa"), None);
        assert_eq!(aws_region(config, "qa2"), Some("eu-west-1"));
        assert_eq!(
            aws_region("[profile qa]\nregion = us-east-1\x1b[0m", "qa"),
            None
        );
    }
}
