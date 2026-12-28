"""
Is a company worth a serious look, and why? Five questions in a fixed order. Each uses only figures that
can be checked by hand, and the same rules are replayed on past years to see whether they helped.

  1. real    Does it truly make money?  Profit in total, operating cash of at least 70% of it, and cash left
             after investment. Banks: a profit in every year and bad loans of 5% at most.
  2. enough  Is that enough for the risk?  Three-year average return on equity above the cost of equity.
  3. price   Is the price fair for it?  Profit / market value above the 10-year government bond yield, and
             average cash left / market value of 5% or more (not for banks).
  4. strong  Can it survive a bad year?  Net debt under 2.5 times EBITDA. Banks: equity of 10% of assets.
  5. trend   Is it holding up?  Profit no more than 5% below the year before and no quarter that fell over 30%.

The result is never "buy". It says what to study next and what would change the answer.
"""
import statistics as st
from datetime import timedelta

import divergence as dv

FREE_YIELD, DEBT_LIMIT, CASH_LIMIT, BANK_EQUITY, FALL = 0.05, 2.5, 0.7, 0.10, 0.05


def questions(m, years, price, bond, ni_now=None, trend=None, npl=None, balance=None):
    """The five answers for one company at one price. `years` are the full years known at that moment."""
    last, bank, n = years[-1], m["model"] == "bank", years[-1]["adj_shares"]
    now = balance or last
    out = {}
    profit = sum(y["ni_total"] if y.get("ni_total") is not None else y["ni"] for y in years)
    if bank:
        good = all(y["ni"] > 0 for y in years) and (npl is None or npl <= 5)
        out["real"] = {"ok": good, "profit": profit, "npl": npl, "years": len(years)}
        free = None
    elif any(y.get("ocf") is None for y in years):
        out["real"], free = {"ok": None}, None
    else:
        cash = sum(y["ocf"] + (y.get("interest_cff") or 0) for y in years)
        left = cash + sum(y.get("capex") or 0 for y in years)
        out["real"] = {"ok": profit > 0 and cash >= CASH_LIMIT * profit and left > 0, "profit": profit, "cash": cash,
                       "free": left, "years": len(years)}
        free = left / len(years) * m["parent_share"] / n
    recent = years[-3:]
    roe = st.mean(y["ni"] / y["equity"] for y in recent) if all(y["equity"] > 0 for y in recent) else None
    out["enough"] = {"ok": roe is not None and roe >= m["coe"], "roe": roe, "cost": m["coe"]}

    eps = (last["ni"] if ni_now is None else min(last["ni"], ni_now)) / n
    ok = eps / price >= bond and (bank or (free is not None and free / price >= FREE_YIELD))
    # The highest price at which this answer would still be yes.
    limit = min([eps / bond] + ([] if bank else [free / FREE_YIELD] if free is not None else [0]))
    out["price"] = {"ok": ok if bank or free is not None else None, "earnings": eps / price, "bond": bond,
                    "free": free / price if free is not None else None, "limit": limit if limit > 0 else None}

    debt = (now.get("debt") or 0) - (now.get("cash") or 0)
    if bank:
        ratio = now["equity"] / now["assets"] if now.get("assets") else None
        out["strong"] = {"ok": None if ratio is None else ratio >= BANK_EQUITY, "equity": ratio}
    else:
        ebitda = last.get("ebitda")
        ratio = debt / ebitda if ebitda and ebitda > 0 else None
        out["strong"] = {"ok": True if debt <= 0 else None if ebitda is None else ratio is not None and ratio < DEBT_LIMIT,
                         "ratio": ratio, "net_cash": debt <= 0}
    if trend is None:
        change = last["ni"] / years[-2]["ni"] - 1 if years[-2]["ni"] > 0 else None
        trend = {"ok": change >= -FALL if change is not None else last["ni"] > 0, "change": change, "quarter": None}
    out["trend"] = trend
    return out


def verdict(q):
    ok = {k: v["ok"] for k, v in q.items()}
    if None in (ok["real"], ok["price"]):
        return "unknown"
    if not ok["real"]:
        return "unproven"
    sound = ok["enough"] and ok["strong"]
    if sound and ok["price"]:
        return "study" if ok["trend"] else "falling"
    return "pricey" if sound else "reason" if ok["price"] else "no"


def assess(m, bond):
    years = m["years"][-4:]
    if len(years) < 2:
        return None
    last, same = years[-1], m["same"].get("ni")
    change = same / last["ni"] - 1 if same is not None and last["ni"] > 0 else None
    if change is None and years[-2]["ni"] > 0:
        change = last["ni"] / years[-2]["ni"] - 1
    quarter = m.get("q_earnings_growth")
    trend = {"ok": (change is None or change >= -FALL) and (quarter is None or quarter >= -0.30) and (m["net_income"] or 0) > 0,
             "change": change, "quarter": quarter, "since": years[-1]["year"] if same is not None else years[-2]["year"]}
    npl = m["manual"].get("npl_pct") or []
    balance = {**last, **{k: v for k, v in m["balance"].items() if v is not None}}
    q = questions(m, years, m["price"], bond, m["net_income"], trend, npl[-1]["value"] if npl else None, balance)
    if m["model"] != "bank" and m.get("net_debt_ebitda") is not None and (m.get("ebitda") or 0) > 0:      # the figure shown elsewhere
        q["strong"]["ratio"] = m["net_debt_ebitda"]
        q["strong"]["ok"] = q["strong"]["net_cash"] or m["net_debt_ebitda"] < DEBT_LIMIT
    return {"verdict": verdict(q), "q": q, "yes": sum(v["ok"] is True for v in q.values())}


def track_record(metrics, cache, bond, today):
    """
    Replay on every April for which two yearly reports exist, dividends included, against the typical stock.
    Limits: today's list of stocks (failed companies are missing), today's cost of equity and bond yield.
    """
    out = []
    for year in range(int(today[:4]) - 3, int(today[:4]) + 1):
        start = f"{year}-04-05"
        end = min((dv.day(start) + timedelta(days=364)).isoformat(), today)
        if (dv.day(end) - dv.day(start)).days < 180:
            continue
        rows = []
        for m in metrics:
            raw, years = cache[m["ticker"]], [y for y in m["years"] if y["year"] < year]
            long = dv.clean(raw.get("long"))
            if not long or len(years) < 2 or years[-1]["year"] != year - 1:
                continue
            week = lambda k: [((dv.day(long["start"]) + timedelta(days=7 * i)).isoformat(), v) for i, v in enumerate(long[k]) if v]
            paid, a, b = dv.close_on(week("close"), start), dv.close_on(week("adj"), start), dv.close_on(week("adj"), end)
            if not (paid and a and b):
                continue
            q = questions(m, years, paid[1], bond)
            if verdict(q) != "unknown":
                rows.append((all(q[k]["ok"] for k in ("real", "enough", "price", "strong")), b[1] / a[1] - 1))
        if len(rows) < 40:
            continue
        typical = st.median(r for _, r in rows)
        part = lambda flag: (lambda v: {"stocks": len(v), "median": st.median(v), "beat": sum(x > typical for x in v) / len(v),
                                        "lost": sum(x < -0.3 for x in v) / len(v)} if len(v) >= 10 else None)([r for f, r in rows if f == flag])
        out.append({"from": start, "to": end, "typical": typical, "pass": part(True), "rest": part(False)})
    return out
