# Development

The GitHub repository is the source of truth and the development runtime.
Users install from the Steam Workshop; contributors run the repo directly.

## Prerequisites

- Source Filmmaker (Steam) with a session open.
- Python 3.10+ for the MCP server.
- Python 2.7 is SFM's embedded interpreter; you do not install it.

## Run the bridge from the repo

In SFM: **Windows > Script Editor**, then:

```python
execfile(r"D:\path\to\sfm-mcp\sfm_bridge.py")
```

Re-running that line hot-reloads the bridge in place: the previous timer and
server are stopped, `tools/*.py` namespaces are cleared, and the new code
starts. Edit, re-exec, repeat.

To start the repo bridge automatically during long sessions, create a dev
shim that Autoinit Manager will pick up:

```text
<game>\sfmmcp\scripts\sfm\autoinit\sfm_mcp_dev.py
```

```python
import os
home = os.environ.get("SFM_MCP_HOME", r"D:\path\to\sfm-mcp")
execfile(os.path.join(home, "sfm_bridge.py"))
```

`SFM_MCP_HOME` is checked first by the shim, the launcher and the bridge, so
a development checkout wins over a subscribed Workshop addon.

## Run the MCP server from the repo

Point your client at the repo directly (no venv, no launcher):

```jsonc
{
  "mcp": {
    "servers": {
      "sfm": {
        "type": "local",
        "command": ["py", "-3", "D:/path/to/sfm-mcp/sfm_mcp_server.py"],
        "timeout": { "startup": 45000 }
      }
    }
  }
}
```

Optional `config.py` in the repo supplies `SFM_GAME_DIR` and
`DEFAULT_SESSION`; environment variables override it. Copy
`dev/config.example.py` to `config.py` (gitignored) as the template.

## Tests

```powershell
py -3 -m unittest discover tests -v
```

Installer and packaging tests use synthetic folders under `tests/` and never
touch the real game directory, Workshop, or `%LOCALAPPDATA%`.

## Package and publish

```powershell
py -3 tools/package_workshop.py
```

This writes the exact Workshop addon tree to `artifacts/` by default:

```text
artifacts/
  scripts/sfm/autoinit/sfm_mcp.py
  scripts/sfm/mainmenu/SFM MCP/{Install,Repair,Uninstall,Config}.py
  sfm_mcp/
    sfm_bridge.py, sfm_mcp_server.py, requirements.txt, version.json
    tools/
    docs/
    AGENTS.md
    agent/skills/<id>/SKILL.md
    sfm_startup/{installer_core.py,launcher.py}
```

Publish that folder through SFM's Steam Workshop dialog (or use the path
list below). `dev/` (crash notes, minidump analyzer) is not part of the
artifact.

### Versioning, changelog and releases

`VERSION` in the repo root is the single source of truth. The packager writes
it into `sfm_mcp/version.json`, and the bridge, MCP server and Config dialog
read the version from there.

The `Version` workflow bumps the version from the **first line of the pushed
commit message**:

| Commit starts with | Bump | Example |
| --- | --- | --- |
| `release: ...` | middle number | `0.7.9` -> `0.8.0` |
| `fix: ...` | last number | `0.7.9` -> `0.7.10` |
| `major: ...` | first number | `0.7.9` -> `1.0.0` |

Anything else (for example `chore:` or `docs:`) leaves the version alone.
When a bump matches, the workflow:

1. runs `dev/bump_version.py`, which writes `VERSION` and prepends a
   `## <version> - <date>` section to `CHANGELOG.md` with the message text;
2. commits `chore(release): v<version>` and pushes it;
3. tags `v<version>` and pushes the tag;
4. calls the `Release` workflow, which runs the tests, checks the tag against
   `VERSION`, builds `artifacts/` with `tools/package_workshop.py`, zips
   `sfm_mcp/` and `scripts/` into `sfm-mcp-<version>.zip`, and publishes a
   GitHub release with the changelog section as its notes.

So a normal release is just:

```powershell
git commit -m "fix: correct uninstall message"
git push
```

A manual tag still works: pushing `v<version>` triggers the `Release`
workflow directly. To publish an **existing** tag that never got a release
(for example after a failed run), open **Actions -> Release -> Run workflow**
and enter the tag, or re-push it:

```powershell
git push origin ":refs/tags/v0.7.9"   # delete
git push origin "v0.7.9"              # re-push triggers Release
```

The `Tests` workflow runs the suite on pushes to `master`/`main` and on pull
requests.

Publishing to the Steam Workshop is still a manual SFM upload of the same
`artifacts/` tree.

### Publishing every file type

SFM's "Publish Scripts to Steam" file picker only lists `.py` scripts, so
`docs/*.md`, `AGENTS.md`, `version.json`, `requirements.txt` and the skills
look absent. They are not: the dialog's path edit box is a plain
semicolon-separated list of absolute paths with no extension filter. Paste
a list such as

```text
D:\...\workshop\sfm_mcp\version.json;D:\...\workshop\sfm_mcp\AGENTS.md;...
```

and SFM uploads every file in it, whatever its type. `dev/make_publish_list.py`
builds that line from the installed addon:

```powershell
py -3 dev/make_publish_list.py --clipboard
```

It scans `<game>\workshop\sfm_mcp` (or `--root`), plus the menu scripts in
`<game>\workshop\scripts\sfm\mainmenu\SFM MCP` and the autoinit shim
`<game>\workshop\scripts\sfm\autoinit\sfm_mcp.py` — the three trees the
Workshop item installs. It skips `__pycache__`/`.pyc` and the unrelated
`autoinit_manager.py`, prints the line, and copies it ready to paste.
`--out publish-list.txt` saves it instead; `--no-menu` / `--no-autoinit`
drop the optional trees. The script is development-only and is never
packaged.

An alternative is the community *Unrestricted Uploader* plugin, which
patches SFM's native filter; the paste-list route needs no plugin.


## Update loop

1. Edit the repo.
2. `execfile` the bridge in SFM (immediate) and/or restart the MCP server.
3. Run the tests.
4. Commit and push.
5. Push. The version workflow bumps `VERSION`/`CHANGELOG.md` and releases
   when the commit starts with `release:`, `fix:` or `major:`.

The bridge reads its config and writes its logs under
`%LOCALAPPDATA%\SFM-MCP` in both the dev and Workshop setups. Set
`SFM_MCP_STATE_DIR` to keep a separate dev state folder.
