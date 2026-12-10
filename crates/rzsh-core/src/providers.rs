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
}

impl Provider {
    pub const ALL: [Self; 6] = [
        Self::Git,
        Self::Cargo,
        Self::Rustup,
        Self::Brew,
        Self::Ssh,
        Self::Docker,
    ];

    pub fn name(self) -> &'static str {
        match self {
            Self::Git => "git",
            Self::Cargo => "cargo",
            Self::Rustup => "rustup",
            Self::Brew => "brew",
            Self::Ssh => "ssh",
            Self::Docker => "docker",
        }
    }

    pub fn for_command(command: &[u8]) -> Option<Self> {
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
