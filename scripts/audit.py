"""Report the upstream patch footprint and check the selected native build."""
import difflib
import io
import json
from pathlib import Path
import subprocess
import tarfile

root = Path(__file__).resolve().parents[1]
build = json.loads((root / 'target/build-info.json').read_text())
work = root / 'target/zsh' / build['build_id']
source = root / 'vendor/zsh'
revision = build['zsh_revision']
archive = subprocess.check_output(['git', '-C', source, 'archive', revision, 'Src'])
total = removed = added = files = changed = 0
with tarfile.open(fileobj=io.BytesIO(archive)) as sources:
    for entry in sources:
        if not entry.isfile() or not entry.name.endswith(('.c', '.h')):
            continue
        files += 1
        before = sources.extractfile(entry).read().splitlines()
        after = (work / entry.name).read_bytes().splitlines()
        total += len(before)
        if before == after:
            continue
        changed += 1
        edits = difflib.SequenceMatcher(None, before, after)
        kept = sum(block.size for block in edits.get_matching_blocks())
        removed += len(before) - kept
        added += len(after) - kept
        print(f'{entry.name}: +{len(after) - kept} -{len(before) - kept}')
print(f'Upstream {revision}: {changed}/{files} C/header files changed, +{added} -{removed}')
print(f'{total - removed}/{total} original lines retained ({100 * (total - removed) / total:.3f}%)')

modules = [line for line in (work / 'config.modules').read_text().splitlines()
           if line.startswith('name=')]
linked = [line.split()[0][5:] for line in modules if ' link=static ' in line]
disabled = [line.split()[0][5:] for line in modules if ' link=no ' in line]
if len(linked) + len(disabled) != len(modules) or 'rzsh/editor' not in linked:
    raise SystemExit('Unexpected module linkage or missing Rust editor')
if '#define DYNAMIC ' in (work / 'config.h').read_text():
    raise SystemExit('Dynamic module loading is enabled')
artifacts = [p for p in (work / 'Src').rglob('*') if p.suffix in ('.so', '.bundle', '.dylib')]
if artifacts:
    raise SystemExit(f'Unexpected shared modules: {artifacts}')
print(f'{len(linked)} static entries, no shared modules. Disabled: {", ".join(disabled)}')
binary = root / 'target' / build['profile'] / 'rzsh'
if binary.read_bytes() != (work / 'Src/zsh').read_bytes():
    raise SystemExit('Published executable differs from the audited build')
print(f'{binary.relative_to(root)}: {binary.stat().st_size:,} bytes')
