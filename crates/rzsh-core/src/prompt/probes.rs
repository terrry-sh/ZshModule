use super::{capture_bounded, first_env, project};
use std::{fs, io::Read, os::unix::ffi::OsStrExt, path::Path, process::Command};

fn read(path: &Path, limit: usize) -> Option<String> {
    let file = fs::File::open(path).ok()?;
    if !file.metadata().ok()?.is_file() {
        return None;
    }
    let mut s = String::new();
    file.take(limit as u64 + 1).read_to_string(&mut s).ok()?;
    (s.len() <= limit).then_some(s)
}

fn run(cwd: &Path, program: &str, args: &[&str], limit: usize) -> Option<Vec<u8>> {
    let mut command = Command::new(program);
    command.current_dir(cwd).args(args);
    if program == "git" {
        command
            .env("GIT_OPTIONAL_LOCKS", "0")
            .env("GIT_TERMINAL_PROMPT", "0")
            .env("GIT_NO_LAZY_FETCH", "1");
    }
    if program == "rustup" {
        command.env("RUSTUP_AUTO_INSTALL", "0");
    }
    capture_bounded(&mut command, limit).ok()
}

pub(super) fn git_state(cwd: &Path) -> String {
    // A linked worktree has its own operation files, not necessarily in .git/.
    let Some(bytes) = run(cwd, "git", &["rev-parse", "--absolute-git-dir"], 16384) else {
        return String::new();
    };
    let dir = Path::new(std::ffi::OsStr::from_bytes(
        bytes.strip_suffix(b"\n").unwrap_or(&bytes),
    ));
    if !dir.is_absolute() {
        return String::new();
    }
    for (folder, current, total) in [
        ("rebase-merge", "msgnum", "end"),
        ("rebase-apply", "next", "last"),
    ] {
        let path = dir.join(folder);
        if path.is_dir() {
            let state = if path.join("applying").exists() {
                "AM"
            } else {
                "REBASE"
            };
            let number = |file: &str| read(&path.join(file), 32)?.trim().parse::<u32>().ok();
            return match (number(current), number(total)) {
                (Some(i), Some(n)) if i > 0 && i <= n => format!("{state} {i}/{n}"),
                _ => state.into(),
            };
        }
    }
    for (marker, state) in [
        ("MERGE_HEAD", "MERGE"),
        ("CHERRY_PICK_HEAD", "CHERRY-PICK"),
        ("REVERT_HEAD", "REVERT"),
        ("BISECT_LOG", "BISECT"),
    ] {
        if dir.join(marker).is_file() {
            return state.into();
        }
    }
    String::new()
}

pub(super) fn git_metrics(cwd: &Path) -> String {
    let Some(output) = run(
        cwd,
        "git",
        &[
            "diff",
            "--numstat",
            "--no-ext-diff",
            "--no-textconv",
            "HEAD",
            "--",
        ],
        1024 * 1024,
    ) else {
        return String::new();
    };
    let (mut added, mut deleted) = (0u64, 0u64);
    for line in String::from_utf8_lossy(&output).lines() {
        let mut fields = line.splitn(3, '\t');
        if let (Some(a), Some(d), Some(_)) = (fields.next(), fields.next(), fields.next())
            && let (Ok(a), Ok(d)) = (a.parse::<u32>(), d.parse::<u32>())
        {
            added += u64::from(a);
            deleted += u64::from(d);
        }
    }
    if added == 0 && deleted == 0 {
        String::new()
    } else {
        format!("lines +{added} -{deleted}")
    }
}

pub(super) fn kubernetes(cwd: &Path) -> String {
    // This is a local kubeconfig query. Ask for just the selected context
    // and namespace, never the full config or raw credentials.
    let Some(bytes) = run(
        cwd,
        "kubectl",
        &[
            "config",
            "view",
            "--minify",
            "-o",
            r#"jsonpath={.current-context}{"\t"}{.contexts[0].context.namespace}"#,
        ],
        2048,
    ) else {
        return String::new();
    };
    let Ok(text) = std::str::from_utf8(&bytes) else {
        return String::new();
    };
    let mut fields = text.trim_end().split('\t');
    let Some(context) = fields.next().filter(|s| !s.is_empty()) else {
        return String::new();
    };
    match fields.next() {
        Some(namespace) if !namespace.is_empty() => format!("k8s {context}/{namespace}"),
        _ => format!("k8s {context}"),
    }
}

pub(super) fn docker(cwd: &Path) -> String {
    let Some(bytes) = run(cwd, "docker", &["context", "show"], 1024) else {
        return String::new();
    };
    let context = String::from_utf8_lossy(&bytes);
    let context = context.trim();
    if context.is_empty() || context.contains("://") {
        String::new()
    } else {
        format!("docker {context}")
    }
}

pub(super) fn sudo(cwd: &Path) -> String {
    // -n never prompts; -N never creates/extends a timestamp. Older sudo
    // versions without -N must fail closed rather than refresh the ticket.
    if run(cwd, "sudo", &["-n", "-N", "-v"], 1024).is_some() {
        "sudo".into()
    } else {
        String::new()
    }
}

pub(super) fn toolchain(cwd: &Path) -> String {
    if !project(
        cwd,
        &["Cargo.toml", "rust-toolchain", "rust-toolchain.toml"],
        &["rs"],
    ) {
        return String::new();
    }
    if let Some(name) = first_env(&["RUSTUP_TOOLCHAIN"]) {
        return name;
    }
    let Some(output) = run(cwd, "rustup", &["show", "active-toolchain"], 1024) else {
        return String::new();
    };
    String::from_utf8_lossy(&output)
        .split_whitespace()
        .next()
        .unwrap_or("")
        .into()
}

pub(super) fn package(cwd: &Path) -> String {
    for (file, section) in [
        ("Cargo.toml", "package"),
        ("pyproject.toml", "project"),
        ("package.json", ""),
    ] {
        let Some(text) = read(&cwd.join(file), 256 * 1024) else {
            continue;
        };
        let pair = if section.is_empty() {
            serde_json::from_str::<serde_json::Value>(&text)
                .ok()
                .and_then(|doc| {
                    Some((
                        doc.get("name")?.as_str()?.to_owned(),
                        doc.get("version")?.as_str()?.to_owned(),
                    ))
                })
        } else {
            toml::from_str::<toml::Value>(&text).ok().and_then(|doc| {
                let pkg = doc
                    .get(section)
                    .or_else(|| doc.get("tool")?.get("poetry"))?;
                Some((
                    pkg.get("name")?.as_str()?.to_owned(),
                    pkg.get("version")?.as_str()?.to_owned(),
                ))
            })
        };
        if let Some((name, version)) = pair
            && !name.is_empty()
            && !version.is_empty()
            && name.len() + version.len() <= 256
        {
            return format!("{name} v{version}");
        }
    }
    String::new()
}

#[cfg(target_os = "macos")]
pub(super) fn battery(cwd: &Path) -> String {
    let Some(output) = run(cwd, "/usr/bin/pmset", &["-g", "batt"], 8192) else {
        return String::new();
    };
    pmset(&String::from_utf8_lossy(&output))
}

#[cfg(any(target_os = "macos", test))]
fn pmset(text: &str) -> String {
    for line in text.lines().filter(|s| s.contains("InternalBattery")) {
        if let Some((head, tail)) = line.split_once('%')
            && let Some(pct) = head
                .split_whitespace()
                .next_back()
                .and_then(|s| s.parse::<u8>().ok())
            && pct <= 100
        {
            let state = tail.split(';').nth(1).unwrap_or("").trim();
            return format!("{pct}%{}", if state == "charging" { "+" } else { "" });
        }
    }
    String::new()
}

#[cfg(target_os = "linux")]
pub(super) fn battery(_: &Path) -> String {
    if let Ok(entries) = fs::read_dir("/sys/class/power_supply") {
        for entry in entries.take(32).flatten() {
            let dir = entry.path();
            if read(&dir.join("type"), 64).is_some_and(|s| s.trim() == "Battery")
                && let Some(pct) =
                    read(&dir.join("capacity"), 64).and_then(|s| s.trim().parse::<u8>().ok())
                && pct <= 100
            {
                let charging =
                    read(&dir.join("status"), 64).is_some_and(|s| s.trim() == "Charging");
                return format!("{pct}%{}", if charging { "+" } else { "" });
            }
        }
    }
    String::new()
}

#[cfg(not(any(target_os = "macos", target_os = "linux")))]
pub(super) fn battery(_: &Path) -> String {
    String::new()
}

pub(super) fn clock(now: libc::time_t) -> String {
    let mut tm = unsafe { std::mem::zeroed::<libc::tm>() };
    if unsafe { libc::localtime_r(&now, &mut tm) }.is_null() {
        return String::new();
    }
    format!("{:02}:{:02}:{:02}", tm.tm_hour, tm.tm_min, tm.tm_sec)
}

pub(super) fn expiration(value: &str) -> Option<libc::time_t> {
    if let Ok(seconds) = value.parse::<u32>() {
        return Some(seconds.into());
    }
    // AWS exports UTC ISO timestamps, sometimes with fractional seconds.
    let utc = value
        .strip_suffix('Z')
        .or_else(|| value.strip_suffix("+00:00"))?;
    let base = match utc.split_once('.') {
        Some((base, digits))
            if !digits.is_empty() && digits.bytes().all(|b| b.is_ascii_digit()) =>
        {
            base
        }
        Some(_) => return None,
        None => utc,
    };
    if !base.is_ascii() || base.len() != 19 {
        return None;
    }
    let mut tm = unsafe { std::mem::zeroed::<libc::tm>() };
    let input = std::ffi::CString::new(base).ok()?;
    let end = unsafe { libc::strptime(input.as_ptr(), c"%Y-%m-%dT%H:%M:%S".as_ptr(), &mut tm) };
    if end.is_null() || unsafe { *end } != 0 {
        return None;
    }
    let seconds = unsafe { libc::timegm(&mut tm) };
    (seconds >= 0).then_some(seconds)
}

pub(super) fn remaining(seconds: libc::time_t) -> String {
    match seconds {
        ..=0 => "expired".into(),
        1..60 => format!("{seconds}s"),
        60..3600 => format!("{}m", seconds / 60),
        _ => format!("{}h{:02}m", seconds / 3600, seconds / 60 % 60),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn clock_and_battery_sources() {
        assert_eq!(expiration("2026-01-01T00:00:00.123Z"), Some(1767225600));
        assert_eq!(expiration("2026-01-01T00:00:00+00:00"), Some(1767225600));
        assert_eq!(expiration("not a date"), None);
        assert_eq!(remaining(3660), "1h01m");
        assert_eq!(remaining(-1), "expired");
        assert_eq!(
            pmset(" -InternalBattery-0 (id=1)\t75%; charging; 1:00 remaining"),
            "75%+"
        );
        assert_eq!(
            pmset(" -InternalBattery-0 (id=1)\t52%; discharging; 4:10 remaining"),
            "52%"
        );
        assert!(pmset("Now drawing from 'AC Power'").is_empty());
    }
}
