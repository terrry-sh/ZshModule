//! Short-lived, bounded completion cache. Plain data only; safe to inherit across fork.
use crate::protocol::{self, Request, Response};
use std::{
    cell::RefCell,
    collections::VecDeque,
    time::{Duration, Instant},
};
const TTL: Duration = Duration::from_millis(750);
const MAX_BYTES: usize = 4 * 1024 * 1024;
struct Entry {
    key: Vec<u8>,
    response: Response,
    at: Instant,
    size: usize,
}
#[derive(Default)]
struct Cache {
    entries: VecDeque<Entry>,
    bytes: usize,
}
impl Cache {
    fn get(&self, key: &[u8], now: Instant) -> Option<Response> {
        self.entries
            .iter()
            .rev()
            .find(|e| e.key == key && now.duration_since(e.at) <= TTL)
            .map(|e| e.response.clone())
    }
    fn put(&mut self, key: Vec<u8>, response: Response, now: Instant) {
        let size = key.len() + protocol::encode(&response).map_or(MAX_BYTES + 1, |b| b.len());
        if size > MAX_BYTES {
            return;
        }
        while self
            .entries
            .front()
            .is_some_and(|e| now.duration_since(e.at) > TTL)
            || self.bytes + size > MAX_BYTES
            || self.entries.len() >= 32
        {
            if let Some(old) = self.entries.pop_front() {
                self.bytes -= old.size;
            } else {
                break;
            }
        }
        self.bytes += size;
        self.entries.push_back(Entry {
            key,
            response,
            at: now,
            size,
        });
    }
}
thread_local! { static CACHE: RefCell<Cache> = RefCell::new(Cache::default()); }
pub fn key(request: &Request) -> Vec<u8> {
    let mut request = request.clone();
    request.id = 0;
    request.disabled_completion_providers.sort_unstable();
    protocol::encode(&request).unwrap_or_default()
}
pub fn get(key: &[u8], id: u64) -> Option<Response> {
    CACHE
        .with(|cache| cache.borrow().get(key, Instant::now()))
        .map(|mut r| {
            r.id = id;
            r
        })
}
pub fn put(key: Vec<u8>, response: &Response) {
    if response.stage == protocol::Stage::Final
        && response.outcome.cacheable()
        && response.error.is_none()
        && !key.is_empty()
    {
        CACHE.with(|cache| {
            cache
                .borrow_mut()
                .put(key, response.clone(), Instant::now())
        });
    }
}
pub fn invalidate(key: &[u8]) {
    CACHE.with(|cache| {
        let mut cache = cache.borrow_mut();
        cache.entries.retain(|entry| entry.key != key);
        cache.bytes = cache.entries.iter().map(|entry| entry.size).sum();
    });
}
pub fn clear() {
    CACHE.with(|cache| *cache.borrow_mut() = Cache::default());
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn exact_context_expiry_and_memory_bound() {
        let mut c = Cache::default();
        let now = Instant::now();
        let response = Response {
            version: protocol::VERSION,
            stage: protocol::Stage::Final,
            outcome: protocol::Outcome::Success,
            id: 7,
            candidates: vec![],
            text: String::new(),
            error: None,
        };
        c.put(b"cwd-a:line".to_vec(), response.clone(), now);
        assert!(c.get(b"cwd-a:line", now).is_some());
        assert!(c.get(b"cwd-b:line", now).is_none());
        assert!(
            c.get(b"cwd-a:line", now + TTL + Duration::from_millis(1))
                .is_none()
        );
        for _ in 0..100 {
            c.put(vec![0; 128 * 1024], response.clone(), now);
        }
        assert!(c.bytes <= MAX_BYTES);
        assert!(c.entries.len() <= 32);
    }

    #[test]
    fn provider_policy_is_part_of_cache_identity() {
        use crate::providers::Provider;
        let mut r = Request {
            version: protocol::VERSION,
            id: 7,
            kind: "complete".into(),
            cwd: vec![],
            line: vec![],
            cursor: 0,
            commands: vec![],
            variables: vec![],
            path: vec![],
            home: vec![],
            disabled_completion_providers: vec![],
            completion_rules: vec![],
        };
        let enabled = key(&r);
        r.disabled_completion_providers = vec![Provider::Git];
        assert_ne!(enabled, key(&r));
        r.disabled_completion_providers = vec![Provider::Git, Provider::Cargo];
        let policy = key(&r);
        r.id = 100;
        r.disabled_completion_providers.reverse();
        assert_eq!(policy, key(&r));
        let response = Response {
            version: protocol::VERSION,
            stage: protocol::Stage::Final,
            outcome: protocol::Outcome::Success,
            id: 7,
            candidates: vec![],
            text: String::new(),
            error: None,
        };
        put(enabled.clone(), &response);
        assert!(get(&enabled, 8).is_some());
        assert!(get(&policy, 8).is_none());
        clear();
        assert!(get(&enabled, 8).is_none());
    }
}
