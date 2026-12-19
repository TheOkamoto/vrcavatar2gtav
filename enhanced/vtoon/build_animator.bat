@echo off
setlocal
set "src=%~dp0"
for %%I in ("%src%..\..\..\staging\enhanced_vtoon") do set "out=%%~fI"
if not exist "%out%\" mkdir "%out%"
pushd "%out%" || exit /b 1
set "vswhere=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe"
set "vcvars="
for /f "usebackq delims=" %%I in (`"%vswhere%" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do set "vcvars=%%I\VC\Auxiliary\Build\vcvars64.bat"
if not defined vcvars exit /b 1
call "%vcvars%" || exit /b 1
cl.exe /nologo /O2 /EHsc /std:c++17 /MT /utf-8 "%src%vtoon_animator.cpp" /Fe:vtoon_animator.exe
set "rc=%errorlevel%"
popd
exit /b %rc%
