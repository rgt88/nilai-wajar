"""
Is the reported profit backed by cash? Seven checks on figures that outsiders can confirm: customers,
tax office, banks and shareholders all have their own record of the money.

Each check gives "ok", "look" (needs an explanation) or "off" (does not match), or None when the figures
are missing or the check says nothing for this kind of company. Sums run over all full years that Yahoo
has, because one year can be dressed up by paying suppliers late or selling receivables.
A warning is not proof of manipulation: expansion, new shares, mergers and accounting rules can cause it.
"""
WEIGHT = {None: -1, "ok": 0, "look": 1, "off": 2}


def total(years, *fields):
    """Sum over all years of the first field that a year has; None when any year has none of them."""
    values = [next((y[f] for f in fields if y.get(f) is not None), None) for y in years]
    return sum(values) if values and None not in values else None


def some(years, field):
    return sum(y.get(field) or 0 for y in years)


def grade(value, ok, look):
    return "ok" if value >= ok else "look" if value >= look else "off"


def assess(m):
    """All checks for one company, or None for banks and insurers, where cash is the raw material."""
    if m["model"] == "bank":
        return None
    years = [y for y in m["years"] if y.get("ocf") is not None and y.get("revenue")]
    if len(years) < 2:
        return None
    profit = total(years, "ni_total", "ni")
    # Interest paid can be booked under financing. It is moved to operations, so companies can be compared.
    cash_in = total(years, "ocf") + some(years, "interest_cff")
    free = cash_in + some(years, "capex")
    paid = -some(years, "dividends_paid")
    out = {"from": years[0]["year"], "to": years[-1]["year"], "checks": {}}

    def add(key, status, **numbers):
        out["checks"][key] = {"status": status, **numbers}

    # 1. Money received from customers against revenue. It includes 11% VAT, so about 1.0 to 1.1 is normal.
    received, revenue = total(years, "received"), total(years, "revenue")
    if received is None:
        add("customers", None)
    elif m["industry"] == "Infrastructure Operations":      # toll roads book construction as revenue without cash
        add("customers", None, ratio=received / revenue, toll=True)
    else:
        add("customers", grade(received / revenue, 0.95, 0.85), ratio=received / revenue)

    # 2. Operating cash against profit. It should be higher, because depreciation costs no cash.
    if profit is None:
        add("profit", None)
    elif profit <= 0:
        add("profit", "ok" if cash_in > 0 else "look", cash=cash_in, profit=profit, ratio=None)
    else:
        status = grade(cash_in / profit, 0.95, 0.7)
        if status == "off" and m["model"] == "property":        # buying land counts as operating cash out
            status = "look"
        add("profit", status, cash=cash_in, profit=profit, ratio=cash_in / profit)

    # 3. Were dividends paid from free cash flow? Never "off": it says who paid, not whether profit is real.
    add("dividends", "ok" if free > 0 and free >= 0.95 * paid else "look", free=free, paid=paid)

    # 4. Tax paid in cash against profit before tax. Never "off": tax holidays, gains taxed elsewhere and
    #    Yahoo's netting of refunds can all make it low.
    tax, pretax = total(years, "tax_paid"), total(years, "pretax")
    if tax is None or pretax is None or pretax <= 0:
        add("tax", None)
    else:
        add("tax", "ok" if -tax / pretax >= 0.12 else "look", ratio=-tax / pretax)

    # 5. Interest earned on the cash. Real deposits earn something. Only when cash matters.
    balances = [y["cash"] for y in m["years"] if y.get("cash")]
    interest = some(years, "interest_received") + some(years, "interest_received_inv")
    known = any(y.get("interest_received") is not None or y.get("interest_received_inv") is not None for y in years)
    share = balances[-1] / m["years"][-1]["assets"] if balances and m["years"][-1].get("assets") else 0
    if not known or share < 0.05:
        add("interest", None, share=share)
    else:
        rate = interest / len(years) / (sum(balances) / len(balances))
        add("interest", "ok" if rate >= 0.01 else "look", ratio=rate, share=share)

    # 6. Receivables and stock in days of sales and of costs: do they grow faster than the business?
    def days(y, field, base):
        return y[field] / abs(y[base]) * 365 if y.get(field) is not None and y.get(base) else None

    parts, worst = {}, None
    for name, field, base, limit in (("receivables", "receivables", "revenue", 1), ("stock", "inventory", "cost", 2)):
        a, b = days(years[0], field, base), days(years[-1], field, base)
        if a is None or b is None or max(a, b) > 1000 or (name == "stock" and m["model"] == "property"):
            continue
        parts[name] = [a, b]
        more, times = b - a, b / a if a > 0 else 9
        status = "off" if more >= 25 * limit and times >= 1.6 else "look" if more >= 12 * limit and times >= 1.3 else "ok"
        if WEIGHT[status] > WEIGHT[worst]:
            worst = status
    add("working", worst, **parts)

    # 7. What is left of book value without the assets that are hardest to check?
    now = {**m["years"][-1], **{k: v for k, v in m["balance"].items() if v is not None}}
    soft = {k: now.get(k) or 0 for k in ("intangibles", "other_receivables", "deferred_tax")}
    if (now.get("equity") or 0) > 0:
        rest, n = now["equity"] - sum(soft.values()), m["shares"]
        add("hard", "ok" if sum(soft.values()) < 0.3 * now["equity"] else "look", book=now["equity"] / n, hard=rest / n,
            **{k: v / n for k, v in soft.items()})
    else:
        add("hard", None)

    graded = [c["status"] for c in out["checks"].values() if c["status"]]
    off, look = graded.count("off"), graded.count("look")
    out["count"] = {"ok": graded.count("ok"), "look": look, "off": off, "of": len(graded)}
    main = [out["checks"][k]["status"] for k in ("customers", "profit")]
    out["label"] = ("unknown" if len(graded) < 4 else "off" if "off" in main else "look" if off or look >= 2 else "backed")
    out["years"] = [{"year": y["year"], "profit": y.get("ni_total") if y.get("ni_total") is not None else y["ni"],
                     "cash": y["ocf"] + (y.get("interest_cff") or 0),
                     "free": y["ocf"] + (y.get("interest_cff") or 0) + (y.get("capex") or 0), "paid": -(y.get("dividends_paid") or 0)}
                    for y in years]
    return out
