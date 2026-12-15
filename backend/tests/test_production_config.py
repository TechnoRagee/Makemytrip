"""Production configuration: the Docker setup and env handling must pass the app's own production checks."""

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError
from sqlalchemy.engine import make_url

from flight_aggregator.core.config import Settings

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = yaml.safe_load((ROOT / "backend/docker/docker-compose.yml").read_text(encoding="utf-8"))
STRONG_PASSWORD = "p@ss/w#rd:%1?"
ENV = {
    "MYSQL_PASSWORD": STRONG_PASSWORD,
    "MYSQL_ROOT_PASSWORD": "r" * 24,
    "REDIS_PASSWORD": "r" * 24,
    "SECRET_KEY": "s" * 48,
    "API_KEYS": "k" * 40,
    "SITE_BASE_URL": "https://www.example.com",
}


def _resolve(value: str) -> str:
    """Docker Compose substitution for ${NAME}, ${NAME:-default} and ${NAME:?error}."""
    def sub(m):
        name, op, rest = m.group(1), m.group(2), m.group(3)
        if name in ENV:
            return ENV[name]
        assert op == ":-", f"{name} is required but has no value"
        return rest
    return re.sub(r"\$\{(\w+)(:[-?])?([^}]*)\}", sub, str(value))


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for name in Settings.model_fields:  # conftest exports test values; they must not leak in here
        monkeypatch.delenv(name, raising=False)


@pytest.mark.parametrize("service", ["api", "worker"])
def test_docker_services_start_in_valid_production_mode(service):
    env = {k: _resolve(v) for k, v in COMPOSE["services"][service]["environment"].items()}
    s = Settings(_env_file=None, **env)
    assert s.is_production and s.production_config_problems() == []
    assert s.SITE_BASE_URL == "https://www.example.com"
    url = make_url(s.DATABASE_URL)
    assert (url.host, url.database, url.password) == ("mysql", "flight_aggregator", STRONG_PASSWORD)


def test_special_characters_in_mysql_password_survive_the_url():
    s = Settings(_env_file=None, MYSQL_USER="app@user", MYSQL_PASSWORD=STRONG_PASSWORD, MYSQL_HOST="db")
    url = make_url(s.DATABASE_URL)
    assert (url.username, url.password, url.host) == ("app@user", STRONG_PASSWORD, "db")


@pytest.mark.parametrize("field,value", [("MYSQL_PASSWORD", "CHANGE_ME"), ("SITE_BASE_URL", "https://CHANGE_ME")])
def test_production_refuses_unfilled_placeholders(field, value):
    good = dict(APP_ENV="production", SECRET_KEY="s" * 48, API_KEYS="k" * 40, ADMIN_COOKIE_SECURE=True,
                MYSQL_PASSWORD=STRONG_PASSWORD, SITE_BASE_URL="https://www.example.com")
    Settings(_env_file=None, **good)
    with pytest.raises(ValidationError, match=field):
        Settings(_env_file=None, **{**good, field: value})


def test_startup_error_does_not_print_secrets():
    secret = "super-secret-airlabs-value"
    with pytest.raises(ValidationError) as err:
        Settings(_env_file=None, APP_ENV="production", AIRLABS_API_KEY=secret)
    assert "Refusing to start" in str(err.value)
    assert "input_value" not in str(err.value) and secret not in str(err.value)


def test_migrations_accept_special_characters_in_password():
    # Port 1 is closed: Alembic must get as far as connecting, and can never reach a real database
    env = dict(os.environ, MYSQL_USER="nobody", MYSQL_PASSWORD=STRONG_PASSWORD, MYSQL_HOST="127.0.0.1",
               MYSQL_PORT="1", DATABASE_URL="", PYTHONPATH=str(ROOT / "backend" / "src"))
    r = subprocess.run([sys.executable, "-m", "alembic", "-c", "alembic.ini", "current"],
                       cwd=ROOT / "database", env=env, capture_output=True, text=True, timeout=120)
    assert "invalid interpolation syntax" not in r.stderr
    assert "Can't connect to MySQL server on '127.0.0.1'" in r.stderr, r.stderr[-800:]
