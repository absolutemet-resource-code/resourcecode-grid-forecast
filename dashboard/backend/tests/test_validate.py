import pandas as pd

from app.services.validate import location_status, validate_upload

LOCS = {"alpha": "S-A", "s-a": "S-A", "beta": "S-B"}


def _rows(n, loc="alpha", start="2030-01-01 00:00", mw=10.0):
    t = pd.date_range(start, periods=n, freq="15min")
    return pd.DataFrame({"timestamp": t.astype(str), "location": loc, "load_mw": mw})


def test_missing_columns_is_fatal():
    _, rep, _ = validate_upload(pd.DataFrame({"time": [1], "mw": [2]}), LOCS)
    assert rep["fatal"] and "location" in rep["errors"][0]


def test_aliases_are_accepted():
    df = _rows(4).rename(columns={"timestamp": "Date Time", "load_mw": "MW"})
    clean, rep, _ = validate_upload(df, LOCS)
    assert not rep["fatal"] and len(clean) == 4 and rep["rows_rejected"] == 0


def test_each_bad_row_gets_a_reason():
    df = _rows(8)
    df["load_mw"] = df["load_mw"].astype(object)
    df.loc[1, "load_mw"] = -5            # negative
    df.loc[2, "load_mw"] = 9999          # impossible
    df.loc[3, "location"] = "gamma"      # unknown
    df.loc[4, "timestamp"] = "not a date"
    df.loc[5, "load_mw"] = "abc"         # not numeric
    df = pd.concat([df, df.iloc[[0]]])   # duplicate
    df = df.reset_index(drop=True)
    _, rep, reason = validate_upload(df, LOCS)
    got = set(reason)
    assert {"negative", "impossible", "unknown_location", "bad_timestamp", "not_numeric", "duplicate"} <= got
    assert rep["rows_rejected"] == 6


def test_spike_is_corrected_not_rejected():
    df = _rows(12)
    df.loc[6, "load_mw"] = 200.0
    clean, rep, _ = validate_upload(df, LOCS)
    assert rep["rows_corrected"] == 1 and rep["rows_rejected"] == 0
    row = clean.loc[6]
    assert row["estimated"] and pd.isna(row["load_mw"])   # marked, value removed for filling


def test_coordinates_outside_odisha_rejected():
    df = _rows(3)
    df["lat"], df["lon"] = 20.3, 85.8
    df.loc[2, ["lat", "lon"]] = [28.6, 77.2]             # Delhi
    _, _, reason = validate_upload(df, LOCS)
    assert reason.iloc[2] == "bad_coordinates" and reason.iloc[0] == "ok"


def test_hourly_data_rejected():
    df = _rows(6)
    df["timestamp"] = pd.date_range("2030-01-01", periods=6, freq="h").astype(str)
    _, rep, reason = validate_upload(df, LOCS)
    assert (reason == "bad_timestamp").all() and rep["errors"]


def test_original_frame_unchanged():
    df = _rows(5)
    df.loc[2, "load_mw"] = -1
    before = df.copy()
    validate_upload(df, LOCS)
    pd.testing.assert_frame_equal(df, before)


def test_location_status():
    assert location_status(97, 100, 0) == "valid"
    assert location_status(80, 100, 0) == "needs_review"
    assert location_status(97, 100, 10) == "needs_review"
    assert location_status(40, 100, 0) == "rejected"
    assert location_status(100, 0, 0) == "rejected"
