use serde::{Deserialize, Serialize};
use std::io::{self, Read, Write};
pub const VERSION: u32 = 1;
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
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Response {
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
