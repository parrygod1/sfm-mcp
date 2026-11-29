# SFM MCP bridge autorun (Autoinit Manager entry)
#
# Install asset: copy to
#   game\sfmmcp\scripts\sfm\autoinit\bridge_autorun.py
#
# Executed automatically at SFM startup by KiwifruitDev's Autoinit
# Manager (workshop/scripts/sfm/sfm_init_local.py), bootstrapped from
# usermod/scripts/sfm/sfm_init.py.
#
# To uninstall: delete the installed copy and remove the bootstrap block
# from usermod/scripts/sfm/sfm_init.py.

import traceback

BRIDGE = r"D:\Work\programming\sfm-mcp\sfm_bridge.py"
LOG = r"D:\Work\programming\sfm-mcp\logs\autorun.log"


def _log(msg):
    try:
        import os
        import time
        d = os.path.dirname(LOG)
        if not os.path.isdir(d):
            os.makedirs(d)
        with open(LOG, "a") as f:
            f.write("%s %s\n" %
                    (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
    except Exception:
        pass


try:
    _log("autoinit: executing bridge")
    execfile(BRIDGE)
    _log("autoinit: bridge executed")
except Exception as e:
    _log("autoinit: bridge FAILED: %s" % e)
    _log(traceback.format_exc())
    try:
        print "sfm-mcp autorun: bridge failed -"
        traceback.print_exc()
    except Exception:
        pass
