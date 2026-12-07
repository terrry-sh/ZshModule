#!/usr/bin/env python3
"""Measure the opt-in recent-directory picker over 500 recorded byte paths."""
import argparse
import datetime
import json
from pathlib import Path
import platform
import sys
import tempfile
import time

from bench import stats

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tests'))
from support.session import Session


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--samples', type=int, default=30)
    parser.add_argument('--mode', choices=['cd', 'argument'], default='cd')
    parser.add_argument('--output', type=Path, default=ROOT / 'target/bench-directories.json')
    args = parser.parse_args()
    if not 1 <= args.samples <= 1000:
        parser.error('--samples must be 1..1000')
    acceptance = 'insert_argument' if args.mode == 'argument' else 'stage_cd'
    measurements = {key: [] for key in ('open_500', 'query_500', acceptance, 'cancel')}
    scans, failures = [], []
    sample, stage = 0, 'setup'
    try:
        with tempfile.TemporaryDirectory(prefix='rzsh-directory-bench-') as tmp:
            state = Path(tmp)
            paths = [f'/recorded/visit-{i:04d}'.encode() for i in range(500)]
            (state / 'recent-directories.json').write_text(json.dumps(
                dict(version=1, paths=[list(path) for path in paths])))
            config = 'suggestions=false\nrecord_directories=false\n[keybindings]\nalt-d="recent-directory"\n'
            draft, cursor = '', 2
            completed = 'builtin cd -- /recorded/visit-0499'
            completed_cursor = 2 + len(completed)
            if args.mode == 'argument':
                config = config.replace('"recent-directory"', '"recent-directory-insert"')
                draft = 'print before OLDSUFFIX tail'
                cursor = 2 + len('print before OLD')
                completed = 'print before /recorded/visit-0499 tail'
                completed_cursor = 2 + len('print before /recorded/visit-0499')
            init = 'print -rn -- "$PWD" > "$RZSH_CONFIG_DIR/pwd"\n'
            with Session('bench-recent-directories', config=config, init=init,
                         env_override={'RZSH_STATE_DIR': str(state)}) as shell:
                pwd = (shell.root / 'config/rzsh/pwd').read_bytes()
                sequence = shell.events[-1][0]
                if draft:
                    shell.type(draft)
                    shell.send(b'\x1b[D' * (len(draft) + 2 - cursor))
                    shell.expect_input(draft, cursor_column=cursor)

                def shown(text):
                    shell.expect_screen(lambda s: any(row.rstrip() == text for row in s.display), text)

                def timed(name, action, expected):
                    # Exclude harness bookkeeping, not product store/filter work.
                    scan_start = time.perf_counter()
                    shell.processes.refresh()
                    scans.append((time.perf_counter() - scan_start) * 1000)
                    start = time.perf_counter()
                    action()
                    expected()
                    measurements[name].append((time.perf_counter() - start) * 1000)

                def cancelled():
                    shell.expect_screen(lambda s: all('directories:' not in row for row in s.display),
                                        'directory picker dismissed')
                    shell.expect_input(draft, cursor_column=cursor)

                for sample in range(1, args.samples + 1):
                    stage = 'open_500'
                    timed(stage, lambda: shell.send(b'\x1bd'),
                          lambda: shown('> /recorded/visit-0000'))
                    stage = 'query_500'
                    timed(stage, lambda: shell.type('visit-0499'),
                          lambda: shown('> /recorded/visit-0499'))
                    stage = acceptance
                    timed(stage, lambda: shell.press('Enter'),
                          lambda: shell.expect_input(completed, cursor_column=completed_cursor))
                    assert shell.events[-1][0] == sequence, 'selection executed a command'
                    shell.press('Undo')
                    shell.expect_input(draft, cursor_column=cursor)
                    shell.send(b'\x1bd')
                    shown('> /recorded/visit-0000')
                    shell.type('visit-0499')
                    shown('> /recorded/visit-0499')
                    stage = 'cancel'
                    timed(stage, lambda: shell.press('Ctrl-G'), cancelled)
                    assert shell.events[-1][0] == sequence
                    assert (shell.root / 'config/rzsh/pwd').read_bytes() == pwd
                if draft:
                    shell.press('Ctrl-C')
                    shell.expect_input('')
                    shell.type(':')
                    shell.check_result(shell.submit())
                shell.exit()
    except Exception as error:
        failures.append(dict(sample=sample, stage=stage, error=str(error)[-4096:],
                             artifact=str(getattr(error, 'artifact', ''))))
    results = {key: stats(values) for key, values in measurements.items()}
    met_target = not failures and all(result and result['p95_ms'] <= 16
                                     for result in results.values())
    report = dict(measured_at=datetime.datetime.now(datetime.timezone.utc).isoformat(),
                  platform=platform.platform(), architecture=platform.machine(),
                  build=json.loads((ROOT / 'target/build-info.json').read_text()),
                  fixture=dict(paths=500, query='visit-0499', columns=80, rows=24,
                               recording=False, mode=args.mode, samples_per_stage=args.samples),
                  measurement='Warm local store; PTY screen/cursor receipt; one session; no selection execution',
                  excluded_housekeeping=dict(process_ownership_scan=stats(scans)),
                  p95_target_ms=16, met_target=met_target, measurements=results, failures=failures,
                  limitations='Not GUI paint, recording/lock latency, cold storage or arbitrary path/query shapes.')
    args.output.write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))
    return 0 if met_target else 1


if __name__ == '__main__':
    sys.exit(main())
