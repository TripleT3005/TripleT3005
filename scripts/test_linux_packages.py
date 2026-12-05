import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import linux_packages as packages

# Helpers
OBJDUMP = """
0000000000000000      DF *UND*  0000000000000000 (GLIBC_2.2.5) free
0000000000000000      DF *UND*  0000000000000000 (GLIBC_2.34) __libc_start_main
0000000000000000      DF *UND*  0000000000000000 (GLIBC_2.9) pipe2
0000000000000000  w   D  *UND*  0000000000000000  Base        __gmon_start__
"""


# Values
class ValueTests(unittest.TestCase):
    def test_pre_releases_sort_before_the_release(self):
        self.assertEqual(packages.package_version("1.2.0-beta.1"), "1.2.0~beta.1")
        self.assertEqual(packages.package_version("1.2.0"), "1.2.0")

    def test_parses_replacements(self):
        pairs = packages.parse_pairs(["APP_URL=https://example.invalid/a=b", "", " NAME = x"])
        self.assertEqual(pairs, {"APP_URL": "https://example.invalid/a=b", "NAME": " x"})
        with self.assertRaises(packages.PackageError):
            packages.parse_pairs(["missing separator"])
        with self.assertRaises(packages.PackageError):
            packages.parse_pairs(["=value"])

    def test_fills_every_placeholder(self):
        template = "Version: APP_VERSION\nHomepage: APP_URL\nDepends: LINKED_LIBRARIES\n"
        filled = packages.fill(template, {"APP_VERSION": "1.0~rc.1", "APP_URL": "u", "LINKED_LIBRARIES": "libc6"})
        self.assertEqual(filled, "Version: 1.0~rc.1\nHomepage: u\nDepends: libc6\n")

    def test_compares_versions_numerically(self):
        self.assertTrue(packages.is_newer("2.36", "2.35"))
        self.assertTrue(packages.is_newer("2.100", "2.35"))
        self.assertFalse(packages.is_newer("2.9", "2.35"))
        self.assertFalse(packages.is_newer("2.35", "2.35"))

    def test_finds_the_newest_glibc_symbol(self):
        self.assertEqual(packages.newest_glibc(OBJDUMP), "2.34")
        self.assertEqual(packages.newest_glibc("libc.so.6(GLIBC_2.28)(64bit)\nrtld(GNU_HASH)"), "2.28")
        self.assertIsNone(packages.newest_glibc("no symbols"))

    def test_reads_the_libc6_dependency(self):
        self.assertEqual(packages.libc6_minimum("libc6 (>= 2.34), libgcc-s1 (>= 4.2)"), "2.34")
        self.assertIsNone(packages.libc6_minimum("libgcc-s1 (>= 4.2)"))


# Files
class FileTests(unittest.TestCase):
    def test_finds_elf_files_only(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "usr/bin").mkdir(parents=True)
            (root / "usr/bin/app").write_bytes(packages.ELF_MAGIC + b"rest")
            (root / "usr/bin/script").write_text("#!/bin/sh\n", encoding="utf-8")
            (root / "usr/share").mkdir()
            (root / "usr/share/empty").write_bytes(b"")
            self.assertEqual(packages.elf_files(root), [root / "usr/bin/app"])

    def test_reports_a_missing_stage(self):
        with tempfile.TemporaryDirectory() as directory:
            code = packages.main(
                ["--name", "x", "--version", "1.0.0", "--stage", str(Path(directory, "missing")),
                 "--control", "c", "--spec", "s", "--output", directory]
            )
        self.assertEqual(code, 1)

    def test_passes_absolute_binary_paths_to_dpkg_shlibdeps(self):
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, "root/usr/bin").mkdir(parents=True)
            seen = []

            def record(name, binaries):
                seen.extend(binaries)
                raise packages.PackageError("stop")

            previous = os.getcwd()
            os.chdir(directory)
            try:
                with mock.patch.object(packages, "linked_libraries", record):
                    code = packages.main(
                        ["--name", "x", "--version", "1.0.0", "--stage", "root", "--linked", "usr/bin/x",
                         "--control", "c", "--spec", "s", "--output", "dist"]
                    )
            finally:
                os.chdir(previous)
        self.assertEqual(code, 1)
        self.assertEqual(len(seen), 1)
        self.assertTrue(seen[0].is_absolute(), seen[0])


# Contents
class ContentTests(unittest.TestCase):
    def check(self, rpm_files, rpm_licenses, deb_files=None, version="1.0.0", requires="libc.so.6()(64bit)"):
        answers = {
            ("dpkg-deb", "--field"): version + "\n",
            ("rpm", "-qp", "--queryformat"): version,
            ("rpm", "-qp", "-l"): "\n".join(rpm_files) + "\n",
            ("rpm", "-qp", "-L"): "\n".join(rpm_licenses) + "\n",
            ("rpm", "-qp", "-R"): requires + "\n",
        }

        def answer(command, **options):
            return next(text for prefix, text in answers.items() if tuple(command[: len(prefix)]) == prefix)

        contents = set(rpm_files if deb_files is None else deb_files)
        with mock.patch.object(packages, "run", answer), mock.patch.object(packages, "deb_contents", lambda deb: contents):
            return packages.content_problems(
                "app.deb", "app.rpm", "1.0.0", ["usr/bin/app"], ["/usr/share/doc/app/LICENSE"], ["libc.so.6"]
            )

    def test_normalizes_installed_paths(self):
        self.assertEqual(packages.absolute("./usr/bin/app"), "/usr/bin/app")
        self.assertEqual(packages.absolute("usr/bin/app"), "/usr/bin/app")
        self.assertEqual(packages.absolute("/usr/share/.hidden"), "/usr/share/.hidden")

    def test_accepts_complete_packages(self):
        files = ["/usr/bin/app", "/usr/share/doc/app/LICENSE"]
        self.assertEqual(self.check(files, ["/usr/share/doc/app/LICENSE"]), [])

    def test_reports_license_without_license_flag(self):
        files = ["/usr/bin/app", "/usr/share/doc/app/LICENSE"]
        self.assertEqual(self.check(files, []), ["the .rpm does not mark /usr/share/doc/app/LICENSE as %license"])

    def test_reports_missing_files_per_package(self):
        problems = self.check(["/usr/bin/app"], [], deb_files=["/usr/share/doc/app/LICENSE"])
        self.assertIn("the .deb does not contain /usr/bin/app", problems)
        self.assertIn("the .rpm does not contain /usr/share/doc/app/LICENSE", problems)
        self.assertNotIn("the .rpm does not mark /usr/share/doc/app/LICENSE as %license", problems)

    def test_reports_wrong_version_and_missing_requirement(self):
        files = ["/usr/bin/app", "/usr/share/doc/app/LICENSE"]
        problems = self.check(files, ["/usr/share/doc/app/LICENSE"], version="0.9.0", requires="libm.so.6()(64bit)")
        self.assertEqual(
            problems,
            [
                "the .deb has the version 0.9.0, expected 1.0.0",
                "the .rpm has the version 0.9.0, expected 1.0.0",
                "the .rpm does not require libc.so.6",
            ],
        )


if __name__ == "__main__":
    unittest.main()
