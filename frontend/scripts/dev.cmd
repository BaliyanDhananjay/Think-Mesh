@echo off
setlocal
cd /d "%~dp0.."
if exist ".tools" (
    for /d %%D in (".tools\node-v24*-win-x64") do set "PATH=%%~fD;%PATH%"
)
where npm.cmd >nul 2>nul
if errorlevel 1 (
    echo Node.js 24 LTS is required. See README.md.
    exit /b 1
)
call npm.cmd run dev -- %*
exit /b %errorlevel%