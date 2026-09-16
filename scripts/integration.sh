#!/usr/bin/env bash
set -euo pipefail
root=$(cd -- "$(dirname -- "$0")/.." && pwd)
cd "$root"
python="$root/target/test-venv/bin/python"
if [[ ! -x "$python" ]] || ! "$python" -c 'import pyte' 2>/dev/null; then
    echo 'Prepare integration dependencies:' >&2
    echo '  python3 -m venv target/test-venv' >&2
    echo '  target/test-venv/bin/python -m pip install -r tests/requirements.txt' >&2
    exit 1
fi
if [[ ! -x target/zsh-dev || ! -x target/bin/rzsh ]]; then
    echo 'Build first with: bash scripts/build.sh' >&2
    exit 1
fi
if (( $# )); then
    cd tests
    exec "$python" -m unittest -v "$@"
fi
"$root/target/zsh-dev" -f tests/module.zsh "$root/target/modules"
exec "$python" -m unittest discover -s tests -p '*_test.py' -v
