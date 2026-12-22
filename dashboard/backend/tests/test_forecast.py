"""Forecast helpers on made-up series."""
import numpy as np
import pandas as pd

from app.services.forecast import Ridge, load_features, metrics, outages


def _series(days=21, level=100.0):
    t = pd.date_range("2030-01-01", periods=96 * days, freq="15min")
    daily = 1 + 0.3 * np.sin(2 * np.pi * (t.hour * 4 + t.minute // 15) / 96)
    return pd.Series(level * daily, index=t)


def test_outages_flag_only_supply_interruptions():
    y = _series()
    y.iloc[1000:1004] = 0.5                       # a 1-hour trip
    y.iloc[1500] = y.iloc[1500] * 0.6             # a normal dip, not an outage
    out = outages(y)
    assert out[1000:1004].all() and out.sum() == 4


def test_load_features_never_look_ahead():
    y = _series()
    H = 96
    f = load_features(y, H)
    i = 96 * 10
    assert f[f"lag_{H}"].iloc[i] == y.iloc[i - H]
    y2 = y.copy()
    y2.iloc[i - H + 1:] = -999                    # change everything newer than H blocks ago
    f2 = load_features(y2, H)
    pd.testing.assert_series_equal(f.iloc[i], f2.iloc[i])


def test_metrics_skip_zero_and_nan():
    m = metrics(np.array([100.0, 0.0, np.nan, 50.0]), np.array([110.0, 5.0, 1.0, 50.0]))
    assert m["n"] == 2 and abs(m["mape"] - 5.0) < 1e-9


def test_ridge_fits_a_linear_signal():
    rng = np.random.default_rng(1)
    X = pd.DataFrame({"hour": rng.integers(0, 24, 500), "dow": rng.integers(0, 7, 500),
                      "block": 0, "temp": rng.normal(30, 3, 500)})
    y = pd.Series(10 + 2 * X["temp"] + rng.normal(0, 0.1, 500))
    p = Ridge(lam=1e-3).fit(X, y).predict(X)
    assert np.mean(np.abs(p - y)) < 0.2
