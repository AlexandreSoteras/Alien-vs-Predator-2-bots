@echo off
rem Rebuilds object.lto from scratch: Win32 Release, Visual Studio 2022.
rem   build.bat            wipe build\, configure, build, copy to out\
rem   build.bat fast       incremental build (keeps build\)
rem   build.bat ph [fast]  Primal Hunt (game_ph\): build_ph\ and out_ph\
rem Output: out\object.lto (+ object.pdb, object.map)
setlocal
set "ROOT=%~dp0"
set "VSWHERE=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe"
if not exist "%VSWHERE%" (echo vswhere.exe not found - is Visual Studio 2022 installed? & exit /b 1)
set "VSPATH="
rem run vswhere from its own directory: its path contains "(x86)", which breaks for /f
pushd "%ProgramFiles(x86)%\Microsoft Visual Studio\Installer"
for /f "usebackq delims=" %%i in (`.\vswhere.exe -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do set "VSPATH=%%i"
popd
if not defined VSPATH (echo Visual Studio with the C++ tools was not found. & exit /b 1)
set "CMAKE=%VSPATH%\Common7\IDE\CommonExtensions\Microsoft\CMake\CMake\bin\cmake.exe"
if not exist "%CMAKE%" (echo CMake not found at "%CMAKE%" & exit /b 1)
set VSLANG=1033

set "B=build" & set "O=out" & set "PH=OFF"
if /i "%~1"=="ph" (set "B=build_ph" & set "O=out_ph" & set "PH=ON" & shift)

if /i not "%~1"=="fast" if exist "%ROOT%%B%" rmdir /s /q "%ROOT%%B%"

"%CMAKE%" -S "%ROOT%." -B "%ROOT%%B%" -G "Visual Studio 17 2022" -A Win32 -DPRIMAL_HUNT=%PH% || exit /b 1
"%CMAKE%" --build "%ROOT%%B%" --config Release --target object -- -v:m -nologo || exit /b 1

if not exist "%ROOT%%O%" mkdir "%ROOT%%O%"
copy /y "%ROOT%%B%\Release\object.lto" "%ROOT%%O%\" >nul || exit /b 1
copy /y "%ROOT%%B%\Release\object.pdb" "%ROOT%%O%\" >nul
copy /y "%ROOT%%B%\Release\object.map" "%ROOT%%O%\" >nul
echo.
echo Built "%ROOT%%O%\object.lto"
for %%f in ("%ROOT%%O%\object.lto") do echo   %%~zf bytes
endlocal
