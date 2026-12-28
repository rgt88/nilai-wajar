import json,subprocess,sys
subprocess.run([sys.executable,"scripts/fetch_data.py","--mode","auto"],check=True)
json.dump(json.load(open("data/cache.json"))["stocks"].get("GMFI.JK"),open("probe/gmfi.json","w"))
