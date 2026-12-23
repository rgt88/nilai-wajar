#!/usr/bin/env python3
"""
Manual figures: reading, checking and organising manual_data.json.

Every entry must pass all checks before the app shows it or uses it in a score.
Rejected entries are listed, with the reason, in the app footer and the Actions log.

    python scripts/manual_data.py        check the file without downloading anything
"""

from __future__ import annotations

import json
import math
import re
from datetime import date, timedelta
from pathlib import Path

MANUAL_FILE = Path(__file__).resolve().parent.parent / "manual_data.json"

# models:  valuation models the figure makes sense for
# lo, hi:  values outside this range are impossible or a typing mistake
# jump:    largest believable change between two neighbouring periods, in the same unit
# days:    after this many days past the period end, the figure is shown as due for an update
METRICS = {
    "npl_pct": dict(label="Bad loans (gross NPL)", unit="%", models={"bank"}, lo=0, hi=30, jump=2, days=200),
    "casa_pct": dict(label="Low-cost deposits (CASA)", unit="%", models={"bank"}, lo=5, hi=100, jump=12, days=200),
    "nim_pct": dict(label="Net interest margin", unit="%", models={"bank"}, lo=0.2, hi=25, jump=2.5, days=200),
    "rnav_per_share": dict(label="Published RNAV a share", unit="Rp", models={"property"}, lo=20, hi=500_000,
                           jump=None, days=400),
    "reserve_life_years": dict(label="Reserve life", unit="years", models={"cyclical"}, lo=0.5, hi=150,
                               jump=None, days=400),
}
# Corrections to a Yahoo full-year figure, in billions of the company's reporting currency.
STATEMENT = {"revenue": "revenue", "net_income": "ni", "equity": "equity", "debt": "debt", "cash": "cash"}
REQUIRED = ("ticker", "metric", "period", "value", "source", "url", "checked")
QUARTER_ENDS = {(3, 31), (6, 30), (9, 30), (12, 31)}


def read_file(path=MANUAL_FILE):
    """Return (entries, error). A missing file simply means there are no manual figures."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return [], None
    except ValueError as e:
        return None, f"manual_data.json is not valid JSON: {e}"
    entries = data.get("entries") if isinstance(data, dict) else data
    if not isinstance(entries, list):
        return None, 'manual_data.json needs an "entries" list'
    return entries, None


def parse_date(text):
    try:
        return date.fromisoformat(text) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(text)) else None
    except ValueError:
        return None


def check_entry(e, today):
    """Checks on one entry alone. Returns the reason it fails, or None."""
    if not isinstance(e, dict):
        return "is not an object in { }"
    missing = [k for k in REQUIRED if e.get(k) in (None, "")]
    if missing:
        return "is missing " + ", ".join(missing)
    metric, value = e["metric"], e["value"]
    if metric not in METRICS and metric not in STATEMENT:
        return f"has an unknown metric {metric!r}"
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return "has a value that is not a number (write 1.8, without quotes and with a dot)"
    period, checked = parse_date(e["period"]), parse_date(e["checked"])
    if not period or (period.month, period.day) not in QUARTER_ENDS:
        return "needs a period that is a quarter end, such as 2026-09-30"
    if metric in STATEMENT and (period.month, period.day) != (12, 31):
        return "corrects a full-year figure, so the period must end in 12-31"
    if not checked:
        return "needs a checked date such as 2026-12-23"
    if period > today or checked > today:
        return "has a date in the future"
    if checked < period:
        return "was checked before the period ended"
    if not re.match(r"https://[^\s/]+\.[^\s/]+", str(e["url"])):
        return "needs a source link that starts with https://"
    if e.get("basis") not in (None, "bank", "consolidated"):
        return 'has a basis other than "bank" or "consolidated"'
    if metric in METRICS:
        m = METRICS[metric]
        if not m["lo"] <= value <= m["hi"]:
            return f"has a value outside the possible range ({m['lo']} to {m['hi']} {m['unit']})"
        if m["models"] == {"bank"} and not e.get("basis"):
            return 'needs a basis: "bank" or "consolidated"'
    return None


def validate(entries, today, models=None):
    """
    Check all entries. Returns (accepted, rejected):
        accepted[ticker][metric] = entries, oldest first
        rejected = [{"entry": "BBCA npl_pct 2026-09-30", "reason": "..."}]
    models: {ticker: valuation model}, when known.
    """
    rejected, groups = [], {}

    def reject(e, reason):
        name = " ".join(str(e.get(k, "?")) for k in ("ticker", "metric", "period")) if isinstance(e, dict) else str(e)[:40]
        rejected.append({"entry": name, "reason": reason})

    for e in entries:
        reason = check_entry(e, today)
        if reason:
            reject(e, reason)
            continue
        e = dict(e)
        e["ticker"] = str(e["ticker"]).strip().upper().removesuffix(".JK")
        if models is not None:
            model = models.get(e["ticker"])
            if model is None:
                reject(e, "is for a stock that is not in tickers.json or has no data")
                continue
            if e["metric"] in METRICS and model not in METRICS[e["metric"]]["models"]:
                reject(e, f"does not fit this stock, which is valued as {model!r}")
                continue
        groups.setdefault((e["ticker"], e["metric"]), {}).setdefault(e["period"], []).append(e)

    accepted = {}
    for (ticker, metric), periods in groups.items():
        # One figure per period: a later "checked" date replaces an earlier one.
        series = []
        for period in sorted(periods):
            same = sorted(periods[period], key=lambda x: x["checked"])
            newest = [x for x in same if x["checked"] == same[-1]["checked"]]
            if len({x["value"] for x in newest}) > 1:
                for x in newest:
                    reject(x, "conflicts with another entry for the same period and checked date")
                continue
            series.append(newest[-1])
        if not series:
            continue

        # Never mix bank-only and consolidated figures in one history. The newest entry decides.
        basis = series[-1].get("basis")
        for x in [x for x in series if x.get("basis") != basis]:
            reject(x, f"uses a different basis from the newest entry ({basis})")
        series = [x for x in series if x.get("basis") == basis]

        # Sudden jumps are usually typing mistakes, so they need "confirmed": true.
        good = []
        jump = METRICS.get(metric, {}).get("jump")
        for x in series:
            if good and jump and not x.get("confirmed"):
                before, now = good[-1]["value"], x["value"]
                low, high = sorted((before, now))
                if high - low > jump or (high > 0.5 and low < high / 8):
                    reject(x, f"jumps from {before} to {now}. If that is right, add \"confirmed\": true")
                    continue
            good.append(x)
        if good:
            accepted.setdefault(ticker, {})[metric] = good
    return accepted, rejected


def is_fresh(metric, period, today):
    return today <= date.fromisoformat(period) + timedelta(days=METRICS[metric]["days"])


def latest(accepted, metric, today):
    """Newest accepted value of a metric for one stock, or None when it is missing or too old."""
    series = accepted.get(metric)
    if series and is_fresh(metric, series[-1]["period"], today):
        return series[-1]["value"]
    return None


def for_app(accepted, today):
    """The part of the accepted figures that the app displays."""
    out = []
    for metric, meta in METRICS.items():
        series = accepted.get(metric)
        if series:
            out.append({
                "metric": metric, "label": meta["label"], "unit": meta["unit"], "basis": series[-1].get("basis"),
                "fresh": is_fresh(metric, series[-1]["period"], today),
                "entries": [{k: x.get(k) for k in ("period", "value", "source", "url", "checked", "note")} for x in series],
            })
    return out


if __name__ == "__main__":
    found, problem = read_file()
    if problem:
        raise SystemExit(problem)
    ok, bad = validate(found, date.today())
    print(f"{sum(len(s) for m in ok.values() for s in m.values())} entries are valid, {len(bad)} rejected")
    for r in bad:
        print(f"  {r['entry']}: {r['reason']}")
    raise SystemExit(1 if bad else 0)
