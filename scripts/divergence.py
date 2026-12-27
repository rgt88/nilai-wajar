"""
Does the share price move with the business? The long history, the divergence formula and its test.

THE FORMULA (every number is stored, so anyone can repeat it with a calculator)

  Identity:  price = result per share x multiple
  so a price that keeps the same multiple must grow exactly as fast as the result per share.

  1. Growth of each result per share:  G_k = F_k(now) / F_k(start)      k = net income, EBITDA, revenue
  2. Combined growth:                  G   = product of G_k ^ w_k       (weights below, rescaled when one is missing)
  3. Theoretical price:                P_t = P(start) x G
  4. Market behaviour:                 M   = median over all stocks of [P(now) / P(start)] / G
                                       P_e = P_t x M ^ beta             (what the market did to the typical multiple)
  5. Gap:                              gap = P(now) / P_e - 1
  6. Normal movement:                  s   = volatility x sqrt(years)
                                       z   = ln(P(now) / P_e) / s
     |z| < 1 is normal movement. |z| >= 1 counts as a divergence, but only when at least two results
     are usable and each of them on its own points the same way. For a random price, |z| >= 1 happens
     about one time in three and |z| >= 2 about one time in twenty.

P(start) is the close 90 days after the year end, when investors could know that year's figures.
Net income is left out when it is a loss, or not between half and twice its usual level at the start
or the end, because one investment gain or loss would otherwise decide the outcome.
"""
import json
import math
import statistics as st
from datetime import date, timedelta
from pathlib import Path

FILE = Path(__file__).resolve().parent.parent / "history_data.json"
WEIGHTS = {"ni": 0.40, "ebitda": 0.35, "revenue": 0.25}
BANK_WEIGHTS = {"ni": 0.70, "revenue": 0.30}
FIELDS = ("revenue", "ebitda", "ni")
REPORT_DAYS = 90
TREND = 0.05            # a change under 5% a year counts as flat
DEFAULT_YEARS = 3
USUAL = (0.5, 2.0)


def pos(x):
    return x if x is not None and x > 0 else None


def day(s):
    return date.fromisoformat(s[:10])


# ---------------------------------------------------------------- weekly prices
def pack(weekly, adjusted):
    """{friday: close} -> compact lists, one value a week, null for a missing week."""
    weeks = sorted(weekly)
    if not weeks:
        return None
    n = (day(weeks[-1]) - day(weeks[0])).days // 7 + 1
    labels = [(day(weeks[0]) + timedelta(days=7 * i)).isoformat() for i in range(n)]
    short = lambda v: None if v is None else float(f"{v:.6g}")
    return {"start": weeks[0], "close": [short(weekly.get(w)) for w in labels],
            "adj": [short(adjusted.get(w)) for w in labels]}


def put_price(long, friday, price):
    """Light intraday update: replace or add the current week."""
    if not long:
        return
    i = (day(friday) - day(long["start"])).days // 7
    for k in ("close", "adj"):
        while len(long[k]) <= i:
            long[k].append(None)
        if 0 <= i:
            long[k][i] = price


def clean(long):
    """
    Remove Yahoo's price errors from the long history.
      - One week on a wrong scale (over 3x away from both neighbours, which agree with each other).
      - Everything before a jump that cannot be a trade: under 0.1x or over 5x in one week. IDX's daily
        limits do not allow that, so an old share split or merger was never applied to the older prices.
    """
    if not long:
        return long
    out = {k: list(long[k]) for k in ("close", "adj")}
    c = out["close"]
    known = [i for i, v in enumerate(c) if v]
    for a, i, b in zip(known, known[1:], known[2:]):
        if c[a] and max(c[i] / c[a], c[a] / c[i]) > 3 and max(c[i] / c[b], c[b] / c[i]) > 3 and 0.5 < c[b] / c[a] < 2:
            c[i] = out["adj"][i] = None
    known = [i for i, v in enumerate(c) if v]
    cut = max((b for a, b in zip(known, known[1:]) if not 0.1 <= c[b] / c[a] <= 5), default=0)
    start = (day(long["start"]) + timedelta(days=7 * cut)).isoformat()
    return {"start": start, "close": c[cut:], "adj": out["adj"][cut:]}


def closes(raw):
    """[(friday, close)] from the 10-year list, or from the 5-year one when that is all there is."""
    long = clean(raw.get("long"))
    if long:
        d0 = day(long["start"])
        return [((d0 + timedelta(days=7 * i)).isoformat(), c) for i, c in enumerate(long["close"]) if c]
    return sorted(raw["weekly"].items())


def close_on(series, when):
    """Last weekly close on or before a day, at most two weeks old."""
    limit = (day(when) - timedelta(days=14)).isoformat()
    found = [x for x in series if limit <= x[0] <= when]
    return found[-1] if found else None


# ---------------------------------------------------------------- yearly results
def load():
    """Read history_data.json. Rows without a known source or with impossible values are refused."""
    try:
        data = json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        print(f"WARNING: history_data.json not used: {e}", flush=True)
        return {"sources": {}, "breaks": {}, "rows": {}}
    sources, clean = data.get("sources", {}), {}
    for code, rows in data.get("rows", {}).items():
        for year, r in rows.items():
            numbers = all(isinstance(r[k], (int, float)) and not isinstance(r[k], bool) for k in r if k != "src")
            ok = (year.isdigit() and 2000 <= int(year) <= date.today().year and numbers
                  and str(sources.get(r.get("src"), {}).get("url", "")).startswith("http")
                  and r.get("revenue", 1) > 0 and 0 < r.get("own", 1) <= 1 and 0.001 < r.get("share_ratio", 1) < 1000)
            if ok:
                clean.setdefault(code, {})[int(year)] = r
            else:
                print(f"WARNING: history_data.json: {code} {year} refused (number, year or source)", flush=True)
    return {"sources": sources, "breaks": data.get("breaks", {}), "rows": clean}


def operating_ebitda(y):
    """Operating profit + depreciation, or None. Yahoo's own EBITDA sometimes contains investment gains."""
    if y.get("ebit") is not None and y.get("depreciation") is not None:
        return y["ebit"] + abs(y["depreciation"])
    return None


def bridge(y):
    """From operating EBITDA to net income. "other" is the rest: investments, associates, currency, one-offs."""
    if y.get("ebit") is None or y.get("depreciation") is None or y.get("ni") is None or not y.get("operating", True):
        return None
    total = y["ni_total"] if y.get("ni_total") is not None else y["ni"]
    dep, interest, tax = abs(y["depreciation"]), abs(y.get("interest") or 0), y.get("tax") or 0
    return {"year": y["year"], "ebitda": y["ebit"] + dep, "depreciation": -dep, "interest": -interest, "tax": -tax,
            "other": total + tax + interest - y["ebit"], "minority": y["ni"] - total, "ni": y["ni"]}


def fx_factor(m, fx_weekly, when):
    """USD reporters: rupiah per dollar then, divided by the rate used for every year in the app."""
    if m["fin_currency"] == "IDR":
        return 1.0
    rate = close_on(sorted((fx_weekly or {}).items()), when)
    return rate[1] / m["fx"] if rate else None


def series(m, raw, history, fx_weekly):
    """All known years plus the last 12 months, oldest first, in rupiah."""
    code, bank = m["ticker"].removesuffix(".JK"), m["model"] == "bank"
    old, known = history["rows"].get(code, {}), {y["year"]: y for y in m["years"]}
    # Years that Yahoo has dropped since, kept from earlier runs.
    archive = {int(k): v for k, v in (raw.get("archive") or {}).items() if int(k) not in known}
    base = known.get(2022)
    rows = []
    for year in sorted(set(old) | set(archive) | set(known)):
        end = f"{year}-12-31"
        if year in known or year in archive:
            y = known.get(year) or archive[year]
            k = 1 if year in known else m["fx"]
            end = y["date"]
            row = {f: y[f] * k if y.get(f) is not None else None for f in ("revenue", "ni")}
            e = y.get("ebitda_plain") if year in known else operating_ebitda(y)      # known years: see choose_ebitda
            row["ebitda"] = None if bank or e is None else e * k
            total = y.get("equity_total") or (y["equity"] + (y.get("minority") or 0))
            row["own"] = min(1, y["equity"] / total) if pos(y["equity"]) and pos(total) else None
            row["shares"], row["source"] = y.get("adj_shares") or (y.get("shares") if year in archive else None), "Yahoo"
        else:
            y = old[year]
            row = {f: y[f] * m["fx"] if y.get(f) is not None else None for f in FIELDS}
            row["own"], row["source"] = y.get("own"), y["src"]
            row["shares"] = y["share_ratio"] * base["adj_shares"] if base and y.get("share_ratio") else None
        rate = fx_factor(m, fx_weekly, end)
        if rate and rate != 1:
            for f in FIELDS:
                row[f] = row[f] * rate if row[f] is not None else None
        rows.append({"year": year, "date": end, "fx_known": rate is not None, **row})
    # EBITDA from another source counts only when the recent years follow the same definition.
    if known and not any(y.get("ebitda_plain") is not None and y.get("operating") for y in m["years"][-2:]):
        for r in rows:
            if r["year"] not in known:
                r["ebitda"] = None
    first_own = next((r["own"] for r in rows if r["own"]), 1.0)
    for r in rows:
        r["own"] = r["own"] or first_own
    last = m["years"][-1]
    same = m["same"]
    until = same.get("date") or m["balance_date"]
    if same and until and until > last["date"]:
        # Only figures defined like the yearly ones; a missing one ends at the last full year.
        rows.append({"year": None, "date": until, "fx_known": True, "revenue": same.get("revenue"), "ni": same.get("ni"),
                     "ebitda": None if bank else same.get("ebitda"),
                     "own": min(1, m["equity"] / m["equity_total"]) if pos(m["equity"]) and pos(m["equity_total"]) else 1.0,
                     "shares": m["shares"], "source": "Yahoo"})
    return rows


def band_steps(m, rows, history, fx_weekly):
    """
    What one share earned, owned and sold, from the day investors could know it:
    [day, EPS, book value, EBITDA, net debt, sales]. A year counts from 90 days after its end and the
    latest quarter from 30 days after. USD reporters use the exchange rate of that time.
    """
    code, known, out = m["ticker"].removesuffix(".JK"), {y["year"]: y for y in m["years"]}, []
    for r in rows:
        if not r["year"] or not r["shares"] or not r["fx_known"]:
            continue
        n, y = r["shares"], known.get(r["year"])
        rate = (fx_factor(m, fx_weekly, r["date"]) or 1)
        if y:
            equity, ebitda, debt = y["equity"] * rate, y.get("ebitda"), (y["debt"] - y["cash"]) * rate
            ebitda = ebitda * rate if ebitda is not None else None
        else:
            equity = (history["rows"].get(code, {}).get(r["year"]) or {}).get("equity")
            equity, ebitda, debt = equity * m["fx"] * rate if equity else None, None, None
        part = lambda v: None if v is None else v / n
        out.append([(day(r["date"]) + timedelta(days=REPORT_DAYS)).isoformat(), part(r["ni"]), part(equity), part(ebitda), part(debt),
                    None if r["revenue"] is None else r["revenue"] * r["own"] / n])
    now = m["steps"][-1:]
    return [x for x in out if not now or x[0] < now[0][0]] + now


def per_share(r, field):
    """Net income already belongs to shareholders; revenue and EBITDA count only their part."""
    if r.get(field) is None or not r.get("shares"):
        return None
    return r[field] * (1 if field == "ni" else r["own"]) / r["shares"]


# ---------------------------------------------------------------- one starting year
def is_usual(rows, i, field):
    """Is this value between half and twice the median of the three nearest years?"""
    near = sorted((r for r in rows if r[field] is not None), key=lambda r: abs((day(r["date"]) - day(rows[i]["date"])).days))[:3]
    mid = st.median(r[field] for r in near)
    return mid > 0 and USUAL[0] <= rows[i][field] / mid <= USUAL[1]


def yearly(growth, years):
    return growth ** (1 / years) - 1 if growth and growth > 0 else None


def heading(rate):
    return None if rate is None else "up" if rate >= TREND else "down" if rate <= -TREND else "flat"


def measure(rows, i, prices, now, breaks, bank):
    """Steps 1 and 2 for one starting year. Returns None when the start has no price or no share count."""
    start, known_on = rows[i], (day(rows[i]["date"]) + timedelta(days=REPORT_DAYS)).isoformat()
    first = close_on(prices, known_on)
    if not first or not start["shares"] or not start["fx_known"]:
        return None
    years = (day(now["date"]) - day(first[0])).days / 365.25
    if years < 0.5:
        return None
    out = {"from": start["year"], "date0": first[0], "price0": first[1], "years": years, "k": {}}
    full = max(x for x in range(len(rows)) if rows[x]["year"])      # the last full year
    for f in (("ni", "revenue") if bank else ("ni", "ebitda", "revenue")):
        # The end is the last 12 months, or the last full year when that is not comparable.
        j = next((x for x in range(len(rows) - 1, i, -1) if rows[x][f] is not None), None)
        a, b = per_share(start, f), per_share(rows[j], f) if j and j >= full else None
        if a is None or b is None:
            continue
        x = {"start": a, "end": b, "end_year": rows[j]["year"], "growth": b / a if a > 0 and b > 0 else None, "why": None}
        limit = breaks.get(f)
        if limit and start["year"] < limit[0]:
            x["why"], x["growth"] = limit[1], None
        elif a <= 0 or b <= 0:
            x["why"] = "Rugi, jadi pertumbuhannya tidak bisa dihitung"
        elif f != "revenue" and not (is_usual(rows, i, f) and is_usual(rows, j, f)):
            x["why"] = "Tidak wajar di awal atau di akhir (di luar 0,5 sampai 2 kali biasanya)"
        elif not 0.1 < b / a < 10:
            x["why"] = "Berubah lebih dari 10 kali"
        line = [per_share(r, f) for r in rows[i:j + 1]]
        line = [v for v in line if v is not None]
        x["rises"], x["steps"] = sum(q > p for p, q in zip(line, line[1:])), len(line) - 1
        x["rate"] = yearly(x["growth"], years)
        if limit and start["year"] < limit[0]:
            x["trend"] = None
        elif a > 0 and b > 0:
            x["trend"] = heading(x["rate"])
        else:
            x["trend"] = "down" if b < a else "up"
        out["k"][f] = x
    weights = BANK_WEIGHTS if bank else WEIGHTS
    used = {f: weights[f] for f, x in out["k"].items() if x["growth"] and not x["why"]}
    total = sum(used.values())
    if not used:
        return None
    for f in used:
        out["k"][f]["weight"] = used[f] / total
    out["growth"] = math.exp(sum(w / total * math.log(out["k"][f]["growth"]) for f, w in used.items()))
    out["theory"] = first[1] * out["growth"]
    out["price_rate"] = yearly(now["price"] / first[1], years)
    return out


def judge(x, now, market, beta, vol):
    """Steps 3 to 6, the pattern and the verdict."""
    x["market"], x["beta"], x["vol"] = market, beta, vol
    x["expected"] = x["theory"] * market ** beta
    x["gap"] = now["price"] / x["expected"] - 1
    x["normal"] = vol * math.sqrt(x["years"])
    x["z"] = math.log(now["price"] / x["expected"]) / x["normal"]
    ni, ebitda, revenue = (x["k"].get(f, {}).get("trend") for f in ("ni", "ebitda", "revenue"))
    if ni == "up" and not x["k"]["ni"].get("weight"):
        ni = None       # from a loss to a tiny profit is not "profit is growing"
    price = heading(x["price_rate"])
    if price == "down":
        kind = ("profit_up" if ni == "up" else "below_ebitda" if revenue == "up" and ni == "down" and ebitda in ("up", "flat")
                else "margin" if revenue == "up" and ni == "down" else "holding" if revenue == "up" or ni == "flat"
                else "both_down" if ni == "down" else "unclear")
    elif price == "up":
        kind = "price_only" if ni == "down" else "both_up" if ni == "up" else "unclear"
    else:
        kind = "lagging" if ni == "up" else "unclear"
    x["price_trend"], x["pattern"] = price, kind
    # Each usable result on its own must agree before it is called a divergence.
    alone = [math.log(now["price"] / (x["price0"] * k["growth"] * market ** beta)) for k in x["k"].values() if k.get("weight")]
    agree = all(a < 0 for a in alone) or all(a > 0 for a in alone)
    x["agree"], x["measures"] = agree, len(alone)
    x["signal"] = "none" if abs(x["z"]) < 1 or not agree or len(alone) < 2 else "behind" if x["z"] < 0 else "ahead"
    return x


def build(metrics, cache, history, fx_weekly, blocked):
    """Every stock from every possible starting year. The market factor needs all stocks first."""
    found = {}
    for m in metrics:
        if blocked(m):
            continue
        raw, code = cache[m["ticker"]], m["ticker"].removesuffix(".JK")
        rows, prices = series(m, raw, history, fx_weekly), closes(raw)
        now = {"price": m["price"], "date": m["price_date"]}
        breaks, bank = history["breaks"].get(code, {}), m["model"] == "bank"
        starts = {}
        for i, r in enumerate(rows):
            if r["year"]:
                x = measure(rows, i, prices, now, breaks, bank)
                if x:
                    starts[r["year"]] = x
        found[code] = {"m": m, "rows": rows, "now": now, "starts": starts, "breaks": breaks, "prices": prices, "raw": raw,
                       "steps": band_steps(m, rows, history, fx_weekly)}
    market = {}
    for year in sorted({y for f in found.values() for y in f["starts"]}):
        ratios = [f["now"]["price"] / f["starts"][year]["theory"] for f in found.values() if year in f["starts"]]
        if len(ratios) >= 20:
            market[year] = {"factor": st.median(ratios), "stocks": len(ratios)}
    # With fewer than 20 stocks there is no typical stock. Those years are not adjusted, and say so.
    out = {}
    for code, f in found.items():
        m, vol = f["m"], f["m"].get("volatility")
        if vol:
            for year, x in f["starts"].items():
                judge(x, f["now"], market.get(year, {}).get("factor", 1.0), m["beta"], vol)
                x["market_known"] = year in market
        out[code] = {"rows": f["rows"], "now": f["now"], "starts": f["starts"] if vol else {}, "breaks": f["breaks"],
                     "bridge": [b for b in (bridge(y) for y in m["years"]) if b] if m["model"] != "bank" else [],
                     "bank": m["model"] == "bank", "usd": m["fin_currency"] != "IDR", "_prices": f["prices"], "_raw": f["raw"], "_steps": f["steps"]}
    return out, market


def default_start(d):
    """The starting year closest to three years ago."""
    return min(d["starts"], key=lambda y: (abs(d["starts"][y]["years"] - DEFAULT_YEARS), -y), default=None)


def summary(d):
    """The few figures the lists need."""
    y = default_start(d)
    if y is None:
        return None
    x = d["starts"][y]
    keep = ("from", "years", "gap", "z", "signal", "pattern", "price_rate", "price_trend", "measures")
    return {**{k: x[k] for k in keep}, **{f: {"trend": k["trend"], "rate": k["rate"]} for f, k in x["k"].items()}}


def table(found, market):
    """All stocks for every starting year, so that the market factor can be checked and lists can be made."""
    years = {}
    for code, d in found.items():
        for y, x in d["starts"].items():
            years.setdefault(y, []).append({
                "code": code, **{k: x[k] for k in ("date0", "price0", "years", "growth", "theory", "beta", "vol", "expected",
                                                   "gap", "z", "signal", "pattern", "price_rate", "measures", "agree")},
                "price1": d["now"]["price"], "ratio": d["now"]["price"] / x["theory"],
                "until": d["rows"][-1]["date"],      # end of the latest results used
                "trend": {f: [k["trend"], k["rate"], k["growth"]] for f, k in x["k"].items()}})
    return {"market": market, "years": years}


def for_app(d, sources):
    """The file for one stock page: 10 years of prices and results, and every step of the formula."""
    raw, p = d["_raw"], d["_prices"]
    long = clean(raw.get("long"))
    used = {r["source"] for r in d["rows"]} - {"Yahoo"}
    return {"prices": long or {"start": p[0][0], "close": [c for _, c in p], "adj": None, "dates": [x for x, _ in p]},
            "rows": d["rows"], "now": d["now"], "bank": d["bank"], "usd": d["usd"], "bridge": d["bridge"], "breaks": d["breaks"],
            "steps": d["_steps"], "cash": d.get("cash"), "starts": d["starts"], "default": default_start(d), "sources": {k: sources[k] for k in used if k in sources}}


# ---------------------------------------------------------------- did it work before?
def track_record(found, metrics, horizons=(26, 52), step=4, span=2):
    """
    Every four weeks in the past: compare the latest yearly report known then with the one two years
    before it, find the stocks that were behind or ahead, and follow them for half a year and a year.
    Uses only prices and reports known in that week. Limits: today's list of stocks, no dividends,
    today's beta, a short period and overlapping weeks.
    """
    info = {m["ticker"].removesuffix(".JK"): m for m in metrics}
    prices = {c: dict(f["_prices"]) for c, f in found.items()}
    weeks = sorted({w for p in prices.values() for w in p})
    hits = {(s, h): [] for s in ("behind", "ahead") for h in horizons}
    names, since = {k: set() for k in hits}, None
    for w in range(len(weeks) - 1 - min(horizons), 60, -step):
        week, batch = weeks[w], {}
        for c, f in found.items():
            if week not in prices[c]:
                continue
            rows = [r for r in f["rows"] if r["year"] and (day(r["date"]) + timedelta(days=REPORT_DAYS)).isoformat() <= week]
            if len(rows) < span + 1:
                continue
            past = [(a, b) for a, b in f["_prices"] if a <= week]
            now = {"price": prices[c][week], "date": week}
            x = measure(rows, len(rows) - 1 - span, past, now, f["breaks"], f["bank"])
            returns = [math.log(b / a) for (_, a), (_, b) in zip(past[-157:], past[-156:])]
            if x and len(returns) >= 52 and st.pstdev(returns) > 0:
                batch[c] = (x, now, st.pstdev(returns) * math.sqrt(52))
        if len(batch) < 40:
            continue
        factor = st.median(now["price"] / x["theory"] for x, now, _ in batch.values())
        flags = {c: judge(x, now, factor, info[c]["beta"], vol)["signal"] for c, (x, now, vol) in batch.items()}
        for h in horizons:
            if w + h >= len(weeks):
                continue
            gain = {c: prices[c][weeks[w + h]] / prices[c][week] - 1 for c in batch if weeks[w + h] in prices[c]}
            if len(gain) < 40:
                continue
            typical, since = st.median(gain.values()), week
            for c, g in gain.items():
                if flags[c] != "none":
                    hits[flags[c], h].append(g - typical)
                    names[flags[c], h].add(c)
    return {"since": since, "groups": {s: {str(h): {"cases": len(hits[s, h]), "stocks": len(names[s, h]),
            "beat": sum(g > 0 for g in hits[s, h]) / len(hits[s, h]), "median": st.median(hits[s, h])}
            for h in horizons if len(names[s, h]) >= 10} for s in ("behind", "ahead")}}
