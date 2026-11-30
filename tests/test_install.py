import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

from sfm_startup import installer_core as core


class InstallerTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.mkdtemp(
            prefix=".install-test-", dir=os.path.join(REPO, "tests"))
        self.game = os.path.join(self.temp, "fake-sfm")
        os.makedirs(os.path.join(self.game, "usermod", "scripts", "sfm"))
        with open(os.path.join(self.game, "sfm.exe"), "wb") as handle:
            handle.write(b"fake")
        self.runtime = os.path.join(self.temp, "runtime")
        self.source_files = (
            "sfm_bridge.py", "sfm_mcp_server.py", "config.py",
            "tools/model_spawn.py", "sfm_startup/installer_core.py")
        self.before = {
            name: self._digest(os.path.join(REPO, name))
            for name in self.source_files if os.path.isfile(
                os.path.join(REPO, name))
        }

    def tearDown(self):
        shutil.rmtree(self.temp, ignore_errors=True)

    def _digest(self, path):
        with open(path, "rb") as handle:
            return hashlib.sha256(handle.read()).hexdigest()

    def _read_text(self, path):
        with open(path, "r", encoding="utf-8") as handle:
            return handle.read()

    def _read_json(self, path):
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)

    def _run_install(self):
        command = [
            sys.executable, os.path.join(REPO, "install.py"),
            "--yes", "--sfm-dir", self.game,
            "--mcp-dir", self.runtime,
        ]
        result = subprocess.run(
            command, cwd=REPO, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(result.returncode, 0,
                         result.stdout + "\n" + result.stderr)
        return result

    def test_repo_install_repair_uninstall_and_source_preserved(self):
        self._run_install()

        self.assertTrue(os.path.isfile(os.path.join(
            self.runtime, "sfm_bridge.py")))
        self.assertTrue(os.path.isfile(os.path.join(
            self.runtime, "sfm_mcp_server.py")))
        self.assertTrue(os.path.isfile(os.path.join(
            self.runtime, core.RUNTIME_MARKER)))

        paths = core._state_paths(self.game)
        with open(paths["marker"], "r") as handle:
            self.assertEqual(handle.read().strip(), self.runtime)

        bridge_config = self._read_json(os.path.join(
            self.game, "sfmmcp", "bridge_config.json"))
        self.assertEqual(bridge_config["port"], 7250)
        self.assertTrue(bridge_config["autoinit"])

        startup = self._read_text(paths["startup"])
        self.assertEqual(startup.count(core.BEGIN_MARKER), 1)
        self.assertEqual(startup.count(core.END_MARKER), 1)
        self.assertIn("execfile", startup)

        self.assertEqual(
            os.path.normpath(paths["menu"]),
            os.path.normpath(os.path.join(
                self.game, "workshop", "scripts", "sfm", "mainmenu",
                "SFM MCP")))
        menu_files = sorted(name for name in os.listdir(paths["menu"])
                            if name.endswith(".py"))
        self.assertEqual(menu_files, sorted(core.MENU_NAMES))
        self.assertTrue(os.path.isfile(paths["installer"]))

        config = self._read_text(os.path.join(self.runtime, "config.py"))
        self.assertIn(repr(self.runtime), config)
        self.assertIn(repr(self.game), config)

        connection = self._read_json(paths["connection"])
        server = connection["mcpServers"]["sfm"]
        self.assertEqual(server["command"], sys.executable)
        self.assertEqual(server["args"][-1], os.path.join(
            self.runtime, "sfm_mcp_server.py"))

        state = self._read_json(paths["state"])
        self.assertEqual(state["kind"], "repo")
        self.assertEqual(state["source"], REPO)
        self.assertEqual(state["runtime"], self.runtime)
        self.assertTrue(state["installed"])

        bridge_config_path = os.path.join(
            self.game, "sfmmcp", "bridge_config.json")
        with open(bridge_config_path, "w", encoding="utf-8") as handle:
            json.dump({"port": 7333, "autoinit": False}, handle)
        repaired = core.repair(
            self.game, python_command=sys.executable, python_prefix=[])
        self.assertEqual(repaired["runtime"], self.runtime)
        self.assertEqual(self._read_json(bridge_config_path),
                         {"port": 7333, "autoinit": False})
        startup = self._read_text(paths["startup"])
        self.assertEqual(startup.count(core.BEGIN_MARKER), 1)

        removed = core.uninstall(self.game)
        self.assertTrue(removed["startup_removed"])
        self.assertFalse(os.path.exists(paths["marker"]))
        startup = self._read_text(paths["startup"])
        self.assertNotIn(core.BEGIN_MARKER, startup)
        self.assertTrue(os.path.isdir(paths["menu"]))
        self.assertTrue(os.path.isdir(self.runtime))
        state = self._read_json(paths["state"])
        self.assertFalse(state["installed"])

        for name, digest in self.before.items():
            self.assertEqual(self._digest(os.path.join(REPO, name)), digest,
                             "source workspace changed: " + name)

    def test_workshop_copy_uses_requested_runtime(self):
        result = core.install_workshop(
            REPO, self.game, mcp_dir=self.runtime,
            python_command=sys.executable, python_prefix=[])
        self.assertEqual(result["kind"], "workshop")
        self.assertEqual(result["runtime"], self.runtime)
        state = self._read_json(core._state_paths(self.game)["state"])
        self.assertEqual(state["kind"], "workshop")
        self.assertTrue(os.path.isfile(os.path.join(
            self.runtime, core.RUNTIME_MARKER)))

    def test_refuses_unowned_nonempty_runtime(self):
        os.makedirs(self.runtime)
        with open(os.path.join(self.runtime, "user-file.txt"), "w") as handle:
            handle.write("keep")
        with self.assertRaises(RuntimeError):
            core.install_repo(
                REPO, self.game, mcp_dir=self.runtime,
                python_command=sys.executable, python_prefix=[])
        self.assertTrue(os.path.isfile(os.path.join(
            self.runtime, "user-file.txt")))


if __name__ == "__main__":
    unittest.main()
