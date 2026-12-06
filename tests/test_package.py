# -*- coding: utf-8 -*-
"""Tests for the Workshop packaging script.

    py -3 -m unittest tests.test_package -v
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
sys.path.insert(0, os.path.join(REPO, "tools"))
from sfm_startup import installer_core as core  # noqa: E402
import package_workshop  # noqa: E402


class PackageTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.mkdtemp(
            prefix=".package-test-", dir=os.path.join(REPO, "tests"))
        self.out = os.path.join(self.temp, "workshop")

    def tearDown(self):
        shutil.rmtree(self.temp, ignore_errors=True)

    def _build(self):
        result = subprocess.run(
            [sys.executable, os.path.join(REPO, "tools",
                                          "package_workshop.py"),
             "--out", self.out],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            universal_newlines=True)
        self.assertEqual(result.returncode, 0,
                         result.stdout + "\n" + result.stderr)

    def test_package_layout(self):
        self._build()
        required = [
            "sfm_mcp/sfm_bridge.py",
            "sfm_mcp/sfm_mcp_server.py",
            "sfm_mcp/requirements.txt",
            "sfm_mcp/version.json",
            "sfm_mcp/sfm_startup/installer_core.py",
            "sfm_mcp/sfm_startup/launcher.py",
            "sfm_mcp/tools/animate.py",
            "sfm_mcp/docs/installation.md",
            "sfm_mcp/docs/constraints-and-ik.md",
            "sfm_mcp/AGENTS.md",
            "scripts/sfm/autoinit/sfm_mcp.py",
            "scripts/sfm/mainmenu/SFM MCP/Install.py",
            "scripts/sfm/mainmenu/SFM MCP/Repair.py",
            "scripts/sfm/mainmenu/SFM MCP/Uninstall.py",
            "scripts/sfm/mainmenu/SFM MCP/Config.py",
        ]
        for relative in required:
            path = os.path.join(self.out, *relative.split("/"))
            self.assertTrue(os.path.isfile(path), relative)
        skills = os.path.join(self.out, "sfm_mcp", "agent", "skills")
        self.assertTrue(os.path.isdir(skills))
        self.assertTrue(any(
            os.path.isfile(os.path.join(skills, name, "SKILL.md"))
            for name in os.listdir(skills)))

    def test_package_carries_version(self):
        self._build()
        with open(os.path.join(self.out, "sfm_mcp", "version.json"),
                  encoding="utf-8") as handle:
            manifest = json.load(handle)
        self.assertEqual(manifest["version"], package_workshop.read_version())
        self.assertEqual(manifest["name"], "sfm-mcp")
        self.assertNotIn("dev", manifest)
        # The repo root no longer ships a version.json; VERSION is the source.
        self.assertFalse(os.path.isfile(os.path.join(REPO, "version.json")))

    def test_package_excludes_dev_files(self):
        self._build()
        self.assertFalse(os.path.exists(os.path.join(
            self.out, "sfm_mcp", "tools", "package_workshop.py")))
        for base, dirs, files in os.walk(self.out):
            for name in dirs:
                self.assertNotIn(name, ("__pycache__", "tests", ".git",
                                        "logs", "shots", "tmp"))
            for name in files:
                self.assertFalse(name.endswith((".pyc", ".pyo", ".mdmp")),
                                 name)
                self.assertNotEqual(name, "config.py",
                                    "machine config must not ship")

    def test_default_output_is_artifacts(self):
        self.assertTrue(package_workshop.DEFAULT_OUT.endswith("artifacts"))
        self.assertEqual(package_workshop.DEFAULT_OUT,
                         os.path.join(REPO, "artifacts"))

    def test_package_excludes_development_material(self):
        self._build()
        for relative in ("sfm_mcp/dev",
                         "sfm_mcp/docs/crash-forensics.md",
                         "sfm_mcp/tools/analyze_mdmp.py",
                         "sfm_mcp/tools/animation_set_select.py"):
            self.assertFalse(os.path.exists(os.path.join(
                self.out, *relative.split("/"))), relative)
        skills = os.path.join(self.out, "sfm_mcp", "agent", "skills")
        names = set(os.listdir(skills))
        self.assertIn("sfm-fatal-patterns", names)
        self.assertNotIn("sfm-crash-triage", names)
        self.assertNotIn("sfm-create-rig", names)

    def test_package_has_no_mouse_tools(self):
        self._build()
        with open(os.path.join(self.out, "sfm_mcp", "sfm_bridge.py"),
                  encoding="utf-8") as handle:
            bridge = handle.read()
        with open(os.path.join(self.out, "sfm_mcp", "sfm_mcp_server.py"),
                  encoding="utf-8") as handle:
            server = handle.read()
        for marker in ("t_apply_native_rig", "t_anim_set_select_status",
                       "animation_set_select"):
            self.assertNotIn(marker, bridge)
        for marker in ("apply_native_rig", "anim_set_select_status"):
            self.assertNotIn(marker, server)
        with open(os.path.join(self.out, "sfm_mcp", "docs",
                               "constraints-and-ik.md"),
                  encoding="utf-8") as handle:
            self.assertNotIn("mouse", handle.read().lower())

    def test_package_rebuild_is_clean(self):
        self._build()
        stale = os.path.join(self.out, "sfm_mcp", "stale.txt")
        with open(stale, "w", encoding="utf-8") as handle:
            handle.write("old")
        self._build()
        self.assertFalse(os.path.exists(stale))

    def test_config_dialog_contract(self):
        config_path = os.path.join(
            REPO, "sfm_startup", "menu", "SFM MCP", "Config.py")
        with open(config_path, encoding="utf-8") as handle:
            text = handle.read()
        for removed in ("autostart_label", "apply_button", "close_button",
                        "Autostart:", "Apply", "Close", "connection_text",
                        "clients"):
            self.assertNotIn(removed, text)
        for required in ("server_label", "QTextEdit", "setReadOnly(True)",
                         "setPlainText(text)", "Connection snippet",
                         "self._save_port()", "toggled.connect",
                         "addStretch(1)"):
            self.assertIn(required, text)

    def test_install_result_shows_readonly_connection(self):
        with open(os.path.join(REPO, "sfm_startup", "installer_core.py"),
                  encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("QTextEdit", text)
        self.assertIn("setReadOnly(True)", text)
        self.assertIn("setPlainText(connection)", text)

    def test_menu_scripts_do_not_require_file_variable(self):
        menu = os.path.join(REPO, "sfm_startup", "menu", "SFM MCP")
        for name in sorted(os.listdir(menu)):
            if not name.endswith(".py"):
                continue
            with open(os.path.join(menu, name), encoding="utf-8") as handle:
                text = handle.read()
            self.assertNotIn("= __file__", text,
                             "%s reads __file__; SFM does not define it" % name)
            self.assertIn("os.getcwd()", text, name)

    def test_package_installs_into_fake_game(self):
        self._build()
        game = os.path.join(self.temp, "game")
        os.makedirs(os.path.join(game, "usermod", "scripts", "sfm"))
        with open(os.path.join(game, "sfm.exe"), "wb") as handle:
            handle.write(b"fake")
        shutil.copytree(self.out, os.path.join(game, "workshop"))
        state = os.path.join(self.temp, "state")
        result = core.install_workshop(
            game, state=state, python_command=sys.executable,
            create_venv=False)
        self.assertTrue(result["ok"])
        self.assertEqual(result["addon"],
                         os.path.join(game, "workshop", "sfm_mcp"))
        self.assertEqual(result["version"], package_workshop.read_version())
        self.assertTrue(os.path.isfile(os.path.join(
            state, "bin", "launcher.py")))
        # The packaged addon still exposes AGENTS/docs/skills to the server.
        self.assertTrue(os.path.isfile(os.path.join(
            game, "workshop", "sfm_mcp", "AGENTS.md")))
        self.assertTrue(os.path.isdir(os.path.join(
            game, "workshop", "sfm_mcp", "agent", "skills")))


if __name__ == "__main__":
    unittest.main()
