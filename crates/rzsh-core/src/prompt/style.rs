use super::Module;
use serde::{Deserialize, Serialize};
use std::ops::Range;

#[derive(Clone, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(default, deny_unknown_fields)]
pub struct Style {
    pub color: Option<String>,
    pub background: Option<String>,
    pub symbol: Option<String>,
    pub format: Option<String>,
}

pub(super) fn literal(s: &str, max: usize) -> bool {
    s.len() <= max && !s.chars().any(char::is_control)
}

pub(super) fn color(name: &str, background: bool) -> Option<String> {
    let base = if background { 40 } else { 30 };
    let colors = [
        "black", "red", "green", "yellow", "blue", "magenta", "cyan", "white",
    ];
    if let Some(index) = colors.iter().position(|c| *c == name) {
        return Some(format!("\x1b[{}m", base + index));
    }
    let hex = name.strip_prefix('#')?;
    if hex.len() != 6 || !hex.bytes().all(|b| b.is_ascii_hexdigit()) {
        return None;
    }
    let rgb = u32::from_str_radix(hex, 16).ok()?;
    Some(format!(
        "\x1b[{};2;{};{};{}m",
        base + 8,
        rgb >> 16,
        rgb >> 8 & 255,
        rgb & 255
    ))
}

// Substitute once: braces in a branch name or a configured symbol are data.
fn expand(format: &str, symbol: &str, value: &str, text: &str) -> Option<String> {
    let mut rest = format;
    let mut out = String::new();
    while let Some(i) = rest.find(['{', '}']) {
        out.push_str(&rest[..i]);
        rest = &rest[i..];
        let (token, replacement) = [
            ("{{", "{"),
            ("}}", "}"),
            ("{symbol}", symbol),
            ("{value}", value),
            ("{text}", text),
        ]
        .into_iter()
        .find(|(t, _)| rest.starts_with(t))?;
        out.push_str(replacement);
        if out.len() > 8192 {
            return None;
        }
        rest = &rest[token.len()..];
    }
    out.push_str(rest);
    Some(out)
}

impl Style {
    pub(super) fn validate(&self) -> bool {
        self.color
            .as_deref()
            .is_none_or(|c| color(c, false).is_some())
            && self
                .background
                .as_deref()
                .is_none_or(|c| color(c, true).is_some())
            && self.symbol.as_deref().is_none_or(|s| literal(s, 64))
            && self
                .format
                .as_deref()
                .is_none_or(|f| literal(f, 256) && expand(f, "", "", "").is_some())
    }

    fn label(&self, module: Module, text: &str) -> String {
        let default = match module {
            Module::Python => "py",
            Module::Rust => "rust",
            Module::Nodejs => "node",
            Module::Go => "go",
            Module::Aws => "aws",
            Module::Kubernetes => "k8s",
            Module::Docker => "docker",
            Module::Jobs => "jobs",
            Module::Shlvl => "lvl",
            Module::Status => "exit",
            _ => "",
        };
        let value = text
            .strip_prefix(default)
            .and_then(|s| s.strip_prefix(' '))
            .unwrap_or(text);
        let symbol = self.symbol.as_deref().unwrap_or(default);
        if let Some(format) = &self.format {
            expand(format, symbol, value, text).unwrap_or_default()
        } else if symbol.is_empty() {
            value.to_owned()
        } else {
            format!("{symbol} {value}")
        }
    }
}

/// All ranges are in unstyled UTF-8. The terminal clips before inserting ANSI.
#[derive(Default)]
pub struct Header {
    pub text: String,
    colors: Vec<(Range<usize>, String)>,
}

impl Header {
    #[cfg(test)]
    pub(crate) const EMPTY: Self = Self {
        text: String::new(),
        colors: Vec::new(),
    };

    pub(super) fn push(&mut self, module: Module, text: &str, style: Option<&Style>) {
        if text.is_empty() {
            return;
        }
        let label = style.map(|s| s.label(module, text));
        let text = label.as_deref().unwrap_or(text);
        if text.is_empty() {
            return;
        }
        if !self.text.is_empty() {
            self.text.push_str("  ");
        }
        let start = self.text.len();
        self.text.push_str(text);
        if let Some(style) = style {
            let mut code = style
                .color
                .as_deref()
                .and_then(|s| color(s, false))
                .unwrap_or_default();
            if let Some(bg) = style.background.as_deref().and_then(|s| color(s, true)) {
                code.push_str(&bg);
            }
            if !code.is_empty() {
                self.colors.push((start..self.text.len(), code));
            }
        }
    }

    pub(crate) fn paint(&self, clipped: &str, base: &str) -> String {
        if base.is_empty() || clipped.is_empty() {
            return clipped.to_owned();
        }
        let mut out = String::from(base);
        let mut start = if clipped == self.text {
            0
        } else {
            out.push('…');
            self.text.len() - clipped.strip_prefix('…').unwrap().len()
        };
        for (range, code) in &self.colors {
            if range.end <= start {
                continue;
            }
            let from = start.max(range.start);
            out.push_str(&self.text[start..from]);
            out.push_str(code);
            out.push_str(&self.text[from..range.end]);
            out.push_str("\x1b[0m");
            out.push_str(base);
            start = range.end;
        }
        out.push_str(&self.text[start..]);
        out.push_str("\x1b[0m");
        out
    }
}
