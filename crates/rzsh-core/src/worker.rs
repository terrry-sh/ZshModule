//! A killable provider process, never a worker thread inside Zsh.
use crate::protocol::{self, Candidate, Outcome, Request, Response, Stage};
use std::{
    io::{self, Read, Write},
    os::unix::{io::AsRawFd, process::CommandExt},
    process::{Child, Command, Stdio},
    time::{Duration, Instant},
};

/// Run only inside a worker process group. The client enforces the deadline.
pub(crate) fn capture_bounded(command: &mut Command, max_bytes: usize) -> Result<Vec<u8>, Outcome> {
    let mut child = command
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .map_err(|error| {
            if error.kind() == std::io::ErrorKind::NotFound {
                Outcome::ToolUnavailable
            } else {
                Outcome::ProviderFailure
            }
        })?;
    let mut bytes = vec![];
    let result = child
        .stdout
        .take()
        .unwrap()
        .take(max_bytes as u64 + 1)
        .read_to_end(&mut bytes);
    if result.is_err() || bytes.len() > max_bytes {
        let _ = child.kill();
        let _ = child.wait();
        return Err(Outcome::InvalidData);
    }
    if child.wait().is_ok_and(|s| s.success()) {
        Ok(bytes)
    } else {
        Err(Outcome::ProviderFailure)
    }
}

#[derive(Default)]
pub struct Client {
    child: Option<Child>,
    pending: Option<(u64, Instant)>,
    input: Vec<u8>,
    output: Vec<u8>,
    written: usize,
    cache_key: Option<Vec<u8>>,
    ready: Option<Response>,
    line_len: usize,
    preliminary: Option<Vec<Candidate>>,
    retire_after_reply: bool,
}
impl Client {
    fn nonblocking(fd: i32) -> io::Result<()> {
        let flags = unsafe { libc::fcntl(fd, libc::F_GETFL) };
        if flags < 0 || unsafe { libc::fcntl(fd, libc::F_SETFL, flags | libc::O_NONBLOCK) } < 0 {
            return Err(io::Error::last_os_error());
        }
        Ok(())
    }
    fn start(&mut self) -> io::Result<()> {
        let child = worker_command()?
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .process_group(0)
            .spawn()?;
        let stdout = child.stdout.as_ref().unwrap().as_raw_fd();
        let stdin = child.stdin.as_ref().unwrap().as_raw_fd();
        self.child = Some(child);
        if let Err(error) = Self::nonblocking(stdout).and_then(|_| Self::nonblocking(stdin)) {
            self.cancel();
            return Err(error);
        }
        Ok(())
    }
    pub fn busy(&self) -> bool {
        self.pending.is_some()
    }
    pub fn elapsed(&self) -> Duration {
        self.pending.map_or(Duration::ZERO, |(_, t)| t.elapsed())
    }
    pub fn cancel(&mut self) {
        if let Some(mut child) = self.child.take() {
            unsafe {
                libc::kill(-(child.id() as i32), libc::SIGKILL);
            }
            let _ = child.wait();
        }
        self.pending = None;
        self.input.clear();
        self.output.clear();
        self.written = 0;
        self.cache_key = None;
        self.ready = None;
        self.preliminary = None;
        self.retire_after_reply = false;
    }
    pub fn request(&mut self, r: &Request) -> io::Result<()> {
        self.request_with_refresh(r, false)
    }
    pub fn request_with_refresh(&mut self, r: &Request, refresh: bool) -> io::Result<()> {
        if self.pending.is_some() {
            self.cancel()
        }
        // Validate before launching a process or looking up a cache entry.
        let output = protocol::encode(r)?;
        if self
            .child
            .as_mut()
            .is_some_and(|child| !matches!(child.try_wait(), Ok(None)))
        {
            self.cancel();
        }
        self.line_len = r.line.len();
        self.retire_after_reply = r.kind == "complete-dynamic";
        self.cache_key = if matches!(r.kind.as_str(), "complete" | "complete-dynamic") {
            Some(crate::cache::key(r))
        } else {
            None
        };
        if refresh && let Some(key) = self.cache_key.as_deref() {
            // Retire the old value even if the fresh request fails or is cancelled.
            crate::cache::invalidate(key);
        }
        if let Some(response) = self
            .cache_key
            .as_deref()
            .and_then(|key| crate::cache::get(key, r.id))
        {
            self.ready = Some(response);
            self.pending = Some((r.id, Instant::now()));
            return Ok(());
        }
        let started = Instant::now();
        if self.child.is_none() {
            self.start()?
        }
        self.output = output;
        self.written = 0;
        self.pending = Some((r.id, started));
        Ok(())
    }
    fn failed(&mut self, id: u64, outcome: Outcome) -> Response {
        let candidates = self.preliminary.take().unwrap_or_default();
        self.cancel();
        Response {
            version: protocol::VERSION,
            id,
            stage: Stage::Final,
            outcome,
            candidates,
            text: String::new(),
            error: None,
        }
    }

    // Read only the current frame, so a complete final reply survives EOF.
    fn read_frame(&mut self, id: u64) -> Result<Option<Response>, Outcome> {
        let mut buf = [0; 16384];
        loop {
            let remaining = if self.input.len() < 4 {
                4 - self.input.len()
            } else {
                let len = u32::from_be_bytes(self.input[..4].try_into().unwrap()) as usize;
                if len > protocol::MAX_FRAME {
                    return Err(Outcome::InvalidData);
                }
                len + 4 - self.input.len()
            };
            if remaining == 0 {
                break;
            }
            let take = remaining.min(buf.len());
            let stdout = self
                .child
                .as_mut()
                .and_then(|c| c.stdout.as_mut())
                .ok_or(Outcome::ProviderFailure)?;
            match stdout.read(&mut buf[..take]) {
                Ok(0) => {
                    return Err(if self.input.is_empty() {
                        Outcome::ProviderFailure
                    } else {
                        Outcome::InvalidData
                    });
                }
                Ok(n) => self.input.extend_from_slice(&buf[..n]),
                Err(e) if e.kind() == io::ErrorKind::WouldBlock => return Ok(None),
                Err(e) if e.kind() == io::ErrorKind::Interrupted => continue,
                Err(_) => return Err(Outcome::ProviderFailure),
            }
        }
        // Read the version before the rest of the schema so old workers get an
        // explicit mismatch notice even though they lack protocol 2 fields.
        let value: serde_json::Value =
            serde_json::from_slice(&self.input[4..]).map_err(|_| Outcome::InvalidData)?;
        if value["version"]
            .as_u64()
            .is_some_and(|v| v != protocol::VERSION as u64)
        {
            return Err(Outcome::ProtocolMismatch);
        }
        let response: Response = serde_json::from_value(value).map_err(|_| Outcome::InvalidData)?;
        if response.id != id
            || response.version != protocol::VERSION
            || response.candidates.len() > 500
            || !response
                .candidates
                .iter()
                .all(|c| c.start <= c.end && c.end <= self.line_len && !c.insert.contains(&0))
        {
            return Err(Outcome::InvalidData);
        }
        self.input.clear();
        Ok(Some(response))
    }

    pub fn poll(&mut self) -> Option<Response> {
        self.poll_with_timeout(Duration::from_secs(1))
    }

    pub(crate) fn poll_with_timeout(&mut self, timeout: Duration) -> Option<Response> {
        if let Some(response) = self.ready.take() {
            self.pending = None;
            return Some(response);
        }
        let (id, start) = self.pending?;
        if start.elapsed() > timeout {
            return Some(self.failed(id, Outcome::Timeout));
        }
        while self.written < self.output.len() {
            let result = self
                .child
                .as_mut()?
                .stdin
                .as_mut()?
                .write(&self.output[self.written..]);
            match result {
                Ok(0) => return Some(self.failed(id, Outcome::ProviderFailure)),
                Ok(n) => self.written += n,
                Err(e) if e.kind() == io::ErrorKind::WouldBlock => return None,
                Err(e) if e.kind() == io::ErrorKind::Interrupted => continue,
                Err(_) => return Some(self.failed(id, Outcome::ProviderFailure)),
            }
        }
        loop {
            let response = match self.read_frame(id) {
                Ok(Some(response)) => response,
                Ok(None) => return None,
                Err(outcome) => return Some(self.failed(id, outcome)),
            };
            // Neither partial reads nor preliminary frames renew the deadline.
            if start.elapsed() > timeout {
                return Some(self.failed(id, Outcome::Timeout));
            }
            if response.stage == Stage::Preliminary {
                if self.preliminary.is_some()
                    || self.cache_key.is_none()
                    || response.outcome != Outcome::Success
                    || response.error.is_some()
                    || !response.text.is_empty()
                {
                    return Some(self.failed(id, Outcome::InvalidData));
                }
                self.preliminary = Some(response.candidates);
                continue;
            }
            self.output.clear();
            self.written = 0;
            self.pending = None;
            self.preliminary = None;
            if let Some(key) = self.cache_key.take() {
                crate::cache::put(key, &response);
            }
            // A helper may have left descendants in the worker group even
            // after closing its output and returning a successful result.
            if self.retire_after_reply {
                self.cancel();
            }
            return Some(response);
        }
    }
}

pub fn worker_command() -> io::Result<Command> {
    let exe = std::env::current_exe()?;
    if let Some(path) = std::env::var_os("RZSH_WORKER").filter(|s| !s.is_empty() && *s != exe) {
        return Ok(Command::new(path));
    }
    let mut cmd = Command::new(exe);
    cmd.arg("--internal-worker");
    Ok(cmd)
}
impl Drop for Client {
    fn drop(&mut self) {
        self.cancel()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn response(stage: Stage) -> Response {
        Response {
            version: protocol::VERSION,
            id: 7,
            stage,
            outcome: Outcome::Success,
            candidates: vec![Candidate {
                start: 0,
                end: 3,
                insert: b"local".to_vec(),
                label: "local".into(),
                description: "file".into(),
                kind: "file".into(),
            }],
            text: String::new(),
            error: None,
        }
    }
    fn closed_worker(bytes: &[u8]) -> Client {
        // The child exits before poll, so data and EOF are both ready.
        let mut child = Command::new("cat")
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .process_group(0)
            .spawn()
            .unwrap();
        child.stdin.take().unwrap().write_all(bytes).unwrap();
        child.wait().unwrap();
        Client {
            child: Some(child),
            pending: Some((7, Instant::now())),
            line_len: 3,
            cache_key: Some(b"unit-worker".to_vec()),
            input: vec![],
            output: vec![],
            written: 0,
            ready: None,
            preliminary: None,
            retire_after_reply: false,
        }
    }
    #[test]
    fn complete_response_survives_worker_exit() {
        let mut final_response = response(Stage::Final);
        final_response.text = "finished".into();
        for prefix in [
            vec![],
            protocol::encode(&response(Stage::Preliminary)).unwrap(),
        ] {
            let mut bytes = prefix;
            bytes.extend(protocol::encode(&final_response).unwrap());
            let mut client = closed_worker(&bytes);
            assert_eq!(client.poll().unwrap().text, "finished");
            assert!(!client.busy());
        }
    }
    #[test]
    fn malformed_frames_preserve_only_validated_preliminary_candidates() {
        let preliminary = protocol::encode(&response(Stage::Preliminary)).unwrap();
        let mut invalid = response(Stage::Final);
        invalid.id = 99;
        let mut range = response(Stage::Final);
        range.candidates[0].end = 4;
        let mut nul = response(Stage::Final);
        nul.candidates[0].insert.push(0);
        let mut bad_preliminary = response(Stage::Preliminary);
        bad_preliminary.outcome = Outcome::Timeout;
        let bad = [
            vec![],
            vec![0, 0],
            vec![0, 0, 0, 4, b'{'],
            ((protocol::MAX_FRAME + 1) as u32).to_be_bytes().to_vec(),
            vec![0, 0, 0, 1, b'{'],
            protocol::encode(&invalid).unwrap(),
            protocol::encode(&range).unwrap(),
            protocol::encode(&nul).unwrap(),
            protocol::encode(&bad_preliminary).unwrap(),
        ];
        for prefix in [vec![], preliminary.clone()] {
            for suffix in &bad {
                let mut bytes = prefix.clone();
                bytes.extend(suffix);
                let mut client = closed_worker(&bytes);
                let result = client.poll().unwrap();
                assert!(!result.outcome.cacheable());
                assert_eq!(result.candidates.len(), usize::from(!prefix.is_empty()));
                assert!(!client.busy());
                assert!(client.child.is_none());
            }
        }
        let mut bytes = preliminary.clone();
        bytes.extend(preliminary);
        let mut client = closed_worker(&bytes);
        assert_eq!(client.poll().unwrap().outcome, Outcome::InvalidData);
    }
    #[test]
    fn protocol_one_gets_an_explicit_mismatch() {
        let value = serde_json::json!({"version": 1, "id": 7});
        let mut client = closed_worker(&protocol::encode(&value).unwrap());
        assert_eq!(client.poll().unwrap().outcome, Outcome::ProtocolMismatch);
    }
    #[test]
    fn preliminary_does_not_reset_deadline_and_cancel_discards_it() {
        let bytes = protocol::encode(&response(Stage::Preliminary)).unwrap();
        // Open pipe after the preliminary frame: polling must return promptly.
        let mut child = Command::new("cat")
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .process_group(0)
            .spawn()
            .unwrap();
        child.stdin.as_mut().unwrap().write_all(&bytes).unwrap();
        Client::nonblocking(child.stdout.as_ref().unwrap().as_raw_fd()).unwrap();
        let started = Instant::now() - Duration::from_millis(200);
        let mut client = Client {
            child: Some(child),
            pending: Some((7, started)),
            line_len: 3,
            cache_key: Some(b"deadline-test".to_vec()),
            input: vec![],
            output: vec![],
            written: 0,
            ready: None,
            preliminary: None,
            retire_after_reply: false,
        };
        let limit = Instant::now() + Duration::from_secs(1);
        while client.preliminary.is_none() {
            assert!(client.poll().is_none());
            assert!(Instant::now() < limit);
            std::thread::yield_now();
        }
        assert_eq!(client.pending.unwrap().1, started);
        client.pending = Some((7, Instant::now() - Duration::from_secs(2)));
        let result = client.poll().unwrap();
        assert_eq!(result.outcome, Outcome::Timeout);
        assert_eq!(result.candidates.len(), 1);
        assert!(crate::cache::get(b"deadline-test", 7).is_none());
        client.preliminary = Some(result.candidates);
        client.cancel();
        assert!(client.preliminary.is_none());
        assert!(client.poll().is_none());
    }
}
