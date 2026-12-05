import contextlib
import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import third_party_licenses as licenses

# Helpers
APACHE_TEXT = "Apache License\nVersion 2.0, January 2004\n"
MIT_TEXT = "Copyright (c) Someone\n\nPermission is hereby granted, free of charge, to any person\n"
GPL3_TEXT = "GNU GENERAL PUBLIC LICENSE Version 3, 29 June 2007\n\nEveryone is permitted to copy and distribute verbatim copies\n"
GPL2_TEXT = "GNU GENERAL PUBLIC LICENSE Version 2, June 1991\n\nEveryone is permitted to copy and distribute verbatim copies\n"
LGPL3_TEXT = "GNU LESSER GENERAL PUBLIC LICENSE Version 3, 29 June 2007\n\nThis version of the GNU Lesser General Public License incorporates\n"
AGPL3_TEXT = "GNU AFFERO GENERAL PUBLIC LICENSE Version 3, 19 November 2007\n\nEveryone is permitted to copy and distribute verbatim copies\n"


def make_package(directory, name="example", license_expression="MIT", files=None):
    package_directory = Path(directory) / name
    package_directory.mkdir()
    for file_name, text in (files or {}).items():
        (package_directory / file_name).write_text(text, encoding="utf-8")
    return licenses.Package(
        name=name,
        version="1.0.0",
        license=license_expression,
        repository=f"https://example.com/{name}",
        authors=["Jane Doe <jane@example.com>"],
        directory=package_directory,
    )


# Expressions
class ChooseLicensesTests(unittest.TestCase):
    def test_prefers_mit_from_dual_license(self):
        self.assertEqual(licenses.choose_licenses("MIT OR Apache-2.0"), ["MIT"])
        self.assertEqual(licenses.choose_licenses("Apache-2.0/MIT"), ["MIT"])

    def test_picks_allowed_alternative_to_gpl(self):
        self.assertEqual(licenses.choose_licenses("MIT OR GPL-3.0-only"), ["MIT"])
        self.assertEqual(licenses.choose_licenses("Apache-2.0 OR GPL-2.0-only"), ["Apache-2.0"])

    def test_requires_every_part_of_and(self):
        self.assertEqual(licenses.choose_licenses("(MIT OR Apache-2.0) AND Unicode-3.0"), ["MIT", "Unicode-3.0"])

    def test_keeps_exception(self):
        self.assertEqual(
            licenses.choose_licenses("Apache-2.0 WITH LLVM-exception OR Zlib"),
            ["Apache-2.0 WITH LLVM-exception"],
        )

    def test_rejects_copyleft_only(self):
        for expression in ["AGPL-3.0-only", "GPL-3.0-or-later", "MIT AND GPL-2.0-only"]:
            with self.subTest(expression=expression), self.assertRaises(licenses.LicenseError):
                licenses.choose_licenses(expression)

    def test_rejects_malformed_expression(self):
        for expression in ["(MIT OR Apache-2.0", "Apache-2.0 WITH"]:
            with self.subTest(expression=expression), self.assertRaises(licenses.LicenseError):
                licenses.choose_licenses(expression)

    def test_uses_allowed_list_of_project(self):
        self.assertEqual(licenses.choose_licenses("Apache-2.0 OR GPL-2.0-only", ["GPL-2.0-only"]), ["GPL-2.0-only"])
        with self.assertRaises(licenses.LicenseError):
            licenses.choose_licenses("Apache-2.0", ["MIT"])


# Project licenses
class ProjectLicenseTests(unittest.TestCase):
    def test_knows_permissive_and_gpl3_projects(self):
        for project_license in ["MIT", "Apache-2.0", "BSD-3-Clause", "GPL-3.0-or-later"]:
            with self.subTest(project_license=project_license):
                self.assertIn("Apache-2.0", licenses.allowed_licenses(project_license))

    def test_gpl3_project_accepts_compatible_gnu_licenses(self):
        allowed = licenses.allowed_licenses("GPL-3.0-or-later")
        for expression in ["GPL-3.0-or-later", "GPL-3.0", "GPL-2.0-or-later", "LGPL-2.1-only", "LGPL-3.0+", "MIT AND LGPL-3.0-only"]:
            with self.subTest(expression=expression):
                licenses.choose_licenses(expression, allowed)

    def test_gpl3_project_rejects_incompatible_gnu_licenses(self):
        allowed = licenses.allowed_licenses("GPL-3.0-only")
        for expression in ["GPL-2.0-only", "GPL-2.0", "AGPL-3.0-only", "LGPL-2.0-or-later"]:
            with self.subTest(expression=expression), self.assertRaises(licenses.LicenseError):
                licenses.choose_licenses(expression, allowed)

    def test_gpl3_project_prefers_permissive_choice(self):
        allowed = licenses.allowed_licenses("GPL-3.0-or-later")
        self.assertEqual(licenses.choose_licenses("LGPL-3.0-or-later OR MIT", allowed), ["MIT"])

    def test_permissive_projects_still_reject_gnu_licenses(self):
        allowed = licenses.allowed_licenses("MIT")
        for expression in ["LGPL-2.1-or-later", "GPL-3.0-or-later"]:
            with self.subTest(expression=expression), self.assertRaises(licenses.LicenseError):
                licenses.choose_licenses(expression, allowed)

    def test_rejects_project_license_without_list(self):
        for project_license in ["GPL-2.0-only", "LicenseRef-Proprietary"]:
            with self.subTest(project_license=project_license), self.assertRaises(licenses.LicenseError):
                licenses.allowed_licenses(project_license)

    def test_main_fails_for_unknown_project_license(self):
        with mock.patch.object(licenses, "shipped_packages") as shipped, contextlib.redirect_stderr(io.StringIO()) as errors:
            result = licenses.main(["--project-license", "GPL-2.0-only"])
        self.assertEqual(result, 1)
        shipped.assert_not_called()
        self.assertIn("GPL-2.0-only", errors.getvalue())


# Arguments
class ArgumentTests(unittest.TestCase):
    def test_rejects_note_without_name(self):
        for argument in [["--source-note", "no separator"], ["--notice-file", "=vendor/NOTICE"]]:
            with self.subTest(argument=argument), contextlib.redirect_stderr(io.StringIO()) as errors:
                with self.assertRaises(SystemExit) as context:
                    licenses.main(argument)
            self.assertEqual(context.exception.code, 2)
            self.assertIn("expected NAME=VALUE", errors.getvalue())

    def test_passes_notes_and_notice_files_on(self):
        with mock.patch.object(licenses, "shipped_packages", return_value=[]), mock.patch.object(licenses, "build_sections") as build:
            with contextlib.redirect_stdout(io.StringIO()):
                result = licenses.main(["--notice-file", "ring=vendor/LICENSE=x", "--source-note", "ring=Patched"])
        self.assertEqual(result, 0)
        self.assertEqual(build.call_args.args[1], {"ring": ["vendor/LICENSE=x"]})


# Tools
class RunToolTests(unittest.TestCase):
    def test_reports_output_of_failed_command(self):
        failed = subprocess.CompletedProcess([], 101, "", "error: the lock file needs to be updated\n")
        with mock.patch.object(licenses.subprocess, "run", return_value=failed):
            with self.assertRaises(licenses.LicenseError) as context:
                licenses.cargo_metadata(Path("Cargo.toml"), [])
        message = str(context.exception)
        self.assertIn("cargo metadata", message)
        self.assertIn("exit code 101", message)
        self.assertIn("the lock file needs to be updated", message)

    def test_reports_missing_tool(self):
        with mock.patch.object(licenses.subprocess, "run", side_effect=FileNotFoundError):
            with self.assertRaises(licenses.LicenseError) as context:
                licenses.nuget_assets(Path("App.csproj"))
        self.assertIn("dotnet not found", str(context.exception))

    def test_main_prints_tool_error(self):
        failed = subprocess.CompletedProcess([], 101, "", "error: failed to parse lock file\n")
        with mock.patch.object(licenses.subprocess, "run", return_value=failed), contextlib.redirect_stderr(io.StringIO()) as errors:
            result = licenses.main([])
        self.assertEqual(result, 1)
        self.assertIn("failed to parse lock file", errors.getvalue())


# Sections
class BuildSectionsTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)

    def test_uses_matching_file_of_dual_license(self):
        package = make_package(
            self.directory.name,
            license_expression="MIT OR Apache-2.0",
            files={"LICENSE-APACHE": APACHE_TEXT, "LICENSE-MIT": MIT_TEXT},
        )
        sections = licenses.build_sections([package])
        self.assertEqual(len(sections), 1)
        self.assertEqual(sections[0].license, "MIT")
        self.assertIn("Copyright (c) Someone", sections[0].text)

    def test_uses_gnu_texts_for_gpl3_project(self):
        allowed = licenses.allowed_licenses("GPL-3.0-or-later")
        packages = [
            make_package(self.directory.name, "library", "LGPL-3.0-or-later", {"COPYING": GPL3_TEXT, "COPYING.LESSER": LGPL3_TEXT}),
            make_package(self.directory.name, "tool", "GPL-2.0-or-later", {"COPYING": GPL2_TEXT}),
        ]
        sections = licenses.build_sections(packages, allowed=allowed)
        self.assertEqual([section.license for section in sections], ["LGPL-3.0-or-later", "GPL-2.0-or-later"])
        self.assertEqual(sections[0].text, LGPL3_TEXT.strip() + "\n")
        self.assertEqual(sections[1].text, GPL2_TEXT.strip() + "\n")

    def test_detects_gnu_texts_across_line_breaks(self):
        path = Path(self.directory.name, "COPYING")
        for text, expected in [(GPL3_TEXT, {"GPL-3.0"}), (LGPL3_TEXT, {"LGPL-3.0"}), (GPL2_TEXT, {"GPL-2.0"}), (AGPL3_TEXT, {"AGPL-3.0"})]:
            with self.subTest(expected=expected):
                path.write_text(text.replace(" Version", "\n                       Version"), encoding="utf-8")
                self.assertEqual(licenses.detect_licenses(path), expected)

    def test_tells_isc_from_0bsd(self):
        path = Path(self.directory.name, "LICENSE")
        grant = "Permission to use, copy, modify, and/or distribute this software for any\npurpose with or without fee is hereby granted"
        path.write_text(f"{grant}, provided that the above copyright notice and this\npermission notice appear in all copies.\n", encoding="utf-8")
        self.assertEqual(licenses.detect_licenses(path), {"ISC"})
        path.write_text(f"{grant}.\n", encoding="utf-8")
        self.assertEqual(licenses.detect_licenses(path), {"0BSD"})
        commented = f"{grant}, provided that the above\ncopyright notice and this permission notice appear in all copies.\n"
        path.write_text("".join(f"// {line}\n" for line in commented.splitlines()), encoding="utf-8")
        self.assertEqual(licenses.detect_licenses(path), {"ISC"})

    def test_generates_mit_text_without_file(self):
        package = make_package(self.directory.name)
        sections = licenses.build_sections([package])
        self.assertIn("Copyright (c) Jane Doe\n", sections[0].text)

    def test_shares_apache_text_with_other_component(self):
        with_file = make_package(self.directory.name, "first", "Apache-2.0", {"LICENSE": APACHE_TEXT})
        without_file = make_package(self.directory.name, "second", "Apache-2.0")
        sections = licenses.build_sections([with_file, without_file])
        self.assertEqual(len(sections), 1)
        self.assertEqual([package.name for package in sections[0].packages], ["first", "second"])

    def test_lists_no_notice_license_without_file(self):
        package = make_package(self.directory.name, license_expression="CC0-1.0")
        sections = licenses.build_sections([package])
        self.assertIn("does not require", sections[0].text)

    def test_includes_notice_file(self):
        package = make_package(
            self.directory.name,
            license_expression="Apache-2.0",
            files={"LICENSE": APACHE_TEXT, "NOTICE": "Example notice\n"},
        )
        sections = licenses.build_sections([package])
        self.assertEqual(sections[0].notices, ["Example notice\n"])

    def test_includes_notice_files_with_notice_inside_name(self):
        names = ["THIRDPARTYNOTICES", "NOTICES.md", "THIRD-PARTY-NOTICES.txt", "ThirdPartyNotices.txt"]
        for name in names:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as directory:
                package = make_package(directory, files={"LICENSE": MIT_TEXT, name: f"Notice from {name}\n"})
                sections = licenses.build_sections([package])
                self.assertEqual(sections[0].notices, [f"Notice from {name}\n"])

    def test_lists_detected_notice_once_when_also_given_as_extra(self):
        package = make_package(self.directory.name, files={"LICENSE": MIT_TEXT, "THIRDPARTYNOTICES": "Vendored code\n"})
        for extra in (["THIRDPARTYNOTICES"], ["./THIRDPARTYNOTICES"]):
            with self.subTest(extra=extra):
                sections = licenses.build_sections([package], {"example": extra})
                self.assertEqual(sections[0].notices, ["Vendored code\n"])

    def test_ignores_notice_in_subfolder_and_unrelated_files(self):
        package = make_package(self.directory.name, files={"LICENSE": MIT_TEXT, "README.md": "Readme\n"})
        (package.directory / "docs").mkdir()
        (package.directory / "docs" / "NOTICE").write_text("Nested notice\n", encoding="utf-8")
        sections = licenses.build_sections([package])
        self.assertEqual(sections[0].notices, [])

    def test_skips_notice_that_repeats_license_text(self):
        package = make_package(self.directory.name, files={"LICENSE-NOTICE": MIT_TEXT})
        sections = licenses.build_sections([package])
        self.assertIn("Copyright (c) Someone", sections[0].text)
        self.assertEqual(sections[0].notices, [])

    def test_includes_extra_notice_file(self):
        package = make_package(self.directory.name, files={"LICENSE": MIT_TEXT})
        (package.directory / "vendor").mkdir()
        (package.directory / "vendor" / "LICENSE-MIT").write_text("Vendored notice\n", encoding="utf-8")
        sections = licenses.build_sections([package], {"example": ["vendor/LICENSE-MIT"]})
        self.assertEqual(sections[0].notices, ["Vendored notice\n"])

    def test_reports_missing_extra_notice_file(self):
        package = make_package(self.directory.name, files={"LICENSE": MIT_TEXT})
        with self.assertRaises(licenses.LicenseError) as context:
            licenses.build_sections([package], {"example": ["vendor/LICENSE-MIT"]})
        self.assertIn("example 1.0.0: no notice file vendor/LICENSE-MIT", str(context.exception))

    def test_reports_missing_text_and_license(self):
        packages = [
            make_package(self.directory.name, "unlicensed", ""),
            make_package(self.directory.name, "textless", "ISC"),
            make_package(self.directory.name, "copyleft", "AGPL-3.0-only"),
        ]
        with self.assertRaises(licenses.LicenseError) as context:
            licenses.build_sections(packages)
        message = str(context.exception)
        self.assertIn("unlicensed 1.0.0: no license declared", message)
        self.assertIn("textless 1.0.0: no ISC license text found", message)
        self.assertIn("copyleft 1.0.0: No allowed license", message)


# Report
class RenderTests(unittest.TestCase):
    def test_renders_header_sources_and_notes(self):
        with tempfile.TemporaryDirectory() as directory:
            package = make_package(directory, "serialport", "MPL-2.0", {"LICENSE": "Mozilla Public License, v. 2.0\n"})
            notes = {"serialport": "used unmodified"}
            output = licenses.render("Example", licenses.build_sections([package]), notes)
        self.assertTrue(output.startswith("Example - Third-party licenses\n"))
        self.assertIn("serialport 1.0.0\nLicense: MPL-2.0\nSource: https://example.com/serialport\n", output)
        self.assertIn("Note:   serialport: used unmodified\n", output)


# NuGet
NUSPEC = """<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://schemas.microsoft.com/packaging/2013/05/nuspec.xsd">
  <metadata>
    <id>Sample</id>
    <authors>Jane Doe, John Doe</authors>
    {license}
    <projectUrl>https://example.com/sample</projectUrl>
  </metadata>
</package>
"""


def make_nuget_package(folder, name, version, license_element, files=None):
    directory = Path(folder) / name.lower() / version
    directory.mkdir(parents=True)
    (directory / f"{name.lower()}.nuspec").write_text(NUSPEC.format(license=license_element), encoding="utf-8")
    for file_name, text in (files or {}).items():
        (directory / file_name).write_text(text, encoding="utf-8")
    return f"{name.lower()}/{version}"


def assets_for(folder, targets, paths):
    return {"packageFolders": {str(folder): {}}, "targets": targets, "libraries": {key: {"path": path} for key, path in paths.items()}}


class NuGetTests(unittest.TestCase):
    def test_keeps_packages_with_runtime_assets(self):
        with tempfile.TemporaryDirectory() as folder:
            paths = {
                "Sample/1.2.0": make_nuget_package(folder, "Sample", "1.2.0", '<license type="expression">Apache-2.0</license>'),
                "Build.Tasks/1.0.0": make_nuget_package(folder, "Build.Tasks", "1.0.0", '<license type="expression">MIT</license>'),
            }
            libraries = {
                "Sample/1.2.0": {"type": "package", "runtime": {"lib/net9.0/Sample.dll": {}}},
                "Build.Tasks/1.0.0": {"type": "package", "build": {"build/Build.Tasks.props": {}}, "runtime": {"lib/net9.0/_._": {}}},
                "App.Engine/1.0.0": {"type": "project", "runtime": {"bin/placeholder/App.Engine.dll": {}}},
            }
            packages = licenses.nuget_packages(assets_for(folder, {"net10.0": libraries}, paths), [])
        self.assertEqual([(package.name, package.version) for package in packages], [("Sample", "1.2.0")])
        self.assertEqual(packages[0].license, "Apache-2.0")
        self.assertEqual(packages[0].repository, "https://example.com/sample")
        self.assertEqual(packages[0].authors, ["Jane Doe", "John Doe"])

    def test_detects_license_from_packaged_file(self):
        with tempfile.TemporaryDirectory() as folder:
            key = make_nuget_package(folder, "Sample", "1.0.0", '<license type="file">LICENSE.txt</license>', {"LICENSE.txt": MIT_TEXT})
            libraries = {"Sample/1.0.0": {"type": "package", "native": {"runtimes/win-x64/native/sample.dll": {}}}}
            [package] = licenses.nuget_packages(assets_for(folder, {"net10.0": libraries}, {"Sample/1.0.0": key}), [])
            self.assertEqual(package.license, "MIT")
            self.assertEqual(licenses.find_text(package, "MIT"), MIT_TEXT.strip() + "\n")

    def test_filters_targets_by_runtime_identifier(self):
        assets = {"targets": {"net10.0": {"a": {}}, "net10.0/win-x64": {"b": {}}}}
        self.assertEqual(licenses.selected_targets(assets, ["win-x64"]), [{"b": {}}])
        self.assertEqual(len(licenses.selected_targets(assets, [])), 2)
        with self.assertRaises(licenses.LicenseError):
            licenses.selected_targets(assets, ["linux-x64"])

    def test_restores_windows_projects_on_every_platform(self):
        with tempfile.TemporaryDirectory() as directory:
            manifest = Path(directory) / "App.csproj"
            (Path(directory) / "packages.lock.json").write_text("{}", encoding="utf-8")
            (Path(directory) / "obj").mkdir()
            (Path(directory) / "obj" / "project.assets.json").write_text(json.dumps({"targets": {}}), encoding="utf-8")
            completed = subprocess.CompletedProcess([], 0, "", "")
            with mock.patch.object(licenses.subprocess, "run", return_value=completed) as run:
                licenses.nuget_assets(manifest)
        self.assertEqual(
            run.call_args.args[0],
            ["dotnet", "restore", str(manifest), "-p:EnableWindowsTargeting=true", "--locked-mode"],
        )

    def test_reports_missing_nuspec(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(licenses.LicenseError) as context:
                licenses.nuget_package("Sample", "1.0.0", Path(directory))
        self.assertIn("No .nuspec file for Sample 1.0.0", str(context.exception))

    def test_requires_manifest_for_nuget(self):
        self.assertEqual(licenses.manifest_for("cargo", None), Path("Cargo.toml"))
        with self.assertRaises(licenses.LicenseError):
            licenses.manifest_for("nuget", None)


# Cargo
class CargoTests(unittest.TestCase):
    def test_skips_notice_of_build_dependency(self):
        with tempfile.TemporaryDirectory() as directory:
            shipped = make_package(directory, "shipped", files={"LICENSE": MIT_TEXT, "THIRDPARTYNOTICES": "Shipped\n"})
            build_only = make_package(directory, "build_only", files={"LICENSE": MIT_TEXT, "NOTICES.md": "Build\n"})

            def crate(package):
                return {
                    "id": package.name,
                    "name": package.name,
                    "version": package.version,
                    "license": package.license,
                    "manifest_path": str(package.directory / "Cargo.toml"),
                }

            metadata = {
                "workspace_members": ["app"],
                "packages": [crate(shipped), crate(build_only)],
                "resolve": {
                    "nodes": [
                        {
                            "id": "app",
                            "deps": [
                                {"pkg": "shipped", "dep_kinds": [{"kind": None}]},
                                {"pkg": "build_only", "dep_kinds": [{"kind": "build"}]},
                            ],
                        },
                        {"id": "shipped", "deps": []},
                        {"id": "build_only", "deps": []},
                    ]
                },
            }
            packages = licenses.runtime_packages(metadata)
            [section] = licenses.build_sections(packages)
        self.assertEqual([package.name for package in packages], ["shipped"])
        self.assertEqual(section.notices, ["Shipped\n"])

    def test_lists_proc_macro_but_not_its_dependencies(self):
        with tempfile.TemporaryDirectory() as directory:
            names = ["shipped", "shared", "macro", "macro_only"]
            made = {name: make_package(directory, name, files={"LICENSE": MIT_TEXT}) for name in names}

            def crate(name, kind="lib"):
                package = made[name]
                return {
                    "id": name,
                    "name": name,
                    "version": package.version,
                    "license": package.license,
                    "manifest_path": str(package.directory / "Cargo.toml"),
                    "targets": [{"kind": [kind]}],
                }

            def normal(name):
                return {"pkg": name, "dep_kinds": [{"kind": None}]}

            metadata = {
                "workspace_members": ["app"],
                "packages": [crate("shipped"), crate("shared"), crate("macro", "proc-macro"), crate("macro_only")],
                "resolve": {
                    "nodes": [
                        {"id": "app", "deps": [normal("shipped"), normal("macro")]},
                        {"id": "shipped", "deps": [normal("shared")]},
                        {"id": "macro", "deps": [normal("shared"), normal("macro_only")]},
                        {"id": "shared", "deps": []},
                        {"id": "macro_only", "deps": []},
                    ]
                },
            }
            packages = licenses.runtime_packages(metadata)
        self.assertEqual([package.name for package in packages], ["macro", "shared", "shipped"])

    def test_detects_proc_macro_targets(self):
        self.assertTrue(licenses.is_proc_macro({"targets": [{"kind": ["proc-macro"]}]}))
        self.assertFalse(licenses.is_proc_macro({"targets": [{"kind": ["lib"]}, {"kind": ["bin"]}]}))
        self.assertFalse(licenses.is_proc_macro({}))


# Stored texts
class StoredFilesTests(unittest.TestCase):
    def test_uses_stored_license_and_notice(self):
        with tempfile.TemporaryDirectory() as directory:
            stored = Path(directory) / "licenses"
            stored.mkdir()
            (stored / "PdfPig.LICENSE.txt").write_text(APACHE_TEXT, encoding="utf-8")
            (stored / "PdfPig.NOTICES.txt").write_text("Derived from Apache software\n", encoding="utf-8")
            (stored / "Other.LICENSE.txt").write_text(MIT_TEXT, encoding="utf-8")
            package = make_package(directory, "PdfPig", "Apache-2.0")
            licenses.attach_stored_files([package], stored)
            [section] = licenses.build_sections([package])
        self.assertEqual([path.name for path in package.stored_files], ["PdfPig.LICENSE.txt", "PdfPig.NOTICES.txt"])
        self.assertEqual(section.text, APACHE_TEXT)
        self.assertEqual(section.notices, ["Derived from Apache software\n"])


if __name__ == "__main__":
    unittest.main()
