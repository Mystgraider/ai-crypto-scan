"""Limit performance stats to signals with trustworthy outcomes."""

from datetime import datetime


def signals_since(signals: list[dict], since: str | None) -> list[dict]:
    """Return signals created at or after ``since``; all of them when unset."""
    if not since:
        return signals
    cutoff = datetime.fromisoformat(since)
    kept = []
    for signal in signals:
        try:
            if datetime.fromisoformat(signal.get("timestamp", "")) >= cutoff:
                kept.append(signal)
        except (TypeError, ValueError):
            continue
    return kept
