"""Bitget-only historical market data provider for research replay.

All methods fail closed on missing or incomplete data. No exchange fallback,
synthetic observations, or cross-exchange symbol substitution is permitted.
"""
from __future__ import annotations

import time
from datetime import timedelta

import ccxt
import pandas as pd
import requests


class BitgetHistoricalData:
    CANDLE_LIMIT = 100
    OI_TIMEFRAME = "1h"
    FUNDING_LIMIT = 100

    def __init__(self, exchange=None, sleep=time.sleep):
        self._injected_exchange = exchange is not None
        self.exchange = exchange or ccxt.bitget({
            "enableRateLimit": True,
            "options": {"defaultType": "swap", "fetchCurrencies": False},
        })
        self.sleep = sleep

    @staticmethod
    def _symbol(symbol: str) -> str:
        if not isinstance(symbol, str) or not symbol.endswith("/USDT:USDT"):
            raise ValueError(f"unsupported_bitget_perpetual_symbol:{symbol}")
        return symbol

    @staticmethod
    def _utc(ms: int) -> pd.Timestamp:
        return pd.to_datetime(int(ms), unit="ms", utc=True)

    @staticmethod
    def _require_range(frame, start_ms, end_ms, label, interval=None, start_tolerance=None):
        if frame.empty:
            raise RuntimeError(f"empty_bitget_{label}")
        frame = frame.sort_values("timestamp").drop_duplicates("timestamp").reset_index(drop=True)
        lower, upper = BitgetHistoricalData._utc(start_ms), BitgetHistoricalData._utc(end_ms)
        frame = frame[(frame.timestamp >= lower) & (frame.timestamp <= upper)].reset_index(drop=True)
        if frame.empty:
            raise RuntimeError(f"no_bitget_{label}_in_requested_range")
        if interval is not None:
            delta = pd.Timedelta(interval)
            expected = pd.date_range(start=lower.ceil(delta), end=upper.floor(delta), freq=delta)
            missing = expected.difference(pd.DatetimeIndex(frame.timestamp))
            if len(missing):
                raise RuntimeError(f"bitget_{label}_coverage_gap:{missing[0].isoformat()}")
        tolerance = start_tolerance if start_tolerance is not None else (pd.Timedelta(interval) if interval else pd.Timedelta(0))
        if frame.timestamp.iloc[0] > lower + tolerance:
            raise RuntimeError(f"bitget_{label}_starts_after_requested_range")
        return frame

    def fetch_klines(self, symbol: str, timeframe: str, start_ms: int, end_ms: int):
        symbol = self._symbol(symbol)
        if timeframe not in {"5m", "15m", "1h", "4h"}:
            raise ValueError(f"unsupported_bitget_timeframe:{timeframe}")
        if end_ms <= start_ms:
            raise ValueError("invalid_bitget_candle_range")
        rows = []
        cursor = int(start_ms)
        end_ms = int(end_ms)
        step = int(pd.Timedelta(timeframe).total_seconds() * 1000)
        # Bitget history-candle queries are bounded to <=90 days; paginate
        # within each bounded window and never bridge missing observations.
        # Keep the exclusive REST query span (startTime=cursor-1 through
        # endTime=window_end+step) within Bitget's 90-day maximum.
        max_window = 90 * 24 * 60 * 60 * 1000 - 1
        while cursor <= end_ms:
            window_end = min(int(end_ms), cursor + max_window - step)
            page_cursor = cursor
            while page_cursor <= window_end:
                if self._injected_exchange:
                    batch = self.exchange.fetch_ohlcv(
                        symbol, timeframe=timeframe, since=page_cursor,
                        limit=self.CANDLE_LIMIT,
                    )
                else:
                    response = requests.get(
                        "https://api.bitget.com/api/v3/market/history-candles",
                        params={
                            "category": "USDT-FUTURES",
                            "symbol": symbol.split("/")[0] + "USDT",
                            "interval": {"1h": "1H", "4h": "4H", "15m": "15m", "5m": "5m"}[timeframe],
                            # Bitget documents startTime as an exclusive lower
                            # bound. Request from one millisecond before the
                            # next expected candle, then filter the response
                            # back to the exact requested cursor.
                            "startTime": max(0, page_cursor - 1),
                            # Bitget treats endTime as an exclusive bound and may
                            # round it to the candle interval. Advance by one full
                            # candle interval so the candle at window_end is included;
                            # the response may contain an earlier extra candle, which
                            # is removed by the exact cursor filter below.
                            "endTime": window_end + step,
                            "limit": self.CANDLE_LIMIT,
                            "type": "market",
                        },
                        timeout=30,
                    )
                    response.raise_for_status()
                    payload = response.json()
                    if str(payload.get("code", "")) != "00000":
                        raise RuntimeError(f"bitget_history_candles_api_error:{payload}")
                    batch = payload.get("data") or []
                    if batch:
                        eligible = [
                            item for item in batch
                            if page_cursor <= int(item[0]) <= window_end
                        ]
                        if not eligible:
                            returned = [int(item[0]) for item in batch]
                            raise RuntimeError(
                                "bitget_ohlcv_page_outside_cursor:"
                                f"cursor={page_cursor}:window_end={window_end}:"
                                f"returned_min={min(returned)}:returned_max={max(returned)}"
                            )
                        batch = eligible
                if not batch:
                    break
                rows.extend([item[:6] for item in batch])
                newest = max(int(item[0]) for item in batch)
                next_cursor = newest + step
                if next_cursor <= page_cursor:
                    raise RuntimeError(
                        "bitget_ohlcv_pagination_stalled:"
                        f"cursor={page_cursor}:newest={newest}:step={step}"
                    )
                if newest >= window_end:
                    break
                page_cursor = next_cursor
                # Do not treat a short page as end-of-range: the exchange may
                # cap or truncate historical responses below the requested limit.
                # Continue from the newest timestamp; only an empty page or the
                # requested window boundary ends pagination.
            cursor = window_end + step
        frame = pd.DataFrame(rows, columns=["timestamp_ms", "open", "high", "low", "close", "volume"])
        if frame.empty:
            raise RuntimeError(f"no_bitget_ohlcv:{symbol}:{timeframe}")
        frame["timestamp"] = pd.to_datetime(pd.to_numeric(frame.pop("timestamp_ms"), errors="coerce"), unit="ms", utc=True)
        for col in ("open", "high", "low", "close", "volume"):
            frame[col] = pd.to_numeric(frame[col], errors="coerce")
        frame = frame.dropna()
        if (frame[["open", "high", "low", "close", "volume"]] < 0).any().any():
            raise RuntimeError("negative_bitget_ohlcv_value")
        invalid = (frame.high < frame[["open", "close", "low"]].max(axis=1)) | (frame.low > frame[["open", "close", "high"]].min(axis=1))
        if invalid.any():
            raise RuntimeError("invalid_bitget_ohlcv_range")
        return self._require_range(frame, start_ms, end_ms, f"ohlcv:{symbol}:{timeframe}", timeframe)

    def fetch_funding(self, symbol: str, start_ms: int, end_ms: int):
        symbol = self._symbol(symbol)
        rows, cursor = [], int(start_ms)
        while cursor <= end_ms:
            batch = self.exchange.fetch_funding_rate_history(
                symbol, since=cursor, limit=self.FUNDING_LIMIT
            )
            if not batch:
                break
            rows.extend(batch)
            stamps = [int(x["timestamp"]) for x in batch if x.get("timestamp") is not None]
            if not stamps:
                raise RuntimeError("bitget_funding_missing_timestamps")
            next_cursor = max(stamps) + 1
            if next_cursor <= cursor:
                raise RuntimeError("bitget_funding_pagination_stalled")
            cursor = next_cursor
            # Continue until the next request is empty or the requested range ends.
        parsed = []
        for item in rows:
            ts = item.get("timestamp")
            rate = item.get("fundingRate")
            if ts is None or rate is None:
                continue
            parsed.append({"timestamp": self._utc(ts), "fundingRate": float(rate)})
        frame = pd.DataFrame(parsed)
        frame = self._require_range(frame, start_ms, end_ms, f"funding:{symbol}", start_tolerance=pd.Timedelta(hours=8))
        # Funding is normally every 8h, but Bitget contract schedules can vary;
        # verify timestamps are ordered and unique without inventing cadence.
        if frame.timestamp.duplicated().any():
            raise RuntimeError("duplicate_bitget_funding_timestamps")
        return frame

    def fetch_oi(self, symbol: str, start_ms: int, end_ms: int):
        symbol = self._symbol(symbol)
        rows, cursor = [], int(start_ms)
        while cursor <= end_ms:
            batch = self.exchange.fetch_open_interest_history(
                symbol, timeframe=self.OI_TIMEFRAME, since=cursor,
                limit=self.CANDLE_LIMIT,
            )
            if not batch:
                break
            rows.extend(batch)
            stamps = [int(x["timestamp"]) for x in batch if x.get("timestamp") is not None]
            if not stamps:
                raise RuntimeError("bitget_oi_missing_timestamps")
            next_cursor = max(stamps) + 1
            if next_cursor <= cursor:
                raise RuntimeError("bitget_oi_pagination_stalled")
            cursor = next_cursor
            # Continue until the next request is empty or the requested range ends.
        parsed = []
        for item in rows:
            ts = item.get("timestamp")
            value = item.get("openInterestValue")
            if value is None:
                info = item.get("info") or {}
                value = info.get("openInterestValue")
            if ts is None or value is None:
                continue
            parsed.append({
                "timestamp": self._utc(ts),
                "sumOpenInterestValue": float(value),
            })
        frame = pd.DataFrame(parsed)
        frame = self._require_range(
            frame, start_ms, end_ms, f"oi:{symbol}", self.OI_TIMEFRAME
        )
        if (frame.sumOpenInterestValue <= 0).any():
            raise RuntimeError("invalid_bitget_oi_values")
        return frame
