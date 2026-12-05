#!/usr/bin/env python3
import argparse
import glob
import os
import sys
import tarfile
import zipfile
from pathlib import Path, PurePosixPath

# Constants
FORMATS = ("zip", "tar.gz")


# Types
class ArchiveError(Exception):
    pass


# Entries
def parse_entry(line):
    source, separator, target = line.partition("=")
    source = source.strip()
    target = target.strip() if separator else ""
    if not source:
        raise ArchiveError(f"expected SOURCE or SOURCE=TARGET: {line}")
    if target.startswith("/") or ".." in PurePosixPath(target).parts:
        raise ArchiveError(f"the target must stay inside the archive: {line}")
    return source, target


def expand(source, target, base):
    if any(character in source for character in "*?["):
        matches = sorted(Path(path) for path in glob.glob(str(base / source), recursive=True))
        if not matches:
            raise ArchiveError(f"no file matches {source}")
        folder = PurePosixPath(target.rstrip("/")) if target else PurePosixPath()
        return [pair for match in matches for pair in expand_path(match, folder / match.name)]
    path = base / source
    if not path.exists():
        raise ArchiveError(f"{source} does not exist")
    if not target:
        destination = PurePosixPath(path.name)
    elif target.endswith("/"):
        destination = PurePosixPath(target.rstrip("/")) / path.name
    else:
        destination = PurePosixPath(target)
    return expand_path(path, destination)


def expand_path(path, destination):
    if path.is_dir():
        files = sorted(child for child in path.rglob("*") if child.is_file())
        return [(child, destination / PurePosixPath(*child.relative_to(path).parts)) for child in files]
    return [(path, destination)]


def collect(lines, base):
    pairs = {}
    for line in lines:
        if not line.strip():
            continue
        for path, destination in expand(*parse_entry(line), base):
            if destination in pairs and pairs[destination] != path:
                raise ArchiveError(f"{destination} would come from both {pairs[destination]} and {path}")
            pairs[destination] = path
    if not pairs:
        raise ArchiveError("no files to pack")
    return sorted(pairs.items())


# Archives
def default_format():
    return "zip" if sys.platform == "win32" else "tar.gz"


def without_owner(info):
    info.uid = info.gid = 0
    info.uname = info.gname = ""
    return info


def write_archive(archive, folder, pairs, archive_format):
    archive.parent.mkdir(parents=True, exist_ok=True)
    if archive_format == "zip":
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as handle:
            for destination, path in pairs:
                handle.write(path, f"{folder}/{destination}")
    else:
        with tarfile.open(archive, "w:gz") as handle:
            for destination, path in pairs:
                handle.add(path, f"{folder}/{destination}", recursive=False, filter=without_owner)


def archive_contents(archive, archive_format):
    if archive_format == "zip":
        with zipfile.ZipFile(archive) as handle:
            return {name.rstrip("/") for name in handle.namelist()}
    with tarfile.open(archive, "r:gz") as handle:
        return {member.name for member in handle.getmembers()}


def missing_files(contents, folder, required):
    return [file for file in required if f"{folder}/{file.strip().strip('/')}" not in contents]


# Main
def write_output(values):
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a", encoding="utf-8") as handle:
            handle.writelines(f"{key}={value}\n" for key, value in values.items())


def main(arguments=None):
    parser = argparse.ArgumentParser(description="Pack files into a .zip or .tar.gz with one top folder and check its contents.")
    parser.add_argument("--name", required=True, help="Name of the top folder and of the archive without extension")
    parser.add_argument("--file", action="append", default=[], help="SOURCE or SOURCE=TARGET; a TARGET ending in / is a folder; repeatable")
    parser.add_argument("--require", action="append", default=[], help="Path inside the top folder that must be in the archive; repeatable")
    parser.add_argument("--format", choices=FORMATS, default=None, help="Default: zip on Windows, tar.gz elsewhere")
    parser.add_argument("--output", type=Path, default=Path("dist"))
    parser.add_argument("--base", type=Path, default=Path("."), help="Folder the sources are relative to")
    options = parser.parse_args(arguments)
    archive_format = options.format or default_format()
    try:
        if "/" in options.name or "\\" in options.name:
            raise ArchiveError(f"the name must not contain a folder: {options.name}")
        pairs = collect(options.file, options.base)
        archive = options.output / f"{options.name}.{archive_format}"
        write_archive(archive, options.name, pairs, archive_format)
        missing = missing_files(archive_contents(archive, archive_format), options.name, [file for file in options.require if file.strip()])
        if missing:
            raise ArchiveError(f"{archive} does not contain {', '.join(missing)}")
    except (ArchiveError, OSError) as error:
        print(f"::error::{error}")
        return 1
    for destination, path in pairs:
        print(f"{options.name}/{destination} <- {path}")
    print(f"Packed {archive}")
    write_output({"archive": archive.as_posix()})
    return 0


if __name__ == "__main__":
    sys.exit(main())
