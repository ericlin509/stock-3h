import streamlit as st
import requests
import pandas as pd
import time
from datetime import datetime

st.set_page_config(page_title="台股 3H 強勢篩選", layout="wide")
st.title("台股 3H K線 強勢篩選")
st.caption("放寬條件版：可抓連續陽線 / 連續紅吞")

mode = st.radio(
    "篩選模式",
    ["連續三根陽線（推薦，可抓同亨、大世科）", "連續兩個紅吞", "連續三根陽線 或 連續兩個紅吞"],
    index=0
)

MAX_STOCKS = st.slider("掃描數量", 20, 100, 50)
SLEEP_SEC = 0.8

HEADERS = {"User-Agent": "Mozilla/5.0"}

@st.cache_data(ttl=1800)
def get_stock_list():
    # 上市 + 上櫃簡易清單（這裡用上市為主，上櫃可再擴充）
    url = "https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL"
    try:
        r = requests.get(url, headers=HEADERS, timeout=15)
        df = pd.DataFrame(r.json())
        df = df[df["Code"].str.match(r"^\d{4}$")].copy()
        df["Symbol"] = df["Code"] + ".TW"
        df["TradeVolume"] = pd.to_numeric(df["TradeVolume"], errors="coerce")
        return df.sort_values("TradeVolume", ascending=False)
    except:
        return pd.DataFrame()

def fetch_1h(symbol):
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
    params = {"interval": "1h", "range": "10d"}
    try:
        r = requests.get(url, params=params, headers=HEADERS, timeout=10)
        data = r.json()
        result = data["chart"]["result"][0]
        ts = result["timestamp"]
        q = result["indicators"]["quote"][0]
        df = pd.DataFrame({
            "time": pd.to_datetime(ts, unit="s").tz_localize("UTC").tz_convert("Asia/Taipei"),
            "open": q["open"], "high": q["high"], "low": q["low"],
            "close": q["close"], "volume": q["volume"]
        }).dropna()
        return df
    except:
        return None

def to_3h(df):
    if df is None or len(df) < 3:
        return None
    df = df.set_index("time")
    return df.resample("3h").agg({
        "open": "first", "high": "max", "low": "min",
        "close": "last", "volume": "sum"
    }).dropna().reset_index()

def is_engulfing(prev, curr):
    return (prev["close"] < prev["open"] and
            curr["close"] > curr["open"] and
            curr["open"] <= prev["close"] and
            curr["close"] >= prev["open"])

def check_three_yang(df3h):
    """連續三根陽線且收盤墊高"""
    if df3h is None or len(df3h) < 3:
        return False
    recent = df3h.tail(3)
    for i in range(3):
        if recent.iloc[i]["close"] <= recent.iloc[i]["open"]:
            return False
    # 收盤逐步墊高
    if not (recent.iloc[1]["close"] > recent.iloc[0]["close"] and
            recent.iloc[2]["close"] > recent.iloc[1]["close"]):
        return False
    return True

def check_two_engulfing(df3h):
    if df3h is None or len(df3h) < 4:
        return False
    df = df3h.tail(8).reset_index(drop=True)
    cnt = 0
    for i in range(1, len(df)):
        if is_engulfing(df.iloc[i-1], df.iloc[i]):
            cnt += 1
            if cnt >= 2:
                return True
        else:
            cnt = 0
    return False

if st.button("開始掃描", type="primary"):
    with st.spinner("掃描中..."):
        stocks = get_stock_list().head(MAX_STOCKS)
        results = []
        progress = st.progress(0)

        for i, row in enumerate(stocks.itertuples()):
            df1h = fetch_1h(row.Symbol)
            time.sleep(SLEEP_SEC)
            df3h = to_3h(df1h)
            if df3h is None:
                progress.progress((i + 1) / len(stocks))
                continue

            hit = False
            reason = ""
            if "連續三根陽線" in mode and check_three_yang(df3h):
                hit = True
                reason = "連續三根陽線"
            if "連續兩個紅吞" in mode and check_two_engulfing(df3h):
                hit = True
                reason = "連續兩個紅吞" if not reason else reason + " + 紅吞"

            if hit:
                last = df3h.iloc[-1]
                results.append({
                    "代號": row.Code,
                    "名稱": row.Name,
                    "最新收盤": round(last["close"], 2),
                    "條件": reason,
                    "時間": last["time"].strftime("%m-%d %H:%M")
                })
            progress.progress((i + 1) / len(stocks))

        if results:
            st.success(f"找到 {len(results)} 檔")
            st.dataframe(pd.DataFrame(results), use_container_width=True, hide_index=True)
        else:
            st.warning("本次沒有找到符合條件的股票")