//! A display-only history view. The original history and draft remain intact.
use crate::{buffer::Buffer, terminal::visible};
use std::collections::HashSet;

pub struct Picker {
    pub draft: Buffer,
    pub query: Buffer,
    pub fuzzy: bool,
    pub directory: bool,
    pub selected: usize,
    pub results: Vec<usize>,
    pub preview_offset: usize,
    pub dirty: bool,
}
impl Picker {
    pub fn new(draft: &Buffer, fuzzy: bool, directory: bool) -> Self {
        Self {
            draft: draft.clone(),
            query: Buffer::default(),
            fuzzy,
            directory,
            selected: 0,
            results: vec![],
            preview_offset: 0,
            dirty: false,
        }
    }
    pub fn selected<'a>(&self, history: &'a [Vec<u8>]) -> Option<&'a Vec<u8>> {
        self.results.get(self.selected).map(|&i| &history[i])
    }
    pub fn refresh(
        &mut self,
        history: &[Vec<u8>],
        affinity: &HashSet<u64>,
        preserve: Option<&[u8]>,
    ) {
        self.dirty = false;
        let mut seen = HashSet::new();
        let mut matches = vec![];
        for (i, line) in history.iter().enumerate() {
            if self.directory && !affinity.contains(&crate::history::signature(line)) {
                continue;
            }
            if let Some(score) = score(line, &self.query.bytes, self.fuzzy)
                && seen.insert(line.as_slice())
            {
                matches.push((score, i));
            }
        }
        // Recency breaks ties deterministically. Substring results stay chronological.
        matches.sort_by_key(|&(score, i)| (score, i));
        self.results = matches.into_iter().map(|(_, i)| i).collect();
        self.selected = preserve
            .and_then(|bytes| self.results.iter().position(|&i| history[i] == bytes))
            .unwrap_or(0);
        if preserve.is_none() {
            self.preview_offset = 0;
        }
    }
    pub fn move_by(&mut self, forward: bool) {
        if !self.results.is_empty() {
            let len = self.results.len();
            self.selected = (self.selected + if forward { 1 } else { len - 1 }) % len;
            self.preview_offset = 0;
        }
    }
    pub fn rows(&self, history: &[Vec<u8>]) -> Vec<String> {
        let mut rows = vec![
            format!("history: {}", visible(&self.query.bytes)),
            format!(
                "{} · {} · {} matches · Alt-F mode · Alt-D directory",
                if self.fuzzy { "fuzzy" } else { "substring" },
                if self.directory {
                    "current directory"
                } else {
                    "all history"
                },
                self.results.len()
            ),
        ];
        if self.results.is_empty() {
            rows.push("No matching history".into());
        }
        for (position, &i) in self
            .results
            .iter()
            .enumerate()
            .skip(self.selected.saturating_sub(1))
            .take(3)
        {
            rows.push(format!(
                "{} {}",
                if position == self.selected { ">" } else { " " },
                visible(&history[i]).replace('\n', " ↵ ")
            ));
        }
        if let Some(line) = self.selected(history) {
            let count = line.split(|&b| b == b'\n').count();
            rows.push(format!(
                "Preview {}/{} · Alt-N/P scroll · Enter selects",
                self.preview_offset + 1,
                count
            ));
            for part in line
                .split(|&b| b == b'\n')
                .skip(self.preview_offset)
                .take(2)
            {
                rows.push(visible(part));
            }
        }
        rows
    }
}
fn score(line: &[u8], query: &[u8], fuzzy: bool) -> Option<usize> {
    if query.is_empty() {
        return Some(0);
    }
    if !fuzzy {
        return line.windows(query.len()).any(|s| s == query).then_some(0);
    }
    // Byte subsequence matching preserves arbitrary history bytes. Prefer compact
    // matches; recency is the tie-breaker. No case folding or hidden acceptance.
    let mut next = 0;
    let mut first = 0;
    let mut last = 0;
    for &b in query {
        let at = line[next..].iter().position(|&c| c == b)? + next;
        if next == 0 {
            first = at;
        }
        last = at;
        next = at + 1;
    }
    Some(last - first + 1 - query.len())
}
