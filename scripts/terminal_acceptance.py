#!/usr/bin/env python3
"""Prepare and review real-terminal acceptance runs; see docs/REAL_TERMINALS.md."""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'tests'))
from support.real_terminal import main

if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (OSError, ValueError, RuntimeError, AssertionError) as exc:
        print(f'Acceptance error: {exc}', file=sys.stderr)
        raise SystemExit(1)
