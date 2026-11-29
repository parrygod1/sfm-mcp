# Screenshots

`screenshot_window` is the only capture tool. It takes a Windows GDI grab
of the visible SFM window, focused and restored first. It deliberately
leaves SFM restored afterward: this build can return from a minimized state
with an empty gray viewport. Output defaults to `shots\shot_NNN.png`; the
folder is gitignored.

Why not in-source capture:

- Qt `QPixmap.grabWidget` on SFM's viewport returns **stale** D3D content —
  engine rendering is not part of Qt paint events.
- The engine `screenshot` console command captures something other than
  the current viewport state.

Both were verified against a live camera move and removed.

`tools/grab_window.py` is a standalone Python 3 version of the same GDI
grab, useful outside the MCP path:

```sh
python tools/grab_window.py [output.png]
```

The SFM window must be visible on screen (not minimized or fully covered).
Use Alt-Tab to switch away after capture; avoid minimizing SFM during live
viewport work.

## Verifying visual changes

Do not compare raw PNG hashes: the capture includes SFM's timecode/HUD
text, which ticks between frames and produces false positives. Compare a
controlled before/after pair by changed-pixel count and change bounding
box instead — a real scene change covers a large viewport region, while
HUD noise is a small strip in the corner.
