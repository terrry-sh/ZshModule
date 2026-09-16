pub struct Inspection {
    pub status: i32,
    pub range: std::ops::Range<usize>,
    pub message: Vec<u8>,
}
impl Inspection {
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
