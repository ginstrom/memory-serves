@echo off
rem Make the v2-pickle fixtures inside the FelixTest VM (step 06). Run from an elevated
rem Command Prompt (the Python 2.7 MSI installs for all users):
rem     \\VBOXSVR\share\ms06\make_v2_pickles.cmd
rem Needs in this folder: python-2.7.18.amd64.msi, make_v2_pickles.py and MemoryServes\*.py
rem (the top-level .py files of the repository's legacy\MemoryServes). Writes the fixtures and
rem the console output to \\VBOXSVR\results\ms06-out.
setlocal
set SRC=%~dp0
set WORK=C:\ms06
set PY=C:\Python27\python.exe

if not exist %PY% (
    msiexec /i "%SRC%python-2.7.18.amd64.msi" /qn /norestart ALLUSERS=1 TARGETDIR=C:\Python27 /l*v C:\ms06-python27-install.log
    if errorlevel 1 (echo Python 2.7 install failed; see C:\ms06-python27-install.log & exit /b 1)
)
%PY% --version

if exist %WORK% rmdir /s /q %WORK%
mkdir %WORK%\MemoryServes
copy /y "%SRC%MemoryServes\*.py" %WORK%\MemoryServes\ >nul || exit /b 1
copy /y "%SRC%make_v2_pickles.py" %WORK%\ >nul || exit /b 1

%PY% %WORK%\make_v2_pickles.py %WORK%\MemoryServes %WORK%\out > %WORK%\make_v2_pickles.out.txt 2>&1
set RESULT=%ERRORLEVEL%
type %WORK%\make_v2_pickles.out.txt
echo exit code %RESULT%

if not exist \\VBOXSVR\results\ms06-out mkdir \\VBOXSVR\results\ms06-out
xcopy /e /i /y %WORK%\out \\VBOXSVR\results\ms06-out >nul
copy /y %WORK%\make_v2_pickles.out.txt \\VBOXSVR\results\ms06-out\ >nul
exit /b %RESULT%
