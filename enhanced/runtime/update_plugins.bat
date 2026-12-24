@echo off
rem Copies the plugins compiled by vtoon\build_trace.bat and asi\build_physbones.bat (staging\enhanced_vtoon) into this folder,
rem which is where the builder takes them from: commit them together with the code that reads their data files.
setlocal
set "from=%~dp0..\..\..\staging\enhanced_vtoon"
for %%F in (VToonTrace.asi GTAVPhysBones.asi) do (
  if not exist "%from%\%%F" (
    echo %%F not found in %from%: build it first
    exit /b 1
  )
  copy /y "%from%\%%F" "%~dp0" >nul || exit /b 1
  echo %%F copied
)
