import contextlib
import io
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import archive
import macos_app

# Helpers
TEMPLATE = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleExecutable</key>
  <string>Sample</string>
  <key>CFBundleIconFile</key>
  <string>Sample</string>
  <key>CFBundleIdentifier</key>
  <string>io.github.triplet3005.sample</string>
  <key>CFBundleName</key>
  <string>Sample</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>CFBundleShortVersionString</key>
  <string>APP_VERSION</string>
  <key>CFBundleVersion</key>
  <string>APP_VERSION</string>
</dict>
</plist>
"""
FILES = {
    "target/release/sample": "binary",
    "target/release/build/sample-1/out/Sample.icns": "icon",
    "web/index.html": "web",
    "LICENSE": "license",
    "README.md": "readme",
}


class SampleTree(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name)
        for relative, text in FILES.items():
            path = self.base / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        self.template = self.base / "Info.plist"
        self.template.write_text(TEMPLATE, encoding="utf-8")


# Info.plist
class InfoTests(SampleTree):
    def test_replaces_the_version(self):
        info, text = macos_app.read_info(self.template, "1.2.3")
        self.assertEqual((info["CFBundleShortVersionString"], info["CFBundleVersion"]), ("1.2.3", "1.2.3"))
        self.assertNotIn("APP_VERSION", text)
        self.assertEqual(macos_app.info_problems(info, "1.2.3", True), [])

    def test_rejects_an_invalid_template(self):
        self.template.write_text("<plist><dict><key>broken", encoding="utf-8")
        with self.assertRaisesRegex(macos_app.MacAppError, "not a valid property list"):
            macos_app.read_info(self.template, "1.2.3")

    def test_reports_missing_keys_and_wrong_values(self):
        info = {"CFBundleName": "Sub/Sample", "CFBundlePackageType": "FMWK", "CFBundleShortVersionString": "1.2.3", "CFBundleIconFile": "Sample"}
        self.assertEqual(
            macos_app.info_problems(info, "1.2.3", False),
            [
                "CFBundleExecutable is missing",
                "CFBundleIdentifier is missing",
                "CFBundlePackageType must be APPL",
                "CFBundleVersion is None instead of '1.2.3'",
                "CFBundleName must not contain /",
                "CFBundleIconFile is set but no icon is given",
            ],
        )

    def test_requires_an_icon_entry_for_an_icon(self):
        info, _ = macos_app.read_info(self.template, "1.2.3")
        del info["CFBundleIconFile"]
        self.assertEqual(macos_app.info_problems(info, "1.2.3", True), ["CFBundleIconFile is missing although an icon is given"])

    def test_adds_the_icns_extension(self):
        self.assertEqual(macos_app.icon_name({"CFBundleIconFile": "Sample"}), "Sample.icns")
        self.assertEqual(macos_app.icon_name({"CFBundleIconFile": "Sample.icns"}), "Sample.icns")


# Staging
class StagingTests(SampleTree):
    def stage(self, resources=("web",), files=("LICENSE", "README.md=docs/"), icon="target/release/build/*/out/Sample.icns"):
        info, text = macos_app.read_info(self.template, "1.2.3")
        stage = Path(tempfile.mkdtemp(dir=self.base), "stage")
        app = macos_app.stage_app(stage, info, text, "target/release/sample", icon, list(resources), list(files), self.base)
        return stage, app

    def test_builds_the_bundle_layout(self):
        stage, app = self.stage()
        self.assertEqual(app, stage / "Sample.app")
        self.assertEqual(
            macos_app.tree(stage),
            {
                "LICENSE",
                "docs",
                "docs/README.md",
                "Sample.app",
                "Sample.app/Contents",
                "Sample.app/Contents/Info.plist",
                "Sample.app/Contents/MacOS",
                "Sample.app/Contents/MacOS/Sample",
                "Sample.app/Contents/Resources",
                "Sample.app/Contents/Resources/Sample.icns",
                "Sample.app/Contents/Resources/web",
                "Sample.app/Contents/Resources/web/index.html",
            },
        )
        self.assertIn("<string>1.2.3</string>", (app / "Contents/Info.plist").read_text(encoding="utf-8"))

    @unittest.skipIf(sys.platform == "win32", "Windows has no executable bit")
    def test_makes_the_program_executable(self):
        _, app = self.stage()
        self.assertTrue((app / "Contents/MacOS/Sample").stat().st_mode & stat.S_IXUSR)

    def test_needs_exactly_one_icon(self):
        (self.base / "target/release/build/sample-2/out").mkdir(parents=True)
        (self.base / "target/release/build/sample-2/out/Sample.icns").write_text("old", encoding="utf-8")
        with self.assertRaisesRegex(macos_app.MacAppError, "exactly one file .* found 2"):
            self.stage()

    def test_reports_missing_sources(self):
        with self.assertRaisesRegex(macos_app.MacAppError, "missing.icns does not exist"):
            self.stage(icon="missing.icns")
        with self.assertRaisesRegex(archive.ArchiveError, "docs does not exist"):
            self.stage(resources=("docs",), files=())

    def test_rejects_collisions(self):
        with self.assertRaisesRegex(macos_app.MacAppError, "both the icon and the resources"):
            self.stage(resources=("LICENSE=Sample.icns",))
        for line in ("LICENSE=Applications", "README.md=Sample.app/"):
            with self.subTest(line=line), self.assertRaisesRegex(macos_app.MacAppError, "would replace"):
                self.stage(files=(line,))


# Main
class MainTests(SampleTree):
    def test_needs_macos(self):
        output = io.StringIO()
        arguments = ["--name", "Sample", "--version", "1.2.3", "--info-plist", str(self.template), "--executable", "x"]
        with contextlib.redirect_stdout(output), mock.patch.object(macos_app.sys, "platform", "linux"):
            self.assertEqual(macos_app.main(arguments), 1)
        self.assertIn("needs a macOS runner", output.getvalue())

    def test_reports_info_problems_before_building(self):
        self.template.write_text(TEMPLATE.replace("APP_VERSION", "1.2.3", 1), encoding="utf-8")
        output = io.StringIO()
        arguments = ["--name", "Sample", "--version", "1.2.4", "--info-plist", str(self.template), "--executable", "x", "--icon", "x"]
        with contextlib.redirect_stdout(output), mock.patch.object(macos_app.sys, "platform", "darwin"), mock.patch.object(macos_app, "run") as run:
            self.assertEqual(macos_app.main(arguments), 1)
        self.assertIn("CFBundleShortVersionString is '1.2.3' instead of '1.2.4'", output.getvalue())
        run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
