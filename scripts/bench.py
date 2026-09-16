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
    if not values:
        return None
    ordered = sorted(values)
    return dict(samples=len(values), median_ms=round(statistics.median(values), 3),
                p95_ms=round(ordered[math.ceil(.95*len(values))-1], 3), max_ms=round(max(values), 3))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--samples', type=int, default=30)
    parser.add_argument('--history-count', type=int, default=0)
    parser.add_argument('--buffer-bytes', type=int, default=0)
    parser.add_argument('--directory-count', type=int, default=0)
    parser.add_argument('--output', type=pathlib.Path, help='Write the raw report to this path')
    args = parser.parse_args()
    if not 1 <= args.samples <= 1000:
        parser.error('--samples must be between 1 and 1000')
    if not 0 <= args.history_count <= 10000:
        parser.error('--history-count must be between 0 and 10000')
    if args.buffer_bytes and not 32 <= args.buffer_bytes <= 1024*1024:
        parser.error('--buffer-bytes must be zero or between 32 and 1048576')
    if not 0 <= args.directory_count <= 20000:
        parser.error('--directory-count must be between 0 and 20000')
    startup, keys, complete, cached, paste, failures = [], [], [], [], [], []
    if args.buffer_bytes:
        suffix = b'\n# BUFFER_READY'
        body_len = args.buffer_bytes - 2 - len(suffix)
        buffer = b': ' + (b'word ' * (body_len//5+1))[:body_len] + suffix
    else:
        buffer = b''
    for sample in range(args.samples):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            directory = None
            if args.directory_count:
                directory = root/'files'
                directory.mkdir()
                for i in range(args.directory_count):
                    (directory/('entry-%05d' % i)).touch()
            if args.history_count:
                state = root/'state/rzsh'
                state.mkdir(parents=True)
                (state/'history').write_text(''.join(': 1788988800:0;print HISTORY_STRESS_%05d\n' % i for i in range(args.history_count)))
            shell = None
            stage = 'startup'
            try:
                start = time.perf_counter()
                shell = Shell(root, cwd=directory or ROOT)
                startup.append((time.perf_counter()-start)*1000)
                if buffer:
                    stage = 'paste'
                    start = time.perf_counter()
                    shell.send(b'\x1b[200~' + buffer + b'\x1b[201~')
                    shell.until(b'# BUFFER_READY')
                    paste.append((time.perf_counter()-start)*1000)
                # The input does not match either the empty or seeded history.
                stage = 'key_burst'
                start = time.perf_counter(); shell.send(b'xyzbench')
                shell.until(b'xyzbench')
                keys.append((time.perf_counter()-start)*1000)
                stage = 'completion_setup'
                shell.send(b'\x03'); shell.until(b'^C\r\n'); shell.until('❯ '.encode())
                shell.send(b'git sw'); shell.until(b'git sw')
                stage = 'completion'
                start = time.perf_counter(); shell.send(b'\t')
                shell.until(b'Switch branches')
                complete.append((time.perf_counter()-start)*1000)
                stage = 'cached_completion_setup'
                shell.send(b'\x07'); shell.until('❯ '.encode()); shell.until(b'git sw')
                stage = 'cached_completion'
                start = time.perf_counter(); shell.send(b'\t')
                shell.until(b'Switch branches')
                cached.append((time.perf_counter()-start)*1000)
            except (AssertionError, OSError) as error:
                failures.append(dict(sample=sample+1, stage=stage,
                                     error=type(error).__name__, detail=str(error)[-8192:]))
            finally:
                if shell is not None:
                    shell.close()
    report = dict(measured_at=datetime.datetime.now(datetime.timezone.utc).isoformat(),
                  platform=platform.platform(), architecture=platform.machine(),
                  build=json.loads((ROOT/'target/build-info.json').read_text()),
                  fixture='Fresh isolated profile, PTY xterm-256color; eight ASCII input bytes after optional paste; static git sw completion after clearing input',
                  cwd='isolated file fixture' if args.directory_count else 'repository',
                  history_entries=args.history_count,
                  buffer_bytes=args.buffer_bytes, directory_entries=args.directory_count,
                  requested_samples=args.samples, failures=failures,
                  measurement_policy='Statistics include completed measurements only; failures are retained and make the runner exit nonzero.',
                  paste=stats(paste) if paste else None,
                  startup=stats(startup), key_burst=stats(keys), completion=stats(complete), cached_completion=stats(cached),
                  targets_ms=dict(startup_p95=150, key_p95=16, cached_completion_p95=50),
                  limitations='Warm OS caches; PTY output receipt, not terminal paint; static completion with a 750 ms cache; no Ghostty/Kitty/tmux or network filesystem measurement.')
    if args.buffer_bytes or args.directory_count:
        name = 'bench-h%d-b%d-d%d.json' % (args.history_count, args.buffer_bytes, args.directory_count)
    else:
        name = 'bench-history-%d.json' % args.history_count if args.history_count else 'bench.json'
    destination = args.output or ROOT/'target'/name
    destination.write_text(json.dumps(report, indent=2)+'\n')
    print(json.dumps(report, indent=2))
    return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main())
