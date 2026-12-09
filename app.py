import streamlit as st
import requests
import pandas as pd
import time

st.set_page_config(page_title="台股 3H 強勢篩選", layout="wide")
st.title("台股 3H K線 強勢篩選（上市+上櫃）")

mode = st.selectbox(
    "篩選條件",
    [
        "最新2根陽線 + 成交量放大",
        "最新3根陽線 + 成交量放大",
        "最新3根陽線 + 突破高點",
        "最新3根陽線 + 成交量放大 + 突破高點",
        "最新2根連續陽線",
        "最新3根連續陽線",
        "最新5根連續陽線",
        "最近8根中連續3根陽線",
        "最近6根中有4根以上陽線",
        "3H 三連紅吞 + 突破區間整理",  # 新增
        "以上任一條件"
    ]
)

MAX_STOCKS = st.slider("掃描數量", 50, 500, 300)
force_codes = st.text_input("強制加入的股票代號（逗號分隔）", "5490,8099")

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
    return row["close"] > row["open"]

def check_conditions(df3h, mode):
    if df3h is None or len(df3h) < 8:
        return False, ""
    
    reasons = []

    # ===== 原本的條件 =====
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
    if len(df3h) >= 6:
        r = df3h.tail(6)
        yang_count = sum(is_yang(r.iloc[i]) for i in range(6))
        if yang_count >= 4:
            reasons.append(f"6根中{yang_count}根陽線")

    # 成交量放大（最新一根 > 前一根）
    vol_up = False
    if len(df3h) >= 2:
        if df3h.iloc[-1]["volume"] > df3h.iloc[-2]["volume"]:
            vol_up = True
            reasons.append("成交量放大")

    # 突破近期高點（最新收盤 > 前5根最高）
    break_high = False
    if len(df3h) >= 6:
        recent_high = df3h.iloc[-6:-1]["high"].max()
        if df3h.iloc[-1]["close"] > recent_high:
            break_high = True
            reasons.append("突破高點")

    # ===== 新增：3H 三連紅吞 + 突破區間整理 =====
    hong_tun_break = False
    if len(df3h) >= 13:
        last3 = df3h.tail(3).reset_index(drop=True)
        
        # 1. 三根都是陽線
        all_yang = all(is_yang(last3.iloc[i]) for i in range(3))
        
        # 2. 收盤價連續墊高
        rising_close = (last3.iloc[1]["close"] > last3.iloc[0]["close"] and 
                        last3.iloc[2]["close"] > last3.iloc[1]["close"])
        
        # 3. 紅吞特性：第3根實體吞沒第2根實體（較嚴格）
        body2_low = min(last3.iloc[1]["open"], last3.iloc[1]["close"])
        body2_high = max(last3.iloc[1]["open"], last3.iloc[1]["close"])
        body3_low = min(last3.iloc[2]["open"], last3.iloc[2]["close"])
        body3_high = max(last3.iloc[2]["open"], last3.iloc[2]["close"])
        engulf = body3_low <= body2_low and body3_high >= body2_high
        
        # 4. 突破區間整理：最新收盤 > 前12根的最高價
        prev_high = df3h.iloc[-13:-3]["high"].max()
        breakout = last3.iloc[2]["close"] > prev_high
        
        # 5. 量能放大（最新一根 > 前10根平均的1.5倍）
        avg_vol = df3h.iloc[-13:-3]["volume"].mean()
        vol_expand = last3.iloc[2]["volume"] > avg_vol * 1.5 if avg_vol > 0 else False
        
        if all_yang and rising_close and engulf and breakout and vol_expand:
            hong_tun_break = True
            reasons.append("3H三連紅吞+突破整理")

    if not reasons:
        return False, ""

    # 依模式回傳
    if mode == "最新2根陽線 + 成交量放大":
        hit = "最新2根連續陽線" in reasons and vol_up
        return hit, "最新2根 + 量增" if hit else ""
    elif mode == "最新3根陽線 + 成交量放大":
        hit = "最新3根連續陽線" in reasons and vol_up
        return hit, "最新3根 + 量增" if hit else ""
    elif mode == "最新3根陽線 + 突破高點":
        hit = "最新3根連續陽線" in reasons and break_high
        return hit, "最新3根 + 突破" if hit else ""
    elif mode == "最新3根陽線 + 成交量放大 + 突破高點":
        hit = "最新3根連續陽線" in reasons and vol_up and break_high
        return hit, "最新3根 + 量增 + 突破" if hit else ""
    elif mode == "最新2根連續陽線":
        return "最新2根連續陽線" in reasons, "最新2根連續陽線"
    elif mode == "最新3根連續陽線":
        return "最新3根連續陽線" in reasons, "最新3根連續陽線"
    elif mode == "最新5根連續陽線":
        return "最新5根連續陽線" in reasons, "最新5根連續陽線"
    elif mode == "最近8根中連續3根陽線":
        return "最近8根中連續3根陽線" in reasons, "最近8根中連續3根陽線"
    elif mode == "最近6根中有4根以上陽線":
        return any("6根中" in r for r in reasons), next((r for r in reasons if "6根中" in r), "")
    elif mode == "3H 三連紅吞 + 突破區間整理":
        return hong_tun_break, "3H三連紅吞+突破整理" if hong_tun_break else ""
    else:  # 以上任一條件
        return True, " + ".join(reasons)

if st.button("開始掃描", type="primary"):
    with st.spinner("準備中..."):
        all_stocks = get_all_stocks()
        if all_stocks.empty:
            st.error("無法取得股票清單")
            st.stop()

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
                vol = int(last["volume"]) if pd.notna(last["volume"]) else 0
                results.append({
                    "代號": row.Code,
                    "名稱": row.Name,
                    "市場": row.Market,
                    "最新收盤": round(last["close"], 2),
                    "成交量": f"{vol:,}",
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