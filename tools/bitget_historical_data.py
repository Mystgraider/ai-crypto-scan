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
    def _require_range(frame, start_ms, end_ms, label, interval=None, start_tolerance=None, allow_late_start=False):
        if frame.empty:
            raise RuntimeError(f"empty_bitget_{label}")
        frame = frame.sort_values("timestamp").drop_duplicates("timestamp").reset_index(drop=True)
        lower, upper = BitgetHistoricalData._utc(start_ms), BitgetHistoricalData._utc(end_ms)
        raw_min = frame.timestamp.min().isoformat() if not frame.empty else "none"
        raw_max = frame.timestamp.max().isoformat() if not frame.empty else "none"
        raw_rows = len(frame)
        frame = frame[(frame.timestamp >= lower) & (frame.timestamp <= upper)].reset_index(drop=True)
        if frame.empty:
            raise RuntimeError(
                f"no_bitget_{label}_in_requested_range:"
                f"requested_start={lower.isoformat()}:requested_end={upper.isoformat()}:"
                f"raw_rows={raw_rows}:raw_min={raw_min}:raw_max={raw_max}"
            )
        if interval is not None:
            delta = pd.Timedelta(interval)
            expected = pd.date_range(start=lower.ceil(delta), end=upper.floor(delta), freq=delta)
            missing = expected.difference(pd.DatetimeIndex(frame.timestamp))
            if len(missing):
                raise RuntimeError(f"bitget_{label}_coverage_gap:{missing[0].isoformat()}")
        tolerance = start_tolerance if start_tolerance is not None else (pd.Timedelta(interval) if interval else pd.Timedelta(0))
        if frame.timestamp.iloc[0] > lower + tolerance and not allow_late_start:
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

        # Bitget history-candles returns at most 100 rows. Keep each request
        # to at most 100 candle timestamps; a 90-day request can silently
        # truncate older candles and create apparent coverage gaps.
        while cursor <= end_ms:
            page_end = min(end_ms, cursor + (self.CANDLE_LIMIT - 1) * step)
            if self._injected_exchange:
                batch = self.exchange.fetch_ohlcv(
                    symbol, timeframe=timeframe, since=cursor,
                    limit=self.CANDLE_LIMIT,
                )
            else:
                response = requests.get(
                    "https://api.bitget.com/api/v3/market/history-candles",
                    params={
                        "category": "USDT-FUTURES",
                        "symbol": symbol.split("/")[0] + "USDT",
                        "interval": {"1h": "1H", "4h": "4H", "15m": "15m", "5m": "5m"}[timeframe],
                        "startTime": max(0, cursor - 1),
                        "endTime": page_end + step,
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
                        if cursor <= int(item[0]) <= page_end
                    ]
                    if not eligible:
                        returned = [int(item[0]) for item in batch]
                        raise RuntimeError(
                            "bitget_ohlcv_page_outside_cursor:"
                            f"cursor={cursor}:page_end={page_end}:"
                            f"returned_min={min(returned)}:returned_max={max(returned)}"
                        )
                    batch = eligible

            if not batch:
                break
            rows.extend([item[:6] for item in batch])
            newest = max(int(item[0]) for item in batch)
            next_cursor = newest + step
            if next_cursor <= cursor:
                raise RuntimeError(
                    "bitget_ohlcv_pagination_stalled:"
                    f"cursor={cursor}:newest={newest}:step={step}"
                )
            cursor = next_cursor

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

    def fetch_funding(self, symbol: str, start_ms: int, end_ms: int, allow_partial_start: bool = False):
        symbol = self._symbol(symbol)
        if end_ms <= start_ms:
            raise ValueError("invalid_bitget_funding_range")

        if self._injected_exchange:
            # Keep the injected CCXT path for deterministic unit tests.
            requested_hours = max(1, (int(end_ms) - int(start_ms) + 3_599_999) // 3_600_000)
            funding_limit = max(self.FUNDING_LIMIT, requested_hours + 2)
            rows = self.exchange.fetch_funding_rate_history(
                symbol,
                since=int(start_ms),
                limit=funding_limit,
                params={
                    "paginate": True,
                    "paginationCalls": min(30, max(10, (requested_hours + 99) // 100 + 1)),
                },
            )
            parsed = []
            for item in rows or []:
                ts = item.get("timestamp")
                rate = item.get("fundingRate")
                if ts is None or rate is None:
                    continue
                parsed.append({"timestamp": self._utc(ts), "fundingRate": float(rate)})
        else:
            # Use Bitget's documented V3 page-number cursor directly. CCXT's
            # generic paginator was not reliably traversing this endpoint.
            parsed = []
            previous_oldest = None
            for page in range(1, 101):
                response = requests.get(
                    "https://api.bitget.com/api/v3/market/history-fund-rate",
                    params={
                        "category": "USDT-FUTURES",
                        "symbol": symbol.split("/")[0] + "USDT",
                        "cursor": str(page),
                        "limit": self.FUNDING_LIMIT,
                    },
                    timeout=30,
                )
                response.raise_for_status()
                payload = response.json()
                if str(payload.get("code", "")) != "00000":
                    raise RuntimeError(f"bitget_funding_history_api_error:{payload}")
                data = payload.get("data") or {}
                batch = data.get("resultList") or []
                if not batch:
                    break
                page_timestamps = []
                for item in batch:
                    ts = item.get("fundingRateTimestamp")
                    rate = item.get("fundingRate")
                    if ts is None or rate is None:
                        continue
                    timestamp_ms = int(ts)
                    page_timestamps.append(timestamp_ms)
                    parsed.append({
                        "timestamp": self._utc(timestamp_ms),
                        "fundingRate": float(rate),
                    })
                if not page_timestamps:
                    raise RuntimeError(f"bitget_funding_page_missing_timestamps:{page}")
                oldest = min(page_timestamps)
                if previous_oldest is not None and oldest >= previous_oldest:
                    raise RuntimeError(f"bitget_funding_pagination_stalled:page={page}")
                previous_oldest = oldest
                if oldest <= int(start_ms):
                    break
                self.sleep(0.06)
        frame = pd.DataFrame(parsed)
        frame = self._require_range(
            frame, start_ms, end_ms, f"funding:{symbol}",
            start_tolerance=pd.Timedelta(hours=8),
            allow_late_start=allow_partial_start,
        )
        if frame.timestamp.duplicated().any():
            raise RuntimeError("duplicate_bitget_funding_timestamps")
        return frame

    def fetch_oi(self, symbol: str, start_ms: int, end_ms: int):
        symbol = self._symbol(symbol)
        if self._injected_exchange:
            rows = []
            cursor = int(start_ms)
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
        else:
            # CCXT currently advertises fetchOpenInterestHistory as unsupported
            # for Bitget. Use Bitget's documented public V3 history endpoint.
            response = requests.get(
                "https://api.bitget.com/api/v3/market/open-interest-history",
                params={
                    "symbol": symbol.split("/")[0] + "USDT",
                    "period": self.OI_TIMEFRAME,
                },
                timeout=30,
            )
            response.raise_for_status()
            payload = response.json()
            if str(payload.get("code", "")) != "00000":
                raise RuntimeError(f"bitget_oi_history_api_error:{payload}")
            data = payload.get("data") or {}
            rows = data.get("list") or []
            if not rows:
                raise RuntimeError(
                    "bitget_oi_history_empty_response:"
                    f"symbol={symbol}:period={self.OI_TIMEFRAME}:"
                    f"response_code={payload.get('code')}:"
                    f"response_message={payload.get('msg')}:"
                    f"data_keys={sorted(data.keys()) if isinstance(data, dict) else type(data).__name__}"
                )
            raw_timestamps = [
                int(item["timestamp"]) for item in rows
                if isinstance(item, dict) and item.get("timestamp") is not None
            ]
            print(
                "BITGET_OI_DIAGNOSTIC "
                f"symbol={symbol} period={self.OI_TIMEFRAME} rows={len(rows)} "
                f"requested_start_ms={int(start_ms)} requested_end_ms={int(end_ms)} "
                f"returned_min_ms={min(raw_timestamps) if raw_timestamps else 'none'} "
                f"returned_max_ms={max(raw_timestamps) if raw_timestamps else 'none'}"
            )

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

