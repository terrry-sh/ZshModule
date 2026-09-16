#!/usr/bin/env python3
"""Measure feature latency through a controlling PTY, including 10k history."""
import argparse
import json
import pathlib
import sys
import tempfile
import time
from bench import stats

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tests'))
from support.legacy import Shell


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--samples', type=int, default=30)
    parser.add_argument('--output', type=pathlib.Path, default=ROOT / 'target/bench-features.json')
    args = parser.parse_args()
    if not 1 <= args.samples <= 1000:
        parser.error('--samples must be 1..1000')
    measurements = {name: [] for name in ('actions', 'history_10000', 'history_query_10000', 'inspect')}
    failures = []
    for sample in range(args.samples):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            state = root / 'state/rzsh'
            state.mkdir(parents=True)
            (state / 'history').write_text(''.join(
                ': 1788988800:0;print HISTORY_STRESS_%05d\n' % i for i in range(10000)))
            config = root / 'config/rzsh'
            config.mkdir(parents=True)
            (config / 'config.toml').write_text('suggestions=false\n')
            shell = None
            stage = 'startup'
            try:
                shell = Shell(root)
                stage = 'actions'
                start = time.perf_counter()
                shell.send(b'\x1bx')
                shell.until(b'Accept suggestion')
                measurements[stage].append((time.perf_counter() - start) * 1000)
                shell.send(b'\x07')
                shell.until('❯ '.encode())
                stage = 'history_10000'
                start = time.perf_counter()
                shell.send(b'\x12')
                shell.until(b'Preview')
                measurements[stage].append((time.perf_counter() - start) * 1000)
                stage = 'history_query_10000'
                start = time.perf_counter()
                shell.send(b'HISTORY_STRESS_00001')
                shell.until(b'history: HISTORY_STRESS_00001')
                shell.until(b'Preview')
                measurements[stage].append((time.perf_counter() - start) * 1000)
                shell.send(b'\x07')
                shell.until('❯ '.encode())
                shell.send(b'\x1b[200~' + 'print 界\n)'.encode() + b'\x1b[201~')
                shell.until(b'... )')
                stage = 'inspect'
                start = time.perf_counter()
                shell.send(b'\x1bi')
                shell.until(b'Invalid (line)')
                measurements[stage].append((time.perf_counter() - start) * 1000)
            except Exception as error:
                failures.append(dict(sample=sample, stage=stage, error=str(error)[-1500:]))
            finally:
                if shell:
                    shell.close()
    report = dict(fixture='10000 history entries; substring; 19-byte query; invalid Unicode input',
                  measurements={name: stats(values) for name, values in measurements.items()},
                  failures=failures)
    args.output.write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))
    return bool(failures)


if __name__ == '__main__':
    raise SystemExit(main())
