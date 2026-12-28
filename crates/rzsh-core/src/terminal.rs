//! Terminal ownership is scoped to one editor request. Zsh retains signals/jobs.
use crate::config::PromptPreset;
use crate::prompt::Header;
use std::{
    collections::VecDeque,
    io,
    time::{Duration, Instant},
};
use unicode_width::UnicodeWidthStr;
#[derive(Debug, PartialEq, Eq)]
pub enum Key {
    Text(Vec<u8>),
    Paste(Vec<u8>),
    PasteStatus(&'static str),
    Ctrl(u8),
    Alt(u8),
    Left,
    Right,
    Up,
    Down,
    PageUp,
    PageDown,
    Home,
    End,
    Delete,
    Tab,
    BackTab,
    // Semantic actions only; no terminal byte sequence decodes to these keys.
    CompleteRefresh,
    RecentDirectory,
    RecentDirectoryInsert,
    PreviousLine,
    NextLine,
    DuplicateLine,
    MoveLineUp,
    MoveLineDown,
    InsertLineAbove,
    InsertLineBelow,
    Enter,
    Escape,
    Eof,
}
const PASTE_END: &[u8; 6] = b"\x1b[201~";
const PASTE_LIMIT: usize = 1024 * 1024;
const PASTE_BATCH: usize = 4096;

struct Paste {
    bytes: Vec<u8>,
    end_match: usize,
    started: Instant,
    discarded: bool,
}
pub struct Terminal {
    pub fd: i32,
    saved: libc::termios,
    pending: VecDeque<u8>,
    paste: Option<Paste>,
}
impl Terminal {
    pub fn new(fd: i32) -> io::Result<Self> {
        unsafe {
            let mut saved = std::mem::zeroed();
            if libc::tcgetattr(fd, &mut saved) != 0 {
                return Err(io::Error::last_os_error());
            }
            let mut raw = saved;
            libc::cfmakeraw(&mut raw);
            if libc::tcsetattr(fd, libc::TCSANOW, &raw) != 0 {
                return Err(io::Error::last_os_error());
            }
            let t = Self {
                fd,
                saved,
                pending: VecDeque::new(),
                paste: None,
            };
            t.write(b"\x1b[?2004h");
            Ok(t)
        }
    }
    pub fn write(&self, mut s: &[u8]) {
        while !s.is_empty() {
            let n = unsafe { libc::write(self.fd, s.as_ptr().cast(), s.len()) };
            if n > 0 {
                s = &s[n as usize..]
            } else if io::Error::last_os_error().kind() != io::ErrorKind::Interrupted {
                break;
            }
        }
    }
    pub fn dimensions(&self) -> (usize, usize) {
        unsafe {
            let mut size: libc::winsize = std::mem::zeroed();
            libc::ioctl(self.fd, libc::TIOCGWINSZ, &mut size);
            (
                if size.ws_col > 1 {
                    size.ws_col as usize
                } else {
                    80
                },
                if size.ws_row > 1 {
                    size.ws_row as usize
                } else {
                    24
                },
            )
        }
    }
    /// Inspect readiness without taking bytes that may belong to the next command.
    pub fn input_waiting(&self) -> bool {
        if !self.pending.is_empty() {
            return true;
        }
        let mut fd = libc::pollfd {
            fd: self.fd,
            events: libc::POLLIN,
            revents: 0,
        };
        unsafe { libc::poll(&mut fd, 1, 0) > 0 && fd.revents & libc::POLLIN != 0 }
    }
    fn read_input(&mut self, bytes: &mut [u8], ms: i32) -> io::Result<usize> {
        if !self.pending.is_empty() {
            let count = bytes.len().min(self.pending.len());
            for (out, byte) in bytes.iter_mut().zip(self.pending.drain(..count)) {
                *out = byte;
            }
            return Ok(count);
        }
        let mut p = libc::pollfd {
            fd: self.fd,
            events: libc::POLLIN,
            revents: 0,
        };
        let n = unsafe { libc::poll(&mut p, 1, ms) };
        if n < 0 {
            if io::Error::last_os_error().kind() == io::ErrorKind::Interrupted {
                return Ok(0);
            }
            return Err(io::Error::last_os_error());
        }
        if n == 0 {
            return Ok(0);
        }
        let n = unsafe { libc::read(self.fd, bytes.as_mut_ptr().cast(), bytes.len()) };
        if n == 0 {
            return Err(io::Error::new(
                io::ErrorKind::UnexpectedEof,
                "terminal closed",
            ));
        }
        if n < 0 {
            let error = io::Error::last_os_error();
            return if error.kind() == io::ErrorKind::Interrupted {
                Ok(0)
            } else {
                Err(error)
            };
        }
        Ok(n as usize)
    }
    fn byte(&mut self, ms: i32) -> io::Result<Option<u8>> {
        // Leave input for the command Zsh is about to run in the terminal.
        let mut byte = [0];
        Ok((self.read_input(&mut byte, ms)? != 0).then_some(byte[0]))
    }
    fn paste_key(&mut self) -> io::Result<Option<Key>> {
        let mut paste = self.paste.take().unwrap();
        if !paste.discarded && paste.started.elapsed() > Duration::from_secs(30) {
            paste.discarded = true;
            paste.bytes.clear();
            self.paste = Some(paste);
            return Ok(Some(Key::PasteStatus(
                "Paste timed out; discarding until its end marker.",
            )));
        }
        // Return regularly so Zsh can process signals and provider deadlines.
        let mut remaining = PASTE_BATCH;
        let mut bytes = [0; PASTE_END.len()];
        while remaining != 0 {
            // A read may reach the earliest possible end marker but never pass
            // it, so input queued after the paste remains available to Zsh.
            let count = remaining.min(PASTE_END.len() - paste.end_match);
            let read = self.read_input(
                &mut bytes[..count],
                if remaining == PASTE_BATCH { 30 } else { 0 },
            )?;
            if read == 0 {
                break;
            }
            remaining -= read;
            for &byte in &bytes[..read] {
                paste.end_match = if byte == PASTE_END[paste.end_match] {
                    paste.end_match + 1
                } else {
                    // The marker begins with ESC and contains no other ESC.
                    usize::from(byte == PASTE_END[0])
                };
            }
            if !paste.discarded {
                paste.bytes.extend_from_slice(&bytes[..read]);
            }
            if paste.end_match == PASTE_END.len() {
                return if paste.discarded || paste.bytes.len() - PASTE_END.len() > PASTE_LIMIT {
                    Ok(Some(Key::PasteStatus("Paste discarded.")))
                } else {
                    paste.bytes.truncate(paste.bytes.len() - PASTE_END.len());
                    Ok(Some(Key::Paste(paste.bytes)))
                };
            }
            if !paste.discarded && paste.bytes.len() - paste.end_match > PASTE_LIMIT {
                paste.discarded = true;
                paste.bytes.clear();
                self.paste = Some(paste);
                return Ok(Some(Key::PasteStatus(
                    "Paste exceeds 1 MiB; discarding until its end marker.",
                )));
            }
        }
        self.paste = Some(paste);
        Ok(None)
    }
    pub fn key(&mut self) -> io::Result<Option<Key>> {
        if self.paste.is_some() {
            return self.paste_key();
        }
        let Some(c) = self.byte(30)? else {
            return Ok(None);
        };
        Ok(Some(match c {
            9 => Key::Tab,
            10 | 13 => Key::Enter,
            127 => Key::Ctrl(8),
            0..=26 | 28..=31 => Key::Ctrl(c),
            27 => {
                let Some(next) = self.byte(30)? else {
                    return Ok(Some(Key::Escape));
                };
                if next != b'[' && next != b'O' {
                    Key::Alt(next)
                } else {
                    let mut seq = vec![next];
                    while seq.len() < 32 {
                        let Some(b) = self.byte(30)? else { break };
                        seq.push(b);
                        if (0x40..=0x7e).contains(&b) {
                            break;
                        }
                    }
                    match seq.as_slice() {
                        b"[A" | b"OA" => Key::Up,
                        b"[B" | b"OB" => Key::Down,
                        b"[C" | b"OC" => Key::Right,
                        b"[D" | b"OD" => Key::Left,
                        b"[H" | b"OH" | b"[1~" => Key::Home,
                        b"[F" | b"OF" | b"[4~" => Key::End,
                        b"[3~" => Key::Delete,
                        b"[5~" => Key::PageUp,
                        b"[6~" => Key::PageDown,
                        b"[Z" => Key::BackTab,
                        b"[1;3C" | b"[1;5C" => Key::Alt(b'f'),
                        b"[1;3D" | b"[1;5D" => Key::Alt(b'b'),
                        b"[200~" => {
                            self.paste = Some(Paste {
                                bytes: vec![],
                                end_match: 0,
                                started: Instant::now(),
                                discarded: false,
                            });
                            return Ok(None);
                        }
                        _ => Key::Escape,
                    }
                }
            }
            _ => {
                let mut text = vec![c];
                let extra = if c & 0xe0 == 0xc0 {
                    1
                } else if c & 0xf0 == 0xe0 {
                    2
                } else if c & 0xf8 == 0xf0 {
                    3
                } else {
                    0
                };
                for _ in 0..extra {
                    if let Some(b) = self.byte(10)? {
                        if b & 0xc0 == 0x80 {
                            text.push(b)
                        } else {
                            self.pending.push_front(b);
                            break;
                        }
                    }
                }
                Key::Text(text)
            }
        }))
    }
    pub fn cooked<F, T>(&self, f: F) -> T
    where
        F: FnOnce() -> T,
    {
        self.write(b"\x1b[0m\x1b[?2004l\r\n");
        unsafe {
            libc::tcsetattr(self.fd, libc::TCSANOW, &self.saved);
        }
        let result = f();
        unsafe {
            let mut raw = self.saved;
            libc::cfmakeraw(&mut raw);
            libc::tcsetattr(self.fd, libc::TCSANOW, &raw);
        }
        self.write(b"\x1b[?2004h");
        result
    }
}
impl Drop for Terminal {
    fn drop(&mut self) {
        self.write(b"\x1b[0m\x1b[?2004l");
        unsafe {
            libc::tcsetattr(self.fd, libc::TCSANOW, &self.saved);
        }
    }
}
/// Untrusted bytes never become terminal controls. Invalid bytes remain reversible in the buffer.
pub fn visible(bytes: &[u8]) -> String {
    let mut out = String::new();
    let mut pos = 0;
    while pos < bytes.len() {
        match std::str::from_utf8(&bytes[pos..]) {
            Ok(s) => {
                for c in s.chars() {
                    if c.is_control() {
                        out.push_str(&format!("\\x{:02x}", c as u32))
                    } else {
                        out.push(c)
                    }
                }
                break;
            }
            Err(e) => {
                let n = e.valid_up_to();
                if n > 0 {
                    out.push_str(&visible(&bytes[pos..pos + n]));
                    pos += n
                } else {
                    out.push_str(&format!("\\x{:02x}", bytes[pos]));
                    pos += 1
                }
            }
        }
    }
    out
}
/// Natural cell width of one input grapheme, using the renderer's safe display
/// projection (including escaped tabs/control bytes and invalid UTF-8).
pub(crate) fn input_width(bytes: &[u8]) -> usize {
    input_display(bytes).width()
}
fn input_display(bytes: &[u8]) -> std::borrow::Cow<'_, str> {
    match std::str::from_utf8(bytes) {
        Ok(text) if !text.chars().any(char::is_control) => text.into(),
        _ => visible(bytes).into(),
    }
}
/// A complete immutable view of the current editor state.
#[derive(Clone, Copy)]
pub struct Frame<'a> {
    pub header: &'a Header,
    pub right: &'a Header,
    pub marker: &'a str,
    pub marker_color: Option<&'a str>,
    pub prompt: PromptPreset,
    pub prompt_failed: bool,
    pub bytes: &'a [u8],
    pub cursor: usize,
    pub suggestion: &'a [u8],
    pub menu: &'a [String],
    pub highlight: bool,
    pub highlight_incomplete: bool,
    pub live_diagnostics: &'a [std::ops::Range<usize>],
    pub light: bool,
    pub diagnostic: Option<&'a std::ops::Range<usize>>,
}
struct Layout {
    lines: Vec<String>,
    caret: (usize, usize),
}
fn clipped(text: &str, width: usize, keep_end: bool) -> String {
    use unicode_segmentation::UnicodeSegmentation;
    if text.width() <= width {
        return text.into();
    }
    let mut glyphs: Vec<&str> = text.graphemes(true).collect();
    if keep_end {
        glyphs.reverse();
    }
    let mut cells = 1;
    let mut kept = vec![];
    for g in glyphs {
        if cells + g.width() > width {
            break;
        }
        cells += g.width();
        kept.push(g);
    }
    if keep_end {
        kept.reverse();
        format!("…{}", kept.concat())
    } else {
        format!("{}…", kept.concat())
    }
}
impl Frame<'_> {
    fn layout(&self, cols: usize) -> Layout {
        use unicode_segmentation::UnicodeSegmentation;
        let width = cols.saturating_sub(1).max(1);
        let mut lines = vec![String::new()];
        let mut column = 0;
        let mut caret = (0, 0);
        fn append(lines: &mut Vec<String>, col: &mut usize, width: usize, text: &str, color: &str) {
            for g in text.graphemes(true) {
                if g == "\n" {
                    lines.push(String::new());
                    *col = 0;
                    continue;
                }
                // A terminal one cell wide cannot represent a wide glyph.
                let g = if g.width() > width { "?" } else { g };
                let cells = g.width();
                if *col + cells > width {
                    lines.push(String::new());
                    *col = 0;
                }
                let line = lines.last_mut().unwrap();
                line.push_str(color);
                line.push_str(g);
                if !color.is_empty() {
                    line.push_str("\x1b[0m");
                }
                *col += cells;
            }
        }
        let muted = if self.light {
            "\x1b[38;5;240m"
        } else {
            "\x1b[90m"
        };
        let has_header = !self.header.text.is_empty() || !self.right.text.is_empty();
        let mut inline_right = None;
        if has_header {
            let header_color = match (self.prompt, self.light) {
                (PromptPreset::Plain, _) => "",
                (PromptPreset::Compact, true) => "\x1b[1;38;5;23m",
                (PromptPreset::Compact, false) => "\x1b[1;38;5;80m",
                (PromptPreset::Classic, true) => "\x1b[1;38;5;24m",
                (PromptPreset::Classic, false) => "\x1b[1;38;5;81m",
            };
            // Reserve a separator, the marker and some space to start typing.
            let compact_width = width.saturating_sub(2 + self.marker.width() + 8);
            let inline = self.prompt == PromptPreset::Compact && compact_width >= 8;
            // Reserve space for the right side before styling. Compact draws
            // it only if the entire draft and suggestion leave a clear gap.
            let budget = if inline { compact_width } else { width };
            let left_min = self.header.text.width().min(8);
            let gap = if left_min == 0 { 0 } else { 2 };
            let right_budget = budget.saturating_sub(left_min + gap);
            let right = if right_budget == 0 || (inline && self.right.text.width() > right_budget) {
                String::new()
            } else {
                clipped(&self.right.text, right_budget, true)
            };
            let reserved = if right.is_empty() {
                0
            } else {
                right.width() + gap
            };
            let header = clipped(&self.header.text, budget - reserved, true);
            lines[0].push_str(&self.header.paint(&header, header_color));
            if inline {
                if !header.is_empty() {
                    lines[0].push_str("  ");
                    column = header.width() + 2;
                }
                if !right.is_empty() {
                    inline_right = Some((
                        width - right.width(),
                        self.right.paint(&right, header_color),
                    ));
                }
            } else {
                if !right.is_empty() {
                    lines[0].push_str(&" ".repeat(width - header.width() - right.width()));
                    lines[0].push_str(&self.right.paint(&right, header_color));
                }
                lines.push(String::new());
            }
        }
        let marker_color =
            if self.prompt == PromptPreset::Plain || (!has_header && self.marker_color.is_none()) {
                ""
            } else {
                match (self.light, self.prompt_failed) {
                    (true, true) => "\x1b[1;38;5;124m",
                    (false, true) => "\x1b[1;38;5;204m",
                    (true, false) => self.marker_color.unwrap_or("\x1b[1;38;5;22m"),
                    (false, false) => self.marker_color.unwrap_or("\x1b[1;38;5;114m"),
                }
            };
        append(&mut lines, &mut column, width, self.marker, marker_color);
        let bounds = crate::buffer::grapheme_boundaries(self.bytes);
        let tokens = if self.highlight {
            crate::syntax::tokens(self.bytes)
        } else {
            vec![]
        };
        let mut token_index = 0;
        for pair in bounds.windows(2) {
            let part = &self.bytes[pair[0]..pair[1]];
            let shown = if part == b"\n" {
                "\n... ".into()
            } else {
                input_display(part)
            };
            let next_width = shown
                .graphemes(true)
                .next()
                .map_or(0, UnicodeWidthStr::width)
                .min(width);
            if part != b"\n" && column + next_width > width {
                lines.push(String::new());
                column = 0;
            }
            if pair[0] == self.cursor {
                caret = (lines.len() - 1, column);
            }
            while token_index < tokens.len() && tokens[token_index].end <= pair[0] {
                token_index += 1;
            }
            let color = tokens
                .get(token_index)
                .filter(|t| t.start <= pair[0])
                .map_or("", |t| {
                    if (self.highlight_incomplete
                        && t.open_quote.is_some_and(|start| start <= pair[0]))
                        || self
                            .live_diagnostics
                            .iter()
                            .any(|range| range.contains(&pair[0]))
                    {
                        return if self.light {
                            "\x1b[4;38;5;124m"
                        } else {
                            "\x1b[4;38;5;204m"
                        };
                    }
                    match (t.kind, self.light) {
                        (1, false) => "\x1b[36m",
                        (1, true) => "\x1b[34m",
                        (2, false) => "\x1b[33m",
                        (2, true) => "\x1b[38;5;130m",
                        (3, _) => "\x1b[35m",
                        (4 | 5, _) => muted,
                        _ => "",
                    }
                });
            let color = if self
                .diagnostic
                .is_some_and(|range| range.contains(&pair[0]))
            {
                "\x1b[4;31m"
            } else {
                color
            };
            append(&mut lines, &mut column, width, &shown, color);
        }
        if self.cursor == self.bytes.len() {
            caret = (lines.len() - 1, column);
        }
        append(
            &mut lines,
            &mut column,
            width,
            &visible(self.suggestion),
            muted,
        );
        if let Some((start, right)) = inline_right
            && lines.len() == 1
            && column + 2 <= start
        {
            lines[0].push_str(&" ".repeat(start - column));
            lines[0].push_str(&right);
        }
        for entry in self.menu.iter().take(8) {
            lines.push(String::new());
            column = 0;
            append(
                &mut lines,
                &mut column,
                width,
                &clipped(entry, width, false),
                "",
            );
        }
        Layout { lines, caret }
    }
}
#[derive(Default)]
pub struct Renderer {
    cursor_row: usize,
}
impl Renderer {
    pub fn forget(&mut self) {
        self.cursor_row = 0;
    }
    pub fn draw(&mut self, t: &Terminal, frame: &Frame<'_>) {
        let (cols, height) = t.dimensions();
        let Layout { lines, caret } = frame.layout(cols);
        let start = caret.0.saturating_sub(height.saturating_sub(3));
        let end = (start + height.saturating_sub(1).max(1)).min(lines.len());
        self.draw_view(t, &lines[start..end], (caret.0 - start, caret.1));
    }

    pub fn draw_completion(
        &mut self,
        t: &Terminal,
        frame: &Frame<'_>,
        candidates: &[crate::protocol::Candidate],
        choices: &[usize],
        selected: usize,
    ) -> usize {
        let (cols, height) = t.dimensions();
        let Layout {
            mut lines,
            mut caret,
        } = Frame {
            menu: &[],
            ..*frame
        }
        .layout(cols);
        let budget = height.saturating_sub(1).max(1);
        // Keep the caret and, whenever the terminal permits it, a candidate
        // visible even when the draft alone would fill the viewport.
        let input_rows = lines.len().min(budget.saturating_sub(1).max(1));
        let start = caret.0.saturating_sub(input_rows - 1);
        lines.truncate(start + input_rows);
        lines.drain(..start);
        caret.0 -= start;

        let width = cols.saturating_sub(1).max(1);
        let chrome_rows = (budget - lines.len()).saturating_sub(1);
        lines.extend(
            frame
                .menu
                .iter()
                .take(chrome_rows)
                .map(|row| clipped(row, width, false)),
        );
        let visible_choices = budget - lines.len();
        let page_size = visible_choices.max(1);
        let first = selected / page_size * page_size;
        for (position, &index) in choices.iter().enumerate().skip(first).take(visible_choices) {
            let candidate = &candidates[index];
            let row = format!(
                "{} {}  {}",
                if position == selected { ">" } else { " " },
                visible(candidate.label.as_bytes()),
                visible(candidate.description.as_bytes()),
            );
            lines.push(clipped(&row, width, false));
        }
        self.draw_view(t, &lines, caret);
        page_size
    }

    fn draw_view(&mut self, t: &Terminal, lines: &[String], caret: (usize, usize)) {
        let mut output = String::from("\r");
        if self.cursor_row > 0 {
            output += &format!("\x1b[{}A", self.cursor_row);
        }
        output += "\x1b[J";
        output += &lines.join("\r\n");
        output += "\x1b[0m\r";
        let up = lines.len() - 1 - caret.0;
        if up > 0 {
            output += &format!("\x1b[{up}A");
        }
        if caret.1 > 0 {
            output += &format!("\x1b[{}C", caret.1);
        }
        t.write(output.as_bytes());
        self.cursor_row = caret.0;
    }
    pub fn finish(&mut self, t: &Terminal) {
        t.write(b"\x1b[0m\x1b[J\r\n");
        self.forget();
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    static EMPTY: Header = Header::EMPTY;
    fn frame(bytes: &[u8], cursor: usize) -> Frame<'_> {
        Frame {
            diagnostic: None,
            header: &EMPTY,
            right: &EMPTY,
            marker: "> ",
            marker_color: None,
            prompt: Default::default(),
            prompt_failed: false,
            bytes,
            cursor,
            suggestion: &[],
            menu: &[],
            highlight: false,
            highlight_incomplete: true,
            live_diagnostics: &[],
            light: false,
        }
    }
    #[test]
    fn wrapped_cursor_and_wide_graphemes() {
        let f = frame("abc界e\u{301}".as_bytes(), 3);
        let l = f.layout(7);
        assert_eq!(l.caret, (1, 0));
        assert_eq!(l.lines, ["> abc", "界e\u{301}"]);
        assert_eq!(frame(b"a\nb", 2).layout(20).caret, (1, 4));
        assert!(
            frame("界".as_bytes(), 0)
                .layout(2)
                .lines
                .iter()
                .all(|l| l.width() <= 1)
        );
    }
    #[test]
    fn logical_motion_and_rendering_share_input_cell_widths() {
        for glyph in ["界e\u{301}".as_bytes(), b"\t", &[255], b"\x1b"] {
            let mut b = crate::buffer::Buffer::default();
            b.insert(&[b"abcdef\n".as_slice(), glyph, b"\nabcdef"].concat());
            b.left();
            b.left(); // Four input cells, independent of the prompt prefix.
            assert!(b.vertical(true));
            let expected = input_width(glyph);
            assert_eq!(
                frame(&b.bytes, b.cursor).layout(80).caret,
                (1, 4 + expected)
            );
            assert!(b.vertical(true));
            assert_eq!(frame(&b.bytes, b.cursor).layout(80).caret, (0, 6));
        }
    }
    #[test]
    fn header_and_menu_stay_one_row_each() {
        let rows = ["A very long completion description".into()];
        let mut f = frame(b"x", 1);
        let mut header = Header::default();
        header.text = "/a/very/long/directory  exit 1".into();
        f.header = &header;
        f.menu = &rows;
        let l = f.layout(15);
        assert_eq!(l.lines.len(), 3);
        let header = l.lines[0]
            .strip_prefix("\x1b[1;38;5;81m")
            .unwrap()
            .strip_suffix("\x1b[0m")
            .unwrap();
        assert!(header.ends_with("exit 1"));
        assert!(header.width() < 15);
        assert!(l.lines[2].ends_with('…'));
        assert!(l.lines[2].width() < 15);
        assert_eq!(l.caret, (1, 3));
        assert!(l.lines[1].starts_with("\x1b[1;38;5;114m>\x1b[0m"));
        assert!(l.lines[1].ends_with("\x1b[0mx"));
        f.light = true;
        f.prompt_failed = true;
        let l = f.layout(15);
        assert!(l.lines[0].starts_with("\x1b[1;38;5;24m"));
        assert!(l.lines[1].starts_with("\x1b[1;38;5;124m>\x1b[0m"));
        assert_eq!(l.caret, (1, 3));
    }
    #[test]
    fn prompt_presets_keep_cursor_cells_and_leave_continuation_markers_alone() {
        let mut f = frame(b"x", 1);
        let mut header = Header::default();
        header.text = "~/界".into();
        f.header = &header;
        f.prompt = PromptPreset::Compact;
        assert_eq!(f.layout(40).caret, (0, 9));
        assert_eq!(f.layout(12).caret, (1, 3));
        f.prompt = PromptPreset::Plain;
        assert_eq!(f.layout(40).lines, ["~/界", "> x"]);
        f.prompt = PromptPreset::Compact;
        f.header = &EMPTY;
        f.marker = "quote> ";
        assert_eq!(f.layout(40).lines, ["quote> x"]);
    }
    #[test]
    fn right_side_yields_to_input_and_never_moves_the_cursor() {
        let mut left = Header::default();
        left.text = "界".into();
        let mut right = Header::default();
        right.text = "12:34".into();
        let mut f = frame(b"x", 1);
        f.header = &left;
        f.right = &right;
        f.prompt = PromptPreset::Plain;
        for width in 2..40 {
            let layout = f.layout(width);
            assert!(layout.lines[0].width() < width);
        }
        let layout = f.layout(24);
        assert_eq!(layout.lines[0].width(), 23);
        assert!(layout.lines[0].ends_with("12:34"));
        f.prompt = PromptPreset::Compact;
        assert_eq!(f.layout(24).caret, (0, 7));
        assert!(f.layout(24).lines[0].contains("12:34"));
        f.suggestion = b"0123456789";
        assert!(!f.layout(24).lines[0].contains("12:34"));
        assert_eq!(f.layout(24).caret, (0, 7));
    }
    #[test]
    fn control_bytes_cannot_become_terminal_sequences() {
        assert_eq!(visible(b"a\x1b[31m\xff\x07"), "a\\x1b[31m\\xff\\x07");
    }
}
