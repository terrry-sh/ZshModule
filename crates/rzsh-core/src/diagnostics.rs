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
