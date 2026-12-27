import json,sys,time
sys.path.insert(0,"scripts")
import yfinance as yf
import fetch_data as F
def full(df):
    if df is None or df.empty: return {}
    return {str(c)[:10]:{str(i).replace(" ",""):float(df.at[i,c]) for i in df.index if df.at[i,c]==df.at[i,c] and df.at[i,c] is not None} for c in df.columns}
out={}
for i in json.load(open("tickers.json"))["stocks"]:
    t=i["ticker"];tk=yf.Ticker(t);r={}
    for k,fn in (("cf",lambda:tk.cashflow),("bs",lambda:tk.balance_sheet),("inc",lambda:tk.income_stmt),("tcf",lambda:tk.ttm_cash_flow),("qbs",lambda:tk.quarterly_balance_sheet)):
        try:r[k]=full(F.with_retry(fn,t+k,3))
        except Exception as e:r[k]={"error":{}}
    out[t]=r;time.sleep(.4)
json.dump(out,open("probe/out2.json","w"))
