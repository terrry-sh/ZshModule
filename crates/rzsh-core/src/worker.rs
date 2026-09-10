//! A killable provider process, never a worker thread inside Zsh.
use crate::protocol::{self, Request, Response};
use std::{
    io::{self, Read, Write},
    os::unix::{io::AsRawFd, process::CommandExt},
    process::{Child, Command, Stdio},
    time::{Duration, Instant},
};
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
}
impl Client {
    fn start(&mut self) -> io::Result<()> {
        let path = std::env::var_os("RZSH_WORKER")
            .ok_or_else(|| io::Error::other("RZSH_WORKER is unset"))?;
        let child = Command::new(path)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .process_group(0)
            .spawn()?;
        let fd = child.stdout.as_ref().unwrap().as_raw_fd();
        unsafe {
            libc::fcntl(fd, libc::F_SETFL, libc::O_NONBLOCK);
            libc::fcntl(
                child.stdin.as_ref().unwrap().as_raw_fd(),
                libc::F_SETFL,
                libc::O_NONBLOCK,
            );
        }
        self.child = Some(child);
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
    }
    pub fn request(&mut self, r: &Request) -> io::Result<()> {
        if self.pending.is_some() {
            self.cancel()
        }
        self.line_len = r.line.len();
        self.cache_key = if r.kind == "complete" {
            Some(crate::cache::key(r))
        } else {
            None
        };
        if let Some(response) = self
            .cache_key
            .as_deref()
            .and_then(|key| crate::cache::get(key, r.id))
        {
            self.ready = Some(response);
            self.pending = Some((r.id, Instant::now()));
            return Ok(());
        }
        if self.child.is_none() {
            self.start()?
        }
        self.output = protocol::encode(r)?;
        self.written = 0;
        self.pending = Some((r.id, Instant::now()));
        Ok(())
    }
    pub fn poll(&mut self) -> Option<Response> {
        if let Some(response) = self.ready.take() {
            self.pending = None;
            return Some(response);
        }
        let (id, start) = self.pending?;
        if start.elapsed() > Duration::from_secs(1) {
            self.cancel();
            return Some(Response {
                version: 1,
                id,
                candidates: vec![],
                text: String::new(),
                error: Some("provider timed out".into()),
            });
        }
        while self.written < self.output.len() {
            match self
                .child
                .as_mut()?
                .stdin
                .as_mut()?
                .write(&self.output[self.written..])
            {
                Ok(0) => {
                    self.cancel();
                    return None;
                }
                Ok(n) => self.written += n,
                Err(e) if e.kind() == io::ErrorKind::WouldBlock => return None,
                Err(e) if e.kind() == io::ErrorKind::Interrupted => continue,
                Err(_) => {
                    self.cancel();
                    return None;
                }
            }
        }
        let mut buf = [0; 16384];
        loop {
            match self.child.as_mut()?.stdout.as_mut()?.read(&mut buf) {
                Ok(0) => {
                    self.cancel();
                    return None;
                }
                Ok(n) => {
                    self.input.extend_from_slice(&buf[..n]);
                    if self.input.len() > protocol::MAX_FRAME + 4 {
                        self.cancel();
                        return None;
                    }
                }
                Err(e) if e.kind() == io::ErrorKind::WouldBlock => break,
                Err(_) => {
                    self.cancel();
                    return None;
                }
            }
        }
        if self.input.len() < 4 {
            return None;
        }
        let len = u32::from_be_bytes(self.input[..4].try_into().unwrap()) as usize;
        if len > protocol::MAX_FRAME {
            self.cancel();
            return None;
        }
        if self.input.len() < len + 4 {
            return None;
        }
        let response = serde_json::from_slice::<Response>(&self.input[4..len + 4]).ok();
        self.input.drain(..len + 4);
        self.pending = None;
        let response = response.filter(|r| {
            r.id == id
                && r.version == protocol::VERSION
                && r.candidates
                    .iter()
                    .all(|c| c.start <= c.end && c.end <= self.line_len && !c.insert.contains(&0))
        });
        if let (Some(key), Some(response)) = (self.cache_key.take(), response.as_ref()) {
            crate::cache::put(key, response);
        }
        response
    }
}
impl Drop for Client {
    fn drop(&mut self) {
        self.cancel()
    }
}
