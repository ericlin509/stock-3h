import streamlit as st
import requests
import pandas as pd
import time
from datetime import datetime
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils.dataframe import dataframe_to_rows
import io

st.set_page_config(page_title="台股 3H 連續三紅吞", layout="wide")
st.title("台股 3H K線 連續三個紅吞篩選")
st.caption("每次開啟都會重新掃描最新資料")

MAX_STOCKS = st.slider("掃描股票數量（建議 30~80）", 20, 100, 50)
SLEEP_SEC = 1.0

HEADERS = {"User-Agent": "Mozilla/5.0"}

@st.cache_data(ttl=3600)
def get_stock_list():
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

def check_three(df3h):
    if df3h is None or len(df3h) < 6:
        return False, 0
    df = df3h.tail(12).reset_index(drop=True)
    cnt = 0
    for i in range(1, len(df)):
        if is_engulfing(df.iloc[i-1], df.iloc[i]):
            cnt += 1
            if cnt >= 3:
                return True, cnt
        else:
            cnt = 0
    return False, cnt

if st.button("開始掃描", type="primary"):
    with st.spinner("正在掃描中，請稍候..."):
        stocks = get_stock_list().head(MAX_STOCKS)
        results = []
        progress = st.progress(0)
        for i, row in enumerate(stocks.itertuples()):
            df1h = fetch_1h(row.Symbol)
            time.sleep(SLEEP_SEC)
            df3h = to_3h(df1h)
            found, n = check_three(df3h)
            if found:
                last = df3h.iloc[-1]
                results.append({
                    "代號": row.Code,
                    "名稱": row.Name,
                    "最新3H收盤": round(last["close"], 2),
                    "連續次數": n,
                    "時間": last["time"].strftime("%m-%d %H:%M")
                })
            progress.progress((i + 1) / len(stocks))
        
        if results:
            st.success(f"找到 {len(results)} 檔符合連續三紅吞")
            st.dataframe(pd.DataFrame(results), use_container_width=True)
        else:
            st.warning("本次掃描沒有找到符合條件的股票")