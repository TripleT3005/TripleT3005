# Shared actions

[English](#english) · [Deutsch](#deutsch)

## English

Composite actions used by the CI and release workflows of my Rust, .NET and web projects. The scripts they run live in [`scripts`](../scripts) and can also be run locally with Python 3.11 or newer. Some import each other (for example `dependency_updates.py` uses `third_party_licenses.py`), so for a local run fetch the whole folder rather than single files.

### third-party-licenses

Checks that every crate or NuGet package the program ships has an allowed license and, with `output`, collects all license texts into one file. NuGet packages count as shipped if they bring runtime, native or resource files; build-only packages are skipped.

```yaml
- uses: TripleT3005/TripleT3005/actions/third-party-licenses@main
  with:
    title: TrayReveal
    platforms: x86_64-pc-windows-msvc
    rust-std: "true"
    output: THIRD-PARTY-LICENSES.txt
```

For .NET, set `ecosystem` and the project file; the action runs `dotnet restore` itself (in locked mode if `packages.lock.json` exists). Packages that ship no license text get it from `license-dir`, as files named `PACKAGE.*`; files with `NOTICE` in the name count as notices.

```yaml
- uses: TripleT3005/TripleT3005/actions/third-party-licenses@main
  with:
    ecosystem: nuget
    manifest-path: Synopio/Synopio.csproj
    license-dir: licenses
    title: Synopio
    output: THIRD-PARTY-LICENSES.txt
```

`project-license` (default `MIT`) names the program's own license. The check only accepts packages whose licenses are compatible with it and fails for a project license that has no compatibility list yet (see `ALLOWED_BY_PROJECT_LICENSE` in [`third_party_licenses.py`](../scripts/third_party_licenses.py); MIT, Apache-2.0, BSD, ISC, Zlib and GPL-3.0 are listed). Set it in every project that is not MIT licensed, for example `GPL-3.0-or-later`. A GPL-3.0 project may also ship components under LGPL-2.1, LGPL-3.0, GPL-2.0-or-later and GPL-3.0, but not GPL-2.0-only or AGPL-3.0. License texts are recognized regardless of line breaks and comment markers; a GNU text alone counts as the "only" variant, since "or later" is only stated in the source files.

Further inputs: `platforms` (target triples or runtime identifiers), `notice-files` (`PACKAGE=PATH`), `source-notes` (`PACKAGE=TEXT`) and `append`; lists take one entry per line. Files in a crate's top folder with `notice` in the name (any case, e.g. `NOTICE`, `NOTICES.md`, `THIRDPARTYNOTICES`) are included as notices automatically; `notice-files` is only needed for other files, and a notice listed both ways appears once.

### dependency-updates

Fails if the changelog section of `version` does not mention every Dependabot update of a shipped crate or NuGet package since the last release tag. Needs the full Git history (`fetch-depth: 0`).

```yaml
- uses: TripleT3005/TripleT3005/actions/dependency-updates@main
  with:
    version: 1.2.0
    platforms: x86_64-pc-windows-msvc
```

Further inputs: `ecosystem` and `manifest-path` (as above), `repository`, `changelog` and `tag-pattern`.

Locally, `python scripts/dependency_updates.py` lists the updates since the last release and suggests the changelog entry.

### release-version

Reads the version from `Cargo.toml` (also workspace versions), `package.json`, the `manifest.json` of a browser extension, a project file or a `.props` file (for a project file also from the nearest `Directory.Build.props`), checks that the newest changelog section has that version and, for a new version, that `[Unreleased]` is empty. Outputs `version`, `tag`, `exists`, `prerelease` (0.x or a suffix such as `-beta.1`) as well as `repository-url` and `homepage-url` from the manifest (`repository` and `homepage`, `RepositoryUrl` and `PackageProjectUrl`, `homepage_url` in `manifest.json`; empty if missing).

```yaml
- id: version
  uses: TripleT3005/TripleT3005/actions/release-version@main
  with:
    manifest-path: Cargo.toml
```

`extra-manifests` lists further files that must have the same version, one per line, for example `package.json` and `package-lock.json` (both its version entries are checked). With `changelog-format: "true"` every changelog section must also have the heading `## [x.y.z] - YYYY-MM-DD`, a `### English` and a `### Deutsch` part and, in both, the same categories in this order: Added, Changed, Deprecated, Removed, Fixed, Security and Neu, Geändert, Veraltet, Entfernt, Behoben, Sicherheit. Locally: `python scripts/release.py version --manifest-path Cargo.toml --changelog-format`.

Further inputs: `changelog` and `tag-prefix` (default `v`, for example `firmware-v` for a second release line).

### publish-release

Adds a `.sha256` file for every release file, takes the release notes from the changelog section of `version`, creates a build provenance attestation for every release file including the `.sha256` files (public repositories only, check with `gh attestation verify FILE --repo OWNER/NAME`), creates the release and adds VirusTotal scan links (files over 32 MB go through the upload address VirusTotal hands out for them). The uploads keep to the 4 requests per minute of the free VirusTotal API (one every 15 seconds, retries with a pause after errors). Without `vt-api-key` the scan is skipped with a warning; if an upload still fails, the release stays as published, the job only warns and the notes link the files that were uploaded. With `dry-run: "true"` it only prepares files and notes, for pull requests. The job needs `contents: write`, `id-token: write` and `attestations: write`.

```yaml
- uses: TripleT3005/TripleT3005/actions/publish-release@main
  with:
    version: ${{ needs.version.outputs.version }}
    tag: ${{ needs.version.outputs.tag }}
    files: |
      dist/*.zip
      dist/*.exe
    vt-api-key: ${{ secrets.VT_API_KEY }}
    dry-run: ${{ github.event_name == 'pull_request' }}
```

Further inputs: `title` (default: the tag), `changelog`, `extra-notes` and `latest` (pre-releases are never marked as the latest release). Outputs `files`, the published files with their `.sha256` files, one per line.

### inno-setup

Builds a Windows installer with Inno Setup 7 or 6 (the GitHub Windows images include Inno Setup 6; if a runner has neither, it is installed with Chocolatey, which GitHub preinstalls on its Windows runners), passes `version` as `AppVersion` and checks that every file in `check-files` has this product version. Runs on Windows runners only; outputs `compiler`.

```yaml
- uses: TripleT3005/TripleT3005/actions/inno-setup@main
  with:
    script: installer/TrayReveal.iss
    version: ${{ needs.version.outputs.version }}
    defines: |
      AppUrl=https://github.com/TripleT3005/TrayReveal
    check-files: |
      dist/TrayReveal-${{ needs.version.outputs.version }}-windows-x64-setup.exe
      target/release/trayreveal.exe
```

`defines` takes further preprocessor values as `NAME=VALUE`, one per line.

### inno-setup-test

Installs and uninstalls an Inno Setup installer silently and compares what it creates and leaves behind: Start menu and desktop entries of the user and of all users, `HKCU\Software` (without `Microsoft` and `Policies`), `HKLM\Software\Classes` (top level), the uninstall entries and the `Run` autostart values. Runs on Windows runners only, needs no administrator rights for the default runs and each run uses its own temporary program folder via `/DIR`.

1. `/CURRENTUSER /NOICONS /TASKS=""`: no shortcut and no autostart entry may appear, an uninstall entry must.
2. `/CURRENTUSER` with `tasks` (or the installer's default tasks): an uninstall entry and, unless `start-menu: "false"`, a Start menu entry must appear.
3. With `all-users: "true"` the same with `/ALLUSERS`.

After each run the uninstaller must remove everything again, including empty registry keys, and the program folder must be gone. All problems are reported together; the setup log is printed if the setup fails.

```yaml
- uses: TripleT3005/TripleT3005/actions/inno-setup-test@main
  with:
    installer: dist/Synopio-${{ needs.version.outputs.version }}-windows-x64-setup.exe
    tasks: fileassociation,desktopicon
    all-users: "true"
```

Use a test like this in the release workflow, also in the dry run of pull requests. Settings the program itself writes when it runs are not covered, as the installer test never starts it.

### linux-packages

Builds a `.deb` and an `.rpm` from a folder that holds the files as installed (`STAGE/usr/bin/…`). The project stages its own files and keeps its own templates. `installer/linux/control` and the spec file use the placeholders `APP_VERSION`, `INSTALLED_SIZE` (deb only) and, with `linked-binaries`, `LINKED_LIBRARIES` (from `dpkg-shlibdeps`). The spec's `%install` copies `%{_sourcedir}/root`. A `-` in the version becomes `~`, so that pre-releases sort before the release. With `glibc-max`, every ELF file in both packages and in `check-files` must not need a newer glibc, and neither may the `.deb` dependency on `libc6` or the `.rpm` requirements. Missing tools (dpkg-dev, rpm, cpio, binutils) are installed with apt. Outputs `deb`, `rpm` and `package-version`.

```yaml
- id: linux-packages
  uses: TripleT3005/TripleT3005/actions/linux-packages@main
  with:
    name: hoplix
    version: ${{ needs.version.outputs.version }}
    stage: ${{ runner.temp }}/package/root
    control: installer/linux/control
    spec: installer/linux/hoplix.spec
    replacements: APP_URL=${{ env.REPOSITORY_URL }}
    linked-binaries: |
      usr/bin/hoplix
      usr/bin/hoplix-cli
    glibc-max: "2.35"
    check-files: |
      target/release/hoplix
      target/release/hoplix-cli
```

`replacements` takes further placeholders as `KEY=VALUE`, one per line. The glibc limit only holds if the program is built on a system with that glibc, for example in an `ubuntu:22.04` container.

After building, the action always checks that both packages carry the package version. Further checks, each with one entry per line:

- `required-files`: installed paths both packages must contain.
- `license-files`: license files both packages must contain; the `.rpm` must mark them as `%license`, because systems that install no documentation (`tsflags=nodocs`, the default in Fedora container images) skip other files under `/usr/share/doc`.
- `rpm-requires`: libraries the `.rpm` must require, for example `libudev.so.1`.
- `install-test: "true"`: installs the `.deb` with apt (with `sudo` unless running as root), checks that every file from `required-files` and `license-files` exists and is not empty, that files under `/usr/bin` are executable, that the `linked-binaries` miss no library and that `.desktop` files pass `desktop-file-validate`, then removes the package again. In Ubuntu container images it deletes `/etc/dpkg/dpkg.cfg.d/excludes` first, which would leave out `/usr/share/doc`. Checks of the program itself, such as starting it, stay in the project.

```yaml
    required-files: |
      /usr/bin/hoplix
      /usr/share/applications/hoplix.desktop
    license-files: |
      /usr/share/doc/hoplix/LICENSE
      /usr/share/doc/hoplix/THIRD-PARTY-LICENSES.txt
    rpm-requires: libxkbcommon.so.0
    install-test: "true"
```

### rust-minimum-version

Installs the Rust version from `rust-version` and runs `cargo check` with it. In a workspace it takes the highest `rust-version` of all members. Fails if no package sets one. Outputs `version`. System libraries the build needs are installed by the project beforehand.

```yaml
- uses: TripleT3005/TripleT3005/actions/rust-minimum-version@main
  with:
    args: --workspace --all-targets --locked
```

Inputs: `working-directory` (folder with the `Cargo.toml`, default `.`) and `args` (default `--all-targets --locked`).

### dotnet-minimum-sdk

Installs exactly the SDK from `global.json`, sets `rollForward` there to `disable` for the rest of the job and checks that `dotnet --version` matches. Restore, build and test with this SDK stay in the project's workflow. Outputs `version`.

```yaml
- uses: TripleT3005/TripleT3005/actions/dotnet-minimum-sdk@main
- run: dotnet restore Synopio.slnx --locked-mode
- run: dotnet build Synopio.slnx --no-restore -c Release -warnaserror
```

Input: `global-json` (default `global.json`).

### archive

Packs files into a `.zip` or `.tar.gz` with one top folder of the same name and then checks that the required files are inside. Each line of `files` is `SOURCE` or `SOURCE=TARGET`, relative to the workspace: a file, a folder (packed with everything below it) or a glob pattern. Without a target, an entry keeps its file or folder name; a target ending in `/` is a folder; any other target renames the file. Two sources for the same target, targets outside the archive and sources that do not exist or match nothing make it fail. The tar file stores no user or group names, and executable bits are kept on Linux and macOS. Outputs `archive`.

```yaml
- id: archive
  uses: TripleT3005/TripleT3005/actions/archive@main
  with:
    name: Hoplix-${{ needs.version.outputs.version }}-linux-x64
    files: |
      target/release/hoplix
      lang
      LICENSE
      THIRD-PARTY-LICENSES.txt
      README.md=docs/
    required: |
      hoplix
      lang/en.lang
      LICENSE
      THIRD-PARTY-LICENSES.txt
```

Inputs: `required` (paths inside the top folder, one per line), `format` (`zip` or `tar.gz`, default `zip` on Windows runners and `tar.gz` on the others) and `output` (default `dist`). `required` is what the archive must contain, regardless of where the files came from.

### macos-app

Builds an `.app` bundle on a macOS runner, signs it ad hoc and packs it with an `Applications` link into a `.dmg`. The Info.plist template sets the names: `CFBundleName` names the bundle and the volume, `CFBundleExecutable` the program in `Contents/MacOS`, `CFBundleIconFile` the icon in `Contents/Resources` (`.icns` is added if missing). `APP_VERSION` in the template becomes the version. Before building, it checks that the bundle keys are set, that `CFBundlePackageType` is `APPL` and that both version keys carry the version. Afterwards it verifies the signature and the image, mounts it and checks that every file arrived. `executable` and `icon` may be glob patterns that must match exactly one file, for example an icon that `build.rs` writes. `resources` and `files` take `SOURCE` or `SOURCE=TARGET` like `archive`. Outputs `dmg`.

```yaml
- uses: TripleT3005/TripleT3005/actions/macos-app@main
  with:
    name: StreamXtras-${{ needs.version.outputs.version }}-macos-arm64
    version: ${{ needs.version.outputs.version }}
    executable: companion/target/release/streamxtras
    icon: companion/target/release/StreamXtras.icns
    resources: web
    files: |
      LICENSE
      THIRD-PARTY-LICENSES.txt
      README.md
      CHANGELOG.md
```

Inputs: `info-plist` (default `installer/macos/Info.plist`) and `output` (default `dist`). The ad-hoc signature is not a Developer ID signature; Gatekeeper still asks on the first start.

### languages

Checks the `.lang` files and the language tables in `LANGUAGES.md`. The program's own code that reads the files stays in the project. Checked for every file:

- Header: title `# <App> language file: <English name> (<code>)` with the same app in all files, `# Category:` `standard`, `dialect` or `fun`, the AI notice, the link to `<repository>/issues` and exactly one `# Reviewed by:` line with `-` or GitHub user names as `@name, @name`.
- The file name is a BCP 47 code (`de`, `pt-BR`, `zh-Hans`, `nds`, `de-x-amtsdt`).
- `language.name` is set, `language.fallback` names an existing file without a loop, `language.direction` is only `rtl`.
- Each line is `key = text`, no key twice, every key exists in `en.lang`, and placeholders such as `{name}` match the English text.

The tables between `<!-- languages:start -->` and `<!-- languages:end -->` are generated from the headers, one per category, sorted by code; the text around them stays as written. The CI fails if they are out of date. In pull requests, the action lists the new and changed texts of files with a reviewer in the job summary, compared with the base branch; this is a notice, not an error.

```yaml
- uses: TripleT3005/TripleT3005/actions/languages@main
  with:
    name-column: Name in the menu
    repository: ${{ steps.version.outputs.repository-url }}
```

Inputs: `lang` (default `lang`), `document` (default `LANGUAGES.md`), `name-column` (default `Name in the app`), `repository`, `extra-keys` (key patterns allowed without an English text, one per line, for example `layout.*`) and `strict-escapes` (`true` allows a backslash only as `\\` or `\n`, for parsers that read both).

To update the tables locally (PowerShell):

```powershell
Invoke-WebRequest https://raw.githubusercontent.com/TripleT3005/TripleT3005/main/scripts/languages.py -OutFile "$env:TEMP\languages.py" -UseBasicParsing
python "$env:TEMP\languages.py" --name-column "Name in the menu" --write
```

### Changes

The projects use `@main`, so changes take effect everywhere at once. Keep inputs and behavior backward compatible.

## Deutsch

Composite Actions für die CI- und Release-Workflows meiner Rust-, .NET- und Web-Projekte. Die Skripte, die sie ausführen, liegen in [`scripts`](../scripts) und lassen sich auch lokal mit Python 3.11 oder neuer starten. Einige binden einander ein (z. B. nutzt `dependency_updates.py` die `third_party_licenses.py`), daher für einen lokalen Aufruf den ganzen Ordner holen statt einzelner Dateien.

### third-party-licenses

Prüft, ob jede Crate und jedes NuGet-Paket, das das Programm mitliefert, eine erlaubte Lizenz hat, und sammelt mit `output` alle Lizenztexte in einer Datei. NuGet-Pakete gelten als mitgeliefert, wenn sie Laufzeit-, native oder Ressourcendateien mitbringen; reine Build-Pakete werden übersprungen.

```yaml
- uses: TripleT3005/TripleT3005/actions/third-party-licenses@main
  with:
    title: TrayReveal
    platforms: x86_64-pc-windows-msvc
    rust-std: "true"
    output: THIRD-PARTY-LICENSES.txt
```

Für .NET `ecosystem` und die Projektdatei angeben; die Action führt `dotnet restore` selbst aus (im Locked Mode, wenn es eine `packages.lock.json` gibt). Pakete ohne eigenen Lizenztext bekommen ihn aus `license-dir`, als Dateien namens `PAKET.*`; Dateien mit `NOTICE` im Namen gelten als Hinweisdateien.

```yaml
- uses: TripleT3005/TripleT3005/actions/third-party-licenses@main
  with:
    ecosystem: nuget
    manifest-path: Synopio/Synopio.csproj
    license-dir: licenses
    title: Synopio
    output: THIRD-PARTY-LICENSES.txt
```

`project-license` (Standard `MIT`) nennt die Lizenz des Programms selbst. Die Prüfung akzeptiert nur Pakete, deren Lizenzen damit vereinbar sind, und schlägt bei einer Projektlizenz fehl, für die es noch keine Vereinbarkeitsliste gibt (siehe `ALLOWED_BY_PROJECT_LICENSE` in [`third_party_licenses.py`](../scripts/third_party_licenses.py); erfasst sind MIT, Apache-2.0, BSD, ISC, Zlib und GPL-3.0). In jedem Projekt setzen, das nicht unter MIT steht, z. B. `GPL-3.0-or-later`. Ein GPL-3.0-Projekt darf zusätzlich Komponenten unter LGPL-2.1, LGPL-3.0, GPL-2.0-or-later und GPL-3.0 mitliefern, aber nicht unter GPL-2.0-only oder AGPL-3.0. Lizenztexte werden unabhängig von Zeilenumbrüchen und Kommentarzeichen erkannt; ein GNU-Text allein gilt als „only“-Variante, da „or later“ nur in den Quelldateien steht.

Weitere Eingaben: `platforms` (Target Triples oder Runtime Identifier), `notice-files` (`PAKET=PFAD`), `source-notes` (`PAKET=TEXT`) und `append`; Listen mit einem Eintrag pro Zeile. Dateien im obersten Ordner eines Crates mit `notice` im Namen (beliebige Schreibweise, z. B. `NOTICE`, `NOTICES.md`, `THIRDPARTYNOTICES`) werden automatisch als Hinweise übernommen; `notice-files` braucht es nur für andere Dateien, und ein auf beiden Wegen erfasster Hinweis erscheint nur einmal.

### dependency-updates

Schlägt fehl, wenn der Changelog-Abschnitt von `version` nicht jedes Dependabot-Update einer mitgelieferten Crate oder eines mitgelieferten NuGet-Pakets seit dem letzten Release-Tag nennt. Braucht die vollständige Git-Historie (`fetch-depth: 0`).

```yaml
- uses: TripleT3005/TripleT3005/actions/dependency-updates@main
  with:
    version: 1.2.0
    platforms: x86_64-pc-windows-msvc
```

Weitere Eingaben: `ecosystem` und `manifest-path` (wie oben), `repository`, `changelog` und `tag-pattern`.

Lokal listet `python scripts/dependency_updates.py` die Updates seit dem letzten Release auf und schlägt den Changelog-Eintrag vor.

### release-version

Liest die Version aus `Cargo.toml` (auch Workspace-Versionen), `package.json`, der `manifest.json` einer Browser-Erweiterung, einer Projektdatei oder einer `.props`-Datei (bei einer Projektdatei auch aus der nächsten `Directory.Build.props`), prüft, dass der neueste Changelog-Abschnitt diese Version hat und bei einer neuen Version `[Unreleased]` leer ist. Gibt `version`, `tag`, `exists`, `prerelease` (0.x oder ein Zusatz wie `-beta.1`) sowie `repository-url` und `homepage-url` aus dem Manifest aus (`repository` und `homepage`, `RepositoryUrl` und `PackageProjectUrl`, `homepage_url` in `manifest.json`; leer, wenn nicht vorhanden).

```yaml
- id: version
  uses: TripleT3005/TripleT3005/actions/release-version@main
  with:
    manifest-path: Cargo.toml
```

`extra-manifests` nennt weitere Dateien, die dieselbe Version haben müssen, eine pro Zeile, z. B. `package.json` und `package-lock.json` (dort werden beide Versionsangaben geprüft). Mit `changelog-format: "true"` muss außerdem jeder Changelog-Abschnitt die Überschrift `## [x.y.z] - JJJJ-MM-TT`, einen Teil `### English` und einen Teil `### Deutsch` und in beiden dieselben Bereiche in dieser Reihenfolge haben: Added, Changed, Deprecated, Removed, Fixed, Security bzw. Neu, Geändert, Veraltet, Entfernt, Behoben, Sicherheit. Lokal: `python scripts/release.py version --manifest-path Cargo.toml --changelog-format`.

Weitere Eingaben: `changelog` und `tag-prefix` (Standard `v`, z. B. `firmware-v` für einen zweiten Release-Strang).

### publish-release

Legt zu jeder Release-Datei eine `.sha256`-Datei an, übernimmt die Release-Notizen aus dem Changelog-Abschnitt von `version`, erstellt für jede Release-Datei einschließlich der `.sha256`-Dateien einen Herkunftsnachweis (nur bei öffentlichen Repositorys, prüfbar mit `gh attestation verify DATEI --repo OWNER/NAME`), erstellt das Release und ergänzt VirusTotal-Links (Dateien über 32 MB über die Upload-Adresse, die VirusTotal dafür ausgibt). Die Uploads halten die 4 Anfragen pro Minute der kostenlosen VirusTotal-API ein (eine alle 15 Sekunden, nach Fehlern neue Versuche mit Pause). Ohne `vt-api-key` entfällt der Scan mit einer Warnung; scheitert ein Upload trotzdem, bleibt das Release wie veröffentlicht, der Job warnt nur, und die Notizen verlinken die hochgeladenen Dateien. Mit `dry-run: "true"` bereitet sie nur Dateien und Notizen vor, für Pull Requests. Der Job braucht `contents: write`, `id-token: write` und `attestations: write`.

```yaml
- uses: TripleT3005/TripleT3005/actions/publish-release@main
  with:
    version: ${{ needs.version.outputs.version }}
    tag: ${{ needs.version.outputs.tag }}
    files: |
      dist/*.zip
      dist/*.exe
    vt-api-key: ${{ secrets.VT_API_KEY }}
    dry-run: ${{ github.event_name == 'pull_request' }}
```

Weitere Eingaben: `title` (Standard: der Tag), `changelog`, `extra-notes` und `latest` (Vorabversionen werden nie als neuestes Release markiert). Gibt `files` aus, die veröffentlichten Dateien mit ihren `.sha256`-Dateien, eine pro Zeile.

### inno-setup

Baut einen Windows-Installer mit Inno Setup 7 oder 6 (die Windows-Images von GitHub enthalten Inno Setup 6; hat ein Runner keins, wird es per Chocolatey installiert, das GitHub auf seinen Windows-Runnern vorinstalliert), übergibt `version` als `AppVersion` und prüft, dass jede Datei in `check-files` diese Produktversion trägt. Läuft nur auf Windows-Runnern; gibt `compiler` aus.

```yaml
- uses: TripleT3005/TripleT3005/actions/inno-setup@main
  with:
    script: installer/TrayReveal.iss
    version: ${{ needs.version.outputs.version }}
    defines: |
      AppUrl=https://github.com/TripleT3005/TrayReveal
    check-files: |
      dist/TrayReveal-${{ needs.version.outputs.version }}-windows-x64-setup.exe
      target/release/trayreveal.exe
```

`defines` nimmt weitere Präprozessor-Werte als `NAME=VALUE`, einen pro Zeile.

### inno-setup-test

Installiert und deinstalliert einen Inno-Setup-Installer still und vergleicht, was er anlegt und zurücklässt: Startmenü- und Desktop-Einträge des Benutzers und aller Benutzer, `HKCU\Software` (ohne `Microsoft` und `Policies`), `HKLM\Software\Classes` (oberste Ebene), die Deinstallationseinträge und die `Run`-Autostartwerte. Läuft nur auf Windows-Runnern, braucht für die Standardläufe keine Administratorrechte, und jeder Lauf nutzt per `/DIR` einen eigenen temporären Programmordner.

1. `/CURRENTUSER /NOICONS /TASKS=""`: Es darf keine Verknüpfung und kein Autostart-Eintrag entstehen, ein Deinstallationseintrag muss entstehen.
2. `/CURRENTUSER` mit `tasks` (oder den Standard-Tasks des Installers): Ein Deinstallationseintrag und, außer mit `start-menu: "false"`, ein Startmenü-Eintrag müssen entstehen.
3. Mit `all-users: "true"` dasselbe mit `/ALLUSERS`.

Nach jedem Lauf muss die Deinstallation alles wieder entfernen, auch leere Registry-Schlüssel, und der Programmordner muss weg sein. Alle Probleme werden gemeinsam gemeldet; schlägt das Setup fehl, erscheint sein Log.

```yaml
- uses: TripleT3005/TripleT3005/actions/inno-setup-test@main
  with:
    installer: dist/Synopio-${{ needs.version.outputs.version }}-windows-x64-setup.exe
    tasks: fileassociation,desktopicon
    all-users: "true"
```

Gehört in den Release-Workflow, auch in den Probelauf von Pull Requests. Einstellungen, die das Programm selbst beim Start schreibt, deckt der Test nicht ab, da er es nie startet.

### linux-packages

Baut ein `.deb` und ein `.rpm` aus einem Ordner, der die Dateien wie installiert enthält (`STAGE/usr/bin/…`). Das Projekt legt seine Dateien selbst dort ab und behält seine Vorlagen. `installer/linux/control` und die Spec-Datei nutzen die Platzhalter `APP_VERSION`, `INSTALLED_SIZE` (nur deb) und, mit `linked-binaries`, `LINKED_LIBRARIES` (aus `dpkg-shlibdeps`). `%install` der Spec kopiert `%{_sourcedir}/root`. Ein `-` in der Version wird zu `~`, damit Vorabversionen vor dem Release einsortiert werden. Mit `glibc-max` darf keine ELF-Datei in beiden Paketen und in `check-files` eine neuere glibc brauchen, ebenso wenig die Abhängigkeit des `.deb` von `libc6` und die Anforderungen des `.rpm`. Fehlende Werkzeuge (dpkg-dev, rpm, cpio, binutils) werden per apt installiert. Gibt `deb`, `rpm` und `package-version` aus.

```yaml
- id: linux-packages
  uses: TripleT3005/TripleT3005/actions/linux-packages@main
  with:
    name: hoplix
    version: ${{ needs.version.outputs.version }}
    stage: ${{ runner.temp }}/package/root
    control: installer/linux/control
    spec: installer/linux/hoplix.spec
    replacements: APP_URL=${{ env.REPOSITORY_URL }}
    linked-binaries: |
      usr/bin/hoplix
      usr/bin/hoplix-cli
    glibc-max: "2.35"
    check-files: |
      target/release/hoplix
      target/release/hoplix-cli
```

`replacements` nimmt weitere Platzhalter als `KEY=VALUE`, einen pro Zeile. Die glibc-Grenze hält nur, wenn das Programm auf einem System mit dieser glibc gebaut wird, etwa in einem `ubuntu:22.04`-Container.

Nach dem Bauen prüft die Action immer, dass beide Pakete die Paketversion tragen. Weitere Prüfungen, jeweils ein Eintrag pro Zeile:

- `required-files`: installierte Pfade, die beide Pakete enthalten müssen.
- `license-files`: Lizenzdateien, die beide Pakete enthalten müssen; das `.rpm` muss sie als `%license` markieren, weil Systeme ohne Dokumentation (`tsflags=nodocs`, Standard in Fedora-Container-Images) andere Dateien unter `/usr/share/doc` auslassen.
- `rpm-requires`: Bibliotheken, die das `.rpm` voraussetzen muss, z. B. `libudev.so.1`.
- `install-test: "true"`: installiert das `.deb` per apt (mit `sudo`, außer als root), prüft, dass jede Datei aus `required-files` und `license-files` vorhanden und nicht leer ist, dass Dateien unter `/usr/bin` ausführbar sind, dass den `linked-binaries` keine Bibliothek fehlt und dass `.desktop`-Dateien `desktop-file-validate` bestehen, und entfernt das Paket danach wieder. In Ubuntu-Container-Images löscht sie vorher `/etc/dpkg/dpkg.cfg.d/excludes`, das sonst `/usr/share/doc` auslässt. Prüfungen des Programms selbst, etwa ein Start, bleiben im Projekt.

```yaml
    required-files: |
      /usr/bin/hoplix
      /usr/share/applications/hoplix.desktop
    license-files: |
      /usr/share/doc/hoplix/LICENSE
      /usr/share/doc/hoplix/THIRD-PARTY-LICENSES.txt
    rpm-requires: libxkbcommon.so.0
    install-test: "true"
```

### rust-minimum-version

Installiert die Rust-Version aus `rust-version` und führt damit `cargo check` aus. In einem Workspace nimmt sie die höchste `rust-version` aller Mitglieder. Schlägt fehl, wenn kein Paket eine angibt. Gibt `version` aus. Systembibliotheken, die der Build braucht, installiert das Projekt vorher selbst.

```yaml
- uses: TripleT3005/TripleT3005/actions/rust-minimum-version@main
  with:
    args: --workspace --all-targets --locked
```

Eingaben: `working-directory` (Ordner mit der `Cargo.toml`, Standard `.`) und `args` (Standard `--all-targets --locked`).

### dotnet-minimum-sdk

Installiert genau das SDK aus `global.json`, setzt dort `rollForward` für den Rest des Jobs auf `disable` und prüft, dass `dotnet --version` passt. Restore, Build und Test mit diesem SDK bleiben im Workflow des Projekts. Gibt `version` aus.

```yaml
- uses: TripleT3005/TripleT3005/actions/dotnet-minimum-sdk@main
- run: dotnet restore Synopio.slnx --locked-mode
- run: dotnet build Synopio.slnx --no-restore -c Release -warnaserror
```

Eingabe: `global-json` (Standard `global.json`).

### archive

Packt Dateien in ein `.zip` oder `.tar.gz` mit einem gleichnamigen Ordner darin und prüft danach, dass die nötigen Dateien enthalten sind. Jede Zeile von `files` ist `QUELLE` oder `QUELLE=ZIEL`, relativ zum Workspace: eine Datei, ein Ordner (mit allem darunter) oder ein Glob-Muster. Ohne Ziel behält ein Eintrag seinen Datei- oder Ordnernamen; ein Ziel mit `/` am Ende ist ein Ordner; jedes andere Ziel benennt die Datei um. Zwei Quellen für dasselbe Ziel, Ziele außerhalb des Archivs und Quellen, die fehlen oder auf nichts passen, lassen sie fehlschlagen. Die tar-Datei speichert keine Benutzer- und Gruppennamen, Ausführungsrechte bleiben unter Linux und macOS erhalten. Gibt `archive` aus.

```yaml
- id: archive
  uses: TripleT3005/TripleT3005/actions/archive@main
  with:
    name: Hoplix-${{ needs.version.outputs.version }}-linux-x64
    files: |
      target/release/hoplix
      lang
      LICENSE
      THIRD-PARTY-LICENSES.txt
      README.md=docs/
    required: |
      hoplix
      lang/en.lang
      LICENSE
      THIRD-PARTY-LICENSES.txt
```

Eingaben: `required` (Pfade im Ordner des Archivs, einer pro Zeile), `format` (`zip` oder `tar.gz`, Standard `zip` auf Windows-Runnern und `tar.gz` auf den anderen) und `output` (Standard `dist`). `required` beschreibt, was im Archiv stehen muss, unabhängig davon, woher die Dateien kamen.

### macos-app

Baut auf einem macOS-Runner ein `.app`-Paket, signiert es ad hoc und packt es mit einem `Applications`-Link in ein `.dmg`. Die Info.plist-Vorlage legt die Namen fest: `CFBundleName` benennt Paket und Volume, `CFBundleExecutable` das Programm in `Contents/MacOS`, `CFBundleIconFile` das Icon in `Contents/Resources` (`.icns` wird ergänzt, falls es fehlt). `APP_VERSION` in der Vorlage wird zur Version. Vor dem Bau prüft sie, dass die Paketschlüssel gesetzt sind, `CFBundlePackageType` `APPL` ist und beide Versionsschlüssel die Version tragen. Danach prüft sie Signatur und Image, bindet es ein und prüft, dass jede Datei angekommen ist. `executable` und `icon` dürfen Glob-Muster sein, die auf genau eine Datei passen müssen, z. B. ein Icon, das `build.rs` schreibt. `resources` und `files` nehmen `QUELLE` oder `QUELLE=ZIEL` wie bei `archive`. Gibt `dmg` aus.

```yaml
- uses: TripleT3005/TripleT3005/actions/macos-app@main
  with:
    name: StreamXtras-${{ needs.version.outputs.version }}-macos-arm64
    version: ${{ needs.version.outputs.version }}
    executable: companion/target/release/streamxtras
    icon: companion/target/release/StreamXtras.icns
    resources: web
    files: |
      LICENSE
      THIRD-PARTY-LICENSES.txt
      README.md
      CHANGELOG.md
```

Eingaben: `info-plist` (Standard `installer/macos/Info.plist`) und `output` (Standard `dist`). Die Ad-hoc-Signatur ist keine Developer-ID-Signatur; Gatekeeper fragt beim ersten Start trotzdem nach.

### languages

Prüft die `.lang`-Dateien und die Sprachtabellen in `LANGUAGES.md`. Der Code des Programms, der die Dateien liest, bleibt im Projekt. Geprüft wird für jede Datei:

- Kopf: Titel `# <App> language file: <englischer Name> (<Code>)` mit derselben App in allen Dateien, `# Category:` `standard`, `dialect` oder `fun`, der KI-Hinweis, der Link zu `<repository>/issues` und genau eine Zeile `# Reviewed by:` mit `-` oder GitHub-Namen als `@name, @name`.
- Der Dateiname ist ein BCP-47-Code (`de`, `pt-BR`, `zh-Hans`, `nds`, `de-x-amtsdt`).
- `language.name` ist gesetzt, `language.fallback` nennt eine vorhandene Datei ohne Kreis, `language.direction` ist nur `rtl`.
- Jede Zeile ist `Schlüssel = Text`, kein Schlüssel doppelt, jeder Schlüssel steht in `en.lang`, und Platzhalter wie `{name}` stimmen mit dem englischen Text überein.

Die Tabellen zwischen `<!-- languages:start -->` und `<!-- languages:end -->` werden aus den Köpfen erzeugt, eine pro Kategorie, nach Code sortiert; der Text drumherum bleibt, wie er ist. Die CI schlägt fehl, wenn sie veraltet sind. In Pull Requests listet die Action die neuen und geänderten Texte von Dateien mit Prüfer in der Job-Zusammenfassung auf, verglichen mit dem Ziel-Branch; das ist ein Hinweis, kein Fehler.

```yaml
- uses: TripleT3005/TripleT3005/actions/languages@main
  with:
    name-column: Name in the menu
    repository: ${{ steps.version.outputs.repository-url }}
```

Eingaben: `lang` (Standard `lang`), `document` (Standard `LANGUAGES.md`), `name-column` (Standard `Name in the app`), `repository`, `extra-keys` (Schlüsselmuster, die ohne englischen Text erlaubt sind, eines pro Zeile, z. B. `layout.*`) und `strict-escapes` (`true` erlaubt einen Backslash nur als `\\` oder `\n`, für Parser, die beides lesen).

Tabellen lokal aktualisieren (PowerShell):

```powershell
Invoke-WebRequest https://raw.githubusercontent.com/TripleT3005/TripleT3005/main/scripts/languages.py -OutFile "$env:TEMP\languages.py" -UseBasicParsing
python "$env:TEMP\languages.py" --name-column "Name in the menu" --write
```

### Änderungen

Die Projekte binden `@main` ein, Änderungen wirken also sofort überall. Eingaben und Verhalten abwärtskompatibel halten.
