# -*- coding: utf-8 -*-
"""Apply SFM's built-in animation-group template to an animation set.

Template: platform/cfg/sfm_defaultanimationgroups.txt (KeyValues).
SFM's native CreateAnimationSet uses it to sort controls into Face/Body/
Arms/Fingers/Legs/etc.; unmatched controls go to an Unknown group.
"""

import os
import re

import vs


def _tokens(text):
    text = re.sub(r"//[^\n]*", "", text)
    return [m.group(1) if m.group(1) is not None else m.group(0)
            for m in re.finditer(r'"([^"]*)"|[{}]', text)]


def parse_group_file(path):
    """Parse the KeyValues group template into nested dicts."""
    toks = _tokens(open(path).read())
    index = [0]

    def block():
        node = {}
        while index[0] < len(toks):
            tok = toks[index[0]]
            index[0] += 1
            if tok == "}":
                return node
            if tok == "{":
                continue
            key = tok
            if index[0] >= len(toks):
                break
            val = toks[index[0]]
            index[0] += 1
            if val == "{":
                child = block()
                node[key] = child
            else:
                if key in node:
                    if not isinstance(node[key], list):
                        node[key] = [node[key]]
                    node[key].append(val)
                else:
                    node[key] = val
        return node

    return block()


def _as_list(v):
    return v if isinstance(v, list) else [v]


def control_map(tree):
    """control name -> (group path tuple, optional color string)."""
    out = {}

    def walk(node, path):
        color = node.get("groupColor") if isinstance(node, dict) else None
        if not isinstance(node, dict):
            return
        for key, val in node.items():
            if key == "control":
                for name in _as_list(val):
                    if name not in out:
                        out[name] = (tuple(path), color)
            elif key != "groupColor":
                walk(val, path + [key])

    root = tree.get("groupFile", tree)
    walk(root, [])
    return out


def default_group_file():
    """Locate the template relative to SFM's game-folder cwd."""
    candidates = [
        os.path.join(os.getcwd(), "platform", "cfg",
                     "sfm_defaultanimationgroups.txt"),
        os.path.join(os.getcwd(), "cfg", "sfm_defaultanimationgroups.txt"),
    ]
    for p in candidates:
        if os.path.isfile(p):
            return p
    raise RuntimeError("cannot locate sfm_defaultanimationgroups.txt")


def analyze_groups(anim_set, group_file=None, unknown_name="Unknown"):
    """Check how well the current template matches this anim set.

    Returns exact-match coverage plus unmatched control names. Root-level
    template entries (empty path) count as unmatched.
    """
    path = group_file or default_group_file()
    mapping = control_map(parse_group_file(path))
    matched = []
    unmatched = []
    for i in range(len(anim_set.controls)):
        name = anim_set.controls[i].GetName()
        group_path, _color = mapping.get(name, ((), None))
        if group_path:
            matched.append(name)
        else:
            unmatched.append(name)
    total = len(matched) + len(unmatched)
    return {"total": total, "matched": matched, "unmatched": unmatched,
            "coverage": (float(len(matched)) / total) if total else 0.0,
            "template": path, "unknown": unknown_name}


def apply_groups(anim_set, group_file=None, unknown_name="Unknown",
                 mode="auto", min_coverage=0.5):
    """Re-sort anim_set.controls using the built-in group template.

    mode:
      auto    - use template only when exact-match coverage >= threshold;
                otherwise put everything in one `all` group
      template- always apply exact matches + Unknown
      all     - always use one `all` group

    Returns coverage and fallback information. The template is re-read on
    every call, so user modifications are respected.
    """
    path = group_file or default_group_file()
    report = analyze_groups(anim_set, path, unknown_name)
    root = anim_set.GetRootControlGroup()
    file_id = anim_set.GetFileId()

    for i in range(len(root.children) - 1, -1, -1):
        root.children.remove(i)
    for i in range(len(root.controls) - 1, -1, -1):
        root.controls.remove(i)

    fallback = mode == "all" or (mode == "auto" and
                                 report["coverage"] < float(min_coverage))
    if fallback:
        allg = vs.CreateElement("DmeControlGroup", "all", file_id)
        root.children.AddToTail(allg)
        for i in range(len(anim_set.controls)):
            allg.AddControl(anim_set.controls[i])
        report["mode"] = "all"
        report["fallback"] = True
        report["groups"] = [["all"]]
        return report

    mapping = control_map(parse_group_file(path))
    groups = {}

    def get_group(names, color):
        key = tuple(names)
        if key in groups:
            return groups[key]
        parent = root
        for depth in range(len(names)):
            sub = tuple(names[:depth + 1])
            if sub not in groups:
                g = vs.CreateElement("DmeControlGroup", names[depth], file_id)
                parent.children.AddToTail(g)
                groups[sub] = g
                if color:
                    try:
                        parts = [int(x) for x in str(color).split()]
                        if len(parts) == 4:
                            g.SetGroupColor(vs.Color(parts[0], parts[1],
                                                     parts[2], parts[3]), True)
                    except Exception:
                        pass
            parent = groups[sub]
        return groups[key]

    assigned = {}
    for i in range(len(anim_set.controls)):
        c = anim_set.controls[i]
        name = c.GetName()
        path_names, color = mapping.get(name, ((unknown_name,), None))
        if not path_names:
            path_names = (unknown_name,)
        get_group(path_names, color).AddControl(c)
        assigned[name] = list(path_names)

    report["mode"] = "template"
    report["fallback"] = False
    report["groups"] = [list(k) for k in groups.keys()]
    report["assigned"] = assigned
    return report
