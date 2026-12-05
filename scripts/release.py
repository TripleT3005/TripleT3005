#!/usr/bin/env python3
import argparse
import json
import os
import re
import subprocess
import sys
import tomllib
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote
from xml.etree import ElementTree

# Constants
SECTION_PATTERN = re.compile(r"^## \[([^\]]+)\]")
UNRELEASED = "Unreleased"
DATE_SUFFIX_PATTERN = re.compile(r" - (\d{4}-\d{2}-\d{2})")
CATEGORIES = {
    "English": ["Added", "Changed", "Deprecated", "Removed", "Fixed", "Security"],
    "Deutsch": ["Neu", "Geändert", "Veraltet", "Entfernt", "Behoben", "Sicherheit"],
}
MSBUILD_SUFFIXES = {".csproj", ".props", ".fsproj", ".vbproj"}
VIRUSTOTAL_URL = "https://www.virustotal.com/gui/file/{hash}"
DISCORD_DESCRIPTION_LIMIT = 4000
DISCORD_COLOR = 0x2F6B4E
ICON_PATH = Path("assets/icons/icon-256.png")


# Types
class ReleaseError(Exception):
    pass


# Manifests
def cargo_manifest(path):
    return tomllib.loads(path.read_text(encoding="utf-8"))


def cargo_field(path, field):
    manifest = cargo_manifest(path)
    value = manifest.get("package", {}).get(field)
    if isinstance(value, str):
        return value
    if value is None and "package" not in manifest:
        value = {"workspace": True}
    if isinstance(value, dict) and value.get("workspace"):
        for directory in [path.parent, *path.parent.parents]:
            candidate = directory / "Cargo.toml"
            if not candidate.is_file():
                continue
            inherited = cargo_manifest(candidate).get("workspace", {}).get("package", {}).get(field)
            if isinstance(inherited, str):
                return inherited
    return None


def msbuild_files(path):
    # MSBuild imports the nearest Directory.Build.props above a project file automatically.
    yield path
    if path.name == "Directory.Build.props":
        return
    for directory in [path.parent.absolute(), *path.parent.absolute().parents]:
        candidate = directory / "Directory.Build.props"
        if candidate.is_file():
            yield candidate
            return


def msbuild_property(path, name):
    for file in msbuild_files(path):
        for element in ElementTree.parse(file).getroot().iter():
            if element.tag.rpartition("}")[2] == name and (element.text or "").strip():
                return element.text.strip()
    return None


def json_manifest(path):
    return json.loads(path.read_text(encoding="utf-8"))


def json_version(path):
    manifest = json_manifest(path)
    version = manifest.get("version")
    if not isinstance(version, str):
        raise ReleaseError(f"{path} has no version")
    if path.name == "package-lock.json":
        root = manifest.get("packages", {}).get("", {}).get("version", version)
        if root != version:
            raise ReleaseError(f"{path} has the version {version} at the top but {root} for the root package")
    return version


def npm_url(value):
    if isinstance(value, dict):
        value = value.get("url")
    if not isinstance(value, str):
        return None
    return re.sub(r"\.git$", "", re.sub(r"^git\+", "", value))


def manifest_kind(path):
    if path.name == "Cargo.toml":
        return "cargo"
    if path.name in {"package.json", "package-lock.json", "manifest.json"}:
        return "json"
    if path.suffix in MSBUILD_SUFFIXES:
        return "msbuild"
    raise ReleaseError(f"Unknown manifest {path}; use Cargo.toml, package.json, package-lock.json, manifest.json, a project file or a .props file")


def read_version(path):
    if not path.is_file():
        raise ReleaseError(f"{path} does not exist")
    kind = manifest_kind(path)
    if kind == "cargo":
        version = cargo_field(path, "version")
    elif kind == "json":
        return json_version(path)
    else:
        version = msbuild_property(path, "Version")
    if version is None:
        raise ReleaseError(f"{path} has no version")
    return version


def read_addresses(path):
    kind = manifest_kind(path)
    if kind == "cargo":
        return cargo_field(path, "repository") or "", cargo_field(path, "homepage") or ""
    if kind == "msbuild":
        return msbuild_property(path, "RepositoryUrl") or "", msbuild_property(path, "PackageProjectUrl") or ""
    manifest = json_manifest(path)
    homepage = manifest.get("homepage_url" if path.name == "manifest.json" else "homepage")
    return npm_url(manifest.get("repository")) or "", homepage if isinstance(homepage, str) else ""


def check_extra_manifests(paths, version):
    for path in paths:
        found = read_version(path)
        if found != version:
            raise ReleaseError(f"{path} has the version {found}, but the manifest has {version}")


def is_prerelease(version):
    return version.startswith("0.") or "-" in version


# Changelog
def sections(text):
    result = []
    for line in text.splitlines():
        match = SECTION_PATTERN.match(line)
        if match:
            result.append([match.group(1), []])
        elif result:
            result[-1][1].append(line)
    return [(name, "\n".join(lines).strip()) for name, lines in result]


def release_notes(text, version):
    for name, body in sections(text):
        if name == version:
            if not body:
                raise ReleaseError(f"The changelog section for {version} is empty")
            return body + "\n"
    raise ReleaseError(f"The changelog has no section for {version}")


def check_changelog(text, version, released):
    versions = [(name, body) for name, body in sections(text) if name != UNRELEASED]
    if not versions:
        raise ReleaseError("The changelog has no version section")
    if versions[0][0] != version:
        raise ReleaseError(f"The newest changelog section is {versions[0][0]}, but the manifest has {version}")
    release_notes(text, version)
    unreleased = next((body for name, body in sections(text) if name == UNRELEASED), "")
    if not released and unreleased:
        raise ReleaseError(f"The changelog still has entries under [{UNRELEASED}]; move them into the section for {version}")


def check_heading(name, rest):
    if name == UNRELEASED:
        return [] if not rest.strip() else [f"[{UNRELEASED}] has text after the heading"]
    match = DATE_SUFFIX_PATTERN.fullmatch(rest)
    if not match:
        return [f"[{name}] needs the heading '## [{name}] - YYYY-MM-DD'"]
    try:
        datetime.strptime(match.group(1), "%Y-%m-%d")
    except ValueError:
        return [f"[{name}] has the invalid date {match.group(1)}"]
    return []


def check_section(name, lines):
    errors = []
    languages = {}
    language = None
    text_outside = False
    for line in lines:
        if line.startswith("### ") and not line.startswith("####"):
            heading = line[4:].strip()
            if heading not in CATEGORIES:
                errors.append(f"[{name}] has the unknown heading '{line}'; use ### English and ### Deutsch")
                language = None
            elif heading in languages:
                errors.append(f"[{name}] has ### {heading} twice")
            else:
                if languages and heading == "English":
                    errors.append(f"[{name}] has ### English after ### Deutsch")
                language = heading
                languages[language] = []
        elif line.startswith("#### "):
            category = line[5:].strip()
            if language is None:
                errors.append(f"[{name}] has '{line}' outside ### English and ### Deutsch")
            elif category not in CATEGORIES[language]:
                errors.append(f"[{name}] has the unknown {language} category '{category}'; use {', '.join(CATEGORIES[language])}")
            else:
                index = CATEGORIES[language].index(category)
                if languages[language] and index <= languages[language][-1]:
                    errors.append(f"[{name}] lists {language} categories out of order or twice at '{category}'; use {', '.join(CATEGORIES[language])}")
                languages[language].append(index)
        elif line.strip() and language is None and not text_outside:
            text_outside = True
            errors.append(f"[{name}] has text outside ### English and ### Deutsch")
    if not any(line.strip() for line in lines):
        return errors if name == UNRELEASED else [*errors, f"[{name}] is empty"]
    missing = [heading for heading in CATEGORIES if heading not in languages]
    if missing:
        errors.append(f"[{name}] has no ### {' and no ### '.join(missing)}")
    elif sorted(languages["English"]) != sorted(languages["Deutsch"]):
        errors.append(f"[{name}] has different categories in English and Deutsch")
    return errors


def check_changelog_format(text):
    errors = []
    found = []
    for line in text.splitlines():
        if line.startswith("## "):
            match = SECTION_PATTERN.match(line)
            if match:
                errors.extend(check_heading(match.group(1), line[match.end() :]))
                found.append((match.group(1), []))
            else:
                errors.append(f"'{line}' is not a version heading; use '## [x.y.z] - YYYY-MM-DD'")
        elif found:
            found[-1][1].append(line)
    for name, lines in found:
        errors.extend(check_section(name, lines))
    if errors:
        raise ReleaseError("\n".join(errors))


# GitHub
def release_exists(tag, repository):
    command = ["gh", "release", "view", tag, "--repo", repository, "--json", "tagName"]
    result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8")
    if result.returncode == 0:
        return True
    if "release not found" in result.stderr.lower():
        return False
    raise ReleaseError(f"Could not look up release {tag}: {result.stderr.strip()}")


def write_outputs(values):
    lines = "".join(f"{key}={value}\n" for key, value in values.items())
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as file:
            file.write(lines)
    print(lines, end="")


# VirusTotal
def scan_notes(notes, files, today=None):
    today = today or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    lines = [notes.rstrip(), "", "---", "", "### VirusTotal Scan Report", f"Scanned on: {today}", ""]
    for path in files:
        digest = Path(f"{path}.sha256").read_text(encoding="utf-8").split()[0]
        lines.append(f"- **{Path(path).name}:** [Scan Report]({VIRUSTOTAL_URL.format(hash=digest)})")
    return "\n".join(lines) + "\n"


# Discord
def discord_notes(section):
    lines = section.splitlines()
    german = next((index for index, line in enumerate(lines) if re.fullmatch(r"### Deutsch\s*", line)), None)
    if german is not None:
        end = next((index for index in range(german + 1, len(lines)) if lines[index].startswith("### ")), len(lines))
        lines = lines[german + 1 : end]
    text = "\n".join(re.sub(r"^#{3,6} +(.*)$", r"**\1**", line) for line in lines)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def shorten(notes, release_url):
    if len(notes) <= DISCORD_DESCRIPTION_LIMIT:
        return notes
    more = f"\n\n[Alle Änderungen]({release_url})"
    cut = re.sub(r"\n[^\n]*\Z", "", notes[: DISCORD_DESCRIPTION_LIMIT - len(more)])
    return f"{cut}\n…{more}"


def discord_payload(changelog, repository, title, version, tag, page="", image="", icon_url="", role="", now=None):
    body = next((body for name, body in sections(changelog) if name == version), None)
    if body is None:
        raise ReleaseError(f"The changelog has no section for {version}")
    notes = discord_notes(body)
    repository_url = f"https://github.com/{repository}"
    release_url = f"{repository_url}/releases/tag/{quote(tag, safe='')}"
    prerelease = is_prerelease(version)
    fields = [{"name": "Download", "value": f"[GitHub Release]({release_url})", "inline": True}]
    if page:
        fields.append({"name": "Projektseite", "value": f"[ckass.de](https://ckass.de/{page}/de/)", "inline": True})
    fields.append({"name": "Quellcode", "value": f"[GitHub]({repository_url})", "inline": True})
    embed = {
        "title": f"{title} (Vorabversion)" if prerelease else title,
        "url": release_url,
        "description": shorten(notes, release_url) or "Keine Änderungen eingetragen.",
        "color": DISCORD_COLOR,
        "fields": fields,
    }
    thumbnail = image or icon_url
    if thumbnail:
        embed["thumbnail"] = {"url": thumbnail}
    embed["footer"] = {"text": repository}
    embed["timestamp"] = (now or datetime.now(timezone.utc)).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    return {
        "content": f"<@&{role}>" if role else "",
        "allowed_mentions": {"parse": [], "roles": [role] if role else []},
        "embeds": [embed],
    }


# Commands
def command_version(options):
    version = read_version(options.manifest_path)
    check_extra_manifests(options.extra_manifest, version)
    changelog = options.changelog.read_text(encoding="utf-8")
    if options.changelog_format:
        check_changelog_format(changelog)
    tag = f"{options.tag_prefix}{version}"
    released = release_exists(tag, options.repository) if options.repository else False
    check_changelog(changelog, version, released)
    repository_url, homepage_url = read_addresses(options.manifest_path)
    write_outputs(
        {
            "version": version,
            "tag": tag,
            "exists": str(released).lower(),
            "prerelease": str(is_prerelease(version)).lower(),
            "repository-url": repository_url,
            "homepage-url": homepage_url,
        }
    )


def command_notes(options):
    notes = release_notes(options.changelog.read_text(encoding="utf-8"), options.version)
    if options.extra:
        notes += f"\n{options.extra.strip()}\n"
    options.output.write_text(notes, encoding="utf-8", newline="\n")


def command_scan_notes(options):
    notes = options.notes.read_text(encoding="utf-8")
    options.output.write_text(scan_notes(notes, options.files), encoding="utf-8", newline="\n")


def command_discord(options):
    icon_url = ""
    if options.commit and ICON_PATH.is_file():
        icon_url = f"https://raw.githubusercontent.com/{options.repository}/{options.commit}/{ICON_PATH.as_posix()}"
    role = options.prerelease_role if is_prerelease(options.version) else options.release_role
    payload = discord_payload(
        options.changelog.read_text(encoding="utf-8"),
        options.repository,
        options.title,
        options.version,
        options.tag,
        page=options.page,
        image=options.image,
        icon_url=icon_url,
        role=role,
    )
    options.output.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


# Main
def main(arguments=None):
    parser = argparse.ArgumentParser(description="Version and release notes checks for releases.")
    commands = parser.add_subparsers(dest="command", required=True)

    version = commands.add_parser("version", help="Read the version, check the changelog and look up the release")
    version.add_argument("--manifest-path", type=Path, default=Path("Cargo.toml"))
    version.add_argument("--changelog", type=Path, default=Path("CHANGELOG.md"))
    version.add_argument("--tag-prefix", default="v")
    version.add_argument("--repository", help="owner/name; without it the release counts as new")
    version.add_argument("--extra-manifest", type=Path, action="append", default=[], help="Further file that must have the same version; repeatable")
    version.add_argument("--changelog-format", action="store_true", help="Also check headings, languages and categories of every changelog section")
    version.set_defaults(handler=command_version)

    notes = commands.add_parser("notes", help="Write the changelog section of a version")
    notes.add_argument("--version", required=True)
    notes.add_argument("--changelog", type=Path, default=Path("CHANGELOG.md"))
    notes.add_argument("--extra", default="")
    notes.add_argument("--output", type=Path, required=True)
    notes.set_defaults(handler=command_notes)

    scanned = commands.add_parser("scan-notes", help="Append VirusTotal links to release notes")
    scanned.add_argument("--notes", type=Path, required=True)
    scanned.add_argument("--output", type=Path, required=True)
    scanned.add_argument("files", nargs="+")
    scanned.set_defaults(handler=command_scan_notes)

    discord = commands.add_parser("discord", help="Write the Discord webhook message for a release")
    discord.add_argument("--repository", required=True, help="owner/name")
    discord.add_argument("--title", required=True)
    discord.add_argument("--version", required=True)
    discord.add_argument("--tag", required=True)
    discord.add_argument("--changelog", type=Path, default=Path("CHANGELOG.md"))
    discord.add_argument("--page", default="", help="Project page on ckass.de")
    discord.add_argument("--image", default="", help="Thumbnail URL; defaults to the icon of the repository")
    discord.add_argument("--commit", default="", help="Commit for the icon URL")
    discord.add_argument("--release-role", default="")
    discord.add_argument("--prerelease-role", default="")
    discord.add_argument("--output", type=Path, required=True)
    discord.set_defaults(handler=command_discord)

    options = parser.parse_args(arguments)
    try:
        options.handler(options)
    except ReleaseError as error:
        for line in str(error).splitlines():
            print(f"::error::{line}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
