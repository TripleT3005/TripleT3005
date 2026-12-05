#!/usr/bin/env python3
import argparse
import os
import subprocess
import sys
import time
from functools import partial
from pathlib import Path

# Constants
UNINSTALL_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
SILENT = "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART"
SETUP_TIMEOUT = 600
UNINSTALL_TIMEOUT = 180
# Subtrees of HKCU\Software that Windows and the runner change on their own;
# the shell adds AppUserModelId keys whenever a program shows a tray icon, and
# Windows registers packaged apps such as Microsoft.SecHealthUI under Extensions,
# ActivatableClasses and PackagedCom while a test runs.
SKIPPED_USER_KEYS = {
    r"Software\Microsoft",
    r"Software\Policies",
    r"Software\Classes\Local Settings",
    r"Software\Classes\AppUserModelId",
    r"Software\Classes\Extensions",
    r"Software\Classes\ActivatableClasses",
    r"Software\Classes\PackagedCom",
}
# Large machine-wide subtrees; new keys at their top level are still noticed.
MACHINE_CLASS_LEVELS = {r"Software\Classes": 1, r"Software\Classes\Applications": 1}


# Types
class SetupTestError(Exception):
    pass


# Snapshot
def files_below(folder):
    folder = Path(folder)
    if not folder.is_dir():
        return set()
    return {str(path) for path in folder.rglob("*")}


def shortcut_folders():
    user_start = Path(os.environ["APPDATA"], "Microsoft", "Windows", "Start Menu", "Programs")
    common_start = Path(os.environ["PROGRAMDATA"], "Microsoft", "Windows", "Start Menu", "Programs")
    user_desktop = Path(os.environ["USERPROFILE"], "Desktop")
    public_desktop = Path(os.environ["PUBLIC"], "Desktop")
    return [user_start, common_start, user_desktop, public_desktop]


def registry_keys(winreg, root, path, depth=None, skip=(), view=0):
    keys = set()
    try:
        handle = winreg.OpenKey(root, path, 0, winreg.KEY_READ | view)
    except OSError:
        return keys
    with handle:
        index = 0
        while True:
            try:
                name = winreg.EnumKey(handle, index)
            except OSError:
                break
            index += 1
            child = f"{path}\\{name}"
            if child in skip:
                continue
            keys.add(child)
            if depth is None or depth > 1:
                keys |= registry_keys(winreg, root, child, None if depth is None else depth - 1, skip, view)
    return keys


def registry_values(winreg, root, path, view=0):
    values = set()
    try:
        handle = winreg.OpenKey(root, path, 0, winreg.KEY_READ | view)
    except OSError:
        return values
    with handle:
        index = 0
        while True:
            try:
                name = winreg.EnumValue(handle, index)[0]
            except OSError:
                break
            index += 1
            values.add(f"{path}\\{name}")
    return values


def snapshot(winreg):
    entries = set()
    for folder in shortcut_folders():
        entries |= {f"shortcut:{path}" for path in files_below(folder)}
    entries |= {f"registry:HKCU\\{key}" for key in registry_keys(winreg, winreg.HKEY_CURRENT_USER, "Software", skip=SKIPPED_USER_KEYS)}
    for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
        for key, depth in MACHINE_CLASS_LEVELS.items():
            entries |= {f"registry:HKLM\\{key}" for key in registry_keys(winreg, winreg.HKEY_LOCAL_MACHINE, key, depth, view=view)}
        entries |= {f"uninstall:HKLM\\{key}" for key in registry_keys(winreg, winreg.HKEY_LOCAL_MACHINE, UNINSTALL_KEY, 1, view=view)}
        entries |= {f"autostart:HKLM\\{value}" for value in registry_values(winreg, winreg.HKEY_LOCAL_MACHINE, RUN_KEY, view)}
    entries |= {f"uninstall:HKCU\\{key}" for key in registry_keys(winreg, winreg.HKEY_CURRENT_USER, UNINSTALL_KEY, 1)}
    entries |= {f"autostart:HKCU\\{value}" for value in registry_values(winreg, winreg.HKEY_CURRENT_USER, RUN_KEY)}
    return entries


# Comparison
def changes(before, after):
    return sorted(after - before), sorted(before - after)


def leftover_problems(before, after):
    added, removed = changes(before, after)
    return [f"left behind: {entry}" for entry in added] + [f"removed although it existed before: {entry}" for entry in removed]


def without_icons_problems(before, after):
    added, _ = changes(before, after)
    problems = [f"created despite /NOICONS /TASKS=\"\": {entry}" for entry in added if entry.startswith(("shortcut:", "autostart:"))]
    if not any(entry.startswith("uninstall:") for entry in added):
        problems.append("no uninstall entry was created")
    return problems


def with_tasks_problems(before, after, expect_start_menu):
    added, _ = changes(before, after)
    problems = []
    if not any(entry.startswith("uninstall:") for entry in added):
        problems.append("no uninstall entry was created")
    if expect_start_menu and not any(entry.startswith("shortcut:") and "Start Menu" in entry for entry in added):
        problems.append("no Start menu entry was created")
    return problems


def uninstall_entry(before, after):
    added, _ = changes(before, after)
    entries = [entry for entry in added if entry.startswith("uninstall:") and entry.endswith("_is1")]
    if len(entries) != 1:
        raise SetupTestError(f"expected one new Inno Setup uninstall entry, found {len(entries)}: {', '.join(entries) or 'none'}")
    return entries[0].removeprefix("uninstall:")


# Setup
def command_line(installer, *arguments):
    return " ".join([f'"{installer}"', SILENT, *arguments])


def run_setup(command, log):
    print(f"> {command}", flush=True)
    result = subprocess.run(command, timeout=SETUP_TIMEOUT)
    if result.returncode != 0:
        print_log(log)
        raise SetupTestError(f"setup exited with {result.returncode}")


def print_log(log):
    if Path(log).is_file():
        print(Path(log).read_text(encoding="utf-8", errors="replace")[-4000:])


def uninstall_string(winreg, entry):
    hive, _, path = entry.partition("\\")
    root = winreg.HKEY_CURRENT_USER if hive == "HKCU" else winreg.HKEY_LOCAL_MACHINE
    for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
        try:
            with winreg.OpenKey(root, path, 0, winreg.KEY_READ | view) as handle:
                return winreg.QueryValueEx(handle, "UninstallString")[0]
        except OSError:
            continue
    raise SetupTestError(f"{entry} has no UninstallString")


def uninstall(winreg, entry, directory):
    command = f"{uninstall_string(winreg, entry)} {SILENT}"
    print(f"> {command}", flush=True)
    subprocess.run(command, timeout=SETUP_TIMEOUT, check=True)
    # The uninstaller copies itself to the temporary folder and returns before it has finished.
    deadline = time.monotonic() + UNINSTALL_TIMEOUT
    while time.monotonic() < deadline:
        if not any(Path(directory).glob("unins*.exe")) and not entry_exists(winreg, entry):
            return
        time.sleep(1)
    raise SetupTestError(f"the uninstaller did not finish within {UNINSTALL_TIMEOUT} seconds")


def entry_exists(winreg, entry):
    hive, _, path = entry.partition("\\")
    root = winreg.HKEY_CURRENT_USER if hive == "HKCU" else winreg.HKEY_LOCAL_MACHINE
    for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
        try:
            winreg.OpenKey(root, path, 0, winreg.KEY_READ | view).Close()
            return True
        except OSError:
            continue
    return False


def directory_problems(directory):
    remaining = files_below(directory)
    return [f"left behind in the program folder: {path}" for path in sorted(remaining)]


# Runs
def run_case(winreg, name, installer, scope, arguments, work, check):
    print(f"::group::{name}", flush=True)
    try:
        directory = work / f"{name}-app"
        log = work / f"{name}.log"
        before = snapshot(winreg)
        run_setup(command_line(installer, scope, f'/DIR="{directory}"', f'/LOG="{log}"', *arguments), log)
        installed = snapshot(winreg)
        added, _ = changes(before, installed)
        print("Created:", *added, sep="\n  ")
        if not files_below(directory):
            raise SetupTestError(f"{name}: the program folder {directory} is empty")
        problems = check(before, installed)
        uninstall(winreg, uninstall_entry(before, installed), directory)
        problems += leftover_problems(before, snapshot(winreg)) + directory_problems(directory)
        return [f"{name}: {problem}" for problem in problems]
    finally:
        print("::endgroup::", flush=True)


def test_installer(winreg, installer, tasks, expect_start_menu, all_users, work):
    work.mkdir(parents=True, exist_ok=True)
    task_arguments = [f'/TASKS="{tasks}"'] if tasks else []
    with_tasks = partial(with_tasks_problems, expect_start_menu=expect_start_menu)
    problems = run_case(winreg, "no-icons", installer, "/CURRENTUSER", ["/NOICONS", '/TASKS=""'], work, without_icons_problems)
    problems += run_case(winreg, "current-user", installer, "/CURRENTUSER", task_arguments, work, with_tasks)
    if all_users:
        problems += run_case(winreg, "all-users", installer, "/ALLUSERS", task_arguments, work, with_tasks)
    return problems


# Main
def main(arguments=None):
    parser = argparse.ArgumentParser(description="Install and uninstall an Inno Setup installer silently and check what it leaves behind.")
    parser.add_argument("installer", type=Path)
    parser.add_argument("--tasks", default="", help="Tasks for the runs with tasks, comma separated; without it the installer's defaults")
    parser.add_argument("--no-start-menu", action="store_true", help="The installer creates no Start menu entry")
    parser.add_argument("--all-users", action="store_true", help="Also test /ALLUSERS; needs administrator rights")
    parser.add_argument("--work", type=Path, default=Path(os.environ.get("RUNNER_TEMP", ".")) / "inno-setup-test")
    options = parser.parse_args(arguments)
    try:
        if sys.platform != "win32":
            raise SetupTestError("the installer test needs Windows")
        import winreg

        if not options.installer.is_file():
            raise SetupTestError(f"{options.installer} does not exist")
        problems = test_installer(winreg, options.installer.resolve(), options.tasks, not options.no_start_menu, options.all_users, options.work.resolve())
        if problems:
            raise SetupTestError("\n".join(problems))
    except (SetupTestError, OSError, subprocess.SubprocessError) as error:
        for line in str(error).splitlines():
            print(f"::error::{line}")
        return 1
    print("The installer leaves nothing behind")
    return 0


if __name__ == "__main__":
    sys.exit(main())
