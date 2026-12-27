//! Bounded, manifest-only discovery for npm run.
use crate::{
    completion::Entry,
    completion_context::{Context, Value},
    protocol::{Outcome, Request},
    syntax,
};
use serde::Deserialize;
use std::{
    collections::{BTreeMap, BTreeSet},
    ffi::OsStr,
    fs::{self, OpenOptions},
    io::{ErrorKind, Read},
    os::unix::{ffi::OsStrExt, fs::OpenOptionsExt},
    path::{Component, Path, PathBuf},
};

const MAX_MANIFEST: u64 = 1024 * 1024;

#[derive(Deserialize)]
struct Package {
    name: Option<serde_json::Value>,
    #[serde(default)]
    scripts: BTreeMap<String, serde_json::Value>,
    workspaces: Option<serde_json::Value>,
}

fn read_package(file: &Path) -> Result<Option<Package>, Outcome> {
    let file = match OpenOptions::new()
        .read(true)
        .custom_flags(libc::O_NONBLOCK)
        .open(file)
    {
        Ok(file) => file,
        Err(error) if error.kind() == ErrorKind::NotFound => return Ok(None),
        Err(_) => return Err(Outcome::ProviderFailure),
    };
    let metadata = file.metadata().map_err(|_| Outcome::ProviderFailure)?;
    if !metadata.is_file() || metadata.len() > MAX_MANIFEST {
        return Err(Outcome::InvalidData);
    }
    let mut content = Vec::new();
    file.take(MAX_MANIFEST + 1)
        .read_to_end(&mut content)
        .map_err(|_| Outcome::ProviderFailure)?;
    if content.len() as u64 > MAX_MANIFEST {
        return Err(Outcome::InvalidData);
    }
    let content = content.strip_prefix(b"\xef\xbb\xbf").unwrap_or(&content);
    serde_json::from_slice(content)
        .map(Some)
        .map_err(|_| Outcome::InvalidData)
}

fn script_names(package: Package) -> impl Iterator<Item = String> {
    package
        .scripts
        .into_iter()
        .filter(|(name, script)| {
            script.is_string()
                && !name.is_empty()
                && name.len() <= 256
                && !name.starts_with('-')
                && !name.chars().any(char::is_control)
        })
        .map(|(name, _)| name)
}

fn script_entry(name: String) -> Entry {
    (name.into_bytes(), "npm script".into(), "literal")
}

fn within_root(root: &Path, file: &Path) -> Result<Option<PathBuf>, Outcome> {
    match file.canonicalize() {
        Ok(file) => Ok(file.starts_with(root).then_some(file)),
        Err(error) if error.kind() == ErrorKind::NotFound => Ok(None),
        Err(_) => Err(Outcome::ProviderFailure),
    }
}

fn workspace_members(root: &Path, config: serde_json::Value) -> Result<BTreeSet<PathBuf>, Outcome> {
    #[derive(Deserialize)]
    #[serde(untagged)]
    enum Workspaces {
        Paths(Vec<String>),
        Object { packages: Vec<String> },
    }

    let patterns = match Workspaces::deserialize(config).map_err(|_| Outcome::InvalidData)? {
        Workspaces::Paths(patterns) | Workspaces::Object { packages: patterns } => patterns,
    };
    if patterns.len() > 64 {
        return Err(Outcome::InvalidData);
    }
    let mut members = BTreeSet::new();
    let mut budget = 4096;
    for pattern in patterns {
        let path = Path::new(pattern.strip_prefix("./").unwrap_or(&pattern));
        let wildcard = path.file_name().is_some_and(|name| name == "*");
        let base = if wildcard {
            path.parent().unwrap()
        } else {
            path
        };
        if path.as_os_str().is_empty()
            || pattern.len() > 1024
            || base.components().any(|part| {
                !matches!(part, Component::Normal(name)
                    if name != "node_modules"
                        && !name.to_string_lossy().contains(['*', '?', '[', ']', '{', '}', '!', '\\', '\0']))
            })
        {
            // Do not use a partial expansion when a pattern might exclude members.
            return Err(Outcome::InvalidData);
        }
        if wildcard {
            let base = root.join(base);
            let Some(directory) = within_root(root, &base)? else {
                continue;
            };
            for item in fs::read_dir(directory).map_err(|_| Outcome::ProviderFailure)? {
                budget = usize::checked_sub(budget, 1).ok_or(Outcome::InvalidData)?;
                let item = item.map_err(|_| Outcome::ProviderFailure)?;
                if item.file_name() == "node_modules"
                    || item.file_name().to_string_lossy().starts_with('.')
                    || !item.path().is_dir()
                {
                    continue;
                }
                members.insert(base.join(item.file_name()));
            }
        } else {
            members.insert(root.join(base));
        }
        if members.len() > 128 {
            return Err(Outcome::InvalidData);
        }
    }
    Ok(members)
}

enum WorkspaceQuery<'a> {
    Names,
    Paths(&'a [u8]),
    Scripts(&'a [Vec<u8>]),
}

struct WorkspaceSelector<'a> {
    word: &'a [u8],
    path: PathBuf,
    matched: bool,
}

fn selector_path(cwd: &Path, selector: &[u8]) -> PathBuf {
    // npm resolves a directory selector lexically against the working directory.
    let mut path = PathBuf::new();
    for part in cwd.join(OsStr::from_bytes(selector)).components() {
        match part {
            Component::ParentDir => {
                path.pop();
            }
            Component::CurDir => {}
            _ => path.push(part),
        }
    }
    path
}

fn path_candidate(cwd: &Path, member: &Path, prefix: &[u8]) -> PathBuf {
    if prefix.starts_with(b"/") {
        return member.to_owned();
    }
    let common = cwd
        .components()
        .zip(member.components())
        .take_while(|(left, right)| left == right)
        .count();
    let mut relative = PathBuf::new();
    relative.extend(cwd.components().skip(common).map(|_| ".."));
    relative.extend(member.components().skip(common));
    if prefix == b"." || prefix.starts_with(b"./") {
        PathBuf::from("./").join(relative)
    } else if relative.as_os_str().is_empty() {
        PathBuf::from(".")
    } else {
        relative
    }
}

fn workspace_entries(cwd: &Path, query: WorkspaceQuery<'_>) -> Result<Vec<Entry>, Outcome> {
    for directory in cwd.ancestors().take(32) {
        let Some(config) =
            read_package(&directory.join("package.json"))?.and_then(|p| p.workspaces)
        else {
            continue;
        };
        let root = directory
            .canonicalize()
            .map_err(|_| Outcome::ProviderFailure)?;
        let cwd = cwd.canonicalize().map_err(|_| Outcome::ProviderFailure)?;
        let mut selectors: Vec<_> = match query {
            WorkspaceQuery::Scripts(words) => words
                .iter()
                .map(|word| WorkspaceSelector {
                    word,
                    path: selector_path(&cwd, word),
                    matched: false,
                })
                .collect(),
            _ => vec![],
        };
        let root_manifest = root.join("package.json");
        let mut manifests = BTreeSet::new();
        let mut names = BTreeSet::new();
        let mut entries = Vec::new();
        let mut common_scripts: Option<BTreeSet<String>> = None;
        for member in workspace_members(&root, config)? {
            let Some(directory) = within_root(&root, &member)? else {
                continue;
            };
            if !directory.is_dir() {
                continue;
            }
            let Some(manifest) = within_root(&root, &directory.join("package.json"))? else {
                continue;
            };
            if manifest == root_manifest || !manifests.insert(manifest.clone()) {
                continue;
            }
            let Some(package) = read_package(&manifest)? else {
                continue;
            };
            let Some(name) = package.name.as_ref().and_then(serde_json::Value::as_str) else {
                continue;
            };
            if name.is_empty()
                || name.len() > 256
                || name.starts_with('-')
                || !name
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b"@/._-".contains(&b))
            {
                continue;
            }
            if !names.insert(name.to_owned()) {
                return Err(Outcome::InvalidData);
            }
            match query {
                WorkspaceQuery::Names => {
                    entries.push((name.as_bytes().to_vec(), "npm workspace".into(), "literal"));
                }
                WorkspaceQuery::Paths(prefix) => {
                    let path = path_candidate(&cwd, &member, prefix);
                    let value = path.as_os_str().as_bytes();
                    if value.starts_with(prefix) && !value.iter().any(u8::is_ascii_control) {
                        entries.push((value.to_vec(), "npm workspace directory".into(), "literal"));
                    }
                }
                WorkspaceQuery::Scripts(_) => {
                    let mut matched_member = false;
                    for selector in &mut selectors {
                        if selector.word == name.as_bytes() || selector.path == member {
                            if selector.matched {
                                return Err(Outcome::InvalidData);
                            }
                            selector.matched = true;
                            matched_member = true;
                        } else if member.parent() == Some(selector.path.as_path()) {
                            // Group selectors are outside the exact-member scope.
                            return Ok(vec![]);
                        }
                    }
                    if matched_member {
                        if let Some(common) = &mut common_scripts {
                            common.retain(|name| {
                                package
                                    .scripts
                                    .get(name)
                                    .is_some_and(serde_json::Value::is_string)
                            });
                        } else {
                            common_scripts = Some(script_names(package).collect());
                        }
                    }
                }
            }
        }
        if selectors.iter().all(|selector| selector.matched) {
            entries.extend(common_scripts.into_iter().flatten().map(script_entry));
        }
        return Ok(entries);
    }
    Ok(vec![])
}

fn workspace_flag(word: &[u8]) -> bool {
    matches!(word, b"--workspace" | b"-w")
}

enum Target {
    Workspace,
    Script,
}

fn target(c: &Context) -> Option<(Target, &[Vec<u8>])> {
    let [_, subcommand, args @ ..] = c.words.as_slice() else {
        return None;
    };
    if !matches!(subcommand.as_slice(), b"run" | b"run-script") || c.prefix.starts_with(b"-") {
        return None;
    }
    match c.value {
        Some(Value::NpmWorkspace) if !c.head.is_empty() => Some((Target::Workspace, args)),
        Some(Value::NpmWorkspace) => {
            let (flag, prior) = args.split_last()?;
            workspace_flag(flag).then_some((Target::Workspace, prior))
        }
        None => Some((Target::Script, args)),
        Some(_) => None,
    }
}

fn read_selectors<'a>(
    mut args: impl Iterator<Item = &'a [u8]>,
    allow_script: &mut bool,
    selectors: &mut Vec<Vec<u8>>,
) -> Option<()> {
    while let Some(arg) = args.next() {
        let selector = if workspace_flag(arg) {
            args.next()?
        } else if let Some(selector) = arg
            .strip_prefix(b"--workspace=")
            .or_else(|| arg.strip_prefix(b"-w="))
        {
            selector
        } else if *allow_script && !arg.starts_with(b"-") {
            *allow_script = false;
            continue;
        } else {
            return None;
        };
        if selector.is_empty() || selector.starts_with(b"-") || selectors.len() == 32 {
            return None;
        }
        selectors.push(selector.to_vec());
    }
    Some(())
}

fn suffix_args(suffix: &[u8]) -> Option<Vec<Vec<u8>>> {
    let mut end = 0;
    let mut args = Vec::new();
    for token in syntax::tokens(suffix) {
        if suffix[end..token.start].contains(&b'\n') || token.kind >= 4 || token.value == b"--" {
            break;
        }
        if token.kind == 3 || token.dynamic || token.open_quote.is_some() {
            return None;
        }
        args.push(token.value);
        end = token.end;
    }
    Some(args)
}

pub(crate) fn entries(r: &Request, c: &Context, cwd: &Path) -> Option<Result<Vec<Entry>, Outcome>> {
    let (target, prior) = target(c)?;
    let mut allow_script = matches!(target, Target::Workspace);
    let mut selectors = Vec::new();
    // Parse each side separately so a flag cannot consume the active token.
    read_selectors(
        prior.iter().map(Vec::as_slice),
        &mut allow_script,
        &mut selectors,
    )?;
    let following = suffix_args(&r.line[c.end..])?;
    read_selectors(
        following.iter().map(Vec::as_slice),
        &mut allow_script,
        &mut selectors,
    )?;
    Some(match target {
        Target::Script if selectors.is_empty() => local_scripts(cwd),
        Target::Script => workspace_entries(cwd, WorkspaceQuery::Scripts(&selectors)),
        Target::Workspace => {
            let path_prefix = c.prefix.starts_with(b".")
                || (!c.prefix.starts_with(b"@") && c.prefix.contains(&b'/'));
            let query = if path_prefix {
                WorkspaceQuery::Paths(&c.prefix)
            } else {
                WorkspaceQuery::Names
            };
            workspace_entries(cwd, query)
        }
    })
}

fn local_scripts(cwd: &Path) -> Result<Vec<Entry>, Outcome> {
    for directory in cwd.ancestors().take(32) {
        if let Some(package) = read_package(&directory.join("package.json"))? {
            return Ok(script_names(package).map(script_entry).collect());
        }
    }
    Ok(vec![])
}
