import numpy as np
import pandas as pd

from system import yahoo_feed


def test_to_rows_undoes_split_adjustment():
    idx = pd.to_datetime(["2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"])
    h = pd.DataFrame({"Open": [50, 50, 50, 51], "High": [51] * 4, "Low": [49] * 4, "Close": [50, 50, 50, 51],
                      "Adj Close": [50, 50, 50, 51], "Volume": [200, 0, 100, 100],
                      "Dividends": 0.0, "Stock Splits": [0, 0, 2.0, 0]}, index=idx)
    df = yahoo_feed.to_rows(h, "7203", "2026-12-01")
    assert list(df["Date"]) == ["2026-12-01", "2026-12-03", "2026-12-04"]  # 出来高0の日は落とす
    assert set(df["Code"]) == {"72030"}
    assert np.allclose(df["C"], [100, 50, 51])          # 分割前は実株価に戻す
    assert np.allclose(df["Vo"], [100, 100, 100])       # 出来高も
    assert np.allclose(df["AdjFactor"], [1, 0.5, 1])     # 分割日に J-Quants と同じ係数
    assert np.allclose(df["Va"], df["C"] * df["Vo"])


def test_to_rows_respects_start():
    idx = pd.to_datetime(["2026-11-27", "2026-11-30"])
    h = pd.DataFrame({"Open": [1, 2], "High": [1, 2], "Low": [1, 2], "Close": [1, 2], "Adj Close": [1, 2],
                      "Volume": [10, 10], "Stock Splits": [0, 0]}, index=idx)
    assert list(yahoo_feed.to_rows(h, "285A", "2026-11-28")["Code"]) == ["285A0"]


def test_drop_unfinished_today_before_close():
    df = pd.DataFrame({"Date": ["2026-12-16", "2026-12-17"], "Code": ["72030"] * 2})
    jst = yahoo_feed.JST
    noon = pd.Timestamp("2026-12-17 12:30").to_pydatetime().replace(tzinfo=jst)
    late = pd.Timestamp("2026-12-17 18:30").to_pydatetime().replace(tzinfo=jst)
    assert list(yahoo_feed.drop_unfinished(df, noon)["Date"]) == ["2026-12-16"]
    assert list(yahoo_feed.drop_unfinished(df, late)["Date"]) == ["2026-12-16", "2026-12-17"]
