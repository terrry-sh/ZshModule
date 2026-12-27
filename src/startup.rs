//! Process entry before Zsh installs signals or starts any workers.
use serde_json::json;
use std::{
    env,
    ffi::{CStr, c_char},
    fs,
    io::{self, Write},
    os::unix::fs::OpenOptionsExt,
    path::PathBuf,
    process::Command,
};

#[unsafe(no_mangle)]
extern "C" fn rzsh_profile() -> *const c_char {
    concat!(include_str!("../profile/.zshrc"), "\0")
        .as_ptr()
        .cast()
}

// Called once by main with the original argc/argv. Return to C before entering
// Zsh so that non-local shell control flow never crosses this Rust frame.
#[unsafe(no_mangle)]
unsafe extern "C" fn rzsh_start(argc: i32, argv: *const *const c_char) -> i32 {
    let args = unsafe { std::slice::from_raw_parts(argv, argc as usize) };
    let arg = |i: usize| {
        args.get(i)
            .map(|p| unsafe { CStr::from_ptr(*p) }.to_bytes())
    };
    if arg(1) == Some(b"--internal-worker") {
        crate::worker::run(arg(2));
        return 0;
    }
    // Honor explicit shell emulation names, including login shells and ARGV0.
    // `rzsh` itself must be normalized by main to avoid restricted mode.
    let name = arg(0)
        .unwrap_or_default()
        .rsplit(|b| *b == b'/')
        .next()
        .unwrap_or_default();
    let name = name.strip_prefix(b"-").unwrap_or(name);
    if matches!(name, b"zsh" | b"sh" | b"ksh" | b"bash")
        || (name != b"rzsh"
            && env::current_exe().is_ok_and(|exe| {
                exe.file_name()
                    .is_some_and(|file| file.as_encoded_bytes() != name)
            }))
    {
        return -4;
    }
    match dispatch(arg(1).unwrap_or_default(), arg(2), argc) {
        Ok(code) => code,
        Err(err) => {
            eprintln!("rzsh: {err}");
            1
        }
    }
}

fn directory(key: &str, xdg: &str, fallback: &str) -> PathBuf {
    let value = |key| {
        env::var_os(key)
            .filter(|s| !s.is_empty())
            .map(PathBuf::from)
    };
    let dir = value(key).unwrap_or_else(|| {
        value(xdg)
            .unwrap_or_else(|| value("HOME").unwrap_or_default().join(fallback))
            .join("rzsh")
    });
    // Single-threaded process startup.
    unsafe { env::set_var(key, &dir) };
    dir
}

fn dispatch(cmd: &[u8], arg: Option<&[u8]>, argc: i32) -> io::Result<i32> {
    if cmd == b"--stock" {
        return Ok(-2);
    }
    let config = directory("RZSH_CONFIG_DIR", "XDG_CONFIG_HOME", ".config");
    let state = directory("RZSH_STATE_DIR", "XDG_STATE_HOME", ".local/state");
    match cmd {
        b"completions" if arg == Some(b"inspect") => return Ok(-3),
        b"completions" => {
            eprintln!("Usage: rzsh completions inspect [--cursor BYTE] [--] LINE");
            return Ok(2);
        }
        b"init" => {
            fs::create_dir_all(&config)?;
            let dest = config.join("config.toml");
            match fs::OpenOptions::new()
                .write(true)
                .create_new(true)
                .mode(0o600)
                .open(&dest)
            {
                Ok(mut file) => {
                    file.write_all(include_bytes!("../examples/config.toml"))?;
                    println!("Created {}", dest.display());
                }
                Err(e) if e.kind() == io::ErrorKind::AlreadyExists => {
                    println!("Existing configuration kept: {}", dest.display())
                }
                Err(e) => return Err(e),
            }
        }
        b"configure" => {
            if argc > 3 || arg.is_some_and(|s| s != b"--print-path") {
                eprintln!("Usage: rzsh configure [--print-path]");
                return Ok(2);
            }
            let page =
                directory("RZSH_CACHE_DIR", "XDG_CACHE_HOME", ".cache").join("configure.html");
            fs::create_dir_all(page.parent().unwrap())?;
            fs::write(&page, include_bytes!("../examples/configure.html"))?;
            if arg.is_some() {
                println!("{}", page.display())
            } else {
                return Ok(Command::new(if cfg!(target_os = "macos") {
                    "open"
                } else {
                    "xdg-open"
                })
                .arg(page)
                .status()?
                .code()
                .unwrap_or(1));
            }
        }
        b"doctor" => return doctor(config, state, arg == Some(b"--json")),
        b"help" | b"--help" => println!(
            "rzsh — Zsh with a Rust editor\nUsage: rzsh [--stock] [Zsh options]\n  doctor [--json]\n  init\n  configure [--print-path]\n  completions inspect [--cursor BYTE] [--] LINE"
        ),
        _ => return Ok(-1),
    }
    Ok(0)
}

fn doctor(config: PathBuf, state: PathBuf, machine: bool) -> io::Result<i32> {
    let version = rzsh_core::protocol::VERSION;
    let build = option_env!("RZSH_BUILD_ID").unwrap_or("unknown");
    let mut checks = vec![];
    let mut ok = true;
    let mut check = |name: &str, command: &mut Command, expected: &str| {
        let (success, detail) = match command.output() {
            Ok(out) => (
                out.status.success(),
                String::from_utf8_lossy(&[out.stdout, out.stderr].concat())
                    .trim()
                    .to_owned(),
            ),
            Err(err) => (false, err.to_string()),
        };
        let passed = success && (expected.is_empty() || detail == expected);
        ok &= passed;
        if !machine {
            println!("{} {name}: {detail}", if passed { "ok" } else { "FAIL" })
        }
        checks.push(json!({"name":name,"passed":passed,"detail":detail}));
    };
    let exe = env::current_exe()?;
    check(
        "Bundled Zsh",
        Command::new(&exe).args(["-dfc", "print $ZSH_VERSION"]),
        "",
    );
    check(
        "Editor ABI and parse-only bridge",
        Command::new(&exe).args(["-dfc", "zmodload rzsh/editor && rzsh-probe 'print ok'"]),
        "complete",
    );
    check(
        "Module protocol",
        Command::new(&exe).args(["-dfc", "zmodload rzsh/editor && rzsh-config protocol"]),
        &version.to_string(),
    );
    check(
        "Worker protocol",
        rzsh_core::worker::worker_command()?.arg("--version"),
        &format!("rzsh-worker 0.1.0 protocol {version}"),
    );
    check(
        "Configuration",
        rzsh_core::worker::worker_command()?.arg("--check-config"),
        "",
    );
    if machine {
        let providers: serde_json::Map<_, _> = ["git", "cargo", "rustup", "brew", "ssh", "docker"]
            .into_iter()
            .map(|name| {
                let path = env::split_paths(&env::var_os("PATH").unwrap_or_default())
                    .map(|p| p.join(name))
                    .find(|p| p.is_file());
                (name.into(), json!(path))
            })
            .collect();
        let report = json!({
            "checks": checks,
            "build": {
                "build_id": build,
                "profile": option_env!("RZSH_BUILD_PROFILE"),
                "worker_protocol": version,
                "zsh_revision": build.split('-').next(),
            },
            "config_dir": config.to_string_lossy(),
            "state_dir": state.to_string_lossy(),
            "platform": env::consts::OS,
            "architecture": env::consts::ARCH,
            "term": env::var("TERM").unwrap_or_default(),
            "tmux": env::var_os("TMUX").is_some(),
            "providers": providers,
        });
        println!("{report}");
    } else {
        println!("Config: {}", config.display())
    }
    Ok(i32::from(!ok))
}
