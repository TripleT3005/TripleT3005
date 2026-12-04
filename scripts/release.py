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
VIRUSTOTAL_URL = "https://www.virustotal.com/gui/file/{hash}"
DISCORD_DESCRIPTION_LIMIT = 4000
DISCORD_COLOR = 0x2F6B4E
ICON_PATH = Path("assets/icons/icon-256.png")


# Types
class ReleaseError(Exception):
    pass


# Versions
def cargo_version(path):
    manifest = tomllib.loads(path.read_text(encoding="utf-8"))
    version = manifest.get("package", {}).get("version")
    if isinstance(version, str):
        return version
    if version is None and "package" not in manifest:
        version = {"workspace": True}
    if isinstance(version, dict) and version.get("workspace"):
        for directory in [path.parent, *path.parent.parents]:
            candidate = directory / "Cargo.toml"
            if not candidate.is_file():
                continue
            workspace = tomllib.loads(candidate.read_text(encoding="utf-8")).get("workspace", {})
            if isinstance(workspace.get("package", {}).get("version"), str):
                return workspace["package"]["version"]
    raise ReleaseError(f"{path} has no package version")


def msbuild_version(path):
    for element in ElementTree.parse(path).getroot().iter():
        if element.tag.rpartition("}")[2] == "Version" and (element.text or "").strip():
            return element.text.strip()
    raise ReleaseError(f"{path} has no <Version>")


def npm_version(path):
    version = json.loads(path.read_text(encoding="utf-8")).get("version")
    if not isinstance(version, str):
        raise ReleaseError(f"{path} has no version")
    return version


def read_version(path):
    if not path.is_file():
        raise ReleaseError(f"{path} does not exist")
    if path.name == "Cargo.toml":
        return cargo_version(path)
    if path.name == "package.json":
        return npm_version(path)
    if path.suffix in {".csproj", ".props", ".fsproj", ".vbproj"}:
        return msbuild_version(path)
    raise ReleaseError(f"Unknown manifest {path}; use Cargo.toml, package.json, a project file or a .props file")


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
    tag = f"{options.tag_prefix}{version}"
    released = release_exists(tag, options.repository) if options.repository else False
    check_changelog(options.changelog.read_text(encoding="utf-8"), version, released)
    write_outputs({"version": version, "tag": tag, "exists": str(released).lower(), "prerelease": str(is_prerelease(version)).lower()})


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
        print(f"::error::{error}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
