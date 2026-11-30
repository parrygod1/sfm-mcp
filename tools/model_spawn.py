# -*- coding: utf-8 -*-
"""Native model spawning: generic MDL creation or template cloning.

Load from the bridge (it does this automatically and caches the module):
    execfile(r"<MCP_HOME>\\tools\\model_spawn.py")

Generic creation (preferred, proven on Spy):
  * Create DmeGameModel with modelName/fullpath
  * GetStudioHdr + AddBones builds the full parented skeleton
  * Apply MDL bind pose to every bone; root bone gets SFM's fixed
    Source->SFM axis correction (-0.5,-0.5,-0.5,-0.5)
  * Build root + bone transform controls and a native channels clip
  * AddGlobalFlexController for every MDL flex, build face controls,
    stereo CloseLid, eye convergence and viewTarget
  * Validate/apply SFM's user-editable default animation-group template

Template cloning remains available for models whose native UI-created
instance already exists. Both paths avoid sfm.CreateModel /
sfm.CreateAnimationSet (UI-context-only) and never hand-build
channelTrackGroup. In a truly empty shot the helper queues SFM's native
new-light action once; the bridge retries after that action creates the
shared track infrastructure. Every mutation is inside one vs.CUndoScopeGuard.
"""

import math
import os

import sfmApp
import vs
from vs.mathlib import AngleQuaternion, QAngle, Quaternion

try:
    import sfmUtils
except Exception:
    sfmUtils = None

# The bridge supplies __file__ when caching this module.
_ag_path = os.path.join(os.path.dirname(__file__), "animation_groups.py")
execfile(_ag_path, globals())
_bootstrap_path = os.path.join(os.path.dirname(__file__), "native_bootstrap.py")
execfile(_bootstrap_path, globals())


def _resolve_model_file(model_path, fullpath=""):
    """Validate an explicit MDL path or locate a loose relative MDL.

    Workshop models may live inside VPKs, so a missing loose relative file is
    not fatal here; the studio-header check after loading rejects SFM's
    error.mdl fallback in that case.
    """
    model_path = str(model_path)
    if fullpath:
        candidate = os.path.expanduser(str(fullpath))
        if not os.path.isabs(candidate):
            candidate = os.path.abspath(candidate)
        if not os.path.isfile(candidate):
            raise RuntimeError("MDL file not found: " + candidate)
        return candidate

    if os.path.isabs(model_path):
        candidate = os.path.normpath(model_path)
        if not os.path.isfile(candidate):
            raise RuntimeError("MDL file not found: " + candidate)
        return candidate

    # Ask SFM's mounted filesystem, which includes every configured game,
    # usermod and Workshop/VPK search path for this installation.
    try:
        filesystem = vs.g_pFullFileSystem
        # Source's default search path is not the mounted GAME path; without
        # an explicit path ID loose TF/usermod/Workshop models are missed.
        for path_id in ("GAME", None):
            try:
                if path_id:
                    exists = filesystem.FileExists(model_path, path_id)
                else:
                    exists = filesystem.FileExists(model_path)
                if not exists:
                    continue
                if path_id:
                    resolved = filesystem.RelativePathToFullPath(model_path,
                                                                  path_id)
                else:
                    resolved = filesystem.RelativePathToFullPath(model_path)
                resolved = str(resolved)
                if os.path.isfile(resolved):
                    return resolved
            except Exception:
                continue
    except Exception:
        pass
    return ""


def shot():
    s = sfmApp.GetShotAtCurrentTime()
    if s is None:
        shots = sfmApp.GetShots() or []
        s = shots[0] if shots else None
    if s is None:
        raise RuntimeError("no shots in this session")
    return s


def find(root, name, depth=0):
    if root is None or depth > 20:
        return None
    try:
        if root.GetName() == str(name):
            return root
        for c in root.children:
            got = find(c, name, depth + 1)
            if got is not None:
                return got
    except Exception:
        pass
    return None


def find_type(root, typename, depth=0):
    if root is None or depth > 20:
        return None
    try:
        if root.GetTypeString() == str(typename):
            return root
        for c in root.children:
            got = find_type(c, typename, depth + 1)
            if got is not None:
                return got
    except Exception:
        pass
    return None


def _find_parent(root, name, depth=0):
    if root is None or depth > 20:
        return None
    try:
        for c in root.children:
            if c.GetName() == str(name):
                return root
            got = _find_parent(c, name, depth + 1)
            if got is not None:
                return got
    except Exception:
        pass
    return None


def _native_track(s):
    tg = s.FindTrackGroup("channelTrackGroup")
    if tg is None:
        info = queue_native_track_bootstrap(s)
        raise NativeTrackBootstrapRequired(info)
    track = tg.FindTrack("animSetEditorChannels")
    if track is None:
        info = queue_native_track_bootstrap(s)
        raise NativeTrackBootstrapRequired(info)
    return track


def spawn_model_from_template(template, name, offset=(0.0, 0.0, 0.0),
                              model_path=None, fullpath=None,
                              undo_desc=None):
    """Clone a UI-created model template into a new native model.

    template: existing animation-set name (e.g. 'axis_helper1')
    name: new animation-set / wrapper-DAG name
    offset: XYZ added to rootTransform's current position and log keys
    model_path/fullpath: optionally change the cloned model's MDL
    """
    s = shot()
    template = str(template)
    name = str(name)
    src_set = s.FindAnimationSet(template)
    if src_set is None:
        raise RuntimeError("no template animation set: " + template)
    try:
        src_model = src_set.gameModel
    except Exception:
        raise RuntimeError("template has no gameModel: " + template)
    if src_model is None:
        raise RuntimeError("template gameModel is None: " + template)
    if find(s.scene, name) is not None:
        raise RuntimeError("element already exists: " + name)
    if s.FindAnimationSet(name) is not None:
        raise RuntimeError("animation set already exists: " + name)
    track = _native_track(s)
    src_clip = track.FindNamedClip(template)
    if src_clip is None:
        raise RuntimeError("template has no channels clip: " + template)
    src_dag = _find_parent(s.scene, src_model.GetName())
    if src_dag is None:
        raise RuntimeError("cannot find template wrapper DAG")
    parent = _find_parent(s.scene, src_dag.GetName()) or s.scene

    desc = undo_desc or ("sfm-mcp: spawn model %s from %s" % (name,
                                                               template))
    guard = vs.CUndoScopeGuard(desc)
    try:
        ndag = src_dag.Copy()
        ndag.SetName(name)
        nmodel = find_type(ndag, "DmeGameModel")
        if nmodel is None:
            raise RuntimeError("copied wrapper has no DmeGameModel")
        nmodel.SetName(name + "_GameModel")
        if model_path:
            nmodel.SetValue("modelName", str(model_path))
        if fullpath:
            nmodel.SetValue("fullpath", str(fullpath))

        ns = src_set.Copy()
        ns.SetName(name)
        ns.SetValue("gameModel", nmodel)
        nclip = src_clip.Copy()
        nclip.SetName(name)

        parent.children.AddToTail(ndag)
        s.animationSets.AddToTail(ns)
        track.AddClip(nclip)

        chans = {}
        for i in range(len(nclip.channels)):
            chans[nclip.channels[i].GetName()] = nclip.channels[i]
        bone_by_name = {}
        for i in range(len(nmodel.bones)):
            b = nmodel.bones[i]
            bone_by_name[b.GetName()] = b

        rewired = []
        for i in range(len(src_set.controls)):
            sc = src_set.controls[i]
            if sc.GetTypeString() != "DmeTransformControl":
                continue
            nm = sc.GetName()
            c = ns.FindControl(nm)
            if c is None:
                continue
            if nm == "rootTransform":
                target = nmodel.transform
            else:
                dag_name = sc.GetDag().GetName() if sc.GetDag() is not None else nm
                target = bone_by_name.get(dag_name)
                if target is None:
                    d = find(ndag, dag_name)
                    if d is not None:
                        try:
                            target = d.transform
                        except Exception:
                            target = d if d.GetTypeString() == "DmeTransform" else None
                if target is None:
                    continue
            pc = chans.get(nm + "_p")
            oc = chans.get(nm + "_o")
            if pc is None or oc is None:
                continue
            c.SetPositionChannel(pc)
            c.SetOrientationChannel(oc)
            pc.SetValue("fromElement", c)
            pc.SetValue("fromAttribute", "valuePosition")
            pc.SetValue("toElement", target)
            pc.SetValue("toAttribute", "position")
            pc.SetValue("mode", 3)
            oc.SetValue("fromElement", c)
            oc.SetValue("fromAttribute", "valueOrientation")
            oc.SetValue("toElement", target)
            oc.SetValue("toAttribute", "orientation")
            oc.SetValue("mode", 3)
            if sfmUtils is not None:
                sfmUtils.AddElementToRig(pc, ns)
                sfmUtils.AddElementToRig(oc, ns)
            rewired.append(nm)

        # Apply a position offset to rootTransform without losing animation.
        root = ns.FindControl("rootTransform")
        if root is not None and root.positionChannel is not None:
            cur = root.valuePosition
            shifted = vs.Vector(cur.x + float(offset[0]),
                                cur.y + float(offset[1]),
                                cur.z + float(offset[2]))
            root.SetValue("valuePosition", shifted)
            lg = root.positionChannel.GetLog()
            for k in range(lg.GetKeyCount()):
                t = lg.GetKeyTime(k)
                v = lg.GetKeyValue(k)
                lg.SetKey(t, vs.Vector(v.x + float(offset[0]),
                                       v.y + float(offset[1]),
                                       v.z + float(offset[2])))
            nmodel.transform.GetAttribute("position").SetValue(shifted)
    finally:
        del guard

    sfmApp.SetHeadTimeInFrames(sfmApp.GetHeadTimeInFrames())
    return {"name": name, "template": template,
            "model": nmodel.GetName(), "modelName": str(nmodel.modelName),
            "parent": parent.GetName(), "bones": len(nmodel.bones),
            "controls": [ns.controls[i].GetName()
                         for i in range(len(ns.controls))],
            "rewired": rewired, "clip_channels": len(nclip.channels),
            "root_position": str(root.valuePosition) if root is not None else None}


def _qcopy(q):
    return Quaternion(q.x, q.y, q.z, q.w)


def _vcopy(v):
    return vs.Vector(v.x, v.y, v.z)


def _qmul(a, b):
    out = Quaternion()
    out.x = a.w*b.x + a.x*b.w + a.y*b.z - a.z*b.y
    out.y = a.w*b.y - a.x*b.z + a.y*b.w + a.z*b.x
    out.z = a.w*b.z + a.x*b.y - a.y*b.x + a.z*b.w
    out.w = a.w*b.w - a.x*b.x - a.y*b.y - a.z*b.z
    return out


def _qrot(q, v):
    tx = 2*(q.y*v.z - q.z*v.y)
    ty = 2*(q.z*v.x - q.x*v.z)
    tz = 2*(q.x*v.y - q.y*v.x)
    return vs.Vector(v.x + q.w*tx + (q.y*tz - q.z*ty),
                     v.y + q.w*ty + (q.z*tx - q.x*tz),
                     v.z + q.w*tz + (q.x*ty - q.y*tx))


def _bone_name(dag_name, index):
    if dag_name and "(" in dag_name and dag_name.endswith(")"):
        return dag_name.split("(")[-1].rstrip(")")
    return dag_name or ("bone_" + str(index))


def create_model_from_mdl(name, model_path, fullpath="",
                          position=(0.0, 0.0, 0.0), yaw=None,
                          group_mode="auto", min_coverage=0.5,
                          undo_desc=None):
    """Create any MDL generically, without a template or UI factory.

    Builds the full bone hierarchy, bind pose, transform controls, clip,
    flex controls, eye/view target, and validated animation groups.
    Player models default to yaw -180; other models default to yaw 0.
    """
    s = shot()
    name = str(name)
    model_path = str(model_path)
    fullpath = _resolve_model_file(model_path, fullpath)
    if find(s.scene, name) is not None:
        raise RuntimeError("element already exists: " + name)
    if s.FindAnimationSet(name) is not None:
        raise RuntimeError("animation set already exists: " + name)
    track = _native_track(s)
    if track.FindNamedClip(name) is not None:
        raise RuntimeError("channels clip already exists: " + name)
    if s.scene is None:
        scene_root = vs.CreateElement("DmeDag", "scene", s.GetFileId())
        s.SetValue("scene", scene_root)

    is_player = model_path.lower().startswith("models/player/")
    if yaw is None:
        yaw = -180.0 if is_player else 0.0
    pos = vs.Vector(float(position[0]), float(position[1]),
                    float(position[2]))
    zero = vs.Vector(0.0, 0.0, 0.0)
    identity = Quaternion(0.0, 0.0, 0.0, 1.0)
    model_rot = Quaternion(0.0, 0.0, 0.0, 1.0)
    AngleQuaternion(QAngle(0.0, float(yaw), 0.0), model_rot)
    axis_correction = Quaternion(-0.5, -0.5, -0.5, -0.5)

    desc = undo_desc or ("sfm-mcp: create model " + name)
    guard = vs.CUndoScopeGuard(desc)
    try:
        wrapper = vs.CreateElement("DmeDag", name, s.GetFileId())
        wrapper.transform.GetAttribute("position").SetValue(_vcopy(pos))
        wrapper.transform.GetAttribute("orientation").SetValue(_qcopy(identity))

        model = vs.CreateElement("DmeGameModel", name + "_GameModel",
                                 s.GetFileId())
        # Native factory ordering is required: DmeGameModel::OnAttachToDmeDag
        # initializes its renderer from modelName. Attaching an unnamed model
        # dereferences a null MDL context and can terminate SFM.
        model.SetValue("modelName", model_path)
        # Explicit fullpath is the one stable way to point DmeGameModel at a
        # loose MDL for AddBones from the bridge pump.
        if fullpath:
            model.SetValue("fullpath", str(fullpath))
        model.SetValue("body", 0)
        model.SetValue("sequence", 0)
        model.SetValue("skin", 0)
        model.SetValue("flags", 0)
        model.SetValue("computeBounds", True)
        model.SetValue("evaluateProceduralBones", True)
        model.transform.GetAttribute("position").SetValue(_vcopy(zero))
        model.transform.GetAttribute("orientation").SetValue(_qcopy(model_rot))
        # The native factory explicitly initializes and attaches the model
        # after modelName is set. OnAttachToDmeDag also inserts the child;
        # calling AddChild afterwards would duplicate the whole hierarchy.
        model.OnAttachToDmeDag(wrapper)
        sfmApp.ProcessEvents()

        handle = model.GetModelHandle()
        invalid_handle = getattr(vs, "MDLHANDLE_INVALID", -1)
        if int(handle) == int(invalid_handle):
            raise RuntimeError("MDL failed to load: " + model_path)
        hdr = vs.g_pMDLCache.GetStudioHdr(handle)
        if hdr is None:
            raise RuntimeError("MDL failed to load: " + model_path)
        hdr_name = str(hdr.pszName()).replace("\\", "/").lower()
        if hdr_name == "error.mdl" or hdr_name.endswith("/error.mdl"):
            raise RuntimeError(
                "MDL path did not resolve; SFM returned error.mdl: " +
                model_path)
        n_bones = int(hdr.numbones)
        if n_bones <= 0:
            raise RuntimeError("MDL has no bones: " + model_path)
        is_static_prop = bool(
            int(hdr.flags) & int(vs.STUDIOHDR_FLAGS_STATIC_PROP))
        needs_axis_correction = not is_static_prop

        model.AddBones(hdr, 0, n_bones)

        # Native DmeGameModel render/flex metadata.  The UI factory creates
        # both fields; without them some builds leave player models invisible
        # even though the MDL handle and skeleton are valid.
        if not model.HasAttribute("flexnames"):
            model.AddAttribute("flexnames", vs.AT_STRING_ARRAY)
        flex_attr = model.GetAttribute("flexnames")
        flex_attr.SetCount(int(hdr.numflexcontrollers))
        for i in range(int(hdr.numflexcontrollers)):
            flex_attr[i] = str(hdr.pFlexcontroller(i).pszName())
        if not model.HasAttribute("illumPositionDag"):
            model.AddAttribute("illumPositionDag", vs.AT_ELEMENT)
        model.SetValue("illumPositionDag", model.bones[0])

        # Map copied bone transforms to their DAG names.
        dag_names = {}

        def walk_bones(el, depth=0):
            if el is None or depth > 32:
                return
            try:
                if el.GetTypeString() == "DmeDag":
                    dag_names[str(el.transform.GetHandle())] = el.GetName()
                for c in el.children:
                    walk_bones(c, depth + 1)
            except Exception:
                pass

        walk_bones(model)

        aset = vs.CreateElement("DmeAnimationSet", name, s.GetFileId())
        s.animationSets.AddToTail(aset)
        aset.AddAttribute("gameModel", vs.AT_ELEMENT)
        aset.SetValue("gameModel", model)
        root_group = aset.GetRootControlGroup()
        all_group = vs.CreateElement("DmeControlGroup", "all", s.GetFileId())
        root_group.children.AddToTail(all_group)
        channel_pairs = []

        def add_transform_control(nm, target, p, q):
            # SWIG math proxies can be mutated by later DME operations; keep
            # private copies for control defaults and log keys.
            p = _vcopy(p)
            q = _qcopy(q)
            c = vs.CreateElement("DmeTransformControl", nm, s.GetFileId())
            aset.AddControl(c)
            all_group.AddControl(c)
            c.SetValue("valuePosition", p)
            c.SetValue("valueOrientation", q)

            def channel(cn, log_type, from_attr, to_attr, value):
                ch = vs.CreateElement("DmeChannel", cn, s.GetFileId())
                lg = vs.CreateElement(log_type, cn + "_log", s.GetFileId())
                ch.SetLog(lg)
                lg.SetKey(vs.DmeTime_t(5.0), value)
                ch.SetValue("fromElement", c)
                ch.SetValue("fromAttribute", from_attr)
                ch.SetValue("toElement", target)
                ch.SetValue("toAttribute", to_attr)
                ch.SetValue("mode", 3)
                if sfmUtils is not None:
                    sfmUtils.AddElementToRig(ch, aset)
                return ch

            pc = channel(nm + "_p", "DmeVector3Log",
                         "valuePosition", "position", p)
            oc = channel(nm + "_o", "DmeQuaternionLog",
                         "valueOrientation", "orientation", q)
            c.SetPositionChannel(pc)
            c.SetOrientationChannel(oc)
            channel_pairs.append((pc, oc))
            return c

        # Bind pose + SFM root-axis correction for non-static MDLs. Static
        # props are already authored in SFM's upright space and keep identity.
        for i in range(n_bones):
            bone = model.bones[i]
            p = vs.Vector()
            q = vs.Quaternion()
            model.GetBoneDefaultPosition(i, p)
            model.GetBoneDefaultOrientation(i, q)
            if i == 0 and needs_axis_correction:
                p = _qrot(axis_correction, p)
                q = _qmul(axis_correction, q)
            elif i == 0:
                p = _vcopy(zero)
                q = _qcopy(identity)
            bone.GetAttribute("position").SetValue(_vcopy(p))
            bone.GetAttribute("orientation").SetValue(_qcopy(q))
            dname = dag_names.get(str(bone.GetHandle()), "")
            add_transform_control(_bone_name(dname, i), bone, p, q)

        # Root motion uses the wrapper DAG (stable for procedural models).
        add_transform_control("rootTransform", wrapper.transform, pos, identity)

        clip = vs.CreateElement("DmeChannelsClip", name, s.GetFileId())
        tf = clip.GetTimeFrame()
        tf.SetStartTime(vs.DmeTime_t(-5.0))
        tf.SetEndTime(vs.DmeTime_t(65.0), True)
        track.AddClip(clip)
        for pc, oc in channel_pairs:
            clip.channels.AddToTail(pc)
            clip.channels.AddToTail(oc)

        # Global flex controllers from the MDL.
        flex_ops = []
        for i in range(int(hdr.numflexcontrollers)):
            flex_name = str(hdr.pFlexcontroller(i).pszName())
            op = model.AddGlobalFlexController(flex_name, i)
            if op is not None:
                flex_ops.append((flex_name, op))
        flex_by_name = dict(flex_ops)

        def add_float_control(nm, default, target, target_attr,
                              channel_name=None):
            c = aset.FindOrAddControl(nm, False)
            c.AddAttribute("value", vs.AT_FLOAT)
            c.AddAttribute("defaultValue", vs.AT_FLOAT)
            c.SetValue("value", default)
            c.SetValue("defaultValue", default)
            ch = vs.CreateElement("DmeChannel",
                                  channel_name or (nm + "_flex_channel"),
                                  s.GetFileId())
            lg = vs.CreateElement("DmeFloatLog", "float log", s.GetFileId())
            ch.SetLog(lg)
            ch.SetValue("fromElement", c)
            ch.SetValue("fromAttribute", "value")
            ch.SetValue("toElement", target)
            ch.SetValue("toAttribute", target_attr)
            ch.SetValue("mode", 3)
            c.SetValue("channel", ch)
            if sfmUtils is not None:
                sfmUtils.AddElementToRig(ch, aset)
            clip.channels.AddToTail(ch)
            return c, ch

        skipped = {"left_CloseLid", "right_CloseLid", "eyes_convergence"}
        for flex_name, op in flex_ops:
            if flex_name in skipped:
                continue
            default = 0.5 if ("CloseLid" in flex_name or
                              flex_name.startswith("eyes_")) else 0.0
            op.SetValue("flexWeight", default)
            add_float_control(flex_name, default, op, "flexWeight")

        # Native-style stereo CloseLid when both eye-lid flexes exist.
        left_op = flex_by_name.get("left_CloseLid")
        right_op = flex_by_name.get("right_CloseLid")
        if left_op is not None and right_op is not None:
            left_op.SetValue("flexWeight", 0.5)
            right_op.SetValue("flexWeight", 0.5)
            close = aset.FindOrAddControl("CloseLid", False)
            for attr in ("defaultValue", "leftValue", "rightValue"):
                close.AddAttribute(attr, vs.AT_FLOAT)
                close.SetValue(attr, 0.5)
            close.AddAttribute("leftvaluechannel", vs.AT_ELEMENT)
            close.AddAttribute("rightvaluechannel", vs.AT_ELEMENT)
            for side, op in (("left", left_op), ("right", right_op)):
                ch = vs.CreateElement("DmeChannel",
                                      side + "_CloseLid_flex_channel",
                                      s.GetFileId())
                lg = vs.CreateElement("DmeFloatLog", "float log",
                                      s.GetFileId())
                ch.SetLog(lg)
                ch.SetValue("fromElement", close)
                ch.SetValue("fromAttribute", side + "Value")
                ch.SetValue("toElement", op)
                ch.SetValue("toAttribute", "flexWeight")
                ch.SetValue("mode", 3)
                close.SetValue(side + "valuechannel", ch)
                if sfmUtils is not None:
                    sfmUtils.AddElementToRig(ch, aset)
                clip.channels.AddToTail(ch)
        else:
            for side, op in (("left_CloseLid", left_op),
                             ("right_CloseLid", right_op)):
                if op is not None:
                    op.SetValue("flexWeight", 0.5)
                    add_float_control(side, 0.5, op, "flexWeight")

        # Player eye/view-target controls.
        if is_player:
            if not model.HasAttribute("localViewTargetFactor"):
                model.AddAttribute("localViewTargetFactor", vs.AT_FLOAT)
            model.SetValue("localViewTargetFactor", 0.0)
            add_float_control("localViewTargetFactor", 0.0, model,
                              "localViewTargetFactor", "localViewTargetFactor")

            if not model.HasAttribute("eyes_convergence"):
                model.AddAttribute("eyes_convergence", vs.AT_FLOAT)
            model.SetValue("eyes_convergence", 0.0)
            eye_op = vs.CreateElement("DmeExpressionOperator",
                                      "eye_convergence_rescale",
                                      s.GetFileId())
            eye_op.SetValue("expr", "lerp(value, lo, hi)")
            eye_op.SetValue("lo", -45.0)
            eye_op.SetValue("hi", 45.0)
            eye_op.SetValue("value", 0.5)
            eye_op.SetValue("result", 0.0)
            aset.AddOperator(eye_op)
            if sfmUtils is not None:
                sfmUtils.AddElementToRig(eye_op, aset)
            eye_ctrl, eye_ch = add_float_control(
                "eyes_convergence", 0.5, eye_op, "value",
                "eye_convergence_channel")
            scaled = vs.CreateElement("DmeChannel",
                                      "scaled_eye_convergence_channel",
                                      s.GetFileId())
            slog = vs.CreateElement("DmeFloatLog", "float log", s.GetFileId())
            scaled.SetLog(slog)
            scaled.SetValue("fromElement", eye_op)
            scaled.SetValue("fromAttribute", "result")
            scaled.SetValue("toElement", model)
            scaled.SetValue("toAttribute", "eyes_convergence")
            scaled.SetValue("mode", 1)
            clip.channels.AddToTail(scaled)

            vdag = vs.CreateElement("DmeDag", "viewTarget", s.GetFileId())
            model.AddChild(vdag)
            vpos = vs.Vector(32.0, 0.0, 64.0)
            vdag.transform.GetAttribute("position").SetValue(_vcopy(vpos))
            vdag.transform.GetAttribute("orientation").SetValue(_qcopy(identity))
            if not model.HasAttribute("viewTargetDag"):
                model.AddAttribute("viewTargetDag", vs.AT_ELEMENT)
            model.SetValue("viewTargetDag", vdag)
            add_transform_control("viewTarget", vdag.transform, vpos, identity)
            for pair in channel_pairs[-2:]:
                for ch in pair:
                    clip.channels.AddToTail(ch)

        group_report = apply_groups(aset, mode=group_mode,
                                    min_coverage=min_coverage)
        # Match SFM's native script factory: publish the fully-built wrapper
        # to the scene only after the model, controls, clip and groups exist.
        s.scene.AddChild(wrapper)
        sfmApp.SetHeadTimeInFrames(0)
        # The editor eye-icon role is the native scene-cache notification.
        # Toggle it off/on programmatically so the new model renders without
        # a manual click, mouse event or raw DME visibility write.
        refresh_report = refresh_native_element_visibility(name)
    finally:
        del guard

    return {"name": name, "model": model.GetName(),
            "modelName": model_path, "bones": n_bones,
            "controls": len(aset.controls),
            "flex_controllers": len(model.globalFlexControllers),
            "operators": len(aset.operators),
            "clip_channels": len(clip.channels),
            "position": [round(pos.x, 3), round(pos.y, 3), round(pos.z, 3)],
            "yaw": float(yaw),
            "group_mode": group_report["mode"],
            "group_fallback": group_report["fallback"],
            "group_coverage": round(group_report["coverage"], 3),
            "group_unmatched": len(group_report["unmatched"]),
            "ui_refresh": refresh_report}


def remove_model(name):
    """Remove a cloned model wrapper, anim set and channels clip."""
    s = shot()
    name = str(name)
    removed = {"model": False, "anim_set": False, "clip": False}
    refresh_report = None
    guard = vs.CUndoScopeGuard("sfm-mcp: remove model " + name)
    try:
        parent = _find_parent(s.scene, name)
        if parent is not None:
            for i in range(len(parent.children) - 1, -1, -1):
                if parent.children[i].GetName() == name:
                    parent.children.remove(i)
                    removed["model"] = True
        for i in range(len(s.animationSets) - 1, -1, -1):
            if s.animationSets[i].GetName() == name:
                s.animationSets.remove(i)
                removed["anim_set"] = True
        tg = s.FindTrackGroup("channelTrackGroup")
        if tg is not None:
            track = tg.FindTrack("animSetEditorChannels")
            if track is not None:
                clip = track.FindNamedClip(name)
                if clip is not None:
                    track.RemoveClip(clip)
                    removed["clip"] = True
        if any(removed.values()):
            refresh_report = refresh_scene_visibility()
    finally:
        del guard
    removed["ui_refresh"] = refresh_report
    return removed


def list_models():
    """List DmeGameModel elements in the scene."""
    s = shot()
    out = []

    def walk(el, parent=None, depth=0):
        if el is None or depth > 20:
            return
        try:
            if el.GetTypeString() == "DmeGameModel":
                set_name = None
                for i in range(len(s.animationSets)):
                    a = s.animationSets[i]
                    try:
                        if a.gameModel is not None and \
                                a.gameModel.GetHandle() == el.GetHandle():
                            set_name = a.GetName()
                            break
                    except Exception:
                        pass
                out.append({"name": el.GetName(),
                            "modelName": str(el.modelName),
                            "parent": parent.GetName()
                            if parent is not None else None,
                            "anim_set": set_name,
                            "bones": len(el.bones)})
            for c in el.children:
                walk(c, el, depth + 1)
        except Exception:
            pass

    walk(s.scene)
    return out
