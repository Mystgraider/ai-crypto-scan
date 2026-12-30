"""Re-score recorded LONG signals with the fixed tracker. Read-only for live state."""
import csv
import json
import statistics
import tempfile
from datetime import datetime, timedelta, timezone

from storage import signal_logger
from tracker import signal_tracker as st


def rescore(loader, rows, path):
    signal_logger.SIGNALS_FILE = path
    reset = []
    for row in rows:
        row = dict(row)
        row.update(status="OPEN", sl=row.get("initial_sl") or row["sl"])
        for key in ("tp1_hit_at", "tp2_hit_at", "tp3_hit_at", "exit_at", "exit_price", "realized_r"):
            row[key] = ""
        reset.append(row)

    now = datetime.now(timezone.utc)
    tracker = st.SignalTracker.__new__(st.SignalTracker)
    tracker.loader = loader
    results = []
    for old, row in zip(rows, reset):
        with open(path, "w", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=signal_logger.FIELDNAMES, extrasaction="ignore")
            writer.writeheader()
            writer.writerow(row)
        try:
            ts = tracker._parse_signal_timestamp(row["timestamp"])
            first = tracker._first_candle_open(ts)
            end = min(now, ts + timedelta(hours=st.SIGNAL_EXPIRY_HOURS))
            df = loader.get_ohlcv_since(row["symbol"], "5m", tracker._ms(first), tracker._ms(end))
            candles = [(c.timestamp.to_pydatetime(), float(c.high), float(c.low), float(c.close))
                       for c in df.itertuples(index=False)]
            tracker._replay(row, ts, candles, now)
        except Exception as exc:
            results.append((old, None, f"error:{type(exc).__name__}"))
            continue
        new = signal_logger.load_signals()[0]
        state = new["status"]
        if state == "EXPIRED" and datetime.fromisoformat(new["exit_at"]) >= now:
            state = None  # history incomplete, outcome unknown
        results.append((old, new if state else None, state or "no_data"))
    return results


def summarize(results, fee=0.0012):
    scored = []
    for old, new, _ in results:
        if not new or new["status"] not in ("SL_HIT", "TP3_HIT"):
            continue
        entry = float(new["entry"])
        risk = (entry - float(new.get("initial_sl") or old["sl"])) / entry
        r = float(new["realized_r"])
        scored.append((old, new, r, r - fee / risk))

    def block(items):
        if not items:
            return {"n": 0}
        return {
            "n": len(items),
            "tp3_pct": round(100 * sum(n["status"] == "TP3_HIT" for _, n, _, _ in items) / len(items), 1),
            "tp1_pct": round(100 * sum(bool(n["tp1_hit_at"]) for _, n, _, _ in items) / len(items), 1),
            "avg_r": round(statistics.mean(i[2] for i in items), 3),
            "avg_r_after_fee": round(statistics.mean(i[3] for i in items), 3),
        }

    states = {}
    for _, _, state in results:
        states[state] = states.get(state, 0) + 1
    out = {"signals": len(results), "states": states, "all": block(scored)}
    for field in ("grade", "btc_regime", "mtf_status", "rrce_risk_contract"):
        keys = sorted({i[0].get(field) or "-" for i in scored})
        out[field] = {k: block([i for i in scored if (i[0].get(field) or "-") == k]) for k in keys}
    out["month"] = {m: block([i for i in scored if i[0]["timestamp"][:7] == m])
                    for m in sorted({i[0]["timestamp"][:7] for i in scored})}
    pairs = [(o["status"], n["status"]) for o, n, _, _ in scored if o["status"] in ("SL_HIT", "TP3_HIT")]
    out["old_vs_new"] = {f"{a}->{b}": pairs.count((a, b)) for a, b in sorted(set(pairs))}
    return out


if __name__ == "__main__":
    from loaders.market_data_loader import MarketDataLoader

    rows = [r for r in signal_logger.load_signals() if r.get("direction") == "LONG"]
    loader = MarketDataLoader()
    with tempfile.TemporaryDirectory() as tmp:
        results = rescore(loader, rows, f"{tmp}/signals.csv")
    print("AUDIT_JSON " + json.dumps(summarize(results)))
