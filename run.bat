@echo off
REM ======================================================================
REM  Odisha weather forecast project - run any step from cmd.
REM
REM  run.bat                 show the menu
REM  run.bat setup           create .venv and install packages
REM  run.bat key             type your Open-Meteo key for THIS window only (hidden)
REM  run.bat inventory       M1: check model start dates + station list
REM  run.bat static          M1: elevation, land/sea, distance to coast
REM  run.bat month 2025-07   M1: download + build + check one month
REM  run.bat full 2024-02 2026-11   M2: download + build the whole period
REM  run.bat cost 2024-02 2026-11   show the API cost of a download, download nothing
REM
REM  run.bat collect         collect new IMD / SLDC / cyclone files now (only what is due)
REM  run.bat digest          write this week's Odisha digest (reports\weekly\)
REM  run.bat backfill        download the whole SLDC archive since 2018 (slow, ~2-3 h)
REM  run.bat schedule        let Windows run "collect" every 6 h and "digest" every Thursday 21:00
REM  run.bat unschedule      remove those two Windows tasks
REM  run.bat load-p0         load forecast P0: build daily table, baselines + LightGBM, validation report
REM ======================================================================
REM No "setlocal": then "run.bat key" can keep the key in this cmd window.
cd /d "%~dp0"
set "PY=%~dp0.venv\Scripts\python.exe"

if /i "%~1"=="setup" goto setup
if not exist "%PY%" (
    echo The Python environment is missing. Running setup first...
    call :setup || exit /b 1
)
if /i "%~1"=="key" goto key
if /i "%~1"=="inventory" goto inventory
if /i "%~1"=="static" goto static
if /i "%~1"=="month" goto month
if /i "%~1"=="full" goto full
if /i "%~1"=="cost" goto cost
if /i "%~1"=="collect" goto collect
if /i "%~1"=="collect-log" goto collect_log
if /i "%~1"=="digest" goto digest
if /i "%~1"=="backfill" goto backfill
if /i "%~1"=="schedule" goto schedule
if /i "%~1"=="unschedule" goto unschedule
if /i "%~1"=="load-p0" goto load_p0
if /i "%~1"=="live" goto live
if /i "%~1"=="free-daily" goto free_daily
if not "%~1"=="" (
    echo Unknown step "%~1". Run run.bat with no arguments to see the menu.
    exit /b 1
)

:menu
echo.
echo  Odisha forecast project
echo  -----------------------
echo   1. Setup (create .venv, install packages)
echo   2. Enter Open-Meteo API key for this window (hidden)
echo   3. M1 inventory (model start dates, stations)
echo   4. M1 static fields
echo   5. M1 one month (download, build, check)
echo   6. M2 full period (download, build)
echo   7. Show API cost of a download (downloads nothing)
echo   8. M3-M7 train / evaluate / predict  (added at later milestones)
echo   ---- IMD / SLDC data collection ----
echo   c. Collect new files now
echo   d. Write this week's digest
echo   b. Back-fill SLDC archive since 2018 (slow)
echo   s. Schedule automatic collection (Windows Task Scheduler)
echo   u. Remove the schedule
echo   ---- Load forecast ----
echo   l. Load P0: daily peak table, baselines, LightGBM (after the SLDC back-fill)
echo   0. Exit
set /p "CHOICE=Choose: "
if "%CHOICE%"=="1" call :setup & goto menu
if "%CHOICE%"=="2" call :key & goto menu
if "%CHOICE%"=="3" call :inventory & goto menu
if "%CHOICE%"=="4" call :static & goto menu
if "%CHOICE%"=="5" (
    set /p "M=Month (YYYY-MM): "
    call :month_run %%M%%
    goto menu
)
if "%CHOICE%"=="6" (
    set /p "S=First month (YYYY-MM): "
    set /p "E=Last month (YYYY-MM): "
    call :full_run %%S%% %%E%%
    goto menu
)
if "%CHOICE%"=="7" (
    set /p "S=First month (YYYY-MM): "
    set /p "E=Last month (YYYY-MM): "
    call :cost_run %%S%% %%E%%
    goto menu
)
if "%CHOICE%"=="8" echo Not built yet. These steps are added at milestones M3 to M7. & goto menu
if /i "%CHOICE%"=="c" call :collect & goto menu
if /i "%CHOICE%"=="d" call :digest & goto menu
if /i "%CHOICE%"=="b" call :backfill & goto menu
if /i "%CHOICE%"=="s" call :schedule & goto menu
if /i "%CHOICE%"=="u" call :unschedule & goto menu
if /i "%CHOICE%"=="l" call :load_p0 & goto menu
if "%CHOICE%"=="0" exit /b 0
goto menu

:setup
if not exist "%PY%" (
    python -m venv .venv || (echo Could not create .venv. Is Python 3.11+ installed and on PATH? & exit /b 1)
)
"%PY%" -m pip install --upgrade pip
"%PY%" -m pip install -r requirements.txt
exit /b %errorlevel%

:key
REM Reads the key without showing it, and keeps it only in this cmd window (nothing is saved).
for /f "usebackq delims=" %%k in (`powershell -NoProfile -Command "$s = Read-Host 'Open-Meteo API key (hidden)' -AsSecureString; [Runtime.InteropServices.Marshal]::PtrToStringBSTR([Runtime.InteropServices.Marshal]::SecureStringToBSTR($s))"`) do set "OPENMETEO_API_KEY=%%k"
echo Key set for this window only.
exit /b 0

:inventory
"%PY%" -m data.inventory
exit /b %errorlevel%

:static
"%PY%" -m data.static_fields
exit /b %errorlevel%

:month
call :month_run %2
exit /b %errorlevel%

:month_run
if "%~1"=="" (echo Give a month, e.g. run.bat month 2025-07 & exit /b 1)
call :need_key || exit /b 1
"%PY%" -m data.download_forecasts --start %1 --end %1 || exit /b 1
"%PY%" -m data.download_imd --start %1 --end %1 || exit /b 1
for /f "tokens=1 delims=-" %%y in ("%1") do "%PY%" -m data.download_stations --years %%y || exit /b 1
if not exist data\store\static_0p1.nc ("%PY%" -m data.static_fields || exit /b 1)
"%PY%" -m data.build_forecasts --start %1 --end %1 || exit /b 1
"%PY%" -m data.check_month --month %1
exit /b %errorlevel%

:full
call :full_run %2 %3
exit /b %errorlevel%

:full_run
if "%~2"=="" (echo Give two months, e.g. run.bat full 2024-02 2026-11 & exit /b 1)
call :need_key || exit /b 1
"%PY%" -m data.download_forecasts --start %1 --end %2 || exit /b 1
"%PY%" -m data.download_imd --start %1 --end %2 || exit /b 1
"%PY%" -m data.build_forecasts --start %1 --end %2
exit /b %errorlevel%

:cost
call :cost_run %2 %3
exit /b %errorlevel%

:cost_run
"%PY%" -m data.download_forecasts --start %1 --end %2 --dry-run
exit /b %errorlevel%

:collect
"%PY%" -m collect.fetch
exit /b %errorlevel%

:collect_log
REM Used by the scheduled task: same as "collect", but output goes to a log file.
if not exist data\collected mkdir data\collected
"%PY%" -m collect.fetch >> data\collected\collect.log 2>&1
exit /b %errorlevel%

:digest
"%PY%" -m collect.digest
exit /b %errorlevel%

:backfill
"%PY%" -m collect.fetch --only sldc_grid_status sldc_power_status --force --backfill
exit /b %errorlevel%

:schedule
REM Runs only while you are logged in (no password needed). Remove with "run.bat unschedule".
schtasks /Create /F /TN "OdishaWeather\Collect" /SC HOURLY /MO 6 /ST 06:00 /TR "\"%~dp0run.bat\" collect-log" || exit /b 1
schtasks /Create /F /TN "OdishaWeather\WeeklyDigest" /SC WEEKLY /D THU /ST 21:00 /TR "\"%~dp0run.bat\" digest" || exit /b 1
schtasks /Create /F /TN "OdishaWeather\FreeDaily" /SC DAILY /ST 06:30 /TR "\"%~dp0run.bat\" free-daily" || exit /b 1
echo Scheduled: collection every 6 hours from 06:00, digest every Thursday 21:00,
echo            free Open-Meteo download every day 06:30 (log: data\store\free_daily.log).
echo Log: data\collected\collect.log   Digests: reports\weekly\
exit /b 0

:load_p0
"%PY%" -m data.download_stations --years 2018 2019 2020 2021 2022 2023 2024 2025 2026 || exit /b 1
"%PY%" -m load.build_daily || exit /b 1
"%PY%" -m load.train_p0
exit /b %errorlevel%

:unschedule
schtasks /Delete /F /TN "OdishaWeather\Collect"
schtasks /Delete /F /TN "OdishaWeather\WeeklyDigest"
schtasks /Delete /F /TN "OdishaWeather\FreeDaily"
exit /b 0

:need_key
REM A key is optional. Without one the free Open-Meteo service is used (free mode, see config.yaml).
if defined OPENMETEO_API_KEY exit /b 0
echo No OPENMETEO_API_KEY: using the FREE Open-Meteo service (non-commercial, ~10,000 calls a day).
exit /b 0

:live
"%PY%" -m data.live_forecast
exit /b %errorlevel%

:free_daily
REM Used by the daily scheduled task: today's forecast, then the next chunk of history, then build
REM every month that is complete. Output goes to data\store\free_daily.log
if not exist data\store mkdir data\store
echo ===== %date% %time% >> data\store\free_daily.log
"%PY%" main.py daily >> data\store\free_daily.log 2>&1
exit /b 0
