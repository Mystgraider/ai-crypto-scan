"""Re-score one shard of recorded SHORT signals. Read-only for live state."""
import sys
import tempfile
from datetime import datetime, timedelta, timezone

from loaders.market_data_loader import MarketDataLoader
from research_audit.rescore import rescore
from storage import signal_logger

FIELDS = ("timestamp", "symbol", "grade", "btc_regime", "mtf_status", "rrce_risk_contract")

if __name__ == "__main__":
    shard, total = int(sys.argv[1]), int(sys.argv[2])
    cutoff = datetime.now(timezone.utc) - timedelta(hours=72)
    rows = [r for r in signal_logger.load_signals() if r.get("direction") == "SHORT"
            and datetime.fromisoformat(r["timestamp"]) < cutoff][shard::total]
    loader = MarketDataLoader()
    with tempfile.TemporaryDirectory() as tmp:
        results = rescore(loader, rows, f"{tmp}/signals.csv")
    for old, new, state in results:
        new = new or {}
        sl = old.get("initial_sl") or old["sl"]
        print("ROW|" + "|".join([old.get(k, "") for k in FIELDS] + [
            state, old["status"], old["entry"], sl, new.get("realized_r", ""),
            "1" if new.get("tp1_hit_at") else "0"]))
