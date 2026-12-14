"""Inspect text a chunk at a time without retaining line contents."""
from __future__ import annotations

import codecs
import os
import stat
from pathlib import Path
from typing import Iterable

CHUNK_BYTES = 65536


def check_paths(paths: Iterable[Path], *, max_issues: int = 100) -> dict:
    """Check explicit regular files; never write files or retain their contents."""
    if isinstance(max_issues, bool) or not isinstance(max_issues, int) or max_issues < 0:
        raise ValueError('max_issues must be a nonnegative integer')
    report = {'schema_version': 1, 'status': 'ok', 'files_checked': 0, 'bytes_checked': 0,
              'issue_count': 0, 'issues': [], 'truncated': False}

    def issue(path: Path, line: int, code: str, message: str, *, error: bool = False) -> None:
        report['issue_count'] += 1
        if len(report['issues']) < max_issues:
            report['issues'].append({'path': str(path), 'line': line, 'code': code, 'message': message})
        if error:
            report['status'] = 'error'
        elif report['status'] == 'ok':
            report['status'] = 'broken'

    seen = set()
    for provided in paths:
        path = Path(os.path.abspath(provided))
        key = os.path.normcase(str(path))
        if key in seen:
            continue
        seen.add(key)
        descriptor = None
        try:
            if not stat.S_ISREG(path.lstat().st_mode):
                raise ValueError('Input must be a regular file; symlinks are not accepted')
            # Nonblocking open and a second type check protect against a path
            # changing into a FIFO between lstat and open on supporting systems.
            flags = os.O_RDONLY | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NONBLOCK', 0) | getattr(os, 'O_NOFOLLOW', 0)
            descriptor = os.open(path, flags)
            before = os.fstat(descriptor)
            if not stat.S_ISREG(before.st_mode):
                raise ValueError('Input changed into a nonregular file')
            with os.fdopen(descriptor, 'rb') as source:
                descriptor = None
                report['files_checked'] += 1
                line = 1
                last_content = None
                pending_cr = False
                endings = set()
                mixed_reported = False
                nul_reported = False
                decoder = codecs.getincrementaldecoder('utf-8')()
                first_chunk = True

                def finish_line(ending: str) -> None:
                    nonlocal line, last_content, mixed_reported
                    if last_content in (32, 9):
                        issue(path, line, 'trailing_whitespace', 'Line ends with a space or tab')
                    endings.add(ending)
                    if len(endings) > 1 and not mixed_reported:
                        issue(path, line, 'mixed_endings', 'File mixes LF, CRLF or CR line endings')
                        mixed_reported = True
                    line += 1
                    last_content = None

                while chunk := source.read(CHUNK_BYTES):
                    report['bytes_checked'] += len(chunk)
                    if first_chunk and chunk.startswith(codecs.BOM_UTF8):
                        issue(path, 1, 'utf8_bom', 'File begins with a UTF-8 byte order mark')
                    first_chunk = False
                    if decoder is not None:
                        try:
                            decoder.decode(chunk, final=False)
                        except UnicodeError:
                            issue(path, 0, 'invalid_utf8', 'File is not valid UTF-8')
                            decoder = None
                    for byte in chunk:
                        if pending_cr:
                            finish_line('crlf' if byte == 10 else 'cr')
                            pending_cr = False
                            if byte == 10:
                                continue
                        if byte == 13:
                            pending_cr = True
                        elif byte == 10:
                            finish_line('lf')
                        else:
                            last_content = byte
                            if byte == 0 and not nul_reported:
                                issue(path, line, 'nul_byte', 'File contains a NUL byte and may be binary')
                                nul_reported = True
                if decoder is not None:
                    try:
                        decoder.decode(b'', final=True)
                    except UnicodeError:
                        issue(path, 0, 'invalid_utf8', 'File ends with an incomplete UTF-8 sequence')
                if pending_cr:
                    finish_line('cr')
                elif last_content is not None:
                    if last_content in (32, 9):
                        issue(path, line, 'trailing_whitespace', 'Line ends with a space or tab')
                    issue(path, line, 'missing_final_newline', 'Nonempty file has no final line ending')
                after = os.fstat(source.fileno())
                if (before.st_size, before.st_mtime_ns, before.st_ino, before.st_dev) != (
                        after.st_size, after.st_mtime_ns, after.st_ino, after.st_dev):
                    issue(path, 0, 'input_error', 'File changed during the scan', error=True)
        except (OSError, ValueError) as error:
            message = str(error) if isinstance(error, ValueError) else f'Cannot read regular file ({type(error).__name__})'
            issue(path, 0, 'input_error', message, error=True)
        finally:
            if descriptor is not None:
                os.close(descriptor)
    report['truncated'] = report['issue_count'] > len(report['issues'])
    return report
