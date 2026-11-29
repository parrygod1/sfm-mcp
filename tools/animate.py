# -*- coding: utf-8 -*-
"""Generic animation keying for SFM MCP (session helper, not the bridge).

Load from the bridge (it does this automatically and caches the module):
    execfile(r"D:\\Work\\programming\\sfm-mcp\\tools\\animate.py")

Proven recipe (2026-11-29, head shake + delta-0 plumbing tests):
  * Key an EXISTING channel's log at absolute log time
        t(frame) = DmeTime_t(TIME_BASE + frame / fps)      # TIME_BASE = 5.0
    - `channel.GetCurrentTime()` is the evaluation clock but does NOT
      track the playhead from script; the absolute mapping above is
      stable and was verified against per-frame keys of this session.
  * SFM's log-threshold compression runs on EVERY SetKey and culls
    keys it deems redundant - including EXISTING keys outside the
    keyed range (live-verified: a delta-0 write flattened a 394-key
    log to 2 keys). Defense used here: snapshot the base pose for the
    WHOLE log span before any write, then re-key base(+delta) for
    every frame of that span. Compression may still cull static
    spans - harmless, interpolation reproduces the values.
  * Relative animation composes the delta onto the snapshotted pose,
    preserving any existing motion.
  * All writes inside one vs.CUndoScopeGuard - one tool call, one
    Ctrl+Z entry.
  * Stereo value controls: both right/left channels are keyed.
"""

import math

import sfmApp
import vs
from vs.mathlib import AngleQuaternion, QAngle, Quaternion

# The shot's frame 0 sits at DmeTime_t(5.0) in log time (Valve convention,
# also used by the workshop TweenMachine / Reverse Animation tools).
TIME_BASE = 5.0


def _fps():
    return float(sfmApp.GetFramesPerSecond()) or 24.0


def _shot():
    s = sfmApp.GetShotAtCurrentTime()
    if s is None:
        shots = sfmApp.GetShots() or []
        s = shots[0] if shots else None
    if s is None:
        raise RuntimeError("no shots in this session")
    return s


def _aset(anim_set=None):
    s = _shot()
    if anim_set:
        a = s.FindAnimationSet(str(anim_set))
        if a is None:
            raise RuntimeError("no animation set named '%s'" % anim_set)
        return a
    sets = s.animationSets
    if len(sets) == 0:
        raise RuntimeError("shot has no animation sets")
    return sets[0]


def resolve(name, anim_set=None):
    """Find a control by name -> (anim_set, control, kind)."""
    a = _aset(anim_set)
    target = str(name)
    for i in range(len(a.controls)):
        c = a.controls[i]
        if c.GetName() == target:
            return a, c, c.GetTypeString()
    raise RuntimeError("control '%s' not found in animation set '%s'"
                       % (target, a.GetName()))


def t_at(frame, fps=None):
    """Absolute log time of a shot frame."""
    return vs.DmeTime_t(TIME_BASE + float(frame) / (fps or _fps()))


def _qmul(a, b):
    """Hamilton product a*b (same math as the bridge's _quat_mul)."""
    ax, ay, az, aw = a.x, a.y, a.z, a.w
    bx, by, bz, bw = b.x, b.y, b.z, b.w
    out = Quaternion()
    out.x = aw * bx + ax * bw + ay * bz - az * by
    out.y = aw * by - ax * bz + ay * bw + az * bx
    out.z = aw * bz + ax * by - ay * bx + az * bw
    out.w = aw * bw - ax * bx - ay * by - az * bz
    return out


def _rot_channels(ctrl):
    return ctrl.positionChannel, ctrl.orientationChannel


def _value_channels(ctrl):
    """(single_log_or_None, right_log_or_None, left_log_or_None)."""
    ch = rch = lch = None
    try:
        if ctrl.HasAttribute("channel"):
            ch = ctrl.channel
    except Exception:
        ch = None
    try:
        if ctrl.HasAttribute("rightvaluechannel"):
            rch = ctrl.rightvaluechannel
            lch = ctrl.leftvaluechannel
    except Exception:
        rch = lch = None
    if ch is not None:
        return ch.GetLog(), None, None
    if rch is not None and lch is not None:
        return None, rch.GetLog(), lch.GetLog()
    return None, None, None


def _eased(a, b, u, ease):
    """Interpolate two scalars with u in [0, 1]."""
    if ease == "hold":
        return a
    if ease == "linear":
        s = u
    else:  # cosine (default)
        s = 0.5 * (1.0 - math.cos(math.pi * u))
    return a + (b - a) * s


def _per_frame_deltas(anchors, ease):
    """Expand anchor list into {frame: delta-tuple} for every int frame.

    anchors: sorted list of (frame, v1, v2, v3) tuples (value controls
    pass v2 = v3 = 0). A single anchor keys only that frame.
    """
    frames = {}
    if len(anchors) == 1:
        f, v = anchors[0][0], tuple(anchors[0][1:])
        frames[int(f)] = v
        return frames
    lo = int(min(a[0] for a in anchors))
    hi = int(max(a[0] for a in anchors))
    for f in range(lo, hi + 1):
        prev = anchors[0]
        nxt = anchors[-1]
        for k in range(len(anchors) - 1):
            if anchors[k][0] <= f <= anchors[k + 1][0]:
                prev, nxt = anchors[k], anchors[k + 1]
                break
        if f <= anchors[0][0]:
            prev = nxt = anchors[0]
            u = 0.0
        elif f >= anchors[-1][0]:
            prev = nxt = anchors[-1]
            u = 0.0
        else:
            u = float(f - prev[0]) / float(nxt[0] - prev[0])
        vals = []
        for j in (1, 2, 3):
            vals.append(_eased(prev[j], nxt[j], u, ease))
        frames[f] = tuple(vals)
    return frames


def _norm_anchors(anchors):
    return sorted([(int(x[0]),) + tuple(float(v) for v in x[1:])
                   for x in anchors])


def _anchor_range(anchors):
    """Per-frame deltas for the ANCHOR range only (no span expansion).

    Snapshot-before-write makes this compression-safe for the keyed
    range; do NOT re-key the log's full span - on rig-driven controls
    (e.g. IK arms) the log is re-baked from the rig when edited, and
    touching more of it than needed only increases the blast radius.
    """
    deltas = _per_frame_deltas(anchors, "linear")
    return deltas, list(range(min(deltas), max(deltas) + 1))


def _bookmark_log(log, frames, fps=None):
    """Add graph-editor bookmarks for keyed frames (the keyframe markers).

    TweenMachine idiom: quaternion/vector logs carry per-axis bookmarks
    (one AddBookmark per component), float logs a single one. Without
    bookmarks the keys exist in the log but the Graph Editor shows no
    keyframes (live-verified 2026-11-29).
    """
    try:
        comps = log.GetNumBookmarkComponents()
    except Exception:
        comps = 1
    if comps < 1:
        comps = 1
    for f in frames:
        t = t_at(f, fps)
        for c in range(comps):
            log.AddBookmark(t, c)


def animate_rot(name, anchors, ease="cosine", relative=True, anim_set=None,
                undo_desc=None, sparse=False):
    """Key a rotation animation on a transform control.

    anchors: list of (frame, pitch, yaw, roll) tuples in DEGREES.
    Default mode keys EVERY frame in the anchor range (survives log
    compression). sparse=True writes ONLY the anchor keys -
    graph-editor style, hand-editable, interpolated by the log.
    Relative mode composes the delta onto the snapshotted pose at each
    frame; absolute mode writes the raw angles.
    """
    a, ctrl, _kind = resolve(name, anim_set)
    _pos_ch, rot_ch = _rot_channels(ctrl)
    if rot_ch is None:
        raise RuntimeError("'%s' has no orientationChannel" % name)
    log = rot_ch.GetLog()
    anchors = _norm_anchors(anchors)
    if sparse:
        deltas = {int(a[0]): tuple(a[1:]) for a in anchors}
        frames = sorted(deltas)
    else:
        deltas, frames = _anchor_range(anchors)
    # Snapshot base poses BEFORE any write (compression-safe).
    base = {}
    for f in frames:
        base[f] = log.GetValue(t_at(f))
    keys_before = log.GetKeyCount()
    desc = undo_desc or ("sfm-mcp: animate %s frames %d-%d"
                         % (name, frames[0], frames[-1]))
    guard = vs.CUndoScopeGuard(desc)
    try:
        for f in frames:
            pitch, yaw, roll = deltas.get(f, (0.0, 0.0, 0.0))
            qd = Quaternion()
            AngleQuaternion(QAngle(pitch, yaw, roll), qd)
            if relative:
                q = _qmul(qd, base[f])
            else:
                q = qd
            log.SetKey(t_at(f), q)
    finally:
        del guard
    # Bookmarks in a SEPARATE transaction - keys+bookmarks in one undo
    # produced keys that never showed in the Graph Editor (live-verified:
    # head/neck two-step displayed, arms one-step did not).
    bguard = vs.CUndoScopeGuard(desc + " bookmarks")
    try:
        _bookmark_log(log, frames)
    finally:
        del bguard
    sfmApp.SetHeadTimeInFrames(sfmApp.GetHeadTimeInFrames())
    return {"control": str(name), "anim_set": a.GetName(),
            "keys_before": keys_before, "keys_after": log.GetKeyCount(),
            "frames": "%d-%d" % (frames[0], frames[-1]),
            "keys_written": len(frames), "sparse": bool(sparse),
            "ease": str(ease), "relative": bool(relative)}


def animate_pos(name, anchors, ease="cosine", relative=True, anim_set=None,
                undo_desc=None, sparse=False):
    """Key a position animation on a transform control.

    anchors: list of (frame, dx, dy, dz) tuples (relative mode adds the
    eased delta to the snapshotted position; absolute writes raw).
    sparse=True writes only the anchor keys (graph-editor style).
    """
    a, ctrl, _kind = resolve(name, anim_set)
    pos_ch, _rot_ch = _rot_channels(ctrl)
    if pos_ch is None:
        raise RuntimeError("'%s' has no positionChannel" % name)
    log = pos_ch.GetLog()
    anchors = _norm_anchors(anchors)
    if sparse:
        deltas = {int(a[0]): tuple(a[1:]) for a in anchors}
        frames = sorted(deltas)
    else:
        deltas, frames = _anchor_range(anchors)
    base = {}
    for f in frames:
        base[f] = log.GetValue(t_at(f))
    keys_before = log.GetKeyCount()
    desc = undo_desc or ("sfm-mcp: animate %s frames %d-%d"
                         % (name, frames[0], frames[-1]))
    guard = vs.CUndoScopeGuard(desc)
    try:
        for f in frames:
            dx, dy, dz = deltas.get(f, (0.0, 0.0, 0.0))
            cur = base[f]
            if relative:
                v = vs.Vector(cur.x + dx, cur.y + dy, cur.z + dz)
            else:
                v = vs.Vector(dx, dy, dz)
            log.SetKey(t_at(f), v)
    finally:
        del guard
    bguard = vs.CUndoScopeGuard(desc + " bookmarks")
    try:
        _bookmark_log(log, frames)
    finally:
        del bguard
    sfmApp.SetHeadTimeInFrames(sfmApp.GetHeadTimeInFrames())
    return {"control": str(name), "anim_set": a.GetName(),
            "keys_before": keys_before, "keys_after": log.GetKeyCount(),
            "frames": "%d-%d" % (frames[0], frames[-1]),
            "keys_written": len(frames), "sparse": bool(sparse),
            "ease": str(ease), "relative": bool(relative)}


def animate_value(name, anchors, ease="cosine", anim_set=None,
                  undo_desc=None, sparse=False):
    """Key a float/stereo value control (flexes etc.).

    anchors: list of (frame, value) tuples; stereo controls key BOTH
    right and left channels (the render drivers).
    """
    a, ctrl, _kind = resolve(name, anim_set)
    single, rlog, llog = _value_channels(ctrl)
    if single is None and rlog is None:
        raise RuntimeError("'%s' has no drivable channel (data-only "
                           "flex)" % name)
    anchors = [(int(x[0]), float(x[1]), 0.0, 0.0) for x in anchors]
    logs = [lg for lg in (single, rlog, llog) if lg is not None]
    if sparse:
        deltas = {int(a[0]): tuple(a[1:]) for a in anchors}
        frames = sorted(deltas)
    else:
        deltas, frames = _anchor_range(anchors)
    base = {}
    for f in frames:
        base[f] = [lg.GetValue(t_at(f)) for lg in logs]
    keys_before = logs[0].GetKeyCount()
    desc = undo_desc or ("sfm-mcp: animate %s frames %d-%d"
                         % (name, frames[0], frames[-1]))
    guard = vs.CUndoScopeGuard(desc)
    try:
        for f in frames:
            d = deltas.get(f, (0.0, 0.0, 0.0))[0]
            for k, lg in enumerate(logs):
                lg.SetKey(t_at(f), base[f][k] + d)
    finally:
        del guard
    bguard = vs.CUndoScopeGuard(desc + " bookmarks")
    try:
        for lg in logs:
            _bookmark_log(lg, frames)
    finally:
        del bguard
    sfmApp.SetHeadTimeInFrames(sfmApp.GetHeadTimeInFrames())
    return {"control": str(name), "anim_set": a.GetName(),
            "keys_before": keys_before, "keys_after": logs[0].GetKeyCount(),
            "frames": "%d-%d" % (frames[0], frames[-1]),
            "keys_written": len(frames), "sparse": bool(sparse),
            "ease": str(ease), "stereo": single is None}


def key_rot(name, frame, pitch=0.0, yaw=0.0, roll=0.0, relative=True,
            anim_set=None):
    """Single-frame rotation key (see animate_rot)."""
    return animate_rot(name, [(int(frame), float(pitch), float(yaw),
                               float(roll))],
                       ease="cosine", relative=relative,
                       anim_set=anim_set,
                       undo_desc="sfm-mcp: key rot %s @%d" % (name,
                                                              int(frame)))


def key_pos(name, frame, dx=0.0, dy=0.0, dz=0.0, relative=True,
            anim_set=None):
    """Single-frame position key (see animate_pos)."""
    return animate_pos(name, [(int(frame), float(dx), float(dy),
                               float(dz))],
                       ease="cosine", relative=relative,
                       anim_set=anim_set,
                       undo_desc="sfm-mcp: key pos %s @%d" % (name,
                                                              int(frame)))


def key_value(name, frame, value, anim_set=None):
    """Single-frame value/flex key (see animate_value)."""
    return animate_value(name, [(int(frame), float(value))],
                         ease="cosine", anim_set=anim_set,
                         undo_desc="sfm-mcp: key value %s @%d"
                                   % (name, int(frame)))


def read_rot(name, frame, anim_set=None):
    """Read the logged orientation at a frame as Euler degrees."""
    _a, ctrl, _k = resolve(name, anim_set)
    _p, rot_ch = _rot_channels(ctrl)
    q = rot_ch.GetLog().GetValue(t_at(frame))
    qa = vs.QAngle()
    vs.mathlib.QuaternionAngles(q, qa)
    return {"frame": int(frame), "pitch": round(qa.x, 3),
            "yaw": round(qa.y, 3), "roll": round(qa.z, 3)}


def read_pos(name, frame, anim_set=None):
    """Read the logged position at a frame."""
    _a, ctrl, _k = resolve(name, anim_set)
    pos_ch, _r = _rot_channels(ctrl)
    v = pos_ch.GetLog().GetValue(t_at(frame))
    return {"frame": int(frame), "x": round(v.x, 3), "y": round(v.y, 3),
            "z": round(v.z, 3)}


def list_controls(anim_set=None, pattern=None):
    """List controls in an animation set (name + type)."""
    a = _aset(anim_set)
    out = []
    for i in range(len(a.controls)):
        c = a.controls[i]
        nm = c.GetName()
        if pattern is None or str(pattern).lower() in nm.lower():
            out.append([nm, c.GetTypeString()])
    return out
