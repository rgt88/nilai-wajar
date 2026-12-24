"""
The price view, the grouping rule and the track record of the anomaly signals.

A stock is looked at from two sides that are kept apart:
    fundamentals  what investors pay for its profit, assets and sales, against what they usually pay
    price         where the share price itself stands, against its own past
Both are in standard deviations (SD), where 0 is the stock's own habit.
"""
import math
import statistics as st

PRICE_WEIGHTS = {"average": 0.4, "trend": 0.3, "year": 0.3}
TREND_WEEKS = 40        # about 200 trading days
MIN_WEEKS = 52
LIMIT = 4               # one extreme reading must not decide the whole score


def clamp(x):
    return max(-LIMIT, min(LIMIT, x))


def z_score(values):
    """Distance of the last value from the average of the series, in standard deviations."""
    if len(values) < MIN_WEEKS:
        return None
    sd = st.pstdev(values)
    return (values[-1] - st.fmean(values)) / sd if sd > 0 else None


def trend_gaps(closes):
    """How far each weekly close stood from its own 40-week average."""
    out, total = [], 0.0
    for i, c in enumerate(closes):
        total += c - (closes[i - TREND_WEEKS] if i >= TREND_WEEKS else 0)
        if i >= TREND_WEEKS - 1:
            out.append(c / (total / TREND_WEEKS) - 1)
    return out


def weighted(parts, weights):
    known = {k: clamp(v) for k, v in parts.items() if v is not None}
    total = sum(weights[k] for k in known)
    return sum(v * weights[k] for k, v in known.items()) / total if total else None


def price_view(closes, average_z):
    """
    average  distance from the average price since 2023, in SD
    trend    distance from the 40-week average, against how far it usually strays
    year     the move over 52 weeks, divided by the share's normal yearly movement
    At least two of the three must be available.
    """
    gaps = trend_gaps(closes)
    year = vol = None
    if len(closes) > 53:
        recent = closes[-157:]
        vol = st.pstdev([math.log(b / a) for a, b in zip(recent, recent[1:])]) * math.sqrt(52)
        year = math.log(closes[-1] / closes[-53])
    parts = {"average": average_z, "trend": z_score(gaps), "year": year / vol if vol else None}
    if sum(v is not None for v in parts.values()) < 2:
        return None
    window = closes[-53:]
    return {"score": weighted(parts, PRICE_WEIGHTS), "parts": parts,
            "trend_gap": gaps[-1] if gaps else None, "year_change": math.exp(year) - 1 if year is not None else None,
            "from_high": closes[-1] / max(window) - 1, "from_low": closes[-1] / min(window) - 1}


def group(score, market):
    """
    The whole market moves too, so "below" also asks for a clear distance from the typical stock.
        below  1.5 SD or more under its own habit, and 0.6 SD further down than the market
        above  1.5 SD or more over its own habit
        firm   not above by itself, but at least 1 SD higher than the market
    """
    if score is None or market is None:
        return None
    if score <= -1.5 and score - market <= -0.6:
        return "below"
    if score >= 1.5:
        return "above"
    return "firm" if score - market >= 1 else "usual"


# ---------------------------------------------------------------- track record
def past_scores(stock, weekly, weights, caps, collapsed):
    """Both scores for every past week, using only what was known in that week."""
    history = {k: [] for k in caps if k != "price"}
    closes, all_closes, out = [], [], {}
    steps, bank = stock["steps"], stock["model"] == "bank"
    for week, close in sorted(weekly.items()):
        all_closes.append(close)
        known = [x for x in steps if x[0] <= week]
        if not known:
            continue
        closes.append(close)
        _, eps, bvps, ebitda, net_debt, sales = known[-1]
        now = {"pe": close / eps if eps and eps > 0 else None, "pb": close / bvps if bvps and bvps > 0 else None,
               "ev_ebitda": (close / stock["parent_share"] + net_debt) / ebitda if not bank and ebitda and ebitda > 0 else None,
               "ps": close / sales if not bank and sales and sales > 0 else None}
        z = {}
        for k, v in now.items():
            if v is None or not 0 < v <= caps[k]:
                continue
            history[k].append(v)
            z[k] = z_score(history[k])
        w = dict(weights[stock["model"]])
        for k, col in (("pe", 1), ("ev_ebitda", 3)):
            past = [x[col] for x in known[-3:] if x[col] is not None]
            if len(past) > 1 and st.median(past) > 0 and (known[-1][col] or 0) < collapsed * st.median(past):
                z.pop(k, None)
        used = {k: v for k, v in z.items() if k in w and v is not None}
        spare = sum(x for k, x in w.items() if k not in used)
        if spare > 1e-9 and z.get("ps") is not None:
            used["ps"], w["ps"] = z["ps"], spare
        view = price_view(all_closes, z_score(closes))
        out[week] = (close, weighted(used, w) if used else None, view["score"] if view else None)
    return out


def track_record(stocks, cache, weights, caps, collapsed, horizons=(26, 52), step=4):
    """
    What happened after a stock was flagged? Every four weeks the flagged stocks are followed for
    half a year and a year, and compared with the typical stock over the same weeks.
    Limits: only stocks that are on the list today, prices without dividends, one short period, and
    the weeks overlap. It shows whether the signal deserves trust; it is not a forecast.
    """
    past = {s["code"]: past_scores(s, cache[s["ticker"]]["weekly"], weights, caps, collapsed) for s in stocks if s["steps"]}
    weeks = sorted({w for p in past.values() for w in p})
    found = {(name, h): [] for name in ("fundamentals", "price", "both") for h in horizons}
    names, start = {k: set() for k in found}, None
    for i in range(len(weeks) - 1, -1, -step):
        week = weeks[i]
        rows = {c: p[week] for c, p in past.items() if week in p}
        f = [r[1] for r in rows.values() if r[1] is not None]
        p = [r[2] for r in rows.values() if r[2] is not None]
        if len(f) < 60 or len(p) < 60:
            continue
        mf, mp = st.median(f), st.median(p)
        for h in horizons:
            if i + h >= len(weeks):
                continue
            later = weeks[i + h]
            gain = {c: past[c][later][0] / r[0] - 1 for c, r in rows.items() if later in past[c]}
            if len(gain) < 60:
                continue
            start, typical = week, st.median(gain.values())
            for c, g in gain.items():
                a, b = group(rows[c][1], mf) == "below", group(rows[c][2], mp) == "below"
                for name, hit in (("fundamentals", a), ("price", b), ("both", a and b)):
                    if hit:
                        found[name, h].append(g - typical)
                        names[name, h].add(c)
    return {"since": start, "groups": {name: {str(h): {
        "cases": len(found[name, h]), "stocks": len(names[name, h]),
        "beat": sum(x > 0 for x in found[name, h]) / len(found[name, h]), "median": st.median(found[name, h])}
        for h in horizons if len(names[name, h]) >= 15} for name in ("fundamentals", "price", "both")}}
