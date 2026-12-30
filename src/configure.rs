//! Short-lived, loopback-only bridge between Prompt Studio and config.toml.
use rzsh_core::config::Config;
use serde_json::{Value, json};
use std::{
    fs,
    io::{self, Read, Write},
    os::unix::fs::OpenOptionsExt,
    path::{Path, PathBuf},
    process::Command,
    time::Duration,
};
use tiny_http::{Header, Method, Request, Response, Server};
use toml_edit::DocumentMut;

const PAGE: &str = include_str!("../examples/configure.html");
const REQUIRED: &[&str] = &[
    "theme",
    "prompt",
    "prompt_modules",
    "prompt_right",
    "prompt_timeout_ms",
    "ascii",
    "suggestions",
    "highlighting",
    "completions",
];
const OPTIONAL: &[&str] = &["prompt_marker", "prompt_marker_color", "prompt_styles"];

fn managed(key: &str) -> bool {
    REQUIRED.contains(&key) || OPTIONAL.contains(&key)
}

// Never send abbreviations, API-related aliases, completion rules, etc. to the browser.
fn settings(text: &str) -> io::Result<Value> {
    let config: Config = toml_edit::de::from_str(text).map_err(io::Error::other)?;
    config.validate().map_err(io::Error::other)?;
    let mut values = serde_json::to_value(config)?;
    values.as_object_mut().unwrap().retain(|k, _| managed(k));
    Ok(values)
}

fn merge(original: &str, submitted: &str) -> io::Result<String> {
    let mut doc = original.parse::<DocumentMut>().map_err(io::Error::other)?;
    let mut form = submitted.parse::<DocumentMut>().map_err(io::Error::other)?;
    if form.iter().any(|(k, _)| !managed(k)) || REQUIRED.iter().any(|k| !form.contains_key(k)) {
        return Err(io::Error::other(
            "Unexpected or missing Prompt Studio settings",
        ));
    }
    let old = settings(original)?;
    let new = settings(submitted)?;
    for &key in REQUIRED.iter().chain(OPTIONAL) {
        if !original.is_empty() && old[key] == new[key] {
            continue;
        }
        if let Some(mut item) = form.remove(key) {
            // Keep inline comments and spacing on existing assignments.
            if let (Some(before), Some(after)) =
                (doc.get(key).and_then(|v| v.as_value()), item.as_value_mut())
            {
                *after.decor_mut() = before.decor().clone();
            }
            doc[key] = item;
        } else {
            doc.remove(key);
        }
    }
    let output = doc.to_string();
    if settings(&output)? != new {
        return Err(io::Error::other("Could not merge the prompt settings"));
    }
    Ok(output)
}

struct Session {
    path: PathBuf,
    source: Option<String>,
    revision: u64,
}

impl Session {
    fn refresh(&mut self) -> io::Result<()> {
        let text = match fs::read_to_string(&self.path) {
            Ok(text) => Some(text),
            Err(e) if e.kind() == io::ErrorKind::NotFound && !self.path.is_symlink() => None,
            Err(e) => return Err(e),
        };
        if text != self.source {
            self.source = text;
            self.revision += 1;
        }
        Ok(())
    }

    fn page(&mut self) -> String {
        let data = match self
            .refresh()
            .and_then(|_| settings(self.source.as_deref().unwrap_or("")))
        {
            Ok(values) => {
                json!({"settings": values, "revision": self.revision, "path": self.path.to_string_lossy()})
            }
            Err(e) => json!({"error": format!("Cannot load {}: {e}", self.path.display())}),
        };
        // A marker or format may contain literal HTML, including </script>.
        PAGE.replace(
            "<!--rzsh-session-->",
            &format!(
                "<script type=\"application/json\" id=\"session\">{}</script>",
                data.to_string().replace('<', "\\u003c")
            ),
        )
    }

    fn save(&mut self, revision: u64, submitted: &str) -> io::Result<()> {
        let target = if self.path.is_symlink() {
            self.path.canonicalize()?
        } else {
            self.path.clone()
        };
        let dir = target.parent().unwrap();
        fs::create_dir_all(dir)?;
        // Serialize concurrent configurators and reject stale tabs or external edits.
        let lock = fs::File::open(dir)?;
        lock.try_lock()?;
        self.refresh()?;
        if revision != self.revision {
            return Err(io::Error::other(
                "config.toml changed. Refresh the page before saving.",
            ));
        }
        let text = merge(self.source.as_deref().unwrap_or(""), submitted)?;
        if self.source.as_ref() != Some(&text) {
            replace(&target, &text)?;
            self.source = Some(text);
            self.revision += 1;
        }
        Ok(())
    }
}

fn replace(target: &Path, text: &str) -> io::Result<()> {
    if target.try_exists()? {
        // Renaming over a read-only file would otherwise bypass its permissions.
        fs::OpenOptions::new().write(true).open(target)?;
    }
    let tmp = target.with_file_name(format!(".config.toml-{}", std::process::id()));
    let mut file = fs::OpenOptions::new()
        .write(true)
        .create_new(true)
        .mode(0o600)
        .open(&tmp)?;
    let result = file
        .write_all(text.as_bytes())
        .and_then(|_| file.sync_all())
        .and_then(|_| fs::rename(&tmp, target));
    if result.is_err() {
        let _ = fs::remove_file(tmp);
    }
    result
}

fn header<'a>(request: &'a Request, name: &'static str) -> Option<&'a str> {
    request
        .headers()
        .iter()
        .find(|h| h.field.equiv(name))
        .map(|h| h.value.as_str())
}

pub fn run(path: PathBuf) -> io::Result<i32> {
    let mut nonce = [0u8; 16];
    fs::File::open("/dev/urandom")?.read_exact(&mut nonce)?;
    let route = format!("/{:032x}/", u128::from_ne_bytes(nonce));
    let server = Server::http("127.0.0.1:0").map_err(io::Error::other)?;
    let host = server.server_addr().to_string();
    let origin = format!("http://{host}");
    let mut session = Session {
        path,
        source: None,
        revision: 0,
    };
    let opener = if cfg!(target_os = "macos") {
        "open"
    } else {
        "xdg-open"
    };
    let status = Command::new(opener)
        .arg(format!("{origin}{route}"))
        .status()?;
    if !status.success() {
        return Ok(status.code().unwrap_or(1));
    }
    eprintln!(
        "Editing {}. Press Ctrl-C when done, then run rzsh-config reload.",
        session.path.display()
    );
    while let Some(mut req) = server.recv_timeout(Duration::from_secs(30 * 60))? {
        if req.url() != route || header(&req, "Host") != Some(&host) {
            let _ = req.respond(Response::empty(404));
            continue;
        }
        let response = match req.method() {
            Method::Get => Response::from_string(session.page())
                .with_header("Content-Type: text/html; charset=utf-8".parse::<Header>().unwrap())
                .with_header("Content-Security-Policy: default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'".parse::<Header>().unwrap())
                .with_header("Referrer-Policy: same-origin".parse::<Header>().unwrap()),
            Method::Post if header(&req, "Origin") == Some(&origin) => {
                let Some(revision) = header(&req, "X-Rzsh-Revision").and_then(|s| s.parse().ok()) else {
                    let _ = req.respond(Response::empty(400));
                    continue;
                };
                let Some(size @ 1..=65536) = req.body_length() else {
                    let _ = req.respond(Response::empty(413));
                    continue;
                };
                let mut body = String::new();
                if req.as_reader().read_to_string(&mut body).ok() != Some(size) {
                    let _ = req.respond(Response::empty(400));
                    continue;
                }
                match session.save(revision, &body) {
                    Ok(()) => Response::from_string(session.revision.to_string()),
                    Err(e) => Response::from_string(e.to_string()).with_status_code(400),
                }
            }
            _ => {
                let _ = req.respond(Response::empty(403));
                continue;
            }
        };
        let _ =
            req.respond(response.with_header("Cache-Control: no-store".parse::<Header>().unwrap()));
    }
    Ok(0)
}
