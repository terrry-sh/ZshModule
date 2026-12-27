#!/usr/bin/env python3
"""Preview completion rules from simple flag declarations in a local roff file."""

import argparse
import os
from pathlib import Path
import re
import stat


MAX_BYTES = 256 * 1024
COMMAND = re.compile(r'[A-Za-z0-9._][A-Za-z0-9._-]{0,63}')
OPTION = re.compile(r'-(?:[A-Za-z0-9]|-[A-Za-z0-9][A-Za-z0-9_-]{0,61})')


def read_source(path):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NONBLOCK), 'rb') as source:
        metadata = os.fstat(source.fileno())
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_size > MAX_BYTES:
            raise ValueError('expected a regular roff source file of at most 256 KiB')
        data = source.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError('roff source exceeds 256 KiB')
    return data.decode('utf-8')


def extract_flags(source, section):
    headings = (section.upper(), f'"{section.upper()}"')
    flags = {}
    in_options = False
    tag_pending = False
    # Stop at constructs whose contents can look like active declarations.
    # This preview has no roff interpreter or macro/conditional state.
    for line in source.splitlines():
        if not line.strip() or line.startswith(r'.\"'):
            continue
        parts = line.split(maxsplit=1)
        macro = parts[0]
        args = parts[1].strip() if len(parts) > 1 else ''
        if not line.startswith('.'):
            tag_pending = False
            continue
        if macro in ('.de', '.de1', '.am', '.am1', '.ig', '.if', '.ie', '.el'):
            break
        if macro in ('.SH', '.Sh'):
            in_options = args.upper() in headings
        if not in_options:
            continue

        names = []
        if macro == '.It':
            for spelling in args.split(','):
                fields = spelling.split()
                if len(fields) == 2 and fields[0] == 'Fl':
                    names.append('-' + fields[1])
                elif len(fields) == 3 and fields[:2] == ['Fl', 'Fl']:
                    names.append('--' + fields[2])
                else:
                    names = []
                    break
        elif tag_pending and macro in ('.B', '.BR'):
            signature = args[1:-1] if args.startswith('"') and args.endswith('"') else args
            names = [part.strip() for part in signature.replace(r'\-', '-').split(',')]

        if names and all(OPTION.fullmatch(name) for name in names):
            flags.update(dict.fromkeys(names))
        tag_pending = macro == '.TP'
    return flags


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--section', default='OPTIONS', help='manual heading to scan (default: OPTIONS)')
    parser.add_argument('command', help='literal command name for the generated rules')
    parser.add_argument('source', type=Path, help='local, uncompressed UTF-8 man-page source')
    args = parser.parse_args()
    if not COMMAND.fullmatch(args.command):
        parser.error('expected a literal completion command name of at most 64 ASCII characters')
    try:
        flags = extract_flags(read_source(args.source), args.section)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    if not flags:
        parser.error(f'no supported flag declarations found in the {args.section!r} section')
    if len(flags) > 128:
        parser.error('more than 128 flag rules; select a smaller source excerpt')
    # Both substitutions are restricted to ASCII option/command spellings.
    for flag in flags:
        print(f'[[completion_rules]]\ncommand = "{args.command}"\noption = "{flag}"'
              '\ndescription = "From manual options"\n')


if __name__ == '__main__':
    main()
