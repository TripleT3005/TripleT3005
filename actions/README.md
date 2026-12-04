# Shared actions

[English](#english) · [Deutsch](#deutsch)

## English

Composite actions used by the CI and release workflows of my Rust and .NET projects. The scripts they run live in [`scripts`](../scripts) and can also be run locally.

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

Further inputs: `platforms` (target triples or runtime identifiers), `notice-files` (`PACKAGE=PATH`), `source-notes` (`PACKAGE=TEXT`) and `append`; lists take one entry per line.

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

### Changes

The projects use `@main`, so changes take effect everywhere at once. Keep inputs and behavior backward compatible.

## Deutsch

Composite Actions für die CI- und Release-Workflows meiner Rust- und .NET-Projekte. Die Skripte, die sie ausführen, liegen in [`scripts`](../scripts) und lassen sich auch lokal starten.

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

Weitere Eingaben: `platforms` (Target Triples oder Runtime Identifier), `notice-files` (`PAKET=PFAD`), `source-notes` (`PAKET=TEXT`) und `append`; Listen mit einem Eintrag pro Zeile.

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

### Änderungen

Die Projekte binden `@main` ein, Änderungen wirken also sofort überall. Eingaben und Verhalten abwärtskompatibel halten.
