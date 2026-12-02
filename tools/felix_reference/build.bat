@echo off
rem Builds felixref.exe: Felix's own CmpMaker (Felix\segment.h), tag stripper and
rem Distance (common\distance.cpp) compiled unchanged into a small JSON-driven harness.
rem Usage: build.bat <felix-cat checkout>   (needs Visual Studio with the x86 C++ tools
rem and Boost: headers at %BOOST_DIR%, default C:\local\boost_1_91_0; 32-bit libraries at
rem %BOOST_LIBDIR%, default %BOOST_DIR%\lib32-msvc-14.5, because Boost.JSON auto-links Boost.Container)
setlocal
if "%~1"=="" (echo usage: build.bat ^<felix-cat checkout^> & exit /b 2)
set FELIX=%~f1
if "%BOOST_DIR%"=="" set BOOST_DIR=C:\local\boost_1_91_0
if "%BOOST_LIBDIR%"=="" set BOOST_LIBDIR=%BOOST_DIR%\lib32-msvc-14.5
if "%VSINSTALL%"=="" for /f "usebackq delims=" %%i in (`"%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe" -latest -property installationPath`) do set VSINSTALL=%%i
call "%VSINSTALL%\VC\Auxiliary\Build\vcvars32.bat" >nul || exit /b 1
set OUT=%~dp0build
if not exist "%OUT%" mkdir "%OUT%"
rem segment.h is copied rather than put on the include path: Felix\ holds a
rem process.h that would shadow the CRT's.
copy /y "%FELIX%\Felix\segment.h" "%OUT%\segment.h" >nul || exit /b 1
cd /d "%OUT%"
cl /nologo /std:c++17 /EHsc /O2 /MD /DNDEBUG /DWIN32 /D_WINDOWS /DUNICODE /D_UNICODE /DSTRICT ^
  /I"%~dp0." /I"%OUT%" /I"%FELIX%\common" /I"%BOOST_DIR%" ^
  "%~dp0harness.cpp" "%FELIX%\common\distance.cpp" /Fe:felixref.exe /link /LIBPATH:"%BOOST_LIBDIR%" || exit /b 1
