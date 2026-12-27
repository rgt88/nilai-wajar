import json,sys,time
sys.path.insert(0,"scripts")
import yfinance as yf
import fetch_data as F
F_={**F.INCOME_FIELDS,"ebitda_raw":["EBITDA"],"ebit_raw":["EBIT"],"unusual":["TotalUnusualItems"]}
out={}
for i in json.load(open("tickers.json"))["stocks"]:
    t=i["ticker"];tk=yf.Ticker(t);r={}
    for k,fn in (("ttm",lambda:tk.ttm_income_stmt),("q",lambda:tk.quarterly_income_stmt),("cq",lambda:tk.quarterly_cashflow)):
        try:r[k]=F.statement_to_dict(F.with_retry(fn,t+k,3),{**F_,"dep_cf":["DepreciationAndAmortization"]})
        except Exception as e:r[k]={"error":repr(e)[:200]}
    out[t]=r;time.sleep(.4)
json.dump(out,open("probe/out.json","w"))
