//! Fixed built-in completion providers, shared by config and worker requests.
use serde::{Deserialize, Serialize};

#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Provider {
    Git,
    Cargo,
    Rustup,
    Brew,
    Ssh,
    Docker,
    Npm,
    Make,
    Cmake,
    Rg,
    Go,
    Curl,
    Tar,
    Jq,
    Kubectl,
    Python,
    Rustc,
    Grep,
    Uv,
    Pytest,
    Find,
    Rsync,
}

impl Provider {
    pub const ALL: [Self; 22] = [
        Self::Git,
        Self::Cargo,
        Self::Rustup,
        Self::Brew,
        Self::Ssh,
        Self::Docker,
        Self::Npm,
        Self::Make,
        Self::Cmake,
        Self::Rg,
        Self::Go,
        Self::Curl,
        Self::Tar,
        Self::Jq,
        Self::Kubectl,
        Self::Python,
        Self::Rustc,
        Self::Grep,
        Self::Uv,
        Self::Pytest,
        Self::Find,
        Self::Rsync,
    ];

    pub fn name(self) -> &'static str {
        match self {
            Self::Git => "git",
            Self::Cargo => "cargo",
            Self::Rustup => "rustup",
            Self::Brew => "brew",
            Self::Ssh => "ssh",
            Self::Docker => "docker",
            Self::Npm => "npm",
            Self::Make => "make",
            Self::Cmake => "cmake",
            Self::Rg => "rg",
            Self::Go => "go",
            Self::Curl => "curl",
            Self::Tar => "tar",
            Self::Jq => "jq",
            Self::Kubectl => "kubectl",
            Self::Python => "python",
            Self::Rustc => "rustc",
            Self::Grep => "grep",
            Self::Uv => "uv",
            Self::Pytest => "pytest",
            Self::Find => "find",
            Self::Rsync => "rsync",
        }
    }

    pub fn for_command(command: &[u8]) -> Option<Self> {
        if command == b"python3" {
            return Some(Self::Python);
        }
        Self::ALL
            .into_iter()
            .find(|provider| provider.name().as_bytes() == command)
    }

    pub fn validate_disabled(disabled: &[Self]) -> Result<(), String> {
        let mut seen = std::collections::BTreeSet::new();
        for provider in disabled {
            if !seen.insert(provider) {
                return Err(format!(
                    "duplicate disabled completion provider: {}",
                    provider.name()
                ));
            }
        }
        Ok(())
    }
}
