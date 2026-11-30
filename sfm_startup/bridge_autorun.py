# SFM MCP bridge autorun (Autoinit Manager entry)
#
# Install asset: copy to
#   game\sfmmcp\scripts\sfm\autoinit\bridge_autorun.py
#
# Machine-agnostic: the repo home is resolved in this order -
#   1. SFM_MCP_HOME environment variable (set once per machine)
#   2. the MCP_HOME_FALLBACK value below (edit for your machine)
# It then writes the marker file game/sfmmcp/sfm_mcp_home.txt so the
# bridge's own bootstrap can find the repo even without the env var.
#
# Executed automatically at SFM startup by KiwifruitDev's Autoinit
# Manager (workshop/scripts/sfm/sfm_init_local.py), bootstrapped from
# usermod/scripts/sfm/sfm_init.py.
#
# To uninstall: delete the installed copy and remove the bootstrap block
# from usermod/scripts/sfm/sfm_init.py.

import os
import traceback

MCP_HOME_FALLBACK = r"<MCP_HOME>"  # edit for your machine if no env var

BRIDGE = "sfm_bridge.py"


def _home():
    h = os.environ.get("SFM_MCP_HOME", "")
    if h and os.path.isdir(h):
        return h
    if (MCP_HOME_FALLBACK != r"<MCP_HOME>"
            and os.path.isdir(MCP_HOME_FALLBACK)):
        return MCP_HOME_FALLBACK
    return None


def _log(msg):
    try:
        import time
        home = _home()
        if home is None:
            return
        path = os.path.join(home, "logs", "autorun.log")
        d = os.path.dirname(path)
        if not os.path.isdir(d):
            os.makedirs(d)
        with open(path, "a") as f:
            f.write("%s %s\n" %
                    (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
    except Exception:
        pass


try:
    home = _home()
    if home is None:
        print ("sfm-mcp autorun: SFM_MCP_HOME not set and "
               "MCP_HOME_FALLBACK not configured")
    else:
        # marker file: lets the bridge find the repo without the env var
        try:
            marker_dir = os.path.join(os.getcwd(), "sfmmcp")
            if not os.path.isdir(marker_dir):
                os.makedirs(marker_dir)
            with open(os.path.join(marker_dir, "sfm_mcp_home.txt"), "w") as f:
                f.write(home)
        except Exception:
            pass
        try:
            import json
            config_path = os.path.join(marker_dir, "bridge_config.json")
            autoinit = bool(json.load(open(config_path)).get("autoinit", True))
        except Exception:
            autoinit = True
        if not autoinit:
            _log("autoinit: disabled by bridge_config.json")
        else:
            _log("autoinit: executing bridge")
            execfile(os.path.join(home, BRIDGE))
            _log("autoinit: bridge executed")
except Exception as e:
    _log("autoinit: bridge FAILED: %s" % e)
    _log(traceback.format_exc())
    try:
        print "sfm-mcp autorun: bridge failed -"
        traceback.print_exc()
    except Exception:
        pass
