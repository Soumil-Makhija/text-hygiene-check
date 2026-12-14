import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from text_hygiene_check.cli import main


class CliTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def write(self, name, data=b'clean\n'):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def run_json(self, *args):
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream):
            status = main(['--format', 'json', *map(str, args)])
        return status, json.loads(stream.getvalue())

    def test_recursive_discovery_checks_text_and_skips_dependencies_and_binary_extensions(self):
        self.write('docs/ok.md')
        self.write('src/file.py')
        self.write('node_modules/ignored.js', b'bad  ')
        self.write('.git/ignored.txt', b'bad  ')
        self.write('src/package.egg-info/SOURCES.txt', b'generated metadata without a newline')
        self.write('photo.png', b'\x00\xff')
        status, report = self.run_json(self.root)
        self.assertEqual(status, 0)
        self.assertEqual(report['files_checked'], 2)
        self.assertEqual(report['files_skipped'], 1)

    def test_explicit_file_with_unknown_extension_is_checked(self):
        path = self.write('config.custom', b'bad \n')
        status, report = self.run_json(path)
        self.assertEqual(status, 1)
        self.assertEqual(report['issues'][0]['code'], 'trailing_whitespace')

    def test_missing_file_is_operational_error(self):
        status, report = self.run_json(self.root / 'missing.txt')
        self.assertEqual(status, 2)
        self.assertEqual(report['status'], 'error')

    def test_empty_or_unsupported_directory_is_not_a_clean_scan(self):
        for add_unknown in (False, True):
            with self.subTest(add_unknown=add_unknown):
                if add_unknown:
                    self.write('unknown.bin')
                status, report = self.run_json(self.root)
                self.assertEqual(status, 2)
                self.assertEqual(report['issues'][0]['code'], 'no_sources')

    def test_hidden_diagnostics_preserve_status_and_count(self):
        path = self.write('bad.txt', b'bad  ')
        status, report = self.run_json('--max-issues', '0', path)
        self.assertEqual(status, 1)
        self.assertEqual(report['issue_count'], 2)
        self.assertEqual(report['issues'], [])
        self.assertTrue(report['truncated'])

    def test_overlapping_input_paths_count_once_and_findings_are_stable(self):
        second = self.write('z.txt', b'bad \n')
        first = self.write('a.txt', b'bad \n')
        status, report = self.run_json(self.root, second, first)
        self.assertEqual(status, 1)
        self.assertEqual(report['files_checked'], 2)
        self.assertEqual([Path(i['path']).name for i in report['issues']], ['a.txt', 'z.txt'])
        self.assertEqual(self.run_json(self.root, second, first), (status, report))

    def test_discovery_error_takes_precedence_and_preserves_file_findings(self):
        path = self.write('bad.txt', b'bad \n')

        def walk(directory, *, followlinks, onerror):
            onerror(PermissionError(13, 'permission denied', str(self.root / 'blocked')))
            yield str(self.root), [], [path.name]

        with patch('text_hygiene_check.cli.os.walk', walk):
            status, report = self.run_json(self.root)
        self.assertEqual(status, 2)
        self.assertEqual({i['code'] for i in report['issues']}, {'trailing_whitespace', 'discovery_error'})

    def test_recursive_symlink_files_and_directories_are_skipped(self):
        self.write('good.txt')
        try:
            (self.root / 'alias.txt').symlink_to(self.root / 'good.txt')
            (self.root / 'loop').symlink_to(self.root, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest('symlinks unavailable')
        status, report = self.run_json(self.root)
        self.assertEqual(status, 0)
        self.assertEqual(report['files_checked'], 1)
        self.assertEqual(report['files_skipped'], 1)
        self.assertEqual(self.run_json(self.root / 'alias.txt')[0], 2)

    def test_text_output_escapes_filename_controls_and_omits_file_contents(self):
        path = self.write('ordinary.txt', b'private-content \n')
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            status = main([str(path)])
        self.assertEqual(status, 1)
        self.assertIn(':1: trailing_whitespace:', output.getvalue())
        self.assertNotIn('private-content', output.getvalue())

    def test_output_failure_returns_operational_error(self):
        path = self.write('good.txt')

        class ClosedPipe(io.StringIO):
            def write(self, value):
                raise BrokenPipeError()

        with contextlib.redirect_stdout(ClosedPipe()):
            self.assertEqual(main([str(path)]), 2)


if __name__ == '__main__':
    unittest.main()
