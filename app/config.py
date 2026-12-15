"""Application configuration settings for CardLyze V2."""

from dataclasses import dataclass
import os


def _load_env_file() -> None:
    """Load environment variables from .env if present into os.environ."""
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env_file = os.path.join(repo_root, ".env")
    if not os.path.exists(env_file):
        env_file = os.path.join(os.getcwd(), ".env")
    if not os.path.exists(env_file):
        return

    try:
        with open(env_file, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k = k.strip()
                v = v.strip().strip("'\"")
                if k and k not in os.environ:
                    os.environ[k] = v
    except Exception:
        pass


_load_env_file()


@dataclass(frozen=True)
class Settings:
    # Server binding
    HOST: str = os.getenv("CARDLYZE_HOST", "127.0.0.1")
    PORT: int = int(os.getenv("CARDLYZE_PORT", "8000"))
    ALLOW_NON_LOOPBACK: bool = os.getenv("ALLOW_NON_LOOPBACK", "0").strip().lower() in (
        "1",
        "true",
        "yes",
    )

    # Worker threadpool concurrency guards
    MAX_CONCURRENT_PARSES: int = int(os.getenv("CARDLYZE_MAX_CONCURRENT_PARSES", "1"))
    MAX_CONCURRENT_EXPORTS: int = int(os.getenv("CARDLYZE_MAX_CONCURRENT_EXPORTS", "1"))
    PARSE_SEMAPHORE_TIMEOUT_SECONDS: float = float(
        os.getenv("CARDLYZE_PARSE_SEMAPHORE_TIMEOUT", "30.0")
    )
    EXPORT_SEMAPHORE_TIMEOUT_SECONDS: float = float(
        os.getenv("CARDLYZE_EXPORT_SEMAPHORE_TIMEOUT", "30.0")
    )

    # PostgreSQL V2 connection
    PG_DSN: str = os.getenv("CARDLYZE_PG_DSN", os.getenv("DATABASE_URL", "")).strip()
    PG_HOST: str = os.getenv("CARDLYZE_PG_HOST", "localhost").strip()
    PG_PORT: int = int(os.getenv("CARDLYZE_PG_PORT", "5432"))
    PG_DB: str = os.getenv("CARDLYZE_PG_DB", "cardlyze_v2").strip()
    PG_USER: str = os.getenv("CARDLYZE_PG_USER", "cardlyze").strip()
    PG_PASSWORD: str = os.getenv("CARDLYZE_PG_PASSWORD", "cardlyze")

    def get_pg_dsn(self) -> str:
        """Return the PostgreSQL connection DSN for CardLyze V2."""
        if self.PG_DSN:
            return self.PG_DSN
        return (
            f"postgresql://{self.PG_USER}:{self.PG_PASSWORD}"
            f"@{self.PG_HOST}:{self.PG_PORT}/{self.PG_DB}"
        )

    # TMS-ATM alert thresholds
    FREQUENCY_THRESHOLD: int = int(os.getenv("CARDLYZE_FREQUENCY_THRESHOLD", "3"))
    USD_THRESHOLD: float = float(os.getenv("CARDLYZE_USD_THRESHOLD", "1500.0"))
    CUMULATIVE_ALERT_THRESHOLD: int = int(os.getenv("CARDLYZE_CUMULATIVE_ALERT_THRESHOLD", "3"))


settings = Settings()
