"""Host-side tests for the token-optimization changes in sfm_mcp_server.py.

No SFM and no real bridge are needed: the MCP SDK is stubbed and the TCP
socket is fake. Run from the repo root:

    python -m unittest tests.test_token_opt -v
"""

import importlib.util
import inspect
import json
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")


def _stub_modules():
    mcp = types.ModuleType("mcp")
    server_pkg = types.ModuleType("mcp.server")
    mcpserver = types.ModuleType("mcp.server.mcpserver")
    types_mod = types.ModuleType("mcp.types")

    class MCPServer(object):
        def __init__(self, name, instructions=None, version=None):
            self.name = name
            self.instructions = instructions
            self.version = version
            self.tools = {}

        def tool(self, *args, **kwargs):
            def deco(fn):
                self.tools[fn.__name__] = fn
                return fn
            return deco

    class ToolAnnotations(object):
        def __init__(self, **kwargs):
            self.__dict__.update(kwargs)

    mcpserver.MCPServer = MCPServer
    types_mod.ToolAnnotations = ToolAnnotations
    mcp.server = server_pkg
    server_pkg.mcpserver = mcpserver

    for name, module in (("mcp", mcp), ("mcp.server", server_pkg),
                         ("mcp.server.mcpserver", mcpserver),
                         ("mcp.types", types_mod)):
        sys.modules[name] = module


_stub_modules()
_SPEC = importlib.util.spec_from_file_location(
    "sfm_mcp_server_under_test", os.path.join(ROOT, "sfm_mcp_server.py"))
srv = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(srv)


class FakeStream(object):
    def __init__(self, lines):
        self.lines = lines

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def readline(self):
        return self.lines.pop(0) if self.lines else ""


class FakeSocket(object):
    def __init__(self, responses):
        self.responses = list(responses)
        self.sent = []
        self.closed = False

    def sendall(self, payload):
        self.sent.append(payload)

    def makefile(self, mode):
        return FakeStream(self.responses)

    def close(self):
        self.closed = True


def ok_response(data):
    return json.dumps({"ok": True, "data": data}) + "\n"


class TokenOptimizationTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_log_dir = srv._LOG_DIR
        srv._LOG_DIR = self._tmp.name
        srv._RESULT_CACHE.clear()

    def tearDown(self):
        srv._LOG_DIR = self._old_log_dir
        srv._RESULT_CACHE.clear()
        self._tmp.cleanup()

    def test_every_tool_has_a_short_description(self):
        for name, full in srv.TOOL_HELP.items():
            self.assertIn(name, srv._SHORT, name)
            fn = getattr(srv, name)
            self.assertEqual(fn.__doc__, srv._SHORT[name], name)
        for name in ("help", "batch_call", "scene_snapshot"):
            self.assertIn(name, srv.TOOL_HELP)

    def test_trimmed_tool_surface(self):
        names = set(srv.mcp.tools)
        self.assertEqual(len(names), 35)
        self.assertIn("list_elements", names)
        self.assertIn("remove_element", names)
        self.assertIn("animate", names)
        self.assertIn("docs", names)
        removed = {"key_rot", "key_pos", "key_value", "session_info",
                   "list_animation_sets", "list_models", "list_lights",
                   "list_cameras", "remove_model", "remove_light",
                   "remove_camera", "animate_rot", "animate_pos",
                   "animate_value", "screenshot_window"}
        self.assertFalse(names & removed)
        self.assertIn("kind", inspect.signature(srv.list_elements).parameters)
        self.assertIn("scene models", srv.help("list_elements"))

    def test_help_returns_full_docs(self):
        text = srv.help("list_dags")
        self.assertIn("insensitive name substring", text)
        self.assertTrue(srv.help("").startswith('{"topics":'))
        self.assertTrue(srv.help("nope").startswith("ERROR:"))

    def test_compact_output_and_usage_log(self):
        with mock.patch.object(srv, "_call", return_value={"a": [1, 2, 3]}):
            text = srv._call_str("ping")
        self.assertEqual(text, '{"a":[1,2,3]}')
        self.assertNotIn("\n", text)
        with open(os.path.join(self._tmp.name, "usage.log"),
                  encoding="utf-8") as handle:
            line = handle.read()
        self.assertIn("tool=ping chars=13 ok=1", line)

    def test_short_error_text(self):
        with mock.patch.object(srv, "_call",
                               side_effect=RuntimeError("bridge not reachable")):
            self.assertEqual(srv._call_str("ping"),
                             "ERROR: bridge not reachable")

    def test_structural_cache_invalidated_by_write(self):
        sock = FakeSocket([ok_response({"total": 1}),
                           ok_response({"moved": True}),
                           ok_response({"total": 2})])
        with mock.patch.object(srv, "_bridge_socket", return_value=sock):
            first = srv._call("list_dags", limit=50)
            second = srv._call("list_dags", limit=50)
            self.assertEqual(first, {"total": 1})
            self.assertEqual(second, {"total": 1})
            self.assertEqual(len(sock.sent), 1)
            self.assertEqual(
                srv._call("move", name="head", x=1, y=0, z=0),
                {"moved": True})
            self.assertEqual(len(sock.sent), 2)
            third = srv._call("list_dags", limit=50)
            self.assertEqual(third, {"total": 2})
            self.assertEqual(len(sock.sent), 3)

    def test_list_arguments_do_not_break_cache_key(self):
        sock = FakeSocket([ok_response({"selected": 2})])
        with mock.patch.object(srv, "_bridge_socket", return_value=sock):
            result = srv._call("select", names=["head", "neck"],
                               clear_first=True)
        self.assertEqual(result, {"selected": 2})

    def test_instructions_are_short_and_point_to_help(self):
        self.assertLess(len(srv.INSTRUCTIONS), 800)
        self.assertIn("help(topic)", srv.INSTRUCTIONS)
        self.assertIn("scene_snapshot()", srv.INSTRUCTIONS)
        self.assertIn('docs("agents")', srv.INSTRUCTIONS)

    def test_docs_serves_agents_skills_and_reference(self):
        topics = json.loads(srv.docs())["topics"]
        self.assertIn("agents", topics)
        self.assertIn("skills", topics)
        self.assertIn("skill:sfm-animation", topics)
        self.assertIn("doc:animation", topics)
        self.assertIn("Agent workflow", srv.docs("agents"))
        self.assertIn("sfm-animation", srv.docs("skills"))
        self.assertIn("Animation", srv.docs("skill:sfm-animation"))
        self.assertIn("Animation", srv.docs("doc:animation"))
        self.assertTrue(srv.docs("skill:nope").startswith("ERROR:"))
        self.assertTrue(srv.docs("doc:../secret").startswith("ERROR:"))
        self.assertTrue(srv.docs("nope").startswith("ERROR:"))


if __name__ == "__main__":
    unittest.main()
