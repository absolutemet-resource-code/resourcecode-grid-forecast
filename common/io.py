"""Read and write gridded files.

We use NetCDF written by scipy's pure-Python writer, because Windows Smart App Control on this
PC blocks the compiled netCDF4 / zarr (numcodecs) libraries. These files open everywhere
(xarray, Panoply, CDO, Colab). On Colab/Linux you can convert them to zarr if you like.
"""
from pathlib import Path

import xarray as xr

ENGINE = "scipy"


def save(ds, path):
    """Write a dataset safely: write to a temp file, then rename, so a crash never leaves half a file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    ds.to_netcdf(tmp, engine=ENGINE)
    tmp.replace(path)


def load(path):
    with xr.open_dataset(path, engine=ENGINE) as ds:
        return ds.load()


def load_many(paths, dim):
    """Open several monthly files and join them along one dimension (e.g. time)."""
    return xr.concat([load(p) for p in sorted(paths)], dim=dim)
