//! Optional prompt-observed logical paths. Never traverse or stat candidates.
use crate::{buffer::Buffer, terminal::visible};
use serde::{Deserialize, Serialize};
use std::{
    cell::RefCell,
    collections::BTreeSet,
    fs::{self, File, OpenOptions},
    io::{self, Read, Write},
    os::unix::{fs::OpenOptionsExt, io::AsRawFd},
    path::{Path, PathBuf},
    sync::atomic::{AtomicU64, Ordering},
    time::{Duration, Instant},
};

const MAX_PATHS: usize = 500;
const MAX_PATH: usize = 64 * 1024;
const MAX_BYTES: usize = 4 * 1024 * 1024;
const LOCK_WAIT: Duration = Duration::from_millis(25);
static TEMP_ID: AtomicU64 = AtomicU64::new(0);
thread_local! {
    static LAST: RefCell<Option<Vec<u8>>> = const { RefCell::new(None) };
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Store {
    version: u32,
    // Newest first. Lock acquisition order, not wall-clock ties, orders visits.
    paths: Vec<Vec<u8>>,
}
impl Default for Store {
    fn default() -> Self {
        Self {
            version: 1,
            paths: vec![],
        }
    }
}
fn valid(path: &[u8]) -> bool {
    path.first() == Some(&b'/') && path.len() <= MAX_PATH && !path.contains(&0)
}
fn state() -> io::Result<PathBuf> {
    std::env::var_os("RZSH_STATE_DIR")
        .map(PathBuf::from)
        .ok_or_else(|| io::Error::other("RZSH_STATE_DIR is not configured"))
}
fn read(dir: &Path) -> io::Result<Store> {
    let file = match OpenOptions::new()
        .read(true)
        .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK)
        .open(dir.join("recent-directories.json"))
    {
        Ok(file) => file,
        Err(error) if error.kind() == io::ErrorKind::NotFound => return Ok(Store::default()),
        Err(error) => return Err(error),
    };
    if !file.metadata()?.is_file() {
        return Err(io::Error::other(
            "recent directory state is not a regular file",
        ));
    }
    let mut bytes = vec![];
    file.take(MAX_BYTES as u64 + 1).read_to_end(&mut bytes)?;
    if bytes.len() > MAX_BYTES {
        return Err(io::Error::other("recent directory state exceeds 4 MiB"));
    }
    let store: Store = serde_json::from_slice(&bytes)?;
    let mut seen = BTreeSet::new();
    if store.version != 1
        || store.paths.len() > MAX_PATHS
        || store.paths.iter().any(|p| !valid(p) || !seen.insert(p))
    {
        return Err(io::Error::other("invalid recent directory state"));
    }
    Ok(store)
}
fn lock(dir: &Path) -> io::Result<File> {
    let file = OpenOptions::new()
        .write(true)
        .create(true)
        .truncate(false)
        .mode(0o600)
        .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK)
        .open(dir.join("recent-directories.lock"))?;
    if !file.metadata()?.is_file() {
        return Err(io::Error::other(
            "recent directory lock is not a regular file",
        ));
    }
    let deadline = Instant::now() + LOCK_WAIT;
    loop {
        if unsafe { libc::flock(file.as_raw_fd(), libc::LOCK_EX | libc::LOCK_NB) } == 0 {
            return Ok(file);
        }
        let error = io::Error::last_os_error();
        if error.kind() != io::ErrorKind::WouldBlock || Instant::now() >= deadline {
            return Err(error);
        }
        // Bounded product lock contention, not a test readiness delay.
        std::thread::sleep(Duration::from_millis(1));
    }
}
fn write(dir: &Path, mut store: Store) -> io::Result<()> {
    store.paths.truncate(MAX_PATHS);
    let data = loop {
        let data = serde_json::to_vec(&store)?;
        if data.len() <= MAX_BYTES {
            break data;
        }
        store.paths.pop();
    };
    let path = dir.join(format!(
        ".recent-directories-{}-{}",
        std::process::id(),
        TEMP_ID.fetch_add(1, Ordering::Relaxed)
    ));
    let mut file = OpenOptions::new()
        .write(true)
        .create_new(true)
        .mode(0o600)
        .open(&path)?;
    let result = (|| {
        file.write_all(&data)?;
        // Atomic replacement, not a power-loss durability journal. Avoid an
        // fsync holding the optional cross-session lock past its short budget.
        fs::rename(&path, dir.join("recent-directories.json"))
    })();
    if result.is_err() {
        let _ = fs::remove_file(&path);
    }
    result
}
fn record(dir: &Path, cwd: &[u8]) -> io::Result<()> {
    if !valid(cwd) {
        return Err(io::Error::other("invalid logical directory path"));
    }
    let _lock = lock(dir)?;
    let mut store = read(dir)?;
    store.paths.retain(|path| path != cwd);
    store.paths.insert(0, cwd.to_vec());
    write(dir, store)
}

pub fn observe(cwd: &[u8], enabled: bool) {
    LAST.with(|last| {
        let mut last = last.borrow_mut();
        if !enabled {
            *last = None;
            return;
        }
        if last.as_deref() == Some(cwd) {
            return;
        }
        // Failure is optional metadata loss, not a prompt failure. Retain the
        // old observation so a later prompt can retry after transient failure.
        if state().and_then(|dir| record(&dir, cwd)).is_ok() {
            *last = Some(cwd.to_vec());
        }
    });
}
pub fn paths() -> io::Result<Vec<Vec<u8>>> {
    read(&state()?).map(|store| store.paths)
}
pub fn command(args: &[String]) -> Result<String, String> {
    let result = (|| -> io::Result<String> {
        match args.first().map(String::as_str).unwrap_or("list") {
            "list" if args.len() <= 1 => Ok(serde_json::to_string_pretty(&read(&state()?)?)?),
            "clear" if args.len() == 1 => {
                let dir = state()?;
                let _lock = lock(&dir)?;
                write(&dir, Store::default())?;
                Ok("Recent directories cleared.".into())
            }
            _ => Err(io::Error::other(
                "usage: rzsh-config directories [list|clear]",
            )),
        }
    })();
    result.map_err(|error| error.to_string())
}
pub fn cd(path: &[u8]) -> Vec<u8> {
    [b"builtin cd -- ".as_slice(), &crate::syntax::quote(path)].concat()
}

pub struct Picker {
    pub draft: Buffer,
    pub query: Buffer,
    pub dirty: bool,
    paths: Vec<Vec<u8>>,
    results: Vec<usize>,
    selected: usize,
    insertion: Option<std::ops::Range<usize>>,
}
impl Picker {
    pub fn new(draft: &Buffer, paths: Vec<Vec<u8>>) -> Self {
        let mut picker = Self {
            draft: draft.clone(),
            query: Buffer::default(),
            dirty: false,
            paths,
            results: vec![],
            selected: 0,
            insertion: None,
        };
        picker.refresh();
        picker
    }
    pub fn for_argument(
        draft: &Buffer,
        paths: Vec<Vec<u8>>,
        range: std::ops::Range<usize>,
    ) -> Self {
        let mut picker = Self::new(draft, paths);
        picker.insertion = Some(range);
        picker
    }
    pub fn accept(&self) -> Buffer {
        let mut draft = self.draft.clone();
        if let Some(path) = self.chosen() {
            if let Some(range) = &self.insertion {
                draft.replace(range.clone(), &crate::syntax::quote(path));
            } else {
                draft.set(cd(path));
            }
        }
        draft
    }
    pub fn refresh(&mut self) {
        self.results = self
            .paths
            .iter()
            .enumerate()
            .filter(|(_, path)| {
                self.query.bytes.is_empty()
                    || path
                        .windows(self.query.bytes.len())
                        .any(|part| part == self.query.bytes)
            })
            .map(|(index, _)| index)
            .collect();
        self.selected = 0;
        self.dirty = false;
    }
    pub fn chosen(&self) -> Option<&Vec<u8>> {
        self.results
            .get(self.selected)
            .map(|&index| &self.paths[index])
    }
    pub fn move_by(&mut self, forward: bool) {
        if !self.results.is_empty() {
            self.selected = (self.selected + if forward { 1 } else { self.results.len() - 1 })
                % self.results.len();
        }
    }
    pub fn rows(&self) -> Vec<String> {
        let mut rows = vec![
            format!("directories: {}", visible(&self.query.bytes)),
            format!(
                "{} matches · Enter {} · Escape cancels",
                self.results.len(),
                if self.insertion.is_some() {
                    "inserts argument"
                } else {
                    "stages cd"
                }
            ),
        ];
        if self.results.is_empty() {
            rows.push("No matching recent directories".into());
        }
        for (position, &index) in self
            .results
            .iter()
            .enumerate()
            .skip(self.selected.saturating_sub(2))
            .take(5)
        {
            rows.push(format!(
                "{} {}",
                if position == self.selected { ">" } else { " " },
                visible(&self.paths[index])
            ));
        }
        rows
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn argument_acceptance_is_one_edit_and_cancel_or_no_match_preserves_stacks() {
        let mut draft = Buffer::default();
        draft.insert(b"save before 'OLD' tail");
        draft.cursor = 15;
        let original = draft.clone();
        let path = b"/literal/space'\xff\n$(touch NEVER)";
        let picker = Picker::for_argument(&draft, vec![path.to_vec()], 12..17);
        assert!(picker.rows()[1].contains("inserts argument"));
        let mut accepted = picker.accept();
        let expected = [
            b"save before ".as_slice(),
            &crate::syntax::quote(path),
            b" tail",
        ]
        .concat();
        assert_eq!(accepted.bytes, expected);
        assert_eq!(accepted.cursor, expected.len() - 5);
        assert_eq!(
            picker.draft, original,
            "opening/selection mutated saved draft"
        );
        accepted.undo();
        assert_eq!(accepted.bytes, original.bytes);
        assert_eq!(accepted.cursor, original.cursor);
        accepted.redo();
        assert_eq!(accepted.bytes, expected);
        let empty = Picker::for_argument(&draft, vec![], 12..17);
        assert_eq!(empty.accept(), original);
        assert_eq!(empty.draft, original);
    }

    #[test]
    fn picker_preserves_bytes_and_stages_safe_source_without_evaluation() {
        let path = b"/tmp/a space'\xff\n$(touch NEVER)";
        let mut picker = Picker::new(&Buffer::default(), vec![b"/recent".to_vec(), path.to_vec()]);
        assert_eq!(picker.chosen().unwrap(), b"/recent");
        picker.move_by(false);
        assert_eq!(picker.chosen().unwrap(), path);
        picker.move_by(true);
        assert_eq!(picker.chosen().unwrap(), b"/recent");
        picker.query.insert(b"space");
        picker.refresh();
        assert_eq!(picker.chosen().unwrap(), path);
        assert!(picker.rows().iter().any(|row| row.contains("\\xff\\x0a")));
        assert_eq!(
            cd(path),
            [
                b"builtin cd -- '".as_slice(),
                b"/tmp/a space'\\''\xff\n$(touch NEVER)'"
            ]
            .concat()
        );
        assert!(valid(path));
        assert!(!valid(b"relative"));
        assert!(!valid(b"/NUL\0"));
    }

    #[test]
    fn store_merges_atomically_bounds_recency_and_preserves_corruption() {
        let dir = std::env::temp_dir().join(format!(
            "rzsh-recent-unit-{}-{}",
            std::process::id(),
            TEMP_ID.fetch_add(1, Ordering::Relaxed)
        ));
        fs::create_dir(&dir).unwrap();
        let barrier = std::sync::Arc::new(std::sync::Barrier::new(4));
        let children: Vec<_> = (0..4)
            .map(|index| {
                let (dir, barrier) = (dir.clone(), barrier.clone());
                std::thread::spawn(move || {
                    barrier.wait();
                    record(&dir, format!("/concurrent/{index}").as_bytes()).unwrap();
                })
            })
            .collect();
        for child in children {
            child.join().unwrap();
        }
        assert_eq!(read(&dir).unwrap().paths.len(), 4);
        let paths = (0..505)
            .map(|i| format!("/logical/{i}").into_bytes())
            .collect();
        write(&dir, Store { version: 1, paths }).unwrap();
        assert_eq!(read(&dir).unwrap().paths.len(), 500);
        record(&dir, b"/logical/499").unwrap();
        let paths = read(&dir).unwrap().paths;
        assert_eq!(paths[0], b"/logical/499");
        assert_eq!(paths.iter().filter(|p| *p == b"/logical/499").count(), 1);
        record(&dir, b"/logical/raw-\xff\npath").unwrap();
        assert_eq!(read(&dir).unwrap().paths[0], b"/logical/raw-\xff\npath");
        fs::write(dir.join("recent-directories.json"), b"malformed user data").unwrap();
        assert!(record(&dir, b"/do-not-clobber").is_err());
        assert_eq!(
            fs::read(dir.join("recent-directories.json")).unwrap(),
            b"malformed user data"
        );
        fs::remove_file(dir.join("recent-directories.json")).unwrap();
        fs::remove_file(dir.join("recent-directories.lock")).unwrap();
        fs::remove_dir(dir).unwrap();
    }
}
