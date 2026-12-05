#!/usr/bin/env python3
import argparse
import json
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree import ElementTree

# Constants
PERMISSIVE_LICENSES = [
    "MIT",
    "Apache-2.0",
    "Apache-2.0 WITH LLVM-exception",
    "BSD-3-Clause",
    "BSD-2-Clause",
    "ISC",
    "Zlib",
    "0BSD",
    "Unlicense",
    "BSL-1.0",
    "CC0-1.0",
    "Unicode-3.0",
    "Unicode-DFS-2016",
    "CDLA-Permissive-2.0",
    "MPL-2.0",
]

# GNU licenses whose components a GPL-3.0 program may ship (per the FSF compatibility list), including the
# deprecated SPDX identifiers that crates and license texts still use. GPL-2.0-only and AGPL-3.0 are not.
GPL3_COPYLEFT_LICENSES = [
    "LGPL-2.1-only",
    "LGPL-2.1",
    "LGPL-2.1-or-later",
    "LGPL-2.1+",
    "LGPL-3.0-only",
    "LGPL-3.0",
    "LGPL-3.0-or-later",
    "LGPL-3.0+",
    "GPL-2.0-or-later",
    "GPL-2.0+",
    "GPL-3.0-only",
    "GPL-3.0",
    "GPL-3.0-or-later",
    "GPL-3.0+",
]

# Licenses that a program under the key may ship, in order of preference when a package offers a choice.
# Every permissive entry is also compatible with GPL-3.0; GPL-2.0 would exclude Apache-2.0, so it has no entry yet.
ALLOWED_BY_PROJECT_LICENSE = {
    **dict.fromkeys(["MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "ISC", "Zlib"], PERMISSIVE_LICENSES),
    **dict.fromkeys(["GPL-3.0-only", "GPL-3.0-or-later"], PERMISSIVE_LICENSES + GPL3_COPYLEFT_LICENSES),
}
DEFAULT_PROJECT_LICENSE = "MIT"

CONTENT_MARKERS = [
    ("Apache-2.0", "Apache License"),
    ("MIT", "Permission is hereby granted, free of charge"),
    ("MPL-2.0", "Mozilla Public License"),
    ("Unlicense", "This is free and unencumbered software"),
    ("BSL-1.0", "Boost Software License"),
    ("Zlib", "This software is provided 'as-is'"),
    ("Unicode-3.0", "UNICODE LICENSE V3"),
    ("Unicode-DFS-2016", "UNICODE, INC. LICENSE AGREEMENT"),
    ("CDLA-Permissive-2.0", "Community Data License Agreement"),
    ("CC0-1.0", "CC0 1.0 Universal"),
    ("BSD-3-Clause", "Neither the name of"),
    ("BSD-2-Clause", "Redistribution and use in source and binary forms"),
    ("ISC", "Permission to use, copy, modify, and/or distribute this software for any"),
    ("ISC", "Permission to use, copy, modify, and distribute this software for any"),
    # GNU texts cannot say "only" or "or later"; that is in the source files, so the strict reading is used.
    ("GPL-3.0", "GNU GENERAL PUBLIC LICENSE Version 3, 29 June 2007"),
    ("GPL-2.0", "GNU GENERAL PUBLIC LICENSE Version 2, June 1991"),
    ("LGPL-3.0", "GNU LESSER GENERAL PUBLIC LICENSE Version 3, 29 June 2007"),
    ("LGPL-2.1", "GNU LESSER GENERAL PUBLIC LICENSE Version 2.1, February 1999"),
    ("AGPL-3.0", "GNU AFFERO GENERAL PUBLIC LICENSE Version 3, 19 November 2007"),
]

ISC_CONDITION = "provided that the above copyright notice and this permission notice appear in all copies"

NAME_MARKERS = [
    ("Apache-2.0", "apache"),
    ("MIT", "mit"),
    ("MPL-2.0", "mpl"),
    ("Unlicense", "unlicense"),
    ("BSL-1.0", "bsl"),
    ("BSL-1.0", "boost"),
    ("Zlib", "zlib"),
    ("ISC", "isc"),
    ("BSD-3-Clause", "bsd"),
    ("BSD-2-Clause", "bsd"),
    ("Unicode-3.0", "unicode"),
    ("CDLA-Permissive-2.0", "cdla"),
    ("CC0-1.0", "cc0"),
]

NO_NOTICE_LICENSES = {"0BSD", "BSL-1.0", "CC0-1.0", "Unlicense"}

LICENSE_URL = "https://spdx.org/licenses/{license}.html"

LICENSE_FILE_PATTERN = re.compile(r"^(licen[cs]e|copying|unlicense|copyright)", re.IGNORECASE)

MIT_TEMPLATE = """{copyright}

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""

NO_NOTICE_TEXT = """The {license} license does not require its text to be included in binary
distributions, and the component ships no license file. Full text: {url}
"""

RULE = "-" * 72

ECOSYSTEMS = ("cargo", "nuget")
DEFAULT_MANIFESTS = {"cargo": Path("Cargo.toml")}

SHIPPED_ASSET_KINDS = ("runtime", "native", "runtimeTargets", "resource")


# Types
class LicenseError(Exception):
    pass


@dataclass
class Package:
    name: str
    version: str
    license: str
    repository: str
    authors: list
    directory: Path
    license_file: Path | None = None
    stored_files: list = field(default_factory=list)


@dataclass
class Section:
    license: str
    text: str
    notices: list = field(default_factory=list)
    packages: list = field(default_factory=list)


# Expressions
def tokenize(expression):
    normalized = expression.replace("/", " OR ")
    return re.findall(r"\(|\)|[^\s()]+", normalized)


def parse_expression(expression):
    tokens = tokenize(expression)
    position = 0

    def peek():
        return tokens[position] if position < len(tokens) else None

    def take():
        nonlocal position
        position += 1
        return tokens[position - 1]

    def parse_or():
        options = [parse_and()]
        while peek() == "OR":
            take()
            options.append(parse_and())
        return options[0] if len(options) == 1 else ("OR", options)

    def parse_and():
        parts = [parse_atom()]
        while peek() == "AND":
            take()
            parts.append(parse_atom())
        return parts[0] if len(parts) == 1 else ("AND", parts)

    def parse_atom():
        token = peek()
        if token is None:
            raise LicenseError(f"Incomplete license expression: {expression}")
        if token == "(":
            take()
            node = parse_or()
            if peek() != ")":
                raise LicenseError(f"Unbalanced license expression: {expression}")
            take()
            return node
        take()
        if peek() == "WITH":
            take()
            if peek() is None:
                raise LicenseError(f"Incomplete license expression: {expression}")
            return f"{token} WITH {take()}"
        return token

    node = parse_or()
    if peek() is not None:
        raise LicenseError(f"Unexpected token in license expression: {expression}")
    return node


def allowed_licenses(project_license):
    try:
        return ALLOWED_BY_PROJECT_LICENSE[project_license]
    except KeyError:
        known = ", ".join(ALLOWED_BY_PROJECT_LICENSE)
        raise LicenseError(f"No compatibility list for the project license {project_license}; known: {known}") from None


def choose_licenses(expression, allowed=PERMISSIVE_LICENSES):
    def choose(node):
        if isinstance(node, str):
            return [node] if node in allowed else None
        operator, children = node
        if operator == "AND":
            chosen = []
            for child in children:
                part = choose(child)
                if part is None:
                    return None
                chosen.extend(part)
            return chosen
        candidates = [choice for choice in (choose(child) for child in children) if choice is not None]
        if not candidates:
            return None
        return min(candidates, key=lambda choice: max(allowed.index(item) for item in choice))

    chosen = choose(parse_expression(expression))
    if chosen is None:
        raise LicenseError(f"No allowed license in: {expression}")
    return list(dict.fromkeys(chosen))


# License texts
def base_license(license_id):
    return license_id.split(" WITH ")[0]


def license_family(license_id):
    return re.sub(r"(-only|-or-later|\+)$", "", base_license(license_id))


def normalized(text):
    # Words only, so that line breaks, comment markers and punctuation do not hide a license text.
    return " ".join(re.findall(r"[a-z0-9]+", text.lower()))


def detect_licenses(path):
    text = path.read_text(encoding="utf-8", errors="replace")
    found = {license_id for license_id, marker in CONTENT_MARKERS if normalized(marker) in normalized(text)}
    if "BSD-3-Clause" in found:
        found.discard("BSD-2-Clause")
    # 0BSD is ISC without the condition to keep the copyright notice.
    if "ISC" in found and normalized(ISC_CONDITION) not in normalized(text):
        found.discard("ISC")
        found.add("0BSD")
    if "Apache-2.0" in found and "Permission is hereby granted" not in text:
        found.discard("MIT")
    name = path.name.lower()
    by_name = {license_id for license_id, marker in NAME_MARKERS if marker in name}
    if by_name and found & by_name:
        return found & by_name
    return found


def is_notice(path):
    return "notice" in path.name.lower()


def license_files(package):
    files = [path for path in package.stored_files if not is_notice(path)]
    if package.license_file and package.license_file.is_file():
        files.append(package.license_file)
    if package.directory.is_dir():
        files.extend(
            path
            for path in sorted(package.directory.iterdir())
            if path.is_file() and LICENSE_FILE_PATTERN.match(path.name) and path not in files
        )
    return files


def notice_files(package, extra=()):
    files = [path for path in package.stored_files if is_notice(path)]
    if not package.directory.is_dir():
        return files
    files.extend(path for path in sorted(package.directory.iterdir()) if path.is_file() and is_notice(path))
    for relative in extra:
        path = package.directory / relative
        if not path.is_file():
            raise LicenseError(f"no notice file {relative}")
        if path not in files:
            files.append(path)
    return files


def read_text(path):
    return path.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n").strip() + "\n"


def mit_text(package):
    authors = ", ".join(re.sub(r"\s*<[^>]*>", "", author) for author in package.authors) or f"The {package.name} authors"
    return MIT_TEMPLATE.format(copyright=f"Copyright (c) {authors}")


def find_text(package, license_id):
    files = license_files(package)
    wanted = license_family(license_id)
    matches = [path for path in files if wanted in {license_family(found) for found in detect_licenses(path)}]
    if matches:
        return read_text(matches[0])
    if wanted == "MIT":
        return mit_text(package)
    return None


# Tools
def run_tool(command):
    try:
        result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8")
    except FileNotFoundError as error:
        raise LicenseError(f"{command[0]} not found; install it or add it to PATH") from error
    if result.returncode != 0:
        output = (result.stdout + result.stderr).strip()
        raise LicenseError(f"{' '.join(command)} failed with exit code {result.returncode}\n{output}".rstrip())
    return result.stdout


# Cargo
def cargo_metadata(manifest_path, platforms):
    command = ["cargo", "metadata", "--format-version", "1", "--locked", "--manifest-path", str(manifest_path)]
    for platform in platforms:
        command.extend(["--filter-platform", platform])
    return json.loads(run_tool(command))


def is_proc_macro(package):
    return any("proc-macro" in target.get("kind", []) for target in package.get("targets", []))


def runtime_packages(metadata):
    nodes = {node["id"]: node for node in metadata["resolve"]["nodes"]}
    packages = {package["id"]: package for package in metadata["packages"]}
    pending = list(metadata["workspace_members"])
    seen = set()
    while pending:
        package_id = pending.pop()
        if package_id in seen:
            continue
        seen.add(package_id)
        # A procedural macro runs in the compiler; its own dependencies never reach the program.
        if package_id not in metadata["workspace_members"] and is_proc_macro(packages[package_id]):
            continue
        for dependency in nodes[package_id]["deps"]:
            if any(kind["kind"] is None for kind in dependency["dep_kinds"]):
                pending.append(dependency["pkg"])
    result = []
    for package_id in seen - set(metadata["workspace_members"]):
        package = packages[package_id]
        directory = Path(package["manifest_path"]).parent
        license_file = package.get("license_file")
        result.append(
            Package(
                name=package["name"],
                version=package["version"],
                license=package.get("license") or "",
                repository=package.get("repository") or f"https://crates.io/crates/{package['name']}",
                authors=package.get("authors") or [],
                directory=directory,
                license_file=directory / license_file if license_file else None,
            )
        )
    return sorted(result, key=lambda package: (package.name, package.version))


# NuGet
def nuget_assets(manifest_path):
    # Lets Linux and macOS runners restore WPF and Windows Forms projects; Windows ignores it.
    command = ["dotnet", "restore", str(manifest_path), "-p:EnableWindowsTargeting=true"]
    if (manifest_path.parent / "packages.lock.json").is_file():
        command.append("--locked-mode")
    run_tool(command)
    return json.loads((manifest_path.parent / "obj" / "project.assets.json").read_text(encoding="utf-8"))


def has_shipped_assets(library):
    return any(not path.endswith("_._") for kind in SHIPPED_ASSET_KINDS for path in library.get(kind, {}))


def selected_targets(assets, platforms):
    if not platforms:
        return list(assets["targets"].values())
    targets = [libraries for name, libraries in assets["targets"].items() if name.partition("/")[2] in platforms]
    if not targets:
        raise LicenseError(f"No restored target for {', '.join(platforms)}; set RuntimeIdentifiers in the project")
    return targets


def nuspec_metadata(path):
    elements = {}
    for element in ElementTree.parse(path).getroot().iter():
        elements.setdefault(element.tag.rpartition("}")[2], element)
    return elements


def nuget_package(name, version, directory):
    nuspec = next(directory.glob("*.nuspec"), None)
    if nuspec is None:
        raise LicenseError(f"No .nuspec file for {name} {version} in {directory}")
    metadata = nuspec_metadata(nuspec)
    license_element = metadata.get("license")
    license_expression = ""
    license_file = None
    if license_element is not None and license_element.get("type") == "expression":
        license_expression = (license_element.text or "").strip()
    elif license_element is not None and license_element.get("type") == "file":
        license_file = directory / (license_element.text or "").strip()
        if license_file.is_file():
            detected = detect_licenses(license_file)
            license_expression = next(iter(detected)) if len(detected) == 1 else ""
    repository = metadata.get("repository")
    project_url = metadata.get("projectUrl")
    if project_url is not None and project_url.text:
        source = project_url.text.strip()
    elif repository is not None and repository.get("url"):
        source = repository.get("url")
    else:
        source = f"https://www.nuget.org/packages/{name}"
    authors = metadata.get("authors")
    return Package(
        name=name,
        version=version,
        license=license_expression,
        repository=source,
        authors=[author.strip() for author in (authors.text or "").split(",")] if authors is not None else [],
        directory=directory,
        license_file=license_file,
    )


def nuget_packages(assets, platforms):
    shipped = set()
    for libraries in selected_targets(assets, platforms):
        shipped.update(key for key, library in libraries.items() if library.get("type") == "package" and has_shipped_assets(library))
    folders = [Path(folder) for folder in assets["packageFolders"]]
    result = []
    for key in shipped:
        name, version = key.split("/", 1)
        relative = assets["libraries"][key]["path"]
        directory = next((folder / relative for folder in folders if (folder / relative).is_dir()), None)
        if directory is None:
            raise LicenseError(f"{name} {version}: package not found in the NuGet package folders")
        result.append(nuget_package(name, version, directory))
    return sorted(result, key=lambda package: (package.name.lower(), package.version))


# Packages
def shipped_packages(ecosystem, manifest_path, platforms):
    if ecosystem == "nuget":
        return nuget_packages(nuget_assets(manifest_path), platforms)
    return runtime_packages(cargo_metadata(manifest_path, platforms))


def manifest_for(ecosystem, manifest_path):
    if manifest_path:
        return manifest_path
    if ecosystem in DEFAULT_MANIFESTS:
        return DEFAULT_MANIFESTS[ecosystem]
    raise LicenseError(f"--manifest-path is required for {ecosystem}, for example App/App.csproj")


def attach_stored_files(packages, directory):
    if not directory or not directory.is_dir():
        return
    files = sorted(path for path in directory.iterdir() if path.is_file())
    for package in packages:
        prefix = f"{package.name.lower()}."
        package.stored_files = [path for path in files if path.name.lower().startswith(prefix)]


# Report
def rust_std_package():
    return Package(
        name="Rust standard library",
        version="",
        license="MIT OR Apache-2.0",
        repository="https://github.com/rust-lang/rust",
        authors=["The Rust Project Contributors"],
        directory=Path("<rust-std>"),
    )


def build_sections(packages, notice_paths=None, allowed=PERMISSIVE_LICENSES):
    notice_paths = notice_paths or {}
    sections = {}
    errors = []
    missing = []
    for package in packages:
        if not package.license:
            errors.append(f"{package.name} {package.version}: no license declared")
            continue
        try:
            chosen = choose_licenses(package.license, allowed)
            notices = [read_text(notice) for notice in notice_files(package, notice_paths.get(package.name, ()))]
        except LicenseError as error:
            errors.append(f"{package.name} {package.version}: {error}")
            continue
        for license_id in chosen:
            text = find_text(package, license_id)
            if text is None:
                missing.append((package, license_id))
                continue
            key = (license_id, text)
            section = sections.setdefault(key, Section(license=license_id, text=text))
            section.packages.append(package)
            for notice_text in notices:
                if notice_text != text and notice_text not in section.notices:
                    section.notices.append(notice_text)
    for package, license_id in missing:
        if license_id in NO_NOTICE_LICENSES:
            text = NO_NOTICE_TEXT.format(license=license_id, url=LICENSE_URL.format(license=license_id))
            sections.setdefault((license_id, text), Section(license=license_id, text=text)).packages.append(package)
            continue
        shared = [section for (section_license, _), section in sections.items() if section_license == license_id]
        if license_id == "Apache-2.0" and shared:
            max(shared, key=lambda section: len(section.packages)).packages.append(package)
            continue
        errors.append(f"{package.name} {package.version}: no {license_id} license text found")
    if errors:
        raise LicenseError("\n".join(errors))
    for section in sections.values():
        section.packages.sort(key=lambda package: (package.name, package.version))
    return sorted(sections.values(), key=lambda section: (allowed.index(section.license), section.packages[0].name))


def package_label(package):
    return f"{package.name} {package.version}".strip()


def render(title, sections, source_notes):
    lines = [
        f"{title} - Third-party licenses",
        "=" * len(f"{title} - Third-party licenses"),
        "",
        "This program contains the following third-party components.",
        'For components offered under a choice of licenses (for example "MIT OR Apache-2.0"),',
        "the license listed here is the one chosen.",
        "",
    ]
    for section in sections:
        lines.append(RULE)
        lines.append(", ".join(package_label(package) for package in section.packages))
        lines.append(f"License: {section.license}")
        sources = sorted({package.repository for package in section.packages})
        for index, source in enumerate(sources):
            lines.append(f"{'Source:' if index == 0 else '       '} {source}")
        for package in section.packages:
            note = source_notes.get(package.name)
            if note:
                lines.append(f"Note:   {package.name}: {note}")
        lines.append("")
        lines.append(section.text.rstrip())
        for notice in section.notices:
            lines.append("")
            lines.append(notice.rstrip())
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


# Main
def name_and_value(text):
    name, separator, value = text.partition("=")
    if not separator or not name.strip():
        raise argparse.ArgumentTypeError(f"expected NAME=VALUE, got {text!r}")
    return name, value


def main(arguments=None):
    parser = argparse.ArgumentParser(description="Check and collect the licenses of third-party packages (Cargo or NuGet).")
    parser.add_argument("--ecosystem", choices=ECOSYSTEMS, default="cargo")
    parser.add_argument("--manifest-path", type=Path, help="Cargo.toml (default) or the .csproj of the program")
    parser.add_argument("--license-dir", type=Path, help="Folder with license and notice texts named <package>.*")
    parser.add_argument("--platform", action="append", default=[])
    parser.add_argument(
        "--project-license",
        default=DEFAULT_PROJECT_LICENSE,
        help=f"SPDX identifier of the program's own license (default: {DEFAULT_PROJECT_LICENSE})",
    )
    parser.add_argument("--title", default="This program")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--rust-std", action="store_true")
    parser.add_argument("--source-note", action="append", default=[], type=name_and_value, metavar="CRATE=TEXT")
    parser.add_argument(
        "--notice-file",
        action="append",
        default=[],
        type=name_and_value,
        metavar="CRATE=PATH",
        help="Extra notice file inside a crate",
    )
    parser.add_argument("--append", action="append", default=[], type=Path, metavar="FILE")
    options = parser.parse_args(arguments)

    source_notes = dict(options.source_note)
    notice_paths = {}
    for name, relative in options.notice_file:
        notice_paths.setdefault(name, []).append(relative)
    try:
        allowed = allowed_licenses(options.project_license)
        packages = shipped_packages(options.ecosystem, manifest_for(options.ecosystem, options.manifest_path), options.platform)
        if options.rust_std:
            packages.append(rust_std_package())
        attach_stored_files(packages, options.license_dir)
        sections = build_sections(packages, notice_paths, allowed)
    except LicenseError as error:
        print(f"License check failed:\n{error}", file=sys.stderr)
        return 1

    if options.output:
        options.output.parent.mkdir(parents=True, exist_ok=True)
        report = render(options.title, sections, source_notes)
        for appended in options.append:
            report += "\n" + "=" * 72 + "\n\n" + read_text(appended)
        options.output.write_text(report, encoding="utf-8", newline="\n")
    print(f"License check passed: {len(packages)} components")
    return 0


if __name__ == "__main__":
    sys.exit(main())
