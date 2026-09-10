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
            });
            continue;
        }
        let mut value = Vec::new();
        let mut quote = 0;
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
