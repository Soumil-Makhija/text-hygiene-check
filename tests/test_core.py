from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from text_hygiene_check.core import check_paths


class TextHygieneTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()

    def write(self, name: str, content: bytes) -> Path:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return path

    def codes(self, report):
        return [issue["code"] for issue in report["issues"]]

    def test_uniform_line_endings_and_empty_files_are_clean(self):
        for index, content in enumerate((b"", b"\n", b"a\nb\n", b"a\r\nb\r\n", b"a\rb\r")):
            with self.subTest(content=content):
                source = self.write(f"clean-{index}.txt", content)
                result = check_paths([source])
                self.assertEqual(result["status"], "ok")
                self.assertEqual(result["files_checked"], 1)
                self.assertEqual(result["bytes_checked"], len(content))
                self.assertEqual(result["issue_count"], 0)
                self.assertEqual(result["issues"], [])
                self.assertFalse(result["truncated"])

    def test_valid_utf8_and_non_ascii_whitespace_are_clean(self):
        source = self.write("unicode.txt", "café 日本語\u00a0\n\tindented text\n".encode())
        result = check_paths([source])
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["bytes_checked"], source.stat().st_size)

    def test_ascii_trailing_whitespace_reports_each_line(self):
        source = self.write("trailing.txt", b"one \ntwo\t\r\nthree \t\rfour \t")
        result = check_paths([source])
        self.assertEqual(result["status"], "broken")
        trailing = [issue for issue in result["issues"] if issue["code"] == "trailing_whitespace"]
        self.assertEqual([issue["line"] for issue in trailing], [1, 2, 3, 4])
        self.assertTrue(all(issue["path"] == str(source) for issue in trailing))

    def test_whitespace_only_line_is_reported(self):
        source = self.write("blank.txt", b"\t \nnormal\n")
        result = check_paths([source])
        self.assertEqual(result["status"], "broken")
        self.assertEqual(self.codes(result), ["trailing_whitespace"])
        self.assertEqual(result["issues"][0]["line"], 1)

    def test_missing_final_newline_uses_final_content_line(self):
        source = self.write("unfinished.txt", b"one\r\ntwo\r\nlast")
        result = check_paths([source])
        self.assertEqual(result["status"], "broken")
        self.assertEqual(self.codes(result), ["missing_final_newline"])
        self.assertEqual(result["issues"][0]["line"], 3)

    def test_final_carriage_return_is_a_complete_newline(self):
        source = self.write("carriage.txt", b"complete\r")
        self.assertEqual(check_paths([source])["status"], "ok")

    def test_mixed_endings_report_once_at_first_different_delimiter(self):
        for index, content in enumerate((b"one\ntwo\r\nthree\rfour\n", b"one\r\ntwo\nthree\r", b"one\rtwo\nthree\r\n")):
            with self.subTest(content=content):
                source = self.write(f"mixed-{index}.txt", content)
                result = check_paths([source])
                self.assertEqual(result["status"], "broken")
                self.assertEqual(self.codes(result), ["mixed_endings"])
                self.assertEqual(result["issues"][0]["line"], 2)

    def test_ending_policy_is_per_file(self):
        first = self.write("lf.txt", b"one\ntwo\n")
        second = self.write("crlf.txt", b"one\r\ntwo\r\n")
        result = check_paths([first, second])
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["files_checked"], 2)

    def test_utf8_bom_is_reported_on_line_one(self):
        content = b"\xef\xbb\xbfvalid text\n"
        source = self.write("bom.txt", content)
        result = check_paths([source])
        self.assertEqual(result["status"], "broken")
        self.assertEqual(self.codes(result), ["utf8_bom"])
        self.assertEqual(result["issues"][0]["line"], 1)
        self.assertEqual(result["bytes_checked"], len(content))

    def test_interior_bom_character_is_not_a_file_bom(self):
        source = self.write("interior.txt", "word\ufeffword\n".encode())
        self.assertEqual(check_paths([source])["status"], "ok")

    def test_invalid_utf8_is_reported_once_without_content_echo(self):
        content = b"private-sentinel-42\xff\nmore\xfe\n"
        source = self.write("invalid.txt", content)
        result = check_paths([source])
        self.assertEqual(result["status"], "broken")
        self.assertEqual(self.codes(result), ["invalid_utf8"])
        self.assertEqual(result["bytes_checked"], len(content))
        self.assertNotIn("private-sentinel-42", json.dumps(result))

    def test_truncated_utf8_sequence_at_eof_is_invalid(self):
        source = self.write("truncated.txt", b"word\n\xe2\x82")
        result = check_paths([source])
        self.assertEqual(result["status"], "broken")
        self.assertEqual(self.codes(result).count("invalid_utf8"), 1)

    def test_nul_byte_is_reported_once(self):
        source = self.write("nul.txt", b"a\x00b\nc\x00d\n")
        result = check_paths([source])
        self.assertEqual(result["status"], "broken")
        self.assertEqual(self.codes(result), ["nul_byte"])

    def test_utf8_sequence_split_across_chunk_boundary_remains_valid(self):
        content = b"x" * 65535 + "€".encode() + b"\n"
        source = self.write("split-utf8.txt", content)
        result = check_paths([source])
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["bytes_checked"], len(content))

    def test_crlf_split_across_chunk_boundary_remains_one_delimiter(self):
        content = b"header\r\n" + b"x" * (65535 - len(b"header\r\n")) + b"\r\n"
        source = self.write("split-crlf.txt", content)
        result = check_paths([source])
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["bytes_checked"], len(content))

    def test_trailing_space_at_chunk_boundary_is_not_lost(self):
        source = self.write("split-space.txt", b"x" * 65535 + b" \n")
        result = check_paths([source])
        self.assertEqual(result["status"], "broken")
        self.assertEqual(self.codes(result), ["trailing_whitespace"])
        self.assertEqual(result["issues"][0]["line"], 1)

    def test_long_line_is_streamed_and_reports_once(self):
        content = b"x" * (3 * 65536 + 7) + b" \t\n"
        source = self.write("long.txt", content)
        result = check_paths([source])
        self.assertEqual(result["status"], "broken")
        self.assertEqual(result["files_checked"], 1)
        self.assertEqual(result["bytes_checked"], len(content))
        self.assertEqual(self.codes(result), ["trailing_whitespace"])
        self.assertEqual(result["issues"][0]["line"], 1)

    def test_duplicate_sources_are_counted_once(self):
        source = self.write("once.txt", b"one \n")
        result = check_paths(iter([source, source, source.absolute()]))
        self.assertEqual(result["files_checked"], 1)
        self.assertEqual(result["bytes_checked"], 5)
        self.assertEqual(result["issue_count"], 1)

    def test_retained_issue_cap_preserves_total_count(self):
        source = self.write("many.txt", b"a \nb\t\nc ")
        result = check_paths([source], max_issues=1)
        self.assertEqual(result["status"], "broken")
        self.assertEqual(result["issue_count"], 4)
        self.assertEqual(len(result["issues"]), 1)
        self.assertTrue(result["truncated"])

    def test_zero_issue_cap_still_reports_failure(self):
        source = self.write("hidden.txt", b"unfinished")
        result = check_paths([source], max_issues=0)
        self.assertEqual(result["status"], "broken")
        self.assertEqual(result["issue_count"], 1)
        self.assertEqual(result["issues"], [])
        self.assertTrue(result["truncated"])

    def test_invalid_issue_caps_are_rejected(self):
        source = self.write("clean.txt", b"clean\n")
        for cap in (-1, True, False, 1.5, "1", None):
            with self.subTest(cap=cap), self.assertRaises((TypeError, ValueError)):
                check_paths([source], max_issues=cap)

    def test_missing_source_is_input_error_on_line_zero(self):
        source = self.root / "missing.txt"
        result = check_paths([source])
        self.assertEqual(result["status"], "error")
        self.assertEqual(result["files_checked"], 0)
        self.assertEqual(result["bytes_checked"], 0)
        self.assertEqual(self.codes(result), ["input_error"])
        self.assertEqual(result["issues"][0]["line"], 0)

    def test_directory_is_rejected_as_input(self):
        result = check_paths([self.root])
        self.assertEqual(result["status"], "error")
        self.assertEqual(self.codes(result), ["input_error"])

    def test_input_error_takes_precedence_with_capped_diagnostics(self):
        source = self.write("broken.txt", b"unfinished")
        result = check_paths([source, self.root / "missing.txt"], max_issues=1)
        self.assertEqual(result["status"], "error")
        self.assertEqual(result["files_checked"], 1)
        self.assertEqual(result["bytes_checked"], len(b"unfinished"))
        self.assertEqual(result["issue_count"], 2)
        self.assertEqual(len(result["issues"]), 1)
        self.assertTrue(result["truncated"])

    def test_symlink_is_rejected_instead_of_read(self):
        target = self.write("target.txt", b"clean\n")
        link = self.root / "link.txt"
        try:
            link.symlink_to(target)
        except (OSError, NotImplementedError):
            self.skipTest("symlink creation unavailable")
        result = check_paths([link])
        self.assertEqual(result["status"], "error")
        self.assertEqual(result["files_checked"], 0)
        self.assertEqual(self.codes(result), ["input_error"])

    def test_broken_symlink_is_input_error(self):
        link = self.root / "broken-link.txt"
        try:
            link.symlink_to(self.root / "absent.txt")
        except (OSError, NotImplementedError):
            self.skipTest("symlink creation unavailable")
        result = check_paths([link])
        self.assertEqual(result["status"], "error")
        self.assertEqual(self.codes(result), ["input_error"])

    @unittest.skipUnless(hasattr(os, "mkfifo"), "named pipes unavailable")
    def test_fifo_is_rejected_without_blocking(self):
        fifo = self.root / "pipe"
        os.mkfifo(fifo)
        project_root = Path(__file__).resolve().parents[1]
        environment = dict(os.environ)
        environment["PYTHONPATH"] = str(project_root / "src")
        script = (
            "import json, sys; from pathlib import Path; "
            "from text_hygiene_check.core import check_paths; "
            "print(json.dumps(check_paths([Path(sys.argv[1])])))"
        )
        completed = subprocess.run(
            [sys.executable, "-c", script, str(fifo)],
            capture_output=True, text=True, timeout=5, check=True, env=environment,
        )
        result = json.loads(completed.stdout)
        self.assertEqual(result["status"], "error")
        self.assertEqual(result["files_checked"], 0)
        self.assertEqual(self.codes(result), ["input_error"])

    def test_scan_preserves_input_bytes_and_modification_times(self):
        first = self.write("clean.txt", "café\n".encode())
        second = self.write("broken.txt", b"trailing \nno final newline")
        sources = [first, second]
        before = {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in sources}
        result = check_paths(sources)
        self.assertEqual(result["files_checked"], 2)
        self.assertEqual(result["status"], "broken")
        self.assertEqual(before, {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in sources})


if __name__ == "__main__":
    unittest.main()
