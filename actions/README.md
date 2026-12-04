# Shared actions

[English](#english) · [Deutsch](#deutsch)

## English

Composite actions used by the CI and release workflows of my Rust projects. The scripts they run live in [`scripts`](../scripts) and can also be run locally.

### third-party-licenses

Checks that every crate the program ships has an allowed license and, with `output`, collects all license texts into one file.

```yaml
- uses: TripleT3005/TripleT3005/actions/third-party-licenses@main
  with:
    title: TrayReveal
    platforms: x86_64-pc-windows-msvc
    rust-std: "true"
    output: THIRD-PARTY-LICENSES.txt
```

Further inputs: `manifest-path`, `notice-files` (`CRATE=PATH`), `source-notes` (`CRATE=TEXT`) and `append`; lists take one entry per line.

### dependency-updates

Fails if the changelog section of `version` does not mention every Dependabot update of a shipped crate since the last release tag. Needs the full Git history (`fetch-depth: 0`).

```yaml
- uses: TripleT3005/TripleT3005/actions/dependency-updates@main
  with:
    version: 1.2.0
    platforms: x86_64-pc-windows-msvc
```

Further inputs: `repository`, `manifest-path`, `changelog` and `tag-pattern`.

Locally, `python scripts/dependency_updates.py` lists the updates since the last release and suggests the changelog entry.

### Changes

The projects use `@main`, so changes take effect everywhere at once. Keep inputs and behavior backward compatible.

## Deutsch

Composite Actions für die CI- und Release-Workflows meiner Rust-Projekte. Die Skripte, die sie ausführen, liegen in [`scripts`](../scripts) und lassen sich auch lokal starten.

### third-party-licenses

Prüft, ob jede Crate, die das Programm mitliefert, eine erlaubte Lizenz hat, und sammelt mit `output` alle Lizenztexte in einer Datei.

```yaml
- uses: TripleT3005/TripleT3005/actions/third-party-licenses@main
  with:
    title: TrayReveal
    platforms: x86_64-pc-windows-msvc
    rust-std: "true"
    output: THIRD-PARTY-LICENSES.txt
```

Weitere Eingaben: `manifest-path`, `notice-files` (`CRATE=PFAD`), `source-notes` (`CRATE=TEXT`) und `append`; Listen mit einem Eintrag pro Zeile.

### dependency-updates

Schlägt fehl, wenn der Changelog-Abschnitt von `version` nicht jedes Dependabot-Update einer mitgelieferten Crate seit dem letzten Release-Tag nennt. Braucht die vollständige Git-Historie (`fetch-depth: 0`).

```yaml
- uses: TripleT3005/TripleT3005/actions/dependency-updates@main
  with:
    version: 1.2.0
    platforms: x86_64-pc-windows-msvc
```

Weitere Eingaben: `repository`, `manifest-path`, `changelog` und `tag-pattern`.

Lokal listet `python scripts/dependency_updates.py` die Updates seit dem letzten Release auf und schlägt den Changelog-Eintrag vor.

### Änderungen

Die Projekte binden `@main` ein, Änderungen wirken also sofort überall. Eingaben und Verhalten abwärtskompatibel halten.
