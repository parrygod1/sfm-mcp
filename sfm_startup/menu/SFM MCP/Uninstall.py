# SFM MCP - Uninstall (Workshop addon)
import os
from PySide import QtGui

_GAME = os.getcwd()


def _addon():
    home = os.environ.get("SFM_MCP_HOME", "")
    if home and os.path.isfile(os.path.join(home, "sfm_bridge.py")):
        return home
    return os.path.join(_GAME, "workshop", "sfm_mcp")


_core_path = os.path.join(_addon(), "sfm_startup", "installer_core.py")
if not os.path.isfile(_core_path):
    QtGui.QMessageBox.critical(
        None, "SFM MCP",
        "The SFM MCP addon is incomplete. Resubscribe in Steam, restart "
        "SFM, and try again.")
else:
    _ns = {"__name__": "sfm_mcp_installer", "__file__": _core_path}
    execfile(_core_path, _ns)
    _ns["run"]("uninstall", None, _GAME)
