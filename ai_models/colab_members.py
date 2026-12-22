# Run open AI weather models on a free Google Colab / Kaggle GPU and keep only the Odisha region.
#
# HOW TO USE (Colab): Runtime -> Change runtime type -> T4 GPU. Paste this file into a cell and run.
# It writes small NetCDF files to Google Drive: odisha_ai_members/<model>/<init YYYYMMDDHH>.nc
# Each file: variables x lead time (6 h steps to 168 h) x lat x lon, for 5-35 N, 70-100 E.
# Stop and restart any time: files that already exist are skipped.
#
# STATUS: written 2026-12-20 but NOT run yet (the project PC cannot run PyTorch).
# Expect small fixes on the first run. Library: NVIDIA Earth2Studio (Apache 2.0).
#
# Licences: FourCastNet 3 Apache 2.0, AIFS CC BY 4.0, FuXi-2.1 CC BY 4.0, GraphCast (commercial use
# allowed since Aug 2026). Pangu-Weather is NOT included: its weights forbid commercial use.

import subprocess
import sys

subprocess.run([sys.executable, "-m", "pip", "install", "-q", "earth2studio[all]"], check=False)

import os
import time
from datetime import datetime, timedelta

import numpy as np
import pandas as pd
import torch
import xarray as xr

# ------------------------------------------------------------------ settings you may change
MODELS = ["FCN3", "FuXi", "GraphCastOperational", "AIFS"]   # tried in this order; failures are skipped
START, END, EVERY_DAYS = "2024-02-10", "2026-11-30", 2         # past start dates (00 UTC) for the blend
LIVE = False                       # True = run only today's 00 UTC start from the latest GFS analysis
HOURS = 168                        # forecast length (7 days)
BOX = dict(lat_min=5.0, lat_max=35.0, lon_min=70.0, lon_max=100.0)
WANTED = ["t2m", "d2m", "u10m", "v10m", "msl", "tp", "tp06", "tcwv"]   # kept if the model has them
OUT = "/content/drive/MyDrive/odisha_ai_members"

# ------------------------------------------------------------------ setup
try:
    from google.colab import drive
    drive.mount("/content/drive")
except ImportError:
    OUT = "./odisha_ai_members"          # Kaggle or local GPU machine
os.makedirs(OUT, exist_ok=True)
device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
print("GPU:", torch.cuda.get_device_name(0) if torch.cuda.is_available() else "none (this will be very slow)")

from earth2studio import models as e2s_models
from earth2studio.data import ARCO, GFS, fetch_data


def load_model(name):
    cls = getattr(e2s_models.px, name)
    return cls.load_model(cls.load_default_package()).to(device)


def crop_to_box(x, coords):
    """Keep only the context box and the wanted variables. x is a torch tensor on the GPU."""
    names = list(coords.keys())
    lat, lon = np.asarray(coords["lat"]), np.asarray(coords["lon"]) % 360
    lat_keep = (lat >= BOX["lat_min"]) & (lat <= BOX["lat_max"])
    lon_keep = (lon >= BOX["lon_min"]) & (lon <= BOX["lon_max"])
    var = np.asarray(coords["variable"])
    var_keep = np.isin(var, WANTED)
    x = x.index_select(names.index("variable"), torch.as_tensor(np.where(var_keep)[0], device=x.device))
    x = x.index_select(names.index("lat"), torch.as_tensor(np.where(lat_keep)[0], device=x.device))
    x = x.index_select(names.index("lon"), torch.as_tensor(np.where(lon_keep)[0], device=x.device))
    return x.float().cpu().numpy(), var[var_keep], lat[lat_keep], lon[lon_keep], names


def run_one(model, name, init, data):
    """One forecast from one start time. Returns an xarray Dataset (box only) or None."""
    ic = model.input_coords()
    x, coords = fetch_data(data, time=[init], variable=ic["variable"], lead_time=ic["lead_time"], device=device)
    steps = []
    iterator = model.create_iterator(x, coords)
    for x_step, c_step in iterator:
        lead_h = int(np.asarray(c_step["lead_time"])[-1] / np.timedelta64(1, "h"))
        arr, var, lat, lon, names = crop_to_box(x_step, c_step)
        # Drop the leading batch / time / lead_time axes (we keep the newest step) -> variable x lat x lon.
        while arr.ndim > 3:
            arr = arr[-1]
        if lead_h > 0:
            steps.append(xr.DataArray(arr, dims=("variable", "lat", "lon"),
                                      coords={"variable": var, "lat": lat, "lon": lon}).expand_dims(lead_hours=[lead_h]))
        if lead_h >= HOURS:
            break
    if not steps:
        return None
    da = xr.concat(steps, "lead_hours")
    ds = da.to_dataset("variable")
    ds.attrs.update(model=name, init_time=str(init), source="NVIDIA Earth2Studio",
                    note="Made by OdishaWeatherman using scientific multi-model analysis. For official updates, follow IMD.")
    return ds


# ------------------------------------------------------------------ main loop
if LIVE:
    now = datetime.utcnow()
    inits = [datetime(now.year, now.month, now.day)]
    data = GFS()
else:
    inits = list(pd.date_range(START, END, freq=f"{EVERY_DAYS}D").to_pydatetime())
    data = ARCO()      # ERA5 on Google Cloud (free, public)

for name in MODELS:
    folder = os.path.join(OUT, name)
    os.makedirs(folder, exist_ok=True)
    todo = [t for t in inits if not os.path.exists(os.path.join(folder, f"{t:%Y%m%d%H}.nc"))]
    print(f"\n=== {name}: {len(todo)} start dates to run")
    if not todo:
        continue
    try:
        model = load_model(name)
    except Exception as e:                     # not installed / not enough GPU memory / not in this version
        print(f"  SKIPPED {name}: could not load ({type(e).__name__}: {e})")
        continue
    for init in todo:
        t0 = time.time()
        try:
            ds = run_one(model, name, init, data)
        except torch.cuda.OutOfMemoryError:
            print(f"  SKIPPED {name}: not enough GPU memory on this machine")
            break
        except Exception as e:
            print(f"  {init:%Y-%m-%d %H}: failed ({type(e).__name__}: {e})")
            continue
        if ds is not None:
            path = os.path.join(folder, f"{init:%Y%m%d%H}.nc")
            ds.to_netcdf(path + ".tmp")
            os.replace(path + ".tmp", path)
            print(f"  {init:%Y-%m-%d %H}: saved {list(ds.data_vars)} in {time.time() - t0:.0f} s")
    del model
    torch.cuda.empty_cache()

print("\nDone. Download the folder", OUT, "into data/store/ai_members/ on the project PC.")
