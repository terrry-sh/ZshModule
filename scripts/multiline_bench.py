#!/usr/bin/env python3
"""Measure logical-line navigation through an isolated PTY and screen model."""
import argparse
import datetime
import json
from pathlib import Path
import platform
import sys
import time

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tests'))
from support.session import Session
from bench import stats


def expect_caret(shell, row, column):
    shell.expect_screen(lambda screen: screen.display[screen.cursor.y].rstrip() == row
                        and screen.cursor.x == column,
                        f'current row {row!r}, cursor column {column}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--samples', type=int, default=30)
    parser.add_argument('--buffer-bytes', type=int, default=65536)
    parser.add_argument('--output', type=Path, default=ROOT / 'target/bench-multiline.json')
    args = parser.parse_args()
    if not 1 <= args.samples <= 1000:
        parser.error('--samples must be 1..1000')
    if not 1024 <= args.buffer_bytes <= 1024 * 1024:
        parser.error('--buffer-bytes must be 1024..1048576')
    header, long = b"save '\n", b'a' * 100
    tail = b'\n' + long + b'\nx\n' + long + b"\n'"
    chunk = ('界e\u0301ab' * 16 + '\n').encode()
    remaining = args.buffer_bytes - len(header) - len(tail)
    payload = header + chunk * (remaining // len(chunk)) + b'a' * (remaining % len(chunk)) + tail
    stages = [('up_short', b'\x1b[A', '... x', 5),
              ('up_long', b'\x1b[A', 'a' * 25, 25),
              ('down_short', b'\x1b[B', '... x', 5),
              ('down_long', b'\x1b[B', 'a' * 25, 25)]
    measurements = {name: [] for name, _, _, _ in stages}
    failures, stage, sample = [], 'startup', None
    ownership_scans = []
    try:
        with Session('bench-multiline', init='function save { :; }\n', columns=80, rows=24) as shell:
            stage = 'paste'
            shell.send(b'\x1b[200~' + payload + b'\x1b[201~')
            expect_caret(shell, "... '", 5)
            stage = 'position'
            shell.press('Home')
            shell.send(b'\x1b[A')
            shell.press('End')
            expect_caret(shell, 'a' * 25, 25)
            for sample in range(args.samples):
                for stage, key, row, column in stages:
                    # Process ownership remains checked before every sample and
                    # during cleanup. Its ps snapshot is test housekeeping, not
                    # shell input latency; report its cost separately. Session
                    # still refreshes ownership inside a wait if it exceeds 100ms.
                    scan_start = time.perf_counter()
                    shell.processes.refresh()
                    ownership_scans.append((time.perf_counter() - scan_start) * 1000)
                    start = time.perf_counter()
                    shell.send(key)
                    expect_caret(shell, row, column)
                    measurements[stage].append((time.perf_counter() - start) * 1000)
            stage = 'cancel'
            shell.press('Ctrl-C')
            shell.expect_input('')
    except Exception as error:
        failures.append(dict(sample=sample, stage=stage, error=str(error)[-4096:],
                             artifact=str(getattr(error, 'artifact', ''))))
    results = {name: stats(values) for name, values in measurements.items()}
    met_target = not failures and all(result and result['p95_ms'] <= 16 for result in results.values())
    info = ROOT / 'target/build-info.json'
    report = dict(measured_at=datetime.datetime.now(datetime.timezone.utc).isoformat(),
                  platform=platform.platform(), architecture=platform.machine(),
                  build=json.loads(info.read_text()) if info.exists() else None,
                  fixture=dict(buffer_bytes=len(payload), unicode_chunk_bytes=len(chunk),
                               logical_lines=payload.count(b'\n') + 1, columns=80, rows=24,
                               target_lines='100 ASCII cells / one cell / 100 ASCII cells',
                               samples_per_direction=args.samples, suggestions=False),
                  measurement='PTY screen/cursor receipt; 30 round trips by default in one session',
                  excluded_housekeeping=dict(process_ownership_scan=stats(ownership_scans)),
                  p95_target_ms=16, met_target=met_target, measurements=results, failures=failures)
    args.output.write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))
    return 0 if met_target else 1


if __name__ == '__main__':
    sys.exit(main())
