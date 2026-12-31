"""Paper-only configuration."""
from dataclasses import dataclass
import os
from dotenv import load_dotenv

load_dotenv()

@dataclass(frozen=True)
class Settings:
    mode: str = os.getenv("BOT_MODE", "paper").lower()
    base_url: str = os.getenv("DELTA_BASE_URL", "https://api.india.delta.exchange").rstrip("/")
    markets: tuple = tuple(x.strip().upper() for x in os.getenv("MARKETS", "XRPUSD,XAUTUSD,DOGEUSD,LINKUSD").split(",") if x.strip())
    reference_market: str = os.getenv("REFERENCE_MARKET", "BTCUSD").upper()
    risk_budget: float = float(os.getenv("RISK_BUDGET", os.getenv("RISK_USD", "2")))
    risk_currency: str = os.getenv("RISK_CURRENCY", "USD").upper()
    leverage: float = float(os.getenv("LEVERAGE", "10"))
    mongodb_uri: str = os.getenv("MONGODB_URI", "")
    mongodb_database: str = os.getenv("MONGODB_DATABASE", "crt_tbs_paper")
    telegram_token: str = os.getenv("TELEGRAM_BOT_TOKEN", "")
    telegram_chat_id: str = os.getenv("TELEGRAM_CHAT_ID", "")

    def validate(self):
        if self.mode != "paper":
            raise ValueError("Only BOT_MODE=paper is supported.")
        if self.risk_budget <= 0 or self.leverage <= 0 or not self.risk_currency:
            raise ValueError("Risk budget, currency and leverage must be configured positively.")
        if self.risk_budget <= 0 or self.leverage <= 0:
            raise ValueError("Risk and leverage must be positive.")
        if not self.markets:
            raise ValueError("At least one market is required.")

settings = Settings()
