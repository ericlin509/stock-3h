import streamlit as st
import requests
import pandas as pd
import time

st.set_page_config(page_title="台股 3H 強勢篩選", layout="wide")
st.title("台股 3H K線 強勢篩選（上市+上櫃）")

mode = st.selectbox(
    "篩選條件",
    [
        # === 第一優先：主力抓起漲 ===
        "最新3根陽線 + 成交量放大",
        "最新3根陽線 + 突破高點",
        
        # === 第二優先：輔助 ===
        "最新3根陽線 + 成交量放大 + 突破高點",
        "最新2根陽線 + 成交量放大",
        
        # === 第三優先：強勢股雷達 ===
        "最近6根中有4根以上陽線",
        "以上任一條件",
        
        # === 其他補充 ===
        "最新2根連續陽線",
        "最新3根連續陽線",
        "最新5根連續陽線",
        "最近8根中連續3根陽線",
        "3H 三連紅吞 + 突破區間整理",
    ]
)

MAX_STOCKS = st.slider("掃描數量", 50, 500, 300)
force_codes = st.text_input("強制加入的股票代號（逗號分隔）", "3564,6590")

SLEEP_SEC = 0.6
HEADERS = {"User-Agent": "Mozilla/5.0"}

@st.cache_data(ttl=3600)
def get_all_stocks():
    stocks = []
    try:
        r = requests.get("https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL", headers=HEADERS, timeout=15)
        df = pd.DataFrame(r.json())
        df = df[df["Code"].str.match(r"^\d{4}$")].copy()
        for _, row in df.iterrows():
            stocks.append({
                "Code": row["Code"],
                "Name": row["Name"],
                "Symbol": row["Code"] + ".TW",
                "Market": "上市",
                "Volume": pd.to_numeric(row.get("TradeVolume", 0), errors="coerce")
            })
    except:
        pass

    try:
        r = requests.get("https://www.tpex.org.tw/openapi/v1/tpex_mainboard_daily_close_quotes", headers=HEADERS, timeout=15)
        for item in r.json():
            code = str(item.get("SecuritiesCompanyCode", "")).strip()
            name = str(item.get("CompanyName", "")).strip()
            if code.isdigit() and len(code) == 4:
                stocks.append({
                    "Code": code,
                    "Name": name,
                    "Symbol": code + ".TWO",
                    "Market": "上櫃",
                    "Volume": pd.to_numeric(item.get("TradingShares", 0), errors="coerce")
                })
    except:
        pass

    if not stocks:
        return pd.DataFrame()
    return pd.DataFrame(stocks).drop_duplicates(subset=["Code"]).sort_values("Volume", ascending=False)

def fetch_1h(symbol):
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
    params = {"interval": "1h", "range": "15d"}
    try:
        r = requests.get(url, params=params, headers=HEADERS, timeout=10)
        data = r.json()
        result = data["chart"]["result"][0]
        ts = result["timestamp"]
        q = result["indicators"]["quote"][0]
        return pd.DataFrame({
            "time": pd.to_datetime(ts, unit="s").tz_localize("UTC").tz_convert("Asia/Taipei"),
            "open": q["open"], "high": q["high"], "low": q["low"],
            "close": q["close"], "volume": q["volume"]
        }).dropna()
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

def is_yang(row):
    return row["close"] >= row["open"]   # 平盤也算陽線

def check_conditions(df3h, mode):
    if df3h is None or len(df3h) < 8:
        return False, ""
    
    reasons = []

    # 最新2根連續陽線
    if len(df3h) >= 2:
        r = df3h.tail(2)
        if all(is_yang(r.iloc[i]) for i in range(2)) and r.iloc[1]["close"] > r.iloc[0]["close"]:
            reasons.append("最新2根連續陽線")

    # 最新3根連續陽線
    if len(df3h) >= 3:
        r = df3h.tail(3)
        if all(is_yang(r.iloc[i]) for i in range(3)):
            if r.iloc[1]["close"] > r.iloc[0]["close"] and r.iloc[2]["close"] > r.iloc[1]["close"]:
                reasons.append("最新3根連續陽線")

    # 最新5根連續陽線
    if len(df3h) >= 5:
        r = df3h.tail(5)
        if all(is_yang(r.iloc[i]) for i in range(5)):
            if all(r.iloc[i+1]["close"] > r.iloc[i]["close"] for i in range(4)):
                reasons.append("最新5根連續陽線")

    # 最近8根中連續3根陽線
    if len(df3h) >= 8:
        r = df3h.tail(8).reset_index(drop=True)
        for i in range(len(r)-2):
            if all(is_yang(r.iloc[i+j]) for j in range(3)):
                reasons.append("最近8根中連續3根陽線")
                break

    # 最近6根中4根以上陽線