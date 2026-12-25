"""
Daily RSI Scanner (F&O stocks only) - finds NSE F&O stocks with RSI(14) below a
threshold on the 1-day chart. The F&O list is pulled live from NSE (fo_mktlots.csv).

Run:
    pip install -r requirements.txt
    streamlit run daily_rsi_scanner_app.py
"""
import csv
import io

import pandas as pd
import requests
import streamlit as st
import yfinance as yf

st.set_page_config(page_title="F&O Daily RSI Scanner", page_icon="📉", layout="wide")

FO_URL = "https://nsearchives.nseindia.com/content/fo/fo_mktlots.csv"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept": "text/csv,*/*",
}
INDEX_SYMBOLS = {"NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50"}


def parse_fo_csv(text: str) -> dict[str, int | None]:
    """Parse NSE's fo_mktlots.csv (or a plain symbol list) into {symbol: lot_size}."""
    out: dict[str, int | None] = {}
    for row in csv.reader(io.StringIO(text)):
        row = [c.strip() for c in row]
        if len(row) >= 2 and row[1]:
            sym = row[1].upper()
            lot = next((int(c) for c in row[2:] if c.isdigit()), None)
        elif len(row) == 1 and row[0]:
            sym, lot = row[0].upper(), None
        else:
            continue
        if sym in {"SYMBOL", "UNDERLYING"} or sym in INDEX_SYMBOLS:
            continue
        out[sym.replace(".NS", "")] = lot
    return out


@st.cache_data(ttl=12 * 3600, show_spinner=False)
def fetch_fo_list() -> dict[str, int | None]:
    r = requests.get(FO_URL, headers=HEADERS, timeout=20)
    r.raise_for_status()
    stocks = parse_fo_csv(r.text)
    if len(stocks) < 50:
        raise ValueError("NSE returned an unexpected file")
    return stocks


def wilder_rsi(close: pd.Series, period: int = 14) -> pd.Series:
    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    return 100 - 100 / (1 + gain / loss)


def get_close(data: pd.DataFrame, ticker: str) -> pd.Series:
    if isinstance(data.columns, pd.MultiIndex):
        return data[ticker]["Close"].dropna()
    return data["Close"].dropna()


def scan(stocks: dict[str, int | None], threshold: float, period: int, progress) -> pd.DataFrame:
    symbols = list(stocks)
    rows, batch = [], 40
    for i in range(0, len(symbols), batch):
        chunk = [f"{s}.NS" for s in symbols[i : i + batch]]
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
                    close = get_close(data, t)
                    if len(close) < period + 2:
                        continue
                    rsi = wilder_rsi(close, period)
                    last = rsi.iloc[-1]
                    if pd.notna(last) and last < threshold:
                        sym = t.replace(".NS", "")
                        rows.append({
                            "Symbol": sym,
                            "RSI": round(float(last), 2),
                            "Prev RSI": round(float(rsi.iloc[-2]), 2),
                            "Close": round(float(close.iloc[-1]), 2),
                            "1D %": round(float(close.pct_change().iloc[-1] * 100), 2),
                            "Lot Size": stocks.get(sym),
                            "Date": close.index[-1].strftime("%Y-%m-%d"),
                        })
                except Exception:
                    continue
        done = min(i + batch, len(symbols))
        progress.progress(done / len(symbols), text=f"Scanned {done}/{len(symbols)}")
    df = pd.DataFrame(rows)
    return df.sort_values("RSI").reset_index(drop=True) if not df.empty else df


st.title("📉 F&O Daily RSI Scanner")
st.caption("NSE F&O stocks with RSI below your threshold on the 1-day chart (Wilder's RSI, latest daily close).")

with st.sidebar:
    threshold = st.number_input("RSI below", 1.0, 100.0, 40.0, 1.0)
    period = st.number_input("RSI period", 2, 50, 14)
    st.markdown("**If the NSE list fails to load**")
    uploaded = st.file_uploader("Upload fo_mktlots.csv or a symbol list", type=["csv", "txt"])
    pasted = st.text_area("...or paste symbols (comma or new line)", "")
    run = st.button("Scan", type="primary", use_container_width=True)

if run:
    stocks: dict[str, int | None] = {}
    if uploaded is not None:
        stocks = parse_fo_csv(uploaded.getvalue().decode("utf-8", errors="ignore"))
    elif pasted.strip():
        stocks = parse_fo_csv(pasted.replace(",", "\n"))
    else:
        try:
            stocks = fetch_fo_list()
        except Exception as e:
            st.error(
                "Could not load the F&O list from NSE (it sometimes blocks cloud servers). "
                "Download fo_mktlots.csv from NSE and upload it in the sidebar, or paste symbols."
            )
            st.caption(f"Details: {e}")
            st.stop()

    if not stocks:
        st.warning("No symbols found in the file or text you provided.")
        st.stop()

    bar = st.progress(0.0, text="Starting...")
    result = scan(stocks, threshold, int(period), bar)
    bar.empty()

    if result.empty:
        st.info(f"None of the {len(stocks)} F&O stocks have daily RSI below {threshold:g}.")
    else:
        st.success(f"{len(result)} of {len(stocks)} F&O stocks have daily RSI below {threshold:g}")
        st.dataframe(result, use_container_width=True, hide_index=True)
        buf = io.BytesIO()
        result.to_excel(buf, index=False)
        st.download_button(
            "Download Excel", buf.getvalue(),
            file_name=f"fno_daily_rsi_below_{threshold:g}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
else:
    st.info("Tap **Scan** in the sidebar to check all current F&O stocks.")
