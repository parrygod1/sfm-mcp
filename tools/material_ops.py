"""Material/MDL inspection helpers for the SFM MCP bridge.

Loaded on demand by sfm_bridge.py (Python 2.7 inside SFM). This module is
plain file parsing: no engine calls and no mutations. It reads the material
names and skin families directly from a Source MDL's studiohdr_t tables,
which is much faster than cycling skins and looking at the viewport.

Public functions:
  material_table(full_path, texture_index, num_textures, expected_names=None)
  skins_from_table(table, skin_index, num_skin_refs, num_families)
  basetexture_from_vmt(full_path)
  normalize_basetexture(texture)
"""

import os
import re
import struct

# mstudiotexture_t stride varies with MDL version. 64 is correct for the
# TF2 v49 models in this session; the others are tried as fallbacks.
TEXTURE_STRIDES = (64, 56, 60, 68)


def _as_text(value):
    """Return str in both Py2 (in-SFM) and Py3 (host-side tests)."""
    if isinstance(value, bytes) and bytes is not str:
        return value.decode("utf-8", "replace")
    return str(value)


def _read_cstring(data, pos):
    if pos < 0 or pos >= len(data):
        return None
    terminator = b"\0" if isinstance(data, bytes) and bytes is not str else "\0"
    end = data.find(terminator, pos)
    if end < 0:
        return None
    return _as_text(data[pos:end])


def material_table(full_path, texture_index, num_textures,
                   expected_names=None):
    """Read the material-name table from an MDL.

    Returns a dict with the raw file bytes, parsed names, and the stride
    that matched. expected_names (from SFM's studiohdr wrapper) makes the
    stride choice reliable.
    """
    full_path = str(full_path)
    if not os.path.isfile(full_path):
        raise ValueError("MDL file not found: %s" % full_path)
    handle = open(full_path, "rb")
    try:
        data = handle.read()
    finally:
        handle.close()

    texture_index = int(texture_index)
    num_textures = int(num_textures)
    if texture_index < 0 or texture_index >= len(data):
        raise ValueError("texture index out of range: %d (file size %d)" %
                         (texture_index, len(data)))

    expected = list(expected_names or [])
    matched_names = None
    matched_stride = None
    for stride in TEXTURE_STRIDES:
        names = []
        ok = True
        for i in range(num_textures):
            base = texture_index + i * stride
            if base + 4 > len(data):
                ok = False
                break
            name_offset = struct.unpack_from("<i", data, base)[0]
            name = _read_cstring(data, base + name_offset)
            if not name:
                ok = False
                break
            names.append(name)
        if not ok:
            continue
        if expected and names[:len(expected)] != expected:
            continue
        matched_names = names
        matched_stride = stride
        break

    if matched_names is None:
        raise ValueError("could not parse material names from %s" % full_path)

    return {
        "path": full_path,
        "data": data,
        "names": matched_names,
        "stride": matched_stride,
    }


def _identify(materials):
    """Return body + head materials for a compact variant label."""
    first = materials[0] if materials else ""
    head = None
    for material in materials:
        if "head" in os.path.basename(material).lower():
            head = material
            break
    if head is None or head == first:
        return materials[:2]
    return [first, head]


def skins_from_table(table, skin_index, num_skin_refs, num_families):
    """Build a compact skin-family table from a parsed material table.

    Full material lists are available through material_table(); this result
    only keeps the body/head names that identify each variant.
    """
    data = table["data"]
    names = table["names"]
    skin_index = int(skin_index)
    num_skin_refs = int(num_skin_refs)
    num_families = int(num_families)

    if num_skin_refs <= 0 or num_families <= 0:
        return []

    families = []
    for family in range(num_families):
        offset = skin_index + family * num_skin_refs * 2
        if offset < 0 or offset + num_skin_refs * 2 > len(data):
            raise ValueError("skin table out of range for family %d" % family)
        refs = struct.unpack_from("<%dh" % num_skin_refs, data, offset)
        materials = []
        for ref in refs:
            if 0 <= ref < len(names):
                materials.append(names[ref])
            else:
                materials.append("<%d>" % ref)
        primary = _identify(materials)
        families.append({
            "index": family,
            "label": " + ".join(os.path.basename(m) for m in primary),
            "primary": primary,
            "slot_count": len(materials),
        })
    return families


def normalize_basetexture(texture):
    """Strip path prefix/extension from a VTF path or VMT basetexture."""
    value = str(texture).replace("\\", "/").strip()
    value = re.sub(r"(?i)^(?:[^/]+/)?materials/", "", value)
    value = re.sub(r"(?i)\.vtf$", "", value)
    return value


def basetexture_from_vmt(full_path):
    """Return the $basetexture value from a Source .vmt file.

    Values are returned with forward slashes and no extension, which is the
    form SFM expects for a material override's $basetexture attribute.
    """
    full_path = str(full_path)
    if not os.path.isfile(full_path):
        raise ValueError("VMT file not found: %s" % full_path)
    handle = open(full_path, "rb")
    try:
        data = handle.read()
    finally:
        handle.close()
    data = _as_text(data)

    match = re.search(
        r'["\']\s*\$basetexture\s*["\']\s+["\']([^"\']+)["\']', data)
    if not match:
        raise ValueError("no $basetexture in %s" % full_path)
    value = match.group(1).replace("\\", "/").strip()
    value = re.sub(r"(?i)^materials/", "", value)
    value = re.sub(r"(?i)\.vtf$", "", value)
    return value
