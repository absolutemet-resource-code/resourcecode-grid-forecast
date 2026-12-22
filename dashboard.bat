@echo off
rem Odisha Grid Forecasting System: run on this PC at http://localhost:8000
rem First time:  dashboard.bat setup     (builds the web page, prepares data, trains models, asks for an admin account)
rem Afterwards:  dashboard.bat
setlocal
set ROOT=%~dp0
set PY=%ROOT%.venv\Scripts\python.exe
rem plain HTTP is only acceptable on this PC (localhost); use HTTPS and OGFS_COOKIE_SECURE=true for others
set OGFS_COOKIE_SECURE=false
set OGFS_PUBLIC_URL=http://localhost:8000
set OGFS_ALLOWED_ORIGINS=http://localhost:8000
cd /d "%ROOT%dashboard\backend"

if /i "%1"=="setup" (
  "%PY%" -m pip install -q -r requirements.txt
  pushd "%ROOT%dashboard\frontend" && call npm ci && call npm run build && popd
  "%PY%" -m app.cli all || goto :err
  "%PY%" -m app.cli create-admin || goto :err
  goto :run
)
if /i "%1"=="refresh" (
  "%PY%" -m app.cli all || goto :err
  goto :eof
)
if /i "%1"=="test" (
  set PYTEST_DISABLE_PLUGIN_AUTOLOAD=1
  "%PY%" -m pytest -q -p no:cacheprovider tests
  goto :eof
)

:run
if not exist "%ROOT%dashboard\frontend\dist\index.html" (
  echo Web page not built yet. Run: dashboard.bat setup
  goto :eof
)
echo Open http://localhost:8000
"%PY%" -m uvicorn app.main:app --host 127.0.0.1 --port 8000
goto :eof

:err
echo A step failed; see the messages above.
exit /b 1
