//! Directory affinity metadata. Zsh remains the only source of command history.
use serde::{Deserialize, Serialize};
use std::{
    collections::hash_map::DefaultHasher,
    fs,
    hash::{Hash, Hasher},
    io::{Read, Write},
    os::unix::{fs::OpenOptionsExt, io::AsRawFd},
    path::PathBuf,
};
#[derive(Serialize, Deserialize)]
struct Entry {
    signature: u64,
    cwd: Vec<u8>,
}
pub(crate) fn signature(bytes: &[u8]) -> u64 {
    let mut h = DefaultHasher::new();
    bytes.hash(&mut h);
    h.finish()
}
fn state() -> Option<PathBuf> {
    std::env::var_os("RZSH_STATE_DIR").map(PathBuf::from)
}
fn entries(path: &std::path::Path) -> Vec<Entry> {
    let Ok(file) = fs::File::open(path) else {
        return vec![];
    };
    let mut bytes = vec![];
    if file.take(1024 * 1024).read_to_end(&mut bytes).is_err() {
        return vec![];
    }
    serde_json::from_slice(&bytes).unwrap_or_default()
}
pub fn rank(history: &mut [Vec<u8>], cwd: &[u8]) {
    let matching = affinity(cwd);
    history.sort_by_cached_key(|line| !matching.contains(&signature(line)));
}
pub(crate) fn affinity(cwd: &[u8]) -> std::collections::HashSet<u64> {
    let Some(dir) = state() else {
        return Default::default();
    };
    entries(&dir.join("history-context.json"))
        .into_iter()
        .filter(|e| e.cwd == cwd)
        .map(|e| e.signature)
        .collect()
}
pub fn record(line: &[u8], cwd: &[u8]) {
    if line.is_empty() || line.first() == Some(&b' ') {
        return;
    }
    let Some(dir) = state() else { return };
    let result = (|| -> std::io::Result<()> {
        let lock = fs::OpenOptions::new()
            .write(true)
            .create(true)
            .truncate(false)
            .mode(0o600)
            .open(dir.join("history-context.lock"))?;
        // If another session owns the file, skip optional affinity metadata.
        if unsafe { libc::flock(lock.as_raw_fd(), libc::LOCK_EX | libc::LOCK_NB) } != 0 {
            return Ok(());
        }
        let path = dir.join("history-context.json");
        let mut data = entries(&path);
        let key = signature(line);
        data.retain(|e| e.signature != key);
        data.push(Entry {
            signature: key,
            cwd: cwd.to_vec(),
        });
        if data.len() > 1000 {
            data.drain(..data.len() - 1000);
        }
        let tmp = dir.join(format!(".history-context-{}", std::process::id()));
        let mut file = fs::OpenOptions::new()
            .write(true)
            .create_new(true)
            .mode(0o600)
            .open(&tmp)?;
        let write = file
            .write_all(&serde_json::to_vec(&data)?)
            .and_then(|_| fs::rename(&tmp, &path));
        if write.is_err() {
            let _ = fs::remove_file(&tmp);
        }
        write
    })();
    let _ = result;
}
