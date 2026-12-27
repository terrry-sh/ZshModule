//! Lexical argument roles for completion. Never evaluate shell input.
use crate::{
    completion_rules::{CompletionRule, Wrapper},
    protocol::Request,
    syntax,
};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Value {
    File,
    Directory,
    Package,
    Binary,
    Features,
    Ref,
    Host,
    NpmWorkspace,
    CmakeConfig,
    RgType,
    RgColor,
    GoModMode,
    CurlMethod,
    JqIndent,
    KubectlOutput,
    PythonModule,
    PythonWarning,
    RustcEdition,
    RustcCrateType,
    RustcEmit,
    GrepBinaryFiles,
    GrepDirectories,
    PytestImportMode,
    PytestCapture,
    CargoMessageFormat,
    FindType,
    RsyncFileList,
    Opaque,
    Configured,
}

/// One declaration supplies both name candidates and the following value role.
/// Empty scopes mean all subcommands (used for the existing Cargo/SSH subset);
/// a scope of "" means before a subcommand, not an arbitrary Git subcommand.
pub struct OptionSpec {
    pub command: &'static [u8],
    pub scopes: &'static [&'static str],
    pub names: &'static [&'static str],
    pub value: Option<Value>,
    second_value: Option<Value>,
    pub description: &'static str,
}

macro_rules! spec {
    ($command:literal, $scopes:expr, $names:expr, $value:expr, $description:literal) => {
        OptionSpec {
            command: $command,
            scopes: $scopes,
            names: $names,
            value: $value,
            second_value: None,
            description: $description,
        }
    };
}

macro_rules! jq_binding {
    ($name:literal, $value:expr, $description:literal) => {
        OptionSpec {
            second_value: Some($value),
            ..spec!(b"jq", &[], &[$name], Some(Opaque), $description)
        }
    };
}

use Value::*;
const GO_BUILD_COMMANDS: &[&str] = &["build", "install", "list", "run", "test", "vet"];

const OPTIONS: &[OptionSpec] = &[
    spec!(
        b"git",
        &[""],
        &["-C"],
        Some(Directory),
        "Repository directory"
    ),
    spec!(
        b"git",
        &[""],
        &["--git-dir"],
        Some(Directory),
        "Git directory"
    ),
    spec!(
        b"git",
        &[""],
        &["--work-tree"],
        Some(Directory),
        "Working tree"
    ),
    spec!(
        b"git",
        &[""],
        &["-c"],
        Some(Opaque),
        "Configuration override"
    ),
    spec!(b"git", &[""], &["--version"], None, "Version"),
    spec!(b"git", &[""], &["--no-pager"], None, "Disable pager"),
    spec!(
        b"git",
        &[
            "", "restore", "rebase", "branch", "commit", "tag", "switch", "checkout", "merge",
            "log", "diff", "push", "pull", "fetch", "remote", "add", "status"
        ],
        &["--help"],
        None,
        "Command help"
    ),
    spec!(
        b"git",
        &["restore"],
        &["--source", "-s"],
        Some(Ref),
        "Restore source reference"
    ),
    spec!(
        b"git",
        &["restore"],
        &["--staged", "-S"],
        None,
        "Restore index"
    ),
    spec!(
        b"git",
        &["restore"],
        &["--worktree", "-W"],
        None,
        "Restore working tree"
    ),
    spec!(
        b"git",
        &["restore"],
        &["--ours"],
        None,
        "Use our unmerged version"
    ),
    spec!(
        b"git",
        &["restore"],
        &["--theirs"],
        None,
        "Use their unmerged version"
    ),
    spec!(
        b"git",
        &["restore"],
        &["--patch", "-p"],
        None,
        "Select changes interactively"
    ),
    spec!(
        b"git",
        &["restore", "rebase", "branch", "commit"],
        &["--quiet", "-q"],
        None,
        "Quiet output"
    ),
    spec!(
        b"git",
        &["rebase", "branch", "commit"],
        &["--verbose", "-v"],
        None,
        "Verbose output"
    ),
    spec!(
        b"git",
        &["rebase"],
        &["--onto"],
        Some(Ref),
        "New base reference"
    ),
    spec!(
        b"git",
        &["rebase"],
        &["--interactive", "-i"],
        None,
        "Interactive rebase"
    ),
    spec!(
        b"git",
        &["rebase"],
        &["--continue"],
        None,
        "Continue rebase"
    ),
    spec!(b"git", &["rebase"], &["--abort"], None, "Abort rebase"),
    spec!(
        b"git",
        &["rebase"],
        &["--skip"],
        None,
        "Skip current commit"
    ),
    spec!(
        b"git",
        &["rebase"],
        &["--quit"],
        None,
        "Stop without resetting"
    ),
    spec!(
        b"git",
        &["rebase"],
        &["--rebase-merges"],
        None,
        "Recreate merges"
    ),
    spec!(
        b"git",
        &["branch"],
        &["--set-upstream-to", "-u"],
        Some(Ref),
        "Set upstream reference"
    ),
    spec!(
        b"git",
        &["branch"],
        &["--unset-upstream"],
        None,
        "Remove upstream"
    ),
    spec!(
        b"git",
        &["branch"],
        &["--delete", "-d", "-D"],
        None,
        "Delete branch"
    ),
    spec!(
        b"git",
        &["branch"],
        &["--move", "-m", "-M"],
        None,
        "Rename branch"
    ),
    spec!(
        b"git",
        &["branch"],
        &["--copy", "-c", "-C"],
        None,
        "Copy branch"
    ),
    spec!(
        b"git",
        &["branch"],
        &["--list", "-l"],
        None,
        "List branches"
    ),
    spec!(
        b"git",
        &["commit", "tag"],
        &["--message", "-m"],
        Some(Opaque),
        "Commit or tag message"
    ),
    spec!(
        b"git",
        &["commit"],
        &["--author"],
        Some(Opaque),
        "Override author"
    ),
    spec!(b"git", &["commit"], &["--amend"], None, "Amend last commit"),
    spec!(
        b"git",
        &["commit"],
        &["--all"],
        None,
        "Stage modified tracked files"
    ),
    spec!(
        b"git",
        &["log", "branch", "tag"],
        &["--format"],
        Some(Opaque),
        "Output format"
    ),
    spec!(
        b"cargo",
        &[],
        &["--package", "-p"],
        Some(Package),
        "Select package"
    ),
    spec!(
        b"cargo",
        &[],
        &["--exclude"],
        Some(Package),
        "Exclude package"
    ),
    spec!(b"cargo", &[], &["--bin"], Some(Binary), "Select binary"),
    spec!(
        b"cargo",
        &[],
        &["--features", "-F"],
        Some(Features),
        "Enable features"
    ),
    spec!(
        b"cargo",
        &[],
        &["--manifest-path"],
        Some(File),
        "Manifest file"
    ),
    spec!(
        b"cargo",
        &[],
        &["--target-dir"],
        Some(Directory),
        "Build output directory"
    ),
    spec!(
        b"cargo",
        &[],
        &["--target"],
        Some(Opaque),
        "Compilation target"
    ),
    spec!(b"cargo", &[], &["--profile"], Some(Opaque), "Build profile"),
    spec!(
        b"cargo",
        &[],
        &["--jobs", "-j"],
        Some(Opaque),
        "Parallel jobs"
    ),
    spec!(b"cargo", &[], &["--color"], Some(Opaque), "Color mode"),
    spec!(
        b"cargo",
        &[],
        &["--config"],
        Some(Opaque),
        "Configuration override"
    ),
    spec!(b"cargo", &[], &["--release"], None, "Release profile"),
    spec!(
        b"cargo",
        &[],
        &["--workspace"],
        None,
        "All workspace members"
    ),
    spec!(b"cargo", &[], &["--all-features"], None, "All features"),
    spec!(
        b"cargo",
        &[],
        &["--no-default-features"],
        None,
        "Disable default features"
    ),
    spec!(b"cargo", &[], &["--help"], None, "Help"),
    spec!(
        b"cargo",
        &["build", "check", "test", "run", "doc", "clippy"],
        &["--message-format"],
        Some(CargoMessageFormat),
        "Compiler message format"
    ),
    spec!(
        b"cargo",
        &["test"],
        &["--doc"],
        None,
        "Run documentation tests"
    ),
    spec!(
        b"cargo",
        &["test"],
        &["--no-run"],
        None,
        "Build test binaries without running them"
    ),
    spec!(
        b"cargo",
        &["test"],
        &["--no-fail-fast"],
        None,
        "Continue after a test binary fails"
    ),
    spec!(
        b"cargo",
        &["doc"],
        &["--open"],
        None,
        "Open documentation after building it"
    ),
    spec!(
        b"cargo",
        &["doc"],
        &["--document-private-items"],
        None,
        "Include private items in documentation"
    ),
    spec!(
        b"cargo",
        &["doc"],
        &["--no-deps"],
        None,
        "Skip dependency documentation"
    ),
    spec!(b"ssh", &[], &["-i"], Some(File), "Identity file"),
    spec!(b"ssh", &[], &["-F"], Some(File), "Configuration file"),
    spec!(b"ssh", &[], &["-J"], Some(Host), "Jump host"),
    spec!(b"ssh", &[], &["-p"], Some(Opaque), "Port"),
    spec!(b"ssh", &[], &["-l"], Some(Opaque), "Login name"),
    spec!(b"ssh", &[], &["-L"], Some(Opaque), "Local forwarding"),
    spec!(b"ssh", &[], &["-R"], Some(Opaque), "Remote forwarding"),
    spec!(b"ssh", &[], &["-D"], Some(Opaque), "Dynamic forwarding"),
    spec!(b"ssh", &[], &["-o"], Some(Opaque), "SSH option"),
    spec!(b"ssh", &[], &["-v"], None, "Verbose"),
    spec!(
        b"npm",
        &["run", "run-script"],
        &["--workspace", "-w"],
        Some(NpmWorkspace),
        "Select an npm workspace"
    ),
    spec!(b"cmake", &[], &["-S"], Some(Directory), "Source directory"),
    spec!(b"cmake", &[], &["-B"], Some(Directory), "Build directory"),
    spec!(b"cmake", &[], &["-C"], Some(File), "Initial cache script"),
    spec!(b"cmake", &[], &["-P"], Some(File), "Run a CMake script"),
    spec!(
        b"cmake",
        &[],
        &["--build"],
        Some(Directory),
        "Build a generated tree"
    ),
    spec!(
        b"cmake",
        &[],
        &["--install"],
        Some(Directory),
        "Install a generated tree"
    ),
    spec!(
        b"cmake",
        &[],
        &["--open"],
        Some(Directory),
        "Open a generated tree"
    ),
    spec!(
        b"cmake",
        &[],
        &["--prefix", "--install-prefix"],
        Some(Directory),
        "Installation prefix"
    ),
    spec!(
        b"cmake",
        &[],
        &["--toolchain"],
        Some(File),
        "Toolchain file"
    ),
    spec!(
        b"cmake",
        &[],
        &["--config"],
        Some(CmakeConfig),
        "Build configuration"
    ),
    spec!(b"cmake", &[], &["--help"], None, "Command help"),
    spec!(b"cmake", &[], &["--version"], None, "CMake version"),
    spec!(
        b"rg",
        &[],
        &["-t", "--type"],
        Some(RgType),
        "Include a file type"
    ),
    spec!(
        b"rg",
        &[],
        &["-T", "--type-not"],
        Some(RgType),
        "Exclude a file type"
    ),
    spec!(b"rg", &[], &["--color"], Some(RgColor), "Color output mode"),
    spec!(
        b"rg",
        &[],
        &["-f", "--file"],
        Some(File),
        "Read search patterns from a file"
    ),
    spec!(
        b"rg",
        &[],
        &["--ignore-file"],
        Some(File),
        "Additional ignore file"
    ),
    spec!(
        b"rg",
        &[],
        &["-e", "--regexp"],
        Some(Opaque),
        "Search pattern"
    ),
    spec!(
        b"rg",
        &[],
        &["-g", "--glob", "--iglob"],
        Some(Opaque),
        "Path glob"
    ),
    spec!(
        b"rg",
        &[],
        &["-F", "--fixed-strings"],
        None,
        "Literal search patterns"
    ),
    spec!(b"rg", &[], &["-i", "--ignore-case"], None, "Ignore case"),
    spec!(
        b"rg",
        &[],
        &["-n", "--line-number"],
        None,
        "Show line numbers"
    ),
    spec!(b"rg", &[], &["--hidden"], None, "Search hidden paths"),
    spec!(b"rg", &[], &["--files"], None, "List searchable files"),
    spec!(b"rg", &[], &["--json"], None, "JSON Lines output"),
    spec!(b"go", &[""], &["-C"], Some(Directory), "Run in a directory"),
    spec!(
        b"go",
        GO_BUILD_COMMANDS,
        &["-mod"],
        Some(GoModMode),
        "Module download mode"
    ),
    spec!(
        b"go",
        GO_BUILD_COMMANDS,
        &["-modfile"],
        Some(File),
        "Alternate go.mod file"
    ),
    spec!(
        b"go",
        GO_BUILD_COMMANDS,
        &["-overlay"],
        Some(File),
        "Build overlay JSON file"
    ),
    spec!(
        b"go",
        &["build", "test"],
        &["-o"],
        Some(File),
        "Output path"
    ),
    spec!(b"go", &["env"], &["-json"], None, "JSON output"),
    spec!(
        b"go",
        &["env"],
        &["-changed"],
        None,
        "Show changed settings"
    ),
    spec!(
        b"curl",
        &[],
        &["-X", "--request"],
        Some(CurlMethod),
        "HTTP method"
    ),
    spec!(
        b"curl",
        &[],
        &["-o", "--output"],
        Some(File),
        "Save response to a file"
    ),
    spec!(
        b"curl",
        &[],
        &["--output-dir"],
        Some(Directory),
        "Output directory"
    ),
    spec!(
        b"curl",
        &[],
        &["-D", "--dump-header"],
        Some(File),
        "Save response headers to a file"
    ),
    spec!(
        b"curl",
        &[],
        &["-K", "--config"],
        Some(File),
        "Read options from a file"
    ),
    spec!(
        b"curl",
        &[],
        &["-c", "--cookie-jar"],
        Some(File),
        "Save cookies to a file"
    ),
    spec!(
        b"curl",
        &[],
        &["--cacert"],
        Some(File),
        "Certificate authority bundle"
    ),
    spec!(
        b"curl",
        &[],
        &["--capath"],
        Some(Directory),
        "Certificate authority directory"
    ),
    spec!(
        b"curl",
        &[],
        &["-H", "--header"],
        Some(Opaque),
        "Request header"
    ),
    spec!(
        b"curl",
        &[],
        &["-d", "--data", "--data-binary"],
        Some(Opaque),
        "Request data"
    ),
    spec!(
        b"curl",
        &[],
        &["-I", "--head"],
        None,
        "Fetch response headers only"
    ),
    spec!(
        b"curl",
        &[],
        &["-L", "--location"],
        None,
        "Follow redirects"
    ),
    spec!(
        b"curl",
        &[],
        &["-s", "--silent"],
        None,
        "Hide progress and errors"
    ),
    spec!(
        b"curl",
        &[],
        &["-S", "--show-error"],
        None,
        "Show errors in silent mode"
    ),
    spec!(b"curl", &[], &["-f", "--fail"], None, "Fail on HTTP errors"),
    spec!(b"tar", &[], &["-c", "--create"], None, "Create an archive"),
    spec!(
        b"tar",
        &[],
        &["-x", "--extract"],
        None,
        "Extract an archive"
    ),
    spec!(
        b"tar",
        &[],
        &["-t", "--list"],
        None,
        "List archive contents"
    ),
    spec!(b"tar", &[], &["-v", "--verbose"], None, "Verbose output"),
    spec!(b"tar", &[], &["-z", "--gzip"], None, "Gzip compression"),
    spec!(b"tar", &[], &["-j", "--bzip2"], None, "Bzip2 compression"),
    spec!(b"tar", &[], &["-J", "--xz"], None, "XZ compression"),
    spec!(b"tar", &[], &["-f", "--file"], Some(File), "Archive file"),
    spec!(
        b"tar",
        &[],
        &["-C", "--directory"],
        Some(Directory),
        "Change working directory"
    ),
    spec!(
        b"tar",
        &[],
        &["-T", "--files-from"],
        Some(File),
        "Read archive member names from a file"
    ),
    spec!(
        b"tar",
        &[],
        &["-X", "--exclude-from"],
        Some(File),
        "Read exclusions from a file"
    ),
    spec!(
        b"tar",
        &[],
        &["--exclude"],
        Some(Opaque),
        "Exclude matching archive members"
    ),
    spec!(
        b"jq",
        &[],
        &["-f", "--from-file"],
        Some(File),
        "Read the filter from a file"
    ),
    spec!(
        b"jq",
        &[],
        &["-L"],
        Some(Directory),
        "Module search directory"
    ),
    spec!(
        b"jq",
        &[],
        &["--indent"],
        Some(JqIndent),
        "Indentation width"
    ),
    jq_binding!("--arg", Opaque, "Bind a string to a variable"),
    jq_binding!("--argjson", Opaque, "Bind JSON to a variable"),
    jq_binding!("--rawfile", File, "Bind file contents to a variable"),
    jq_binding!(
        "--slurpfile",
        File,
        "Bind a file's JSON values to a variable"
    ),
    spec!(
        b"jq",
        &[],
        &["-r", "--raw-output"],
        None,
        "Output strings without JSON quotes"
    ),
    spec!(
        b"jq",
        &[],
        &["-c", "--compact-output"],
        None,
        "Compact JSON output"
    ),
    spec!(
        b"jq",
        &[],
        &["-n", "--null-input"],
        None,
        "Use null instead of reading input"
    ),
    spec!(
        b"jq",
        &[],
        &["-s", "--slurp"],
        None,
        "Read all inputs into an array"
    ),
    spec!(
        b"jq",
        &[],
        &["-e", "--exit-status"],
        None,
        "Set exit status from the result"
    ),
    spec!(
        b"kubectl",
        &[],
        &["--kubeconfig"],
        Some(File),
        "Kubeconfig file"
    ),
    spec!(
        b"kubectl",
        &[],
        &["-n", "--namespace"],
        Some(Opaque),
        "Kubernetes namespace"
    ),
    spec!(
        b"kubectl",
        &[],
        &["--context"],
        Some(Opaque),
        "Kubeconfig context"
    ),
    spec!(
        b"kubectl",
        &["get"],
        &["-o", "--output"],
        Some(KubectlOutput),
        "Output format"
    ),
    spec!(
        b"kubectl",
        &["get", "describe"],
        &["-f", "--filename"],
        Some(File),
        "Read a resource manifest"
    ),
    spec!(
        b"kubectl",
        &["get", "describe"],
        &["-l", "--selector"],
        Some(Opaque),
        "Label selector"
    ),
    spec!(
        b"kubectl",
        &["get", "describe"],
        &["-A", "--all-namespaces"],
        None,
        "Include all namespaces"
    ),
    spec!(
        b"kubectl",
        &["get"],
        &["--raw"],
        Some(Opaque),
        "Raw API path"
    ),
    spec!(
        b"kubectl",
        &["get"],
        &["-w", "--watch"],
        None,
        "Watch for changes"
    ),
    spec!(b"python", &[], &["-m"], Some(PythonModule), "Run a module"),
    spec!(b"python", &[], &["-c"], Some(Opaque), "Run Python code"),
    spec!(
        b"python",
        &[],
        &["-W"],
        Some(PythonWarning),
        "Warning action"
    ),
    spec!(
        b"python",
        &[],
        &["-X"],
        Some(Opaque),
        "Implementation-specific option"
    ),
    spec!(
        b"python",
        &[],
        &["-B"],
        None,
        "Skip writing bytecode caches"
    ),
    spec!(
        b"python",
        &[],
        &["-E"],
        None,
        "Ignore Python environment variables"
    ),
    spec!(b"python", &[], &["-I"], None, "Isolated mode"),
    spec!(
        b"python",
        &[],
        &["-i"],
        None,
        "Enter interactive mode after execution"
    ),
    spec!(b"python", &[], &["-O"], None, "Optimize bytecode"),
    spec!(b"python", &[], &["-u"], None, "Unbuffered output"),
    spec!(b"python", &[], &["-h", "--help"], None, "Interpreter help"),
    spec!(
        b"python",
        &[],
        &["-V", "--version"],
        None,
        "Show Python version"
    ),
    spec!(
        b"rustc",
        &[],
        &["--edition"],
        Some(RustcEdition),
        "Language edition"
    ),
    spec!(
        b"rustc",
        &[],
        &["--crate-type"],
        Some(RustcCrateType),
        "Crate output type"
    ),
    spec!(
        b"rustc",
        &[],
        &["--emit"],
        Some(RustcEmit),
        "Compiler output kind"
    ),
    spec!(b"rustc", &[], &["-o"], Some(File), "Output file"),
    spec!(
        b"rustc",
        &[],
        &["--out-dir"],
        Some(Directory),
        "Output directory"
    ),
    spec!(
        b"rustc",
        &[],
        &["--sysroot"],
        Some(Directory),
        "Toolchain sysroot"
    ),
    spec!(
        b"rustc",
        &[],
        &["--target", "--crate-name", "--extern"],
        Some(Opaque),
        "Compiler argument"
    ),
    spec!(
        b"rustc",
        &[],
        &["-C", "--codegen"],
        Some(Opaque),
        "Code generation option"
    ),
    spec!(b"rustc", &[], &["--test"], None, "Build a test harness"),
    spec!(
        b"rustc",
        &[],
        &["-V", "--version"],
        None,
        "Show compiler version"
    ),
    spec!(
        b"grep",
        &[],
        &["--binary-files"],
        Some(GrepBinaryFiles),
        "Binary file handling"
    ),
    spec!(
        b"grep",
        &[],
        &["-d", "--directories"],
        Some(GrepDirectories),
        "Directory handling"
    ),
    spec!(
        b"grep",
        &[],
        &["-f", "--file"],
        Some(File),
        "Read patterns from a file"
    ),
    spec!(
        b"grep",
        &[],
        &["--exclude-from"],
        Some(File),
        "Read exclusions from a file"
    ),
    spec!(
        b"grep",
        &[],
        &["-e", "--regexp"],
        Some(Opaque),
        "Search pattern"
    ),
    spec!(
        b"grep",
        &[],
        &["-E", "--extended-regexp"],
        None,
        "Use extended regular expressions"
    ),
    spec!(
        b"grep",
        &[],
        &["-F", "--fixed-strings"],
        None,
        "Match fixed strings"
    ),
    spec!(b"grep", &[], &["-i", "--ignore-case"], None, "Ignore case"),
    spec!(
        b"grep",
        &[],
        &["-n", "--line-number"],
        None,
        "Show line numbers"
    ),
    spec!(
        b"grep",
        &[],
        &["-v", "--invert-match"],
        None,
        "Show nonmatching lines"
    ),
    spec!(
        b"uv",
        &[],
        &["--directory", "--project"],
        Some(Directory),
        "Working or project directory"
    ),
    spec!(
        b"uv",
        &["add"],
        &["-r", "--requirements"],
        Some(File),
        "Read dependencies from a requirements file"
    ),
    spec!(
        b"uv",
        &["run"],
        &["--with-requirements"],
        Some(File),
        "Read extra dependencies from a requirements file"
    ),
    spec!(
        b"uv",
        &["run", "sync", "venv"],
        &["-p", "--python"],
        Some(Opaque),
        "Select a Python interpreter"
    ),
    spec!(
        b"uv",
        &["venv"],
        &["--seed"],
        None,
        "Install seed packages into the environment"
    ),
    spec!(
        b"pytest",
        &[],
        &["--import-mode"],
        Some(PytestImportMode),
        "Test module import strategy"
    ),
    spec!(
        b"pytest",
        &[],
        &["--capture"],
        Some(PytestCapture),
        "Output capture mode"
    ),
    spec!(b"pytest", &[], &["-c"], Some(File), "Configuration file"),
    spec!(
        b"pytest",
        &[],
        &["--junitxml", "--junit-xml"],
        Some(File),
        "JUnit XML report path"
    ),
    spec!(
        b"pytest",
        &[],
        &["--rootdir", "--basetemp"],
        Some(Directory),
        "Test root or temporary directory"
    ),
    spec!(
        b"pytest",
        &[],
        &["-k", "-m"],
        Some(Opaque),
        "Test selection expression"
    ),
    spec!(
        b"pytest",
        &[],
        &["-q", "--quiet"],
        None,
        "Reduce test output"
    ),
    spec!(
        b"find",
        &[],
        &["-type"],
        Some(FindType),
        "Match a file type"
    ),
    spec!(
        b"find",
        &[],
        &["-newer"],
        Some(File),
        "Compare modification time with a file"
    ),
    spec!(
        b"find",
        &[],
        &["-name", "-iname", "-path", "-ipath"],
        Some(Opaque),
        "Match a name or path pattern"
    ),
    spec!(b"find", &[], &["-print"], None, "Print matched paths"),
    spec!(
        b"find",
        &[],
        &["-print0"],
        None,
        "Print NUL-terminated paths"
    ),
    spec!(
        b"find",
        &[],
        &["-exec", "-execdir", "-ok", "-okdir"],
        None,
        "Run a command for each match"
    ),
    spec!(
        b"find",
        &[],
        &["-H", "-L", "-P"],
        None,
        "Control symbolic link traversal"
    ),
    spec!(
        b"rsync",
        &[],
        &["--files-from"],
        Some(RsyncFileList),
        "Read the source file list"
    ),
    spec!(
        b"rsync",
        &[],
        &["--include-from", "--exclude-from"],
        Some(File),
        "Read transfer patterns from a file"
    ),
    spec!(
        b"rsync",
        &[],
        &["--backup-dir", "--partial-dir", "-T", "--temp-dir"],
        Some(Directory),
        "Transfer directory"
    ),
    spec!(
        b"rsync",
        &[],
        &["-f", "--filter", "--include", "--exclude"],
        Some(Opaque),
        "Transfer filter"
    ),
    spec!(
        b"rsync",
        &[],
        &["-e", "--rsh"],
        Some(Opaque),
        "Remote shell command"
    ),
    spec!(
        b"rsync",
        &[],
        &["-a", "--archive"],
        None,
        "Preserve common file attributes"
    ),
    spec!(
        b"rsync",
        &[],
        &["-n", "--dry-run"],
        None,
        "Preview changes without transferring"
    ),
    spec!(
        b"rsync",
        &[],
        &["-r", "--recursive"],
        None,
        "Recurse into directories"
    ),
];

fn is_python(command: &[u8]) -> bool {
    matches!(command, b"python" | b"python3")
}

pub fn options(command: &[u8], subcommand: &[u8]) -> impl Iterator<Item = &'static OptionSpec> {
    let command = if is_python(command) {
        b"python"
    } else {
        command
    };
    OPTIONS.iter().filter(move |spec| {
        spec.command == command
            && (spec.scopes.is_empty()
                || spec
                    .scopes
                    .iter()
                    .any(|scope| scope.as_bytes() == subcommand))
    })
}

fn option_spec(command: &[u8], subcommand: &[u8], name: &[u8]) -> Option<&'static OptionSpec> {
    options(command, subcommand)
        .find(|spec| spec.names.iter().any(|alias| alias.as_bytes() == name))
}

fn second_option_value(command: &[u8], subcommand: &[u8], name: &[u8]) -> Option<Value> {
    option_spec(command, subcommand, name)?.second_value
}

pub fn option(command: &[u8], subcommand: &[u8], name: &[u8]) -> Option<Value> {
    option_spec(command, subcommand, name).and_then(|spec| spec.value)
}

pub(crate) fn configured_options<'a>(
    r: &'a Request,
    context: &'a Context,
) -> impl Iterator<Item = (&'a CompletionRule, &'a [u8])> {
    let command = context.words.first().map(Vec::as_slice).unwrap_or_default();
    let positionals = &context.positionals;
    let subcommand = positionals.first().map(Vec::as_slice).unwrap_or_default();
    r.completion_rules.iter().filter_map(move |rule| {
        let name = rule.option.as_deref()?.as_bytes();
        (rule.matches(command, positionals, positionals, &context.wrappers)
            && option_spec(command, subcommand, name).is_none())
        .then_some((rule, name))
    })
}

fn option_role(r: &Request, context: &Context, name: &[u8], attached: bool) -> Option<Value> {
    let command = context.words.first().map(Vec::as_slice).unwrap_or_default();
    let subcommand = context
        .positionals
        .first()
        .map(Vec::as_slice)
        .unwrap_or_default();
    option(command, subcommand, name).or_else(|| {
        configured_options(r, context)
            .any(|(rule, spelling)| {
                spelling == name && rule.takes_value() && (attached || !rule.optional_value)
            })
            .then_some(Value::Configured)
    })
}

enum ShortGroup {
    Flags,
    Value { option: [u8; 2], head_len: usize },
}

fn configured_short_group(r: &Request, context: &Context, word: &[u8]) -> Option<ShortGroup> {
    if word.len() <= 2 || !word.starts_with(b"-") || word.starts_with(b"--") {
        return None;
    }
    for (offset, &letter) in word[1..].iter().enumerate() {
        let option = [b'-', letter];
        let (rule, _) = configured_options(r, context).find(|(_, name)| *name == option)?;
        if rule.takes_value() {
            return Some(ShortGroup::Value {
                option,
                head_len: offset + 2,
            });
        }
    }
    Some(ShortGroup::Flags)
}

fn short_builtin_value(
    command: &[u8],
    subcommand: &[u8],
    word: &[u8],
) -> Option<([u8; 2], usize, Value)> {
    if word.len() <= 2 || !word.starts_with(b"-") || word.starts_with(b"--") {
        return None;
    }
    if command == b"tar" || is_python(command) {
        for (offset, &letter) in word[1..].iter().enumerate() {
            let name = [b'-', letter];
            if let Some(role) = option_spec(command, b"", &name)?.value {
                return Some((name, offset + 2, role));
            }
        }
        return None;
    }
    let name = &word[..2];
    let role = match (command, name) {
        (b"cmake", b"-S" | b"-B") => Value::Directory,
        (b"rg", b"-t" | b"-T") => Value::RgType,
        (b"curl", b"-X") => Value::CurlMethod,
        (b"curl", b"-o" | b"-D" | b"-K" | b"-c") => Value::File,
        (b"kubectl", b"-o") => option(command, subcommand, name)?,
        _ => return None,
    };
    Some(([name[0], name[1]], 2, role))
}

fn option_in_word<'a>(
    r: &Request,
    context: &Context,
    word: &'a [u8],
) -> Option<(Vec<u8>, Option<&'a [u8]>)> {
    let command = context.words.first().map(Vec::as_slice).unwrap_or_default();
    let subcommand = context
        .positionals
        .first()
        .map(Vec::as_slice)
        .unwrap_or_default();
    if let Some((name, head_len, _)) = short_builtin_value(command, subcommand, word) {
        let value = &word[head_len..];
        return Some((name.to_vec(), (!value.is_empty()).then_some(value)));
    }
    if let Some(ShortGroup::Value { option, head_len }) = configured_short_group(r, context, word) {
        let value = &word[head_len..];
        return Some((option.to_vec(), (!value.is_empty()).then_some(value)));
    }
    let (name, inline) = word.split_once_byte(b'=');
    option_role(r, context, name, inline.is_some()).map(|_| (name.to_vec(), inline))
}

pub struct Context {
    pub start: usize,
    pub end: usize,
    pub prefix: Vec<u8>,
    pub head: Vec<u8>,
    pub tail: Vec<u8>,
    pub command: bool,
    pub words: Vec<Vec<u8>>,
    pub wrappers: Vec<Wrapper>,
    pub positionals: Vec<Vec<u8>>,
    pub values: Vec<(Vec<u8>, Vec<u8>)>,
    pub value: Option<Value>,
    pub configured_option: Option<Vec<u8>>,
    pub short_group: bool,
    pub options_ended: bool,
    pub unsafe_context: bool,
    pub used_features: Vec<Vec<u8>>,
    pub ssh_config: crate::ssh_config::ConfigFile,
}

fn assignment(word: &[u8]) -> bool {
    let Some(at) = word.iter().position(|&b| b == b'=') else {
        return false;
    };
    at > 0
        && (word[0].is_ascii_alphabetic() || word[0] == b'_')
        && word[..at]
            .iter()
            .all(|b| b.is_ascii_alphanumeric() || *b == b'_')
}

/// Return the effective command and its outer-to-inner wrapper chain.
fn unwrap(words: &[Vec<u8>]) -> Option<(usize, Vec<Wrapper>)> {
    let mut i = 0;
    let mut wrappers = Vec::new();
    while i < words.len() {
        if assignment(&words[i]) {
            i += 1;
            continue;
        }
        let wrapper = match words[i].as_slice() {
            b"env" => Wrapper::Env,
            b"sudo" => Wrapper::Sudo,
            _ => break,
        };
        wrappers.push(wrapper);
        i += 1;
        while i < words.len() {
            let word = words[i].as_slice();
            if word == b"--" {
                i += 1;
                break;
            }
            if wrapper == Wrapper::Env && assignment(word) {
                i += 1;
                continue;
            }
            if !word.starts_with(b"-") {
                break;
            }
            let (name, inline) = word.split_once_byte(b'=');
            let takes_value = match wrapper {
                Wrapper::Env => matches!(name, b"-u" | b"--unset"),
                Wrapper::Sudo => matches!(name, b"-u" | b"--user" | b"-g" | b"--group"),
            };
            if takes_value {
                i += if inline.is_some() { 1 } else { 2 };
                if i > words.len() {
                    return None;
                }
            } else if inline.is_none()
                && match wrapper {
                    Wrapper::Env => matches!(name, b"-i" | b"--ignore-environment"),
                    Wrapper::Sudo => matches!(
                        name,
                        b"-n" | b"--non-interactive" | b"-E" | b"-H" | b"--set-home"
                    ),
                }
            {
                i += 1;
            } else {
                return None;
            }
        }
    }
    Some((i, wrappers))
}

trait SplitByte {
    fn split_once_byte(&self, needle: u8) -> (&[u8], Option<&[u8]>);
}
impl SplitByte for [u8] {
    fn split_once_byte(&self, needle: u8) -> (&[u8], Option<&[u8]>) {
        self.iter()
            .position(|&b| b == needle)
            .map_or((self, None), |i| (&self[..i], Some(&self[i + 1..])))
    }
}

fn ssh_file(
    r: &Request,
    token: &syntax::Token,
    value: &[u8],
    attached: bool,
) -> crate::ssh_config::ConfigFile {
    use crate::ssh_config::ConfigFile;
    if token.dynamic || value.is_empty() {
        return ConfigFile::Unsupported;
    }
    if value == b"none" {
        return ConfigFile::Disabled;
    }
    let raw = &r.line[token.start..token.end];
    if !attached && raw.starts_with(b"~/") {
        return ConfigFile::File([&r.home[..], &value[1..]].concat());
    }
    if !attached && raw.starts_with(b"~") {
        // Do not consult account databases to guess ~other-user expansion.
        return ConfigFile::Unsupported;
    }
    ConfigFile::File(value.to_vec())
}

/// Parse literal -F choices in source order, including options immediately after
/// the destination, but never options belonging to the remote command.
fn ssh_config(
    r: &Request,
    command: &syntax::Token,
    tokens: &[syntax::Token],
) -> crate::ssh_config::ConfigFile {
    use crate::ssh_config::ConfigFile;
    let mut config = ConfigFile::Default;
    let mut pending: Option<Vec<u8>> = None;
    let mut destination = false;
    let mut ended = false;
    let mut redirect = false;
    for token in tokens.iter().filter(|token| token.start > command.start) {
        if token.command || token.kind >= 4 {
            break;
        }
        if token.kind == 3 {
            if token.value.first().is_some_and(|byte| b"<>".contains(byte)) {
                redirect = true;
                continue;
            }
            break;
        }
        if redirect {
            redirect = false;
            continue;
        }
        if let Some(name) = pending.take() {
            if name == b"-F" {
                config = ssh_file(r, token, &token.value, false);
            }
        } else if !ended && token.value == b"--" {
            ended = true;
        } else if !ended && token.value.starts_with(b"-") && token.value.len() > 1 {
            if let Some(file) = token
                .value
                .strip_prefix(b"-F")
                .filter(|file| !file.is_empty())
            {
                config = ssh_file(r, token, file, true);
            } else {
                let (name, inline) = token.value.split_once_byte(b'=');
                if option(b"ssh", b"", name).is_some() && inline.is_none() {
                    pending = Some(name.to_vec());
                }
            }
        } else if destination {
            break;
        } else {
            destination = true;
        }
    }
    if pending.as_deref() == Some(b"-F") {
        ConfigFile::Unsupported
    } else {
        config
    }
}

pub fn context(r: &Request) -> Context {
    let cursor = r.cursor.min(r.line.len());
    let ts = syntax::tokens(&r.line[..cursor]);
    let active = ts.last().filter(|t| t.end == cursor && t.kind < 3);
    let start = active.map_or(cursor, |t| t.start);
    let prefix = active.map_or(vec![], |t| t.value.clone());
    let all = syntax::tokens(&r.line);
    let full = all.iter().find(|t| t.start == start && t.kind < 3);
    let end = full.as_ref().map_or(cursor, |t| t.end);
    let mut first = ts.iter().rposition(|t| t.command).unwrap_or(0);
    if let Some(separator) = ts
        .iter()
        .rposition(|t| t.kind == 3 && t.value.first().is_some_and(|b| b";|&".contains(b)))
    {
        first = first.max(separator + 1);
    }
    if ts
        .last()
        .is_some_and(|t| r.line[t.end..cursor].contains(&b'\n'))
    {
        first = ts.len();
    }
    let prior: Vec<_> = ts[first..]
        .iter()
        .enumerate()
        .filter(|(i, t)| {
            t.kind < 3
                && t.start < start
                && !ts.get(first + i.saturating_sub(1)).is_some_and(|previous| {
                    *i > 0
                        && previous.kind == 3
                        && previous.value.first().is_some_and(|b| b"<>".contains(b))
                })
        })
        .map(|(_, t)| t)
        .collect();
    let mut unsafe_context = ts
        .iter()
        .any(|t| t.kind >= 4 && t.start <= cursor && cursor <= t.end)
        || active.is_some_and(|t| {
            t.dynamic
                && !(t.value.starts_with(b"$")
                    && t.value[1..]
                        .iter()
                        .all(|b| b.is_ascii_alphanumeric() || *b == b'_'))
        })
        || full.is_some_and(|t| t.dynamic && t.end > cursor);
    let mut words: Vec<_> = prior.iter().map(|t| t.value.clone()).collect();
    let (offset, wrappers) = unwrap(&words).unwrap_or_else(|| {
        unsafe_context = true;
        (0, vec![])
    });
    words.drain(..offset);
    let find = words.first().is_some_and(|word| word == b"find");
    unsafe_context |= prior.iter().any(|token| {
        // find's bare {} argument is a literal placeholder in Zsh.
        token.dynamic && !(find && &r.line[token.start..token.end] == b"{}")
    });
    let redirection = ts
        .last()
        .is_some_and(|t| t.kind == 3 && t.value.first().is_some_and(|b| b"<>".contains(b)))
        || ts.iter().rev().nth(1).is_some_and(|t| {
            active.is_some()
                && t.kind == 3
                && (t.value.starts_with(b"<") || t.value.starts_with(b">"))
        });
    let command = words.is_empty() && !redirection;
    if command && assignment(&prefix) {
        unsafe_context = true;
    }
    let mut c = Context {
        start,
        end,
        prefix,
        head: vec![],
        tail: vec![],
        command,
        words,
        wrappers,
        positionals: vec![],
        values: vec![],
        value: None,
        configured_option: None,
        short_group: false,
        options_ended: false,
        unsafe_context,
        used_features: vec![],
        ssh_config: crate::ssh_config::ConfigFile::Default,
    };
    let cmd = c.words.first().map(Vec::as_slice).unwrap_or(b"");
    let python = is_python(cmd);
    let mut pending: Option<(Vec<u8>, Option<Value>)> = None;
    let mut find_exec_arg: Option<&[u8]> = None;
    for word in c.words.iter().skip(1) {
        if let Some(previous) = find_exec_arg {
            find_exec_arg = if word == b";" || (word == b"+" && previous == b"{}") {
                None
            } else {
                Some(word)
            };
        } else if let Some((name, role)) = pending.take() {
            let sub = c.positionals.first().map(Vec::as_slice).unwrap_or(b"");
            if role.is_none()
                && let Some(second) = second_option_value(cmd, sub, &name)
            {
                pending = Some((name.clone(), Some(second)));
            }
            c.options_ended |= python && matches!(name.as_slice(), b"-c" | b"-m");
            c.values.push((name, word.clone()));
        } else if !c.options_ended && (word == b"--" || (python && word == b"-")) {
            c.options_ended = true;
        } else if !c.options_ended && word.starts_with(b"-") {
            if find && matches!(word.as_slice(), b"-exec" | b"-execdir" | b"-ok" | b"-okdir") {
                find_exec_arg = Some(b"");
                continue;
            }
            if let Some((name, inline)) = option_in_word(r, &c, word) {
                if let Some(value) = inline {
                    c.options_ended |= python && matches!(name.as_slice(), b"-c" | b"-m");
                    c.values.push((name, value.to_vec()));
                } else {
                    pending = Some((name, None));
                }
            }
        } else {
            c.positionals.push(word.clone());
            c.options_ended |= python;
            if cmd == b"uv" {
                c.options_ended |= match c.positionals.as_slice() {
                    [command, _, ..] if command == b"run" => true,
                    [group, command, _, ..] => group == b"tool" && command == b"run",
                    _ => false,
                };
            }
        }
    }
    c.options_ended |= find_exec_arg.is_some();
    let sub = c.positionals.first().map(Vec::as_slice).unwrap_or(b"");
    if let Some((name, role)) = pending {
        c.value = role.or_else(|| option_role(r, &c, &name, false));
        if c.value == Some(Value::Configured) {
            c.configured_option = Some(name);
        }
    }
    if cmd == b"ssh"
        && c.value.is_none()
        && !c.options_ended
        && c.prefix.starts_with(b"-F")
        && c.prefix.len() > 2
    {
        // SSH short-option arguments are attached verbatim: -F=file selects
        // "=file", not "file". File completion must use that same prefix.
        c.value = Some(Value::File);
        c.head = b"-F".to_vec();
        c.prefix.drain(..2);
    }
    // Later options constrain candidates too, without changing the active role.
    // Stop at shell operators; neither another command nor a redirect is an
    // argument to this command. Dynamic values are never passed to providers.
    let mut later_pending: Option<(Vec<u8>, bool)> = None;
    let mut ended = c.options_ended;
    for token in all.iter().filter(|t| t.start >= end && t.start > start) {
        if token.kind >= 3 || token.command {
            break;
        }
        if let Some((name, second)) = later_pending.take() {
            if second {
                later_pending = Some((name.clone(), false));
            }
            if !token.dynamic {
                c.values.push((name, token.value.clone()));
            }
        } else if token.value == b"--" {
            ended = true;
        } else if !ended
            && !token.dynamic
            && let Some((name, inline)) = option_in_word(r, &c, &token.value)
        {
            if let Some(value) = inline {
                c.values.push((name, value.to_vec()));
            } else {
                let has_second = second_option_value(cmd, sub, &name).is_some();
                later_pending = Some((name, has_second));
            }
        }
    }
    if c.value.is_none() && !c.options_ended && !redirection {
        let (name, inline) = c.prefix.split_once_byte(b'=');
        if let Some((_, head_len, role)) = short_builtin_value(cmd, sub, &c.prefix)
            && head_len < c.prefix.len()
        {
            c.value = Some(role);
            c.head = c.prefix.drain(..head_len).collect();
        } else if let Some(value) = inline
            && let Some(kind) = option_role(r, &c, name, true)
            && (kind != Value::Configured || name.starts_with(b"--"))
        {
            c.value = Some(kind);
            if kind == Value::Configured {
                c.configured_option = Some(name.to_vec());
            }
            c.head = [name, b"="].concat();
            c.prefix = value.to_vec();
        } else {
            match configured_short_group(r, &c, &c.prefix) {
                Some(ShortGroup::Value { option, head_len }) => {
                    // Keep all earlier flags; the remainder is the option's literal value.
                    c.value = Some(Value::Configured);
                    c.head = c.prefix.drain(..head_len).collect();
                    c.configured_option = Some(option.to_vec());
                }
                Some(ShortGroup::Flags) if end == cursor => c.short_group = true,
                _ => {}
            }
        }
    }
    if redirection {
        c.value = Some(Value::File);
    }
    if c.value.is_none()
        && !c.options_ended
        && c.prefix.starts_with(b"-")
        && let Some(token) = full
        && let Some(at) = token.value.iter().position(|&b| b == b'=')
        && at >= c.prefix.len()
    {
        // Editing an option name before an existing =value replaces the name,
        // not the literal value. Quotes are reconstructed for the whole token.
        c.tail = token.value[at..].to_vec();
    }
    if c.value == Some(Value::Features) {
        for (name, value) in &c.values {
            if option(cmd, sub, name) == Some(Value::Features) {
                c.used_features.extend(
                    value
                        .split(|&byte| byte == b',')
                        .filter(|part| !part.is_empty())
                        .map(Vec::from),
                );
            }
        }
        let split = c
            .prefix
            .iter()
            .rposition(|&b| b == b',')
            .map_or(0, |i| i + 1);
        c.used_features.extend(
            c.prefix[..split]
                .split(|&byte| byte == b',')
                .filter(|part| !part.is_empty())
                .map(Vec::from),
        );
        c.head.extend_from_slice(&c.prefix[..split]);
        c.prefix.drain(..split);
        if let Some(t) = full {
            let consumed = c.head.len() + c.prefix.len();
            if let Some(at) = t
                .value
                .get(consumed..)
                .and_then(|s| s.iter().position(|&b| b == b','))
            {
                c.tail = t.value[consumed + at..].to_vec();
                c.used_features.extend(
                    c.tail
                        .split(|&byte| byte == b',')
                        .filter(|part| !part.is_empty())
                        .map(Vec::from),
                );
            }
        }
    }
    if cmd == b"ssh"
        && let Some(command) = prior.get(offset)
    {
        c.ssh_config = ssh_config(r, command, &all);
    }
    c
}

/// A deliberately narrow subset of completion ranges for whole-argument edits.
/// Unlike ordinary completion, do not attempt recovery inside dynamic input,
/// shell grammar, redirects, comments, or unfinished quoting.
pub fn literal_argument_range(r: &Request) -> Option<std::ops::Range<usize>> {
    if r.cursor > r.line.len() || r.line.contains(&0) {
        return None;
    }
    let tokens = syntax::tokens(&r.line);
    if tokens.iter().any(|token| token.kind >= 3 || token.dynamic) {
        return None;
    }
    let mut quote = 0;
    let mut escaped = false;
    for &byte in &r.line {
        if escaped {
            if byte == b'\n' || byte == b'\r' {
                return None;
            }
            escaped = false;
        } else if byte == b'\\' && quote != b'\'' {
            escaped = true;
        } else if quote == b'\'' {
            if byte == b'\'' {
                quote = 0;
            }
        } else if byte == b'"' {
            quote = if quote == b'"' { 0 } else { b'"' };
        } else if quote == 0 && byte == b'\'' {
            quote = b'\'';
        } else if byte == 0 || byte == b'!' || (quote == 0 && b"\n\r~^#".contains(&byte)) {
            return None;
        }
    }
    if quote != 0 || escaped || tokens.iter().any(|token| r.line[token.start] == b'=') {
        return None;
    }
    let c = context(r);
    let command = c.words.first()?.as_slice();
    // These are shell grammar/command modifiers, not an ordinary executable
    // followed by literal arguments. Recognized env/sudo wrappers are already
    // unwrapped by context(); their executable/value slots are not arguments.
    if c.command
        || c.unsafe_context
        || matches!(
            command,
            b"if"
                | b"then"
                | b"else"
                | b"elif"
                | b"fi"
                | b"for"
                | b"foreach"
                | b"while"
                | b"until"
                | b"repeat"
                | b"do"
                | b"done"
                | b"end"
                | b"case"
                | b"esac"
                | b"select"
                | b"function"
                | b"time"
                | b"coproc"
                | b"noglob"
                | b"nocorrect"
                | b"exec"
                | b"command"
                | b"builtin"
        )
    {
        return None;
    }
    Some(c.start..c.end)
}

#[cfg(test)]
mod schema_tests {
    use super::*;

    fn marked_request(source: &str) -> Request {
        Request {
            version: crate::protocol::VERSION,
            id: 1,
            kind: "complete".into(),
            cwd: b"/work".to_vec(),
            home: b"/home".to_vec(),
            cursor: source.find("<CURSOR>").unwrap(),
            line: source.replace("<CURSOR>", "").into_bytes(),
            commands: vec![],
            variables: vec![],
            path: vec![],
            disabled_completion_providers: vec![],
            completion_rules: vec![],
        }
    }

    #[test]
    fn literal_argument_ranges_share_completion_whole_token_boundaries() {
        for (source, token) in [
            ("save before OL<CURSOR>D tail", "OLD"),
            ("save before \"OL<CURSOR>D space\" tail", "\"OLD space\""),
            ("save before 'OL<CURSOR>D' tail", "'OLD'"),
            (
                "save before mixed'OL<CURSOR>D'token tail",
                "mixed'OLD'token",
            ),
            ("save before old\\ s<CURSOR>pace tail", "old\\ space"),
            ("save before <CURSOR> tail", ""),
            ("save <CURSOR>OLD tail", "OLD"),
            ("save OLD<CURSOR> tail", "OLD"),
            ("save <CURSOR>", ""),
            ("MODE=ok env -i sudo -n save OL<CURSOR>D tail", "OLD"),
            ("save --target=OL<CURSOR>D tail", "--target=OLD"),
            ("save 界 'lité<CURSOR>ral' tail", "'litéral'"),
        ] {
            let r = marked_request(source);
            let start = if token.is_empty() {
                r.cursor
            } else {
                r.line
                    .windows(token.len())
                    .position(|part| part == token.as_bytes())
                    .unwrap()
            };
            let range = literal_argument_range(&r).unwrap_or_else(|| panic!("{source}"));
            assert_eq!(range, start..start + token.len(), "{source}");
            let c = context(&r);
            assert_eq!(range, c.start..c.end, "{source}");
        }
    }

    #[test]
    fn literal_argument_rejects_dynamic_grammar_and_incomplete_drafts() {
        for source in [
            "<CURSOR>",
            "sa<CURSOR>ve tail",
            "MODE=va<CURSOR>l save tail",
            "save $HO<CURSOR>ME tail",
            "save OL<CURSOR>D $HOME",
            "save OL<CURSOR>D $(touch NEVER)",
            "save $(touch NEVER) OL<CURSOR>D",
            "save *.r<CURSOR>s tail",
            "save {a,b}<CURSOR> tail",
            "save ~/OL<CURSOR>D tail",
            "save =ls OL<CURSOR>D",
            "save ^OL<CURSOR>D tail",
            "save OL<CURSOR>D# tail",
            "save !OLD<CURSOR> tail",
            "save \"!OLD<CURSOR>\" tail",
            "save 'OL<CURSOR>D tail",
            "save \"OL<CURSOR>D tail",
            "save OL<CURSOR>D tail\\",
            "save OL<CURSOR>D \\\n tail",
            "save OL<CURSOR>D\nsave next",
            "save OL<CURSOR>D # comment",
            "save > OL<CURSOR>D",
            "save OL<CURSOR>D > out",
            "print x | save OL<CURSOR>D",
            "save OL<CURSOR>D; print x",
            "save OL<CURSOR>D && print x",
            "if save OL<CURSOR>D; then :; fi",
            "for word in OL<CURSOR>D",
            "repeat 2 save OL<CURSOR>D",
            "command save OL<CURSOR>D",
            "builtin print OL<CURSOR>D",
            "env --unknown save OL<CURSOR>D",
            "sudo -u roo<CURSOR>t save tail",
            "env -i sa<CURSOR>ve tail",
            "cat <<EOF\nOL<CURSOR>D\nEOF",
        ] {
            assert!(
                literal_argument_range(&marked_request(source)).is_none(),
                "{source}"
            );
        }
    }

    #[test]
    fn schema_has_unique_aliases_and_shared_value_roles() {
        for command in [b"git".as_slice(), b"cargo", b"ssh"] {
            for sub in [
                "", "restore", "rebase", "branch", "commit", "tag", "run", "test", "build",
            ] {
                let mut seen = std::collections::BTreeSet::new();
                for spec in options(command, sub.as_bytes()) {
                    for name in spec.names {
                        assert!(seen.insert(name), "{command:?} {sub}: {name}");
                        assert!(name.starts_with('-'));
                        assert!(!spec.description.is_empty());
                        assert_eq!(option(command, sub.as_bytes(), name.as_bytes()), spec.value);
                    }
                }
            }
        }
    }

    #[test]
    fn git_global_and_subcommand_short_names_have_distinct_roles() {
        assert_eq!(option(b"git", b"", b"-C"), Some(Directory));
        assert_eq!(option(b"git", b"branch", b"-C"), None);
        assert_eq!(option(b"git", b"", b"-c"), Some(Opaque));
        assert_eq!(option(b"git", b"branch", b"-c"), None);
        assert_eq!(option(b"git", b"restore", b"-s"), Some(Ref));
        assert_eq!(option(b"git", b"status", b"-s"), None);
        assert_eq!(options(b"git", b"unknown").count(), 0);
    }

    #[test]
    fn ssh_file_selection_is_literal_ordered_and_stops_at_remote_commands() {
        use crate::ssh_config::ConfigFile;
        for (source, expected) in [
            ("ssh a<CURSOR>", ConfigFile::Default),
            (
                "ssh -F selected a<CURSOR>",
                ConfigFile::File(b"selected".to_vec()),
            ),
            (
                "ssh -Fselected a<CURSOR>",
                ConfigFile::File(b"selected".to_vec()),
            ),
            (
                "ssh -F=selected a<CURSOR>",
                ConfigFile::File(b"=selected".to_vec()),
            ),
            (
                "ssh -F ~/selected a<CURSOR>",
                ConfigFile::File(b"/home/selected".to_vec()),
            ),
            (
                "ssh -F '~/selected' a<CURSOR>",
                ConfigFile::File(b"~/selected".to_vec()),
            ),
            (
                "ssh -F~/selected a<CURSOR>",
                ConfigFile::File(b"~/selected".to_vec()),
            ),
            (
                "ssh -F other a<CURSOR> -F selected",
                ConfigFile::File(b"selected".to_vec()),
            ),
            ("ssh a<CURSOR> echo -F selected", ConfigFile::Default),
            ("ssh -F selected a<CURSOR> -F $X", ConfigFile::Unsupported),
            ("ssh -F selected a<CURSOR> -F", ConfigFile::Unsupported),
            ("ssh -F none a<CURSOR>", ConfigFile::Disabled),
            ("ssh -- a<CURSOR> -F selected", ConfigFile::Default),
            (
                "env -i X=1 sudo -n ssh -F selected a<CURSOR>",
                ConfigFile::File(b"selected".to_vec()),
            ),
        ] {
            let r = Request {
                version: crate::protocol::VERSION,
                id: 1,
                kind: "complete".into(),
                cwd: b"/work".to_vec(),
                home: b"/home".to_vec(),
                cursor: source.find("<CURSOR>").unwrap(),
                line: source.replace("<CURSOR>", "").into_bytes(),
                commands: vec![],
                variables: vec![],
                path: vec![],
                disabled_completion_providers: vec![],
                completion_rules: vec![],
            };
            assert_eq!(context(&r).ssh_config, expected, "{source}");
        }
    }
}
