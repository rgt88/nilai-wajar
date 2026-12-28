#!/usr/bin/env python3
"""
Nilai Wajar: data pipeline for Indonesian (.JK) stocks.

    Yahoo Finance (yfinance)  ->  data/cache.json   raw numbers, last good copy
                              ->  data/stocks.json  valuations + scores for the app
                              ->  data/meta.json    last update time, failures, assumptions
    manual_data.json (checked by manual_data.py)    ->  figures Yahoo does not have
    data/history.json                               price and fair value of every trading day

Modes
    --mode full     Re-download prices AND financial statements for every ticker.
    --mode prices   Re-download prices only, then recompute (light; for intraday).
    --mode auto     Download only tickers that are not in the cache yet, then recompute.
                    Used after you edit tickers.json or the assumptions.

A ticker that fails keeps its last good numbers and is flagged "stale". The site is
never overwritten with an empty data set.

File layout
    1. Settings            4. Derived metrics      7. Snowflake scores
    2. Small helpers       5. Valuation engine     8. Assembling the output
    3. Yahoo download      6. Quality ratings      9. Command line
"""

from __future__ import annotations

import argparse
import json
import math
import os
import random
import re
import statistics as st
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import manual_data as manual
import cash_test
import decision
import divergence
import signals

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
TICKERS_FILE = ROOT / "tickers.json"
CACHE_FILE = DATA / "cache.json"
LONG_DIR = DATA / "long"           # one file per stock for its page; rebuilt on every run, not committed
HISTORY_FILE = DATA / "history.json"
WIB = timezone(timedelta(hours=7), "WIB")

# =====================================================================
# 1. SETTINGS
# =====================================================================
# Every value here can be overridden in the "assumptions" block of tickers.json.
DEFAULT_ASSUMPTIONS = {
    # Cost of equity = (risk_free_rate - sovereign_default_spread) + beta * equity_risk_premium
    # The default spread is taken out because the Indonesian premium already contains it.
    "risk_free_rate": 0.081,            # Indonesia 10-year government bond yield
    "sovereign_default_spread": 0.016,  # Damodaran-style spread for a Baa2 sovereign
    "equity_risk_premium": 0.067,       # Total equity risk premium for a Baa2 sovereign
    "beta_floor": 0.80,                 # Thin trading makes many IDX betas look near zero
    "beta_cap": 1.60,
    "corporate_tax_rate": 0.22,
    "debt_spread": 0.02,                # Corporate borrowing cost above the 10-year yield
    "terminal_growth": 0.04,            # Long-run nominal growth, non-financial companies
    "bank_terminal_growth": 0.065,      # Long-run nominal growth, banks
    "cyclical_growth": 0.03,            # Long-run nominal growth, commodity producers
    "max_stage1_growth": 0.12,          # Ceiling on DCF growth in years 1-5
    "property_nav_discount": 0.55,      # Typical IDX developer discount to RNAV
    "property_revaluation": 0.30,       # Uplift of land bank / property above book cost
    "holding_discount": 0.30,           # Discount on associates in the SOTP proxy
    "star_uncertainty_adjustment": True,
}

MODELS = {
    "bank": "Banks & financials",
    "property": "Property",
    "cyclical": "Mining & energy",
    "tech": "Tech & telco",
    "consumer": "Consumer & industrial",
}

# Through-the-cycle multiples. The first keyword found in the Yahoo industry wins.
EV_EBITDA_ANCHORS = [
    ("coal", 4.0), ("oil", 4.5), ("gold", 7.5), ("nickel", 6.5), ("metal", 6.5),
    ("copper", 6.5), ("aluminum", 6.0), ("steel", 6.0), ("chemical", 7.0), ("paper", 6.0),
    ("telecom", 5.5), ("broadcast", 7.0), ("entertainment", 7.0),
    ("electronics & computer distribution", 6.0), ("information technology services", 8.0),
    ("software", 12.0), ("internet", 12.0),
]
PE_ANCHORS = [
    ("coal", 6.5), ("oil", 7.0), ("gold", 13.0), ("metal", 11.0), ("nickel", 11.0),
    ("real estate", 8.0),
    ("tobacco", 10.0), ("household", 18.0), ("packaged", 15.0), ("beverage", 16.0),
    ("farm", 10.0), ("drug", 18.0), ("pharma", 18.0), ("medical", 20.0),
    ("auto", 8.0), ("conglomerate", 8.0), ("retail", 14.0), ("department", 12.0),
    ("building", 12.0), ("telecom", 13.0), ("utilities", 9.0), ("infrastructure operations", 10.0), ("computer distribution", 9.0),
]
MODEL_DEFAULT_EV_EBITDA = {"cyclical": 5.5, "tech": 8.0, "consumer": 8.0, "property": 8.0}
MODEL_DEFAULT_PE = {"cyclical": 8.0, "tech": 14.0, "consumer": 13.0, "property": 8.0, "bank": 10.0}


# =====================================================================
# 2. SMALL HELPERS
# =====================================================================
def log(msg):
    print(f"[{datetime.now(WIB):%H:%M:%S}] {msg}", flush=True)


def num(x):
    """Return a finite float, or None for anything else (NaN, inf, text, None)."""
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def div(a, b):
    """Safe division: None if an input is missing or the denominator is zero."""
    return a / b if a is not None and b not in (None, 0) else None


def pos(x):
    """x if it is a positive number, else None."""
    return x if x is not None and x > 0 else None


def clamp(x, lo, hi):
    return max(lo, min(hi, x))


def first(*values):
    """First value that is not None."""
    return next((v for v in values if v is not None), None)


def clean(values):
    return [v for v in values if v is not None]


def median(values, at_least=1):
    v = clean(values)
    return st.median(v) if len(v) >= at_least else None


def mean(values, at_least=1):
    v = clean(values)
    return sum(v) / len(v) if len(v) >= at_least else None


def variation(values):
    """Coefficient of variation (std dev / |mean|). None with fewer than 3 points."""
    v = clean(values)
    if len(v) < 3 or abs(sum(v)) < 1e-9:
        return None
    return st.pstdev(v) / abs(sum(v) / len(v))


def cagr(values):
    """Compound growth from the first to the last value; both must be positive."""
    v = clean(values)
    if len(v) < 2 or v[0] <= 0 or v[-1] <= 0:
        return None
    return (v[-1] / v[0]) ** (1 / (len(v) - 1)) - 1


def anchor(table, industry, default):
    text = (industry or "").lower()
    return next((value for key, value in table if key in text), default)


def localise(x):
    """English number text -> Indonesian (1,234.5 -> 1.234,5), through nested lists and dicts."""
    if isinstance(x, str):
        return re.sub(r"\d[\d.,]*\d", lambda n: n.group().translate(str.maketrans(".,", ",.")), x)
    if isinstance(x, list):
        return [localise(v) for v in x]
    if isinstance(x, dict):
        text = ("note", "reasons", "label", "detail", "reason", "worse", "better")  # free-text fields the app shows as they are
        return {k: localise(v) if k in text or isinstance(v, (dict, list)) else v for k, v in x.items()}
    return x


def json_safe(x):
    """Strip NaN/inf and shorten floats so the output is small and valid JSON."""
    if isinstance(x, dict):
        return {k: json_safe(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [json_safe(v) for v in x]
    if isinstance(x, bool) or x is None or isinstance(x, (str, int)):
        return x
    x = num(x)
    if x is None:
        return None
    if abs(x) >= 1e6:
        return round(x)
    return round(x, 2 if abs(x) >= 100 else 5)


def write_json(path, obj):
    """Write to a temp file first so a crash can never leave a half-written file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    text = json.dumps(json_safe(obj), ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def read_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default
    except ValueError as e:
        log(f"WARNING: {path.name} is not valid JSON ({e}); ignoring it")
        return default


def load_config():
    """Read tickers.json. A stock can be "BBCA", "BBCA.JK" or an object with options."""
    try:
        cfg = json.loads(TICKERS_FILE.read_text(encoding="utf-8"))
    except ValueError as e:
        sys.exit(f"tickers.json is not valid JSON: {e}")
    if isinstance(cfg, list):
        cfg = {"stocks": cfg}
    stocks, seen = [], set()
    for item in cfg.get("stocks", []):
        item = {"ticker": item} if isinstance(item, str) else dict(item)
        t = str(item.get("ticker", "")).strip().upper()
        t = t if t.endswith(".JK") else t + ".JK"
        if not re.fullmatch(r"[A-Z0-9-]{2,12}\.JK", t):
            log(f"WARNING: skipping invalid ticker {item!r}")
            continue
        if item.get("model") and item["model"] not in MODELS:
            log(f"WARNING: {t}: unknown model {item['model']!r}, using automatic detection")
            item.pop("model")
        if t not in seen:
            seen.add(t)
            item["ticker"] = t
            stocks.append(item)
    if not stocks:
        sys.exit("tickers.json contains no valid tickers")
    hsc = cfg.get("hsc") or {}
    for item in stocks:
        share = (hsc.get("holders_pct") or {}).get(item["ticker"].removesuffix(".JK"))
        if share:
            item["hsc"] = {"share": share, **{k: hsc.get(k) for k in ("as_of", "source", "url")}}
    return stocks, {**DEFAULT_ASSUMPTIONS, **cfg.get("assumptions", {})}


# =====================================================================
# 3. YAHOO DOWNLOAD
# =====================================================================
# Yahoo statement fields, most preferred first. Names are compared without spaces.
INCOME_FIELDS = {
    "revenue": ["TotalRevenue", "OperatingRevenue"],
    "gross_profit": ["GrossProfit"],
    "ebit": ["OperatingIncome", "TotalOperatingIncomeAsReported", "EBIT"],
    "ebitda": ["NormalizedEBITDA", "EBITDA"],
    "depreciation": ["ReconciledDepreciation", "DepreciationAndAmortizationInIncomeStatement"],
    "interest": ["InterestExpense", "InterestExpenseNonOperating"],
    "nii": ["NetInterestIncome"],
    "pretax": ["PretaxIncome"],
    "tax": ["TaxProvision"],
    "ni": ["NetIncomeCommonStockholders", "NetIncome"],
    "ni_total": ["NetIncomeIncludingNoncontrollingInterests"],
    "cost": ["CostOfRevenue", "ReconciledCostOfRevenue"],
}
BALANCE_FIELDS = {
    "equity": ["CommonStockEquity", "StockholdersEquity"],
    "equity_total": ["TotalEquityGrossMinorityInterest"],
    "minority": ["MinorityInterest"],
    "debt": ["TotalDebt"],
    "cash": ["CashCashEquivalentsAndShortTermInvestments", "CashAndCashEquivalents",
             "CashCashEquivalentsAndFederalFundsSold"],
    "assets": ["TotalAssets"],
    "liabilities": ["TotalLiabilitiesNetMinorityInterest"],
    "current_assets": ["CurrentAssets"],
    "current_liabilities": ["CurrentLiabilities"],
    "shares": ["OrdinarySharesNumber", "ShareIssued"],
    "inventory": ["Inventory"],
    "investment_property": ["InvestmentProperties"],
    "associates": ["LongTermEquityInvestment", "InvestmentsAndAdvances"],
    "receivables": ["AccountsReceivable"],
    "other_receivables": ["OtherReceivables"],
    "intangibles": ["GoodwillAndOtherIntangibleAssets"],
    "deferred_tax": ["NonCurrentDeferredTaxesAssets"],
}
CASHFLOW_FIELDS = {
    "ocf": ["OperatingCashFlow", "CashFlowFromContinuingOperatingActivities", "CashFlowsfromusedinOperatingActivitiesDirect"],
    "received": ["ReceiptsfromCustomers"],
    "tax_paid": ["TaxesRefundPaidDirect"],
    "interest_received": ["InterestReceivedDirect"],
    "interest_received_inv": ["InterestReceivedCfi"],
    "interest_cff": ["InterestPaidCff"],
    "capex": ["CapitalExpenditure"],
    "fcf": ["FreeCashFlow"],
    "dividends_paid": ["CommonStockDividendPaid", "CashDividendsPaid"],
}


SAVED = 2      # raise this when a field is added above: every stock is then downloaded once more


def is_rate_limit(e):
    return "RateLimit" in type(e).__name__ or "429" in str(e) or "Too Many" in str(e)


def with_retry(fn, label, attempts=4):
    """Run fn, backing off on errors. Yahoo rate-limits shared IPs such as GitHub's."""
    for i in range(1, attempts + 1):
        try:
            return fn()
        except Exception as e:  # yfinance raises many different exception types
            limited = is_rate_limit(e)
            if i == attempts:
                raise
            wait = (20 if limited else 3) * i + random.uniform(0, 3)
            log(f"  {label}: {type(e).__name__}, retry {i}/{attempts - 1} in {wait:.0f}s")
            time.sleep(wait)


def statement_to_dict(df, fields):
    """Convert a yfinance statement (rows = items, columns = dates) to {date: {field: value}}."""
    if df is None or getattr(df, "empty", True):
        return {}
    rows = {}
    for label in df.index:
        rows.setdefault(str(label).replace(" ", "").lower(), label)
    out = {}
    for col in df.columns:
        rec = {}
        for field, names in fields.items():
            for name in names:
                label = rows.get(name.lower())
                value = num(df.at[label, col]) if label is not None else None
                if value is not None:
                    rec[field] = value
                    break
        if rec:
            out[str(col)[:10]] = rec
    return out


def weekly_returns(closes):
    """{date: return} from a {date: close} mapping."""
    dates = sorted(closes)
    return {d1: closes[d1] / closes[d0] - 1
            for d0, d1 in zip(dates, dates[1:]) if closes[d0]}


def to_weekly(series):
    """Daily pandas Series -> {friday: last close of that week}."""
    s = series.dropna()
    if s.empty:
        return {}
    s.index = s.index.tz_localize(None) if getattr(s.index, "tz", None) else s.index
    w = s.resample("W-FRI").last().dropna()
    return {d.strftime("%Y-%m-%d"): float(v) for d, v in w.items()}


def risk_stats(weekly, index_weekly):
    """Beta against the IHSG and annualised volatility, from up to 3 years of weekly returns."""
    r = weekly_returns(weekly)
    dates = sorted(r)[-156:]
    vol = st.pstdev([r[d] for d in dates]) * math.sqrt(52) if len(dates) >= 26 else None
    m = weekly_returns(index_weekly)
    common = [d for d in dates if d in m]
    beta = None
    if len(common) >= 52:
        x, y = [m[d] for d in common], [r[d] for d in common]
        mx, my = sum(x) / len(x), sum(y) / len(y)
        var = sum((a - mx) ** 2 for a in x)
        if var > 0:
            beta = sum((a - mx) * (b - my) for a, b in zip(x, y)) / var
    return {"beta_raw": beta, "volatility": vol}


def fetch_market(yf):
    """IHSG weekly closes (for beta), and the USD/IDR rate now and per week (for USD reporters)."""
    index_weekly, fx, fx_weekly = {}, None, {}
    try:
        h = with_retry(lambda: yf.Ticker("^JKSE").history(period="5y", auto_adjust=False), "IHSG")
        index_weekly = to_weekly(h["Close"])
    except Exception as e:
        log(f"WARNING: IHSG history unavailable ({e}); using Yahoo or neutral betas")
    try:
        h = with_retry(lambda: yf.Ticker("IDR=X").history(period="10y"), "USD/IDR")
        fx = num(h["Close"].dropna().iloc[-1])
        fx_weekly = {d: round(v, 1) for d, v in to_weekly(h["Close"]).items() if v > 1000}
    except Exception as e:
        log(f"WARNING: USD/IDR unavailable ({e}); using the cached rate")
    return index_weekly, fx, fx_weekly


def fetch_ticker(yf, ticker, index_weekly):
    """Download everything for one ticker. Raises if the essentials are missing."""
    t = yf.Ticker(ticker)

    def price_history():
        h = t.history(period="10y", interval="1d", auto_adjust=False, actions=True)
        if h is None or h.empty or h["Close"].dropna().empty:
            raise RuntimeError("no price history returned")
        return h

    # Ten years for the long chart and the divergence formula; everything else keeps using five.
    whole = with_retry(price_history, f"{ticker} prices")
    adjusted = whole["Adj Close"] if "Adj Close" in whole else whole["Close"]
    long = divergence.pack(to_weekly(whole["Close"]), to_weekly(adjusted))
    hist = whole[whole.index >= whole.index[-1] - timedelta(days=1826)]
    close = hist["Close"].dropna()

    def optional(fn, label):
        try:
            return with_retry(fn, f"{ticker} {label}", attempts=3)
        except Exception as e:
            log(f"  {ticker} {label}: unavailable ({type(e).__name__})")
            return None

    info = optional(lambda: t.get_info(), "profile") or {}
    income = statement_to_dict(optional(lambda: t.income_stmt, "income"), INCOME_FIELDS)
    balance = statement_to_dict(optional(lambda: t.balance_sheet, "balance"), BALANCE_FIELDS)
    cash = statement_to_dict(optional(lambda: t.cashflow, "cash flow"), CASHFLOW_FIELDS)
    quarter = statement_to_dict(optional(lambda: t.quarterly_balance_sheet, "quarter"), BALANCE_FIELDS)
    # The last 12 months from the statements, defined exactly like the yearly figures. Yahoo's profile has
    # 12-month figures too, but its EBITDA leaves out leases and its bank revenue is after provisions.
    twelve = optional(lambda: t.ttm_income_stmt, "12 months")
    trailing = {} if twelve is None else {"date": None}
    for d, rec in sorted(statement_to_dict(twelve, INCOME_FIELDS).items()):
        if rec.get("revenue") is not None or rec.get("ni") is not None:
            trailing = {"date": d, **rec}
    if not income or not balance:
        raise RuntimeError("no financial statements returned")

    annual = []
    for date in sorted(set(income) | set(balance) | set(cash)):
        rec = {"date": date, "year": int(date[:4]),
               **income.get(date, {}), **balance.get(date, {}), **cash.get(date, {})}
        # Yahoo often returns an almost empty 5th column; it would distort averages.
        if rec.get("ni") is not None and rec.get("equity") is not None:
            annual.append(rec)
    latest = next((quarter[d] | {"date": d} for d in sorted(quarter, reverse=True)
                   if quarter[d].get("equity") is not None), None)

    weekly = to_weekly(close)
    divs = hist.get("Dividends")
    splits = hist.get("Stock Splits")
    return {
        "ticker": ticker,
        "fetched_at": datetime.now(WIB).isoformat(timespec="seconds"),
        "name": first(info.get("longName"), info.get("shortName")),
        "sector": info.get("sector"),
        "industry": info.get("industry"),
        "fin_currency": first(info.get("financialCurrency"), info.get("currency")),
        "price": float(close.iloc[-1]),
        "prev_close": float(close.iloc[-2]) if len(close) > 1 else None,
        "price_date": str(close.index[-1])[:10],
        "volume": num(hist["Volume"].dropna().iloc[-1]),
        "shares": first(num(info.get("sharesOutstanding")), num(info.get("impliedSharesOutstanding"))),
        "market_cap_yahoo": num(info.get("marketCap")), "price_at_fetch": float(close.iloc[-1]),
        "forward_eps": num(info.get("forwardEps")),
        "quarter_earnings_growth": num(info.get("earningsQuarterlyGrowth")),
        "quarter_revenue_growth": num(info.get("revenueGrowth")),
        "ttm": {"revenue": num(info.get("totalRevenue")), "ni": num(info.get("netIncomeToCommon")),
                "ebitda": num(info.get("ebitda")), "ocf": num(info.get("operatingCashflow"))},
        "trailing": trailing, "saved": SAVED,
        "beta_yahoo": num(info.get("beta")),
        **risk_stats(weekly, index_weekly),
        "annual": annual[-5:],
        "latest": latest,
        "dividends": [[str(d)[:10], float(v)] for d, v in divs.items() if v > 0] if divs is not None else [],
        "splits": [[str(d)[:10], float(v)] for d, v in splits.items() if v > 0] if splits is not None else [],
        "weekly": weekly, "long": long,
    }


def merge_with_cache(new, old):
    """Fill gaps in a partly successful download with the last good values."""
    if not old:
        return new
    merged = dict(old)
    # Note when Yahoo quietly changes a past year, so a silent data error is visible.
    today, before = datetime.now(WIB).strftime("%Y-%m-%d"), {y["date"]: y for y in old.get("annual", [])}
    changes = [c for c in old.get("restated", []) if c[0] > f"{int(today[:4]) - 1}{today[4:]}"]
    for y in new["annual"]:
        for field in ("revenue", "ni", "equity"):
            a, b = before.get(y["date"], {}).get(field), y.get(field)
            if a and b is not None and abs(b / a - 1) > 0.10:
                changes.append([today, f"{y['year']} {'net income' if field == 'ni' else field}", b / a - 1])
    merged["restated"] = changes[-6:]
    # Yahoo drops the oldest year every spring. Keep every year ever seen, so the history grows.
    archive = {**(old.get("archive") or {}), **{str(y["year"]): y for y in old.get("annual", []) + new["annual"]}}
    for k, v in new.items():
        if isinstance(v, dict) and k == "ttm":
            merged[k] = {f: first(v.get(f), (old.get("ttm") or {}).get(f)) for f in v}
        elif k == "trailing" and not v.get("date") and (old.get(k) or {}).get("date"):
            continue        # an empty answer never replaces a known one
        elif v not in (None, [], {}):
            merged[k] = v
    merged["archive"] = {k: v for k, v in archive.items() if int(k) < min(y["year"] for y in merged["annual"])}
    return merged


def refresh_prices(yf, tickers, cache):
    """Light intraday update. Returns (tickers that need a full download, usd_idr)."""
    symbols = tickers + ["IDR=X"]
    df = with_retry(lambda: yf.download(symbols, period="7d", interval="1d", auto_adjust=False,
                                        group_by="ticker", progress=False, threads=False), "prices")
    if df is None or df.empty:
        raise RuntimeError("Yahoo returned no prices")

    def frame(sym):
        try:
            return df[sym].dropna(subset=["Close"])
        except KeyError:
            return None

    redo = []
    for t in tickers:
        h, raw = frame(t), cache.get(t)
        if raw is None or h is None or h.empty:
            redo.append(t)
            continue
        price = float(h["Close"].iloc[-1])
        # IDX daily limits are at most 35%, so a bigger gap means a split or rights issue.
        if not 0.55 < price / raw["price"] < 1.8:
            redo.append(t)
            continue
        raw["price"] = price
        raw["prev_close"] = float(h["Close"].iloc[-2]) if len(h) > 1 else raw["prev_close"]
        raw["price_date"] = str(h.index[-1])[:10]
        raw["volume"] = num(h["Volume"].iloc[-1])
        day = datetime.strptime(raw["price_date"], "%Y-%m-%d")
        friday = day + timedelta(days=(4 - day.weekday()) % 7)
        raw["weekly"][friday.strftime("%Y-%m-%d")] = price
        divergence.put_price(raw.get("long"), friday.strftime("%Y-%m-%d"), price)
        raw["price_stale"] = False
    fxh = frame("IDR=X")
    fx = float(fxh["Close"].iloc[-1]) if fxh is not None and not fxh.empty else None
    return redo, fx


# =====================================================================
# 4. DERIVED METRICS
# =====================================================================
def detect_model(sector, industry):
    """Map the Yahoo sector / industry to one of the five valuation models."""
    s, i = (sector or "").lower(), (industry or "").lower()
    if "financial" in s or "bank" in i or "insurance" in i:
        return "bank"
    if "real estate" in s or "real estate" in i:
        return "property"
    if "building material" in i or "packaging" in i:   # cement is a manufacturer, not a miner
        return "consumer"
    if "energy" in s or "basic materials" in s or "coal" in i or "mining" in i:
        return "cyclical"
    if "technology" in s or "communication" in s:
        return "tech"
    return "consumer"


# Multiples above these are left out of the history: they come from near-zero profits.
MULTIPLE_CAPS = {"pe": 100, "pb": 60, "ev_ebitda": 60, "ps": 100, "price": float("inf")}


def multiple_history(m, raw):
    """
    Weekly P/E, P/B, EV/EBITDA and price/sales since the first annual report Yahoo has, with their
    median, mean and standard deviation, and the share price each of those would imply today.
    "price" is the same for the share price alone, which knows nothing about the business.
    Sales count only the part that belongs to shareholders (by share of equity), so buying half of
    a company does not make the stock look twice as cheap.

    Every week uses the accounts investors could already read: a year's figures count from 90 days
    after the year end, and the latest quarter from 30 days after the quarter end.
    Returns (yardsticks, steps). The app rebuilds the weekly lines from the steps.
    """
    def own_sales(revenue, equity, equity_total, shares):
        return revenue * clamp(div(equity, pos(equity_total)) or 1, 0, 1) / shares if pos(revenue) else None

    def after(day, days):
        return (datetime.strptime(day[:10], "%Y-%m-%d") + timedelta(days=days)).strftime("%Y-%m-%d")

    steps = []
    for y in m["years"]:
        sh = y["adj_shares"]
        steps.append([after(y["date"], 90), y["ni"] / sh, y["equity"] / sh,
                      div(y.get("ebitda"), sh), (y["debt"] - y["cash"]) / sh,
                      own_sales(y.get("revenue"), y["equity"], y["equity_total"], sh)])
    sps = own_sales(m["revenue"], m["equity"], m["equity_total"], m["shares"])
    now = [m["eps"], m["bvps"], div(m["ebitda"], m["shares"]), m["net_debt"] / m["shares"], sps]
    quarter = (raw.get("latest") or {}).get("date")
    if quarter and quarter > m["years"][-1]["date"]:
        steps.append([min(after(quarter, 30), m["price_date"])] + now)
    else:
        steps[-1][1:] = now

    parent, bank = m["parent_share"], m["model"] == "bank"
    lines = {"pe": [], "pb": [], "ev_ebitda": [], "ps": [], "price": []}
    for week, close in sorted(raw["weekly"].items()):
        step = next((x for x in reversed(steps) if x[0] <= week), None)
        if not step:
            continue
        _, eps, bvps, ebitda, net_debt, sales = step
        lines["price"].append(close)
        lines["pe"].append(div(close, pos(eps)))
        lines["pb"].append(div(close, pos(bvps)))
        if not bank:
            lines["ev_ebitda"].append(div(close / parent + net_debt, pos(ebitda)))
            lines["ps"].append(div(close, pos(sales)))

    price_for = {
        "pe": lambda x: x * m["eps"] if pos(m["eps"]) else None,
        "pb": lambda x: x * m["bvps"] if pos(m["bvps"]) else None,
        "ev_ebitda": lambda x: group_equity_per_share(m, x * m["ebitda"]) if pos(m["ebitda"]) else None,
        "ps": lambda x: x * sps if pos(sps) else None,
        "price": lambda x: x,
    }
    today = {"pe": m["pe"], "pb": m["pb"], "ev_ebitda": m["ev_ebitda"], "ps": div(m["price"], pos(sps)), "price": m["price"]}
    out = {}
    for k, values in lines.items():
        good = [v for v in values if v is not None and 0 < v <= MULTIPLE_CAPS[k]]
        # Skip a yardstick with under a year of usable weeks, or with too many weeks left out.
        if not values or len(good) < max(52, 0.6 * len(values)):
            continue
        mu, sd, mid = sum(good) / len(good), st.pstdev(good), st.median(good)
        points = {"median": mid, "mean": mu, "minus1": mu - sd, "plus1": mu + sd,
                  "minus2": mu - 2 * sd, "plus2": mu + 2 * sd}
        price = {name: (lambda p: p if p and p > 0 else None)(price_for[k](x) if x > 0 else None)
                 for name, x in points.items()}
        out[k] = {"now": today[k], "median": mid, "mean": mu, "sd": sd, "weeks": len(good),
                  "since": steps[0][0][:4], "price": price,
                  "z": (today[k] - mu) / sd if today[k] and sd > 0 else None}
    return out, steps


def model_of(raw, cfg):
    return cfg.get("model") or detect_model(raw.get("sector"), raw.get("industry"))


def apply_corrections(raw, entries):
    """Replace Yahoo full-year figures with accepted manual corrections. Returns (raw, notes, rejected)."""
    notes, rejected = [], []
    raw = {**raw, "annual": [dict(y) for y in raw["annual"]], "latest": dict(raw.get("latest") or {})}
    for metric, field in manual.STATEMENT.items():
        for e in entries.get(metric, []):
            year = next((y for y in raw["annual"] if y["date"][:7] == e["period"][:7]), None)
            name = f"{e['ticker']} {metric} {e['period']}"
            value = e["value"] * 1e9
            if year is None:
                rejected.append({"entry": name, "reason": "corrects a year that Yahoo does not list"})
                continue
            old = year.get(field)
            if old and abs(value / old - 1) > 0.05 and not e.get("confirmed"):
                rejected.append({"entry": name, "reason": f"differs {value / old - 1:+.0%} from Yahoo. If your "
                                 "figure is right, add \"confirmed\": true"})
                continue
            year[field] = value
            if raw["latest"].get("date", "")[:7] == e["period"][:7] and field in raw["latest"]:
                raw["latest"][field] = value
            notes.append(f"{metric.replace('_', ' ').capitalize()} {e['period'][:4]} entered by hand from {e['source']}")
    return raw, notes, rejected


def choose_ebitda(periods, is_bank):
    """
    One definition for every period: operating profit + depreciation. Yahoo's own EBITDA can contain
    investment gains, and without depreciation it is only operating profit, so then EBITDA is unknown.
    When Yahoo's depreciation cannot be right (it lifts EBITDA over 35% above Yahoo's own figure),
    Yahoo's figure is used for every period of that company.
    """
    own = [divergence.operating_ebitda(y) for y in periods]
    trust = not any(e and pos(y.get("ebitda")) and e > 1.35 * y["ebitda"] for e, y in zip(own, periods))
    for y, e in zip(periods, own):
        y["ebitda"] = y["ebitda_plain"] = None if is_bank or e is None else e if trust else y.get("ebitda")
        y["operating"] = trust


def ebitda_level(years, recent, quick, sales):
    """
    Yahoo's statements often list only part of the depreciation (towers, toll roads, cement), and its
    12-month EBITDA leaves out leases (telecoms, shops). Both can only be too low, so the higher one is
    nearer to the real level. Its ratio lifts every period equally, which leaves all trends unchanged.
    The lifted figures are used for EV/EBITDA, debt and value; charts and growth keep the plain ones.
    Over 2.5 times apart, the yearly figures miss too much: None, and only Yahoo's 12-month level is used.
    """
    last = years[-1]
    now = recent.get("ebitda")
    if now is None and pos(last["ebitda"]):
        now = last["ebitda"] * (sales / last["revenue"] if sales and pos(last.get("revenue")) else 1)
    lift = quick / now if pos(now) and pos(quick) else 1
    return max(1, lift) if lift <= 2.5 else None


def build_metrics(raw, cfg, A, usd_idr, entries=None):
    """Turn raw downloads into one flat dict of metrics, all in full rupiah."""
    m = {"ticker": raw["ticker"], "warnings": [], "manual": entries or {}}
    raw, m["corrections"], m["manual_rejected"] = apply_corrections(raw, m["manual"])
    fixed_shares = []
    m["name"] = first(cfg.get("name"), raw.get("name"), raw["ticker"])
    m["sector"], m["industry"] = raw.get("sector"), raw.get("industry")
    m["ev_ebitda_anchor"] = num(cfg.get("ev_ebitda"))   # optional per-stock multiple from tickers.json
    m["model"] = model_of(raw, cfg)
    if not (cfg.get("model") or raw.get("sector")):
        m["warnings"].append("Yahoo gave no sector, so the general DCF + P/E model was used. "
                             "Set \"model\" for this stock in tickers.json.")
    is_bank = m["model"] == "bank"

    # ---- Currency: many miners report in USD while the share trades in IDR ----
    cur = raw.get("fin_currency") or "IDR"
    if cur == "IDR":
        fx = 1.0
    elif cur == "USD" and usd_idr:
        fx = usd_idr
    else:
        raise RuntimeError(f"cannot convert {cur} statements to IDR")
    m["fin_currency"], m["fx"] = cur, fx
    keep = {"date", "year", "shares"}
    conv = lambda rec: {k: (v if k in keep or v is None else v * fx) for k, v in rec.items()}
    years = [conv(y) for y in raw["annual"]]
    if not years:
        raise RuntimeError("no usable annual statements")
    last = years[-1]
    bal = {**last, **{k: v for k, v in conv(raw.get("latest") or {}).items() if v is not None}}

    # ---- Price and share count ----
    price = raw["price"]
    # Yahoo sometimes counts only one share class (BBNI: 1% of the total), so three sources are
    # compared and the middle one is used.
    counts = clean([pos(raw.get("shares")), pos(bal.get("shares")),
                    pos(div(raw.get("market_cap_yahoo"), raw.get("price_at_fetch") or price))])
    if not counts:
        raise RuntimeError("share count unavailable")
    shares = counts[0] if len(counts) < 3 else sorted(counts)[1]
    if len(counts) == 3 and max(counts) / min(counts) < 1.1:
        shares = counts[0]
    m.update(price=price, prev_close=raw.get("prev_close"), price_date=raw.get("price_date"),
             volume=raw.get("volume"), shares=shares, market_cap=price * shares)
    m["change"] = div(price, raw.get("prev_close"))
    m["change"] = m["change"] - 1 if m["change"] else None

    # ---- Fill gaps in each year ----
    for y in years:
        y["fcf"] = first(y.get("fcf"), y["ocf"] + y["capex"]
                         if y.get("ocf") is not None and y.get("capex") is not None else None)
        y["debt"] = first(y.get("debt"), 0.0)
        y["cash"] = first(y.get("cash"), 0.0)
        y["equity_total"] = first(y.get("equity_total"), y["equity"] + (y.get("minority") or 0))
    # EBITDA is operating profit + depreciation, in every year and in the last 12 months.
    recent = conv(raw.get("trailing") or {})
    if not (recent.get("date") and recent["date"] > last["date"]):
        recent = {}
    choose_ebitda(years + ([recent] if recent else []), is_bank)
    equity = bal["equity"]
    equity_total = first(bal.get("equity_total"), equity + (bal.get("minority") or 0))
    debt, cash = first(bal.get("debt"), 0.0), first(bal.get("cash"), 0.0)

    # ---- Trailing 12 months, sanity-checked against the last annual report ----
    # "same" holds only figures defined like the yearly ones, so only these are compared with past years.
    # A missing one stays missing.
    quick = {k: v * fx if v is not None else None for k, v in (raw.get("ttm") or {}).items()}
    sales = first(recent.get("revenue"), None if is_bank else quick.get("revenue"))
    if sales and last.get("revenue") and not 0.4 < sales / last["revenue"] < 2.5:
        m["warnings"].append("Yahoo's trailing 12-month figures do not match the annual report; "
                             "annual figures were used.")
        same, ttm = {}, {j: last.get(j) for j in ("revenue", "ni", "ebitda", "ocf")}
    else:
        # Two 12-month profits that disagree mean a one-off item or an error at Yahoo: not compared.
        a, b = quick.get("ni"), recent.get("ni")
        profit = first(b, a) if a is None or b is None or abs(b - a) <= 0.1 * abs(a) else None
        same = {"date": recent.get("date"), "revenue": sales, "ni": profit, "ebitda": recent.get("ebitda_plain")}
        lift = ebitda_level(years, recent, quick.get("ebitda"), sales)
        for y in years + [recent]:
            if y.get("ebitda") is not None:
                y["ebitda"] = y["ebitda"] * lift if lift else None
        # Without depreciation there is no yearly EBITDA. Yahoo's own figure then gives the level only.
        ttm = {"revenue": first(sales, last.get("revenue")), "ni": first(a, b, last.get("ni")),
               "ebitda": first(recent.get("ebitda"), last.get("ebitda"), quick.get("ebitda")),
               "ocf": first(quick.get("ocf"), last.get("ocf"))}
    m["same"] = same
    ttm["fcf"] = last.get("fcf")
    ttm["ebit"] = last.get("ebit")

    # Minority shareholders' part of group value: judged on profit, else on book equity.
    p_ni = [div(y["ni"], y.get("ni_total")) for y in years[-3:] if (y.get("ni_total") or 0) > 0 and y["ni"] > 0]
    parent_share = clamp(first(median(p_ni), div(equity, equity_total), 1.0), 0.4, 1.0)

    m.update(revenue=ttm.get("revenue"), net_income=ttm.get("ni"), ebitda=pos(ttm.get("ebitda")) or ttm.get("ebitda"),
             fcf=ttm["fcf"], ocf_ttm=(raw.get("ttm") or {}).get("ocf") and ttm.get("ocf"), equity=equity, equity_total=equity_total, debt=debt, cash=cash,
             net_debt=debt - cash, assets=bal.get("assets"), parent_share=parent_share,
             current_ratio=div(bal.get("current_assets"), bal.get("current_liabilities")),
             associates=bal.get("associates") or 0.0,
             property_assets=(bal.get("inventory") or 0) + (bal.get("investment_property") or 0),
             balance_date=bal.get("date"), years=years, balance=bal)
    eps, bvps = div(m["net_income"], shares), div(equity, shares)
    m.update(eps=eps, bvps=bvps)

    # Forward EPS: Yahoo does not say which currency it is in, so test both.
    fwd = raw.get("forward_eps")
    m["forward_eps"] = None
    if fwd and eps and eps > 0:
        m["forward_eps"] = next((f for f in (fwd, fwd * fx) if 0.3 < f / eps < 3.5), None)

    # ---- Multiples ----
    ev = m["market_cap"] / parent_share + debt - cash
    m.update(ev=None if is_bank else ev,
             pe=pos(div(price, eps)), pb=pos(div(price, bvps)),
             ps=div(m["market_cap"], m["revenue"]),
             ev_ebitda=None if is_bank else pos(div(ev, pos(m["ebitda"]))),
             ev_sales=None if is_bank else pos(div(ev, m["revenue"])))

    # ---- Discount rates ----
    beta_raw = raw.get("beta_raw")
    if beta_raw is None:
        beta_raw = raw.get("beta_yahoo")
    beta = clamp(0.67 * beta_raw + 0.33, A["beta_floor"], A["beta_cap"]) if beta_raw is not None else 1.0
    coe = A["risk_free_rate"] - A["sovereign_default_spread"] + beta * A["equity_risk_premium"]
    kd = (A["risk_free_rate"] + A["debt_spread"]) * (1 - A["corporate_tax_rate"])
    wd = clamp(div(debt, debt + m["market_cap"]) or 0, 0, 0.30)
    m.update(beta=beta, beta_raw=beta_raw, volatility=raw.get("volatility"), coe=coe,
             wacc=None if is_bank else (1 - wd) * coe + wd * kd)

    # ---- Per-year ratios and historical multiples ----
    splits = raw.get("splits") or []
    for i, y in enumerate(years):
        prev = years[i - 1] if i else None
        avg_eq = (y["equity"] + prev["equity"]) / 2 if prev else y["equity"]
        y["roe"] = div(y["ni"], pos(avg_eq))
        y["roa"] = div(y["ni"], y.get("assets"))
        y["gross_margin"] = div(y.get("gross_profit"), y.get("revenue"))
        y["op_margin"] = div(y.get("ebit"), y.get("revenue"))
        y["net_margin"] = div(y["ni"], y.get("revenue"))
        # Cost and provisions as a share of income: works for every bank Yahoo covers.
        y["cost_income"] = 1 - y["pretax"] / y["revenue"] if y.get("pretax") and y.get("revenue") else None
        y["nim"] = div(y.get("nii"), y.get("assets"))
        invested = max(y["equity_total"] + y["debt"] - y["cash"], 0.3 * (y["equity_total"] + y["debt"]))
        y["roic"] = div((y.get("ebit") or 0) * (1 - A["corporate_tax_rate"]), pos(invested)) \
            if y.get("ebit") is not None else None

        # Share count at that time, restated for later splits.
        sh = y.get("shares") or shares
        known = (cfg.get("past_shares") or {}).get(str(y["year"]))
        if known and y.get("shares"):       # see "past_shares" in the README
            sh = known
            fixed_shares.append(y["year"])
        factor = math.prod([r for d, r in splits if d > y["date"]] or [1])
        if factor != 1 and abs(sh * factor / shares - 1) < abs(sh / shares - 1):
            sh *= factor
        y["adj_shares"] = sh

    if fixed_shares:
        m["corrections"] = [*m["corrections"], f"Share count of {fixed_shares[0]} to {fixed_shares[-1]} corrected: Yahoo raised it for "
                                               "a later rights issue but left the old prices as they were."]
    m["yardsticks"], m["steps"] = multiple_history(m, raw)
    m["hist_pe"], m["hist_pb"], m["hist_ev_ebitda"] = (
        (m["yardsticks"].get(k) or {}).get("median") for k in ("pe", "pb", "ev_ebitda"))

    # ---- Returns, growth, leverage ----
    m["roe"] = div(m["net_income"], pos((equity + last["equity"]) / 2))
    m["roe_avg"] = mean([y["roe"] for y in years[-3:]])
    m["roic_avg"] = mean([y["roic"] for y in years[-4:]])
    m["revenue_cagr"] = cagr([y.get("revenue") for y in years])
    m["ni_cagr"] = cagr([y["ni"] for y in years])
    m["debt_equity"] = div(debt, pos(equity_total))
    m["net_debt_equity"] = div(debt - cash, pos(equity_total))
    m["net_debt_ebitda"] = div(debt - cash, pos(m["ebitda"]))
    m["interest_cover"] = div(last.get("ebit"), abs(last["interest"])) if last.get("interest") else None
    m["q_earnings_growth"] = raw.get("quarter_earnings_growth")
    m["q_revenue_growth"] = raw.get("quarter_revenue_growth")

    # ---- Dividends (cash date basis) ----
    pays = []
    for d, v in raw.get("dividends") or []:
        # A few USD reporters have dividends recorded in USD: impossibly small next to the price.
        if cur == "USD" and v / price < 1e-4:
            v *= fx
        pays.append((d, v))
    today = datetime.strptime(raw["price_date"], "%Y-%m-%d")
    recent = [(datetime.strptime(d, "%Y-%m-%d"), v) for d, v in pays]
    recent = [(d, v) for d, v in recent if (today - d).days <= 365]
    # When this year's interim dividend is paid a little earlier than last year's, both fall inside
    # 12 months. The older one is dropped so that a yearly dividend is not counted twice.
    while len(recent) > 1 and any(320 <= (d - recent[0][0]).days <= 365 for d, _ in recent[1:]):
        recent.pop(0)
    dps = sum(v for _, v in recent)
    by_year = {y: sum(v for d, v in pays if d[:4] == str(y)) for y in range(today.year - 4, today.year + 1)}
    m["dps"], m["dividend_yield"] = dps, dps / price
    m["payout"] = div(dps, eps) if eps and eps > 0 else None
    m["dps_by_year"] = [[y, v] for y, v in by_year.items()]
    full = [by_year[y] for y in range(today.year - 4, today.year)]      # completed years only
    m["years_paid"] = sum(v > 0 for v in full)
    m["dps_growing"] = full[-1] > full[0] > 0 or (dps > full[0] > 0)
    payouts = [div(abs(y["dividends_paid"]), y["ni"]) for y in years
               if y.get("dividends_paid") and y["ni"] > 0]
    m["payout_normal"] = clamp(first(median(payouts), m["payout"], 0.3 if dps else 0.0), 0, 0.95)

    # ---- Mid-cycle values: half long-run median, half the latest 12 months ----
    start = cfg.get("normalise_from_year") or 0
    norm = [y for y in years if y["year"] >= start] or years[-1:]
    m["normalised_years"] = [y["year"] for y in norm]

    def mid(field, now):
        med = median([y.get(field) for y in norm])
        return mean([med, now])

    m["mid_ebitda"], m["mid_ni"] = mid("ebitda", m["ebitda"]), mid("ni", m["net_income"])
    m["mid_fcf"] = mid("fcf", m["fcf"])
    m["checks"] = check_yahoo_data(m, raw, bal)
    if cur == "USD":
        m["warnings"].append("This company reports in US dollars. Every year is converted at today's "
                             "rate, so growth shows the business and not the rupiah.")
    return m


def check_yahoo_data(m, raw, bal):
    """
    Plausibility checks on the downloaded data. "block" means the numbers cannot be trusted,
    so the fair value, stars and status are withheld instead of being shown.
    """
    out, today = [], datetime.now(WIB).date()

    def add(label, ok, detail, block=False):
        out.append({"label": label, "ok": None if ok is None else bool(ok), "detail": detail, "block": bool(block and ok is False)})

    age = (today - datetime.strptime(m["price_date"], "%Y-%m-%d").date()).days
    add("The price is recent", age <= 12, f"last trade {age} days ago" if age else "traded today")

    cap = raw.get("market_cap_yahoo")
    if cap and raw.get("price_at_fetch"):
        gap = m["shares"] * raw["price_at_fetch"] / cap - 1
        add("Share count matches the market value", abs(gap) <= 0.10, f"{gap:+.1%} difference", abs(gap) > 0.40)

    parts = (bal.get("assets"), bal.get("liabilities"))
    if all(parts):
        gap = (parts[1] + m["equity_total"]) / parts[0] - 1
        if m["model"] == "bank" and gap < -0.15:
            add("Balance sheet adds up", None, "not tested: Islamic banks hold customer investment accounts outside liabilities")
        else:
            add("Balance sheet adds up", abs(gap) <= 0.03, f"{gap:+.1%} difference", abs(gap) > 0.15)

    worst = 1.0
    for a, b in zip(m["years"], m["years"][1:]):
        for k in ("revenue", "assets"):
            if (a.get(k) or 0) > 0 and (b.get(k) or 0) > 0:
                worst = max(worst, a[k] / b[k], b[k] / a[k])
    add("No sudden change of scale between years", bool(worst < 15), f"largest change {worst:.1f}x", True)

    age = (today - datetime.strptime(m["balance_date"][:10], "%Y-%m-%d").date()).days
    add("Balance sheet is under 9 months old", age <= 275, f"{age} days old")

    reported = (raw.get("latest") or {}).get("shares")
    if reported:
        gap = m["shares"] / reported - 1
        add("Share count matches the latest balance sheet", abs(gap) <= 0.10,
            f"{gap:+.1%} difference" + ("; new shares may have been issued" if gap > 0.10 else ""))

    changes = raw.get("restated") or []
    add("Past years are unchanged since they were first downloaded", not changes,
        "; ".join(f"{what} changed {by:+.0%} on {day}" for day, what, by in changes) or "no changes")
    return out


# =====================================================================
# 5. SECTOR-ADAPTIVE VALUATION ENGINE
# =====================================================================
# Each model returns a list of methods: (name, value per share or None, weight, explanation).
# Methods that cannot be computed drop out and the remaining weights are rescaled.

def group_equity_per_share(m, enterprise_value):
    """Enterprise value -> value per share, after net debt and minority interests."""
    return (enterprise_value - m["net_debt"]) * m["parent_share"] / m["shares"]


def target_multiple(own_history, anchor_value, peers):
    """Median of the stock's own history, a through-cycle anchor and today's peers.
    Peers are kept within reach of the anchor so one very expensive stock cannot skew the group."""
    if peers is not None:
        peers = clamp(peers, 0.6 * anchor_value, 1.6 * anchor_value)
    return median([own_history, anchor_value, peers])


def stage1_growth(m, A):
    """DCF growth for years 1-5: past revenue growth blended with ROE x retained profit."""
    sustainable = clamp(m["roe_avg"] or 0, 0, 0.30) * (1 - m["payout_normal"])
    g = 0.6 * first(m["revenue_cagr"], 0.04) + 0.4 * sustainable
    return clamp(g, -0.02, A["max_stage1_growth"])


def dcf_per_share(m, A):
    """2-stage DCF on free cash flow to the firm. Returns (value, explanation)."""
    margin = median([div(y.get("fcf"), y.get("revenue")) for y in m["years"][-4:]], 2)
    if margin is None or not m["revenue"]:
        return None, "Not enough cash flow history"
    kd = (A["risk_free_rate"] + A["debt_spread"]) * (1 - A["corporate_tax_rate"])
    interest = m["years"][-1].get("interest")
    after_tax_interest = abs(interest) * (1 - A["corporate_tax_rate"]) if interest else m["debt"] * kd
    fcf, capped = margin * m["revenue"], ""
    # Free cash flow far above profit rarely lasts: it often leaves out shop or tower rent (leases)
    # or reflects low investment. At most 1.3x normal group profit is counted.
    profit = max(clean([(m["net_income"] or 0) / m["parent_share"],
                        mean([y.get("ni_total") or y["ni"] for y in m["years"][-3:]])]))
    if profit > 0 and fcf > 1.3 * profit:
        fcf, capped = 1.3 * profit, " (limited to 1.3x profit)"
    fcff = fcf + after_tax_interest
    if fcff <= 0:
        return None, "Free cash flow is negative through the cycle"
    g1, r = stage1_growth(m, A), m["wacc"]
    gt = min(A["terminal_growth"], max(g1, 0.01) + 0.01)
    value, cf = 0.0, fcff
    for year in range(1, 11):
        # Years 1-5 grow at g1, years 6-10 slide in equal steps to the terminal rate.
        g = g1 if year <= 5 else g1 + (gt - g1) * (year - 5) / 5
        cf *= 1 + g
        value += cf / (1 + r) ** year
    value += cf * (1 + gt) / (r - gt) / (1 + r) ** 10
    return group_equity_per_share(m, value), \
        f"Normal free cash flow margin {margin:.1%}{capped}, growth {g1:.1%} fading to {gt:.1%}, WACC {r:.1%}"


def value_bank(m, A, peers):
    """Justified P/B + residual income + own P/B band. Debt and free cash flow are ignored."""
    coe, bvps = m["coe"], m["bvps"]
    if not pos(bvps):
        return []
    roe = mean([m["roe"], m["roe_avg"]])
    if roe is None:
        return []
    payout = m["payout_normal"]
    g = clamp(max(roe, 0) * (1 - payout), 0.03, A["bank_terminal_growth"])
    out = []

    # Gordon growth: P/B = (ROE - g) / (COE - g)
    if roe > g + 0.01:
        pb = (roe - g) / (coe - g)
        out.append(("Justified P/B", pb * bvps, 0.40,
                    f"ROE {roe:.1%}, cost of equity {coe:.1%}, growth {g:.1%} gives a fair P/B of {pb:.2f}x"))
    else:
        out.append(("Justified P/B", None, 0.40, f"ROE of {roe:.1%} is too low for this formula"))

    # Residual income: book value + PV of (ROE - COE) x book, with ROE fading over 10 years
    # Half of today's excess return is assumed to survive; weak banks recover to COE.
    end_roe = coe + 0.5 * (roe - coe) if roe > coe else coe
    g_end = min(A["terminal_growth"], coe - 0.02)
    book, total = bvps, bvps
    ri = 0.0
    for year in range(1, 11):
        r_t = roe + (end_roe - roe) * year / 10
        ri = (r_t - coe) * book
        total += ri / (1 + coe) ** year
        book *= 1 + max(r_t, 0) * (1 - payout)
    total += max(ri, 0) * (1 + g_end) / (coe - g_end) / (1 + coe) ** 10
    out.append(("Residual income", max(total, 0.2 * bvps), 0.40,
                f"Book value Rp {bvps:,.0f} plus excess returns, ROE fading from {roe:.1%} to {end_roe:.1%}"))

    if m["hist_pb"]:
        # A bank that earns less than its cost of equity is not worth more than book value,
        # whatever investors once paid for it.
        pb = min(m["hist_pb"], 1.0) if roe < coe else m["hist_pb"]
        out.append(("Own P/B band", pb * bvps, 0.20, f"Median P/B of {m['hist_pb']:.2f}x since {m['yardsticks']['pb']['since']}"
                    + (", limited to 1.0x because ROE is below the cost of equity" if pb < m["hist_pb"] else "")))
    return out


def value_property(m, A, peers):
    """Historical P/B band + RNAV proxy + small P/E cross-check."""
    out = []
    # A published RNAV from manual_data.json is used when there is a recent one. Otherwise book
    # cost is revalued, because Yahoo has no market value for land banks.
    published = manual.latest(m["manual"], "rnav_per_share", datetime.now(WIB).date())
    assets = m["property_assets"]
    if m["assets"] and assets < 0.3 * m["assets"]:
        assets = 0.55 * m["assets"]
    rnav = (m["equity_total"] + A["property_revaluation"] * assets) * m["parent_share"] / m["shares"]
    rnav = published or rnav
    if m["hist_pb"] and pos(m["bvps"]) and rnav > 0:
        # Investors sometimes paid far more than all the land is worth. That is not repeated here.
        band = m["hist_pb"] * m["bvps"]
        out.append(("Own P/B band", min(band, rnav), 0.45,
                    f"Median P/B of {m['hist_pb']:.2f}x since {m['yardsticks']['pb']['since']} on book value Rp {m['bvps']:,.0f}"
                    + (", limited to the full RNAV" if band > rnav else "")))
    leverage = clamp(0.25 * max(m["net_debt_equity"] or 0, 0), 0, 0.20)
    discount = clamp(A["property_nav_discount"] + leverage, 0, 0.85)
    if rnav > 0:
        out.append(("RNAV" if published else "RNAV proxy", rnav * (1 - discount), 0.35,
                    f"{'Published' if published else 'Estimated'} RNAV Rp {rnav:,.0f} less a {discount:.0%} discount "
                    f"({leverage:.0%} of it for leverage)"))
    eps = div(mean([m["net_income"], mean([y["ni"] for y in m["years"][-3:]])]), m["shares"])
    if pos(eps):
        pe = target_multiple(m["hist_pe"], anchor(PE_ANCHORS, m["industry"], 8.0), peers.get("pe"))
        out.append(("P/E cross-check", eps * pe, 0.20, f"{pe:.1f}x average earnings of Rp {eps:,.1f}"))
    return out


def value_cyclical(m, A, peers):
    """Mid-cycle EV/EBITDA + mid-cycle P/E + mid-cycle free cash flow."""
    out, years = [], m["normalised_years"]
    span = f"{years[0]}-{years[-1]}" if len(years) > 1 else str(years[0])
    if pos(m["mid_ebitda"]):
        mult = target_multiple(m["hist_ev_ebitda"],
                               anchor(EV_EBITDA_ANCHORS, m["industry"], 5.5), peers.get("ev_ebitda"))
        out.append(("Mid-cycle EV/EBITDA", group_equity_per_share(m, m["mid_ebitda"] * mult), 0.45,
                    f"{mult:.1f}x EBITDA normalised over {span}"))
    if pos(m["mid_ni"]):
        # Palm oil producers are listed by Yahoo as food companies, but earn commodity multiples.
        crop = any(w in (m["industry"] or "").lower() for w in ("farm", "packaged", "agricultur"))
        pe = target_multiple(m["hist_pe"], 9.0 if crop else anchor(PE_ANCHORS, m["industry"], 8.0), peers.get("pe"))
        out.append(("Mid-cycle P/E", m["mid_ni"] / m["shares"] * pe, 0.30,
                    f"{pe:.1f}x earnings normalised over {span}"))
    if pos(m["mid_fcf"]):
        g = A["cyclical_growth"]
        value = m["mid_fcf"] * (1 + g) / (m["coe"] - g) * m["parent_share"] / m["shares"]
        out.append(("Mid-cycle free cash flow", value, 0.25,
                    f"Capitalised at {m['coe']:.1%} cost of equity with {g:.1%} growth"))
    else:
        out.append(("Mid-cycle free cash flow", None, 0.25, "Free cash flow is negative through the cycle"))
    return out


def value_tech(m, A, peers):
    """
    Mature names: DCF + EV/EBITDA (or SOTP). Profitable names without steady free cash flow:
    P/E + EV/EBITDA. Early-profitability names: EV/Sales + EV/EBITDA.
    """
    out = []
    profits = [y["ni"] for y in m["years"][-3:]]
    fcf_avg = mean([y.get("fcf") for y in m["years"][-3:]])
    mature = all(n > 0 for n in profits) and (fcf_avg or 0) > 0
    profitable = all(n > 0 for n in profits) and (m["net_income"] or 0) > 0
    m["stage"] = ("Mature, cash-generative" if mature else "Profitable, uneven free cash flow" if profitable
                  else "Growth or early profitability")
    mult = target_multiple(m["hist_ev_ebitda"] if mature else None,
                           m["ev_ebitda_anchor"] or anchor(EV_EBITDA_ANCHORS, m["industry"], 8.0),
                           peers.get("ev_ebitda"))
    big_associates = m["assets"] and m["associates"] > 0.12 * m["assets"]

    if pos(m["ebitda"]):
        value = group_equity_per_share(m, m["ebitda"] * mult)
        if big_associates:
            stake = m["associates"] * (1 - A["holding_discount"]) * m["parent_share"] / m["shares"]
            out.append(("SOTP proxy", value + stake, 0.50 if mature else 0.40,
                        f"{mult:.1f}x EBITDA plus associates at a {A['holding_discount']:.0%} holding discount"))
        else:
            out.append(("EV/EBITDA", value, 0.50 if mature else 0.40, f"{mult:.1f}x trailing EBITDA"))
    if mature:
        value, why = dcf_per_share(m, A)
        out.append(("2-stage DCF", value, 0.50, why))
    if profitable and not mature:
        # Sales multiples would badly overvalue thin-margin distributors, so earnings are used.
        pe = target_multiple(m["hist_pe"], anchor(PE_ANCHORS, m["industry"], 14.0), peers.get("pe"))
        out.append(("P/E", m["eps"] * pe, 0.60, f"{pe:.1f}x trailing EPS of Rp {m['eps']:,.1f}"))
    elif not mature or not any(v for _, v, _, _ in out):
        growth = clamp(first(m["revenue_cagr"], m["q_revenue_growth"], 0.05), 0, 0.40)
        gross = clamp(m["years"][-1].get("gross_margin") or 0.2, 0, 0.8)
        sales_mult = clamp(0.3 + 3 * growth + 1.5 * gross, 0.3, 4.0)
        if m["revenue"]:
            value = group_equity_per_share(m, m["revenue"] * sales_mult)
            if big_associates:
                value += m["associates"] * (1 - A["holding_discount"]) * m["parent_share"] / m["shares"]
            out.append(("EV/Sales", value, 0.60,
                        f"{sales_mult:.1f}x sales, from {growth:.0%} growth and {gross:.0%} gross margin"))
    return out


def value_consumer(m, A, peers):
    """2-stage DCF + P/E on a blend of trailing and forward earnings."""
    value, why = dcf_per_share(m, A)
    out = [("2-stage DCF", value, 0.45, why)]
    eps = mean([m["eps"], m["forward_eps"]])
    if pos(eps):
        pe = target_multiple(m["hist_pe"], anchor(PE_ANCHORS, m["industry"], 13.0), peers.get("pe"))
        basis = "trailing and forward" if m["forward_eps"] else "trailing"
        out.append(("P/E", eps * pe, 0.55, f"{pe:.1f}x {basis} EPS of Rp {eps:,.1f}"))
    return out


ENGINES = {"bank": value_bank, "property": value_property, "cyclical": value_cyclical,
           "tech": value_tech, "consumer": value_consumer}


def run_valuation(m, A, peers):
    methods = ENGINES[m["model"]](m, A, peers)
    if m["model"] != "bank":
        # Last resort for loss-making companies: book value at a discount.
        if not any(v is not None and v > 0 for _, v, _, _ in methods) and pos(m["bvps"]):
            methods.append(("Discounted book value", 0.7 * m["bvps"], 1.0,
                            "No positive earnings or cash flow to value, so 70% of book value"))
    usable = [(n, v, w) for n, v, w, _ in methods if v is not None and v > 0]
    total = sum(w for _, _, w in usable)
    fair = sum(v * w for _, v, w in usable) / total if usable else None
    values = [v for _, v, _ in usable]
    m["dispersion"] = (max(values) - min(values)) / fair if len(values) > 1 else None
    m["methods"] = localise([{
        "name": n, "value": v if v is not None and v > 0 else None,
        "weight": w / total if v is not None and v > 0 and total else 0,
        "note": why if v is None or v > 0 else why + ". Net debt is larger than the implied value",
    } for n, v, w, why in methods])
    blocked = [c["label"] for c in m["checks"] if c["block"]]
    if blocked:
        m["withheld"] = "Failed check: " + "; ".join(blocked).lower()
        fair = None
        for x in m["methods"]:
            x["value"], x["weight"] = None, 0
    m["fair_value"] = fair
    if fair:
        m["p_fv"] = m["price"] / fair
        m["upside"] = fair / m["price"] - 1
        m["margin_of_safety"] = 1 - m["price"] / fair
    # Estimates that should not be compared with the others are marked "rough" in the app.
    rough = []
    if fair:
        if m["dispersion"] and m["dispersion"] > 0.8:
            rough.append("the methods disagree widely")
        if len(usable) == 1:
            rough.append("only one method could be used")
        if m["p_fv"] < 1 / 3 or m["p_fv"] > 3:
            rough.append("the result is very far from the market price")
        if len(m["years"]) < 3:
            rough.append("there are fewer than 3 years of accounts")
        if (m["net_income"] or 0) <= 0:
            rough.append("the company is making a loss")
    m["rough"] = rough
    if m["dispersion"] and m["dispersion"] > 0.8:
        m["warnings"].append("The valuation methods disagree widely. Treat the fair value as a rough guide.")


# =====================================================================
# 6. QUALITY RATINGS (Morningstar-style)
# =====================================================================
def rate_uncertainty(m):
    """Price volatility + beta + earnings volatility + losses + disagreement between methods."""
    pts, why = 0, []
    vol = m["volatility"]
    if vol is not None:
        pts += 0 if vol < 0.25 else 1 if vol < 0.35 else 2 if vol < 0.50 else 3
        why.append(f"Price volatility {vol:.0%} a year")
    else:
        pts += 2
        why.append("Short trading history")
    if (m["beta_raw"] or 0) > 1.25:
        pts += 1
        why.append(f"Beta {m['beta_raw']:.2f} against the IHSG")
    profits = [y["ni"] for y in m["years"]]
    cv = variation(profits)
    if cv is None:
        pts += 1
        why.append("Short earnings history")
    else:
        pts += 0 if cv < 0.20 else 1 if cv < 0.50 else 2
        why.append(f"Earnings swing about {min(cv, 9.99):.0%} around their average")
    if min(profits) < 0:
        pts += 1
        why.append("Loss in at least one year")
    if (m.get("dispersion") or 0) > 0.6:
        pts += 1
        why.append("Valuation methods disagree")
    level = "Low" if pts <= 1 else "Medium" if pts <= 3 else "High" if pts <= 5 else "Very High"
    return {"rating": level, "reasons": why}


STAR_FACTOR = {"Low": 0.8, "Medium": 1.0, "High": 1.3, "Very High": 1.6}


def rate_stars(m, uncertainty, A):
    """Base bands 0.75 / 0.90 / 1.10 / 1.25, widened when uncertainty is higher."""
    k = STAR_FACTOR[uncertainty] if A["star_uncertainty_adjustment"] else 1.0
    bands = [1 - 0.25 * k, 1 - 0.10 * k, 1 + 0.10 * k, 1 + 0.25 * k]
    r = m.get("p_fv")
    if r is None:
        return {"stars": None, "bands": bands, "status": "Not rated"}
    stars = 5 if r < bands[0] else 4 if r < bands[1] else 3 if r <= bands[2] else 2 if r <= bands[3] else 1
    status = "Undervalued" if stars >= 4 else "Fairly Valued" if stars == 3 else "Overvalued"
    return {"stars": stars, "bands": bands, "status": status}


def rate_moat(m, leader):
    """0-100 points from returns above the cost of capital, stability and market position."""
    years, pts, why = m["years"], 0.0, []
    bank = m["model"] == "bank"
    key, hurdle, label = ("roe", m["coe"], "ROE") if bank else ("roic", m["wacc"], "ROIC")
    returns = clean([y[key] for y in years])
    if returns:
        above = sum(r > hurdle for r in returns)
        pts += 30 * above / len(returns)
        why.append(f"{label} beat the {hurdle:.1%} cost of capital in {above} of {len(returns)} years")
        pts += 20 * clamp((mean(returns) - hurdle) / 0.08, 0, 1)
    roes = clean([y["roe"] for y in years])
    if roes:
        pts += 15 * clamp((min(roes) - 0.05) / 0.10, 0, 1)
        why.append(f"Lowest yearly ROE {min(roes):.1%}")
    if bank:
        ci = median([y["cost_income"] for y in years])
        if ci is not None:
            pts += 15 * clamp((0.75 - ci) / 0.35, 0, 1)
            why.append(f"Costs and provisions take {ci:.0%} of income")
        roa = median([y["roa"] for y in years])
        pts += 10 * clamp((roa or 0) / 0.025, 0, 1)
    else:
        cv = first(variation([y["gross_margin"] for y in years]), variation([y["op_margin"] for y in years]))
        if cv is not None:
            pts += 15 * clamp((0.25 - cv) / 0.20, 0, 1)
            why.append("Margins are stable" if cv < 0.10 else "Margins move moderately" if cv < 0.20
                       else "Margins are volatile")
        pts += 10 * clamp((median([y["op_margin"] for y in years]) or 0) / 0.20, 0, 1)
    if leader:
        pts += 10
        why.append(f"Among the largest in its group here ({leader})")
    rating = "Wide Moat" if pts >= 72 else "Narrow Moat" if pts >= 45 else "No Moat"
    if rating == "Wide Moat" and m["model"] == "cyclical":
        rating = "Narrow Moat"
        why.append("Held at narrow because commodity producers do not set their own prices")
    if len(returns) < 3:
        rating = "No Moat"
        why.append("Fewer than 3 years of data, so no moat is awarded")
    return {"rating": rating, "score": round(pts), "reasons": why}


def rate_capital_allocation(m):
    """Balance sheet 35, dividends 30, ROE 35."""
    pts, why = 0.0, []
    if m["model"] == "bank":
        capital = div(m["equity_total"], m["assets"]) or 0
        pts += 35 * clamp((capital - 0.05) / 0.10, 0, 1)
        why.append(f"Equity is {capital:.1%} of assets")
    elif m["net_debt_equity"] is not None:
        nde = m["net_debt_equity"]
        pts += 35 * clamp((1.0 - nde) / 0.9, 0, 1)
        why.append("Net cash balance sheet" if nde <= 0 else f"Net debt is {nde:.0%} of equity")
    payout = m["payout_normal"]
    if m["years_paid"] == 0 and not m["dps"]:
        pts += 8
        why.append("No dividends in the last 4 years")
    else:
        pts += 15 * m["years_paid"] / 4
        pts += 15 if 0.2 <= payout <= 0.75 else 8 if payout <= 0.95 and payout > 0 else 0
        why.append(f"Paid dividends in {m['years_paid']} of the last 4 full years, "
                   f"typically {payout:.0%} of profit")
    roe = m["roe_avg"] or 0
    pts += 35 * clamp((roe - 0.03) / 0.15, 0, 1)
    why.append(f"3-year average ROE {roe:.1%}")
    return {"rating": "Exemplary" if pts >= 70 else "Standard" if pts >= 40 else "Poor",
            "score": round(pts), "reasons": why}


# =====================================================================
# 7. SNOWFLAKE SCORES (5 axes x 6 checks)
# =====================================================================
def check(label, ok, detail=""):
    """ok: True / False / None. None means no data; it scores 0 and is shown as such."""
    return {"label": label, "ok": None if ok is None else bool(ok), "detail": detail}


def test(value, rule):
    """Apply a rule, or return None when the value is missing."""
    return None if value is None else rule(value)


def pct(x, d=1):
    return "no data" if x is None else f"{x:.{d}%}"


def mult(x):
    return "no data" if x is None else f"{x:.1f}x"


def snowflake(m, A, peers, market_pe):
    bank, book = m["model"] == "bank", m["model"] in ("bank", "property")
    years, last = m["years"], m["years"][-1]
    pe, pb, p_fv = m["pe"], m["pb"], m.get("p_fv")
    loss = m["net_income"] is not None and m["net_income"] <= 0

    def pe_below(ref):
        return False if loss else None if pe is None or ref is None else pe < ref

    hist, now, tag = (m["hist_pb"], pb, "P/B") if book else (m["hist_pe"], pe, "P/E")
    value = [
        check("Price is below fair value", test(p_fv, lambda r: r < 1), f"P/FV {p_fv:.2f}" if p_fv else ""),
        check("Price is at least 20% below fair value", test(p_fv, lambda r: r < 0.8),
              f"Margin of safety {pct(m.get('margin_of_safety'), 0)}"),
        check("P/E is below its peers here", pe_below(peers.get("pe")), f"{mult(pe)} vs {mult(peers.get('pe'))}"),
        check("P/E is below the median of this list", pe_below(market_pe), f"{mult(pe)} vs {mult(market_pe)}"),
        check("P/B is below its peers here", None if pb is None or not peers.get("pb") else pb < peers["pb"],
              f"{mult(pb)} vs {mult(peers.get('pb'))}"),
        check(f"{tag} is below its own history", None if hist is None or now is None else now < hist,
              f"{mult(now)} vs {mult(hist)}"),
    ]

    fwd_growth = div(m["forward_eps"], m["eps"])
    fwd_growth = fwd_growth - 1 if fwd_growth else None
    fwd_roe = div(first(m["forward_eps"], m["eps"]), pos(m["bvps"]))
    rf = A["risk_free_rate"]
    future = [
        check(f"EPS expected to grow faster than the {rf:.1%} bond yield",
              test(fwd_growth, lambda g: g > rf), pct(fwd_growth)),
        check("EPS expected to grow more than 15%", test(fwd_growth, lambda g: g > 0.15), pct(fwd_growth)),
        check("Revenue growing at least 5% a year", test(m["revenue_cagr"], lambda g: g >= 0.05), pct(m["revenue_cagr"])),
        check("Revenue growing at least 10% a year", test(m["revenue_cagr"], lambda g: g >= 0.10), pct(m["revenue_cagr"])),
        check("Latest quarter's profit is up on last year",
              test(m["q_earnings_growth"], lambda g: g > 0), pct(m["q_earnings_growth"])),
        check("Expected ROE above 15%", test(fwd_roe, lambda r: r > 0.15), pct(fwd_roe)),
    ]

    profits = [y["ni"] for y in years]
    prior = mean(profits[-3:])
    cv = variation(profits)
    ret_label, ret_value, ret_ok = (
        ("ROA above 1.5%", last["roa"], test(last["roa"], lambda r: r > 0.015)) if bank else
        ("ROIC above the cost of capital", last["roic"], test(last["roic"], lambda r: r > m["wacc"])))
    past = [
        check("Profitable every year", min(profits) > 0, f"{sum(p > 0 for p in profits)} of {len(profits)} years"),
        check("Profit growing at least 5% a year", False if min(profits) <= 0 else test(m["ni_cagr"], lambda g: g >= 0.05),
              pct(m["ni_cagr"])),
        check("Trailing profit above its 3-year average", test(m["net_income"], lambda n: n > prior)),
        check("ROE above 15%", test(m["roe"], lambda r: r > 0.15), pct(m["roe"])),
        check(ret_label, ret_ok, pct(ret_value)),
        check("Earnings are steady", test(cv, lambda c: c < 0.25), f"Variation {pct(cv, 0)}"),
    ]

    if bank:
        cap = div(m["equity_total"], m["assets"])
        eqs = [y["equity"] for y in years]
        # Manual NPL and CASA figures, when recent, replace two weaker checks based on Yahoo data.
        today = datetime.now(WIB).date()
        npl, casa = (manual.latest(m["manual"], k, today) for k in ("npl_pct", "casa_pct"))
        health = [
            check("Equity is at least 10% of assets", test(cap, lambda c: c >= 0.10), pct(cap)),
            check("Bad loans (gross NPL) below 3%", npl < 3, f"{npl:.2f}%") if npl is not None else
            check("Equity is at least 14% of assets", test(cap, lambda c: c >= 0.14), pct(cap)),
            check("Net interest income above 4% of assets", test(last["nim"], lambda n: n > 0.04), pct(last["nim"])),
            check("Costs and provisions below 55% of income", test(last["cost_income"], lambda c: c < 0.55), pct(last["cost_income"], 0)),
            check("Low-cost deposits (CASA) above 60%", casa > 60, f"{casa:.1f}%") if casa is not None else
            check("Borrowings are smaller than equity", m["debt"] < m["equity_total"], f"{mult(m['debt_equity'])} equity"),
            check("Book value grew every year", all(b > a for a, b in zip(eqs, eqs[1:])) if len(eqs) > 1 else None),
        ]
    else:
        first_de = div(years[0]["debt"], pos(years[0]["equity_total"]))
        no_debt = m["debt"] <= 0
        cover = div(last.get("ocf"), pos(m["debt"]))
        health = [
            check("Current assets cover current liabilities", test(m["current_ratio"], lambda c: c > 1), mult(m["current_ratio"])),
            check("Net debt below 40% of equity", test(m["net_debt_equity"], lambda d: d < 0.4), pct(m["net_debt_equity"], 0)),
            check("Debt to equity has fallen", True if no_debt else None if first_de is None or m["debt_equity"] is None
                  else m["debt_equity"] < first_de, f"{pct(first_de, 0)} to {pct(m['debt_equity'], 0)}"),
            check("Operating cash flow above 20% of debt", True if no_debt else test(cover, lambda c: c > 0.2), pct(cover, 0)),
            check("Operating profit covers interest 3 times", True if no_debt else test(m["interest_cover"], lambda c: c > 3), mult(m["interest_cover"])),
            check("Net debt below 2.5x EBITDA", True if m["net_debt"] <= 0 else False if (m["ebitda"] or 0) <= 0
                  else m["net_debt_ebitda"] < 2.5, "Net cash" if m["net_debt"] <= 0 else mult(m["net_debt_ebitda"])),
        ]

    y_, paying = m["dividend_yield"], m["dps"] > 0
    paid = abs(last.get("dividends_paid") or 0) or m["dps"] * m["shares"]
    eqs = [y["equity"] for y in years]
    dividend = [
        check("Yield above 2%", y_ > 0.02, pct(y_)),
        check("Yield above 5%", y_ > 0.05, pct(y_)),
        check("Paid in each of the last 4 full years", m["years_paid"] == 4, f"{m['years_paid']} of 4"),
        check("Dividend is higher than 4 years ago", m["dps_growing"]),
        check("Payout is 80% of profit or less", paying and test(m["payout"], lambda p: 0 < p <= 0.8), pct(m["payout"], 0)),
        check("Equity still grew after dividends", paying and len(eqs) > 1 and eqs[-1] > eqs[-2]) if bank else
        check("Free cash flow covers the dividend", paying and test(last.get("fcf"), lambda f: f >= paid)),
    ]

    axes = {"Value": value, "Future": future, "Past": past, "Health": health, "Dividend": dividend}
    scores = {k: sum(c["ok"] is True for c in v) for k, v in axes.items()}
    return {"scores": scores, "total": sum(scores.values()), "checks": axes}


# How much each multiple counts when judging whether a stock is priced unlike usual.
ANOMALY_WEIGHTS = {
    "bank": {"pb": 0.6, "pe": 0.4},
    "property": {"pb": 0.6, "pe": 0.2, "ev_ebitda": 0.2},
    "cyclical": {"pb": 0.5, "ev_ebitda": 0.3, "pe": 0.2},   # P/E misleads at profit peaks
    "tech": {"ev_ebitda": 0.4, "pb": 0.3, "pe": 0.3},
    "consumer": {"pe": 0.4, "pb": 0.3, "ev_ebitda": 0.3},
}


COLLAPSED = 0.5   # below this part of its usual level, profit no longer says what a stock is worth


def usable_multiples(m):
    """
    The multiples that may judge this stock, with their weights, and the ones set aside.

    When profit collapses, P/E shoots up although the share did not become expensive. So P/E is set
    aside when profit is under half the median of the last three years, and EV/EBITDA likewise.
    Price/sales takes over the weight of a multiple that is set aside or missing. The share price
    alone never counts: it ignores whether the business grew.
    """
    weights, aside = dict(ANOMALY_WEIGHTS[m["model"]]), {}
    for k, field, now in (("pe", "ni", m["net_income"]), ("ev_ebitda", "ebitda", m["ebitda"])):
        usual = median([y.get(field) for y in m["years"][-3:]], 2)
        if (m["yardsticks"].get(k) or {}).get("z") is not None and pos(usual) and now is not None and now < COLLAPSED * usual:
            aside[k] = now / usual
    z = {k: y["z"] for k, y in m["yardsticks"].items() if y["z"] is not None and k in weights and k not in aside}
    spare = sum(w for k, w in weights.items() if k not in z)
    sales = (m["yardsticks"].get("ps") or {}).get("z")
    if spare > 1e-9 and sales is not None:
        z["ps"], weights["ps"] = sales, spare
    return z, weights, aside


def anomaly_score(m):
    """Weighted distance from the stock's own average multiples, in standard deviations."""
    if is_blocked(m):
        return None
    z, w, _ = usable_multiples(m)
    total = sum(w[k] for k in z)
    return sum(clamp(z[k], -4, 4) * w[k] for k in z) / total if total else None


def business_trend(m):
    """
    Is the business itself getting better or worse? Each measure that is known counts once: up, down
    or no clear change. Returns (label, worse, better, measured).
    """
    last, years = m["years"][-1], m["years"]
    year, worse, better, measured = last["year"], [], [], 0
    change = lambda now, then: now / then - 1 if now is not None and pos(then) else None

    def judge(value, limit, down, up):
        """value: relative change, or None when unknown."""
        nonlocal measured
        if value is None:
            return
        measured += 1
        if value < -limit:
            worse.append(down)
        elif value > limit:
            better.append(up)

    def moved(name, value, limit):
        if value is not None:
            judge(value, limit, f"{name} over the last 12 months is {-value:.0%} below {year}",
                  f"{name} over the last 12 months is {value:.0%} above {year}")

    if (m["net_income"] or 0) <= 0:
        measured += 1
        worse.append("It made a loss over the last 12 months")
    else:
        moved("Profit", change(m["same"].get("ni"), last["ni"]), 0.10)
    quarter = m["q_earnings_growth"]
    if quarter is not None:
        judge(quarter, 0.10, f"Yahoo shows the latest quarter's profit {-quarter:.0%} below a year earlier",
              f"Yahoo shows the latest quarter's profit {quarter:.0%} above a year earlier")
    past_roe = mean([y["roe"] for y in years[-3:]])
    if m["roe"] is not None and pos(past_roe):
        judge(m["roe"] / past_roe - 1, 0.15, f"ROE is {m['roe']:.1%}, down from a 3-year average of {past_roe:.1%}",
              f"ROE is {m['roe']:.1%}, up from a 3-year average of {past_roe:.1%}")
    if m["model"] == "bank":
        npl = m["manual"].get("npl_pct") or []
        if len(npl) > 1:
            a, b = npl[-2]["value"], npl[-1]["value"]
            judge(a - b, 0.25, f"Bad loans rose from {a}% to {b}%", f"Bad loans fell from {a}% to {b}%")
    else:
        moved("Revenue", change(m["same"].get("revenue"), last.get("revenue")), 0.05)
        moved("EBITDA", change(m["same"].get("ebitda"), last.get("ebitda_plain")), 0.10)
        cash, profit = m["ocf_ttm"], m["net_income"]
        # Developers book sales years after the cash arrives, so cash flow says little there.
        if cash is not None and m["model"] != "property":
            measured += 1
            if cash < 0:
                worse.append("Operations used cash over the last 12 months")
            elif pos(profit) and cash < 0.6 * profit:
                worse.append(f"Operations brought in only {cash / profit:.0%} of the reported profit in cash")
            elif pos(profit) and cash >= profit:
                better.append("Operations brought in at least as much cash as the reported profit")
        if pos(m["ebitda"]) and pos(last.get("ebitda")):
            a, b = (last["debt"] - last["cash"]) / last["ebitda"], m["net_debt"] / m["ebitda"]
            if max(a, b) > 0:
                judge(a - b, 0.5, f"Net debt rose from {a:.1f} to {b:.1f} times EBITDA" if a > 0 else f"Net debt is now {b:.1f} times EBITDA, from net cash",
                      f"Net debt fell from {a:.1f} to {b:.1f} times EBITDA" if b > 0 else "It now has more cash than debt")
            else:
                measured += 1
                better.append("It has more cash than debt")
    balance = (len(better) - len(worse)) / measured if measured >= 3 else None
    label = None if balance is None else "Improving" if balance >= 1 / 3 else "Weakening" if balance <= -1 / 3 else "Mixed" if better and worse else "Steady"
    return label, worse, better, measured


def find_anomaly(m, raw, score, market, price, price_market, cfg):
    """
    Two separate questions: is the stock priced far from its habit for what it earns, owns and sells
    (fundamentals), and is the share price itself far from its own past (price)? signals.group has the
    limits. "mixed" means that the multiples point in opposite directions.
    """
    if score is None or market is None:
        return None
    z, _, aside = usable_multiples(m)
    kind = signals.group(score, market)
    if max(z.values()) >= 1 and min(z.values()) <= -0.3:
        kind = "mixed"
    price_kind = signals.group(price["score"], price_market) if price else None

    closes = [c for _, c in sorted(raw["weekly"].items())]
    trend, worse, better, measured = business_trend(m)
    counts = {"up": len(better), "down": len(worse), "of": measured}
    years = m["years"]
    # Points that matter for the price but say nothing about the direction of the business.
    dilution = m["shares"] / years[0]["adj_shares"] - 1
    if dilution > 0.10:
        worse.append(f"The number of shares has grown {dilution:.0%} since {years[0]['year']}")
    if m["model"] != "bank" and m["interest_cover"] is not None and m["interest_cover"] < 2 and m["net_debt"] > 0:
        worse.append(f"Operating profit covers interest only {m['interest_cover']:.1f} times")
    usual = median([y["ni"] for y in years[-3:]], 2)
    if pos(usual) and pos(m["net_income"]) and m["net_income"] >= 2 * usual:
        worse.append(f"Profit is {m['net_income'] / usual:.1f} times its usual level. If that does not last, the low P/E is misleading")
    moves = [b / a - 1 for a, b in zip(closes[-53:], closes[-52:])]
    if moves and min(moves) < -0.35:
        worse.append(f"The price fell {-min(moves):.0%} in one week. Check for a split or rights issue")

    low = "below" in (kind, price_kind)
    causes = worse if low or kind not in ("above", "firm") else better
    # Reasons outside the accounts come from tickers.json: the IDX list of concentrated ownership (HSC)
    # and news somebody has read. Without a news check the app must not claim that there is no reason.
    news, hsc = cfg.get("news") or {}, cfg.get("hsc")
    if news.get("kind") == "reason":
        verdict = "Possible reason in the news"
    elif hsc:
        verdict = "Possible reason: few shares trade (HSC)"
    elif causes:
        verdict = "One reason in the accounts" if len(causes) == 1 else "Several reasons in the accounts"
    else:
        verdict = "No reason found, news checked" if news else "Accounts look fine, news not checked"
    return {"score": score, "kind": kind, "extreme": abs(score) >= 2, "z": z, "aside": aside,
            "price": {**price, "kind": price_kind} if price else None,
            "business": trend, "counts": counts, "worse": worse, "better": better, "verdict": verdict,
            "open": not causes and not hsc and news.get("kind") != "reason"}


def dividend_outlook(m):
    """Would today's dividend survive average commodity prices? (cyclical model only)"""
    if m["model"] != "cyclical" or not m["dps"] or not pos(m["mid_ni"]):
        return None
    sustainable = m["mid_ni"] / m["shares"] * m["payout_normal"]
    ratio = m["dps"] / sustainable if sustainable else None
    verdict = ("At risk" if ratio is None or ratio > 1.3 else "Stretched" if ratio > 1.05 else "Sustainable")
    return {"verdict": verdict, "mid_cycle_yield": sustainable / m["price"], "current_yield": m["dividend_yield"]}


# =====================================================================
# 8. ASSEMBLING THE OUTPUT
# =====================================================================
def is_blocked(m):
    """True when a serious data check failed, so nothing calculated from the data can be trusted."""
    return any(c["block"] for c in m["checks"])


def peer_stats(all_metrics, me):
    """Median multiples of the other stocks valued with the same model (needs 2 or more)."""
    peers = [x for x in all_metrics if x["model"] == me["model"] and x is not me and not is_blocked(x)]
    return {k: median([x[k] for x in peers if x[k] and x[k] < 80], 2) for k in ("pe", "pb", "ev_ebitda")}


def market_position(all_metrics, me):
    """'No. 1 of 6' by revenue when the stock is in the top third of its group."""
    if is_blocked(me):
        return None
    group = sorted((x for x in all_metrics if x["model"] == me["model"] and not is_blocked(x)), key=lambda x: -(x["revenue"] or 0))
    rank = group.index(me) + 1
    if len(group) >= 3 and rank <= max(1, round(len(group) / 3)):
        return f"no. {rank} of {len(group)} by revenue"
    return None


def update_history(out, today):
    """
    Keep one row per stock per trading day: [date, price, fair value, stars, snowflake
    score, fundamentals score, fundamentals group, price score, price group].
    Rows are only added or, for the same day, replaced. Past days are never rewritten, so the
    file records what the app really said at the time. Old prices and unverified days are skipped.
    """
    history = read_json(HISTORY_FILE, {})
    for s in out:
        fair = s["valuation"]["fair_value"]
        if not s["stale"] and fair and s["price_date"] <= today:
            rows = history.setdefault(s["code"], [])
            odd = s.get("anomaly") or {}
            row = [s["price_date"], s["price"], fair, s["valuation"]["stars"], s["snowflake"]["total"],
                   odd.get("score"), odd.get("kind"), (odd.get("price") or {}).get("score"), (odd.get("price") or {}).get("kind")]
            if rows and rows[-1][0] == row[0]:
                rows[-1] = row
            elif not rows or rows[-1][0] < row[0]:
                rows.append(row)
        # First day of the unbroken run in the current anomaly group.
        if s.get("anomaly"):
            for old in reversed(history.get(s["code"], [])):
                if len(old) < 7 or old[6] != s["anomaly"]["kind"]:
                    break
                s["anomaly"]["since"] = old[0]
        weekly = {}
        for d, _, fv, *_ in history.get(s["code"], []):
            day = datetime.strptime(d, "%Y-%m-%d")
            weekly[(day + timedelta(days=(4 - day.weekday()) % 7)).strftime("%Y-%m-%d")] = fv
        s["fair_since"] = history[s["code"]][0][0] if history.get(s["code"]) else None
        s["fair_history"] = [[d, round(v, 1)] for d, v in sorted(weekly.items())[-260:]]
    write_json(HISTORY_FILE, history)


def export_stock(m, raw, A, peers, leader, market_pe):
    run_valuation(m, A, peers)
    uncertainty = rate_uncertainty(m)
    stars = rate_stars(m, uncertainty["rating"], A)
    weekly = [(min(d, m["price_date"]), c) for d, c in sorted(raw["weekly"].items())[-260:]]
    pick = lambda *keys: {k: m.get(k) for k in keys}
    chart_years = m["years"][-4:]
    result = {
        "ticker": m["ticker"], "code": m["ticker"].removesuffix(".JK"), "name": m["name"],
        "model": m["model"], "model_label": MODELS[m["model"]], "industry": m["industry"],
        "manual": localise(manual.for_app(m["manual"], datetime.now(WIB).date())), "corrections": m["corrections"],
        "checks": localise(m["checks"]), "withheld": m.get("withheld"),
        **pick("price", "prev_close", "change", "price_date", "volume", "market_cap", "shares"),
        "stale": bool(raw.get("stale") or raw.get("price_stale")), "fetched_at": raw["fetched_at"],
        "valuation": {**pick("fair_value", "p_fv", "upside", "margin_of_safety", "dispersion", "methods", "rough",
                             "coe", "wacc", "beta", "stage"), **stars},
        "moat": localise(rate_moat(m, leader)), "uncertainty": localise(uncertainty),
        "capital_allocation": localise(rate_capital_allocation(m)),
        "snowflake": localise(snowflake(m, A, peers, market_pe)),
        "dividend_outlook": dividend_outlook(m),
        "stats": {**pick("pe", "pb", "ps", "ev", "ev_ebitda", "ev_sales", "hist_pe", "hist_pb", "hist_ev_ebitda",
                         "eps", "forward_eps", "bvps", "dps", "dividend_yield", "payout", "roe", "roic_avg",
                         "revenue_cagr", "ni_cagr", "debt_equity", "net_debt", "net_debt_ebitda",
                         "interest_cover", "current_ratio", "volatility", "revenue", "net_income", "ebitda", "fcf"),
                  "nim": m["years"][-1]["nim"], "cost_income": m["years"][-1]["cost_income"],
                  "equity_assets": div(m["equity_total"], m["assets"]),
                  "peer_pe": peers["pe"], "peer_pb": peers["pb"]},
        "financials": {"years": [y["year"] for y in chart_years],
                       **{k: [y.get(k) for y in chart_years]
                          for k in ("revenue", "ni", "debt", "equity", "ocf", "capex", "fcf")}},
        "yardsticks": m["yardsticks"], "steps": m["steps"], "parent_share": m["parent_share"],
        "dividends": m["dps_by_year"],
        "history": {"dates": [d for d, _ in weekly], "closes": [round(c, 1) for _, c in weekly]},
        "currency_note": None if m["fin_currency"] == "IDR"
        else localise(f"Reports in {m['fin_currency']}, converted at Rp {m['fx']:,.0f}"),
        "balance_date": m["balance_date"], "warnings": m["warnings"],
    }
    if is_blocked(m):
        # Show nothing that was calculated from data that failed a serious check.
        result["stats"] = {k: None for k in result["stats"]}
        result["market_cap"] = result["shares"] = result["dividend_outlook"] = None
        result["financials"] = {k: [] for k in result["financials"]}
        result["yardsticks"], result["steps"] = {}, []
    return result


def build_outputs(stocks, cache, usd_idr, A, accepted, history, fx_weekly):
    """Two passes: metrics for everyone first, because peers feed into each valuation."""
    metrics, failed = [], {}
    for cfg in stocks:
        raw = cache.get(cfg["ticker"])
        if not raw:
            continue
        try:
            code = cfg["ticker"].removesuffix(".JK")
            metrics.append(build_metrics(raw, cfg, A, usd_idr, accepted.get(code)))
        except Exception as e:
            failed[cfg["ticker"]] = f"{e}"
            log(f"ERROR {cfg['ticker']}: {e}")
    market_pe = median([m["pe"] for m in metrics if m["pe"] and not is_blocked(m)], 3)
    leaders = {m["ticker"]: market_position(metrics, m) for m in metrics}
    peers = {m["ticker"]: peer_stats(metrics, m) for m in metrics}
    scores = {m["ticker"]: anomaly_score(m) for m in metrics}
    market = median(scores.values(), 10)
    prices = {}
    for m in metrics:
        if scores[m["ticker"]] is not None:
            closes = [c for _, c in sorted(cache[m["ticker"]]["weekly"].items())]
            prices[m["ticker"]] = signals.price_view(closes, (m["yardsticks"].get("price") or {}).get("z"))
    price_market = median([p["score"] for p in prices.values() if p], 10)
    compared, info = {}, {"market": {}, "track": None}
    try:
        compared, info["market"] = divergence.build(metrics, cache, history, fx_weekly, is_blocked)
        info["track"] = divergence.track_record(compared, metrics)
    except Exception as e:      # the rest of the app must keep updating
        log(f"WARNING: divergence not calculated: {e!r}")
    try:
        info["decision"] = decision.track_record([m for m in metrics if not is_blocked(m)], cache, A["risk_free_rate"],
                                                 max(m["price_date"] for m in metrics))
    except Exception as e:
        log(f"WARNING: decision track record not calculated: {e!r}")
    out = []
    for m in metrics:
        t = m["ticker"]
        try:
            stock = export_stock(m, cache[t], A, peers[t], leaders[t], market_pe)
            cfg = next(c for c in stocks if c["ticker"] == t)
            stock["news"], stock["hsc"] = cfg.get("news"), cfg.get("hsc")
            stock["anomaly"] = localise(find_anomaly(m, cache[t], scores[t], market, prices.get(t), price_market, cfg))
            d = compared.get(stock["code"])
            stock["divergence"] = divergence.summary(d) if d else None
            try:
                test = cash_test.assess(m)
            except Exception as e:      # one odd statement must not hide the stock
                log(f"WARNING: {t}: cash test not calculated: {e!r}")
                test = None
            try:
                stock["decision"] = None if is_blocked(m) else decision.assess(m, A["risk_free_rate"])
            except Exception as e:
                log(f"WARNING: {t}: decision questions not answered: {e!r}")
                stock["decision"] = None
            stock["cash"] = {"label": test["label"], **test["count"]} if test else None
            if d:
                d["cash"] = test
            out.append(stock)
        except Exception as e:
            failed[t] = f"scoring failed: {e}"
            log(f"ERROR {t}: scoring failed: {e!r}")
    return out, failed, [r for m in metrics for r in m["manual_rejected"]], compared, info


def load_manual(stocks, cache, store):
    """Read and check manual_data.json. A broken file falls back to the last one that worked."""
    entries, problem = manual.read_file()
    problems = []
    if problem:
        entries = store.get("manual", [])
        problems.append({"entry": "manual_data.json", "reason": problem.split(": ", 1)[-1] + ". Using the last working copy"})
    models = {s["ticker"].removesuffix(".JK"): model_of(cache[s["ticker"]], s) for s in stocks if s["ticker"] in cache}
    accepted, rejected = manual.validate(entries, datetime.now(WIB).date(), models)
    return entries, accepted, problems + rejected


# =====================================================================
# 9. COMMAND LINE
# =====================================================================
def main():
    ap = argparse.ArgumentParser(description="Update Indonesian stock data and valuations")
    ap.add_argument("--mode", choices=["full", "prices", "auto"], default="full")
    ap.add_argument("--pause", type=float, default=1.5, help="seconds between tickers")
    ap.add_argument("--max-minutes", type=float, default=30, help="stop downloading after this long")
    args = ap.parse_args()

    stocks, A = load_config()
    tickers = [s["ticker"] for s in stocks]
    store = read_json(CACHE_FILE, {})
    cache, usd_idr, fx_weekly = store.get("stocks", {}), store.get("usd_idr"), store.get("fx_weekly") or {}
    cache = {t: r for t, r in cache.items() if t in tickers}      # forget removed tickers
    missing = [t for t in tickers if not cache.get(t, {}).get("long") or cache[t].get("saved") != SAVED]
    download_errors = {}
    fetched_ok = 0

    todo = tickers if args.mode == "full" else missing
    if args.mode == "prices":
        import yfinance as yf
        have = [t for t in tickers if t in cache and t not in missing]
        if have:
            try:
                redo, fx = refresh_prices(yf, have, cache)
                usd_idr = fx or usd_idr
                fetched_ok += len(have) - len(redo)
                todo = missing + redo
            except Exception as e:
                log(f"ERROR: price update failed ({e}); keeping previous prices")
                for t in have:
                    cache[t]["price_stale"] = True

    if todo:
        import yfinance as yf
        # New stocks first, then the ones that have waited longest, so that no stock is always last.
        todo.sort(key=lambda t: (t in cache, cache.get(t, {}).get("fetched_at", "")))
        log(f"Downloading {len(todo)} tickers")
        started, blocked = time.time(), 0
        index_weekly, fx, fx_new = fetch_market(yf)
        usd_idr, fx_weekly = fx or usd_idr, fx_new or fx_weekly
        for n, t in enumerate(todo, 1):
            # Stop early when Yahoo blocks us or time runs out. What was downloaded is still saved,
            # and the next run starts with the stocks that were skipped.
            if blocked >= 3 or time.time() - started > args.max_minutes * 60:
                reason = "Yahoo is limiting requests" if blocked >= 3 else "time limit reached"
                log(f"Stopping early ({reason}); {len(todo) - n + 1} tickers left for the next run")
                for rest in todo[n - 1:]:
                    download_errors[rest] = f"not downloaded yet: {reason}"
                    if rest in cache and args.mode == "full":
                        cache[rest]["stale"] = True
                break
            try:
                raw = merge_with_cache(fetch_ticker(yf, t, index_weekly), cache.get(t))
                raw["stale"] = raw["price_stale"] = False
                cache[t] = raw
                fetched_ok += 1
                blocked = 0
                log(f"[{n}/{len(todo)}] {t} ok")
            except Exception as e:
                download_errors[t] = f"{type(e).__name__}: {e}"
                blocked = blocked + 1 if is_rate_limit(e) else 0
                if t in cache:
                    cache[t]["stale"] = True
                log(f"[{n}/{len(todo)}] {t} FAILED ({e})" + ("; keeping last good data" if t in cache else ""))
            time.sleep(args.pause)

    entries, accepted, rejected = load_manual(stocks, cache, store)
    history = divergence.load()
    out, build_errors, corrections_rejected, compared, divergence_info = build_outputs(stocks, cache, usd_idr, A, accepted, history, fx_weekly)
    rejected += corrections_rejected
    if not out:
        sys.exit("No stock could be processed; existing files were left untouched.")

    now = datetime.now(WIB)
    for r in rejected:
        mark = "::warning::" if os.environ.get("GITHUB_ACTIONS") else "WARNING: "
        print(f"{mark}Manual figure not used: {r['entry']} {r['reason']}", flush=True)
    update_history(out, now.strftime("%Y-%m-%d"))
    write_json(CACHE_FILE, {"usd_idr": usd_idr, "fx_weekly": fx_weekly, "manual": entries, "stocks": cache})
    LONG_DIR.mkdir(exist_ok=True)
    if compared:
        write_json(LONG_DIR / "all.json", divergence.table(compared, divergence_info["market"]))
    for code, d in compared.items():
        write_json(LONG_DIR / f"{code}.json", divergence.for_app(d, history["sources"]))
    write_json(DATA / "stocks.json", {"stocks": out})
    previous = read_json(DATA / "meta.json", {})
    try:
        record = signals.track_record(out, cache, ANOMALY_WEIGHTS, MULTIPLE_CAPS, COLLAPSED)
    except Exception as e:      # a nice-to-have must never stop the data update
        log(f"WARNING: track record not updated: {e!r}")
        record = previous.get("track_record")
    # Recomputing from cache is not a data update, so "auto" without downloads keeps the old time.
    updated = now.isoformat(timespec="seconds") if fetched_ok or not previous else previous["last_updated"]
    write_json(DATA / "meta.json", {
        "last_updated": updated, "built": now.isoformat(timespec="seconds"),
        "last_updated_wib": datetime.fromisoformat(updated).strftime("%d %b %Y, %H:%M WIB"),
        "market_date": max(s["price_date"] for s in out),
        "mode": args.mode, "count": len(out), "usd_idr": usd_idr,
        "stale": [s["code"] for s in out if s["stale"]],
        "failed": {t: e for t, e in {**download_errors, **build_errors}.items()
                   if t not in {s["ticker"] for s in out}},
        "models": MODELS, "assumptions": A,
        "manual": {"shown": sum(len(x["entries"]) for s in out for x in s["manual"])
                   + sum(len(s["corrections"]) for s in out), "rejected": localise(rejected),
                   "due": sorted({s["code"] for s in out for x in s["manual"] if not x["fresh"]})},
        "withheld": [s["code"] for s in out if s["withheld"]],
        "market_score": median([s["anomaly"]["score"] for s in out if s["anomaly"]], 10),
        "market_price_score": median([s["anomaly"]["price"]["score"] for s in out if s["anomaly"] and s["anomaly"]["price"]], 10),
        "track_record": record, "divergence": divergence_info,
    })
    log(f"Done: {len(out)} stocks written, {len(download_errors) + len(build_errors)} with errors")


if __name__ == "__main__":
    main()
