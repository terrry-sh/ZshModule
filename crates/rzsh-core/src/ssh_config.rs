//! Discover literal SSH aliases without evaluating configuration conditions.
use std::{
    collections::BTreeSet,
    ffi::{CString, OsString},
    io::Read,
    os::unix::ffi::{OsStrExt, OsStringExt},
    path::{Path, PathBuf},
};

type Entry = (Vec<u8>, String, &'static str);

#[derive(Default, Debug, PartialEq, Eq)]
pub enum ConfigFile {
    #[default]
    Default,
    File(Vec<u8>),
    Disabled,
    Unsupported,
}

struct Scan<'a> {
    home: &'a Path,
    visited: BTreeSet<PathBuf>,
    bytes_left: usize,
    paths_left: usize,
    entries: Vec<Entry>,
}

impl Scan<'_> {
    fn config(&mut self, path: &Path, depth: usize, includes: &mut bool) {
        if depth > 8 || self.visited.len() >= 64 || self.bytes_left == 0 {
            return;
        }
        let Ok(canonical) = path.canonicalize() else {
            return;
        };
        if !self.visited.insert(canonical) {
            return;
        }
        let Ok(file) = std::fs::File::open(path) else {
            return;
        };
        let cap = self.bytes_left.min(256 * 1024);
        let mut data = vec![];
        if file.take(cap as u64 + 1).read_to_end(&mut data).is_err() {
            return;
        }
        self.bytes_left = self.bytes_left.saturating_sub(data.len());
        if data.len() > cap {
            return;
        }
        for line in data.split(|&b| b == b'\n') {
            let mut line: Vec<_> = line
                .iter()
                .skip_while(|b| b.is_ascii_whitespace())
                .copied()
                .collect();
            // SSH permits Keyword=value as well as Keyword value.
            if let Some(at) = line
                .iter()
                .position(|b| b.is_ascii_whitespace() || *b == b'=')
                && line[at] == b'='
            {
                line[at] = b' ';
            }
            let words = crate::syntax::tokens(&line);
            let mut words = words
                .iter()
                .take_while(|t| t.kind != 4)
                .map(|t| t.value.as_slice());
            let Some(keyword) = words.next() else {
                continue;
            };
            let values: Vec<_> = words.collect();
            if keyword.eq_ignore_ascii_case(b"match") {
                *includes = false;
            } else if keyword.eq_ignore_ascii_case(b"host") {
                *includes = values.as_slice() == [b"*".as_slice()];
                for host in values {
                    if !host.is_empty() && !host.iter().any(|b| b"*?!%$".contains(b)) {
                        self.entries
                            .push((host.to_vec(), "SSH host alias".into(), "host"));
                    }
                }
            } else if keyword.eq_ignore_ascii_case(b"include") && *includes {
                for pattern in values {
                    if pattern.iter().any(|b| b"$%`".contains(b)) {
                        continue;
                    }
                    let pattern = if let Some(relative) = pattern.strip_prefix(b"~/") {
                        self.home.join(OsString::from_vec(relative.to_vec()))
                    } else if pattern.starts_with(b"~") {
                        continue;
                    } else {
                        self.home
                            .join(".ssh")
                            .join(OsString::from_vec(pattern.to_vec()))
                    };
                    for included in glob(&pattern, 64 - self.visited.len(), &mut self.paths_left) {
                        self.config(&included, depth + 1, includes);
                    }
                }
            }
        }
    }
}

fn glob(pattern: &Path, limit: usize, budget: &mut usize) -> Vec<PathBuf> {
    let mut paths = vec![PathBuf::new()];
    for component in pattern.components() {
        let name = component.as_os_str();
        if !name.as_bytes().iter().any(|b| b"*?[".contains(b)) {
            paths = paths.into_iter().map(|p| p.join(name)).collect();
            continue;
        }
        let Ok(pattern) = CString::new(name.as_bytes()) else {
            return vec![];
        };
        let mut matched = vec![];
        for parent in paths {
            let Ok(items) = std::fs::read_dir(&parent) else {
                continue;
            };
            for item in items.take(*budget) {
                *budget -= 1;
                if let Ok(item) = item
                    && let Ok(name) = CString::new(item.file_name().as_bytes())
                {
                    // Match path data only; never invoke a shell. Enumeration is budgeted.
                    if unsafe { libc::fnmatch(pattern.as_ptr(), name.as_ptr(), libc::FNM_PERIOD) }
                        == 0
                    {
                        matched.push(item.path());
                    }
                }
            }
        }
        matched.sort();
        matched.dedup();
        matched.truncate(limit);
        paths = matched;
    }
    paths
}

pub fn hosts(home: &Path, cwd: &Path, config: &ConfigFile) -> Vec<Entry> {
    let mut scan = Scan {
        home,
        visited: BTreeSet::new(),
        bytes_left: 1024 * 1024,
        paths_left: 8192,
        entries: vec![],
    };
    let root = match config {
        ConfigFile::Default => Some(home.join(".ssh/config")),
        ConfigFile::File(bytes) => Some(cwd.join(OsString::from_vec(bytes.clone()))),
        ConfigFile::Disabled | ConfigFile::Unsupported => None,
    };
    if let Some(root) = root {
        scan.config(&root, 0, &mut true);
    }
    if let Ok(file) = std::fs::File::open(home.join(".ssh/known_hosts")) {
        let mut data = vec![];
        if file.take(1024 * 1024).read_to_end(&mut data).is_ok() {
            for line in data.split(|&b| b == b'\n') {
                if let Some(hosts) = line.split(u8::is_ascii_whitespace).next()
                    && !hosts.first().is_none_or(|b| b"|#@".contains(b))
                {
                    for host in hosts.split(|&b| b == b',') {
                        let host = if host.starts_with(b"[") {
                            host.iter()
                                .position(|&b| b == b']')
                                .map_or(host, |at| &host[1..at])
                        } else {
                            host
                        };
                        scan.entries
                            .push((host.to_vec(), "known SSH host".into(), "host"));
                    }
                }
            }
        }
    }
    scan.entries
}
