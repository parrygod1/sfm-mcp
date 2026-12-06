# -*- coding: utf-8 -*-
"""Tests for dev/make_publish_list.py (development tool, not packaged).

    py -3 -m unittest tests.test_publish_list -v
"""

import contextlib
import importlib.util
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(REPO, "dev", "make_publish_list.py")


def load_script():
    spec = importlib.util.spec_from_file_location("make_publish_list", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class PublishListTest(unittest.TestCase):
    def setUp(self):
        self.tool = load_script()
        self.temp = tempfile.mkdtemp(
            prefix=".publish-list-test-", dir=os.path.join(REPO, "tests"))
        self.addCleanup(self._remove, self.temp)
        # <workshop>/sfm_mcp plus the two scripts trees the item installs.
        self.shop = os.path.join(self.temp, "workshop")
        self.root = os.path.join(self.shop, "sfm_mcp")
        addon_files = [
            "version.json",
            "AGENTS.md",
            "requirements.txt",
            "sfm_bridge.py",
            os.path.join("docs", "animation.md"),
            os.path.join("tools", "animate.py"),
            os.path.join("agent", "skills", "sfm-animation", "SKILL.md"),
            os.path.join("__pycache__", "animate.cpython-310.pyc"),
            "stale.pyc",
        ]
        menu_files = ["Config.py", "Install.py", "Repair.py", "Uninstall.py"]
        for relative in addon_files:
            self._write(self.root, relative)
        for relative in menu_files:
            self._write(self.shop, "scripts/sfm/mainmenu/SFM MCP/" + relative)
        self._write(self.shop, "scripts/sfm/autoinit/sfm_mcp.py")
        # Not ours: the Autoinit Manager addon ships in the same folder.
        self._write(self.shop, "scripts/sfm/autoinit/autoinit_manager.py")

    @staticmethod
    def _write(root, relative):
        path = os.path.join(root, *relative.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("x")
        return path

    @staticmethod
    def _remove(path):
        import shutil
        shutil.rmtree(path, ignore_errors=True)

    def test_iter_files_includes_every_type_and_skips_bytecode(self):
        relative = [path.relative_to(self.root).as_posix()
                    for path in self.tool.iter_files(self.root)]
        self.assertIn("AGENTS.md", relative)
        self.assertIn("version.json", relative)
        self.assertIn("requirements.txt", relative)
        self.assertIn("docs/animation.md", relative)
        self.assertIn("agent/skills/sfm-animation/SKILL.md", relative)
        self.assertFalse([name for name in relative if "pycache" in name
                          or name.endswith(".pyc")])

    def test_collect_adds_menu_scripts_and_autoinit_shim(self):
        names = [path.name for path in self.tool.collect(self.root)]
        self.assertEqual(names[-5:],
                         ["Config.py", "Install.py", "Repair.py",
                          "Uninstall.py", "sfm_mcp.py"])
        self.assertNotIn("autoinit_manager.py", names)
        self.assertEqual(len(names), 12)
        for path in self.tool.collect(self.root):
            self.assertTrue(path.is_file(), path)

    def test_collect_can_skip_optional_trees(self):
        names = [path.name
                 for path in self.tool.collect(self.root, with_menu=False,
                                               with_autoinit=False)]
        self.assertEqual(len(names), 7)
        self.assertNotIn("Config.py", names)
        self.assertNotIn("sfm_mcp.py", names)

    def test_line_is_semicolon_separated_absolute_paths(self):
        line = self.tool.build_list(self.root)
        entries = line.split(";")
        self.assertEqual(len(entries), 12)
        for entry in entries:
            self.assertTrue(os.path.isabs(entry), entry)
            self.assertTrue(os.path.isfile(entry), entry)
            self.assertEqual(entry, entry.strip(), "paths must not be padded")
        self.assertTrue(entries[-1].endswith(os.path.join(
            "autoinit", "sfm_mcp.py")), entries[-1])

    def test_main_writes_the_line_and_keeps_stdout_clean(self):
        out = os.path.join(self.temp, "publish-list.txt")
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), \
                contextlib.redirect_stderr(stderr):
            code = self.tool.main(["--root", self.root, "--out", out])
        self.assertEqual(code, 0)
        written = Path(out).read_text(encoding="utf-8")
        self.assertEqual(stdout.getvalue().strip(), written.strip())
        self.assertEqual(len(written.strip().split(";")), 12)
        self.assertIn("files: 12", stderr.getvalue())

    def test_main_honours_no_autoinit(self):
        out = os.path.join(self.temp, "no-autoinit.txt")
        with contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            self.tool.main(["--root", self.root, "--out", out,
                            "--no-autoinit"])
        self.assertEqual(len(Path(out).read_text(encoding="utf-8")
                             .strip().split(";")), 11)

    def test_main_copies_to_clipboard_when_asked(self):
        with mock.patch.object(self.tool, "copy_to_clipboard") as copy:
            with contextlib.redirect_stdout(io.StringIO()), \
                    contextlib.redirect_stderr(io.StringIO()):
                self.tool.main(["--root", self.root, "--clipboard", "--quiet"])
        copy.assert_called_once()
        self.assertEqual(copy.call_args[0][0].count(";"), 11)

    def test_requires_an_addon_folder(self):
        empty = os.path.join(self.temp, "empty")
        os.makedirs(empty, exist_ok=True)
        with self.assertRaises(SystemExit) as raised:
            self.tool.main(["--root", empty, "--quiet"])
        self.assertIn("Not an SFM MCP addon folder", str(raised.exception))

    def test_resolves_addon_from_environment(self):
        with mock.patch.dict(os.environ, {"SFM_MCP_ADDON": self.root}):
            self.assertEqual(os.path.normcase(str(self.tool.find_addon_root())),
                             os.path.normcase(self.root))


if __name__ == "__main__":
    unittest.main()
