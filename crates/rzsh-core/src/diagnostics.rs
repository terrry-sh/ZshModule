pub struct Inspection {
    pub status: i32,
    pub range: std::ops::Range<usize>,
    pub message: Vec<u8>,
}
impl Inspection {
    pub fn from_parser(input: &[u8], status: i32, line: usize, mut message: Vec<u8>) -> Self {
        // Alias expansion changes token lengths. Report the whole original
        // byte line for syntax errors, and EOF for incomplete input.
        let range = if status == 1 {
            input.len()..input.len()
        } else {
            let start = input
                .split_inclusive(|b| *b == b'\n')
                .take(line.saturating_sub(1))
                .map(<[u8]>::len)
                .sum::<usize>();
            let len = input[start..].iter().take_while(|&&b| b != b'\n').count();
            start..start + len
        };
        if status != 0 && message.is_empty() {
            message = if status == 1 {
                b"incomplete input".to_vec()
            } else {
                b"invalid syntax".to_vec()
            };
        }
        Self {
            status,
            range,
            message,
        }
    }
    pub fn row(&self) -> String {
        if self.status == 0 {
            return "Syntax complete".into();
        }
        let message = if self.message.is_empty() {
            if self.status == 1 {
                "incomplete input".into()
            } else {
                "invalid syntax".into()
            }
        } else {
            crate::terminal::visible(&self.message)
                .replace('\n', " ")
                .trim()
                .to_string()
        };
        format!(
            "{} ({}): {}",
            if self.status == 1 {
                "Incomplete"
            } else {
                "Invalid"
            },
            if self.status == 1 { "EOF" } else { "line" },
            message
        )
    }
}
/// Serialize a Zsh probe without exposing terminal control bytes in diagnostics.
pub fn probe_json(status: i32, start: usize, end: usize, message: &[u8]) -> String {
    let status = match status {
        0 => "complete",
        1 => "incomplete",
        _ => "invalid",
    };
    serde_json::json!({
        "status": status,
        "diagnostic": if status == "complete" { serde_json::Value::Null } else {
            serde_json::json!({"start": start, "end": end,
                "precision": if status == "incomplete" { "eof" } else { "line" },
                "message": String::from_utf8_lossy(message).trim()})
        }
    })
    .to_string()
}
