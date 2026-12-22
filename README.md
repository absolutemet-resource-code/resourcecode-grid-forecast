# Odisha gridded weather forecast

This project corrects and blends five global weather models (ECMWF IFS HRES 9 km, ECMWF IFS 0.25°,
DWD ICON, NCEP GFS, UK Met Office 10 km) into a better 1–7 day forecast for Odisha
(17.5–23°N, 81–87.5°E). The truth comes from IMD gridded rain and temperature and IMD station data.

**Status: milestone M1 (data inventory and download of one month).** The training, evaluation and
`predict.py` steps are added at milestones M3 to M7.

## 0. Run everything from one place: `main.py`

Open cmd in this folder and run:

```
.venv\Scripts\python.exe main.py            menu
.venv\Scripts\python.exe main.py status     what is downloaded and built so far
.venv\Scripts\python.exe main.py daily      the full daily run
```

The daily run does these steps in order: collect IMD/SLDC files → today's forecast → next chunk of
past forecasts → IMD truth → build daily fields → load forecast → status. It also writes the weekly
digest on Thursdays. Any step can also run on its own: `main.py collect`, `live`, `history`, `imd`,
`stations`, `static`, `build`, `check 2025-07`, `inventory`, `backfill`, `load`, `digest`.
`main.py help` lists them.

Every step is safe to repeat: finished work is skipped. If one step fails, the daily run reports it
and carries on with the others. The daily scheduled task (06:30) runs `main.py daily` too.

## 1. Free mode (no key, no plan)

You do **not** need to buy anything. With no `OPENMETEO_API_KEY` set, every script uses the free
Open-Meteo service. Its rules: non-commercial use only, and about 10,000 calls a day. Open-Meteo
counts every grid point as a call.

To fit inside those limits, free mode works like this:

- It uses a 0.5° input grid (168 points, the same grid as IMD temperature) and 7 core variables:
  temperature, rain, wind speed and direction, humidity, pressure and cloud. Dew point is computed.
- The past-forecast download stops by itself at about 8,500 calls a day and continues the next day.
  The whole history (Feb 2024 – Nov 2026, 6 models) takes about **33 days**. One month takes about
  one day.
- `run.bat live` downloads today's 7-day forecast for the same points in 15-minute steps (96 a day; `--step 1h` for hourly): about 1,000 calls.
- `run.bat free-daily` does all of this in one go: today's forecast, the next chunk of history,
  IMD truth, and building every month that is complete. Run it once a day, or let the daily task
  "OdishaWeather\FreeDaily" run it.

If you ever buy a key, the scripts switch to the full 0.25° grid by themselves.

## 1b. (Optional) Paid Open-Meteo API key

The scripts read the key **only** from the environment variable `OPENMETEO_API_KEY`. The key is never
printed, logged or saved by the code.

You can set it in one of two ways:

- **For one cmd window only (nothing is saved):** run `run.bat key` and type the key. It stays hidden
  while you type.
- **For your Windows user, permanently:** run `setx OPENMETEO_API_KEY "your-key"`, then open a **new**
  cmd window.

You need the Open-Meteo **Professional** plan or higher. The Historical Forecast and Previous Runs
APIs are not included in the Standard plan.

## 2. Run the steps

Open cmd in this folder and run `run.bat`, which shows a menu. You can also double-click `run.bat`,
or give a step name directly:

| Command | What it does | API cost | Time |
|---|---|---|---|
| `run.bat setup` | creates `.venv` and installs the packages | none | ~3 min |
| `run.bat inventory` | finds the earliest date of each model and lists the stations | ~250 tiny requests | ~2 min |
| `run.bat static` | builds elevation, land/sea, distance to coast and terrain class | none (no Open-Meteo calls) | ~20 s |
| `run.bat cost 2024-02 2026-11` | shows the API cost of a download; downloads nothing | none | seconds |
| `run.bat month 2025-07` | downloads, builds and checks one month (M1) | ~38,000 calls | ~10–20 min |
| `run.bat full 2024-02 2026-11` | downloads and builds the whole period (M2) | ~1.34 million calls | several hours |

In PowerShell, type `.\run.bat` instead of `run.bat`.

The downloads are safe to stop. Every response is saved as soon as it arrives, and running the same
command again skips what is already on disk. Any run estimated above 20,000 API calls asks you before
it starts.

## 2b. Automatic IMD / SLDC collection (original dataset)

Many IMD Odisha bulletins **overwrite the same file every day**, so anything not saved that day is lost.
The collector saves a copy each time a file changes and turns the useful ones into tables.

| Command | What it does |
|---|---|
| `run.bat collect` | checks all sources in `collect/sources.yaml` and saves new versions |
| `run.bat digest` | writes `reports/weekly/digest_<date>.md`, a summary of the past 7 days |
| `run.bat backfill` | downloads every SLDC daily report since June 2018 (about 3,000 files, 2–3 hours) |
| `run.bat schedule` | Windows runs `collect` every 6 hours and `digest` every Thursday at 21:00 (only while you are logged in) |
| `run.bat unschedule` | removes those two scheduled tasks |

What it builds in `data/collected/`:

- `raw/<source>/`: every version of every file, plus a `.txt` copy of each PDF for searching.
- `catalog.csv`: what was fetched, when, from where, with a checksum.
- `tables/imd_station_obs.csv`: daily max/min temperature, humidity and rain at about 39 Odisha
  stations, from IMD MC Bhubaneswar.
- `tables/sldc_daily.csv`: daily Odisha evening and morning peak demand, hydro and thermal
  generation, import, frequency, and reservoir levels (Hirakud, Balimela, Rengali, Upper Kolab,
  Upper Indravati, Machkund).
- `tables/cyclone_tracks.csv`: every cyclone and depression since 1990 that came within 600 km of
  Odisha.

Sources include IMD MC Bhubaneswar (district forecasts and warnings, special bulletins, two-week
outlook, rain vs normal), the IMD agromet advisory for Odisha, the IMD all-India extended range
forecast, the SLDC Odisha daily reports, and NOAA IBTrACS. Add a source by adding a line to
`collect/sources.yaml`.

## 3. Where things go

```
config.yaml           all settings (box, models, variables, download behaviour)
common/               shared code: grids, the safe Open-Meteo client, file saving
data/                 download and build scripts
  inventory.py          model start dates and station list
  download_forecasts.py past model forecasts, lead days 1-7 (Previous Runs API)
  download_imd.py       IMD rain and temperature grids
  download_stations.py  station observations (NOAA GSOD copy of the IMD SYNOP stations)
  static_fields.py      elevation, land/sea, distance to coast
  build_forecasts.py    hourly forecasts to daily fields (IMD day definitions)
  check_month.py        maps and raw-model errors for one month
  cache/                raw downloads (never fetched twice)
  store/                built datasets (NetCDF)
reports/              milestone reports and plots
```

The built forecast files are `data/store/forecasts/<YYYY-MM>.nc`. Their dimensions are
`(valid_date, lead_day, model, lat, lon)`, with one variable per weather field and the coordinate
`init_date = valid_date - lead_day`.

## 4. Data credits

- Weather data by Open-Meteo.com (CC BY 4.0)
- ECMWF IFS forecasts: ECMWF, CC BY 4.0
- ICON: Deutscher Wetterdienst (DWD); GFS: NOAA/NCEP; UKMO: Met Office
- Rain and temperature grids: India Meteorological Department (IMD), Pune
- Station data: IMD, through NOAA NCEI Global Summary of the Day
- Elevation: SRTM30+ (NASA SRTM / USGS, Becker et al. 2009), from PacIOOS ERDDAP

[DATA_NOTE.md](DATA_NOTE.md) gives every source, with its resolution, period and licence.

## 5. Known limits (so far)

- **Short shared history.** The archived lead-day forecasts begin at different dates: ECMWF 0.25°
  in Feb 2024, UKMO in Oct 2024 and ECMWF HRES 9 km only in Oct 2025. ICON and UKMO have no
  lead day 7.
- **No true 0.1° truth.** IMD temperature is 0.5° and IMD rain is 0.25°. The 0.1° output can only
  be checked against truth at the station points.
- **IMD 2026 rain is the real-time product.** IMD has not yet published its final checked 2026 file.
- **This PC blocks some compiled libraries.** Windows Smart App Control blocks the compiled netCDF4
  and zarr libraries, so data is saved as NetCDF through scipy instead. Training will need a free
  Colab or Kaggle GPU, because this PC has no NVIDIA GPU.
