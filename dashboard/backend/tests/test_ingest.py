"""Expected-load weights: a feeder in a reporting gap must lower the share, not the total."""
import pandas as pd

from app.services.ingest import expected_weights

M = pd.period_range("2030-01", "2030-05", freq="M")
SUBS = pd.Series({"A": "S1", "B": "S1", "N": "S1", "R": "S1"})


def _w(rows):
    out = expected_weights(pd.DataFrame(rows, columns=["METER_CODE", "month", "hour", "w"]), SUBS, later={"R"})
    return out.set_index("month")["w_all"]


def test_gap_the_feeder_returns_from_is_counted():
    w = _w([("A", m, 0, 1.0) for m in M] + [("B", M[0], 0, 4.0), ("B", M[3], 0, 4.0)])   # B silent Feb, Mar
    assert list(w) == [5, 5, 5, 5, 1]


def test_closed_or_replaced_feeder_is_not_counted():
    w = _w([("A", m, 0, 1.0) for m in M] + [("B", M[0], 0, 4.0), ("N", M[1], 0, 4.0), ("N", M[2], 0, 4.0),
                                            ("N", M[3], 0, 4.0), ("N", M[4], 0, 4.0)])   # B replaced by N
    assert list(w) == [5, 5, 5, 5, 5]


def test_trailing_gap_counted_when_feeder_exists_afterwards():
    w = _w([("A", m, 0, 1.0) for m in M] + [("R", M[0], 0, 2.0), ("R", M[1], 0, 2.0)])   # R in the later list
    assert list(w) == [3, 3, 3, 3, 3]
