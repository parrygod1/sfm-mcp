# SFM MCP - Config (Workshop addon)
import os

from PySide import QtCore, QtGui

_GAME = os.getcwd()


def _addon():
    home = os.environ.get("SFM_MCP_HOME", "")
    if home and os.path.isfile(os.path.join(home, "sfm_bridge.py")):
        return home
    return os.path.join(_GAME, "workshop", "sfm_mcp")


def _core(bundle):
    return os.path.join(bundle, "sfm_startup", "installer_core.py")


def _load_control(bundle, state, game):
    bridge = os.path.join(bundle, "sfm_bridge.py")
    if not os.path.isfile(bridge):
        return None, "Bridge file not found:\n" + bridge
    os.environ["SFM_MCP_STATE_DIR"] = state
    os.environ["SFM_MCP_GAME_DIR"] = game
    # Reuse the live control when the bridge is already loaded. Re-execing
    # the bridge here used to replace its globals under a running server and
    # left the MCP client holding a stale socket.
    import __builtin__
    control = getattr(__builtin__, "_SFM_MCP_CONTROL", None)
    if control is not None:
        return control, ""
    old = os.environ.get("SFM_MCP_NO_AUTOSTART", "")
    os.environ["SFM_MCP_NO_AUTOSTART"] = "1"
    try:
        namespace = {"__name__": "sfm_mcp_bridge", "__file__": bridge}
        execfile(bridge, namespace)
    finally:
        if old:
            os.environ["SFM_MCP_NO_AUTOSTART"] = old
        else:
            try:
                del os.environ["SFM_MCP_NO_AUTOSTART"]
            except Exception:
                pass
    control = getattr(__builtin__, "_SFM_MCP_CONTROL", None)
    if control is None:
        return None, "Bridge did not register its control interface."
    return control, ""


class ConfigDialog(QtGui.QDialog):
    def __init__(self, control, core, state, game, parent=None):
        QtGui.QDialog.__init__(self, parent)
        self.control = control
        self.core = core
        self.state = state
        self.game = game
        self.setWindowTitle("SFM MCP Config")
        self.resize(460, 300)

        layout = QtGui.QVBoxLayout(self)
        self.status_label = QtGui.QLabel(self)
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)

        self.autostart_label = QtGui.QLabel(self)
        self.autostart_label.setWordWrap(True)
        layout.addWidget(self.autostart_label)

        form = QtGui.QFormLayout()
        self.port = QtGui.QSpinBox(self)
        self.port.setRange(1, 65535)
        form.addRow("Bridge port", self.port)
        self.autoinit = QtGui.QCheckBox(self)
        self.autoinit.setText("Start bridge automatically when SFM launches")
        form.addRow("Autoinit", self.autoinit)
        layout.addLayout(form)

        buttons = QtGui.QHBoxLayout()
        self.run_button = QtGui.QPushButton("Run", self)
        self.restart_button = QtGui.QPushButton("Restart", self)
        self.stop_button = QtGui.QPushButton("Stop", self)
        buttons.addWidget(self.run_button)
        buttons.addWidget(self.restart_button)
        buttons.addWidget(self.stop_button)
        layout.addLayout(buttons)

        tools_row = QtGui.QHBoxLayout()
        self.copy_button = QtGui.QPushButton("Copy connection", self)
        self.folder_button = QtGui.QPushButton("Open settings folder", self)
        tools_row.addWidget(self.copy_button)
        tools_row.addWidget(self.folder_button)
        layout.addLayout(tools_row)

        apply_row = QtGui.QHBoxLayout()
        self.apply_button = QtGui.QPushButton("Apply", self)
        self.close_button = QtGui.QPushButton("Close", self)
        apply_row.addStretch(1)
        apply_row.addWidget(self.apply_button)
        apply_row.addWidget(self.close_button)
        layout.addLayout(apply_row)

        self.run_button.clicked.connect(self._run)
        self.restart_button.clicked.connect(self._restart)
        self.stop_button.clicked.connect(self._stop)
        self.apply_button.clicked.connect(self._apply)
        self.copy_button.clicked.connect(self._copy_connection)
        self.folder_button.clicked.connect(self._open_folder)
        self.close_button.clicked.connect(self.close)

        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self.refresh_status)
        self.timer.start(500)
        self.refresh_status()

    def _autoinit_text(self):
        try:
            status = self.core.detect_autoinit(self.game)
        except Exception:
            return "Autostart: unknown"
        if status.get("installed"):
            return ("Autostart: Autoinit Manager detected. "
                    "Uncheck Autoinit above to disable.")
        return ("Autostart: Autoinit Manager not found. Add it on the Steam "
                "Workshop, then restart SFM.")

    def refresh_status(self):
        try:
            status = self.control["status"]()
        except Exception as exc:
            self.status_label.setText("Status error: %s" % exc)
            return
        state = "Running" if status.get("active") else "Stopped"
        self.status_label.setText(
            "%s on %s:%d\nSettings: %s" %
            (state, status.get("host", "127.0.0.1"),
             int(status.get("port", 7250)), self.state))
        self.autostart_label.setText(self._autoinit_text())
        if not self.port.hasFocus():
            self.port.setValue(int(status.get("port", 7250)))
        if not self.autoinit.hasFocus():
            self.autoinit.setChecked(bool(status.get("autoinit", True)))

    def _run(self):
        try:
            if not self.control["status"]().get("active"):
                self.control["run"]()
            self.refresh_status()
        except Exception as exc:
            QtGui.QMessageBox.critical(self, "SFM MCP", str(exc))

    def _restart(self):
        try:
            self.control["restart"]()
            self.refresh_status()
        except Exception as exc:
            QtGui.QMessageBox.critical(self, "SFM MCP", str(exc))

    def _stop(self):
        try:
            self.control["stop"]()
            self.refresh_status()
        except Exception as exc:
            QtGui.QMessageBox.critical(self, "SFM MCP", str(exc))

    def _apply(self):
        try:
            before = self.control["status"]()
            new_port = int(self.port.value())
            port_changed = new_port != int(before.get("port", 7250))
            self.control["set_port"](new_port)
            self.control["set_autoinit"](self.autoinit.isChecked())
            if before.get("active") and port_changed:
                self.control["restart"]()
            self.refresh_status()
            QtGui.QMessageBox.information(
                self, "SFM MCP", "Settings saved.")
        except Exception as exc:
            QtGui.QMessageBox.critical(self, "SFM MCP", str(exc))

    def _copy_connection(self):
        path = os.path.join(self.state, "mcp-connection.json")
        try:
            text = open(path).read()
        except Exception:
            text = ""
        if not text:
            QtGui.QMessageBox.warning(
                self, "SFM MCP",
                "No connection file yet. Run Scripts > SFM MCP > Install.")
            return
        QtGui.QApplication.clipboard().setText(text)
        QtGui.QMessageBox.information(
            self, "SFM MCP",
            "Connection snippet copied to the clipboard.")

    def _open_folder(self):
        QtGui.QDesktopServices.openUrl(
            QtCore.QUrl.fromLocalFile(self.state))


_addon = _addon()
_core_path = _core(_addon)
if not os.path.isfile(_core_path):
    QtGui.QMessageBox.critical(
        None, "SFM MCP",
        "The SFM MCP addon is incomplete. Resubscribe in Steam, restart "
        "SFM, and try again.")
else:
    _ns = {"__name__": "sfm_mcp_installer", "__file__": _core_path}
    execfile(_core_path, _ns)
    _state = _ns["default_state_dir"]()
    _control, _error = _load_control(_addon, _state, _GAME)
    if _control is None:
        QtGui.QMessageBox.critical(None, "SFM MCP Config", _error)
    else:
        _dialog = ConfigDialog(_control, _ns, _state, _GAME)
        _dialog.exec_()
