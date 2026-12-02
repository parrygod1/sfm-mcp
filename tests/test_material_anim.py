"""Host-side tests for tools/material_anim.py.

No SFM is needed: vs, sfmUtils, the anim set and the override elements are
synthetic fakes. Run from the repo root:

    python -m unittest tests.test_material_anim -v
"""

import importlib.util
import os
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
_SPEC = importlib.util.spec_from_file_location(
    "material_anim", os.path.join(HERE, "..", "tools", "material_anim.py"))
material_anim = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(material_anim)

ATTR_TYPES = material_anim.ATTR_TYPES
LOG_ELEMENT_TYPES = material_anim.LOG_ELEMENT_TYPES
_undo_scope = material_anim._undo_scope


class UndoCounter(object):
    def __init__(self):
        self.created = 0
        self.closed = 0


class FakeGuard(object):
    def __init__(self, counter, desc):
        counter.created += 1
        self._counter = counter
        self.desc = desc

    def __del__(self):
        self._counter.closed += 1


def make_vs():
    counter = UndoCounter()
    vs = mock.MagicMock()
    vs.CUndoScopeGuard = lambda desc: FakeGuard(counter, desc)
    return vs, counter


class FakeAttr(object):
    def __init__(self, code, value=None):
        self.code = code
        self.value = value

    def GetType(self):
        return self.code

    def SetValue(self, value):
        self.value = value


class FakeElement(object):
    def __init__(self, name, mtl=None, attrs=None):
        self.name = name
        self.attrs = {"name": FakeAttr(5, name)}
        if mtl is not None:
            self.attrs["mtlName"] = FakeAttr(5, mtl)
        for key, (code, value) in (attrs or {}).items():
            self.attrs[key] = FakeAttr(code, value)

    def GetName(self):
        return self.name

    def GetValue(self, key):
        return self.attrs[key].value if key in self.attrs else None

    def HasAttribute(self, key):
        return key in self.attrs

    def GetAttribute(self, key):
        return self.attrs[key]

    def AddAttribute(self, key, code):
        self.attrs[key] = FakeAttr(code)
        return self.attrs[key]

    def SetValue(self, key, value):
        if key not in self.attrs:
            self.attrs[key] = FakeAttr(None)
        self.attrs[key].value = value


class FakeGameModel(object):
    def __init__(self, materials):
        self.materials = list(materials)


def named(name):
    item = mock.MagicMock()
    item.GetName.return_value = name
    return item


def make_anim_set(materials, controls=None, operators=None):
    anim_set = mock.MagicMock()
    anim_set.gameModel = FakeGameModel(materials)
    anim_set.controls = list(controls or [])
    anim_set.operators = list(operators or [])
    anim_set.GetFileId.return_value = 1
    return anim_set


def make_sfm_utils():
    sfm_utils = mock.MagicMock()
    sfm_utils.CreateControlledValue.return_value = (mock.MagicMock(),
                                                    mock.MagicMock())
    return sfm_utils


def shirt_elements():
    return [
        FakeElement("pauling_shirt_1", "models/x/pauling_shirt_1",
                    {"$color2": (ATTR_TYPES["vector3"], None)}),
        FakeElement("pauling_shirt_2", "models/x/pauling_shirt_2"),
    ]


class UndoScopeTest(unittest.TestCase):
    def test_context_manager_holds_and_releases_guard(self):
        vs, counter = make_vs()
        with _undo_scope(vs, "test"):
            self.assertEqual(counter.created, 1)
            self.assertEqual(counter.closed, 0)
        self.assertEqual(counter.closed, 1)

    def test_guard_released_when_block_raises(self):
        vs, counter = make_vs()
        with self.assertRaises(RuntimeError):
            with _undo_scope(vs, "test"):
                raise RuntimeError("boom")
        self.assertEqual(counter.created, 1)
        self.assertEqual(counter.closed, 1)


class LogTypeTest(unittest.TestCase):
    EXPECTED = {
        "int": "DmeIntLog",
        "float": "DmeFloatLog",
        "bool": "DmeBoolLog",
        "color": "DmeColorLog",
        "vector2": "DmeVector2Log",
        "vector3": "DmeVector3Log",
        "vector4": "DmeVector4Log",
        "qangle": "DmeQAngleLog",
        "quaternion": "DmeQuaternionLog",
    }

    def test_each_animatable_kind_selects_its_typed_log(self):
        for kind, log_type in self.EXPECTED.items():
            self.assertEqual(material_anim.log_element_type(kind), log_type,
                             kind)

    def test_type_ids_select_the_same_log_as_names(self):
        for kind, code in ATTR_TYPES.items():
            if kind in LOG_ELEMENT_TYPES:
                self.assertEqual(material_anim.log_element_type(code),
                                 material_anim.log_element_type(kind))

    def test_only_known_kinds_are_animatable(self):
        self.assertEqual(set(LOG_ELEMENT_TYPES), set(self.EXPECTED))
        self.assertTrue(set(LOG_ELEMENT_TYPES) <= set(ATTR_TYPES))

    def test_non_animatable_kinds_are_rejected(self):
        for kind in ("string", "binary", "time", "matrix"):
            with self.assertRaises(ValueError, msg=kind):
                material_anim.log_element_type(kind)

    def test_unknown_types_are_rejected(self):
        for bad in ("bogus", 999, True):
            with self.assertRaises(ValueError, msg=repr(bad)):
                material_anim.attr_kind(bad)


class PreflightTest(unittest.TestCase):
    def preflight(self, **overrides):
        args = dict(anim_set=make_anim_set(shirt_elements()),
                    control_name="shirt_color", attr_name="$color2",
                    attr_type="vector3",
                    materials=["pauling_shirt_1", "pauling_shirt_2"])
        args.update(overrides)
        return material_anim.preflight_animatable_material_param(**args)

    def test_valid_request_returns_plan(self):
        plan = self.preflight()
        self.assertEqual(plan["kind"], "vector3")
        self.assertEqual(plan["log_type"], "DmeVector3Log")
        self.assertEqual(len(plan["elements"]), 2)

    def test_missing_material_is_rejected(self):
        with self.assertRaisesRegex(ValueError,
                                    "no override element for: pauling_hair"):
            self.preflight(materials=["pauling_hair"])

    def test_attribute_type_conflict_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "conflicting attribute type"):
            self.preflight(attr_type="float")

    def test_existing_control_is_rejected(self):
        anim_set = make_anim_set(shirt_elements(),
                                 controls=[named("shirt_color")])
        with self.assertRaisesRegex(ValueError, "control already exists"):
            self.preflight(anim_set=anim_set)

    def test_existing_connection_is_rejected(self):
        anim_set = make_anim_set(shirt_elements(),
                                 operators=[named("shirt_color_conn")])
        with self.assertRaisesRegex(ValueError, "connection already exists"):
            self.preflight(anim_set=anim_set)

    def test_existing_channel_is_rejected(self):
        sfm_utils = make_sfm_utils()
        clip = mock.MagicMock()
        clip.channels = [named("shirt_color_channel")]
        sfm_utils.GetChannelsClipForAnimSet.return_value = clip
        with self.assertRaisesRegex(ValueError, "channel already exists"):
            self.preflight(shot=mock.MagicMock(), sfm_utils=sfm_utils)

    def test_unsupported_type_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "not animatable"):
            self.preflight(attr_type="string")

    def test_duplicate_material_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "duplicate target material"):
            self.preflight(materials=["pauling_shirt_1", "pauling_shirt_1"])

    def test_extra_param_type_conflict_is_rejected(self):
        elements = shirt_elements()
        elements[1].attrs["$detailframe"] = FakeAttr(ATTR_TYPES["float"], 1.0)
        with self.assertRaisesRegex(ValueError, "conflicting attribute type"):
            self.preflight(
                anim_set=make_anim_set(elements),
                extra_params=[("$detailframe", "int", 100)])

    def test_all_problems_are_reported_together(self):
        with self.assertRaises(ValueError) as caught:
            self.preflight(attr_type="string", materials=["nope"])
        message = str(caught.exception)
        self.assertIn("not animatable", message)
        self.assertIn("no override element for: nope", message)


class SetupTest(unittest.TestCase):
    def test_rejected_setup_opens_no_undo_scope_and_writes_nothing(self):
        vs, counter = make_vs()
        sfm_utils = make_sfm_utils()
        anim_set = make_anim_set(shirt_elements())
        with self.assertRaises(ValueError):
            material_anim.setup_animatable_material_param(
                anim_set, mock.MagicMock(), "shirt_color", "$color2",
                "vector3", mock.MagicMock(), "Color", ["pauling_hair"],
                vs=vs, sfm_utils=sfm_utils)
        self.assertEqual(counter.created, 0)
        self.assertFalse(sfm_utils.CreateControlledValue.called)
        self.assertEqual(vs.CreateElement.call_count, 0)
        mutating = ("CreateConnection", "AddElementToRig",
                    "AddAttributeToElement", "CreateControlledValue")
        for name in mutating:
            self.assertFalse(getattr(sfm_utils, name).called, name)

    def test_kind_selects_log_and_uses_one_undo_scope(self):
        cases = [
            ("float", "DmeFloatLog"),
            ("color", "DmeColorLog"),
            ("vector3", "DmeVector3Log"),
            ("quaternion", "DmeQuaternionLog"),
        ]
        for kind, log_type in cases:
            with self.subTest(kind=kind):
                vs, counter = make_vs()
                sfm_utils = make_sfm_utils()
                elements = [FakeElement("pauling_shirt_1", "m/1")]
                summary = material_anim.setup_animatable_material_param(
                    make_anim_set(elements), mock.MagicMock(), "c", "$attr",
                    kind, mock.MagicMock(), "Group", ["pauling_shirt_1"],
                    vs=vs, sfm_utils=sfm_utils)
                self.assertEqual(summary["log_type"], log_type)
                self.assertEqual((counter.created, counter.closed), (1, 1))
                created = [c[0][0] for c in vs.CreateElement.call_args_list]
                if kind == "float":
                    sfm_utils.CreateControlledValue.assert_called_once()
                    self.assertNotIn(log_type, created)
                else:
                    self.assertFalse(sfm_utils.CreateControlledValue.called)
                    self.assertIn(log_type, created)

    def test_extra_params_are_written_to_each_material(self):
        vs, counter = make_vs()
        elements = shirt_elements()
        material_anim.setup_animatable_material_param(
            make_anim_set(elements), mock.MagicMock(), "shirt_color",
            "$color2", "vector3", mock.MagicMock(), "Color",
            ["pauling_shirt_1", "pauling_shirt_2"],
            extra_params=[("$detailframe", "int", 100)],
            vs=vs, sfm_utils=make_sfm_utils())
        for element in elements:
            attr = element.attrs["$detailframe"]
            self.assertEqual(attr.code, ATTR_TYPES["int"])
            self.assertEqual(attr.value, 100)
        self.assertEqual(counter.closed, 1)


if __name__ == "__main__":
    unittest.main()
