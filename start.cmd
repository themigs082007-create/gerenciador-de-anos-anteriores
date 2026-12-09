@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Crie o ambiente .venv conforme o README.
  goto failed
)
if /i "%~1"=="--build" goto build
if exist "frontend\dist\index.html" goto run
:build
for /d %%N in (".tooling\node-v*") do (
  if exist "%%~fN\npm.cmd" set "PORTABLE_NODE=%%~fN"
)
if defined PORTABLE_NODE set "PATH=%PORTABLE_NODE%;%PATH%"
if not exist "frontend\node_modules" (
  call npm.cmd --prefix frontend ci
  if errorlevel 1 goto failed
)
call npm.cmd --prefix frontend run build
if errorlevel 1 goto failed
:run
echo Iniciando em http://127.0.0.1:8000 ...
".venv\Scripts\python.exe" -m backend.launcher
if errorlevel 1 goto failed
exit /b 0

:failed
echo.
echo A aplicacao nao iniciou. Veja a mensagem de erro acima.
pause
exit /b 1
