@echo off
rem =====================================================================
rem  launch_sfm.cmd - launch SFM with a session auto-loaded via the
rem  official -sfm_loadsession switch.
rem
rem  Machine-agnostic: reads SFM_GAME_DIR / SFM_SESSION from the
rem  environment (set once per machine, see dev\config.example.py). If those
rem  are not set, edit the fallback lines below.
rem
rem  Do NOT launch while another SFM instance is up (the bridge binds
rem  port 7250 once).
rem =====================================================================

if not defined SFM_GAME_DIR set SFM_GAME_DIR=D:\Games\Steam\steamapps\common\SourceFilmmaker\game
if not defined SFM_SESSION set SFM_SESSION=d:\work\sfm-blender\mtt_heavy_test.dmx

set SFM_GAME=%SFM_GAME_DIR%
set SESSION=%SFM_SESSION%

tasklist /FI "IMAGENAME eq sfm.exe" 2>nul | find /I "sfm.exe" >nul
if %ERRORLEVEL%==0 (
    echo SFM is already running - close it first.
    exit /b 1
)

start "" /D "%SFM_GAME%" "%SFM_GAME%\sfm.exe" ^
    -useqtport -tools -dev -sw ^
    +mat_hdr_level 3 +mat_queue_mode 0 -insecure ^
    -sfm_loadsession "%SESSION%"

echo SFM launching with session: %SESSION%
echo The bridge starts automatically when the SFM MCP Workshop addon and
echo Autoinit Manager are installed; otherwise use the Script Editor:
echo   execfile(r"^<SFM_MCP_HOME^>\sfm_bridge.py")
