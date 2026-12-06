"""Host-side tests for the P0 error codes and snapshot surface.

The bridge imports SFM-only modules, so its contract is asserted from
source; the server side is exercised directly.

    python -m unittest tests.test_error_codes -v
"""

import inspect
import json
import os
import tempfile
import unittest
from unittest import mock

import sfm_mcp_server as srv


class BridgeErrorFormatTests(unittest.TestCase):
    def test_typed_error_prefix(self):
        error = srv._BridgeError("bridge_timeout", "no answer")
        with mock.patch.object(srv, "_call", side_effect=error):
            self.assertEqual(srv._call_str("ping"),
                             "ERROR[bridge_timeout]: no answer")

    def test_untyped_error_keeps_prefix(self):
        with mock.patch.object(srv, "_call",
                               side_effect=RuntimeError("boom")):
            self.assertEqual(srv._call_str("ping"), "ERROR: boom")

    def test_bridge_error_carries_code(self):
        error = srv._BridgeError("no_document", "open a session")
        self.assertEqual(error.code, "no_document")
        self.assertEqual(str(error), "open a session")


class SceneSnapshotSurfaceTests(unittest.TestCase):
    def test_detail_is_forwarded(self):
        with mock.patch.object(srv, "_call_str", return_value="{}") as call:
            srv.scene_snapshot(detail="manifest", filter="rig", limit=5)
        call.assert_called_once_with(
            "scene_snapshot", filter="rig", limit=5, detail="manifest")

    def test_detail_defaults_to_summary(self):
        params = inspect.signature(srv.scene_snapshot).parameters
        self.assertEqual(params["detail"].default, "summary")

    def test_instructions_carry_recovery_policy(self):
        self.assertIn("Never repeat an unchanged call", srv.INSTRUCTIONS)
        self.assertIn('detail="manifest"', srv.INSTRUCTIONS)
        self.assertIn("LOCAL space", srv.INSTRUCTIONS)


class AttachMapTests(unittest.TestCase):
    def test_attach_map_forwards_mapname(self):
        with mock.patch.object(srv, "_call_str", return_value="{}") as call:
            srv.attach_map(mapname="devland")
        call.assert_called_once_with("attach_map", mapname="devland")

    def test_bridge_attach_map_is_guarded_and_normalized(self):
        here = os.path.dirname(os.path.abspath(__file__))
        with open(os.path.join(here, "..", "sfm_bridge.py"), "r",
                  encoding="utf-8") as handle:
            source = handle.read()
        for marker in ("def t_attach_map", "CUndoScopeGuard",
                       'base + ".bsp"', '"attach_map": t_attach_map'):
            self.assertTrue(marker in source, marker)


class PathsTests(unittest.TestCase):
    def test_paths_returns_install_fields_without_bridge(self):
        with mock.patch.object(srv, "_call",
                               side_effect=AssertionError("bridge touched")):
            data = json.loads(srv.paths())
        for key in ("sfm_game_dir", "sfm_exe", "sfm_exe_exists",
                    "sessions_dir", "sessions", "default_session",
                    "default_session_exists", "addon_dir", "state_dir",
                    "source"):
            self.assertIn(key, data)
        self.assertIn(data["source"], ("config", "inferred", "missing"))

    def test_paths_lists_only_dmx_newest_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("b.dmx", "a.dmx", "notes.txt"):
                with open(os.path.join(tmp, name), "w"):
                    pass
            with mock.patch.object(srv, "_sessions_dir", return_value=tmp):
                data = json.loads(srv.paths())
        self.assertEqual(sorted(data["sessions"]), ["a.dmx", "b.dmx"])


class LightSpawnSourceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        here = os.path.dirname(os.path.abspath(__file__))
        with open(os.path.join(here, "..", "tools", "light_spawn.py"), "r",
                  encoding="utf-8") as handle:
            cls.source = handle.read()

    def test_native_light_controls_present(self):
        for marker in ("LIGHT_PROPS", "ambientIntensity", "color_pack",
                       "DmePackColorOperator", "horizontalFOV", "edgeHeight",
                       "casts_shadows"):
            self.assertTrue(marker in self.source, marker)


class BridgeSourceTests(unittest.TestCase):
    """The bridge cannot be imported on the host; assert the contract."""

    @classmethod
    def setUpClass(cls):
        here = os.path.dirname(os.path.abspath(__file__))
        with open(os.path.join(here, "..", "sfm_bridge.py"), "r",
                  encoding="utf-8") as handle:
            cls.source = handle.read()

    def test_typed_codes_present(self):
        for code in ("no_document", "bridge_timeout", "not_found",
                     "invalid_argument", "unknown_tool"):
            self.assertIn(code, self.source)

    def test_manifest_and_state_present(self):
        for marker in ("def _scene_manifest", "def _state_id",
                       'out["detail"] = detail', "hashlib.sha1"):
            self.assertTrue(marker in self.source, marker)

    def test_scope_labels_present(self):
        for marker in ('out["space"] = "local"',
                       'out["counts"]["scope"]',
                       'out["scope"] = "animation_sets"',
                       'out["units"] = "degrees"'):
            self.assertTrue(marker in self.source, marker)


if __name__ == "__main__":
    unittest.main()
