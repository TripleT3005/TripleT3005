import contextlib
import io
import os
import stat
import sys
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import archive

# Helpers
FILES = {
    "target/release/app": "binary",
    "lang/en.lang": "en",
    "lang/de.lang": "de",
    "LICENSE": "license",
    "README.md": "readme",
}


def make_tree(directory):
    for relative, text in FILES.items():
        path = Path(directory, relative)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def run_main(arguments):
    output = io.StringIO()
    with contextlib.redirect_stdout(output), mock.patch.dict(os.environ, {"GITHUB_OUTPUT": ""}):
        code = archive.main(arguments)
    return code, output.getvalue()


# Entries
class EntryTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.base = Path(self.directory.name)
        make_tree(self.base)

    def destinations(self, lines):
        return [str(destination) for destination, _ in archive.collect(lines, self.base)]

    def test_places_files_folders_and_globs(self):
        lines = ["target/release/app=App", "lang", "LICENSE", "*.md=docs/"]
        self.assertEqual(self.destinations(lines), ["App", "LICENSE", "docs/README.md", "lang/de.lang", "lang/en.lang"])

    def test_renames_and_moves_into_folders(self):
        self.assertEqual(self.destinations(["lang/en.lang=texts/", "LICENSE=LICENSE.txt"]), ["LICENSE.txt", "texts/en.lang"])

    def test_reports_missing_sources_and_empty_globs(self):
        for line, message in [("missing.txt", "missing.txt does not exist"), ("*.exe", r"no file matches \*.exe")]:
            with self.subTest(line=line), self.assertRaisesRegex(archive.ArchiveError, message):
                archive.collect([line], self.base)

    def test_rejects_targets_outside_the_archive(self):
        for line in ["LICENSE=../LICENSE", "LICENSE=/LICENSE"]:
            with self.subTest(line=line), self.assertRaisesRegex(archive.ArchiveError, "inside the archive"):
                archive.parse_entry(line)

    def test_rejects_two_sources_for_one_target(self):
        with self.assertRaisesRegex(archive.ArchiveError, "both"):
            archive.collect(["LICENSE=README.md", "README.md"], self.base)

    def test_rejects_empty_list(self):
        with self.assertRaisesRegex(archive.ArchiveError, "no files"):
            archive.collect(["", " "], self.base)


# Archives
class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.base = Path(self.directory.name)
        make_tree(self.base)
        self.output = self.base / "dist"

    def pack(self, archive_format, *extra):
        arguments = ["--name", "App-1.0.0", "--base", str(self.base), "--output", str(self.output), "--format", archive_format]
        arguments += ["--file", "target/release/app", "--file", "lang", "--file", "LICENSE", *extra]
        return run_main(arguments)

    def test_packs_zip_with_top_folder(self):
        code, output = self.pack("zip", "--require", "lang/en.lang", "--require", "app")
        self.assertEqual(code, 0, output)
        with zipfile.ZipFile(self.output / "App-1.0.0.zip") as handle:
            self.assertEqual(sorted(handle.namelist()), ["App-1.0.0/LICENSE", "App-1.0.0/app", "App-1.0.0/lang/de.lang", "App-1.0.0/lang/en.lang"])
            self.assertEqual(handle.read("App-1.0.0/lang/de.lang"), b"de")

    def test_packs_tar_without_owner(self):
        code, output = self.pack("tar.gz", "--require", "LICENSE")
        self.assertEqual(code, 0, output)
        with tarfile.open(self.output / "App-1.0.0.tar.gz") as handle:
            members = handle.getmembers()
        self.assertEqual(sorted(member.name for member in members), ["App-1.0.0/LICENSE", "App-1.0.0/app", "App-1.0.0/lang/de.lang", "App-1.0.0/lang/en.lang"])
        self.assertTrue(all(member.uid == 0 and member.uname == "" for member in members))

    @unittest.skipIf(sys.platform == "win32", "Windows has no executable bit")
    def test_keeps_executable_bit(self):
        binary = self.base / "target/release/app"
        binary.chmod(binary.stat().st_mode | stat.S_IXUSR)
        for archive_format in archive.FORMATS:
            with self.subTest(archive_format=archive_format):
                self.assertEqual(self.pack(archive_format)[0], 0)
                if archive_format == "zip":
                    with zipfile.ZipFile(self.output / "App-1.0.0.zip") as handle:
                        mode = handle.getinfo("App-1.0.0/app").external_attr >> 16
                else:
                    with tarfile.open(self.output / "App-1.0.0.tar.gz") as handle:
                        mode = handle.getmember("App-1.0.0/app").mode
                self.assertTrue(mode & stat.S_IXUSR)

    def test_fails_for_missing_required_file(self):
        code, output = self.pack("zip", "--require", "README.md", "--require", "lang/fr.lang")
        self.assertEqual(code, 1)
        self.assertIn("does not contain README.md, lang/fr.lang", output)

    def test_rejects_name_with_folder(self):
        code, output = run_main(["--name", "dist/App", "--base", str(self.base), "--file", "LICENSE"])
        self.assertEqual(code, 1)
        self.assertIn("must not contain a folder", output)

    def test_writes_archive_output(self):
        github_output = self.base / "github-output.txt"
        arguments = ["--name", "App", "--base", str(self.base), "--output", str(self.output), "--format", "zip", "--file", "LICENSE"]
        with contextlib.redirect_stdout(io.StringIO()), mock.patch.dict(os.environ, {"GITHUB_OUTPUT": str(github_output)}):
            self.assertEqual(archive.main(arguments), 0)
        self.assertEqual(github_output.read_text(encoding="utf-8"), f"archive={(self.output / 'App.zip').as_posix()}\n")

    def test_chooses_format_by_platform(self):
        self.assertEqual(archive.default_format(), "zip" if sys.platform == "win32" else "tar.gz")


if __name__ == "__main__":
    unittest.main()
