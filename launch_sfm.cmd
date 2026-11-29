@echo off
rem =====================================================================
rem  launch_sfm.cmd - launch SFM with the mtt_heavy_test session
rem  auto-loaded via the official -sfm_loadsession switch.
rem
rem  Steam must be running. Do NOT launch while another SFM instance
rem  is up (the bridge binds port 7250 once).
rem
rem  Alternative (for normal Steam launches): put this in Steam >
rem  Source Filmmaker > Properties > Set Launch Options:
rem    -sfm_loadsession "d:\work\sfm-blender\mtt_heavy_test.dmx"
rem =====================================================================

set SFM_GAME=D:\Games\Steam\steamapps\common\SourceFilmmaker\game
set SESSION=d:\work\sfm-blender\mtt_heavy_test.dmx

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
echo After it loads: Windows ^> Script Editor ^>
echo   execfile(r"D:\Work\programming\sfm-mcp\sfm_bridge.py")
