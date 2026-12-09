import streamlit as st
import requests
import pandas as pd
import time
from datetime import datetime

st.set_page_config(page_title="台股 3H 強勢篩選", layout="wide")
st.title("台股 3H K線 強勢篩選（上市+上櫃）")

mode = st.selectbox(
    "篩選條件",
    [
        "連續 3 根 3H 陽線（收盤墊高）",
        "連續 5 根 3H 陽線（收盤墊高）",
        "最近 6 根中有 4 根以上陽線",
        "以上任一條件"
    ]
)

MAX_STOCKS = st.slider("掃描數量", 50, 200, 80)
force_codes = st.text_input("強制加入的股票代號（用逗號分隔，例如 5490,8099）", "5490,8099")

SLEEP_SEC = 0.6
HEADERS = {"User-Agent": "Mozilla/5.0"}

@st.cache_data(ttl=3600)
def get_all_stocks():
    stocks = []
    # 上市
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

    # 上櫃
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
    df = pd.DataFrame(stocks).drop_duplicates(subset=["Code"])
    return df.sort_values("Volume", ascending=False)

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

def check_conditions(df3h, mode):
    if df3h is None or len(df3h) < 6:
        return False, ""
    reasons = []

    def is_yang(row):
        return row["close"] > row["open"]

    # 連續 3 根陽線 + 收盤墊高
    if len(df3h) >= 3:
        r = df3h.tail(3)
        if all(is_yang(r.iloc[i]) for i in range(3)):
            if r.iloc[1]["close"] > r.iloc[0]["close"] and r.iloc[2]["close"] > r.iloc[1]["close"]:
                reasons.append("連續3根陽線")

    # 連續 5 根陽線 + 收盤墊高
    if len(df3h) >= 5:
        r = df3h.tail(5)
        if all(is_yang(r.iloc[i]) for i in range(5)):
            rising = all(r.iloc[i+1]["close"] > r.iloc[i]["close"] for i in range(4))
            if rising:
                reasons.append("連續5根陽線")

    # 最近 6 根中有 4 根以上陽線
    if len(df3h) >= 6:
        r = df3h.tail(6)
        yang_count = sum(1 for i in range(6) if is_yang(r.iloc[i]))
        if yang_count >= 4:
            reasons.append(f"6根中{yang_count}根陽線")

    if not reasons:
        return False, ""

    if mode == "連續 3 根 3H 陽線（收盤墊高）":
        return "連續3根陽線" in reasons, "連續3根陽線"
    elif mode == "連續 5 根 3H 陽線（收盤墊高）":
        return "連續5根陽線" in reasons, "連續5根陽線"
    elif mode == "最近 6 根中有 4 根以上陽線":
        return any("6根中" in r for r in reasons), reasons[-1] if reasons else ""
    else:  # 以上任一
        return True, " + ".join(reasons)

if st.button("開始掃描", type="primary"):
    with st.spinner("準備股票清單..."):
        all_stocks = get_all_stocks()
        if all_stocks.empty:
            st.error("無法取得股票清單")
            st.stop()

        # 強制加入指定股票
        force_list = [c.strip() for c in force_codes.split(",") if c.strip()]
        force_df = all_stocks[all_stocks["Code"].isin(force_list)]
        top_df = all_stocks.head(MAX_STOCKS)
        stocks = pd.concat([force_df, top_df]).drop_duplicates(subset=["Code"])

        results = []
        progress = st.progress(0)
        status = st.empty()

        for i, row in enumerate(stocks.itertuples()):
            status.text(f"{i+1}/{len(stocks)}  {row.Code} {row.Name} ({row.Market})")
            df1h = fetch_1h(row.Symbol)
            time.sleep(SLEEP_SEC)
            df3h = to_3h(df1h)
            hit, reason = check_conditions(df3h, mode)
            if hit:
                last = df3h.iloc[-1]
                results.append({
                    "代號": row.Code,
                    "名稱": row.Name,
                    "市場": row.Market,
                    "最新收盤": round(last["close"], 2),
                    "符合條件": reason,
                    "時間": last["time"].strftime("%m-%d %H:%M")
                })
            progress.progress((i + 1) / len(stocks))

        status.empty()
        if results:
            st.success(f"找到 {len(results)} 檔")
            st.dataframe(pd.DataFrame(results), use_container_width=True, hide_index=True)
        else:
            st.warning("沒有找到符合條件的股票")