import ccxt, pandas as pd
from storage.telemetry import market_snapshot
ex = ccxt.bitget({"options": {"defaultType": "swap"}})
ex.load_markets()
for s in ["BTC/USDT:USDT", "ETH/USDT:USDT", "DOGE/USDT:USDT"]:
    print(s, market_snapshot(ex, s))
