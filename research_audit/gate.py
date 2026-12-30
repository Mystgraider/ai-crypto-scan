import numpy as np
import pandas as pd

from indicators.indicators import Indicators
from loaders.market_data_loader import MarketDataLoader

COLS = "x ts sym grade regime mtf contract state old entry sl r tp1".split()
H4 = pd.Timedelta("4h")

d = pd.read_csv("research_audit/short_rows.txt", sep="|", names=COLS, dtype=str, keep_default_na=False)
d["ts"] = pd.to_datetime(d.ts, utc=True, format="ISO8601")
d = d[d.ts >= "2026-10-01"].copy()
loader = MarketDataLoader()
d["rsi4h"] = np.nan
for symbol, group in d.groupby("sym"):
    try:
        since = int((group.ts.min() - 250 * H4).timestamp() * 1000)
        until = int(group.ts.max().timestamp() * 1000)
        df = Indicators.apply(loader.get_ohlcv_since(symbol, "4h", since, until))
    except Exception as exc:
        print("SKIP", symbol, type(exc).__name__)
        continue
    closes = (df.timestamp + H4).reset_index(drop=True)
    pos = closes.searchsorted(group.ts, side="right") - 1
    for index, p in zip(group.index, pos):
        # The last closed candle must be the immediately preceding one.
        if p >= 14 and d.at[index, "ts"] - closes.iloc[p] < H4:
            d.at[index, "rsi4h"] = df.rsi.iloc[p]

print("GATE coverage", int(d.rsi4h.notna().sum()), "of", len(d))
d = d.dropna(subset=["rsi4h"])
d["allowed"] = d.rsi4h >= 50
c = d[d.state.isin(["SL_HIT", "TP3_HIT"])].copy()
for k in ("r", "entry", "sl"):
    c[k] = c[k].astype(float)
c["net"] = c.r - 0.0012 / ((c.sl - c.entry).abs() / c.entry)
c["day"] = c.ts.dt.tz_convert("Asia/Manila").dt.date
c["month"] = c.ts.dt.strftime("%m")


def show(label, g):
    print("GATE", label, "n", len(g), "tp3%", round(100 * (g.state == "TP3_HIT").mean(), 1),
          "net", round(g.net.mean(), 3))


for flag, name in ((True, "allowed"), (False, "rejected")):
    part = c[c.allowed == flag]
    show(name, part)
    for month, g in part.groupby("month"):
        show(f"{name} month {month}", g)

a = c.assign(an=c.allowed.astype(int), rn=(~c.allowed).astype(int),
             ar=c.net * c.allowed, rr=c.net * ~c.allowed)
days = a.groupby("day")[["ar", "an", "rr", "rn"]].sum().to_numpy()
rng = np.random.default_rng(1)
s = days[rng.integers(0, len(days), (4000, len(days)))].sum(axis=1)
diff = s[:, 0] / s[:, 1] - s[:, 2] / s[:, 3]
print("GATE diff", round(c[c.allowed].net.mean() - c[~c.allowed].net.mean(), 3),
      "ci", np.round(np.quantile(diff, [0.025, 0.975]), 3))

top = d[d.allowed].sort_values("ts")
top = top.groupby(top.ts.dt.tz_convert("Asia/Manila").dt.date).head(3)
show("first3_per_day_with_gate", c[c.index.isin(top.index)])
