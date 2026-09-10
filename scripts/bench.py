#!/usr/bin/env python3
"""PTY latency measurements for startup, input and cold/cached completion."""
import argparse
import datetime
import json
import math
import os
import pathlib
import platform
import statistics
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT/'tests'))
from pty_test import Shell


def stats(values):
    ordered = sorted(values)
    return dict(samples=len(values), median_ms=round(statistics.median(values), 3),
                p95_ms=round(ordered[math.ceil(.95*len(values))-1], 3), max_ms=round(max(values), 3))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--samples', type=int, default=30)
    parser.add_argument('--history-count', type=int, default=0)
    args = parser.parse_args()
    if not 1 <= args.samples <= 1000:
        parser.error('--samples must be between 1 and 1000')
    if not 0 <= args.history_count <= 10000:
        parser.error('--history-count must be between 0 and 10000')
    startup, keys, complete, cached = [], [], [], []
    for _ in range(args.samples):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            if args.history_count:
                state = root/'state/rzsh'
                state.mkdir(parents=True)
                (state/'history').write_text(''.join(': 1788988800:0;print HISTORY_STRESS_%05d\n' % i for i in range(args.history_count)))
            start = time.perf_counter()
            shell = Shell(root)
            startup.append((time.perf_counter()-start)*1000)
            try:
                # The input does not match either the empty or seeded history.
                start = time.perf_counter(); shell.send(b'xyzbench')
                shell.until(b'xyzbench')
                keys.append((time.perf_counter()-start)*1000)
                shell.send(b'\x03'); shell.until(b'^C\r\n'); shell.until('❯ '.encode())
                shell.send(b'git sw'); shell.until(b'git sw')
                start = time.perf_counter(); shell.send(b'\t')
                shell.until(b'Switch branches')
                complete.append((time.perf_counter()-start)*1000)
                shell.send(b'\x07'); shell.until('❯ '.encode()); shell.until(b'git sw')
                start = time.perf_counter(); shell.send(b'\t')
                shell.until(b'Switch branches')
                cached.append((time.perf_counter()-start)*1000)
            finally:
                shell.close()
    report = dict(measured_at=datetime.datetime.now(datetime.timezone.utc).isoformat(),
                  platform=platform.platform(), architecture=platform.machine(),
                  build=json.loads((ROOT/'target/build-info.json').read_text()),
                  fixture='Fresh isolated profile, repository cwd, PTY xterm-256color; eight ASCII input bytes; static git sw completion',
                  history_entries=args.history_count,
                  startup=stats(startup), key_burst=stats(keys), completion=stats(complete), cached_completion=stats(cached),
                  targets_ms=dict(startup_p95=150, key_p95=16, cached_completion_p95=50),
                  limitations='Warm OS caches; PTY output receipt, not terminal paint; static completion with a 750 ms cache; no Ghostty/Kitty/tmux or network filesystem measurement.')
    destination = ROOT/'target'/('bench-history-%d.json' % args.history_count if args.history_count else 'bench.json')
    destination.write_text(json.dumps(report, indent=2)+'\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
