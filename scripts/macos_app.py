#!/usr/bin/env python3
import argparse
import glob
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from xml.parsers.expat import ExpatError

import archive

# Constants
VERSION_PLACEHOLDER = "APP_VERSION"
REQUIRED_KEYS = ("CFBundleExecutable", "CFBundleIdentifier", "CFBundleName", "CFBundlePackageType")


# Types
class MacAppError(Exception):
    pass


# Info.plist
def read_info(template, version):
    text = Path(template).read_text(encoding="utf-8").replace(VERSION_PLACEHOLDER, version)
    try:
        info = plistlib.loads(text.encode("utf-8"))
    except (plistlib.InvalidFileException, ExpatError) as error:
        raise MacAppError(f"{template} is not a valid property list: {error}") from error
    if not isinstance(info, dict):
        raise MacAppError(f"{template} must contain a dictionary")
    return info, text


def info_problems(info, version, has_icon):
    problems = [f"{key} is missing" for key in REQUIRED_KEYS if not str(info.get(key, "")).strip()]
    if info.get("CFBundlePackageType", "APPL") != "APPL":
        problems.append("CFBundlePackageType must be APPL")
    for key in ("CFBundleShortVersionString", "CFBundleVersion"):
        if info.get(key) != version:
            problems.append(f"{key} is {info.get(key)!r} instead of {version!r}")
    for key in ("CFBundleExecutable", "CFBundleName"):
        if "/" in str(info.get(key, "")):
            problems.append(f"{key} must not contain /")
    if has_icon and not info.get("CFBundleIconFile"):
        problems.append("CFBundleIconFile is missing although an icon is given")
    if not has_icon and info.get("CFBundleIconFile"):
        problems.append("CFBundleIconFile is set but no icon is given")
    return problems


def icon_name(info):
    name = info["CFBundleIconFile"]
    return name if name.endswith(".icns") else f"{name}.icns"


# Staging
def find_one(pattern, base):
    if not any(character in pattern for character in "*?["):
        path = base / pattern
        if not path.is_file():
            raise MacAppError(f"{pattern} does not exist")
        return path
    matches = sorted(glob.glob(str(base / pattern), recursive=True))
    if len(matches) != 1:
        raise MacAppError(f"expected exactly one file for {pattern}, found {len(matches)}: {', '.join(matches) or 'none'}")
    return Path(matches[0])


def copy_pairs(pairs, folder):
    for destination, path in pairs:
        target = folder / destination
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)


def stage_app(stage, info, info_text, executable, icon, resources, files, base):
    app = stage / f"{info['CFBundleName']}.app"
    contents = app / "Contents"
    (contents / "MacOS").mkdir(parents=True)
    (contents / "Resources").mkdir()
    (contents / "Info.plist").write_bytes(info_text.encode("utf-8"))
    binary = contents / "MacOS" / info["CFBundleExecutable"]
    shutil.copy2(find_one(executable, base), binary)
    binary.chmod(0o755)
    resource_pairs = archive.collect(resources, base) if any(line.strip() for line in resources) else []
    if icon:
        name = icon_name(info)
        if any(str(destination) == name for destination, _ in resource_pairs):
            raise MacAppError(f"Resources/{name} would come from both the icon and the resources")
        shutil.copy2(find_one(icon, base), contents / "Resources" / name)
    copy_pairs(resource_pairs, contents / "Resources")
    file_pairs = archive.collect(files, base) if any(line.strip() for line in files) else []
    for destination, _ in file_pairs:
        if destination.parts[0] in (app.name, "Applications"):
            raise MacAppError(f"{destination} would replace the app or the Applications link")
    copy_pairs(file_pairs, stage)
    return app


def tree(folder):
    return {path.relative_to(folder).as_posix() for path in Path(folder).rglob("*") if not path.is_symlink()}


# macOS tools
def run(*command):
    print(f"> {' '.join(command)}", flush=True)
    subprocess.run(command, check=True)


def build_disk_image(stage, app, image, volume):
    run("plutil", "-lint", str(app / "Contents" / "Info.plist"))
    run("codesign", "--force", "--deep", "--sign", "-", str(app))
    run("codesign", "--verify", "--deep", "--strict", str(app))
    (stage / "Applications").symlink_to("/Applications")
    image.parent.mkdir(parents=True, exist_ok=True)
    run("hdiutil", "create", "-volname", volume, "-srcfolder", str(stage), "-ov", "-format", "UDZO", str(image))
    run("hdiutil", "verify", str(image))


def check_disk_image(image, stage, app_name):
    with tempfile.TemporaryDirectory() as mount:
        run("hdiutil", "attach", str(image), "-readonly", "-nobrowse", "-mountpoint", mount)
        try:
            problems = [f"missing in the disk image: {path}" for path in sorted(tree(stage) - tree(mount))]
            if os.readlink(Path(mount, "Applications")) != "/Applications":
                problems.append("the Applications link does not point to /Applications")
            run("codesign", "--verify", "--deep", "--strict", str(Path(mount, app_name)))
        finally:
            run("hdiutil", "detach", mount)
    return problems


# Main
def write_output(values):
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a", encoding="utf-8") as handle:
            handle.writelines(f"{key}={value}\n" for key, value in values.items())


def main(arguments=None):
    parser = argparse.ArgumentParser(description="Build an ad-hoc signed macOS app bundle, pack it into a .dmg and check the image.")
    parser.add_argument("--name", required=True, help="Name of the .dmg without extension")
    parser.add_argument("--version", required=True, help="Replaces APP_VERSION in the Info.plist template")
    parser.add_argument("--info-plist", required=True, help="Info.plist template")
    parser.add_argument("--executable", required=True, help="Built program; a glob pattern must match exactly one file")
    parser.add_argument("--icon", default="", help=".icns file; a glob pattern must match exactly one file")
    parser.add_argument("--resource", action="append", default=[], help="SOURCE or SOURCE=TARGET inside Contents/Resources; repeatable")
    parser.add_argument("--file", action="append", default=[], help="SOURCE or SOURCE=TARGET beside the app in the image; repeatable")
    parser.add_argument("--output", type=Path, default=Path("dist"))
    parser.add_argument("--base", type=Path, default=Path("."), help="Folder the sources are relative to")
    options = parser.parse_args(arguments)
    try:
        if sys.platform != "darwin":
            raise MacAppError("building a macOS app needs a macOS runner")
        if "/" in options.name or "\\" in options.name:
            raise MacAppError(f"the name must not contain a folder: {options.name}")
        info, info_text = read_info(options.info_plist, options.version)
        problems = info_problems(info, options.version, bool(options.icon))
        if problems:
            raise MacAppError(f"{options.info_plist}: {'; '.join(problems)}")
        image = options.output / f"{options.name}.dmg"
        with tempfile.TemporaryDirectory() as work:
            stage = Path(work, options.name)
            app = stage_app(stage, info, info_text, options.executable, options.icon, options.resource, options.file, options.base)
            build_disk_image(stage, app, image, info["CFBundleName"])
            problems = check_disk_image(image, stage, app.name)
        if problems:
            raise MacAppError("; ".join(problems))
    except (MacAppError, archive.ArchiveError, OSError, subprocess.CalledProcessError) as error:
        print(f"::error::{error}")
        return 1
    print(f"Packed {image}")
    write_output({"dmg": image.as_posix()})
    return 0


if __name__ == "__main__":
    sys.exit(main())
