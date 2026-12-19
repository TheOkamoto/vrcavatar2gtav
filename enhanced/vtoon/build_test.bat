@echo off
setlocal
set "src=%~dp0"
for %%I in ("%src%..\..\..\staging\enhanced_vtoon") do set "out=%%~fI"
if not exist "%out%\" mkdir "%out%"
pushd "%out%" || exit /b 1
set "TMP=%out%"
set "TEMP=%out%"
set "vswhere=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe"
if not exist "%vswhere%" goto failed
set "vcvars="
for /f "usebackq delims=" %%I in (`"%vswhere%" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do set "vcvars=%%I\VC\Auxiliary\Build\vcvars64.bat"
if not exist "%vcvars%" goto failed
call "%vcvars%" || goto failed

set "PATH=%WindowsSdkDir%bin\%WindowsSDKVersion%x64;%PATH%"
set "flags=/nologo /O2 /EHsc /std:c++17 /MT /W4 /utf-8"
cl.exe %flags% /I"%src%..\..\scripts\vtoon_asi" "%src%vtoon_compile.cpp" dxcompiler.lib || goto failed
vtoon_compile.exe || goto failed
dxc.exe -T ps_6_0 -E MainProbe -WX "%src%vtoon_probe.hlsl" -Fo vtoon_probe.cso || goto failed
if /i "%~1"=="--compile-only" goto success
set "vertex=dxc.exe -T vs_6_0 -E MainTriangle -WX "%src%vtoon_triangle.hlsl""
%vertex% -Fo test_cutout.cso || goto failed
%vertex% -D TEST_STANDARD -Fo test_standard.cso || goto failed
%vertex% -D TEST_OVERLAY -Fo test_overlay.cso || goto failed
%vertex% -D TEST_ALPHA -Fo test_alpha.cso || goto failed
cl.exe %flags% "%src%vtoon_smoke.cpp" d3d12.lib dxgi.lib d3dcompiler.lib || goto failed
vtoon_smoke.exe %* || goto failed

:success
popd
exit /b 0

:failed
echo VToon DX12 build or test failed. Check MSVC x64 and the Windows SDK.
popd
exit /b 1
