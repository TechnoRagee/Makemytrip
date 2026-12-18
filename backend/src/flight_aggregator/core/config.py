"""
Configuration module using pydantic-settings.
Supports environment variables and .env file loading.
"""

from typing import List, Optional
from urllib.parse import quote_plus

from pydantic import Field, model_validator, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Placeholder credentials that ship with the code / .env examples. Acceptable for local
# development, refused when APP_ENV=production.
INSECURE_DEFAULT_API_KEYS = {"dev-api-key-123", "enterprise-partner-key-456"}
INSECURE_DEFAULT_DB_PASSWORDS = {"", "root", "password", "changeme", "change_me", "admin"}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
        hide_input_in_errors=True,  # startup errors must not print secrets into the logs
    )

    # App Info
    APP_NAME: str = "Enterprise Flight Data Aggregator"
    APP_VERSION: str = "1.0.0"
    DEBUG: bool = False
    # 'development' (default) or 'production'. Production refuses insecure default secrets.
    APP_ENV: str = "development"
    LOG_LEVEL: str = "INFO"
    SITE_BASE_URL: str = ""  # Optional canonical base URL override for XML sitemaps

    # Browser / CDN caching of the public website (Cache-Control + ETag). Seconds.
    HTTP_CACHE_ENABLED: bool = True
    HTTP_CACHE_HTML_MAX_AGE: int = 300          # HTML pages: fresh for 5 min ...
    HTTP_CACHE_HTML_STALE_SECONDS: int = 31536000  # ... then kept for 1 year and served instantly while
                                                   # the browser refreshes it in the background
    HTTP_CACHE_SCRIPT_MAX_AGE: int = 300        # JS/CSS requested without ?v=
    HTTP_CACHE_VERSIONED_MAX_AGE: int = 31536000  # JS/CSS/images requested with ?v= (immutable)
    HTTP_CACHE_STATIC_MAX_AGE: int = 86400      # images, fonts, data files
    HTTP_CACHE_FEED_MAX_AGE: int = 3600         # sitemaps, robots.txt
    HTTP_CACHE_PUBLIC_API_MAX_AGE: int = 300    # public lookup APIs (autocomplete, timetables, hotels)
    HTTP_CACHE_REDIRECT_MAX_AGE: int = 3600     # permanent redirects (301/308)

    # Database (MySQL only)
    DATABASE_URL: str = ""
    DB_ECHO: bool = False
    DB_POOL_SIZE: int = 10
    DB_MAX_OVERFLOW: int = 20

    # MySQL Configuration
    MYSQL_HOST: str = "localhost"
    MYSQL_PORT: int = 3306
    MYSQL_USER: str = "root"
    MYSQL_PASSWORD: str = "root"
    MYSQL_DATABASE: str = "flight_aggregator"
    MYSQL_SSL_CA: Optional[str] = None

    @model_validator(mode="after")
    def _ensure_mysql_database_url(self):
        url = (self.DATABASE_URL or "").strip()
        if not url:
            self.DATABASE_URL = (
                # Escaped: strong passwords contain characters such as @ / # that break a URL
                f"mysql+aiomysql://{quote_plus(self.MYSQL_USER)}:{quote_plus(self.MYSQL_PASSWORD)}"
                f"@{self.MYSQL_HOST}:{self.MYSQL_PORT}/{self.MYSQL_DATABASE}"
            )
        elif url.lower().startswith("sqlite"):
            raise ValueError("SQLite is disabled; configure a MySQL DATABASE_URL.")
        return self

    # Cache Configuration (auto falls back to memory if redis unreachable)
    REDIS_URL: str = "redis://localhost:6379/0"
    CACHE_BACKEND: str = "auto"  # 'auto', 'redis', 'memory'
    CACHE_TTL_SECONDS: int = 900  # 15 minutes default for flight search cache
    CACHE_PENDING_DIR: str = ""  # cache clears waiting for Redis; default <project>/logs/pending_cache_clears
    CACHE_MEMORY_MAX_MB: int = Field(default=64, ge=1)  # in-memory fallback: oldest-used entries go first

    # Queue & Worker Configuration
    QUEUE_BACKEND: str = "auto"  # 'auto', 'celery', 'asyncio'
    WORKER_CONCURRENCY: int = 4
    COLLECTION_TIMEOUT_SECONDS: int = 15

    # Security & API Authentication
    SECRET_KEY: str = "change-this-secret-key-in-production-min-32-chars-long"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24  # 24 hours
    API_KEYS: str = "dev-api-key-123,enterprise-partner-key-456"
    TRUSTED_PROXY_IPS: str = "127.0.0.1,::1"

    # Admin Panel Session & Brute-Force Protection
    ADMIN_SESSION_EXPIRE_MINUTES: int = 480  # 8 hours
    ADMIN_COOKIE_NAME: str = "admin_session"
    ADMIN_CSRF_COOKIE_NAME: str = "admin_csrf"  # readable, session-bound CSRF token carrier
    ADMIN_COOKIE_SECURE: bool = False  # Set True behind HTTPS in production
    ADMIN_LOGIN_MAX_ATTEMPTS: int = 5
    ADMIN_LOGIN_LOCKOUT_MINUTES: int = 15
    # Forgotten password: "user:address" pairs, comma-separated. Links need SITE_BASE_URL.
    ADMIN_RECOVERY_EMAILS: str = ""
    ADMIN_RESET_EXPIRE_MINUTES: int = Field(default=20, ge=5, le=30)
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_SECURITY: str = "starttls"  # 'starttls', 'ssl' or 'none'
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM: str = ""
    ADMIN_INITIAL_USER: Optional[str] = None
    ADMIN_INITIAL_PASSWORD: Optional[str] = None
    CORS_ALLOW_ORIGINS: str = ""  # Comma-separated origins when cross-origin credentials are needed

    # API Rate Limiting (Configurable / Can be disabled)
    RATE_LIMIT_ENABLED: bool = True
    RATE_LIMIT_PER_MINUTE: int = 60
    RATE_LIMIT_BURST: int = 10

    # Scraping & Source Compliance
    PLAYWRIGHT_HEADLESS: bool = True
    PLAYWRIGHT_TIMEOUT_MS: int = 30000
    DEFAULT_SOURCE: str = "mock"  # 'mock', 'playwright', 'ndc', 'airlabs'
    # Every registered collection source (mock, playwright fallback, ndc) generates synthetic
    # flights/trains/buses and fares. Off by default: searches then return only stored real data
    # and no generated rows are written. Enable only for local demos and the test suite.
    MOCK_DATA_ENABLED: bool = False
    ENABLE_LIVE_SCRAPING: bool = False  # Set to True only when authorized credentials/URLs configured
    MMT_BASE_URL: str = "https://www.makemytrip.com/flight/search"
    AIRLABS_API_KEY: str = ""

    # Scheduled Fare Refresher
    SCHEDULER_ENABLED: bool = False
    SCHEDULER_INTERVAL_HOURS: int = 2
    SCHEDULED_ROUTES: str = "DEL-BOM,BOM-DEL,BLR-DEL,DEL-BLR,BOM-BLR,DEL-HYD"
    SCHEDULED_DAYS_AHEAD: int = 3  # Refreshes next 3 days ahead for top routes

    # Localization & Normalization Defaults
    DEFAULT_CURRENCY: str = "INR"
    SUPPORTED_CURRENCIES: List[str] = ["INR", "USD", "EUR", "GBP", "AED", "SGD"]

    @field_validator("SUPPORTED_CURRENCIES", mode="before")
    @classmethod
    def parse_currencies(cls, v):
        if isinstance(v, str):
            return [x.strip().upper() for x in v.split(",") if x.strip()]
        return v

    @property
    def valid_api_keys(self) -> List[str]:
        return [k.strip() for k in self.API_KEYS.split(",") if k.strip()]

    @property
    def admin_recovery_emails(self) -> dict[str, str]:
        """Lower-case username -> email address."""
        pairs = (entry.split(":", 1) for entry in self.ADMIN_RECOVERY_EMAILS.split(",") if ":" in entry)
        return {user.strip().lower(): address.strip() for user, address in pairs if user.strip() and "@" in address}

    @property
    def trusted_proxy_ips(self) -> set[str]:
        return {ip.strip() for ip in self.TRUSTED_PROXY_IPS.split(",") if ip.strip()}

    @property
    def is_weak_secret_key(self) -> bool:
        key = (self.SECRET_KEY or "").strip()
        return len(key) < 32 or "change-this-secret-key" in key or "replace-with-a-secure" in key

    @property
    def is_production(self) -> bool:
        return (self.APP_ENV or "").strip().lower() in ("production", "prod")

    def production_config_problems(self) -> List[str]:
        """Insecure settings that must never reach production (empty list = OK)."""
        problems = []
        if self.is_weak_secret_key:
            problems.append("SECRET_KEY is missing, shorter than 32 chars, or the shipped placeholder")
        default_keys = sorted(set(self.valid_api_keys) & INSECURE_DEFAULT_API_KEYS)
        if default_keys:
            problems.append(f"API_KEYS contains shipped development key(s): {', '.join(default_keys)}")
        if not self.ADMIN_COOKIE_SECURE:
            problems.append("ADMIN_COOKIE_SECURE must be true (admin session cookie over HTTPS only)")
        if self.DEBUG:
            problems.append("DEBUG must be false (it exposes internal error details)")
        if (self.MYSQL_PASSWORD or "").strip().lower() in INSECURE_DEFAULT_DB_PASSWORDS:
            problems.append("MYSQL_PASSWORD is empty or a default value")
        site_url = (self.SITE_BASE_URL or "").strip()
        if not site_url or "change_me" in site_url.lower() or not site_url.startswith(("http://", "https://")):
            problems.append("SITE_BASE_URL must be set to a valid http(s) origin in production")
        if self.MOCK_DATA_ENABLED:
            problems.append("MOCK_DATA_ENABLED must be false (it writes generated flights, trains, buses and fares)")
        return problems

    @model_validator(mode="after")
    def _refuse_insecure_production_config(self):
        if self.is_production:
            problems = self.production_config_problems()
            if problems:
                raise ValueError(
                    "Refusing to start with APP_ENV=production and insecure configuration: "
                    + "; ".join(problems)
                )
        return self

    @property
    def target_routes(self) -> List[tuple[str, str]]:
        routes = []
        for r in self.SCHEDULED_ROUTES.split(","):
            parts = r.strip().split("-")
            if len(parts) == 2:
                routes.append((parts[0].strip().upper(), parts[1].strip().upper()))
        return routes


settings = Settings()
