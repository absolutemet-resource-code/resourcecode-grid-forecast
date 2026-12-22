# Data note

Every data source the project uses, as of milestone M1 (checked 2026-12-20).

## Model forecasts (inputs)

All model forecasts come from the Open-Meteo **Previous Runs API**, through the customer endpoint
with your API key. `<var>_previous_dayN` is the value that was forecast N×24 h before each valid
hour, so every lead day is a real past forecast, not an analysis. We use the hourly values and
turn them into daily ones ourselves.

| Model (Open-Meteo name) | Native grid | Lead days archived from | Lead days | Licence / credit |
|---|---|---|---|---|
| `ecmwf_ifs` (IFS HRES) | 9 km | 2025-10-01 (day 7 from 2025-10-07) | 1–7 | ECMWF, CC BY 4.0 |
| `ecmwf_ifs025` | 0.25° | 2024-02-04 (day 7 from 2024-02-10) | 1–7 | ECMWF, CC BY 4.0 |
| `icon_global` | ~11 km | 2024-01-19 | 1–6 (day 7 not archived) | DWD open data |
| `gfs_global` | 0.11°/0.25° | 2021-03-24 | 1–7 | NOAA/NCEP, public domain |
| `ukmo_global_deterministic_10km` | ~10 km | 2024-10-27 | 1–6 (day 7 not archived) | Met Office (check Open-Meteo licence page) |

The dates were found by `data/inventory.py` with a binary search on one point (Bhubaneswar). The
Historical Forecast API goes back further (IFS HRES from 2016-12-31, GFS 2021-03-23, UKMO 2022-03-01,
ICON 2022-11-16, IFS 0.25° 2024-02-03). It only holds the first hours of each run, though, so it
cannot give lead days 2–7.

All Open-Meteo data must be credited as **"Weather data by Open-Meteo.com"** (CC BY 4.0).

**Variables (hourly):** 2 m temperature, precipitation, 10 m wind speed, direction and gust,
relative humidity, dew point, mean sea-level pressure, total cloud cover and CAPE.

**Daily fields we make from them:** Tmax, Tmin, Tmean, rain total, mean u/v wind, mean wind speed,
max gust, mean RH, mean dew point, mean MSLP, mean cloud cover and max CAPE.

**Day definitions** (same as IMD):

- A rain day is 03 UTC to 03 UTC (08:30 IST to 08:30 IST the next day).
- Every other field uses the IST calendar day.

## Truth (targets)

| Source | Variable | Resolution | Period used | Licence / credit |
|---|---|---|---|---|
| IMD gridded rainfall (final) | daily rain | 0.25° | 2024–2025 | IMD Pune, free for research; cite Pai et al. (2014), *Mausam* 65(1) |
| IMD real-time gridded rainfall | daily rain | 0.25° | 2026 (final file not yet published) | IMD Pune |
| IMD real-time gridded temperature | daily Tmax, Tmin | 0.5° | all years (one product for every split) | IMD Pune; method of Srivastava et al. (2009) |
| IMD SYNOP stations, through NOAA GSOD | Tmax, Tmin, dew point, wind, MSLP (rain is incomplete) | 36 stations in the box (20 with data in 2025) | 2024–2026 | NOAA NCEI, public domain; original observations by IMD |
| ERA5 / ERA5-Land (Open-Meteo Archive API) | hourly fields | 0.25° / 0.1° | not used yet; fallback only | Copernicus / ECMWF, CC BY 4.0, through Open-Meteo |

We use IMD's final yearly temperature file only as a cross-check, because it is 1.0° and too coarse
for this box (about 6 × 7 points). GSOD daily values are UTC days, built from the reports sent over
the WMO network, so they can differ a little from IMD's own station max/min.

## Static fields

| Field | Source | Licence |
|---|---|---|
| Elevation (cell mean and standard deviation) | SRTM30+ v11 land DEM, 1 arc-minute, from PacIOOS ERDDAP | public domain (NASA/USGS; Becker et al. 2009) |
| Land fraction, distance to coast | `global-land-mask` package (NOAA GLOBE 1 km land mask) | public domain |
| Latitude, longitude, day of year (sin/cos) | computed | — |

## Collected archive (collect/, from 2026-12-20)

| Source | What | How often it changes | Licence / credit |
|---|---|---|---|
| IMD MC Bhubaneswar (`mausam.imd.gov.in/bhubaneswar/mcdata/*.pdf`) | station obs (temprain), district 7-day forecast and warnings, daily/midday/evening bulletins, special bulletins, 2-week outlook, rain vs normal, seasonal | daily or several times a day, **same file name overwritten** | Data: IMD |
| IMD agromet (`.../agromet-data/state/current/`) | Odisha farming advisory (PDF often empty; PNG kept) | about twice a week | Data: IMD |
| IMD NHAC extended range (`internal.imd.gov.in/section/nhac/dynamic/extended.pdf`) | all-India week 1 and week 2 outlook | Thursdays | Data: IMD |
| SLDC Odisha (`sldcorissa.org.in/report/grid-status-report/`, `.../power-status-report/`) | daily grid status (peak demand, generation, import, frequency, reservoirs) since 2018-06-01; power status since 2025-01-01 | daily | SLDC Odisha (public reports) |
| NOAA IBTrACS v04r01, North Indian basin | cyclone best tracks, including RSMC New Delhi grades | weekly | NOAA NCEI, public domain |

Not available: IMD national press-release PDFs (the listing page works but every PDF link returns 404),
the IMD district agromet page (404), and the IMD nowcast GeoJSON (stale since 2024).

## Not used

The `data/statement_1/` feeder load data (Odisha Energy Innovation Hackathon) is **not** used by the
weather models. Its terms forbid sharing it, so `.gitignore` keeps it out of git.
