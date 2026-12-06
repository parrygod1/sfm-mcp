# Changelog

All notable changes to SFM MCP are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

The version lives in `VERSION`. Releases are `vX.Y.Z` git tags. The `Version`
workflow bumps it from the pushed commit message (`release:`, `fix:`,
`major:`), prepends the matching changelog section, tags and
releases it; the `Release` workflow builds the Workshop payload and attaches
it to the GitHub release. Entries below were written by hand before this was
automated.

## [Unreleased]

## 0.8.0 - 2026-12-06

### Changed

- fix pipeline

## 0.7.9 - 2026-12-06

### Added

- `dev/make_publish_list.py`: prints or copies the semicolon-separated path
  list that SFM's Workshop upload box accepts, covering
  `workshop/sfm_mcp/**`, `workshop/scripts/sfm/mainmenu/SFM MCP/*.py` and the
  autoinit shim. This publishes `.md`, `.json`, `.txt` and any other file
  type despite the file picker only offering `.py`.
- `CHANGELOG.md` and the root `VERSION` file.
- GitHub Actions: tests on push and pull request, plus a release workflow
  triggered by `v*` tags that verifies the tag, builds `artifacts/`, zips it
  and attaches the archive to the GitHub release.
- Automatic version bumps: a pushed commit starting with `release: ...`
  bumps the middle number, `fix: ...` the last one, and `major:`
  the first. The workflow updates `VERSION`, prepends the changelog entry,
  commits `chore(release): v<version>`, tags it and publishes the release.

### Changed

- The release version is now read from `VERSION`. `version.json` is
  generated into `sfm_mcp/version.json` by `tools/package_workshop.py` and is
  no longer tracked in the repository root.

## 0.7.8 - 2026-12-06

### Changed

- Uninstall prompts and leftover-file messages warn to close the IDE or agent
  using SFM MCP before deleting the Python environment.

## 0.7.7 - 2026-12-06

### Changed

- Uninstall always disables autostart; the "keep autostart?" question and its
  cancel path are gone.

## 0.7.6 - 2026-12-06

### Fixed

- Uninstall stops MCP server processes running from the venv before deleting
  local state, and retries the delete once.

## 0.7.5 - 2026-12-06

### Fixed

- Uninstall reports what actually happened: settings deleted, only `venv`
  left in use, or specific files still locked. Adds `venv_kept` and
  `remnants` to the result.

## 0.7.4 - 2026-12-06

### Fixed

- Uninstall no longer claims "settings remain" after deleting them.

## 0.7.3 - 2026-12-06

### Changed

- Compact Config dialog: 520x250 with the empty space only above the buttons.

## 0.7.2 - 2026-12-06

### Changed

- Config shows a plain `Server: Running/Stopped` label without the client
  count, and the connection snippet only appears in the copy/install
  confirmation dialogs.

Earlier releases predate this changelog; see `git log` for details.
