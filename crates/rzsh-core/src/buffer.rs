use unicode_segmentation::UnicodeSegmentation;

#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct Buffer {
    pub bytes: Vec<u8>,
    pub cursor: usize,
    pub(crate) undo: Vec<(Vec<u8>, usize)>,
    pub(crate) redo: Vec<(Vec<u8>, usize)>,
}

impl Buffer {
    pub fn checkpoint(&mut self) {
        self.undo.push((self.bytes.clone(), self.cursor));
        if self.undo.len() > 200 {
            self.undo.remove(0);
        }
        self.redo.clear();
    }
    pub fn replace(&mut self, range: std::ops::Range<usize>, bytes: &[u8]) {
        self.checkpoint();
        self.cursor = range.start + bytes.len();
        self.bytes.splice(range, bytes.iter().copied());
        // Insertion can join an adjacent combining mark or ZWJ sequence.
        if self.cursor < self.bytes.len() {
            self.cursor = self
                .boundaries()
                .into_iter()
                .find(|&i| i >= self.cursor)
                .unwrap_or(self.bytes.len());
        }
    }
    pub fn insert(&mut self, bytes: &[u8]) {
        self.replace(self.cursor..self.cursor, bytes);
    }
    pub fn set(&mut self, bytes: Vec<u8>) {
        self.checkpoint();
        self.cursor = bytes.len();
        self.bytes = bytes;
    }
    pub fn boundaries(&self) -> Vec<usize> {
        let mut out = vec![0];
        let mut offset = 0;
        while offset < self.bytes.len() {
            let rest = &self.bytes[offset..];
            let valid = match std::str::from_utf8(rest) {
                Ok(_) => rest.len(),
                Err(e) => e.valid_up_to(),
            };
            if valid > 0 {
                let text = std::str::from_utf8(&rest[..valid]).unwrap();
                for (i, g) in text.grapheme_indices(true) {
                    out.push(offset + i + g.len());
                }
                offset += valid;
            } else {
                offset += 1;
                out.push(offset);
            }
        }
        out
    }
    pub fn left(&mut self) {
        self.cursor = self
            .boundaries()
            .into_iter()
            .rev()
            .find(|&i| i < self.cursor)
            .unwrap_or(0);
    }
    pub fn right(&mut self) {
        self.cursor = self
            .boundaries()
            .into_iter()
            .find(|&i| i > self.cursor)
            .unwrap_or(self.bytes.len());
    }
    pub fn backspace(&mut self) {
        let end = self.cursor;
        self.left();
        let start = self.cursor;
        self.cursor = end;
        if end != start {
            self.replace(start..end, &[]);
        }
    }
    pub fn delete(&mut self) {
        let start = self.cursor;
        self.right();
        let end = self.cursor;
        self.cursor = start;
        if start != end {
            self.replace(start..end, &[]);
        }
    }
    pub fn word_left(&mut self) {
        let bounds = self.boundaries();
        let mut i = bounds.partition_point(|&p| p < self.cursor);
        while self.cursor > 0 && self.bytes[self.cursor - 1].is_ascii_whitespace() {
            i -= 1;
            self.cursor = bounds[i];
        }
        while self.cursor > 0 && !self.bytes[self.cursor - 1].is_ascii_whitespace() {
            i -= 1;
            self.cursor = bounds[i];
        }
    }
    pub fn word_right(&mut self) {
        let bounds = self.boundaries();
        let mut i = bounds.partition_point(|&p| p <= self.cursor);
        while self.cursor < self.bytes.len() && !self.bytes[self.cursor].is_ascii_whitespace() {
            self.cursor = bounds[i];
            i += 1;
        }
        while self.cursor < self.bytes.len() && self.bytes[self.cursor].is_ascii_whitespace() {
            self.cursor = bounds[i];
            i += 1;
        }
    }
    pub fn undo(&mut self) {
        if let Some((bytes, cursor)) = self.undo.pop() {
            self.redo.push((self.bytes.clone(), self.cursor));
            self.bytes = bytes;
            self.cursor = cursor;
        }
    }
    pub fn redo(&mut self) {
        if let Some((bytes, cursor)) = self.redo.pop() {
            self.undo.push((self.bytes.clone(), self.cursor));
            self.bytes = bytes;
            self.cursor = cursor;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn word_motion_across_long_unicode_and_raw_byte_words() {
        let mut b = Buffer::default();
        let word = "界e\u{301}👩‍💻".repeat(4096).into_bytes();
        b.insert(b"first \t");
        let start = b.cursor;
        b.insert(&word);
        b.insert(&[255]);
        let end = b.cursor;
        b.insert(b" \n tail");
        b.word_left();
        assert_eq!(&b.bytes[b.cursor..], b"tail");
        b.word_left();
        assert_eq!(b.cursor, start);
        b.word_right();
        assert_eq!(&b.bytes[b.cursor..], b"tail");
        b.cursor = end;
        b.word_left();
        assert_eq!(b.cursor, start);
        b.word_left();
        assert_eq!(b.cursor, 0);
        b.word_left();
        b.word_right();
        assert_eq!(b.cursor, start);
        b.cursor = b.bytes.len();
        b.word_right();
        assert_eq!(b.cursor, b.bytes.len());
    }
    #[test]
    fn unicode_and_invalid_bytes_roundtrip() {
        let mut b = Buffer::default();
        b.insert("a👩‍💻e\u{301}".as_bytes());
        b.insert(&[255]);
        let original = b.bytes.clone();
        b.backspace();
        b.backspace();
        assert_eq!(b.bytes, "a👩‍💻".as_bytes());
        b.undo();
        b.undo();
        assert_eq!(b.bytes, original);
        b.left();
        b.left();
        b.left();
        assert_eq!(b.cursor, 1);
        b.redo();
        assert_eq!(b.bytes.last(), Some(&0x81));
    }
    #[test]
    fn deterministic_edit_sequences_keep_valid_cursors() {
        let mut b = Buffer::default();
        let mut seed = 0x5eed_u64;
        let inserts: &[&[u8]] = &[
            b"x",
            b" ",
            b"\n",
            "界".as_bytes(),
            "\u{301}".as_bytes(),
            "👩‍💻".as_bytes(),
            &[255],
        ];
        for _ in 0..4000 {
            seed = seed.wrapping_mul(6364136223846793005).wrapping_add(1);
            match (seed >> 32) % 10 {
                0..=2 => b.insert(inserts[(seed as usize) % inserts.len()]),
                3 => b.left(),
                4 => b.right(),
                5 => b.backspace(),
                6 => b.delete(),
                7 => b.undo(),
                8 => b.redo(),
                _ => b.word_left(),
            }
            assert!(b.cursor <= b.bytes.len());
            assert!(
                b.boundaries().contains(&b.cursor),
                "cursor {} in {:?}",
                b.cursor,
                b.bytes
            );
        }
    }
}
