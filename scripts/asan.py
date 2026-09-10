#!/usr/bin/env python3
"""AddressSanitizer checks for the C bridge against the current macOS bundle.

The host and Rust archive are not instrumented; this is a targeted boundary
check, not a substitute for full-program sanitization or parser fuzzing.
"""
import json
import os
import pathlib
import subprocess
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent


def main():
    if sys.platform != 'darwin':
        raise SystemExit('This sanitizer runner currently supports macOS only.')
    info = json.loads((ROOT/'target/build-info.json').read_text())
    work = ROOT/'target/zsh'/info['build_id']
    output = ROOT/'target/asan/rzsh'
    output.mkdir(parents=True, exist_ok=True)
    subprocess.run(['clang', '-c', '-I.', '-I../../Src', '-I../../Src/Zle',
                    '-DHAVE_CONFIG_H', '-DMODULE', '-std=gnu17', '-O1', '-g',
                    '-fno-omit-frame-pointer', '-fsanitize=address', '-fno-common',
                    '-o', str(output/'editor.o'), 'editor.c'],
                   cwd=work/'Src/Rzsh', check=True)
    subprocess.run(['clang', '-bundle', '-undefined', 'dynamic_lookup', '-fsanitize=address',
                    '-o', str(output/'editor.so'), str(output/'editor.o'),
                    str(ROOT/'target'/info['profile']/'libzsh_rust_module.a'), '-liconv'], check=True)
    resource = pathlib.Path(subprocess.check_output(['clang', '-print-resource-dir'], text=True).strip())
    runtime = resource/'lib/darwin/libclang_rt.asan_osx_dynamic.dylib'
    if not runtime.exists():
        raise SystemExit(f'AddressSanitizer runtime missing: {runtime}')
    # Set this after Python starts; the unsigned bundled Zsh inherits the runtime.
    os.environ['DYLD_INSERT_LIBRARIES'] = str(runtime)
    os.environ['ASAN_OPTIONS'] = 'detect_leaks=0:abort_on_error=1'
    sys.path.insert(0, str(ROOT/'tests'))
    import probe_test
    probe_test.MODULES = str(output.parent)
    suite = unittest.defaultTestLoader.loadTestsFromModule(probe_test)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == '__main__':
    sys.exit(main())
