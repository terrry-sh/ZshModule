use serde::{Deserialize, Serialize};
use std::io::{self, Read, Write};
pub const VERSION: u32 = 3;
pub const MAX_FRAME: usize = 2 * 1024 * 1024;
#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Request {
    pub version: u32,
    pub id: u64,
    pub kind: String,
    pub cwd: Vec<u8>,
    pub line: Vec<u8>,
    pub cursor: usize,
    pub commands: Vec<Vec<u8>>,
    pub variables: Vec<Vec<u8>>,
    pub path: Vec<u8>,
    pub home: Vec<u8>,
    pub disabled_completion_providers: Vec<crate::providers::Provider>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub completion_rules: Vec<crate::completion_rules::CompletionRule>,
}
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Candidate {
    pub start: usize,
    pub end: usize,
    pub insert: Vec<u8>,
    pub label: String,
    pub description: String,
    pub kind: String,
}
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Stage {
    Preliminary,
    Final,
}
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Outcome {
    #[default]
    Success,
    NoMatches,
    ToolUnavailable,
    ProviderFailure,
    InvalidData,
    Timeout,
    ProtocolMismatch,
}
impl Outcome {
    pub fn cacheable(self) -> bool {
        matches!(self, Self::Success | Self::NoMatches)
    }
    pub fn notice(self, has_candidates: bool) -> &'static str {
        match self {
            Self::Success => "",
            Self::NoMatches if has_candidates => "No provider matches; local candidates available",
            Self::NoMatches => "No completions; use complete-refresh to retry",
            Self::ToolUnavailable => {
                "Completion tool unavailable; check PATH, then complete-refresh"
            }
            Self::ProviderFailure => {
                "Provider unavailable or failed; check context, then complete-refresh"
            }
            Self::InvalidData => "Invalid provider data; use complete-refresh to retry",
            Self::Timeout => "provider timed out; use complete-refresh to retry",
            Self::ProtocolMismatch => {
                "Worker protocol mismatch; rebuild the matching module and worker"
            }
        }
    }
}
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Response {
    pub stage: Stage,
    pub outcome: Outcome,
    pub version: u32,
    pub id: u64,
    pub candidates: Vec<Candidate>,
    pub text: String,
    pub error: Option<String>,
}
/// Inspect version before deserializing changed request fields. Old clients get
/// a mismatch frame, never an implicitly enabled provider policy.
pub fn decode_request(value: serde_json::Value) -> Result<Request, Response> {
    let id = value["id"].as_u64().unwrap_or(0);
    let outcome = if value["version"].as_u64() != Some(VERSION as u64) {
        Outcome::ProtocolMismatch
    } else {
        match serde_json::from_value::<Request>(value) {
            Ok(request)
                if crate::providers::Provider::validate_disabled(
                    &request.disabled_completion_providers,
                )
                .is_ok()
                    && crate::completion_rules::validate(&request.completion_rules).is_ok() =>
            {
                return Ok(request);
            }
            _ => Outcome::InvalidData,
        }
    };
    Err(Response {
        stage: Stage::Final,
        outcome,
        version: VERSION,
        id,
        candidates: vec![],
        text: String::new(),
        error: None,
    })
}

pub fn read_request(reader: &mut impl Read) -> io::Result<Result<Request, Response>> {
    read::<serde_json::Value>(reader).map(decode_request)
}

pub fn encode<T: Serialize>(v: &T) -> io::Result<Vec<u8>> {
    let b = serde_json::to_vec(v)?;
    if b.len() > MAX_FRAME {
        return Err(io::Error::other("frame too large"));
    }
    let mut frame = (b.len() as u32).to_be_bytes().to_vec();
    frame.extend(b);
    Ok(frame)
}
pub fn read<T: serde::de::DeserializeOwned>(r: &mut impl Read) -> io::Result<T> {
    let mut size = [0; 4];
    r.read_exact(&mut size)?;
    let len = u32::from_be_bytes(size) as usize;
    if len > MAX_FRAME {
        return Err(io::Error::other("frame too large"));
    }
    let mut b = vec![0; len];
    r.read_exact(&mut b)?;
    Ok(serde_json::from_slice(&b)?)
}
pub fn write<T: Serialize>(w: &mut impl Write, v: &T) -> io::Result<()> {
    w.write_all(&encode(v)?)?;
    w.flush()
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn version_and_policy_are_validated_before_discovery() {
        let request = serde_json::json!({
            "version": VERSION, "id": 7, "kind": "complete", "cwd": [],
            "line": [], "cursor": 0, "commands": [], "variables": [],
            "path": [], "home": [], "disabled_completion_providers": ["git"]
        });
        assert!(decode_request(request.clone()).is_ok());
        for policy in [
            serde_json::json!(["gti"]),
            serde_json::json!(["git", "git"]),
        ] {
            let mut invalid = request.clone();
            invalid["disabled_completion_providers"] = policy;
            let response = decode_request(invalid).unwrap_err();
            assert_eq!(response.id, 7);
            assert_eq!(response.outcome, Outcome::InvalidData);
        }
        let mut rules = request.clone();
        rules["completion_rules"] = serde_json::json!([
            {"command": "deployctl", "after": ["deploy", "--target"], "value": "staging blue"}
        ]);
        assert!(decode_request(rules.clone()).is_ok());
        rules["completion_rules"][0]["value"] = "bad\u{0}value".into();
        assert_eq!(
            decode_request(rules).unwrap_err().outcome,
            Outcome::InvalidData
        );
        let mut rules = request.clone();
        rules["completion_rules"] = serde_json::json!([
            {"command": "deployctl", "option": "--dry-run"},
            {"command": "deployctl", "option": "-t", "value": "staging"}
        ]);
        assert!(decode_request(rules.clone()).is_ok());
        for invalid_name in ["--", "--target=staging", "-tt", "--space here"] {
            let mut invalid = rules.clone();
            invalid["completion_rules"][0]["option"] = invalid_name.into();
            assert_eq!(
                decode_request(invalid).unwrap_err().outcome,
                Outcome::InvalidData
            );
        }
        let mut missing = request;
        missing
            .as_object_mut()
            .unwrap()
            .remove("disabled_completion_providers");
        assert_eq!(
            decode_request(missing.clone()).unwrap_err().outcome,
            Outcome::InvalidData
        );
        for version in [1, 2, VERSION + 1] {
            missing["version"] = version.into();
            assert_eq!(
                decode_request(missing.clone()).unwrap_err().outcome,
                Outcome::ProtocolMismatch
            );
        }
    }
}
