//! Conservative lexical context only. Zsh's parser makes execution decisions.
#[derive(Clone, Debug)]
pub struct Token {
    pub start: usize,
    pub end: usize,
    pub value: Vec<u8>,
    pub command: bool,
    pub quoted: bool,
    pub dynamic: bool,
    pub kind: u8,
    pub open_quote: Option<usize>,
}

pub(crate) const LIVE_CHECK_MAX_DRAFT: usize = 4096;

/// The initial literal command word of a simple primary draft. Leave shell
/// prefixes, expansions, definitions and other ambiguous forms to Zsh.
pub(crate) fn literal_command(bytes: &[u8]) -> Option<std::ops::Range<usize>> {
    if bytes.len() > LIVE_CHECK_MAX_DRAFT || bytes.contains(&b'\n') {
        return None;
    }
    let start = bytes.iter().position(|b| !matches!(b, b' ' | b'\t'))?;
    let end = bytes[start..]
        .iter()
        .position(|b| matches!(b, b' ' | b'\t'))
        .map_or(bytes.len(), |len| start + len);
    let name = &bytes[start..end];
    if name.len() > 256
        || name.starts_with(b"-")
        || !name
            .iter()
            .all(|b| b.is_ascii_alphanumeric() || b"_./-".contains(b))
        || bytes[end..]
            .iter()
            .find(|b| !matches!(b, b' ' | b'\t'))
            .is_some_and(|b| matches!(b, b'(' | b'{'))
    {
        return None;
    }
    Some(start..end)
}

pub(crate) struct LiteralRedirection<'a> {
    pub range: std::ops::Range<usize>,
    pub path: &'a [u8],
    pub output: bool,
}

pub(crate) fn literal_redirections(
    bytes: &[u8],
    mut may_expand: impl FnMut(&Token) -> bool,
) -> Vec<LiteralRedirection<'_>> {
    if bytes.len() > LIVE_CHECK_MAX_DRAFT
        || bytes.contains(&b'\n')
        || !bytes.iter().any(|b| matches!(b, b'<' | b'>'))
    {
        return vec![];
    }
    let tokens = lex_tokens(bytes);
    let tokens = tokens.split(|t| t.kind == 4).next().unwrap_or_default();
    if !tokens
        .first()
        .is_some_and(|t| t.command && literal_command(&bytes[..t.end]) == Some(t.start..t.end))
        || tokens.len() > 64
        || tokens.iter().any(|t| {
            t.dynamic
                || t.open_quote.is_some()
                || (t.kind == 3 && !matches!(t.value.as_slice(), b"<" | b">" | b">>"))
                || may_expand(t)
        })
        || tokens.last().is_some_and(|t| t.kind == 3)
    {
        return vec![];
    }
    let mut redirections = Vec::new();
    for pair in tokens.windows(2) {
        let [operator, target] = pair else {
            unreachable!()
        };
        if operator.kind != 3 {
            continue;
        }
        if target.kind == 3 {
            return vec![];
        }
        let raw = &bytes[target.start..target.end];
        let path = match raw {
            [b'\'', path @ .., b'\''] if !path.contains(&b'\'') => path,
            [b'"', path @ .., b'"'] if !path.iter().any(|b| b"\"\\$`!".contains(b)) => path,
            _ if raw
                .iter()
                .all(|b| b.is_ascii_alphanumeric() || b"_./-".contains(b)) =>
            {
                raw
            }
            _ => continue,
        };
        if !path.iter().any(u8::is_ascii_control) {
            redirections.push(LiteralRedirection {
                range: target.start..target.end,
                path,
                output: operator.value != b"<",
            });
        }
    }
    redirections
}

fn lex_tokens(bytes: &[u8]) -> Vec<Token> {
    let mut out = Vec::new();
    let mut i = 0;
    let mut command = true;
    let mut redirection = false;
    while i < bytes.len() {
        if bytes[i].is_ascii_whitespace() {
            if bytes[i] == b'\n' {
                command = true;
            }
            i += 1;
            continue;
        }
        let start = i;
        if bytes[i] == b'#' {
            while i < bytes.len() && bytes[i] != b'\n' {
                i += 1
            }
            out.push(Token {
                start,
                end: i,
                value: bytes[start..i].to_vec(),
                command: false,
                quoted: false,
                dynamic: false,
                kind: 4,
                open_quote: None,
            });
            continue;
        }
        if b";|&<>".contains(&bytes[i]) {
            let c = bytes[i];
            i += 1;
            while i < bytes.len() && bytes[i] == c {
                i += 1
            }
            if c == b'<' || c == b'>' {
                redirection = true
            } else {
                command = true;
                redirection = false
            }
            out.push(Token {
                start,
                end: i,
                value: bytes[start..i].to_vec(),
                command: false,
                quoted: false,
                dynamic: false,
                kind: 3,
                open_quote: None,
            });
            continue;
        }
        let mut value = Vec::new();
        let mut quote = 0;
        let mut quote_start = 0;
        let mut quoted = false;
        let mut dynamic = false;
        while i < bytes.len() {
            let c = bytes[i];
            if quote == 0 && (c.is_ascii_whitespace() || b";|&<>".contains(&c)) {
                break;
            }
            if c == b'\\' && quote != b'\'' {
                quoted = true;
                i += 1;
                if i < bytes.len() {
                    value.push(bytes[i]);
                    i += 1
                }
                continue;
            }
            if c == b'\'' || c == b'"' {
                if quote == 0 {
                    quote = c;
                    quote_start = i;
                    quoted = true;
                    i += 1;
                    continue;
                } else if quote == c {
                    quote = 0;
                    i += 1;
                    continue;
                }
            }
            if quote != b'\'' && b"$`(){[]}*?".contains(&c) {
                dynamic = true
            }
            value.push(c);
            i += 1;
        }
        let assignment = command && value.contains(&b'=');
        let is_command = command && !redirection && !assignment;
        out.push(Token {
            start,
            end: i,
            value,
            command: is_command,
            quoted,
            dynamic,
            kind: if quoted {
                2
            } else if is_command {
                1
            } else {
                0
            },
            // The lexer does not model nested substitutions or ANSI-C quotes.
            open_quote: (quote != 0 && !dynamic).then_some(quote_start),
        });
        if redirection {
            redirection = false
        } else if !assignment {
            command = false
        }
    }
    out
}
/// Mark heredoc contents as data, including unfinished documents.
pub fn tokens(bytes: &[u8]) -> Vec<Token> {
    let mut ts = lex_tokens(bytes);
    let mut ranges = Vec::new();
    let mut previous_end = 0;
    for pair in ts.windows(2) {
        if pair[0].kind != 3 || pair[0].value != b"<<" {
            continue;
        }
        let Some(newline) = bytes[pair[1].end..].iter().position(|&b| b == b'\n') else {
            continue;
        };
        let start = (pair[1].end + newline + 1).max(previous_end);
        let mut delimiter = pair[1].value.as_slice();
        let strip = delimiter.starts_with(b"-");
        if strip {
            delimiter = &delimiter[1..];
        }
        let mut end = start;
        for line in bytes[start..].split_inclusive(|&b| b == b'\n') {
            end += line.len();
            let mut value = line.strip_suffix(b"\n").unwrap_or(line);
            if strip {
                while value.starts_with(b"\t") {
                    value = &value[1..];
                }
            }
            if value == delimiter {
                break;
            }
        }
        previous_end = end;
        if start < end {
            ranges.push(start..end);
        }
    }
    for range in ranges {
        ts.retain(|t| t.end <= range.start || t.start >= range.end);
        ts.push(Token {
            start: range.start,
            end: range.end,
            value: bytes[range.clone()].to_vec(),
            command: false,
            quoted: true,
            dynamic: false,
            kind: 5,
            open_quote: None,
        });
    }
    ts.sort_by_key(|t| t.start);
    ts
}

pub fn expand(b: &mut crate::buffer::Buffer, c: &crate::config::Config) -> bool {
    if b.cursor < b.bytes.len() && !b.bytes[b.cursor].is_ascii_whitespace() {
        return false;
    }
    let ts = tokens(&b.bytes[..b.cursor]);
    let Some(t) = ts.last() else { return false };
    if t.end != b.cursor || t.quoted || t.dynamic || t.kind >= 3 {
        return false;
    }
    let Ok(name) = std::str::from_utf8(&t.value) else {
        return false;
    };
    let Some(rule) = c.abbreviations.get(name) else {
        return false;
    };
    if !t.command && rule.position != "anywhere" {
        return false;
    }
    let offset = rule.expansion.find("{{cursor}}");
    let replacement = rule.expansion.replace("{{cursor}}", "");
    b.replace(t.start..t.end, replacement.as_bytes());
    if let Some(offset) = offset {
        b.cursor = t.start + offset;
        return true;
    }
    false
}
pub fn quote(bytes: &[u8]) -> Vec<u8> {
    if !bytes.is_empty()
        && bytes
            .iter()
            .all(|b| b.is_ascii_alphanumeric() || b"_./-:@%+=,".contains(b))
    {
        return bytes.to_vec();
    }
    quote_literal(bytes)
}

pub(crate) fn quote_literal(bytes: &[u8]) -> Vec<u8> {
    let mut out = vec![b'\''];
    for &b in bytes {
        if b == b'\'' {
            out.extend_from_slice(b"'\\''")
        } else {
            out.push(b)
        }
    }
    out.push(b'\'');
    out
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn contexts() {
        let ts = tokens(b"X=1 git x; echo 'a;b' # hi");
        assert!(ts[1].command);
        assert!(ts[4].command);
        assert!(ts[5].quoted);
        assert_eq!(ts[6].kind, 4);
    }
    #[test]
    fn template_undo_and_quotes() {
        let mut c = crate::config::Config::default();
        c.abbreviations.insert(
            "g".into(),
            crate::config::Abbreviation {
                expansion: "git {{cursor}} --help".into(),
                position: "command".into(),
            },
        );
        let mut b = crate::buffer::Buffer::default();
        b.insert(b"g");
        assert!(expand(&mut b, &c));
        assert_eq!(b.cursor, 4);
        b.undo();
        assert_eq!(b.bytes, b"g");
        b.set(b"echo g".to_vec());
        assert!(!expand(&mut b, &c));
        assert_eq!(b.bytes, b"echo g");
    }
}

#[cfg(test)]
mod heredoc_tests {
    #[test]
    fn body_is_not_a_command() {
        let ts = super::tokens(b"cat <<'EOF'\ngco");
        assert_eq!(ts.last().unwrap().kind, 5);
        let ts = super::tokens(b"cat <<EOF\ngco\nEOF\ngco");
        assert!(ts.last().unwrap().command);
    }
}
