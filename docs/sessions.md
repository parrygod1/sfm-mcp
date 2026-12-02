# Sessions

This page covers opening and switching session files.

## Switching sessions while SFM is already running

To open a different `.dmx` in the running instance, use `execute_python` with `sfmApp.OpenDocument`:

```python
import sfmApp
path = r"<SFM game dir>\usermod\elements\sessions\<session name>.dmx"
sfmApp.OpenDocument(filename=path)
result = "opened <session name>"
```

Pass an **absolute** path. In the verified run, `scene_snapshot()` immediately
reported the new movie name (`<session name>`), but still verify with
`scene_snapshot()` and `ping` rather than assuming the switch completed.

Do **not** pass `forceSilent=True`, even though `OpenDocument.__doc__`
advertises it. In this build that form failed from the bridge with
`RuntimeError: more argument specifiers than keyword list entries
(remaining format:'b')` and did not load the file. `filename=` alone works.

Opening another document discards unsaved in-memory changes. Ask the user
first when the current scene has unsaved work; if they choose to preserve it,
save to a **new** path instead of overwriting a session they said to leave
unsaved.
