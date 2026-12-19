"""
Daily RSI Scanner - finds stocks with RSI(14) below a threshold on the 1-day chart.

Run:
    pip install streamlit yfinance pandas openpyxl lxml requests
    streamlit run daily_rsi_scanner_app.py
"""
import io
import requests
import pandas as pd
import streamlit as st
import yfinance as yf

st.set_page_config(page_title="Daily RSI Scanner", page_icon="📉", layout="wide")

NIFTY_CSV = {
    "Nifty 50": "ind_nifty50list.csv",
    "Nifty Next 50": "ind_niftynext50list.csv",
    "Nifty 100": "ind_nifty100list.csv",
    "Nifty 200": "ind_nifty200list.csv",
    "Nifty 500": "ind_nifty500list.csv",
    "Nifty Bank": "ind_niftybanklist.csv",
    "Nifty IT": "ind_niftyitlist.csv",
}
US_INDICES = ["S&P 500", "Nasdaq 100", "Dow Jones"]
HEADERS = {"User-Agent": "Mozilla/5.0"}


@st.cache_data(ttl=86400, show_spinner=False)
def get_tickers(universe: str) -> list[str]:
    if universe in NIFTY_CSV:
        url = f"https://nsearchives.nseindia.com/content/indices/{NIFTY_CSV[universe]}"
        r = requests.get(url, headers=HEADERS, timeout=20)
        r.raise_for_status()
        df = pd.read_csv(io.StringIO(r.text))
        return [f"{s}.NS" for s in df["Symbol"].dropna().astype(str)]

    urls = {
        "S&P 500": ("https://en.wikipedia.org/wiki/List_of_S%26P_500_companies", "Symbol"),
        "Nasdaq 100": ("https://en.wikipedia.org/wiki/Nasdaq-100", "Ticker"),
        "Dow Jones": ("https://en.wikipedia.org/wiki/Dow_Jones_Industrial_Average", "Symbol"),
    }
    url, col = urls[universe]
    html = requests.get(url, headers=HEADERS, timeout=20).text
    for t in pd.read_html(io.StringIO(html)):
        if col in t.columns:
            return [s.replace(".", "-") for s in t[col].dropna().astype(str)]
    return []


def wilder_rsi(close: pd.Series, period: int = 14) -> pd.Series:
    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    rs = gain / loss
    return 100 - 100 / (1 + rs)


def scan(tickers: list[str], threshold: float, period: int, progress) -> pd.DataFrame:
    rows, batch = [], 50
    for i in range(0, len(tickers), batch):
        chunk = tickers[i : i + batch]
        try:
            data = yf.download(
                chunk, period="6mo", interval="1d", auto_adjust=True,
                group_by="ticker", progress=False, threads=True,
            )
        except Exception:
            data = None
        if data is not None and not data.empty:
            for t in chunk:
                try:
                    close = (data[t]["Close"] if len(chunk) > 1 else data["Close"]).dropna()
                    if len(close) < period + 2:
                        continue
                    rsi = wilder_rsi(close, period)
                    last = rsi.iloc[-1]
                    if pd.notna(last) and last < threshold:
                        rows.append({
                            "Symbol": t.replace(".NS", ""),
                            "RSI": round(float(last), 2),
                            "Prev RSI": round(float(rsi.iloc[-2]), 2),
                            "Close": round(float(close.iloc[-1]), 2),
                            "1D %": round(float(close.pct_change().iloc[-1] * 100), 2),
                            "Date": close.index[-1].strftime("%Y-%m-%d"),
                        })
                except Exception:
                    continue
        progress.progress(min((i + batch) / len(tickers), 1.0), text=f"Scanned {min(i + batch, len(tickers))}/{len(tickers)}")
    df = pd.DataFrame(rows)
    return df.sort_values("RSI").reset_index(drop=True) if not df.empty else df


st.title("📉 Daily RSI Scanner")
st.caption("Finds stocks whose RSI is below your threshold on the 1-day chart (Wilder's RSI, using the latest daily close).")

with st.sidebar:
    universe = st.selectbox("Universe", list(NIFTY_CSV) + US_INDICES + ["Custom list"])
    threshold = st.number_input("RSI below", 1.0, 100.0, 40.0, 1.0)
    period = st.number_input("RSI period", 2, 50, 14)
    custom = ""
    if universe == "Custom list":
        custom = st.text_area("Tickers (comma separated)", "RELIANCE.NS, TCS.NS, AAPL")
    run = st.button("Scan", type="primary", use_container_width=True)

if run:
    try:
        tickers = [t.strip().upper() for t in custom.split(",") if t.strip()] if universe == "Custom list" else get_tickers(universe)
    except Exception as e:
        st.error(f"Could not load the ticker list: {e}")
        st.stop()
    if not tickers:
        st.warning("No tickers found.")
        st.stop()

    bar = st.progress(0.0, text="Starting...")
    result = scan(tickers, threshold, int(period), bar)
    bar.empty()

    if result.empty:
        st.info(f"No stocks in {universe} with daily RSI below {threshold:g}.")
    else:
        st.success(f"{len(result)} of {len(tickers)} stocks have daily RSI below {threshold:g}")
        st.dataframe(result, use_container_width=True, hide_index=True)
        buf = io.BytesIO()
        result.to_excel(buf, index=False)
        st.download_button(
            "Download Excel", buf.getvalue(),
            file_name=f"daily_rsi_below_{threshold:g}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
else:
    st.info("Pick a universe in the sidebar and tap **Scan**.")
