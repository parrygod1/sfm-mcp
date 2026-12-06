"""Host-side coverage for the current MCP tool surface.

The bridge runs inside SFM, so these tests exercise the Python-3 server
layer with a mocked `_call_str` and assert the bridge-side contract from
source. Run from the repo root:

    python -m unittest tests.test_tools -v
"""

import inspect
import json
import os
import unittest
from unittest import mock

import sfm_mcp_server as srv

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)

EXPECTED_TOOLS = {
    "animate", "animate_batch", "attach_map", "audit_anim", "batch_call",
    "bodygroup_ops", "create_model", "docs", "execute_python", "find_dag",
    "get_flex", "get_selection", "get_transform", "help", "launch_sfm",
    "list_dags", "list_elements", "material_ops", "move", "open_session",
    "paths", "ping", "read_pos", "read_rot", "refresh_frame",
    "remove_element", "rotate", "run_console_command", "save_session",
    "scene_snapshot", "select", "set_flex", "set_head_time", "spawn_camera",
    "spawn_light", "spawn_model",
}

LOCAL_TOOLS = {"docs", "help", "paths", "launch_sfm"}


def _sample(parameter):
    annotation = parameter.annotation
    if annotation is str:
        return "x"
    if annotation is int:
        return 1
    if annotation is float:
        return 1.0
    if annotation is bool:
        return True
    if getattr(annotation, "__origin__", None) in (list, tuple):
        return ["x"]
    return "x"


def _required_kwargs(function):
    kwargs = {}
    for parameter in inspect.signature(function).parameters.values():
        if parameter.default is inspect.Parameter.empty:
            kwargs[parameter.name] = _sample(parameter)
    return kwargs


class ToolSurfaceTests(unittest.TestCase):
    def test_expected_surface(self):
        self.assertEqual(set(srv.TOOL_HELP), EXPECTED_TOOLS)

    def test_every_tool_is_callable_and_documented(self):
        for name in sorted(EXPECTED_TOOLS):
            function = getattr(srv, name)
            self.assertTrue(callable(function), name)
            text = srv.help(name)
            self.assertTrue(text and not text.startswith("ERROR:"), name)

    def test_help_lists_the_surface(self):
        topics = set(json.loads(srv.help(""))["topics"])
        self.assertEqual(topics, EXPECTED_TOOLS)

    def test_no_mouse_tools(self):
        for name in ("apply_native_rig", "anim_set_select_status"):
            self.assertNotIn(name, srv.TOOL_HELP)
            self.assertFalse(hasattr(srv, name), name)

    def test_instructions_match_surface(self):
        self.assertIn("36 tools", srv.INSTRUCTIONS)
        self.assertNotIn("apply_native_rig", srv.INSTRUCTIONS)

    def test_forwarding_for_every_bridge_tool(self):
        for name in sorted(EXPECTED_TOOLS - LOCAL_TOOLS):
            function = getattr(srv, name)
            kwargs = _required_kwargs(function)
            with mock.patch.object(srv, "_call_str",
                                   return_value="{}") as call:
                function(**kwargs)
            self.assertTrue(call.called, name)
            self.assertEqual(call.call_args.args[0], name, name)


class DocsTests(unittest.TestCase):
    def test_docs_have_no_removed_topics(self):
        topics = set(json.loads(srv.docs(""))["topics"])
        self.assertIn("skill:sfm-fatal-patterns", topics)
        self.assertIn("doc:sessions", topics)
        self.assertIn("doc:constraints-and-ik", topics)
        self.assertNotIn("skill:sfm-crash-triage", topics)
        self.assertNotIn("skill:sfm-create-rig", topics)
        self.assertNotIn("doc:crash-forensics", topics)

    def test_removed_docs_error(self):
        for topic in ("skill:sfm-crash-triage", "skill:sfm-create-rig",
                      "doc:crash-forensics"):
            self.assertTrue(srv.docs(topic).startswith("ERROR:"), topic)

    def test_constraints_doc_is_script_only(self):
        text = srv.docs("doc:constraints-and-ik")
        self.assertIn("Constraints and IK", text)
        self.assertIn("IKConstraint", text)
        self.assertNotIn("mouse", text.lower())

    def test_fatal_patterns_ships(self):
        text = srv.docs("skill:sfm-fatal-patterns")
        self.assertIn("Fatal Patterns", text)
        self.assertIn("CUndoScopeGuard", text)


class RemovedFilesTests(unittest.TestCase):
    def test_mouse_and_crash_files_are_not_in_the_runtime(self):
        for relative in ("tools/animation_set_select.py",
                         "docs/crash-forensics.md"):
            self.assertFalse(os.path.isfile(
                os.path.join(REPO, *relative.split("/"))), relative)
        self.assertTrue(os.path.isfile(
            os.path.join(REPO, "dev", "crash-forensics.md")))
        self.assertTrue(os.path.isfile(
            os.path.join(REPO, "docs", "constraints-and-ik.md")))

    def test_bridge_has_no_mouse_tools(self):
        with open(os.path.join(REPO, "sfm_bridge.py"), "r",
                  encoding="utf-8") as handle:
            source = handle.read()
        for marker in ("t_apply_native_rig", "t_anim_set_select_status",
                       "animation_set_select"):
            self.assertNotIn(marker, source)


if __name__ == "__main__":
    unittest.main()
