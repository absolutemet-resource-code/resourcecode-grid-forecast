"""Static fields for both grids: elevation, land fraction, distance to coast, lat/lon, terrain class.

- Elevation: SRTM30+ v11 land DEM (NASA SRTM / USGS, public domain), read at 1 arc-minute from the
  free PacIOOS ERDDAP server and averaged per cell. We also keep the standard deviation (how hilly
  the cell is). (Open-Meteo's elevation API counts every point as an API call, so we avoid it.)
- Land/sea: global-land-mask package (1 km GLOBE land mask).
- Distance to coast (km): positive over land, negative over sea, from a 0.02 deg land mask.
- Terrain class for evaluation: 0 = sea, 1 = coast (land within 50 km of the sea),
  2 = hills (mean height >= 400 m), 3 = inland plains.

Output: data/store/static_0p25.nc and data/store/static_0p1.nc
Usage:  python -m data.static_fields
"""
import io as io_text

import numpy as np
import pandas as pd
import requests
import xarray as xr
from global_land_mask import globe
from scipy.ndimage import distance_transform_edt

from common import io
from common.config import grid_name, load_config
from common.grid import input_grid, make_axis, target_grid

SRTM_URL = "https://pae-paha.pacioos.hawaii.edu/erddap/griddap/srtm30plus_v11_land.csv"
COAST_KM = 50
HILL_M = 400


def fine_elevation(cfg):
    """Elevation on a 1 arc-minute grid from SRTM30+ (one download, cached to disk)."""
    cache = cfg["paths"]["cache"] / "elevation_srtm30plus.parquet"
    r = cfg["region"]
    if not cache.exists():
        url = (f"{SRTM_URL}?elev%5B({r['lat_min'] - 0.2}):2:({r['lat_max'] + 0.2})%5D"
               f"%5B({r['lon_min'] - 0.2}):2:({r['lon_max'] + 0.2})%5D")
        resp = requests.get(url, timeout=600)
        resp.raise_for_status()
        # Row 2 of the CSV holds units, so skip it.
        df = pd.read_csv(io_text.StringIO(resp.text), skiprows=[1])
        df.to_parquet(cache, index=False)
    df = pd.read_parquet(cache)
    da = df.set_index(["latitude", "longitude"])["elev"].to_xarray()
    da = da.rename({"latitude": "lat", "longitude": "lon"}).sortby("lat").sortby("lon")
    return da.fillna(0).clip(min=0).astype("float32")   # sea = 0 m


def coast_distance(cfg):
    """Signed distance to the coastline in km on a 0.02 deg grid (wider than the box)."""
    r = cfg["region"]
    step = 0.02
    lats = make_axis(r["lat_min"] - 3, r["lat_max"] + 3, step)
    lons = make_axis(r["lon_min"] - 3, r["lon_max"] + 3, step)
    la, lo = np.meshgrid(lats, lons, indexing="ij")
    land = globe.is_land(la, lo)
    km_per_px = step * 111.0                          # good enough at these latitudes
    inland = distance_transform_edt(land) * km_per_px
    offshore = distance_transform_edt(~land) * km_per_px
    dist = np.where(land, inland, -offshore).astype("float32")
    return (xr.DataArray(dist, coords={"lat": lats, "lon": lons}, dims=("lat", "lon")),
            xr.DataArray(land.astype("float32"), coords={"lat": lats, "lon": lons}, dims=("lat", "lon")))


def cell_stats(field, lats, lons, step, how):
    """Mean (or std) of a fine field inside each cell of size step around each grid point.
    Every fine point is put in the bin of its nearest grid point; then we average per bin."""
    fl, fo = np.meshgrid(field.lat.values, field.lon.values, indexing="ij")
    i = np.rint((fl - lats[0]) / step).astype(int)
    j = np.rint((fo - lons[0]) / step).astype(int)
    keep = (i >= 0) & (i < len(lats)) & (j >= 0) & (j < len(lons))
    cell = (i * len(lons) + j)[keep]
    vals = field.values[keep].astype("float64")
    n = np.bincount(cell, minlength=len(lats) * len(lons))
    s = np.bincount(cell, vals, minlength=n.size)
    with np.errstate(invalid="ignore", divide="ignore"):
        mean = s / n
        if how == "std":
            mean = np.sqrt(np.maximum(np.bincount(cell, vals ** 2, minlength=n.size) / n - mean ** 2, 0))
    return mean.reshape(len(lats), len(lons)).astype("float32")


def build(cfg, lats, lons, step, elev, dist, land):
    elev_mean = cell_stats(elev, lats, lons, step, "mean")
    elev_std = cell_stats(elev, lats, lons, step, "std")
    land_frac = cell_stats(land, lats, lons, step, "mean")
    dist_c = dist.sel(lat=xr.DataArray(lats, dims="lat"), lon=xr.DataArray(lons, dims="lon"),
                      method="nearest").values
    is_land = land_frac >= 0.5
    terrain = np.where(~is_land, 0, np.where(dist_c <= COAST_KM, 1, np.where(elev_mean >= HILL_M, 2, 3)))
    la2, lo2 = np.meshgrid(lats, lons, indexing="ij")
    ds = xr.Dataset(
        {"elevation": (("lat", "lon"), np.where(is_land, np.maximum(elev_mean, 0), 0).astype("float32")),
         "elevation_std": (("lat", "lon"), elev_std),
         "land_fraction": (("lat", "lon"), land_frac),
         "coast_distance_km": (("lat", "lon"), dist_c.astype("float32")),
         "terrain_class": (("lat", "lon"), terrain.astype("int8")),
         "latitude": (("lat", "lon"), la2.astype("float32")),
         "longitude": (("lat", "lon"), lo2.astype("float32"))},
        coords={"lat": lats, "lon": lons})
    ds["terrain_class"].attrs["meaning"] = "0 sea, 1 coast (<=50 km), 2 hills (>=400 m), 3 inland plains"
    ds["elevation"].attrs["units"] = "m"
    return ds


def main():
    cfg = load_config()
    print("Elevation (fine grid)...")
    elev = fine_elevation(cfg)
    print("Land mask and distance to coast...")
    dist, land = coast_distance(cfg)
    in_step, out_step = cfg["region"]["input_step"], cfg["region"]["target_step"]
    for name, (lats, lons), step in [(grid_name(in_step), input_grid(cfg), in_step),
                                     (grid_name(out_step), target_grid(cfg), out_step)]:
        ds = build(cfg, lats, lons, step, elev, dist, land)
        out = cfg["paths"]["store"] / f"static_{name}.nc"
        io.save(ds, out)
        counts = {k: int((ds.terrain_class == v).sum()) for k, v in
                  [("sea", 0), ("coast", 1), ("hills", 2), ("inland", 3)]}
        print(f"{name}: {dict(ds.sizes)} max height {float(ds.elevation.max()):.0f} m, terrain {counts}")


if __name__ == "__main__":
    main()
