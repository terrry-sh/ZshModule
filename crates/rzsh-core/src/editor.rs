use crate::{
    buffer::Buffer,
    config,
    prompt::Prompt,
    protocol::{Candidate, Request},
    shell::{Host, Value},
    syntax,
    terminal::{Frame, Key, Renderer, Terminal, visible},
    worker::Client,
};
use std::{
    fs,
    io::Write,
    os::unix::ffi::OsStrExt,
    process::Command,
    time::{Duration, Instant},
};
pub enum ReadResult {
    Accepted(Vec<u8>),
    Cancel,
    Eof,
}
fn external(t: &Terminal, b: &mut Buffer) {
    let path = std::env::temp_dir().join(format!("rzsh-edit-{}", std::process::id()));
    use std::os::unix::fs::OpenOptionsExt;
    let mut owned = false;
    let result = (|| -> std::io::Result<Vec<u8>> {
        let mut file = fs::OpenOptions::new()
            .write(true)
            .create_new(true)
            .mode(0o600)
            .open(&path)?;
        owned = true;
        file.write_all(&b.bytes)?;
        let editor = std::env::var("VISUAL")
            .or_else(|_| std::env::var("EDITOR"))
            .unwrap_or_else(|_| "vi".into());
        let status = t.cooked(|| {
            Command::new("/bin/sh")
                .arg("-c")
                .arg(format!("{editor} \"$1\""))
                .arg("rzsh-editor")
                .arg(&path)
                .status()
        })?;
        if !status.success() {
            return Err(std::io::Error::other("editor exited unsuccessfully"));
        }
        fs::read(&path)
    })();
    if let Ok(mut bytes) = result {
        if bytes.last() == Some(&b'\n') {
            bytes.pop();
        }
        b.set(bytes)
    }
    if owned {
        let _ = fs::remove_file(path);
    }
}
fn names(host: &impl Host, key: Value) -> Vec<Vec<u8>> {
    let mut out = vec![];
    for i in 0..4096 {
        let v = host.value(key, i);
        if v.is_empty() {
            break;
        }
        out.push(v)
    }
    out
}
struct CompletionContext {
    cwd: Vec<u8>,
    home: Vec<u8>,
    path: Vec<u8>,
    commands: Vec<Vec<u8>>,
    variables: Vec<Vec<u8>>,
}

impl CompletionContext {
    fn snapshot(host: &impl Host) -> Self {
        Self {
            cwd: host.value(Value::Cwd, 0),
            home: host.value(Value::Home, 0),
            path: std::env::var_os("PATH").map_or_else(Vec::new, |path| path.as_bytes().to_vec()),
            commands: names(host, Value::Commands),
            variables: names(host, Value::Variables),
        }
    }

    fn request(
        &self,
        id: u64,
        kind: &str,
        line: &[u8],
        cursor: usize,
        cfg: &config::Config,
    ) -> Request {
        Request {
            version: crate::protocol::VERSION,
            id,
            kind: kind.into(),
            cwd: self.cwd.clone(),
            line: line.to_vec(),
            cursor,
            commands: self.commands.clone(),
            variables: self.variables.clone(),
            path: self.path.clone(),
            home: self.home.clone(),
            disabled_completion_providers: cfg.disabled_completion_providers.clone(),
            completion_rules: if matches!(kind, "complete" | "complete-dynamic") {
                cfg.completion_rules.clone()
            } else {
                vec![]
            },
        }
    }
}

fn explicit_completion_kind(cfg: &config::Config) -> &'static str {
    if cfg
        .completion_rules
        .iter()
        .any(|rule| rule.discover.is_some())
    {
        "complete-dynamic"
    } else {
        "complete"
    }
}

pub fn inspect_completion(host: &impl Host, line: &[u8], cursor: usize) -> Result<String, String> {
    if line.contains(&0) {
        return Err("the draft contains a NUL byte".into());
    }
    if cursor > line.len() || !crate::buffer::grapheme_boundaries(line).contains(&cursor) {
        return Err("the cursor must be on a grapheme boundary within the draft".into());
    }
    let cfg = config::inspect_config()?;
    if !cfg.completions {
        return Err("completions are disabled".into());
    }
    let request = CompletionContext::snapshot(host).request(
        1,
        explicit_completion_kind(&cfg),
        line,
        cursor,
        &cfg,
    );
    let mut worker = Client::default();
    worker
        .request(&request)
        .map_err(|error| error.to_string())?;
    let response = loop {
        if let Some(response) = worker.poll() {
            break response;
        }
        std::thread::sleep(Duration::from_millis(2));
    };
    let notice = response
        .error
        .as_deref()
        .unwrap_or_else(|| response.outcome.notice(!response.candidates.is_empty()));
    Ok(serde_json::json!({
        "cursor": cursor,
        "outcome": response.outcome,
        "notice": notice,
        "candidates": response.candidates,
    })
    .to_string())
}

fn command_path(host: &impl Host) -> Option<Vec<u8>> {
    let mut path = Vec::new();
    for key in [Value::Path, Value::CdPath] {
        for index in 0..=64 {
            let entry = host.value(key, index);
            if entry.is_empty() {
                break;
            }
            if index == 64 || path.len() + entry.len() >= 16 * 1024 {
                return None;
            }
            path.extend(entry);
            path.push(0);
        }
    }
    Some(path)
}
fn history_snapshot(host: &impl Host) -> Vec<Vec<u8>> {
    (0..10001)
        .map(|i| host.value(Value::History, i))
        .filter(|line| !line.is_empty())
        .collect()
}
fn suggestion<'a>(b: &Buffer, history: &'a [Vec<u8>]) -> &'a [u8] {
    if b.cursor != b.bytes.len() || b.bytes.is_empty() {
        return &[];
    }
    history
        .iter()
        .find(|h| h.starts_with(&b.bytes) && h.len() > b.bytes.len())
        .map_or(&[], |h| &h[b.bytes.len()..])
}
fn normalize_paste(bytes: &[u8]) -> Vec<u8> {
    bytes
        .iter()
        .enumerate()
        .filter_map(|(i, &byte)| {
            if byte == 0 || (byte == b'\n' && i > 0 && bytes[i - 1] == b'\r') {
                None
            } else {
                Some(if byte == b'\r' { b'\n' } else { byte })
            }
        })
        .collect()
}
fn insert_completion(b: &mut Buffer, candidate: &Candidate) {
    let mut insertion = candidate.insert.clone();
    if candidate.end == b.bytes.len()
        && candidate.kind != "directory"
        && candidate.kind != "variable"
    {
        insertion.push(b' ');
    }
    b.replace(candidate.start..candidate.end, &insertion);
}

fn extend_completion_prefix(b: &mut Buffer, candidates: &mut [Candidate]) -> bool {
    let Some(first) = candidates.first() else {
        return false;
    };
    // A byte prefix of quoted or escaped shell source may be incomplete syntax.
    if b.cursor != first.end {
        return false;
    }
    let typed = &b.bytes[first.start..first.end];
    let mut prefix = first.insert.as_slice();
    for candidate in &candidates[1..] {
        if candidate.start != first.start || candidate.end != first.end {
            return false;
        }
        let shared = prefix
            .iter()
            .zip(&candidate.insert)
            .take_while(|(left, right)| left == right)
            .count();
        prefix = &prefix[..shared];
    }
    if prefix.len() <= typed.len()
        || !prefix.starts_with(typed)
        || !prefix
            .iter()
            .all(|byte| byte.is_ascii_alphanumeric() || b"_./-".contains(byte))
    {
        return false;
    }
    let added = prefix.len() - typed.len();
    b.insert(&prefix[typed.len()..]);
    for candidate in candidates {
        candidate.end += added;
    }
    true
}

fn menu_choices(menu: &[Candidate], filter: &str, actions: bool) -> Vec<usize> {
    if filter.is_empty() {
        return (0..menu.len()).collect();
    }
    if actions {
        let query = filter.to_lowercase();
        return menu
            .iter()
            .enumerate()
            .filter(|(_, candidate)| {
                format!("{} {}", candidate.label, candidate.description)
                    .to_lowercase()
                    .contains(&query)
            })
            .map(|(index, _)| index)
            .collect();
    }
    let query = crate::completion_match::Query::new(filter);
    let mut ranked: Vec<_> = menu
        .iter()
        .enumerate()
        .filter_map(|(index, candidate)| {
            query
                .pager_rank(&candidate.label, &candidate.description)
                .map(|rank| (rank, index))
        })
        .collect();
    ranked.sort_unstable();
    ranked.into_iter().map(|(_, index)| index).collect()
}

pub fn read(host: &impl Host, fd: i32, context: i32, flags: i32, status: i32) -> ReadResult {
    let mut cfg = config::current();
    let mut rules_revision = config::completion_rules_revision();
    let bindings = crate::actions::bindings(&cfg.keybindings).expect("validated configuration");
    let Ok(mut tty) = Terminal::new(fd) else {
        return ReadResult::Eof;
    };
    let snapshot = CompletionContext::snapshot(host);
    let cwd = snapshot.cwd.as_slice();
    if context == 0 {
        crate::recent_directories::observe(cwd, cfg.record_directories);
    }
    let home = snapshot.home.as_slice();
    let duration = String::from_utf8_lossy(&host.value(Value::Duration, 0))
        .parse::<f64>()
        .unwrap_or(0.0);
    let mut worker = Client::default();
    let mut id = 1u64;
    let mut pending: Option<(u64, Vec<u8>, usize, &str)> = None;
    let request = |id, kind: &str, b: &Buffer, cfg: &config::Config| {
        snapshot.request(id, kind, &b.bytes, b.cursor, cfg)
    };
    let mut render = Renderer::default();
    let mut b = Buffer::default();
    let mut kill = Vec::new();
    let mut prompt = if context == 0 {
        Prompt::new(&cfg, cwd, home, status, duration)
    } else {
        Prompt::default()
    };
    let mut history = if flags & 1 != 0 {
        history_snapshot(host)
    } else {
        vec![]
    };
    let mut history_version = 0;
    let mut history_checked = Instant::now();
    let mut affinity = crate::history::affinity(cwd);
    // Affinity and provider suggestions must not reorder or invent Zsh history.
    let mut suggestion_history = history.clone();
    crate::history::rank(&mut suggestion_history, cwd);
    let mut hist_index = None;
    let mut scratch = Vec::new();
    let mut search: Option<crate::history_picker::Picker> = None;
    let mut directories: Option<crate::recent_directories::Picker> = None;
    let mut menu: Vec<Candidate> = vec![];
    let mut action_menu = false;
    let mut completion_search = false;
    let mut completion_tab = false;
    const ACTION_MENU_ROWS: usize = 6;
    let mut completion_page_size = 1;
    let mut filter = String::new();
    let mut selected = 0;
    let mut choices = Vec::new();
    let mut choices_dirty = false;
    let mut pinned_selection = false;
    let mut notice = String::new();
    let mut inspection: Option<(Vec<u8>, crate::diagnostics::Inspection)> = None;
    let mut checked_draft = Vec::new();
    let mut live_diagnostics = Vec::new();
    let mut abbr_blocked = false;
    let mut dirty = true;
    let mut painted = Instant::now();
    let mut dimensions = tty.dimensions();
    let mut edit_time = Instant::now();
    let mut auto_requested = vec![];
    let primary_marker = |cfg: &config::Config| {
        if let Some(symbol) = &cfg.prompt_marker {
            format!("{symbol} ")
        } else if cfg.ascii {
            "> ".into()
        } else {
            "❯ ".into()
        }
    };
    let mut marker = if context == 0 {
        primary_marker(&cfg)
    } else {
        visible(&host.value(Value::ContextPrompt, 0))
    };
    loop {
        if inspection
            .as_ref()
            .is_some_and(|(bytes, _)| *bytes != b.bytes)
        {
            inspection = None;
        }
        if dirty {
            host.line(&b.bytes, b.cursor);
        }
        let events = host.events();
        let (completions, auto_insert, disabled) = config::completion_policy();
        let revision = config::completion_rules_revision();
        if completions != cfg.completions
            || auto_insert != cfg.completion_auto_insert
            || disabled != cfg.disabled_completion_providers
            || revision != rules_revision
        {
            // A reload can run inside a host trap while this editor is active.
            // Retire old discovery before polling it or displaying its results.
            if pending.is_some() {
                worker.cancel();
                pending = None;
            }
            if !action_menu {
                menu.clear();
                filter.clear();
                selected = 0;
                notice.clear();
            }
            suggestion_history = history.clone();
            crate::history::rank(&mut suggestion_history, cwd);
            auto_requested.clear();
            cfg.disabled_completion_providers = disabled;
            cfg.completions = completions;
            cfg.completion_auto_insert = auto_insert;
            if revision != rules_revision {
                cfg.completion_rules = config::current().completion_rules;
                rules_revision = revision;
            }
            dirty = true;
        }
        if events & 12 != 0 {
            render.finish(&tty);
            return ReadResult::Cancel;
        }
        if events & 1 != 0 {
            // Traps may change Zsh's names, PATH or working directory.
            if context == 0 {
                let current = config::current();
                marker = primary_marker(&current);
                cfg.prompt = current.prompt;
                cfg.theme = current.theme;
                let directory = host.value(Value::Cwd, 0);
                if prompt.cwd != directory
                    || cfg.prompt_modules != current.prompt_modules
                    || cfg.prompt_right != current.prompt_right
                    || cfg.prompt_styles != current.prompt_styles
                    || cfg.prompt_marker_color != current.prompt_marker_color
                    || cfg.aws_profile_aliases != current.aws_profile_aliases
                    || cfg.aws_region_aliases != current.aws_region_aliases
                    || cfg.prompt_timeout_ms != current.prompt_timeout_ms
                {
                    cfg.prompt_modules = current.prompt_modules;
                    cfg.prompt_right = current.prompt_right;
                    cfg.prompt_styles = current.prompt_styles;
                    cfg.prompt_marker_color = current.prompt_marker_color;
                    cfg.aws_profile_aliases = current.aws_profile_aliases;
                    cfg.aws_region_aliases = current.aws_region_aliases;
                    cfg.prompt_timeout_ms = current.prompt_timeout_ms;
                    prompt = Prompt::new(
                        &cfg,
                        &directory,
                        &host.value(Value::Home, 0),
                        status,
                        duration,
                    );
                }
            }
            checked_draft.clear();
            live_diagnostics.clear();
            if pending.as_ref().is_some_and(|p| p.3 == "highlight") {
                worker.cancel();
                pending = None;
            }
            tty.write(b"\r\n");
            render.forget();
            dirty = true
        }
        if events & 2 != 0 {
            dirty = true
        }
        let current_dimensions = tty.dimensions();
        let resized = current_dimensions != dimensions;
        if resized {
            dimensions = current_dimensions;
            dirty = true
        }
        if let Some(response) = worker.poll()
            && let Some((expected, bytes, cursor, purpose)) = pending.take()
            && response.id == expected
        {
            if purpose == "highlight" {
                if bytes == b.bytes
                    && response.outcome == crate::protocol::Outcome::Success
                    && response.error.is_none()
                    && let Ok(ranges) =
                        serde_json::from_str::<Vec<std::ops::Range<usize>>>(&response.text)
                    && ranges.len() <= 33
                    && ranges
                        .iter()
                        .all(|r| r.start < r.end && r.end <= bytes.len())
                {
                    live_diagnostics = ranges;
                    dirty = true;
                }
            } else if bytes == b.bytes && cursor == b.cursor {
                if purpose == "complete" {
                    notice = response
                        .error
                        .as_deref()
                        .map(|s| visible(s.as_bytes()))
                        .unwrap_or_else(|| {
                            response
                                .outcome
                                .notice(!response.candidates.is_empty())
                                .into()
                        });
                    menu = response.candidates;
                    filter.clear();
                    selected = 0;
                    choices_dirty = true;
                    pinned_selection = false;
                    dirty = true;
                    if completion_tab
                        && cfg.completion_auto_insert
                        && notice.is_empty()
                        && response.outcome == crate::protocol::Outcome::Success
                        && !tty.input_waiting()
                    {
                        let inserted = match menu.as_mut_slice() {
                            [candidate] if candidate.end == b.cursor => {
                                insert_completion(&mut b, candidate);
                                menu.clear();
                                true
                            }
                            [_, _, ..] => extend_completion_prefix(&mut b, &mut menu),
                            _ => false,
                        };
                        if inserted {
                            edit_time = Instant::now();
                            continue;
                        }
                    }
                } else if let Some(candidate) = response.candidates.first() {
                    let mut full = b.bytes.clone();
                    full.splice(candidate.start..candidate.end, candidate.insert.clone());
                    if full.starts_with(&b.bytes) && !suggestion_history.contains(&full) {
                        suggestion_history.push(full);
                        dirty = true
                    }
                }
            }
        }
        if !worker.busy() && pending.is_some() {
            pending = None;
            notice = "Provider unavailable".into();
            dirty = true;
        }
        if let Some(picker) = search.as_mut()
            && history_checked.elapsed() >= Duration::from_secs(1)
            && !tty.input_waiting()
        {
            history_checked = Instant::now();
            let version = if flags & 1 != 0 {
                host.refresh_history()
            } else {
                0
            };
            if version != history_version {
                let selected = picker.selected(&history).cloned();
                history = history_snapshot(host);
                affinity = crate::history::affinity(cwd);
                history_version = version;
                picker.refresh(&history, &affinity, selected.as_deref());
                dirty = true;
            }
        }
        let ghost =
            if cfg.suggestions && search.is_none() && directories.is_none() && menu.is_empty() {
                suggestion(&b, &suggestion_history)
            } else {
                &[]
            };
        if cfg.suggestions
            && cfg.completions
            && ghost.is_empty()
            && !b.bytes.is_empty()
            && b.cursor == b.bytes.len()
            && !worker.busy()
            && menu.is_empty()
            && search.is_none()
            && directories.is_none()
            && edit_time.elapsed() > Duration::from_millis(150)
            && auto_requested != b.bytes
        {
            auto_requested = b.bytes.clone();
            id += 1;
            if worker.request(&request(id, "complete", &b, &cfg)).is_ok() {
                pending = Some((id, b.bytes.clone(), b.cursor, "suggest"));
            }
        }
        if context == 0
            && cfg.highlighting
            && !worker.busy()
            && menu.is_empty()
            && search.is_none()
            && directories.is_none()
            && edit_time.elapsed() >= Duration::from_millis(180)
            && b.bytes.len() <= syntax::LIVE_CHECK_MAX_DRAFT
            && checked_draft != b.bytes
            && !tty.input_waiting()
        {
            checked_draft.clone_from(&b.bytes);
            live_diagnostics.clear();
            let path = syntax::literal_command(&b.bytes)
                .filter(|range| !host.command_may_resolve(&b.bytes[range.clone()]))
                .and_then(|_| command_path(host));
            let redirections = !syntax::literal_redirections(&b.bytes, |token| {
                host.word_may_expand(&token.value, token.command)
            })
            .is_empty();
            let kind = match (path.is_some(), redirections) {
                (true, true) => Some("highlight-check"),
                (true, false) => Some("command-check"),
                (false, true) => Some("redirection-check"),
                (false, false) => None,
            };
            if let Some(kind) = kind {
                id += 1;
                let check = Request {
                    version: crate::protocol::VERSION,
                    id,
                    kind: kind.into(),
                    cwd: host.value(Value::Cwd, 0),
                    line: b.bytes.clone(),
                    cursor: b.cursor,
                    commands: vec![],
                    variables: vec![],
                    path: path.unwrap_or_default(),
                    home: vec![],
                    disabled_completion_providers: vec![],
                    completion_rules: vec![],
                };
                if worker.request(&check).is_ok() {
                    pending = Some((id, check.line, b.cursor, "highlight"));
                }
            }
        }
        if let Some(picker) = search.as_mut()
            && picker.dirty
            && (!tty.input_waiting() || painted.elapsed() >= Duration::from_millis(8))
        {
            picker.refresh(&history, &affinity, None);
        }
        if let Some(picker) = directories.as_mut()
            && picker.dirty
            && (!tty.input_waiting() || painted.elapsed() >= Duration::from_millis(8))
        {
            picker.refresh();
        }
        if choices_dirty {
            let pinned = if pinned_selection {
                choices.get(selected).copied()
            } else {
                None
            };
            choices = menu_choices(&menu, &filter, action_menu);
            if !action_menu {
                let position = pinned.and_then(|index| choices.iter().position(|&i| i == index));
                selected = position.unwrap_or(0);
                pinned_selection = position.is_some();
            } else if selected >= choices.len() {
                selected = 0;
            }
            choices_dirty = false;
        }
        let mut rows = vec![];
        if let Some(picker) = &directories {
            rows = picker.rows();
        } else if let Some(picker) = &search {
            rows = picker.rows(&history);
        } else if !menu.is_empty() {
            rows.push(format!(
                "{}: {}{}",
                if action_menu { "actions" } else { "complete" },
                if !action_menu && completion_search {
                    "/"
                } else {
                    ""
                },
                visible(filter.as_bytes())
            ));
            if !notice.is_empty() {
                rows.push(visible(notice.as_bytes()));
            }
            if choices.is_empty() && !action_menu {
                rows.push("No matching completions".into());
            }
            if action_menu {
                for (position, &i) in choices
                    .iter()
                    .enumerate()
                    .skip(selected.saturating_sub(3))
                    .take(ACTION_MENU_ROWS)
                {
                    let c = &menu[i];
                    rows.push(format!(
                        "{} {}  {}",
                        if position == selected { ">" } else { " " },
                        visible(c.label.as_bytes()),
                        visible(c.description.as_bytes())
                    ));
                }
            }
        } else if worker.busy()
            && worker.elapsed() > Duration::from_millis(100)
            && pending.as_ref().is_some_and(|p| p.3 == "complete")
        {
            rows.push("Completing…".into());
            dirty = true
        } else if !notice.is_empty() {
            rows.push(visible(notice.as_bytes()));
        } else if let Some((_, diagnostic)) = &inspection {
            rows.push(diagnostic.row());
        }
        dirty |= prompt.tick(&cfg, host);
        let completion_visible = !action_menu && !menu.is_empty() && !choices.is_empty();
        if dirty {
            // Collapse queued keystrokes into a frame, while regularly painting
            // continuous input and still returning to the host for every key.
            if (resized && completion_visible)
                || !tty.input_waiting()
                || painted.elapsed() >= Duration::from_millis(8)
            {
                let frame = Frame {
                    header: &prompt.header,
                    right: &prompt.right,
                    marker: &marker,
                    marker_color: prompt.marker_color.as_deref(),
                    prompt: cfg.prompt,
                    prompt_failed: status != 0,
                    bytes: &b.bytes,
                    cursor: b.cursor,
                    suggestion: ghost,
                    menu: &rows,
                    highlight: cfg.highlighting,
                    highlight_incomplete: context == 0,
                    live_diagnostics: if checked_draft == b.bytes {
                        &live_diagnostics
                    } else {
                        &[]
                    },
                    light: cfg.theme == "light",
                    diagnostic: inspection
                        .as_ref()
                        .filter(|(_, d)| d.status == 2)
                        .map(|(_, d)| &d.range),
                };
                if completion_visible {
                    completion_page_size =
                        render.draw_completion(&tty, &frame, &menu, &choices, selected);
                } else {
                    render.draw(&tty, &frame);
                }
                dirty = false;
                painted = Instant::now();
            }
        }
        if prompt.poll(&cfg) {
            dirty = true;
            continue;
        }
        let mut key = match tty.key() {
            Ok(Some(k)) => {
                if search.is_none() && directories.is_none() && menu.is_empty() {
                    crate::actions::remap(k, &bindings)
                } else {
                    k
                }
            }
            Ok(None) => continue,
            Err(_) => return ReadResult::Eof,
        };
        dirty = true;
        if menu.is_empty() {
            notice.clear();
        }
        if let Some(picker) = directories.as_mut() {
            if picker.dirty && !matches!(key, Key::Text(_) | Key::Paste(_) | Key::Ctrl(8)) {
                picker.refresh();
            }
            match key {
                Key::Escape | Key::Ctrl(7) => {
                    b = picker.draft.clone();
                    directories = None;
                    continue;
                }
                Key::Enter => {
                    b = picker.accept();
                    directories = None;
                    hist_index = None;
                    continue;
                }
                Key::Text(text) | Key::Paste(text) => picker.query.insert(&normalize_paste(&text)),
                Key::Ctrl(8) => picker.query.backspace(),
                Key::Down | Key::Tab => {
                    picker.move_by(true);
                    continue;
                }
                Key::Up | Key::BackTab => {
                    picker.move_by(false);
                    continue;
                }
                Key::Ctrl(3) => {
                    render.finish(&tty);
                    return ReadResult::Cancel;
                }
                _ => continue,
            }
            picker.dirty = true;
            continue;
        }
        if let Some(picker) = search.as_mut() {
            // Coalesce a queued query burst, but resolve it before any action
            // that can navigate or accept a result.
            if picker.dirty && !matches!(key, Key::Text(_) | Key::Paste(_) | Key::Ctrl(8)) {
                picker.refresh(&history, &affinity, None);
            }
            match key {
                Key::Escape | Key::Ctrl(7) => {
                    b = picker.draft.clone();
                    search = None;
                    continue;
                }
                Key::Enter => {
                    let chosen = picker.selected(&history).cloned();
                    b = picker.draft.clone();
                    if let Some(line) = chosen {
                        b.set(line);
                    }
                    search = None;
                    hist_index = None;
                    continue;
                }
                Key::Text(text) | Key::Paste(text) => picker.query.insert(&normalize_paste(&text)),
                Key::Ctrl(8) => picker.query.backspace(),
                Key::Ctrl(18) | Key::Down | Key::Tab => {
                    picker.move_by(true);
                    continue;
                }
                Key::Up | Key::BackTab => {
                    picker.move_by(false);
                    continue;
                }
                Key::Alt(b'f') => picker.fuzzy = !picker.fuzzy,
                Key::Alt(b'd') => picker.directory = !picker.directory,
                Key::Alt(b'n') => {
                    if let Some(line) = picker.selected(&history) {
                        let count = line.split(|&b| b == b'\n').count();
                        picker.preview_offset =
                            (picker.preview_offset + 2).min(count.saturating_sub(1));
                    }
                    continue;
                }
                Key::Alt(b'p') => {
                    picker.preview_offset = picker.preview_offset.saturating_sub(2);
                    continue;
                }
                Key::Ctrl(3) => {
                    render.finish(&tty);
                    return ReadResult::Cancel;
                }
                _ => continue,
            }
            picker.dirty = true;
            continue;
        }
        if !menu.is_empty() {
            match key {
                Key::Escape | Key::Ctrl(7) => {
                    menu.clear();
                    notice.clear();
                    action_menu = false;
                    continue;
                }
                Key::Tab | Key::Down => {
                    if !choices.is_empty() {
                        selected = (selected + 1) % choices.len();
                        pinned_selection = !action_menu;
                    }
                    continue;
                }
                Key::BackTab | Key::Up => {
                    if !choices.is_empty() {
                        selected = (selected + choices.len() - 1) % choices.len();
                        pinned_selection = !action_menu;
                    }
                    continue;
                }
                Key::PageUp | Key::PageDown if !action_menu => {
                    selected = if key == Key::PageUp {
                        selected.saturating_sub(completion_page_size)
                    } else {
                        (selected + completion_page_size).min(choices.len().saturating_sub(1))
                    };
                    pinned_selection = !choices.is_empty();
                    continue;
                }
                Key::Ctrl(19) if !action_menu => {
                    completion_search = !completion_search;
                    if !completion_search {
                        filter.clear();
                        choices_dirty = true;
                    }
                    continue;
                }
                Key::Text(text) => {
                    filter.push_str(&String::from_utf8_lossy(&text));
                    choices_dirty = true;
                    if action_menu {
                        selected = 0;
                    }
                    continue;
                }
                Key::Paste(text) if !action_menu && completion_search => {
                    filter.push_str(&String::from_utf8_lossy(&normalize_paste(&text)));
                    choices_dirty = true;
                    continue;
                }
                Key::Ctrl(8) => {
                    filter.pop();
                    choices_dirty = true;
                    continue;
                }
                Key::Enter | Key::Right => {
                    let Some(&i) = choices.get(selected) else {
                        continue;
                    };
                    let c = &menu[i];
                    if action_menu {
                        key = crate::actions::invoke(crate::actions::find(&c.label).unwrap());
                        menu.clear();
                        notice.clear();
                        action_menu = false;
                    } else {
                        insert_completion(&mut b, c);
                        menu.clear();
                        notice.clear();
                        continue;
                    }
                }
                _ => {
                    menu.clear();
                    notice.clear();
                    action_menu = false;
                }
            }
        }
        let old_bytes = b.bytes.clone();
        match key {
            Key::RecentDirectory | Key::RecentDirectoryInsert => {
                let insertion = if key == Key::RecentDirectoryInsert {
                    let range = (context == 0)
                        .then(|| {
                            crate::completion_context::literal_argument_range(&request(
                                0, "complete", &b, &cfg,
                            ))
                        })
                        .flatten();
                    let Some(range) = range else {
                        notice = "Recent directory insertion needs a literal argument in a simple primary-prompt command; draft preserved.".into();
                        continue;
                    };
                    Some(range)
                } else if context != 0 || !b.bytes.is_empty() {
                    notice =
                        "Recent directories starts from an empty primary prompt; draft preserved."
                            .into();
                    continue;
                } else {
                    None
                };
                worker.cancel();
                pending = None;
                menu.clear();
                action_menu = false;
                match crate::recent_directories::paths() {
                    Ok(paths) => {
                        directories = Some(if let Some(range) = insertion {
                            crate::recent_directories::Picker::for_argument(&b, paths, range)
                        } else {
                            crate::recent_directories::Picker::new(&b, paths)
                        });
                    }
                    Err(error) => notice = format!("Recent directories unavailable: {error}"),
                }
            }
            Key::Alt(b'i') => {
                // Deliberate, synchronous host callback. Idle inspection remains
                // disabled until measured; the parser never runs in a worker.
                inspection = Some((b.bytes.clone(), host.inspect(&b.bytes)));
            }
            Key::Alt(b'x') => {
                worker.cancel();
                pending = None;
                action_menu = true;
                filter.clear();
                selected = 0;
                choices_dirty = true;
                pinned_selection = false;
                menu = crate::actions::ACTIONS
                    .iter()
                    .map(|a| Candidate {
                        start: 0,
                        end: 0,
                        insert: vec![],
                        label: a.name.into(),
                        description: format!(
                            "{} [{}]",
                            a.description,
                            bindings
                                .iter()
                                .filter(|(_, name)| name.as_str() == a.name)
                                .map(|(key, _)| key.as_str())
                                .collect::<Vec<_>>()
                                .join(", ")
                        ),
                        kind: "action".into(),
                    })
                    .collect();
            }
            Key::Ctrl(3) => {
                render.finish(&tty);
                tty.write(b"^C\r\n");
                return ReadResult::Cancel;
            }
            Key::Ctrl(4) if b.bytes.is_empty() => {
                if flags & 4 == 0 {
                    render.finish(&tty);
                    return ReadResult::Eof;
                }
            }
            Key::Enter => {
                if !abbr_blocked && syntax::expand(&mut b, &cfg) {
                    continue;
                }
                let mut check = b.bytes.clone();
                check.push(b'\n');
                if host.inspect(&check).status == 1 {
                    b.insert(b"\n")
                } else {
                    b.cursor = b.bytes.len();
                    render.draw(
                        &tty,
                        &Frame {
                            header: &prompt.header,
                            right: &prompt.right,
                            marker: &marker,
                            marker_color: prompt.marker_color.as_deref(),
                            prompt: cfg.prompt,
                            prompt_failed: status != 0,
                            bytes: &b.bytes,
                            cursor: b.cursor,
                            suggestion: &[],
                            menu: &[],
                            highlight: cfg.highlighting,
                            highlight_incomplete: context == 0,
                            live_diagnostics: if checked_draft == b.bytes {
                                &live_diagnostics
                            } else {
                                &[]
                            },
                            light: cfg.theme == "light",
                            diagnostic: None,
                        },
                    );
                    render.finish(&tty);
                    crate::history::record(&b.bytes, cwd);
                    return ReadResult::Accepted(b.bytes);
                }
            }
            Key::Text(text) => {
                if text == b" " {
                    let previous = b.bytes.clone();
                    if abbr_blocked || !syntax::expand(&mut b, &cfg) {
                        if previous != b.bytes {
                            b.bytes.insert(b.cursor, b' ');
                            b.cursor += 1;
                        } else {
                            b.insert(&text)
                        }
                    }
                } else {
                    b.insert(&text)
                }
                abbr_blocked = false;
                hist_index = None
            }
            Key::Ctrl(0) => b.insert(b" "),
            Key::PasteStatus(message) => notice = message.into(),
            Key::Paste(text) => {
                abbr_blocked = true;
                let text = normalize_paste(&text);
                b.insert(&text);
                hist_index = None
            }
            Key::Left | Key::Ctrl(2) => b.left(),
            Key::Right | Key::Ctrl(6) => {
                if !ghost.is_empty() {
                    b.insert(ghost)
                } else {
                    b.right()
                }
            }
            Key::Home | Key::Ctrl(1) => {
                b.reset_column();
                b.cursor = b.bytes[..b.cursor]
                    .iter()
                    .rposition(|&c| c == b'\n')
                    .map_or(0, |i| i + 1)
            }
            Key::Ctrl(5) if !ghost.is_empty() => b.insert(ghost),
            Key::End | Key::Ctrl(5) => {
                b.reset_column();
                b.cursor = b.bytes[b.cursor..]
                    .iter()
                    .position(|&c| c == b'\n')
                    .map_or(b.bytes.len(), |i| i + b.cursor)
            }
            Key::Ctrl(8) => b.backspace(),
            Key::Delete | Key::Ctrl(4) => b.delete(),
            Key::Alt(b'b') => b.word_left(),
            Key::Alt(b'f') => {
                if !ghost.is_empty() {
                    let n = ghost
                        .iter()
                        .position(u8::is_ascii_whitespace)
                        .map_or(ghost.len(), |i| i + 1);
                    b.insert(&ghost[..n]);
                } else {
                    b.word_right()
                }
            }
            Key::Ctrl(23) => {
                let end = b.cursor;
                b.word_left();
                let start = b.cursor;
                b.cursor = end;
                kill = b.bytes[start..end].to_vec();
                b.replace(start..end, &[])
            }
            Key::Ctrl(21) => {
                kill = b.bytes[..b.cursor].to_vec();
                b.replace(0..b.cursor, &[])
            }
            Key::Ctrl(11) => {
                kill = b.bytes[b.cursor..].to_vec();
                b.replace(b.cursor..b.bytes.len(), &[])
            }
            Key::Ctrl(25) => b.insert(&kill),
            Key::Ctrl(31) | Key::Ctrl(26) => b.undo(),
            Key::Alt(b'/') => b.redo(),
            Key::Alt(13) | Key::Alt(10) => b.insert(b"\n"),
            Key::Alt(b'e') | Key::Alt(b'v') => {
                external(&tty, &mut b);
                render.forget()
            }
            Key::Ctrl(12) => {
                tty.write(b"\x1b[2J\x1b[H");
                render.forget()
            }
            Key::Up | Key::Ctrl(16) => {
                if !b.vertical(true) && !history.is_empty() {
                    if hist_index.is_none() {
                        scratch = b.bytes.clone()
                    }
                    let i = hist_index.map_or(0, |i| usize::min(i + 1, history.len() - 1));
                    hist_index = Some(i);
                    b.set(history[i].clone())
                }
            }
            Key::Down | Key::Ctrl(14) => {
                if !b.vertical(false)
                    && let Some(i) = hist_index
                {
                    if i == 0 {
                        hist_index = None;
                        b.set(scratch.clone())
                    } else {
                        hist_index = Some(i - 1);
                        b.set(history[i - 1].clone())
                    }
                }
            }
            Key::PreviousLine => {
                b.vertical(true);
            }
            Key::NextLine => {
                b.vertical(false);
            }
            Key::DuplicateLine => {
                b.duplicate_line();
                hist_index = None;
            }
            Key::MoveLineUp | Key::MoveLineDown => {
                if b.move_line(key == Key::MoveLineUp) {
                    hist_index = None;
                }
            }
            Key::InsertLineAbove | Key::InsertLineBelow => {
                b.insert_line(key == Key::InsertLineAbove);
                hist_index = None;
            }
            Key::Ctrl(18) => {
                worker.cancel();
                pending = None;
                if flags & 1 != 0 {
                    history_version = host.refresh_history();
                    history = history_snapshot(host);
                }
                history_checked = Instant::now();
                affinity = crate::history::affinity(cwd);
                let mut picker = crate::history_picker::Picker::new(
                    &b,
                    cfg.history_match == "fuzzy",
                    cfg.history_directory,
                );
                picker.refresh(&history, &affinity, None);
                search = Some(picker);
            }
            Key::Tab | Key::BackTab | Key::CompleteRefresh if cfg.completions => {
                id += 1;
                pending = None;
                completion_search = key == Key::BackTab;
                completion_tab = key == Key::Tab;
                let kind = explicit_completion_kind(&cfg);
                if worker
                    .request_with_refresh(&request(id, kind, &b, &cfg), key == Key::CompleteRefresh)
                    .is_ok()
                {
                    pending = Some((id, b.bytes.clone(), b.cursor, "complete"));
                } else {
                    notice = "Completion worker unavailable".into()
                }
            }
            Key::Escape | Key::Ctrl(7) if pending.is_some() => {
                worker.cancel();
                pending = None;
            }
            _ => {}
        }
        if old_bytes != b.bytes {
            edit_time = Instant::now();
            if pending.is_some() {
                worker.cancel();
                pending = None;
            }
        }
    }
}
