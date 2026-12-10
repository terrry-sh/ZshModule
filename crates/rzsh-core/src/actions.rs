//! Names, defaults and dispatch for actions available in the editing context.
use crate::terminal::Key;
use std::collections::BTreeMap;

pub struct Action {
    pub name: &'static str,
    pub description: &'static str,
    pub keys: &'static [&'static str],
    pub context: &'static str,
    key: fn() -> Key,
}
macro_rules! actions {
    ($(($name:literal, $description:literal, [$($binding:literal),*], $key:expr)),* $(,)?) => {
        pub static ACTIONS: &[Action] = &[$(Action {
            name: $name, description: $description, keys: &[$($binding),*],
            context: "editing", key: || $key,
        }),*];
    };
}
actions! {
    ("action-picker", "Find and invoke an editor action", ["alt-x"], Key::Alt(b'x')),
    ("inspect-input", "Inspect input with the Zsh parser", ["alt-i"], Key::Alt(b'i')),
    ("history-search", "Search and preview command history", ["ctrl-r"], Key::Ctrl(18)),
    ("recent-directory", "Search recent directories and stage cd (empty prompt)", [], Key::RecentDirectory),
    ("recent-directory-insert", "Insert a recent directory as a literal argument", [], Key::RecentDirectoryInsert),
    ("complete", "Complete the current argument", ["tab"], Key::Tab),
    ("complete-search", "Complete the current argument and open search", ["backtab"], Key::BackTab),
    ("complete-refresh", "Refresh completion without cached results", [], Key::CompleteRefresh),
    ("external-editor", "Edit the draft in the external editor", ["alt-e", "alt-v"], Key::Alt(b'e')),
    ("accept-suggestion", "Accept suggestion or move right", ["right", "ctrl-f"], Key::Right),
    ("accept-word", "Accept suggestion word or move one word", ["alt-f"], Key::Alt(b'f')),
    ("accept-or-end", "Accept suggestion or move to end of line", ["ctrl-e"], Key::Ctrl(5)),
    ("end-of-line", "Move to end of line", ["end"], Key::End),
    ("beginning-of-line", "Move to beginning of line", ["home", "ctrl-a"], Key::Home),
    ("backward-char", "Move left one grapheme", ["left", "ctrl-b"], Key::Left),
    ("backward-word", "Move left one word", ["alt-b"], Key::Alt(b'b')),
    ("backspace", "Delete previous grapheme", ["backspace"], Key::Ctrl(8)),
    ("delete-char", "Delete next grapheme", ["delete"], Key::Delete),
    ("delete-or-eof", "Delete next grapheme or exit an empty prompt", ["ctrl-d"], Key::Ctrl(4)),
    ("kill-word", "Cut previous word", ["ctrl-w"], Key::Ctrl(23)),
    ("kill-before", "Cut input before cursor", ["ctrl-u"], Key::Ctrl(21)),
    ("kill-after", "Cut input after cursor", ["ctrl-k"], Key::Ctrl(11)),
    ("yank", "Insert the last cut text", ["ctrl-y"], Key::Ctrl(25)),
    ("undo", "Undo the last edit", ["ctrl-_", "ctrl-z"], Key::Ctrl(31)),
    ("redo", "Redo the last undone edit", ["alt-/"], Key::Alt(b'/')),
    ("insert-newline", "Insert a newline without submitting", ["alt-enter"], Key::Alt(13)),
    ("literal-space", "Insert space without expanding an abbreviation", ["ctrl-space"], Key::Ctrl(0)),
    ("clear-screen", "Clear and redraw the screen", ["ctrl-l"], Key::Ctrl(12)),
    ("previous-history", "Move up or recall the previous command", ["up", "ctrl-p"], Key::Up),
    ("next-history", "Move down or recall the next command", ["down", "ctrl-n"], Key::Down),
    ("previous-line", "Move to the previous logical line (no history)", [], Key::PreviousLine),
    ("next-line", "Move to the next logical line (no history)", [], Key::NextLine),
    ("duplicate-line", "Duplicate the logical line below and follow the copy", [], Key::DuplicateLine),
    ("move-line-up", "Swap the logical line with the one above", [], Key::MoveLineUp),
    ("move-line-down", "Swap the logical line with the one below", [], Key::MoveLineDown),
    ("insert-line-above", "Insert an empty logical line above at column zero", [], Key::InsertLineAbove),
    ("insert-line-below", "Insert an empty logical line below at column zero", [], Key::InsertLineBelow),
    ("submit", "Submit complete input or continue an incomplete construct", ["enter"], Key::Enter),
    ("cancel", "Cancel the current input", ["ctrl-c"], Key::Ctrl(3)),
    ("dismiss", "Dismiss pending completion", ["escape", "ctrl-g"], Key::Escape),
}

pub fn find(name: &str) -> Option<&'static Action> {
    ACTIONS.iter().find(|a| a.name == name)
}
pub fn key_name(key: &Key) -> Option<String> {
    Some(match key {
        Key::Ctrl(0) => "ctrl-space".into(),
        Key::Ctrl(8) => "backspace".into(),
        Key::Ctrl(31) => "ctrl-_".into(),
        Key::Ctrl(n @ 1..=26) => format!("ctrl-{}", (b'a' + n - 1) as char),
        Key::Alt(10 | 13) => "alt-enter".into(),
        Key::Alt(c) if c.is_ascii_lowercase() || *c == b'/' => format!("alt-{}", *c as char),
        Key::Left => "left".into(),
        Key::Right => "right".into(),
        Key::Up => "up".into(),
        Key::Down => "down".into(),
        Key::Home => "home".into(),
        Key::End => "end".into(),
        Key::Delete => "delete".into(),
        Key::Tab => "tab".into(),
        Key::BackTab => "backtab".into(),
        Key::Enter => "enter".into(),
        Key::Escape => "escape".into(),
        _ => return None,
    })
}
fn canonical(name: &str) -> &str {
    match name {
        "ctrl-h" => "backspace",
        "ctrl-i" => "tab",
        "ctrl-j" | "ctrl-m" => "enter",
        _ => name,
    }
}
pub fn bindings(custom: &BTreeMap<String, String>) -> Result<BTreeMap<String, String>, String> {
    let mut result = BTreeMap::new();
    for action in ACTIONS {
        for key in action.keys {
            result.insert((*key).into(), action.name.into());
        }
    }
    let mut configured = BTreeMap::new();
    for (key, action) in custom {
        let name = canonical(key);
        let control = name
            .strip_prefix("ctrl-")
            .is_some_and(|s| s.len() == 1 && s.as_bytes()[0].is_ascii_lowercase());
        let alt = name
            .strip_prefix("alt-")
            .is_some_and(|s| s.len() == 1 && s.as_bytes()[0].is_ascii_lowercase());
        if !result.contains_key(name) && !control && !alt {
            return Err(format!("unsupported binding: {key}"));
        }
        if find(action).is_none() {
            return Err(format!("unknown action: {action}"));
        }
        if let Some(previous) = configured.insert(name, key) {
            return Err(format!(
                "binding conflict: {previous} and {key} are the same terminal key"
            ));
        }
        result.insert(name.into(), action.clone());
    }
    Ok(result)
}
pub fn remap(key: Key, bindings: &BTreeMap<String, String>) -> Key {
    key_name(&key)
        .and_then(|name| bindings.get(&name))
        .and_then(|name| find(name))
        .map_or(key, |action| (action.key)())
}
pub fn invoke(action: &Action) -> Key {
    (action.key)()
}
pub fn help(custom: &BTreeMap<String, String>) -> String {
    let bindings = bindings(custom).expect("validated configuration");
    ACTIONS
        .iter()
        .map(|a| {
            let keys = bindings
                .iter()
                .filter(|(_, name)| name.as_str() == a.name)
                .map(|(key, _)| key.as_str())
                .collect::<Vec<_>>()
                .join(", ");
            format!("{} [{}] ({}) — {}", a.name, keys, a.context, a.description)
        })
        .collect::<Vec<_>>()
        .join("\n")
}
