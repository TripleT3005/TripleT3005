#!/usr/bin/env python3
import argparse
import io
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

# Constants
ELF_MAGIC = b"\x7fELF"
GLIBC_PATTERN = re.compile(r"GLIBC_([0-9]+(?:\.[0-9]+)*)")
LIBC6_PATTERN = re.compile(r"libc6 \(>= ([0-9.]+)\)")
SHLIBS_CONTROL = "Source: {name}\n\nPackage: {name}\nArchitecture: any\n"


class PackageError(Exception):
    pass


# Values
def package_version(version):
    # Debian and RPM sort "~" before the release, as SemVer does with "-beta.1".
    return version.replace("-", "~")


def parse_pairs(lines):
    pairs = {}
    for line in lines:
        if not line.strip():
            continue
        key, separator, value = line.partition("=")
        if not separator or not key.strip():
            raise PackageError(f"expected KEY=VALUE: {line}")
        pairs[key.strip()] = value
    return pairs


def fill(template, values):
    for key, value in values.items():
        template = template.replace(key, value)
    return template


def version_tuple(text):
    return tuple(int(part) for part in text.split("."))


def is_newer(version, maximum):
    return version_tuple(version) > version_tuple(maximum)


def newest_glibc(text):
    versions = GLIBC_PATTERN.findall(text)
    return max(versions, key=version_tuple) if versions else None


def libc6_minimum(depends):
    match = LIBC6_PATTERN.search(depends)
    return match.group(1) if match else None


# Tools
def run(command, **options):
    result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", **options)
    if result.returncode != 0:
        raise PackageError(f"{' '.join(map(str, command))} failed:\n{result.stderr.strip()}")
    return result.stdout


def installed_size(root):
    return run(["du", "-sk", str(root)]).split()[0]


def linked_libraries(name, binaries):
    with tempfile.TemporaryDirectory() as directory:
        Path(directory, "debian").mkdir()
        Path(directory, "debian", "control").write_text(SHLIBS_CONTROL.format(name=name), encoding="utf-8")
        output = run(["dpkg-shlibdeps", "-O", *map(str, binaries)], cwd=directory)
    for line in output.splitlines():
        if line.startswith("shlibs:Depends="):
            return line.removeprefix("shlibs:Depends=")
    raise PackageError("dpkg-shlibdeps found no linked libraries")


# Packages
def build_deb(name, version, stage, control, values, work, output):
    root = work / "deb"
    shutil.copytree(stage, root, symlinks=True)
    (root / "DEBIAN").mkdir()
    values = {"INSTALLED_SIZE": installed_size(root), **values}
    (root / "DEBIAN" / "control").write_text(fill(control, values), encoding="utf-8")
    deb = output / f"{name}_{version}_amd64.deb"
    run(["dpkg-deb", "--root-owner-group", "--build", str(root), str(deb)])
    return deb


def build_rpm(stage, spec, values, work, output):
    sources = work / "rpm-sources"
    shutil.copytree(stage, sources / "root", symlinks=True)
    spec_path = sources / "package.spec"
    spec_path.write_text(fill(spec, values), encoding="utf-8")
    top = work / "rpmbuild"
    run(["rpmbuild", "-bb", "--quiet", "--define", f"_topdir {top}", "--define", f"_sourcedir {sources}", str(spec_path)])
    built = sorted((top / "RPMS").glob("*/*.rpm"))
    if len(built) != 1:
        raise PackageError(f"expected one RPM, rpmbuild made {len(built)}")
    rpm = output / built[0].name
    shutil.copy2(built[0], rpm)
    return rpm


# glibc
def elf_files(root):
    files = []
    for path in sorted(Path(root).rglob("*")):
        if path.is_file() and not path.is_symlink():
            with path.open("rb") as handle:
                if handle.read(4) == ELF_MAGIC:
                    files.append(path)
    return files


def unpack(deb, rpm, work):
    deb_root = work / "unpacked-deb"
    rpm_root = work / "unpacked-rpm"
    rpm_root.mkdir(parents=True)
    run(["dpkg-deb", "-x", str(deb), str(deb_root)])
    archive = subprocess.run(["rpm2cpio", str(rpm)], capture_output=True, check=True).stdout
    subprocess.run(["cpio", "-idm", "--quiet"], input=archive, cwd=rpm_root, check=True)
    return deb_root, rpm_root


def glibc_problems(maximum, binaries, deb, rpm):
    problems = []
    for binary in binaries:
        needed = newest_glibc(run(["objdump", "-T", str(binary)]))
        print(f"{binary}: GLIBC_{needed}")
        if needed is None or is_newer(needed, maximum):
            problems.append(f"{binary} needs GLIBC_{needed}, but at most GLIBC_{maximum} is allowed")
    depends = run(["dpkg-deb", "--field", str(deb), "Depends"]).strip()
    libc = libc6_minimum(depends)
    print(f"deb Depends: {depends}")
    if libc is None or is_newer(libc, maximum):
        problems.append(f"the .deb depends on libc6 (>= {libc}), expected at most {maximum}")
    required = newest_glibc(run(["rpm", "-qpR", str(rpm)]))
    print(f"rpm Requires: newest GLIBC_{required}")
    if required is None or is_newer(required, maximum):
        problems.append(f"the .rpm requires GLIBC_{required}, expected at most GLIBC_{maximum}")
    return problems


# Contents
def absolute(path):
    return "/" + str(path).removeprefix("./").lstrip("/")


def deb_contents(deb):
    archive = subprocess.run(["dpkg-deb", "--fsys-tarfile", str(deb)], capture_output=True, check=True).stdout
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        return {absolute(member.name) for member in tar.getmembers() if not member.isdir()}


def rpm_lines(rpm, *query):
    return {line.strip() for line in run(["rpm", "-qp", *query, str(rpm)]).splitlines() if line.strip()}


def content_problems(deb, rpm, version, required, licenses, rpm_requires):
    problems = []
    deb_version = run(["dpkg-deb", "--field", str(deb), "Version"]).strip()
    if deb_version != version:
        problems.append(f"the .deb has the version {deb_version}, expected {version}")
    rpm_version = run(["rpm", "-qp", "--queryformat", "%{VERSION}", str(rpm)]).strip()
    if rpm_version != version:
        problems.append(f"the .rpm has the version {rpm_version}, expected {version}")
    deb_files = deb_contents(deb)
    rpm_files = rpm_lines(rpm, "-l")
    rpm_licenses = rpm_lines(rpm, "-L")
    for path in map(absolute, [*required, *licenses]):
        if path not in deb_files:
            problems.append(f"the .deb does not contain {path}")
        if path not in rpm_files:
            problems.append(f"the .rpm does not contain {path}")
    for path in map(absolute, licenses):
        # Without %license, rpm skips the file on systems that install no documentation (tsflags=nodocs).
        if path in rpm_files and path not in rpm_licenses:
            problems.append(f"the .rpm does not mark {path} as %license")
    requires = "\n".join(rpm_lines(rpm, "-R"))
    for library in rpm_requires:
        if library not in requires:
            problems.append(f"the .rpm does not require {library}")
    return problems


# Installation
def as_root(command):
    return command if os.geteuid() == 0 else ["sudo", *command]


def apt(*arguments):
    return run(as_root(["env", "DEBIAN_FRONTEND=noninteractive", "apt-get", "-y", "-qq", *arguments]))


def install_problems(name, deb, files, linked):
    # Ubuntu container images exclude /usr/share/doc from installed packages while this filter exists.
    excludes = Path("/etc/dpkg/dpkg.cfg.d/excludes")
    if excludes.exists():
        run(as_root(["rm", "-f", str(excludes)]))
    apt("update")
    if shutil.which("desktop-file-validate") is None and any(path.endswith(".desktop") for path in files):
        apt("install", "--no-install-recommends", "desktop-file-utils")
    apt("install", str(deb))
    problems = []
    try:
        for path in files:
            installed = Path(path)
            if not installed.is_file() or installed.stat().st_size == 0:
                problems.append(f"the installed .deb has no {path} or it is empty")
            elif path.startswith("/usr/bin/") and not os.access(installed, os.X_OK):
                problems.append(f"the installed {path} is not executable")
            elif path.endswith(".desktop"):
                result = subprocess.run(["desktop-file-validate", path], capture_output=True, text=True)
                if result.returncode != 0:
                    problems.append(f"the installed {path} is not valid: {(result.stdout + result.stderr).strip()}")
        for path in map(absolute, linked):
            missing = [line.strip() for line in run(["ldd", path]).splitlines() if "not found" in line]
            if missing:
                problems.append(f"the installed {path} misses libraries: {', '.join(missing)}")
    finally:
        apt("purge", name)
    return problems


# Entry point
def write_outputs(values):
    path = os.environ.get("GITHUB_OUTPUT")
    if not path:
        return
    with open(path, "a", encoding="utf-8") as handle:
        for key, value in values.items():
            handle.write(f"{key}={value}\n")


def main(arguments=None):
    parser = argparse.ArgumentParser(description="Build a .deb and an .rpm from a staged file tree.")
    parser.add_argument("--name", required=True, help="package name")
    parser.add_argument("--version", required=True, help="program version; a - becomes ~")
    parser.add_argument("--stage", required=True, type=Path, help="folder with the installed files, e.g. usr/bin/NAME")
    parser.add_argument("--control", required=True, type=Path, help="template of the Debian control file")
    parser.add_argument("--spec", required=True, type=Path, help="template of the RPM spec file")
    parser.add_argument("--replace", action="append", default=[], help="KEY=VALUE replaced in both templates")
    parser.add_argument("--linked", action="append", default=[], help="binary in the stage for LINKED_LIBRARIES")
    parser.add_argument("--glibc-max", help="newest glibc version the packaged binaries may need")
    parser.add_argument("--check", action="append", default=[], type=Path, help="further ELF file for the glibc check")
    parser.add_argument("--output", default=Path("dist"), type=Path, help="folder for the packages")
    parser.add_argument("--require", action="append", default=[], help="installed path both packages must contain")
    parser.add_argument("--license", action="append", default=[], help="installed license file; the .rpm must mark it as %%license")
    parser.add_argument("--rpm-requires", action="append", default=[], help="text the requirements of the .rpm must contain, e.g. libudev.so.1")
    parser.add_argument("--install-test", action="store_true", help="install the .deb with apt, check the files and remove it again")
    options = parser.parse_args(arguments)
    # dpkg-shlibdeps runs in a temporary folder, so relative paths would point there.
    options.stage = options.stage.resolve()
    options.output = options.output.resolve()
    try:
        if not options.stage.is_dir():
            raise PackageError(f"the stage folder {options.stage} does not exist")
        version = package_version(options.version)
        values = {"APP_VERSION": version, **parse_pairs(options.replace)}
        if options.linked:
            values["LINKED_LIBRARIES"] = linked_libraries(options.name, [options.stage / path for path in options.linked])
        control = options.control.read_text(encoding="utf-8")
        spec = options.spec.read_text(encoding="utf-8")
        options.output.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            deb = build_deb(options.name, version, options.stage, control, values, work, options.output)
            rpm = build_rpm(options.stage, spec, values, work, options.output)
            print(f"Built {deb} and {rpm}")
            problems = content_problems(deb, rpm, version, options.require, options.license, options.rpm_requires)
            if problems:
                raise PackageError("\n".join(problems))
            if options.glibc_max:
                deb_root, rpm_root = unpack(deb, rpm, work)
                binaries = [*elf_files(deb_root), *elf_files(rpm_root), *options.check]
                if not binaries:
                    raise PackageError("the packages contain no ELF files to check")
                problems = glibc_problems(options.glibc_max, binaries, deb, rpm)
                if problems:
                    raise PackageError("\n".join(problems))
        if options.install_test:
            files = [absolute(path) for path in [*options.require, *options.license]]
            problems = install_problems(options.name, deb, files, options.linked)
            if problems:
                raise PackageError("\n".join(problems))
            print(f"Installed and removed {deb}")
        write_outputs({"deb": deb, "rpm": rpm, "package-version": version})
    except (PackageError, OSError, subprocess.CalledProcessError) as error:
        print(f"::error::{error}".replace("\n", "%0A"), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
