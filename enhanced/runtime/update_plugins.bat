@echo off
rem Copies the plugins compiled by vtoon\build_trace.bat and asi\build_physbones.bat (staging\enhanced_vtoon) into this folder,
rem which is where the builder takes them from, and writes plugins.json (their hashes and the data format they read).
rem Commit the plugin sources FIRST: the plugins must come from a commit (a build made from uncommitted changes, such as a diagnostic probe,
rem would be committed as if it were the release) and this script refuses a tree that is not clean.
setlocal
set "from=%~dp0..\..\..\staging\enhanced_vtoon"
for %%F in (VToonTrace.asi GTAVPhysBones.asi) do (
  if not exist "%from%\%%F" (
    echo %%F not found in %from%: build it first
    exit /b 1
  )
)
python -X utf8 -c "import sys; sys.path.insert(0, r'%~dp0..'); import plugin_manifest as m; d = m.dirty_sources(); print('\n'.join(d)); sys.exit(1 if d else 0)"
if errorlevel 1 (
  echo The plugin sources have changes that are not committed: commit or stash them, build the plugins again and run this again.
  exit /b 1
)
for %%F in (VToonTrace.asi GTAVPhysBones.asi) do (
  copy /y "%from%\%%F" "%~dp0" >nul || exit /b 1
  echo %%F copied
)
python -X utf8 "%~dp0..\plugin_manifest.py" write "%~dp0." || exit /b 1
