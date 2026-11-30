# SFM MCP - Uninstall
import os
from PySide import QtGui

_MENU_FILE = __file__
_GAME = os.getcwd()


def _core():
    candidates = [os.path.join(_GAME, "sfmmcp", "installer.py")]
    home = os.environ.get("SFM_MCP_HOME", "")
    if home:
        candidates.append(os.path.join(home, "sfm_startup",
                                       "installer_core.py"))
    marker = os.path.join(_GAME, "sfmmcp", "sfm_mcp_home.txt")
    if os.path.isfile(marker):
        try:
            runtime = open(marker).read().strip()
            candidates.append(os.path.join(runtime, "sfm_startup",
                                           "installer_core.py"))
        except Exception:
            pass
    addon = os.path.abspath(os.path.join(
        os.path.dirname(_MENU_FILE), "..", "..", ".."))
    candidates.append(os.path.join(addon, "sfm_mcp", "sfm_startup",
                                   "installer_core.py"))
    for path in candidates:
        if os.path.isfile(path):
            return path
    selected = QtGui.QFileDialog.getExistingDirectory(
        None, "Select the sfm-mcp repo or Workshop sfm_mcp folder", _GAME)
    if selected:
        for path in (
                os.path.join(selected, "sfm_startup", "installer_core.py"),
                os.path.join(selected, "sfm_mcp", "sfm_startup",
                             "installer_core.py")):
            if os.path.isfile(path):
                return path
    return None


_core_path = _core()
if _core_path is None:
    QtGui.QMessageBox.critical(
        None, "SFM MCP", "Could not locate installer_core.py")
else:
    _ns = {"__name__": "sfm_mcp_installer", "__file__": _core_path}
    execfile(_core_path, _ns)
    _ns["run"]("uninstall", _MENU_FILE, _GAME)
