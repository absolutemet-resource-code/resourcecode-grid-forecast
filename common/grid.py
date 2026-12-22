"""The two regular grids over Odisha: 0.25 deg (inputs) and 0.1 deg (targets)."""
import numpy as np


def make_axis(start, stop, step):
    """Evenly spaced values from start to stop (both included), rounded to avoid float noise."""
    n = int(round((stop - start) / step)) + 1
    return np.round(start + step * np.arange(n), 4)


def input_grid(cfg):
    r = cfg["region"]
    lats = make_axis(r["lat_min"], r["lat_max"], r["input_step"])
    lons = make_axis(r["lon_min"], r["lon_max"], r["input_step"])
    return lats, lons


def target_grid(cfg):
    """0.1 deg points from edge to edge: 17.5..23.0 N, 81.0..87.5 E (56 x 66)."""
    r = cfg["region"]
    lats = make_axis(r["lat_min"], r["lat_max"], r["target_step"])
    lons = make_axis(r["lon_min"], r["lon_max"], r["target_step"])
    return lats, lons


def grid_points(lats, lons):
    """Flat list of (lat, lon) pairs, row by row (lat outer, lon inner)."""
    la, lo = np.meshgrid(lats, lons, indexing="ij")
    return np.column_stack([la.ravel(), lo.ravel()])
