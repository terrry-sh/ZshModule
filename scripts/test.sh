#!/usr/bin/env bash
set -euo pipefail
root=$(cd -- "$(dirname -- "$0")/.." && pwd)
cd "$root"
export CARGO_TARGET_DIR="$root/target"
cargo fmt --all -- --check
cargo clippy --workspace --all-targets -- -D warnings
cargo test --workspace
bash scripts/build.sh
"$root/target/zsh-dev" -f tests/module.zsh "$root/target/modules"
python3 -m unittest discover -s tests -p '*_test.py' -v
