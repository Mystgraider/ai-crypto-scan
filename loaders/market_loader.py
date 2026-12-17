import ccxt
from config import CONFIG


class MarketLoader:
    """Single-source exchange loader: Bitget USDT perpetuals only."""

    def __init__(self):
        name = str(CONFIG.get("exchange", "")).strip().lower()
        if name != "bitget":
            raise ValueError(f"Only Bitget is supported; configured exchange is {name!r}")
        self.exchange = ccxt.bitget({
            "enableRateLimit": True,
            "options": {
                "defaultType": "swap",
                "fetchCurrencies": False,
            },
        })

    def get_exchange(self):
        return self.exchange
