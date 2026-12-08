#!/usr/bin/env python3
"""Conservative source check for forbidden Lean constructs."""
from __future__ import annotations

import argparse
import os
import re
from pathlib import Path

FORBIDDEN = re.compile(r"(?<![\w'])\b(?:sorry|admit|native_decide|axiom|unsafe|implemented_by)\b(?![\w'])", re.IGNORECASE)


def erase_comments_and_strings(text: str) -> str:
    """Erase nested Lean comments and strings without joining adjacent tokens."""
    out = list(text)
    i, depth = 0, 0
    while i < len(text):
        if depth:
            if text.startswith('/-', i):
                out[i:i+2] = '  '; depth += 1; i += 2
            elif text.startswith('-/', i):
                out[i:i+2] = '  '; depth -= 1; i += 2
            else:
                if text[i] != '\n': out[i] = ' '
                i += 1
        elif text.startswith('--', i):
            end = text.find('\n', i)
            if end < 0: end = len(text)
            out[i:end] = ' ' * (end-i); i = end
        elif text.startswith('/-', i):
            out[i:i+2] = '  '; depth = 1; i += 2
        elif text[i] == '"':
            out[i] = ' '; i += 1
            while i < len(text):
                c = text[i]; out[i] = ' ' if c != '\n' else '\n'; i += 1
                if c == '\\' and i < len(text): out[i] = ' '; i += 1
                elif c == '"': break
        else: i += 1
    return ''.join(out)


def scan(root: Path) -> list[str]:
    findings = []
    if not root.is_dir(): return [f'Lean directory missing: {root}']
    paths = []
    for directory, dirs, files in os.walk(root):
        dirs[:] = [name for name in dirs if name != '.lake']
        paths.extend(Path(directory) / name for name in files if name.endswith('.lean'))
    for path in sorted(paths):
        try: text = erase_comments_and_strings(path.read_text(encoding='utf-8'))
        except (OSError, UnicodeError) as exc:
            findings.append(f'{path}: {exc}'); continue
        for match in FORBIDDEN.finditer(text):
            findings.append(f'{path}:{text.count(chr(10), 0, match.start())+1}: {match.group()}')
    return findings


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('lean_dir', nargs='?', type=Path, default=Path(__file__).resolve().parents[1] / 'lean')
    args = parser.parse_args()
    findings = scan(args.lean_dir)
    if findings:
        print('\n'.join(findings)); return 1
    print('OK: no forbidden constructs'); return 0


if __name__ == '__main__': raise SystemExit(main())
