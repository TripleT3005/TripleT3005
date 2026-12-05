import os
import sys
import tempfile
import unittest
from pathlib import Path

import inno_setup_test as setup_test

# Helpers
BEFORE = {
    "shortcut:C:\\Users\\runner\\Desktop\\Other.lnk",
    "registry:HKCU\\Software\\Classes\\.txt",
    "uninstall:HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\Other",
}
UNINSTALL = "uninstall:HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\Sample_is1"
START_MENU = "shortcut:C:\\Users\\runner\\AppData\\Roaming\\Microsoft\\Windows\\Start Menu\\Programs\\Sample.lnk"


# Comparison
class ComparisonTests(unittest.TestCase):
    def test_lists_added_and_removed_entries(self):
        after = (BEFORE - {"registry:HKCU\\Software\\Classes\\.txt"}) | {UNINSTALL}
        self.assertEqual(setup_test.changes(BEFORE, after), ([UNINSTALL], ["registry:HKCU\\Software\\Classes\\.txt"]))

    def test_reports_leftovers_and_removed_entries(self):
        after = (BEFORE - {"registry:HKCU\\Software\\Classes\\.txt"}) | {"registry:HKCU\\Software\\Classes\\Sample"}
        self.assertEqual(
            setup_test.leftover_problems(BEFORE, after),
            [
                "left behind: registry:HKCU\\Software\\Classes\\Sample",
                "removed although it existed before: registry:HKCU\\Software\\Classes\\.txt",
            ],
        )
        self.assertEqual(setup_test.leftover_problems(BEFORE, set(BEFORE)), [])

    def test_accepts_install_without_icons(self):
        after = BEFORE | {UNINSTALL, "registry:HKCU\\Software\\Classes\\Sample"}
        self.assertEqual(setup_test.without_icons_problems(BEFORE, after), [])

    def test_reports_shortcuts_and_autostart_despite_no_icons(self):
        autostart = "autostart:HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run\\Sample"
        problems = setup_test.without_icons_problems(BEFORE, BEFORE | {UNINSTALL, START_MENU, autostart})
        self.assertEqual(problems, [f'created despite /NOICONS /TASKS="": {autostart}', f'created despite /NOICONS /TASKS="": {START_MENU}'])

    def test_requires_uninstall_entry(self):
        self.assertEqual(setup_test.without_icons_problems(BEFORE, BEFORE), ["no uninstall entry was created"])
        self.assertIn("no uninstall entry was created", setup_test.with_tasks_problems(BEFORE, BEFORE, False))

    def test_requires_start_menu_entry_with_tasks(self):
        self.assertEqual(setup_test.with_tasks_problems(BEFORE, BEFORE | {UNINSTALL, START_MENU}, True), [])
        self.assertEqual(setup_test.with_tasks_problems(BEFORE, BEFORE | {UNINSTALL}, True), ["no Start menu entry was created"])
        self.assertEqual(setup_test.with_tasks_problems(BEFORE, BEFORE | {UNINSTALL}, False), [])

    def test_finds_the_new_inno_setup_uninstall_entry(self):
        self.assertEqual(setup_test.uninstall_entry(BEFORE, BEFORE | {UNINSTALL}), UNINSTALL.removeprefix("uninstall:"))
        with self.assertRaisesRegex(setup_test.SetupTestError, "found 0"):
            setup_test.uninstall_entry(BEFORE, BEFORE)


# Setup
class SetupTests(unittest.TestCase):
    def test_quotes_the_installer_and_keeps_arguments(self):
        command = setup_test.command_line(Path("C:/dist/App setup.exe"), "/CURRENTUSER", '/TASKS=""')
        self.assertEqual(command, f'"{Path("C:/dist/App setup.exe")}" /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /CURRENTUSER /TASKS=""')

    def test_lists_files_below_a_folder(self):
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, "lang").mkdir()
            Path(directory, "lang", "de.lang").write_text("x", encoding="utf-8")
            self.assertEqual(setup_test.files_below(directory), {str(Path(directory, "lang")), str(Path(directory, "lang", "de.lang"))})
            self.assertEqual(setup_test.files_below(Path(directory, "missing")), set())

    @unittest.skipUnless(sys.platform == "win32", "needs the Windows registry")
    def test_reads_registry_without_failing_on_missing_keys(self):
        import winreg

        self.assertEqual(setup_test.registry_keys(winreg, winreg.HKEY_CURRENT_USER, "Software\\TripleT3005\\Missing"), set())
        self.assertEqual(setup_test.registry_values(winreg, winreg.HKEY_CURRENT_USER, "Software\\TripleT3005\\Missing"), set())
        self.assertTrue(any(entry.startswith("registry:HKCU\\Software") for entry in setup_test.snapshot(winreg)))

    @unittest.skipUnless(sys.platform == "win32", "needs the Windows registry")
    def test_skips_registrations_of_packaged_apps(self):
        import winreg

        base = f"Software\\TripleT3005-test-{os.getpid()}"
        skipped = f"{base}\\Classes\\Extensions"
        winreg.CreateKey(winreg.HKEY_CURRENT_USER, f"{skipped}\\ContractId\\Windows.BackgroundTasks").Close()
        winreg.CreateKey(winreg.HKEY_CURRENT_USER, f"{base}\\Classes\\App").Close()
        try:
            keys = setup_test.registry_keys(winreg, winreg.HKEY_CURRENT_USER, base, skip={skipped})
        finally:
            for key in (f"{skipped}\\ContractId\\Windows.BackgroundTasks", f"{skipped}\\ContractId", skipped, f"{base}\\Classes\\App", f"{base}\\Classes", base):
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key)
        self.assertEqual(keys, {f"{base}\\Classes", f"{base}\\Classes\\App"})
        for path in ("Extensions", "ActivatableClasses", "PackagedCom"):
            self.assertIn(f"Software\\Classes\\{path}", setup_test.SKIPPED_USER_KEYS)

    def test_reports_a_missing_installer(self):
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(setup_test.main([str(Path(directory, "missing.exe")), "--work", directory]), 1)


if __name__ == "__main__":
    unittest.main()
