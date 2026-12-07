use unicode_segmentation::UnicodeSegmentation;

#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct Buffer {
    pub bytes: Vec<u8>,
    pub cursor: usize,
    pub(crate) preferred_column: Option<usize>,
    pub(crate) undo: Vec<(Vec<u8>, usize)>,
    pub(crate) redo: Vec<(Vec<u8>, usize)>,
}

impl Buffer {
    pub fn checkpoint(&mut self) {
        self.reset_column();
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
        grapheme_boundaries(&self.bytes)
    }
    pub fn reset_column(&mut self) {
        self.preferred_column = None;
    }
    /// Content bounds, excluding the newline. A cursor on a newline belongs to
    /// the preceding line; EOF after a newline is a distinct empty final line.
    fn line_bounds(&self) -> (usize, usize) {
        let start = self.bytes[..self.cursor]
            .iter()
            .rposition(|&byte| byte == b'\n')
            .map_or(0, |at| at + 1);
        let end = self.bytes[self.cursor..]
            .iter()
            .position(|&byte| byte == b'\n')
            .map_or(self.bytes.len(), |at| self.cursor + at);
        (start, end)
    }
    fn edit_lines(&mut self, range: std::ops::Range<usize>, text: &[u8], cursor: usize) {
        self.checkpoint();
        self.bytes.splice(range, text.iter().copied());
        self.cursor = cursor;
        // Newline is a grapheme separator except for CRLF. If moving/duplicating
        // an EOF line ending in raw CR joins it to LF, clamp before CR rather
        // than leaving the cursor inside that new grapheme.
        if self.cursor > 0
            && self.bytes.get(self.cursor) == Some(&b'\n')
            && self.bytes[self.cursor - 1] == b'\r'
        {
            self.cursor -= 1;
        }
    }
    /// Duplicate the whole logical line below itself, following the copy at the
    /// same byte offset. Keep existing separators; add exactly one newline.
    pub fn duplicate_line(&mut self) {
        let (start, end) = self.line_bounds();
        let offset = self.cursor - start;
        let copy = [b"\n".as_slice(), &self.bytes[start..end]].concat();
        self.edit_lines(end..end, &copy, end + 1 + offset);
    }
    /// Swap line contents across one separator. An outer-boundary no-op keeps
    /// the entire buffer (including undo/redo and column preference) unchanged.
    pub fn move_line(&mut self, up: bool) -> bool {
        let (start, end) = self.line_bounds();
        let offset = self.cursor - start;
        if up {
            if start == 0 {
                return false;
            }
            let previous_end = start - 1;
            let previous_start = self.bytes[..previous_end]
                .iter()
                .rposition(|&byte| byte == b'\n')
                .map_or(0, |at| at + 1);
            let text = [
                &self.bytes[start..end],
                b"\n",
                &self.bytes[previous_start..previous_end],
            ]
            .concat();
            self.edit_lines(previous_start..end, &text, previous_start + offset);
        } else {
            if end == self.bytes.len() {
                return false;
            }
            let next_start = end + 1;
            let next_end = self.bytes[next_start..]
                .iter()
                .position(|&byte| byte == b'\n')
                .map_or(self.bytes.len(), |at| next_start + at);
            let text = [
                &self.bytes[next_start..next_end],
                b"\n",
                &self.bytes[start..end],
            ]
            .concat();
            self.edit_lines(
                start..next_end,
                &text,
                start + next_end - next_start + 1 + offset,
            );
        }
        true
    }
    /// Insert an empty logical line, without indentation, and put the cursor at
    /// its start. Both variants add exactly one newline, even in an empty draft.
    pub fn insert_line(&mut self, above: bool) {
        let (start, end) = self.line_bounds();
        let at = if above { start } else { end };
        self.edit_lines(at..at, b"\n", if above { start } else { end + 1 });
    }
    /// Move between logical lines, not soft-wrapped screen rows. Prompt prefixes
    /// are excluded from the natural display column, so resize cannot change it.
    /// Return false at an outer boundary; callers decide whether to use history.
    pub fn vertical(&mut self, up: bool) -> bool {
        let start = self.bytes[..self.cursor]
            .iter()
            .rposition(|&c| c == b'\n')
            .map_or(0, |i| i + 1);
        let (next, end) = if up && start > 0 {
            let end = start - 1;
            let next = self.bytes[..end]
                .iter()
                .rposition(|&c| c == b'\n')
                .map_or(0, |i| i + 1);
            (next, end)
        } else if !up {
            let Some(end) = self.bytes[self.cursor..].iter().position(|&c| c == b'\n') else {
                return false;
            };
            let next = self.cursor + end + 1;
            let end = self.bytes[next..]
                .iter()
                .position(|&c| c == b'\n')
                .map_or(self.bytes.len(), |i| next + i);
            (next, end)
        } else {
            return false;
        };
        let preferred = *self.preferred_column.get_or_insert_with(|| {
            let line = &self.bytes[start..self.cursor];
            grapheme_boundaries(line)
                .windows(2)
                .map(|pair| crate::terminal::input_width(&line[pair[0]..pair[1]]))
                .sum()
        });
        let line = &self.bytes[next..end];
        let mut column = 0;
        self.cursor = next;
        for pair in grapheme_boundaries(line).windows(2) {
            let cells = crate::terminal::input_width(&line[pair[0]..pair[1]]);
            if column + cells > preferred {
                break;
            }
            column += cells;
            self.cursor = next + pair[1];
        }
        true
    }
    pub fn left(&mut self) {
        self.reset_column();
        self.cursor = self
            .boundaries()
            .into_iter()
            .rev()
            .find(|&i| i < self.cursor)
            .unwrap_or(0);
    }
    pub fn right(&mut self) {
        self.reset_column();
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
        self.reset_column();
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
        self.reset_column();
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
        self.reset_column();
        if let Some((bytes, cursor)) = self.undo.pop() {
            self.redo.push((self.bytes.clone(), self.cursor));
            self.bytes = bytes;
            self.cursor = cursor;
        }
    }
    pub fn redo(&mut self) {
        self.reset_column();
        if let Some((bytes, cursor)) = self.redo.pop() {
            self.undo.push((self.bytes.clone(), self.cursor));
            self.bytes = bytes;
            self.cursor = cursor;
        }
    }
}

pub(crate) fn grapheme_boundaries(bytes: &[u8]) -> Vec<usize> {
    let mut out = vec![0];
    let mut offset = 0;
    while offset < bytes.len() {
        let rest = &bytes[offset..];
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

#[cfg(test)]
mod tests {
    use super::*;

    #[derive(Clone, Copy, Debug)]
    enum LineEdit {
        Duplicate,
        Up,
        Down,
        Above,
        Below,
    }
    fn apply_line_edit(b: &mut Buffer, edit: LineEdit) -> bool {
        match edit {
            LineEdit::Duplicate => b.duplicate_line(),
            LineEdit::Up => return b.move_line(true),
            LineEdit::Down => return b.move_line(false),
            LineEdit::Above => b.insert_line(true),
            LineEdit::Below => b.insert_line(false),
        }
        true
    }
    // Independent split/join oracle: operations act on line contents, not on the
    // implementation's in-place byte ranges.
    fn line_oracle(bytes: &[u8], cursor: usize, edit: LineEdit) -> Option<(Vec<u8>, usize)> {
        let mut lines: Vec<Vec<u8>> = bytes.split(|&byte| byte == b'\n').map(Vec::from).collect();
        let mut index = bytes[..cursor]
            .iter()
            .filter(|&&byte| byte == b'\n')
            .count();
        let mut offset = cursor
            - lines[..index]
                .iter()
                .map(|line| line.len() + 1)
                .sum::<usize>();
        match edit {
            LineEdit::Duplicate => {
                lines.insert(index + 1, lines[index].clone());
                index += 1;
            }
            LineEdit::Up if index == 0 => return None,
            LineEdit::Up => {
                lines.swap(index, index - 1);
                index -= 1;
            }
            LineEdit::Down if index + 1 == lines.len() => return None,
            LineEdit::Down => {
                lines.swap(index, index + 1);
                index += 1;
            }
            LineEdit::Above => {
                lines.insert(index, vec![]);
                offset = 0;
            }
            LineEdit::Below => {
                index += 1;
                lines.insert(index, vec![]);
                offset = 0;
            }
        }
        let joined = lines.join(b"\n".as_slice());
        let desired = lines[..index]
            .iter()
            .map(|line| line.len() + 1)
            .sum::<usize>()
            + offset;
        let cursor = grapheme_boundaries(&joined)
            .into_iter()
            .rev()
            .find(|&at| at <= desired)
            .unwrap();
        Some((joined, cursor))
    }

    #[test]
    fn atomic_line_edits_match_split_join_at_every_grapheme_and_undo_once() {
        let fixtures: &[&[u8]] = &[
            b"",
            b"a",
            b"a\n",
            b"\na",
            b"\n",
            b"\n\n",
            b"one\ntwo\nlast",
            b"one\n\nlast\n",
            b"same\nsame",
            b"\r",
            b"a\n\r",
            b"\r\nb",
            "A界e\u{301}👩‍💻Z\nx\n\nA界e\u{301}👩‍💻Z".as_bytes(),
            b"a\t\xffZ\nb\t\xfeQ\n",
        ];
        for &bytes in fixtures {
            for cursor in grapheme_boundaries(bytes) {
                for edit in [
                    LineEdit::Duplicate,
                    LineEdit::Up,
                    LineEdit::Down,
                    LineEdit::Above,
                    LineEdit::Below,
                ] {
                    let mut b = Buffer {
                        bytes: bytes.to_vec(),
                        cursor,
                        preferred_column: Some(99),
                        undo: vec![(b"earlier".to_vec(), 3)],
                        redo: vec![(b"later".to_vec(), 2)],
                    };
                    let original = b.clone();
                    let expected = line_oracle(bytes, cursor, edit);
                    let changed = apply_line_edit(&mut b, edit);
                    assert_eq!(changed, expected.is_some(), "{bytes:?} {cursor} {edit:?}");
                    let Some((expected_bytes, expected_cursor)) = expected else {
                        assert_eq!(b, original, "boundary no-op changed stacks/column");
                        continue;
                    };
                    assert_eq!(
                        (&b.bytes, b.cursor),
                        (&expected_bytes, expected_cursor),
                        "{bytes:?} {cursor} {edit:?}"
                    );
                    assert!(b.boundaries().contains(&b.cursor));
                    assert_eq!(b.preferred_column, None);
                    assert_eq!(b.undo.len(), original.undo.len() + 1);
                    assert!(b.redo.is_empty());
                    b.undo();
                    assert_eq!((&b.bytes, b.cursor), (&original.bytes, original.cursor));
                    assert_eq!(b.undo, original.undo);
                    b.redo();
                    assert_eq!((&b.bytes, b.cursor), (&expected_bytes, expected_cursor));
                }
            }
        }
    }

    #[test]
    fn explicit_terminal_newline_and_paste_stack_contracts() {
        let mut b = Buffer::default();
        b.insert(b"first\nlast");
        b.cursor = 8;
        b.duplicate_line();
        assert_eq!(
            (&b.bytes[..], b.cursor),
            (b"first\nlast\nlast".as_slice(), 13)
        );
        b.undo();
        assert_eq!((&b.bytes[..], b.cursor), (b"first\nlast".as_slice(), 8));
        b.undo(); // The original paste remains exactly one edit.
        assert_eq!((&b.bytes[..], b.cursor), (b"".as_slice(), 0));
        b.redo();
        assert_eq!((&b.bytes[..], b.cursor), (b"first\nlast".as_slice(), 8));
        b.redo();
        assert_eq!(
            (&b.bytes[..], b.cursor),
            (b"first\nlast\nlast".as_slice(), 13)
        );
        b.set(b"a\n".to_vec());
        assert!(b.move_line(true)); // Move the empty final line above "a".
        assert_eq!((&b.bytes[..], b.cursor), (b"\na".as_slice(), 0));
        assert!(!b.move_line(true));
        assert!(b.move_line(false));
        assert_eq!((&b.bytes[..], b.cursor), (b"a\n".as_slice(), 2));
    }

    #[test]
    fn vertical_preserves_display_column_across_short_and_empty_lines() {
        let mut b = Buffer::default();
        let line = "A界e\u{301}👩‍💻Z";
        b.insert(format!("{line}\nx\n\n{line}").as_bytes());
        let end = b.cursor;
        for expected in [line.len() + 3, line.len() + 2, line.len()] {
            assert!(b.vertical(true));
            assert_eq!(b.cursor, expected);
        }
        assert_eq!(b.preferred_column, Some(7));
        assert!(!b.vertical(true));
        assert!(b.vertical(false));
        assert!(b.vertical(false));
        assert!(b.vertical(false));
        assert_eq!(b.cursor, end);
        assert!(!b.vertical(false));
    }
    #[test]
    fn vertical_clamps_before_wide_graphemes_and_safe_byte_displays() {
        for middle in ["界z".as_bytes(), b"\tz", &[255, b'z'], "👩‍💻z".as_bytes()] {
            let mut b = Buffer::default();
            b.insert(&[b"abc\n".as_slice(), middle, b"\nabc"].concat());
            b.left();
            b.left(); // preferred column 1, inside the target's first display glyph.
            assert!(b.vertical(true));
            assert_eq!(b.cursor, 4);
            assert!(b.vertical(true));
            assert_eq!(b.cursor, 1);
            assert!(b.boundaries().contains(&b.cursor));
        }
        for middle in [b"\tz".as_slice(), &[255, b'z']] {
            let mut b = Buffer::default();
            b.insert(&[b"abcde\n".as_slice(), middle, b"\nabcde"].concat());
            b.left(); // Four cells: exactly after the escaped byte/tab.
            assert!(b.vertical(true));
            assert_eq!(b.cursor, 7);
        }
    }
    #[test]
    fn horizontal_actions_edits_undo_and_history_replacement_reset_column() {
        let mut b = Buffer::default();
        b.insert(b"abcdef\nx\nabcdef");
        assert!(b.vertical(true));
        b.left();
        assert!(b.vertical(false));
        assert_eq!(b.cursor, 9);
        b.word_right();
        assert!(b.vertical(true));
        b.insert(b"Y");
        assert!(b.vertical(false));
        assert_eq!(b.cursor, 12);
        b.undo();
        assert_eq!(b.cursor, 8);
        assert!(b.vertical(false));
        assert_eq!(b.cursor, 10);
        b.redo();
        assert_eq!(b.cursor, 12);
        assert!(!b.vertical(false));
        assert!(b.vertical(true));
        assert_eq!(b.cursor, 9);
        assert!(b.vertical(false));
        assert_eq!(b.cursor, 12);
        b.set(b"history\nx".to_vec());
        assert!(b.vertical(true));
        assert_eq!(b.cursor, 1);
        b.reset_column();
        b.cursor = 0;
        assert!(b.vertical(false));
        assert_eq!(b.cursor, 8);
    }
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
            match (seed >> 32) % 12 {
                0..=2 => b.insert(inserts[(seed as usize) % inserts.len()]),
                3 => b.left(),
                4 => b.right(),
                5 => b.backspace(),
                6 => b.delete(),
                7 => b.undo(),
                8 => b.redo(),
                9 => b.word_left(),
                10 => {
                    b.vertical(true);
                }
                _ => {
                    b.vertical(false);
                }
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
