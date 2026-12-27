set positional-arguments

default:
    @just --list

# Initialize the pinned Zsh checkout and PTY test dependencies
setup:
    git submodule update --init --recursive
    python3 -m venv target/test-venv
    target/test-venv/bin/python -m pip install -r tests/requirements.txt

# Check out an upstream tag for validation before staging the new gitlink
upgrade tag:
    git -C vendor/zsh fetch origin "refs/tags/$1:refs/tags/$1"
    git -C vendor/zsh checkout --detach "refs/tags/$1"
    just compare

# Build target/debug/rzsh and select it for integration tests
build:
    RZSH_BUILD_PROFILE=debug bash scripts/build.sh

# Build target/release/rzsh
release:
    RZSH_BUILD_PROFILE=release bash scripts/build.sh

dev *args: build
    exec ./target/debug/rzsh "$@"

stock *args: build
    exec ./target/debug/rzsh --stock "$@"

doctor: build
    ./target/debug/rzsh doctor

deps: release
    if [ "$(uname)" = Darwin ]; then otool -L target/release/rzsh; else ldd target/release/rzsh; fi

modules: build
    awk '/^name=.* link=static / {print $1}' target/zsh-work/config.modules

# Inspect the last selected build without changing profiles
audit:
    python3 scripts/audit.py

reference:
    python3 scripts/reference.py

lint:
    cargo fmt --all -- --check
    cargo clippy --locked --workspace --all-targets -- -D warnings

unit:
    cargo test --locked --workspace

integration *tests: build
    bash scripts/integration.sh "$@"

compare: build reference
    python3 scripts/compare.py

upstream prefix="": build
    make -C target/zsh-work/Test check TESTNUM="$1"

test: lint unit integration compare upstream

# Exercise the optimized binary, including optional package/rollback fixtures
validate-release: release reference
    python3 scripts/audit.py
    python3 scripts/compare.py
    make -C target/zsh-work/Test check
    bash scripts/integration.sh

bench *args: release
    target/test-venv/bin/python scripts/bench.py "$@"

asan:
    ASAN_OPTIONS=detect_leaks=0:abort_on_error=1 RZSH_ASAN=1 bash scripts/build.sh

fresh profile="debug":
    python3 scripts/fresh_build.py --profile "$1"
