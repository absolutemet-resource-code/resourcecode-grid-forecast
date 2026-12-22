# Frontend build prompt: Odisha Grid Forecast Dashboard

Paste everything under "PROMPT" into the coding assistant that will build the frontend.
It holds only file names, column names and layout. **Never paste or upload rows from
`data/statement_1/` or `data/store/load15/`**: the hackathon terms forbid putting that data in a
public AI tool or a public repository. Run the dashboard on your own PC only.

---

## PROMPT

Build a local web dashboard for an existing Python project that forecasts weather and electricity
load for Odisha, India. The Python pipeline already exists and writes files to disk. Don't change
the forecasting code. Add two new folders: `api/` (FastAPI backend) and `web/` (React frontend).

### 1. How the existing project runs (execution model)

- Entry point: `main.py`. `python main.py daily` runs these steps in order, at 06:30 every day
  (Windows Task Scheduler): `collect → live → grid → history → imd → build → load → load15 → status`,
  plus `digest` on Thursdays. Each step is safe to repeat, and a step that fails does not stop the
  others.
- `collect`: downloads IMD and SLDC bulletins into `data/collected/tables/*.csv`.
- `live`: today's 7-day forecast from 6 weather models, in 15-minute steps, saved in `data/store/live/<date>/`.
- `grid`: averages the 6 models for every grid point → `data/store/live/<date>/grid_15min_IST.csv`.
- `load15`: LightGBM forecast of 15-minute TPCODL load for 7 days →
  `data/store/load15/forecast_15min_<date>.csv` (and `forecast_15min_cuttack_<date>.csv` for the Cuttack area).
- `load`: state daily peak table (SLDC) → `data/store/load/daily_table.parquet`.
- The frontend never runs models. It reads the newest files through the API. It can also start a
  pipeline step through the API.

### 2. Architecture

```
Task Scheduler 06:30 → main.py daily → files in data/store, data/collected, reports/
                                              ↓ (read only)
                         api/ FastAPI (127.0.0.1:8000) reads files with pandas, returns JSON
                                              ↓
                         web/ React + Vite + TypeScript (localhost:5173)
```

- Backend: FastAPI + pandas + pyarrow, run with the project's `.venv\Scripts\python.exe`.
  Bind it to 127.0.0.1 only. Don't use netCDF4 or zarr (blocked on this PC). For `.nc` files use
  `xarray.open_dataset(path, engine="scipy")`.
- Frontend: React 18, Vite, TypeScript, TanStack Query (refetch every 5 minutes), Apache ECharts
  (`echarts-for-react`) for charts, Leaflet (`react-leaflet`) for the map, Tailwind CSS.
- Always pick the newest file by the date in its name. If a file is missing, return
  `{"available": false, "reason": "..."}` and show that message in the panel. Don't crash.
- Times are IST. A day has 96 fifteen-minute blocks, numbered 1–96.

### 3. API endpoints (all GET unless marked)

| Endpoint | Source file | Returns |
|---|---|---|
| `/api/status` | output of `main.py status` + `data/store/run_status.json` | each step's last result (ok / failed, time); free API calls used today out of 8,500; data coverage |
| `/api/load15/forecast?area=tpcodl\|cuttack&date=` | `data/store/load15/forecast_15min[_cuttack]_<date>.csv` (columns: `time_ist,date,block,mw,p10,p90,temp,feels,rh,cloud,solar,rain_mmh,wind`) | 15-min rows for 7 days |
| `/api/load15/summary?area=` | same CSV, grouped by `date` | per day: low MW and time, mean MW, peak MW and time, p10–p90 at the peak, energy MU (= sum(mw)×0.25/1000) |
| `/api/load15/backtest` | `data/store/load15/oof.parquet` (columns `y`, `pred`; index = time) | actual vs predicted, MAPE by month and by season |
| `/api/load15/factors` | `data/store/load15/selection.json` | the factors used, temperature lag in hours, CV results for each factor set (mape, mae, peak_mape, winter_mape) |
| `/api/weather/grid?date=&block=&var=` | `data/store/live/<date>/grid_15min_IST.csv` (columns: `time_ist,date,block,lat,lon,temperature_2m,precipitation,relative_humidity_2m,wind_speed_10m,cloud_cover,pressure_msl,wind_direction_10m,temp_spread,n_models`) | grid points for one block |
| `/api/weather/models?lat=&lon=&date=` | `data/store/live/<date>/<model>_15min.parquet` (6 models) | the 6 models' temperature and rain at one point, to compare them |
| `/api/sldc/daily?from=&to=` | `data/collected/tables/sldc_daily.csv` | evening and morning peak MW, frequency, hydro and thermal MW, reservoir levels |
| `/api/imd/stations?date=` | `data/collected/tables/imd_station_obs.csv` | station tmax, tmin, rain |
| `/api/digest/latest` | newest `reports/weekly/digest_*.md` | the markdown text |
| `/api/reports/{name}` | `reports/load/*.png` | the image file (served as static files) |
| `POST /api/run/{step}` | runs `.venv\Scripts\python.exe main.py <step>` as a background process | job id. Only allow `collect, live, grid, load15, status, digest`. Only one job at a time. |
| `/api/jobs/{id}` | the job's log file | status and the last 200 log lines |

### 4. Pages

1. **Overview**
   - Four tiles: today's peak MW and its time · today's low MW · today's energy MU · expected
     error ("±7.4% per block, ±3.4% in winter, daily peak ±7.1%").
   - A 7-day summary table: Date, Low, Mean, Peak, Peak at, Peak p10–p90, Energy MU.
   - Pipeline health: one row per daily step with a green or red dot and when it last ran. Show
     a warning if the newest forecast is more than 26 hours old.
2. **Load forecast (15-min)**
   - Choose the area (TPCODL / Cuttack) and the issue date.
   - Line chart of `mw` with a shaded p10–p90 band, and a vertical line at "now".
   - Second y-axis: `temp` or `feels`, chosen with a toggle.
   - Zoom slider (one day up to all 7 days) and a button to download the CSV.
   - Heatmap with date × block on the axes and MW as the colour, to show the daily shape.
3. **Weather map**
   - Leaflet map of the box 17.5–23°N, 81–87.5°E, one coloured square per grid point.
   - Choose the variable (temperature, rain, humidity, wind, cloud, pressure, model spread) and
     move a time slider across the blocks (play / pause).
   - Clicking a point opens a chart comparing the 6 models at that point.
   - Colour legend with units.
4. **Model accuracy**
   - Scatter of actual vs predicted, plus a time series of both.
   - MAPE by month as bars, with winter, summer and monsoon shown in different colours.
   - Bar chart comparing the factor sets (calendar only 13.4% → selected factors 7.4%).
   - The factor-importance and load-vs-temperature PNGs from `reports/load/`.
5. **State grid (SLDC)**
   - Evening and morning peak demand since 2018, with a range selector.
   - Reservoir levels chart (Hirakud, Balimela, Rengali, Upper Kolab, Upper Indravati, Machkund).
   - Grid frequency chart.
6. **Weather bulletins**
   - The weekly digest rendered as markdown.
   - Table of IMD station observations, sortable.
7. **Operations**
   - Buttons to run allowed steps, with a live log that polls `/api/jobs/{id}` every 2 seconds.
   - Free Open-Meteo calls used today as a gauge out of 8,500.
   - History download progress (months built out of Feb 2024 – Nov 2026).

### 5. Design

- Dark operator-console theme. Load in orange, temperature in red, rain in blue, uncertainty
  band as a light fill of the series colour.
- Units on every axis and tile (MW, MU, °C, mm, %).
- Every panel shows a loading skeleton, an empty state ("No forecast for this date yet: run
  `load15`"), and an error state.
- Footer, always shown: "Weather data by Open-Meteo.com (CC BY 4.0), ECMWF, DWD, NOAA, Met Office,
  IMD. Free tier: non-commercial use. TPCODL data: hackathon use only, keep private."
- Lay out for a 1920×1080 screen; it must still work at 1366×768.

### 6. Small changes allowed in the existing code

- At the end of `daily()` in `main.py`, write `data/store/run_status.json` with
  `{ "finished_at": ISO time, "steps": { name: {"ok": bool} } }`.
  Nothing else in the forecasting code may change.

### 7. Deliverables

- `api/main.py` (FastAPI), `api/requirements.txt` (fastapi, uvicorn).
- `web/` Vite project: `npm install && npm run dev`.
- `dashboard.bat` that starts the API and the web server and opens the browser.
- A README section "Dashboard" with the start commands.
- Tests: one pytest per endpoint, using small temporary files that you make up (no real data).
