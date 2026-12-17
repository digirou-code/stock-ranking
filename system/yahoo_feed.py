"""日足を JPX 銘柄一覧 + Yahoo (yfinance) から取る (2026-12 に J-Quants Standard を解約したため)。

- 対象: JPX の上場銘柄一覧のうち プライム・スタンダード・グロース の内国株 (ETF・REIT は入らない) と、比較用の日経ETF・TOPIX ETF
- data/bars.parquet に J-Quants と同じ形 (Code は5桁、価格は実株価、分割は AdjFactor) で追記する
- Yahoo の価格はさかのぼって分割調整されているので、取った期間の後の分割の比率を掛けて実株価に戻す
- 売買代金 Va は 終値 x 出来高 の近似 (J-Quants の売買代金とは少しずれる)
- data/listed.json に当日の上場銘柄 (5桁) を保存し、日次の銘柄選びはこの中からにする (財務データの代わり)
"""
from __future__ import annotations

import datetime as dt
import io
import json
import os
import re
import time
from urllib.parse import urljoin

import numpy as np
import pandas as pd

from . import config, store

JPX_LIST_PAGE = "https://www.jpx.co.jp/markets/statistics-equities/misc/01.html"
UA = {"User-Agent": "Mozilla/5.0 (stock-ranking; +https://github.com/digirou-code/stock-ranking)"}
MARKETS = ("プライム", "スタンダード", "グロース")
EXTRA = ("1321", "1306")  # ベンチマーク用 ETF
JST = dt.timezone(dt.timedelta(hours=9))


def _listed_path() -> str:
    return os.path.join(config.data_dir(), "listed.json")


def load_listed_codes() -> list[str]:
    """前回保存した上場銘柄 (5桁)。無ければ空"""
    try:
        with open(_listed_path(), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


def fetch_listed() -> list[str]:
    """JPX の銘柄一覧から対象市場の内国株コード (4桁) を取る"""
    import requests
    html = requests.get(JPX_LIST_PAGE, headers=UA, timeout=30).text
    m = re.search(r'href="([^"]*data_j\.xlsx?)"', html)
    if not m:
        raise RuntimeError(f"銘柄一覧ファイルへのリンクが {JPX_LIST_PAGE} に見つかりません")
    res = requests.get(urljoin(JPX_LIST_PAGE, m.group(1)), headers=UA, timeout=60)
    res.raise_for_status()
    df = pd.read_excel(io.BytesIO(res.content), dtype={"コード": str})
    mk = df["市場・商品区分"].astype(str)
    df = df[mk.apply(lambda s: any(x in s for x in MARKETS)) & ~mk.str.contains("外国")]
    return sorted(str(c).strip() for c in df["コード"])


def to_rows(h: pd.DataFrame, code4: str, start: str) -> pd.DataFrame:
    """yfinance の1銘柄分 (auto_adjust=False, actions=True) を bars の行にする"""
    h = h.dropna(subset=["Close"]).sort_index()
    if h.empty:
        return pd.DataFrame(columns=store.BAR_COLS)
    ratio = h["Stock Splits"].fillna(0.0).to_numpy(dtype=float) if "Stock Splits" in h else np.zeros(len(h))
    ratio = np.where(ratio > 0, ratio, 1.0)
    # その日より後の分割比率の積 (Yahoo の値はこれで割られている)
    later = np.append(np.cumprod(ratio[::-1])[::-1][1:], 1.0)
    df = pd.DataFrame({
        "Date": [d.strftime("%Y-%m-%d") for d in h.index],
        "Code": code4 + "0",
        "O": h["Open"].to_numpy(dtype=float) * later,
        "H": h["High"].to_numpy(dtype=float) * later,
        "L": h["Low"].to_numpy(dtype=float) * later,
        "C": h["Close"].to_numpy(dtype=float) * later,
        "Vo": h["Volume"].to_numpy(dtype=float) / later,
        "AdjFactor": 1.0 / ratio,
    })
    df["Va"] = df["C"] * df["Vo"]
    df = df[(df["Date"] >= start) & (df["Vo"] > 0)]  # 売買の無かった日は J-Quants と同じく行を作らない
    return df[store.BAR_COLS]


def fetch_bars(codes4: list[str], start: str, chunk: int = 200) -> pd.DataFrame:
    import yfinance as yf
    end = (dt.datetime.now(JST).date() + dt.timedelta(days=1)).isoformat()
    out = []
    for i in range(0, len(codes4), chunk):
        part = codes4[i:i + chunk]
        tickers = [f"{c}.T" for c in part]
        df = yf.download(tickers, start=start, end=end, interval="1d", group_by="ticker",
                         auto_adjust=False, actions=True, threads=True, progress=False)
        for c, t in zip(part, tickers):
            try:
                h = df[t] if len(tickers) > 1 or isinstance(df.columns, pd.MultiIndex) else df
            except KeyError:
                continue
            out.append(to_rows(h, c, start))
        time.sleep(1)
    out = [x for x in out if len(x)]
    return pd.concat(out, ignore_index=True) if out else pd.DataFrame(columns=store.BAR_COLS)


def drop_unfinished(df: pd.DataFrame, now_jst: dt.datetime) -> pd.DataFrame:
    """16:00 JST より前なら、今日の日付の行 (場中の途中の値) を除く"""
    if now_jst.hour >= 16:
        return df
    return df[df["Date"] < now_jst.date().isoformat()]


def update(days_back: int = 650) -> list[str]:
    """最後に保存した日の翌日から今日までを追記し、追加した日付を返す"""
    codes4 = fetch_listed()
    if len(codes4) < 3000:
        raise RuntimeError(f"JPX の銘柄一覧が {len(codes4)} 件しかない")
    os.makedirs(config.data_dir(), exist_ok=True)
    with open(_listed_path(), "w", encoding="utf-8") as f:
        json.dump([c + "0" for c in codes4], f)
    last = store.last_date()
    today = dt.datetime.now(JST).date()
    start = (dt.date.fromisoformat(last) + dt.timedelta(days=1)) if last else today - dt.timedelta(days=days_back)
    if start > today:
        return []
    df = fetch_bars(codes4 + list(EXTRA), start.isoformat())
    if df.empty:
        return []
    # 場中や引け直後に動かすと Yahoo は今日の途中の値を返す。それを保存すると次回は明日から取るので
    # 今日の分は 16:00 JST を過ぎてからだけ入れる
    df = drop_unfinished(df, dt.datetime.now(JST))
    if df.empty:
        return []
    # 当日分は全銘柄の半分以上がそろった日だけ (取得失敗の日を入れない)
    n = df.groupby("Date")["Code"].count()
    keep = n[n >= n.max() * 0.5].index
    df = df[df["Date"].isin(keep)].copy()
    df["retrieved_at"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    store._merge("bars", df, ["Date", "Code"])
    print(f"yahoo: {len(keep)}日分 {df['Code'].nunique()}銘柄を追加", flush=True)
    return sorted(keep)
