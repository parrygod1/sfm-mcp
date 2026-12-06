# Sessions

This page covers opening sessions and reading what is actually loaded.

## No document at startup

SFM can start with no document open. `ping.has_document` is `false`, and
`scene_snapshot()` returns:

```json
{ "session": { "has_document": false }, "next": "No document is open. ..." }
```

The correct next step is to ask the user which `.dmx` to open, then:

```
open_session(path)
```

Pass an **absolute** path, e.g.
`<game>\usermod\elements\sessions\testasdf2.dmx`.

Do not use `NewDocument` to "open" an existing scene: it creates a new,
map-less session and closes the current one.

## Opening another session

`open_session(path)` uses `sfmApp.OpenDocument` and returns the resulting
session info. Opening another document discards unsaved in-memory changes:
ask the user first. If they want to preserve the current work, save it to a
new path first.

`OpenDocument` returns `False` in this build even when it succeeds. Treat
`has_document`, `movie_name` and `map` in the result as the truth.

Do **not** pass `forceSilent=True`; that form fails in this build with
`RuntimeError: more argument specifiers than keyword list entries`.

Make sure session filename and

## Where the map lives

The session map is **movie-level**:

```python
sfmApp.GetMovie().GetMapName()      # e.g. "stage_big.bsp"
```

`shot.GetMapName()` is empty even when the session has a map. Use the
`session.map` field of `scene_snapshot()` or `open_session()`.

## Loading a map

A map is set in two steps, and **both are required**:

1. Point the session's **active clip** at the map. Walk
   `session -> activeClip -> mapname` and set `mapname` to `<mapname>.bsp`
   (the active clip is the shot at the current time,
   `sfmApp.GetShotAtCurrentTime()`).
2. Run the console command `map <mapname>`:
   `run_console_command("map <mapname>")`.

The clip's `mapname` and the `map` argument must be the same name, `mapname` needs the `.bsp`
extension. In the verified example the clip's `mapname` is `stage_big`, the command is
`map stage_big`, and `session.map` then reports `stage_big.bsp`.

Either step on its own does nothing:

- Setting `mapname` without the `map` command leaves the session with no
  map.
- Running `map <mapname>` without the active clip's `mapname` set does not
  give the session a map.

Verify with the `session.map` field. It is read from the movie, not the
clip, so it is the reliable read even though `shot.GetMapName()` stays
empty.

Verified behaviour in this build:

- `NewDocument(...)` creates a session with **no map** (`map` is `""`, the
  shot's scene is `None`) regardless of the filename.
- `LoadMap(name="stage_big")` returns without error but does **not** attach
  a map to the document; `map` stays `""`. Tried with `stage_big`,
  `stage_big.bsp`, `maps/stage_big` and `maps/stage_big.bsp`. Use the
  `mapname` + `map` procedure above instead.

## Element counts

`scene_snapshot().counts` counts animation-set elements (models, lights,
cameras owned by the session), not world/map geometry. A freshly opened
map-only session legitimately reports `0` for all three. That is not a
failure and does not mean the map is missing; check `session.map`.

## Choosing a session

Session files live under
`<game>\usermod\elements\sessions\*.dmx` by default, however
user may have other folders. Do not guess a filename from the
map name; list the folder or ask the user. If the user names a session,
confirm the exact `.dmx` path before opening it.
