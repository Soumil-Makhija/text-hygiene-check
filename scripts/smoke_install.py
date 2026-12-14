"""Check installed entry points outside the checkout using synthetic inputs."""
import hashlib
import json
import os
import subprocess
import sys
import sysconfig
import tempfile
from pathlib import Path

from text_hygiene_check import __version__, core

repo = Path(__file__).resolve().parents[1]
assert __version__ == '0.1.0'
assert Path(core.__file__).read_bytes() == (repo / 'src/text_hygiene_check/core.py').read_bytes()
console = Path(sysconfig.get_path('scripts')) / ('text-hygiene-check.exe' if os.name == 'nt' else 'text-hygiene-check')
launchers = [[str(console)], [sys.executable, '-I', '-m', 'text_hygiene_check']]
checks = 0
with tempfile.TemporaryDirectory() as directory:
    root = Path(directory)
    clean = root / 'clean.txt'
    broken = root / 'broken.txt'
    invalid = root / 'invalid.txt'
    clean.write_bytes('Synthetic café\r\nAnother line\r\n'.encode())
    broken.write_bytes(b'Trailing spaces  \r\nMixed endings\nNo final newline')
    invalid.write_bytes(b'\xff\n')
    paths = [clean, broken, invalid]

    def snapshot():
        return {str(path): (hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns) for path in paths}

    before = snapshot()
    for launcher in launchers:
        cases = [([str(clean)], 0, 0), ([str(broken)], 1, 3),
                 ([str(invalid)], 1, 1), ([str(root / 'missing.txt')], 2, 1),
                 (['--max-issues', '0', str(broken)], 1, 3),
                 ([str(broken), str(root / 'missing.txt')], 2, 4)]
        for args, expected_exit, expected_count in cases:
            result = subprocess.run([*launcher, '--format', 'json', *args], cwd=root,
                                    capture_output=True, text=True, timeout=10)
            assert result.returncode == expected_exit, (result.stdout, result.stderr)
            report = json.loads(result.stdout)
            assert report['schema_version'] == 1 and report['issue_count'] == expected_count, report
            if '--max-issues' in args:
                assert report['truncated'] and report['issues'] == [], report
            checks += 1
    assert before == snapshot(), 'Input bytes or modification times changed'
print(json.dumps({'installed_cases': checks, 'outside_checkout': True,
                  'installed_source_matches_checkout': True, 'inputs_unchanged': True}))
