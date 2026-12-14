# Text Hygiene Check

Find trailing whitespace, mixed line endings, missing final newlines and invalid UTF-8 before committing text files. This dependency-free Python CLI streams file contents without changing inputs or making network requests.

Requires Python 3.11 or newer.

```sh
python -m pip install .
text-hygiene-check README.md src/
text-hygiene-check --format json --max-issues 10 docs/
```

Run from a checkout without installation:

```sh
PYTHONPATH=src python -m text_hygiene_check README.md
PYTHONPATH=src python -m unittest discover -s tests -v
```

## Checks

- ASCII spaces or tabs immediately before a line ending or end of file.
- Mixed LF, CRLF or standalone CR endings, reported once at the first different ending.
- Nonempty files without a final line ending. Empty files pass.
- A UTF-8 byte order mark at the start of a file.
- Invalid or incomplete UTF-8, reported once per file without echoing content.
- NUL bytes, reported once per file as possible binary input.

Uniform LF, CRLF and CR endings all pass. The scanner preserves source line numbers, including across chunks. Encoding findings use line `0` because a byte sequence can span chunk boundaries.

Explicit file paths are checked regardless of their extension. Directories are scanned recursively for common text extensions and names; dependency/build directories and symlinks are skipped. Explicit symlink files, directories passed to the API, missing files and nonregular files are operational errors. Repeated source paths count once.

## Reports and exit codes

Text diagnostics identify the filename, line and issue code. `--format json` returns the same counts and diagnostic objects. `--max-issues` defaults to 100 and limits retained diagnostics while preserving the total count and exit status. Zero hides diagnostics without suppressing failure.

| Exit | Meaning |
| --- | --- |
| `0` | All checked text files passed. |
| `1` | Text hygiene findings. |
| `2` | Input, discovery, reading or output error. |

Operational errors take precedence over findings. Files are processed in a stable order. Contents are read in 64 KiB chunks, and arbitrarily long lines do not require a line-sized buffer. The limit covers retained diagnostics and chunk contents; discovered paths, total bytes and scan duration are not capped. Scans are not atomic snapshots; a detected size or modification-time change is an operational error.

## Scope

This is an inspection tool: it does not rewrite files, enforce an indentation style, parse source languages, or load `.gitignore`/`.editorconfig` rules. Markdown hard-break spaces are reported as trailing whitespace too. Directory discovery uses the extension/name allowlist in `cli.py`; explicitly pass other text files when needed.

The scanner reports metadata and diagnostic codes without including source lines. Filesystem access follows normal OS path semantics; this utility is not a filesystem sandbox.

[MIT license](LICENSE).
