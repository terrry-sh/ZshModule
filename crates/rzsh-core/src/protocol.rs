use serde::{Deserialize, Serialize};
use std::io::{self, Read, Write};
pub const VERSION: u32 = 2;
pub const MAX_FRAME: usize = 2 * 1024 * 1024;
#[derive(Clone, Debug, Serialize, Deserialize)]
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
