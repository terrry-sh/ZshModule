#!/usr/bin/env python3
"""Measure five middle-of-buffer logical-line edits in a 64 KiB Unicode draft."""
import argparse
import datetime
import json
from pathlib import Path
import platform
import sys
import time

from bench import stats

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tests'))
from multiline_test import expect_rows
from support.session import Session


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--samples', type=int, default=30)
    parser.add_argument('--buffer-bytes', type=int, default=65536)
    parser.add_argument('--output', type=Path, default=ROOT / 'target/bench-line-operations.json')
    args = parser.parse_args()
    if not 1 <= args.samples <= 1000:
        parser.error('--samples must be 1..1000')
    if not 1024 <= args.buffer_bytes <= 1024 * 1024:
        parser.error('--buffer-bytes must be 1024..1048576')
    before, target, after = b'BEFORE-neighbor', b'TARGET-middle-argument', b'AFTER-neighbor'
    middle = b'\n'.join([before, target, after]) + b'\n'
    header, footer = b"save '\n", b"'"
    chunk = ('界e\u0301ab' * 16 + '\n').encode()
    remaining = args.buffer_bytes - len(header) - len(middle) - len(footer)

    def filler(size):
        count, remainder = divmod(size, len(chunk))
        return chunk * count + (b'a' * (remainder - 1) + b'\n' if remainder else b'')

    prefix = header + filler(remaining // 2)
    payload = prefix + middle + filler(remaining - remaining // 2) + footer
    target_row = prefix.count(b'\n') + 1
    column = len('... TARGET')
    baseline = ['... ' + line.decode() for line in (before, target, after)]
    stages = [
        ('duplicate-line', b'\x1bd', [baseline[1], baseline[1]], 1, column),
        ('move-line-up', b'\x1bk', [baseline[1], baseline[0]], 0, column),
        ('move-line-down', b'\x1bj', [baseline[2], baseline[1]], 1, column),
        ('insert-line-above', b'\x1bo', ['... ', baseline[1]], 0, 4),
        ('insert-line-below', b'\x1bu', [baseline[1], '... '], 1, 4),
    ]
    config = 'suggestions=false\n[keybindings]\n' + ''.join(
        f'alt-{chr(key[-1])}="{name}"\n' for name, key, _, _, _ in stages)
    measurements = {name: [] for name, _, _, _, _ in stages}
    scans, failures = [], []
    stage, sample = 'startup', None
    try:
        with Session('bench-line-operations', config=config,
                     init='function save { print UNEXPECTED_EXECUTION > executed; }\n') as shell:
            stage = 'paste'
            shell.send(b'\x1b[200~' + payload + b'\x1b[201~')
            shell.expect_screen(lambda s: s.display[s.cursor.y].rstrip() == "... '"
                                and s.cursor.x == 5, 'complete initial paste')
            stage = 'position-middle'
            shell.press('Home')
            shell.send(b'\x1b[A' * (payload.count(b'\n') - target_row))
            shell.press('Home')
            shell.send(b'\x1b[C' * len('TARGET'))
            expect_rows(shell, baseline, 1, column)
            sequence = shell.events[-1][0]
            for sample in range(1, args.samples + 1):
                for stage, key, rows, row, col in stages:
                    scan_start = time.perf_counter()
                    shell.processes.refresh()
                    scans.append((time.perf_counter() - scan_start) * 1000)
                    start = time.perf_counter()
                    shell.send(key)
                    # Changed neighboring rows plus the cursor prove a new
                    # edit frame, not a stale unchanged current-line predicate.
                    expect_rows(shell, rows, row, col)
                    measurements[stage].append((time.perf_counter() - start) * 1000)
                    assert shell.events[-1][0] == sequence
                    assert not (shell.cwd / 'executed').exists()
                    shell.press('Undo')
                    expect_rows(shell, baseline, 1, column)
            stage = 'cancel'
            sequence = shell.events[-1][0]
            shell.press('Ctrl-C')
            shell.wait(lambda: shell.events[-1][0] > sequence,
                       'numbered cancellation completion', require_control=True)
            shell.expect_input('')
            shell.type(':')
            shell.check_result(shell.submit())
            shell.exit()
    except Exception as error:
        failures.append(dict(sample=sample, stage=stage, error=str(error)[-4096:],
                             artifact=str(getattr(error, 'artifact', ''))))
    results = {name: stats(values) for name, values in measurements.items()}
    met_target = not failures and all(result and result['p95_ms'] <= 16 for result in results.values())
    report = dict(measured_at=datetime.datetime.now(datetime.timezone.utc).isoformat(),
                  platform=platform.platform(), architecture=platform.machine(),
                  build=json.loads((ROOT / 'target/build-info.json').read_text()),
                  fixture=dict(buffer_bytes=len(payload), logical_lines=payload.count(b'\n') + 1,
                               target_byte=payload.index(target), target_logical_line=target_row,
                               columns=80, rows=24, samples_per_action=args.samples,
                               suggestions=False, undo_after_every_edit=True),
                  measurement='Warm middle-of-buffer edits; exact changed-row/cursor PTY receipt; no draft execution',
                  excluded_housekeeping=dict(process_ownership_scan=stats(scans)),
                  p95_target_ms=16, met_target=met_target, measurements=results, failures=failures,
                  limitations='Not GUI paint, arbitrary drafts, cold caches or a controlled speedup comparison.')
    args.output.write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))
    return 0 if met_target else 1


if __name__ == '__main__':
    sys.exit(main())
