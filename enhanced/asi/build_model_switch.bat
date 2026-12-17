@echo off
setlocal
set "src=%~dp0"
for %%I in ("%src%..\..\..\staging\enhanced_asi_out") do set "out=%%~fI"
if not exist "%out%\" mkdir "%out%"
pushd "%out%" || exit /b 1
set "TMP=%out%"
set "TEMP=%out%"
set "PATH=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer;%PATH%"

set "vs64=%ProgramFiles%\Microsoft Visual Studio"
set "vs86=%ProgramFiles(x86)%\Microsoft Visual Studio"
set "vcvars="
for %%D in ("%vs86%\2022\BuildTools" "%vs64%\2022\Community" "%vs64%\2022\BuildTools" "%vs86%\18\BuildTools" "%vs64%\18\Community") do (
    if exist "%%~D\VC\Auxiliary\Build\vcvars64.bat" (
        set "vcvars=%%~D\VC\Auxiliary\Build\vcvars64.bat"
        goto build
    )
)
for %%D in ("%vs64%" "%vs86%") do (
    for /r "%%~D" %%F in (vcvars64.bat) do if exist "%%F" (
        set "vcvars=%%F"
        goto build
    )
)
echo Could not locate MSVC vcvars64.bat 1>&2
goto failed

:build
echo call "%vcvars%"
call "%vcvars%" || goto failed
set "compile=cl.exe /nologo /O2 /EHsc /std:c++17 /MT /LD "%src%enhanced_model_switch.cpp" /Fo:"%out%\enhanced_model_switch.obj" /Fe:"%out%\EnhancedModelSwitch.asi""
echo %compile%
%compile% || goto failed
if not exist EnhancedModelSwitch.ini (
    copy /y "%src%EnhancedModelSwitch.ini" . >nul || goto failed
)
echo Built "%out%\EnhancedModelSwitch.asi"
if /i "%~1"=="--inspect" (
    dumpbin.exe /exports EnhancedModelSwitch.asi || goto failed
    dumpbin.exe /imports EnhancedModelSwitch.asi || goto failed
)
popd
exit /b 0

:failed
popd
exit /b 1
