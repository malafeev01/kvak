"""Settings from environment variables (stdlib only)."""
import os
from dataclasses import dataclass
from functools import lru_cache


def _int(name: str, default: int) -> int:
    return int(os.environ.get(name, default))


def _float(name: str, default: float) -> float:
    return float(os.environ.get(name, default))


@dataclass(frozen=True)
class Settings:
    database_url: str
    rabbitmq_url: str
    telegram_bot_token: str
    link_secret: str               # signs tracked vacancy links (kvak_common.links); "" = plain links
    site_url: str
    feedback_chat_id: int | None   # where /feedback messages go (the owner's chat with the bot); None = only stored
    stats_check_url: str           # the published stats.json; the watchdog alerts if it gets stale ('' = no check)
    log_level: str
    # scheduler
    scan_interval_minutes: int
    scheduler_run_on_start: bool
    # scan worker
    prefetch: int
    max_attempts: int
    retry_delay_ms: int          # TTL of the retry queue (changing it requires re-creating that queue)
    http_timeout: float
    host_delay_seconds: float
    # reconciliation safety
    miss_threshold: int          # a vacancy is closed after N consecutive successful runs without it
    drop_ratio: float            # a drop bigger than this is suspicious
    max_suspicious_streak: int   # accept a suspicious result after N identical observations
    disabled_ats: tuple      # kill switch: ATS types that must not be scanned (DISABLED_ATS=a,b)
    # watchdog
    run_timeout_minutes: int
    watchdog_interval_seconds: int

    @staticmethod
    def from_env() -> "Settings":
        return Settings(
            database_url=os.environ.get("DATABASE_URL", "postgresql://kvak:kvak@localhost:5432/kvak"),
            rabbitmq_url=os.environ.get("RABBITMQ_URL", "amqp://guest:guest@localhost:5672/"),
            telegram_bot_token=os.environ.get("TELEGRAM_BOT_TOKEN", ""),
            link_secret=os.environ.get("LINK_SECRET", ""),
            site_url=os.environ.get("SITE_URL", "https://kvak.me"),
            feedback_chat_id=int(os.environ["FEEDBACK_CHAT_ID"]) if os.environ.get("FEEDBACK_CHAT_ID") else None,
            stats_check_url=os.environ.get("STATS_CHECK_URL", ""),
            log_level=os.environ.get("LOG_LEVEL", "INFO"),
            scan_interval_minutes=_int("SCAN_INTERVAL_MINUTES", 30),
            scheduler_run_on_start=os.environ.get("SCHEDULER_RUN_ON_START", "1") == "1",
            prefetch=_int("PREFETCH", 4),
            max_attempts=_int("MAX_ATTEMPTS", 3),
            retry_delay_ms=_int("RETRY_DELAY_MS", 30000),
            http_timeout=_float("HTTP_TIMEOUT", 30.0),
            host_delay_seconds=_float("HOST_DELAY_SECONDS", 0.5),
            miss_threshold=_int("MISS_THRESHOLD", 2),
            drop_ratio=_float("DROP_RATIO", 0.5),
            max_suspicious_streak=_int("MAX_SUSPICIOUS_STREAK", 2),
            disabled_ats=tuple(x.strip().lower() for x in os.environ.get("DISABLED_ATS", "").split(",") if x.strip()),
            run_timeout_minutes=_int("RUN_TIMEOUT_MINUTES", 20),
            watchdog_interval_seconds=_int("WATCHDOG_INTERVAL_SECONDS", 60),
        )


@lru_cache
def get_settings() -> Settings:
    return Settings.from_env()
