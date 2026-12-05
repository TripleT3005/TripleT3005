import tempfile
import unittest
import unittest.mock
from datetime import datetime, timezone
from pathlib import Path

import release

# Helpers
CHANGELOG = """# Changelog

Intro text.

## [Unreleased]

## [1.2.0] – 2026-12-01

### English

#### Added
- Something new.

## [1.1.0] – 2026-11-01

### English

#### Fixed
- Something old.
"""


def write(directory, name, text):
    path = Path(directory) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


# Versions
class ReadVersionTests(unittest.TestCase):
    def test_reads_cargo_package(self):
        with tempfile.TemporaryDirectory() as directory:
            path = write(directory, "Cargo.toml", '[package]\nname = "app"\nversion = "1.2.0"\n')
            self.assertEqual(release.read_version(path), "1.2.0")

    def test_reads_cargo_workspace_from_member(self):
        with tempfile.TemporaryDirectory() as directory:
            write(directory, "Cargo.toml", '[workspace]\nmembers = ["crates/app"]\n\n[workspace.package]\nversion = "0.7.4"\n')
            member = write(directory, "crates/app/Cargo.toml", '[package]\nname = "app"\nversion.workspace = true\n')
            self.assertEqual(release.read_version(member), "0.7.4")
            self.assertEqual(release.read_version(Path(directory) / "Cargo.toml"), "0.7.4")

    def test_reads_msbuild_and_npm(self):
        with tempfile.TemporaryDirectory() as directory:
            props = write(directory, "Directory.Build.props", "<Project>\n  <PropertyGroup>\n    <Version>0.1.2</Version>\n  </PropertyGroup>\n</Project>\n")
            package = write(directory, "package.json", '{"name": "app", "version": "1.4.2"}')
            self.assertEqual(release.read_version(props), "0.1.2")
            self.assertEqual(release.read_version(package), "1.4.2")

    def test_reads_browser_extension_manifest(self):
        with tempfile.TemporaryDirectory() as directory:
            path = write(directory, "manifest.json", '{"manifest_version": 3, "name": "App", "version": "1.4.9"}')
            self.assertEqual(release.read_version(path), "1.4.9")

    def test_reads_package_lock_and_checks_root_package(self):
        with tempfile.TemporaryDirectory() as directory:
            lock = write(directory, "package-lock.json", '{"version": "1.4.4", "packages": {"": {"version": "1.4.4"}}}')
            self.assertEqual(release.read_version(lock), "1.4.4")
            lock.write_text('{"version": "1.4.4", "packages": {"": {"version": "1.4.3"}}}', encoding="utf-8")
            with self.assertRaisesRegex(release.ReleaseError, "root package"):
                release.read_version(lock)

    def test_reads_version_of_project_file_from_directory_build_props(self):
        with tempfile.TemporaryDirectory() as directory:
            write(directory, "Directory.Build.props", "<Project><PropertyGroup><Version>0.1.5</Version></PropertyGroup></Project>")
            project = write(directory, "App/App.csproj", '<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><OutputType>WinExe</OutputType></PropertyGroup></Project>')
            self.assertEqual(release.read_version(project), "0.1.5")

    def test_rejects_unknown_manifest(self):
        with tempfile.TemporaryDirectory() as directory:
            path = write(directory, "pyproject.toml", "")
            with self.assertRaisesRegex(release.ReleaseError, "Unknown manifest"):
                release.read_version(path)

    def test_rejects_missing_version(self):
        with tempfile.TemporaryDirectory() as directory:
            path = write(directory, "Cargo.toml", '[package]\nname = "app"\n')
            with self.assertRaises(release.ReleaseError):
                release.read_version(path)

    def test_accepts_matching_extra_manifests(self):
        with tempfile.TemporaryDirectory() as directory:
            package = write(directory, "package.json", '{"version": "1.2.0"}')
            lock = write(directory, "package-lock.json", '{"version": "1.2.0", "packages": {"": {"version": "1.2.0"}}}')
            release.check_extra_manifests([package, lock], "1.2.0")

    def test_rejects_extra_manifest_with_other_version(self):
        with tempfile.TemporaryDirectory() as directory:
            package = write(directory, "package.json", '{"version": "1.1.0"}')
            with self.assertRaisesRegex(release.ReleaseError, "package.json has the version 1.1.0, but the manifest has 1.2.0"):
                release.check_extra_manifests([package], "1.2.0")

    def test_detects_prereleases(self):
        self.assertTrue(release.is_prerelease("0.7.4"))
        self.assertTrue(release.is_prerelease("1.0.0-beta.1"))
        self.assertFalse(release.is_prerelease("1.2.0"))


# Addresses
class AddressTests(unittest.TestCase):
    def test_reads_cargo_addresses_from_workspace(self):
        with tempfile.TemporaryDirectory() as directory:
            write(directory, "Cargo.toml", '[workspace]\nmembers = ["app"]\n\n[workspace.package]\nversion = "1.0.0"\nrepository = "https://github.com/Owner/App"\n')
            member = write(directory, "app/Cargo.toml", '[package]\nname = "app"\nversion.workspace = true\nrepository.workspace = true\nhomepage = "https://example.com/app/"\n')
            self.assertEqual(release.read_addresses(member), ("https://github.com/Owner/App", "https://example.com/app/"))

    def test_reads_msbuild_addresses(self):
        with tempfile.TemporaryDirectory() as directory:
            write(directory, "Directory.Build.props", "<Project><PropertyGroup><Version>1.0.0</Version><RepositoryUrl>https://github.com/Owner/App</RepositoryUrl><PackageProjectUrl>https://example.com/app/</PackageProjectUrl></PropertyGroup></Project>")
            project = write(directory, "App/App.csproj", "<Project><PropertyGroup /></Project>")
            self.assertEqual(release.read_addresses(project), ("https://github.com/Owner/App", "https://example.com/app/"))

    def test_reads_npm_and_extension_addresses(self):
        with tempfile.TemporaryDirectory() as directory:
            package = write(directory, "package.json", '{"version": "1.0.0", "repository": {"type": "git", "url": "git+https://github.com/Owner/App.git"}, "homepage": "https://example.com/app/"}')
            manifest = write(directory, "manifest.json", '{"version": "1.0.0", "homepage_url": "https://example.com/app/"}')
            self.assertEqual(release.read_addresses(package), ("https://github.com/Owner/App", "https://example.com/app/"))
            self.assertEqual(release.read_addresses(manifest), ("", "https://example.com/app/"))

    def test_returns_empty_addresses_when_missing(self):
        with tempfile.TemporaryDirectory() as directory:
            path = write(directory, "Cargo.toml", '[package]\nname = "app"\nversion = "1.0.0"\n')
            self.assertEqual(release.read_addresses(path), ("", ""))


# Changelog
class ChangelogTests(unittest.TestCase):
    def test_extracts_release_notes(self):
        notes = release.release_notes(CHANGELOG, "1.2.0")
        self.assertTrue(notes.startswith("### English\n\n#### Added\n- Something new."))
        self.assertNotIn("Something old", notes)

    def test_accepts_matching_newest_section(self):
        release.check_changelog(CHANGELOG, "1.2.0", released=False)

    def test_rejects_version_that_is_not_newest(self):
        with self.assertRaisesRegex(release.ReleaseError, "newest changelog section is 1.2.0"):
            release.check_changelog(CHANGELOG, "1.3.0", released=False)

    def test_rejects_unreleased_entries_only_for_new_release(self):
        text = CHANGELOG.replace("## [Unreleased]\n", "## [Unreleased]\n\n- Pending change.\n")
        with self.assertRaisesRegex(release.ReleaseError, "Unreleased"):
            release.check_changelog(text, "1.2.0", released=False)
        release.check_changelog(text, "1.2.0", released=True)

    def test_accepts_changelog_without_unreleased(self):
        release.check_changelog(CHANGELOG.replace("## [Unreleased]\n\n", ""), "1.2.0", released=False)

    def test_rejects_empty_section(self):
        text = CHANGELOG.replace("### English\n\n#### Added\n- Something new.\n", "")
        with self.assertRaisesRegex(release.ReleaseError, "empty"):
            release.release_notes(text, "1.2.0")


# Changelog format
FORMATTED = """# Changelog

Intro text.

## [Unreleased]

## [1.2.0] - 2026-12-01

### English

#### Added
- Something new.

#### Fixed
- A bug.

### Deutsch

#### Neu
- Etwas Neues.

#### Behoben
- Ein Fehler.

## [1.1.0] - 2026-11-01

### English

#### Deprecated
- An old option.

### Deutsch

#### Veraltet
- Eine alte Option.
"""


class ChangelogFormatTests(unittest.TestCase):
    def assert_format_error(self, text, message):
        with self.assertRaisesRegex(release.ReleaseError, message):
            release.check_changelog_format(text)

    def test_accepts_formatted_changelog(self):
        release.check_changelog_format(FORMATTED)

    def test_accepts_bilingual_unreleased_entries(self):
        release.check_changelog_format(FORMATTED.replace("## [Unreleased]\n", "## [Unreleased]\n\n### English\n\n#### Changed\n- Pending.\n\n### Deutsch\n\n#### Geändert\n- Offen.\n"))

    def test_rejects_en_dash_and_invalid_date(self):
        self.assert_format_error(FORMATTED.replace("[1.2.0] - ", "[1.2.0] – "), r"\[1.2.0\] needs the heading")
        self.assert_format_error(FORMATTED.replace("2026-12-01", "2026-13-01"), "invalid date 2026-13-01")
        self.assert_format_error(FORMATTED.replace(" - 2026-12-01", ""), r"\[1.2.0\] needs the heading")

    def test_rejects_missing_language(self):
        text = FORMATTED.replace("### Deutsch\n\n#### Veraltet\n- Eine alte Option.\n", "")
        self.assert_format_error(text, r"\[1.1.0\] has no ### Deutsch")

    def test_rejects_languages_in_wrong_order(self):
        text = FORMATTED.replace(
            "### English\n\n#### Deprecated\n- An old option.\n\n### Deutsch\n\n#### Veraltet\n- Eine alte Option.\n",
            "### Deutsch\n\n#### Veraltet\n- Eine alte Option.\n\n### English\n\n#### Deprecated\n- An old option.\n",
        )
        self.assert_format_error(text, "English after ### Deutsch")

    def test_rejects_unknown_category(self):
        self.assert_format_error(FORMATTED.replace("#### Added", "#### New"), "unknown English category 'New'")

    def test_rejects_category_of_other_language(self):
        self.assert_format_error(FORMATTED.replace("#### Neu", "#### Added"), "unknown Deutsch category 'Added'")

    def test_rejects_categories_out_of_order(self):
        text = FORMATTED.replace("#### Added\n- Something new.\n\n#### Fixed\n- A bug.", "#### Fixed\n- A bug.\n\n#### Added\n- Something new.")
        self.assert_format_error(text, "out of order")

    def test_rejects_different_categories_per_language(self):
        self.assert_format_error(FORMATTED.replace("#### Behoben\n- Ein Fehler.\n", ""), "different categories")

    def test_rejects_entries_outside_languages(self):
        self.assert_format_error(FORMATTED.replace("## [1.1.0] - 2026-11-01\n", "## [1.1.0] - 2026-11-01\n\n- Loose entry.\n"), "text outside")

    def test_rejects_other_second_level_headings(self):
        self.assert_format_error(FORMATTED.replace("## [Unreleased]", "## Unreleased"), "not a version heading")

    def test_reports_every_error(self):
        text = FORMATTED.replace("[1.2.0] - ", "[1.2.0] – ").replace("#### Deprecated", "#### Obsolete")
        with self.assertRaises(release.ReleaseError) as context:
            release.check_changelog_format(text)
        self.assertEqual(len(str(context.exception).splitlines()), 3)


# VirusTotal
class ScanNotesTests(unittest.TestCase):
    def test_links_every_file_by_hash(self):
        with tempfile.TemporaryDirectory() as directory:
            archive = write(directory, "App-1.2.0.zip", "zip")
            write(directory, "App-1.2.0.zip.sha256", "abc123 *App-1.2.0.zip\n")
            notes = release.scan_notes("Notes\n", [str(archive)], today="2026-12-04")
        self.assertTrue(notes.startswith("Notes\n\n---\n\n### VirusTotal Scan Report\nScanned on: 2026-12-04\n"))
        self.assertIn("- **App-1.2.0.zip:** [Scan Report](https://www.virustotal.com/gui/file/abc123)\n", notes)


# Discord
BILINGUAL = """## [1.2.0] – 2026-12-01

### English

#### Added
- Something new.

### Deutsch

#### Neu
- Etwas Neues.
"""


class DiscordTests(unittest.TestCase):
    def test_uses_german_part_with_bold_headings(self):
        self.assertEqual(release.discord_notes(release.sections(BILINGUAL)[0][1]), "**Neu**\n- Etwas Neues.")

    def test_uses_whole_section_without_german_part(self):
        self.assertEqual(release.discord_notes("#### Fixed\n- Bug."), "**Fixed**\n- Bug.")

    def test_builds_release_message(self):
        now = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)
        payload = release.discord_payload(BILINGUAL, "Owner/App", "App 1.2.0", "1.2.0", "v1.2.0", page="app", icon_url="https://example.com/icon.png", role="42", now=now)
        embed = payload["embeds"][0]
        self.assertEqual(payload["content"], "<@&42>")
        self.assertEqual(payload["allowed_mentions"], {"parse": [], "roles": ["42"]})
        self.assertEqual(embed["title"], "App 1.2.0")
        self.assertEqual(embed["url"], "https://github.com/Owner/App/releases/tag/v1.2.0")
        self.assertEqual([field["name"] for field in embed["fields"]], ["Download", "Projektseite", "Quellcode"])
        self.assertEqual(embed["thumbnail"], {"url": "https://example.com/icon.png"})
        self.assertEqual(embed["timestamp"], "2026-12-04T12:00:00.000Z")

    def test_marks_prerelease_and_skips_optional_parts(self):
        payload = release.discord_payload(BILINGUAL.replace("1.2.0", "0.3.0"), "Owner/App", "App 0.3.0", "0.3.0", "v0.3.0")
        embed = payload["embeds"][0]
        self.assertEqual(payload["content"], "")
        self.assertEqual(embed["title"], "App 0.3.0 (Vorabversion)")
        self.assertEqual([field["name"] for field in embed["fields"]], ["Download", "Quellcode"])
        self.assertNotIn("thumbnail", embed)

    def test_shortens_long_notes_at_a_line_break(self):
        notes = "\n".join(f"- Entry {index}" for index in range(1000))
        shortened = release.shorten(notes, "https://example.com/release")
        self.assertLessEqual(len(shortened), release.DISCORD_DESCRIPTION_LIMIT)
        self.assertTrue(shortened.endswith("\n…\n\n[Alle Änderungen](https://example.com/release)"))
        self.assertRegex(shortened.split("\n…")[0], r"- Entry \d+\Z")

    def test_fails_without_section(self):
        with self.assertRaises(release.ReleaseError):
            release.discord_payload(BILINGUAL, "Owner/App", "App", "9.9.9", "v9.9.9")


# Commands
class CommandTests(unittest.TestCase):
    def test_version_command_writes_outputs(self):
        with tempfile.TemporaryDirectory() as directory:
            manifest = write(directory, "Cargo.toml", '[package]\nname = "app"\nversion = "1.2.0"\n')
            changelog = write(directory, "CHANGELOG.md", CHANGELOG)
            output = Path(directory) / "output.txt"
            environment = {"GITHUB_OUTPUT": str(output)}
            with unittest.mock.patch.dict("os.environ", environment):
                code = release.main(["version", "--manifest-path", str(manifest), "--changelog", str(changelog)])
            self.assertEqual(code, 0)
            self.assertEqual(
                output.read_text(encoding="utf-8"),
                "version=1.2.0\ntag=v1.2.0\nexists=false\nprerelease=false\nrepository-url=\nhomepage-url=\n",
            )

    def test_version_command_checks_extra_manifests_and_format(self):
        with tempfile.TemporaryDirectory() as directory:
            manifest = write(directory, "manifest.json", '{"version": "1.2.0", "homepage_url": "https://example.com/app/"}')
            package = write(directory, "package.json", '{"version": "1.2.0"}')
            changelog = write(directory, "CHANGELOG.md", FORMATTED)
            output = Path(directory) / "output.txt"
            arguments = ["version", "--manifest-path", str(manifest), "--changelog", str(changelog), "--extra-manifest", str(package), "--changelog-format"]
            with unittest.mock.patch.dict("os.environ", {"GITHUB_OUTPUT": str(output)}):
                self.assertEqual(release.main(arguments), 0)
                self.assertIn("homepage-url=https://example.com/app/\n", output.read_text(encoding="utf-8"))
                package.write_text('{"version": "1.1.0"}', encoding="utf-8")
                with unittest.mock.patch("builtins.print") as printed:
                    self.assertEqual(release.main(arguments), 1)
                printed.assert_called_once()
                self.assertIn("has the version 1.1.0", printed.call_args.args[0])

    def test_version_command_skips_format_check_by_default(self):
        with tempfile.TemporaryDirectory() as directory:
            manifest = write(directory, "Cargo.toml", '[package]\nname = "app"\nversion = "1.2.0"\n')
            changelog = write(directory, "CHANGELOG.md", CHANGELOG)
            with unittest.mock.patch.dict("os.environ", {"GITHUB_OUTPUT": str(Path(directory) / "output.txt")}):
                self.assertEqual(release.main(["version", "--manifest-path", str(manifest), "--changelog", str(changelog)]), 0)
                self.assertEqual(release.main(["version", "--manifest-path", str(manifest), "--changelog", str(changelog), "--changelog-format"]), 1)

    def test_notes_command_appends_extra_text(self):
        with tempfile.TemporaryDirectory() as directory:
            changelog = write(directory, "CHANGELOG.md", CHANGELOG)
            output = Path(directory) / "notes.md"
            code = release.main(["notes", "--version", "1.1.0", "--changelog", str(changelog), "--extra", "Firmware 2.0", "--output", str(output)])
            self.assertEqual(code, 0)
            self.assertTrue(output.read_text(encoding="utf-8").endswith("- Something old.\n\nFirmware 2.0\n"))


if __name__ == "__main__":
    unittest.main()
