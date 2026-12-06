# -*- coding: utf-8 -*-
"""Installer tests for the Workshop-only SFM MCP setup.

Uses synthetic game/addon/state folders only; never touches the real game
directory, Steam Workshop, or %LOCALAPPDATA%.

    py -3 -m unittest tests.test_install -v
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

from sfm_startup import installer_core as core  # noqa: E402


class InstallerTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.mkdtemp(
            prefix=".install-test-", dir=os.path.join(REPO, "tests"))
        self.game = os.path.join(self.temp, "fake-sfm", "game")
        os.makedirs(os.path.join(self.game, "usermod", "scripts", "sfm"))
        with open(os.path.join(self.game, "sfm.exe"), "wb") as handle:
            handle.write(b"fake")
        self.addon = os.path.join(self.game, "workshop", "sfm_mcp")
        self.state = os.path.join(self.temp, "state")
        self._make_addon()

    def tearDown(self):
        shutil.rmtree(self.temp, ignore_errors=True)

    # -- fixtures -----------------------------------------------------------
    def _make_addon(self):
        files = {
            "sfm_bridge.py": "# synthetic bridge\n",
            "sfm_mcp_server.py": "# synthetic server\n",
            "requirements.txt": "mcp>=2\n",
            "version.json": json.dumps({"version": "9.9.9"}) + "\n",
            "sfm_startup/installer_core.py": "# synthetic core\n",
            "sfm_startup/launcher.py": "# synthetic launcher\n",
            "tools/README.txt": "synthetic tools\n",
        }
        for relative, text in files.items():
            path = os.path.join(self.addon, *relative.split("/"))
            directory = os.path.dirname(path)
            if not os.path.isdir(directory):
                os.makedirs(directory)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(text)

    def _install(self, **kwargs):
        options = dict(python_command=sys.executable, create_venv=False)
        options.update(kwargs)
        return core.install_workshop(
            self.game, self.addon, state=self.state, **options)

    def _digest_tree(self, root):
        result = {}
        for base, _dirs, files in os.walk(root):
            for name in files:
                path = os.path.join(base, name)
                with open(path, "rb") as handle:
                    result[os.path.relpath(path, root)] = hashlib.sha256(
                        handle.read()).hexdigest()
        return result

    def _read_json(self, *parts):
        with open(os.path.join(self.state, *parts), encoding="utf-8") as h:
            return json.load(h)

    # -- install ------------------------------------------------------------
    def test_install_writes_only_per_user_state(self):
        before = self._digest_tree(self.game)
        result = self._install()

        self.assertTrue(result["ok"])
        self.assertEqual(result["channel"], "workshop")
        self.assertEqual(result["version"], "9.9.9")
        self.assertEqual(self._digest_tree(self.game), before,
                         "installer wrote inside the game folder")

        for name in ("config.py", "bridge_config.json", "install.json",
                     "mcp-connection.json"):
            self.assertTrue(os.path.isfile(os.path.join(self.state, name)),
                            name)
        self.assertTrue(os.path.isfile(
            os.path.join(self.state, "bin", "launcher.py")))
        self.assertTrue(os.path.isdir(os.path.join(self.state, "logs")))

        state = self._read_json("install.json")
        self.assertEqual(state["channel"], "workshop")
        self.assertEqual(state["addon"], self.addon)
        self.assertEqual(state["game"], self.game)
        self.assertEqual(state["version"], "9.9.9")
        self.assertEqual(state["python"], sys.executable)

        connection = self._read_json("mcp-connection.json")
        server = connection["mcpServers"]["sfm"]
        self.assertEqual(server["command"], sys.executable)
        self.assertEqual(server["args"],
                         [os.path.join(self.state, "bin", "launcher.py")])

        bridge_config = self._read_json("bridge_config.json")
        self.assertEqual(bridge_config["port"], 7250)
        self.assertTrue(bridge_config["autoinit"])

        with open(os.path.join(self.state, "config.py"),
                  encoding="utf-8") as handle:
            config = handle.read()
        self.assertIn(repr(self.game), config)

    def test_install_keeps_existing_port_and_autoinit(self):
        os.makedirs(self.state)
        with open(os.path.join(self.state, "bridge_config.json"), "w",
                  encoding="utf-8") as handle:
            json.dump({"port": 7333, "autoinit": False}, handle)
        self._install()
        self.assertEqual(self._read_json("bridge_config.json"),
                         {"port": 7333, "autoinit": False})

    def test_explicit_install_reenables_autostart(self):
        self._install()
        core.uninstall(self.game, state=self.state)
        self.assertFalse(self._read_json("bridge_config.json")["autoinit"])
        self._install(enable_autoinit=True)
        self.assertTrue(self._read_json("bridge_config.json")["autoinit"])
        self.assertEqual(self._read_json("bridge_config.json")["port"], 7250)

    def test_install_does_not_copy_the_addon(self):
        self._install(create_venv=False)
        self.assertTrue(os.path.isfile(
            os.path.join(self.addon, "sfm_bridge.py")))
        self.assertFalse(os.path.exists(
            os.path.join(self.state, "sfm_mcp")))

    def test_bundle_from_menu_resolves_addon(self):
        menu = os.path.join(
            self.game, "workshop", "scripts", "sfm", "mainmenu",
            "SFM MCP", "Install.py")
        self.assertEqual(core.bundle_from_menu(menu), self.addon)

    # -- autoinit detection -------------------------------------------------
    def test_detect_autoinit_missing(self):
        self.assertFalse(core.detect_autoinit(self.game)["installed"])

    def test_detect_autoinit_present(self):
        path = os.path.join(self.game, "workshop", "scripts", "sfm",
                            "sfm_init_local.py")
        os.makedirs(os.path.dirname(path))
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("# SFM Autoinit Script by KiwifruitDev\n")
        self.assertTrue(core.detect_autoinit(self.game)["installed"])

    def test_detect_autoinit_rejects_unrelated_file(self):
        path = os.path.join(self.game, "workshop", "scripts", "sfm",
                            "sfm_init_local.py")
        os.makedirs(os.path.dirname(path))
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("# something else\n")
        self.assertFalse(core.detect_autoinit(self.game)["installed"])

    def test_autoinit_shim_starts_bridge_from_addon(self):
        with open(os.path.join(self.addon, "sfm_bridge.py"), "w",
                  encoding="utf-8") as handle:
            handle.write("open('started.txt', 'w').write('1')\n")
        shim = os.path.join(REPO, "sfm_startup", "autoinit", "sfm_mcp.py")
        env = dict(os.environ)
        env.pop("SFM_MCP_HOME", None)
        env["SFM_MCP_STATE_DIR"] = self.state
        code = (
            "import builtins\n"
            "def _execfile(path, g=None, l=None):\n"
            "    with open(path) as handle:\n"
            "        source = handle.read()\n"
            "    exec(compile(source, path, 'exec'),\n"
            "         g if g is not None else globals(), l)\n"
            "builtins.execfile = _execfile\n"
            "exec(compile(open(r'%s').read(), r'%s', 'exec'))\n"
            % (shim, shim))
        result = subprocess.run([sys.executable, "-c", code], cwd=self.game,
                                env=env, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE,
                                universal_newlines=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(os.path.isfile(os.path.join(self.game, "started.txt")),
                        "autoinit shim did not exec the addon bridge")

    # -- uninstall ----------------------------------------------------------
    def test_uninstall_disables_autostart_and_keeps_settings(self):
        self._install()
        with mock.patch.object(core, "_stop_state_processes") as stop:
            result = core.uninstall(self.game, state=self.state)
        stop.assert_not_called()
        self.assertTrue(result["autoinit_disabled"])
        self.assertFalse(self._read_json("bridge_config.json")["autoinit"])
        self.assertTrue(os.path.isfile(
            os.path.join(self.state, "install.json")))
        self.assertTrue(os.path.isfile(
            os.path.join(self.state, "mcp-connection.json")))
        self.assertTrue(os.path.isdir(self.addon))
        self.assertIn("settings remain", result["message"])

    def test_uninstall_can_remove_local_state(self):
        self._install()
        with mock.patch.object(core, "_stop_state_processes") as stop:
            result = core.uninstall(self.game, state=self.state,
                                    remove_local=True)
        stop.assert_called()
        self.assertTrue(result["state_removed"])
        self.assertFalse(os.path.isdir(self.state))
        self.assertTrue(os.path.isdir(self.addon),
                        "uninstall must never delete the Workshop addon")
        self.assertIn("were deleted", result["message"])
        self.assertNotIn("settings remain", result["message"])

    def test_uninstall_reports_venv_kept_when_in_use(self):
        self._install()
        os.makedirs(os.path.join(self.state, "venv"), exist_ok=True)
        for name in os.listdir(self.state):
            if name == "venv":
                continue
            path = os.path.join(self.state, name)
            if os.path.isdir(path):
                shutil.rmtree(path)
            else:
                os.remove(path)
        with mock.patch.object(core, "_stop_state_processes", return_value=0), \
                mock.patch.object(core.shutil, "rmtree", return_value=None):
            result = core.uninstall(self.game, state=self.state,
                                    remove_local=True)
        self.assertTrue(result["venv_kept"])
        self.assertFalse(result["settings_kept"])
        self.assertIn("Local settings were deleted", result["message"])
        self.assertIn("close your ide or agent", result["message"].lower())

    def test_uninstall_reports_files_left_when_locked(self):
        self._install()
        with mock.patch.object(core.shutil, "rmtree", return_value=None):
            result = core.uninstall(self.game, state=self.state,
                                    remove_local=True)
        self.assertTrue(result["settings_kept"])
        self.assertIn("could not be deleted", result["message"])
        self.assertIn("install.json", result["message"])
        self.assertIn("ide or agent", result["message"].lower())

    def test_uninstall_flow_always_disables_autostart(self):
        with open(os.path.join(REPO, "sfm_startup", "installer_core.py"),
                  encoding="utf-8") as handle:
            text = handle.read()
        block = text.split('if mode == "uninstall":', 1)[1].split(
            "raise ValueError", 1)[0]
        self.assertNotIn("Disable SFM MCP autostart?", block)
        self.assertNotIn('"cancelled": True', block)
        self.assertIn("Autostart has been disabled.", block)
        self.assertIn("Close your IDE or agent", block)
        self.assertIn("result = uninstall(game)", block)

    # -- repair / unsubscribe ----------------------------------------------
    def test_repair_reports_unsubscribed_addon_and_keeps_state(self):
        self._install()
        shutil.rmtree(self.addon)
        result = core.repair(self.game, state=self.state,
                             bundle_root=self.addon,
                             python_command=sys.executable,
                             create_venv=False)
        self.assertFalse(result["ok"])
        self.assertTrue(result["addon_missing"])
        self.assertTrue(result["state_kept"])
        self.assertTrue(os.path.isfile(
            os.path.join(self.state, "install.json")))
        self.assertTrue(os.path.isfile(
            os.path.join(self.state, "mcp-connection.json")))

    def test_repair_recreates_wiped_local_state(self):
        self._install()
        shutil.rmtree(self.state)
        result = core.repair(self.game, state=self.state,
                             bundle_root=self.addon,
                             python_command=sys.executable,
                             create_venv=False)
        self.assertTrue(result["ok"])
        self.assertTrue(os.path.isfile(
            os.path.join(self.state, "install.json")))
        self.assertTrue(os.path.isfile(
            os.path.join(self.state, "mcp-connection.json")))

    def test_repair_after_resubscribe(self):
        self._install()
        shutil.rmtree(self.addon)
        core.repair(self.game, state=self.state, bundle_root=self.addon,
                    python_command=sys.executable, create_venv=False)
        self._make_addon()
        result = core.repair(self.game, state=self.state,
                             bundle_root=self.addon,
                             python_command=sys.executable,
                             create_venv=False)
        self.assertTrue(result["ok"])
        self.assertEqual(result["version"], "9.9.9")

    # -- status -------------------------------------------------------------
    def test_status_reports_state(self):
        self._install()
        status = core.status(self.game, state=self.state)
        self.assertTrue(status["addon_present"])
        self.assertTrue(status["state_present"])
        self.assertTrue(status["connection_present"])
        self.assertEqual(status["addon_version"], "9.9.9")
        self.assertEqual(status["port"], 7250)
        self.assertFalse(status["autoinit_manager"]["installed"])

    def test_validate_bundle_rejects_incomplete_addon(self):
        shutil.rmtree(os.path.join(self.addon, "sfm_startup"))
        with self.assertRaises(RuntimeError):
            core.install_workshop(
                self.game, self.addon, state=self.state,
                python_command=sys.executable, create_venv=False)


if __name__ == "__main__":
    unittest.main()
