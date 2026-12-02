# -*- coding: utf-8 -*-
"""Generic animation keying for SFM MCP (session helper, not the bridge).

Load from the bridge (it does this automatically and caches the module):
    execfile(r"<MCP_HOME>\tools\animate.py")

Proven recipe (2026-11-29, head shake + arm waves + ball bounce):
  * Key an EXISTING channel's log at absolute log time
        t(frame) = DmeTime_t(TIME_BASE + frame / fps)      # TIME_BASE = 5.0
    - `channel.GetCurrentTime()` is the evaluation clock but does NOT
      track the playhead from script; the absolute mapping above is
      stable and was verified against per-frame keys of this session.
  * SFM's log-threshold compression runs on EVERY SetKey and culls
    keys it deems redundant - including EXISTING keys outside the
    keyed range (live-verified: a delta-0 write flattened a 394-key
    log to 2 keys). Defense used here: snapshot the base pose for the
    WHOLE write range before any write, then re-key base(+delta) for
    every frame of that range. Compression may still cull static
    spans - harmless, interpolation reproduces the values. Verify
    with read_rot/read_pos or audit_anim, never by key counts.
  * Relative animation composes the delta onto the snapshotted pose,
    preserving any existing motion.
  * TWO undo transactions per write: (1) all SetKey writes, (2) all
    AddBookmark writes. Keys + bookmarks in ONE transaction produced
    keys that never showed in the Graph Editor; the split order
    displayed correctly every time (head, neck, both arms).
  * Bookmarks are the Graph Editor's keyframe markers - quaternion /
    vector logs carry per-axis bookmarks (3 components), float logs
    one component.
  * Stereo value controls: both right/left channels are keyed.

Forbidden APIs (crash or silent corruption when called headlessly):
log.GetKeyCurveType / log.IsUsingCurveTypes (SFM crash, see
docs/crash-forensics.md crash #5), log.InsertKey with curve-type arg
(mismatched values), log.GetKeyValue(int) (index/time arg mismatch),
log.RemoveBookmark (silently no-ops).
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


def _norm_anchors(anchors):
    return sorted([(int(x[0]),) + tuple(float(v) for v in x[1:])
                   for x in anchors])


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


def _anchor_range(anchors):
    """Per-frame deltas for the ANCHOR range only (no span expansion).

    Snapshot-before-write makes this compression-safe for the keyed
    range; do NOT re-key the log's full span - on rig-driven controls
    (e.g. IK arms) the log is re-baked from the rig when edited, and
    touching more of it than needed only increases the blast radius.
    """
    deltas = _per_frame_deltas(anchors, "linear")
    return deltas, list(range(min(deltas), max(deltas) + 1))


def _bookmark_log(log, frames, fps=None, clear=False):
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
    if clear:
        for c in range(comps):
            log.RemoveAllBookmarks(c)
    for f in frames:
        t = t_at(f, fps)
        for c in range(comps):
            log.AddBookmark(t, c)


# ---------------------------------------------------------------------------
# Op preparation (shared by animate_* and animate_batch)
# ---------------------------------------------------------------------------

def _op_frames(anchors, sparse):
    """deltas + frame list for one op."""
    if sparse:
        deltas = {int(a[0]): tuple(a[1:]) for a in anchors}
        return deltas, sorted(deltas)
    return _anchor_range(anchors)


def _prepare(kind, name, anim_set, anchors, ease, relative, sparse):
    """Resolve + snapshot one op. Returns a write plan dict."""
    a, ctrl, _kind = resolve(name, anim_set)
    anchors = _norm_anchors(anchors)
    if kind == "rot":
        _pos_ch, ch = _rot_channels(ctrl)
        if ch is None:
            raise RuntimeError("'%s' has no orientationChannel" % name)
        logs = [ch.GetLog()]
    elif kind == "pos":
        ch, _rot_ch = _rot_channels(ctrl)
        if ch is None:
            raise RuntimeError("'%s' has no positionChannel" % name)
        logs = [ch.GetLog()]
    elif kind == "value":
        single, rlog, llog = _value_channels(ctrl)
        if single is None and rlog is None:
            raise RuntimeError("'%s' has no drivable channel (data-only "
                               "flex)" % name)
        logs = [lg for lg in (single, rlog, llog) if lg is not None]
    else:
        raise ValueError("unknown op kind: %r" % kind)
    deltas, frames = _op_frames(anchors, sparse)
    base = {}
    for f in frames:
        base[f] = [lg.GetValue(t_at(f)) for lg in logs]
    return {"kind": kind, "name": str(name), "anim_set": a.GetName(),
            "logs": logs, "frames": frames, "deltas": deltas,
            "base": base, "relative": bool(relative), "sparse": bool(sparse),
            "keys_before": logs[0].GetKeyCount(),
            "stereo": kind == "value" and single is None}


def _write_prepared(p):
    """Write one prepared op's keys. Call inside an undo guard."""
    log = p["logs"][0]
    for f in p["frames"]:
        t = t_at(f)
        d = p["deltas"].get(f, (0.0, 0.0, 0.0))
        if p["kind"] == "rot":
            qd = Quaternion()
            AngleQuaternion(QAngle(d[0], d[1], d[2]), qd)
            if p["relative"]:
                q = _qmul(qd, p["base"][f][0])
            else:
                q = qd
            log.SetKey(t, q)
        elif p["kind"] == "pos":
            cur = p["base"][f][0]
            dx, dy, dz = d
            if p["relative"]:
                v = vs.Vector(cur.x + dx, cur.y + dy, cur.z + dz)
            else:
                v = vs.Vector(dx, dy, dz)
            log.SetKey(t, v)
        else:  # value
            d0 = d[0]
            for k, lg in enumerate(p["logs"]):
                lg.SetKey(t, p["base"][f][k] + d0)


def _summarize(p):
    log = p["logs"][0]
    out = {"control": p["name"], "kind": p["kind"],
           "anim_set": p["anim_set"], "keys_before": p["keys_before"],
           "keys_after": log.GetKeyCount(),
           "frames": "%d-%d" % (p["frames"][0], p["frames"][-1]),
           "keys_written": len(p["frames"]), "relative": p["relative"]}
    if p["kind"] == "value":
        out["stereo"] = p["stereo"]
    return out


def _frames_of(log):
    n = log.GetKeyCount()
    return sorted(set(int(round((log.GetKeyTime(i).GetSeconds()
                                 - TIME_BASE) * _fps()))
                      for i in range(n)))


def _bookmark_frames(log):
    try:
        n = log.GetNumBookmarks(0)
    except Exception:
        return []
    out = []
    for i in range(n):
        try:
            # NOTE: arg order is (index, layer) - (layer, index) returns
            # garbage times (live-verified 2026-11-29).
            t = log.GetBookmarkTime(i, 0)
            out.append(int(round((t.GetSeconds() - TIME_BASE) * _fps())))
        except Exception:
            continue
    return sorted(set(out))


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def animate_rot(name, anchors, ease="cosine", relative=True, anim_set=None,
                undo_desc=None, sparse=True):
    """Key a rotation animation on a transform control.

    anchors: list of (frame, pitch, yaw, roll) tuples in DEGREES.
    Default writes only anchor keys for SFM's Bezier Graph Editor.
    sparse=False is an explicit dense per-frame fallback.
    Relative mode composes the delta onto the snapshotted pose at each
    frame; absolute mode writes the raw angles.
    """
    p = _prepare("rot", name, anim_set, anchors, ease, relative, sparse)
    desc = undo_desc or ("sfm-mcp: animate %s frames %d-%d"
                         % (p["name"], p["frames"][0], p["frames"][-1]))
    guard = vs.CUndoScopeGuard(desc)
    try:
        _write_prepared(p)
    finally:
        del guard
    bguard = vs.CUndoScopeGuard(desc + " bookmarks")
    try:
        for lg in p["logs"]:
            _bookmark_log(lg, p["frames"], clear=p["sparse"])
    finally:
        del bguard
    sfmApp.SetHeadTimeInFrames(sfmApp.GetHeadTimeInFrames())
    return _summarize(p)


def animate_pos(name, anchors, ease="cosine", relative=True, anim_set=None,
                undo_desc=None, sparse=True):
    """Key a position animation on a transform control.

    anchors: list of (frame, dx, dy, dz) tuples (relative mode adds the
    eased delta to the snapshotted position; absolute writes raw).
    Default writes only anchor keys for SFM's Bezier Graph Editor;
    sparse=False is an explicit dense per-frame fallback.
    """
    p = _prepare("pos", name, anim_set, anchors, ease, relative, sparse)
    desc = undo_desc or ("sfm-mcp: animate %s frames %d-%d"
                         % (p["name"], p["frames"][0], p["frames"][-1]))
    guard = vs.CUndoScopeGuard(desc)
    try:
        _write_prepared(p)
    finally:
        del guard
    bguard = vs.CUndoScopeGuard(desc + " bookmarks")
    try:
        for lg in p["logs"]:
            _bookmark_log(lg, p["frames"], clear=p["sparse"])
    finally:
        del bguard
    sfmApp.SetHeadTimeInFrames(sfmApp.GetHeadTimeInFrames())
    return _summarize(p)


def animate_value(name, anchors, ease="cosine", anim_set=None,
                  undo_desc=None, sparse=True):
    """Key a float/stereo value control (flexes etc.).

    anchors: list of (frame, value) tuples; stereo controls key BOTH
    right and left channels (the render drivers). Default writes only
    Bezier anchor keys; sparse=False is a dense per-frame fallback.
    """
    p = _prepare("value", name, anim_set, anchors, ease, True, sparse)
    desc = undo_desc or ("sfm-mcp: animate %s frames %d-%d"
                         % (p["name"], p["frames"][0], p["frames"][-1]))
    guard = vs.CUndoScopeGuard(desc)
    try:
        _write_prepared(p)
    finally:
        del guard
    bguard = vs.CUndoScopeGuard(desc + " bookmarks")
    try:
        for lg in p["logs"]:
            _bookmark_log(lg, p["frames"], clear=p["sparse"])
    finally:
        del bguard
    sfmApp.SetHeadTimeInFrames(sfmApp.GetHeadTimeInFrames())
    return _summarize(p)


def animate_batch(plan, undo_desc=None):
    """Write a whole animation plan in ONE call.

    plan: list of op dicts (or {"ops": [...]}):
        {"op": "rot"|"pos"|"value",
         "name": control name, "anim_set": set name (optional),
         "anchors": [[frame, v...], ...],
         "ease": "cosine"|"linear"|"hold" (optional, default cosine),
         "relative": true/false (optional, default true),
         "sparse": true/false (optional, default false)}
    Everything is resolved and snapshotted BEFORE any write; a bad
    control name aborts cleanly with no partial writes. ALL keys go in
    one transaction, ALL bookmarks in a second one.
    """
    if isinstance(plan, dict) and "ops" in plan:
        plan = plan["ops"]
    if not plan:
        raise ValueError("empty batch plan")
    prepared = []
    for op in plan:
        kind = str(op.get("op", "rot"))
        anchors = [(int(a[0]),) + tuple(float(x) for x in a[1:])
                   for a in op["anchors"]]
        prepared.append(_prepare(kind, op["name"], op.get("anim_set"),
                                 anchors, op.get("ease", "cosine"),
                                 op.get("relative", True),
                                 op.get("sparse", False)))
    lo = min(p["frames"][0] for p in prepared)
    hi = max(p["frames"][-1] for p in prepared)
    desc = undo_desc or ("sfm-mcp: batch %d ops frames %d-%d"
                         % (len(prepared), lo, hi))
    guard = vs.CUndoScopeGuard(desc)
    try:
        for p in prepared:
            _write_prepared(p)
    finally:
        del guard
    bguard = vs.CUndoScopeGuard(desc + " bookmarks")
    try:
        for p in prepared:
            for lg in p["logs"]:
                _bookmark_log(lg, p["frames"], clear=p["sparse"])
    finally:
        del bguard
    sfmApp.SetHeadTimeInFrames(sfmApp.GetHeadTimeInFrames())
    return [_summarize(p) for p in prepared]


def key_rot(name, frame, pitch=0.0, yaw=0.0, roll=0.0, relative=True,
            anim_set=None):
    """Single-frame rotation key (see animate_rot)."""
    return animate_rot(name, [(int(frame), float(pitch), float(yaw),
                               float(roll))],
                       ease="cosine", relative=relative,
                       anim_set=anim_set, sparse=True,
                       undo_desc="sfm-mcp: key rot %s @%d" % (name,
                                                              int(frame)))


def key_pos(name, frame, dx=0.0, dy=0.0, dz=0.0, relative=True,
            anim_set=None):
    """Single-frame position key (see animate_pos)."""
    return animate_pos(name, [(int(frame), float(dx), float(dy),
                               float(dz))],
                       ease="cosine", relative=relative,
                       anim_set=anim_set, sparse=True,
                       undo_desc="sfm-mcp: key pos %s @%d" % (name,
                                                              int(frame)))


def key_value(name, frame, value, anim_set=None):
    """Single-frame value/flex key (see animate_value)."""
    return animate_value(name, [(int(frame), float(value))],
                         ease="cosine", anim_set=anim_set, sparse=True,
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


def read_value(name, frame, anim_set=None):
    """Read a logged float/stereo value control at a frame."""
    _a, ctrl, _k = resolve(name, anim_set)
    single, rlog, _llog = _value_channels(ctrl)
    log = single if single is not None else rlog
    if log is None:
        return {"frame": int(frame), "value": None}
    v = log.GetValue(t_at(frame))
    if hasattr(v, "x"):
        v = v.x
    try:
        v = round(float(v), 3)
    except Exception:
        pass
    return {"frame": int(frame), "value": v}


def audit_anim(name, anim_set=None, max_frames=12, full=False):
    """Health report for a control's logs: counts, alignment, samples.

    Compact by default: counts, first/last keys and a capped frame sample
    that ALWAYS includes the last key (last-key drift is the bug this
    check exists for). full=True restores the old all-frames payload.
    """
    _a, ctrl, kind = resolve(name, anim_set)
    out = {"control": str(name), "anim_set": _a.GetName(),
           "type": kind, "logs": []}
    entries = []
    try:
        p_ch, r_ch = _rot_channels(ctrl)
        if p_ch is not None:
            entries.append(("position", p_ch.GetLog()))
        if r_ch is not None:
            entries.append(("orientation", r_ch.GetLog()))
    except Exception:
        pass
    single, rlog, llog = _value_channels(ctrl)
    if single is not None:
        entries.append(("value", single))
    elif rlog is not None and llog is not None:
        entries.append(("stereo", rlog))
    cap = max(2, int(max_frames)) if not full else 0

    def _sample(seq):
        if len(seq) <= cap:
            return list(seq)
        return list(seq[:cap - 1]) + [seq[-1]]

    for label, log in entries:
        try:
            n_bm = log.GetNumBookmarks(0)
        except Exception:
            n_bm = None
        kf = _frames_of(log)
        bm = _bookmark_frames(log)
        if n_bm is None:
            n_bm = len(bm)
        kset, bset = set(kf), set(bm)
        stale = sorted(bset - kset)
        missing = sorted(kset - bset)
        aligned = not stale and not missing
        info = {"log": label, "keys": log.GetKeyCount(), "bookmarks": n_bm}
        if full:
            info.update({"key_frames": kf, "bookmark_frames": bm,
                         "stale_bookmarks": stale,
                         "unbookmarked_keys": missing, "aligned": aligned})
        else:
            info.update({
                "key_count": len(kf), "bookmark_count": len(bm),
                "first_key": kf[0] if kf else None,
                "last_key": kf[-1] if kf else None,
                "key_frames": _sample(kf),
                "bookmark_frames": _sample(bm),
                "stale_bookmarks_count": len(stale),
                "stale_bookmarks": _sample(stale),
                "unbookmarked_keys_count": len(missing),
                "unbookmarked_keys": _sample(missing),
                "aligned": aligned,
                "truncated": len(kf) > cap or len(bm) > cap,
            })
        out["logs"].append(info)
    out["compact"] = not full
    return out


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
