@echo off
setlocal
set "src=%~dp0..\..\scripts\physbones_asi\"
for %%I in ("%~dp0..\..\..\staging\enhanced_vtoon") do set "out=%%~fI"
if not exist "%out%\" mkdir "%out%"
pushd "%out%" || exit /b 1
mkdir "%out%\.build.lock" 2>nul || goto busy
set "build_id=%RANDOM%%RANDOM%%RANDOM%"
python -X utf8 "%~dp0..\plugin_manifest.py" begin "%out%\GTAVPhysBones.asi" --id %build_id% || goto failed
set "vswhere=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe"
if not exist "%vswhere%" goto failed
set "vcvars="
for /f "usebackq delims=" %%I in (`"%vswhere%" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do set "vcvars=%%I\VC\Auxiliary\Build\vcvars64.bat"
if not exist "%vcvars%" goto failed
call "%vcvars%" >NUL <NUL || goto failed
cl.exe /nologo /O2 /EHsc /std:c++17 /LD "%src%gtav_physbones.cpp" /Fe:"%out%\GTAVPhysBones.asi" /Fo:"%out%\\" user32.lib <NUL || goto failed
python -X utf8 "%~dp0..\plugin_manifest.py" stamp "%out%\GTAVPhysBones.asi" --id %build_id% || goto failed
del /q "%out%\gtav_physbones.obj" "%out%\GTAVPhysBones.exp" "%out%\GTAVPhysBones.lib" 2>NUL
rmdir "%out%\.build.lock" 2>nul
popd
exit /b 0
:failed
rmdir "%out%\.build.lock" 2>nul
popd
exit /b 1
:busy
echo Another build of the plugins is running in %out%. If none is, delete the folder %out%\.build.lock and run this again.
popd
exit /b 1
