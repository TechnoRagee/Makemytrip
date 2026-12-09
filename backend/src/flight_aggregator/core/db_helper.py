"""
Unified MySQL Database Connection Helper:
- Transparent placeholder normalization: converts '?' -> '%s' and escapes MySQL reserved words.
- Dual-access DbRow: supports both key indexing row['name'] and integer indexing row[0].
- Connects directly to the unified MySQL database via PyMySQL.
"""

import os
import re
import datetime
import threading
from typing import List, Optional, Union
from urllib.parse import quote_plus

import pymysql
import pymysql.cursors
from sqlalchemy import create_engine, event
from sqlalchemy.pool import QueuePool


def _convert_db_value(v):
    if isinstance(v, datetime.timedelta):
        total_secs = int(v.total_seconds())
        hrs = (total_secs // 3600) % 24
        mins = (total_secs % 3600) // 60
        return f"{hrs:02d}:{mins:02d}"
    return v


class DbRow(dict):
    """Dictionary-like row that also supports integer indexing."""
    def __init__(self, items, keys=None):
        if isinstance(items, dict):
            converted = {k: _convert_db_value(v) for k, v in items.items()}
            super().__init__(converted)
            self._keys = list(converted.keys())
            self._values = list(converted.values())
        elif keys is not None:
            converted = [_convert_db_value(v) for v in items]
            super().__init__(zip(keys, converted))
            self._keys = list(keys)
            self._values = converted
        else:
            super().__init__()
            self._keys = []
            self._values = []

    def __getitem__(self, key):
        if isinstance(key, int):
            return self._values[key]
        return super().__getitem__(key)

    def get(self, key, default=None):
        if isinstance(key, int):
            try:
                return self._values[key]
            except IndexError:
                return default
        return super().get(key, default)


_SQL_SPLIT_RE = re.compile(r"('(?:''|\\.|[^'\\])*')")


def normalize_query_for_mysql(query: str) -> str:
    """
    Converts unquoted '?' placeholders -> '%s' and escapes unquoted reserved word 'long'
    without mutating string literals.
    """
    parts = _SQL_SPLIT_RE.split(query)
    out = []
    for idx, part in enumerate(parts):
        if idx % 2 == 1:
            # Inside single-quoted SQL string literal: keep untouched
            out.append(part)
        else:
            q = part.replace("?", "%s")
            q = re.sub(r"(?<![`\w])long(?![`\w])", "`long`", q, flags=re.IGNORECASE)
            out.append(q)
    return "".join(out)


class MySQLCursorWrapper:
    def __init__(self, raw_cursor):
        self._cur = raw_cursor

    def execute(self, query: str, params: Optional[Union[tuple, list, dict]] = None):
        mysql_query = normalize_query_for_mysql(query)
        if params is not None:
            if isinstance(params, list):
                params = tuple(params)
            self._cur.execute(mysql_query, params)
        else:
            self._cur.execute(mysql_query)
        return self

    def fetchone(self) -> Optional[DbRow]:
        row = self._cur.fetchone()
        if row is None:
            return None
        return DbRow(row)

    def fetchall(self) -> List[DbRow]:
        rows = self._cur.fetchall()
        return [DbRow(r) for r in rows]

    def fetchmany(self, size: Optional[int] = None) -> List[DbRow]:
        rows = self._cur.fetchmany(size)
        return [DbRow(r) for r in rows]

    @property
    def lastrowid(self):
        return self._cur.lastrowid

    @property
    def rowcount(self):
        return self._cur.rowcount

    def close(self):
        try:
            self._cur.close()
        except Exception:
            pass

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()


class MySQLConnectionWrapper:
    def __init__(self, raw_conn):
        self._conn = raw_conn

    def cursor(self):
        return MySQLCursorWrapper(self._conn.cursor(pymysql.cursors.DictCursor))

    def execute(self, query: str, params: Optional[Union[tuple, list, dict]] = None):
        cur = self.cursor()
        cur.execute(query, params)
        return cur

    def commit(self):
        self._conn.commit()

    def rollback(self):
        self._conn.rollback()

    def close(self):
        try:
            self._conn.close()
        except Exception:
            pass

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        if exc_type is not None:
            self.rollback()
        else:
            self.commit()
        self.close()


_sync_engine_lock = threading.Lock()
_sync_engine = None


def _get_sync_engine():
    """Return a singleton SQLAlchemy QueuePool engine backed by PyMySQL."""
    global _sync_engine
    if _sync_engine is not None:
        return _sync_engine

    with _sync_engine_lock:
        if _sync_engine is not None:
            return _sync_engine
        try:
            from flight_aggregator.core.config import settings
            host = settings.MYSQL_HOST
            port = settings.MYSQL_PORT
            user = settings.MYSQL_USER
            password = settings.MYSQL_PASSWORD
            database = settings.MYSQL_DATABASE
            pool_size = settings.DB_POOL_SIZE
            max_overflow = settings.DB_MAX_OVERFLOW
        except Exception:
            host = os.getenv("MYSQL_HOST", "127.0.0.1")
            port = int(os.getenv("MYSQL_PORT", 3306))
            user = os.getenv("MYSQL_USER", "root")
            password = os.getenv("MYSQL_PASSWORD", "root")
            database = os.getenv("MYSQL_DATABASE", "flight_aggregator")
            pool_size = 10
            max_overflow = 20

        sync_url = (
            f"mysql+pymysql://{quote_plus(user)}:{quote_plus(password)}"
            f"@{host}:{port}/{database}?charset=utf8mb4"
        )
        connect_args = {
            "autocommit": False,
            "connect_timeout": 10,
            "init_command": "SET SESSION sql_mode=(SELECT REPLACE(@@sql_mode,'ONLY_FULL_GROUP_BY',''))",
        }
        try:
            ssl_ca = getattr(settings, "MYSQL_SSL_CA", None)
        except Exception:
            ssl_ca = os.getenv("MYSQL_SSL_CA")
        if ssl_ca:
            connect_args["ssl"] = {"ca": ssl_ca}

        eng = create_engine(
            sync_url,
            poolclass=QueuePool,
            pool_size=pool_size,
            max_overflow=max_overflow,
            pool_pre_ping=True,
            pool_recycle=3600,
            connect_args=connect_args,
        )

        @event.listens_for(eng, "checkout")
        def _ensure_clean_tx(dbapi_conn, connection_record, connection_proxy):
            try:
                dbapi_conn.rollback()
            except Exception:
                pass

        _sync_engine = eng
        return _sync_engine


def dispose_sync_engine() -> None:
    """Dispose the pooled synchronous MySQL engine cleanly on shutdown."""
    global _sync_engine
    with _sync_engine_lock:
        if _sync_engine is not None:
            try:
                _sync_engine.dispose()
            finally:
                _sync_engine = None


def get_db_connection(db_name: str = "flight_aggregator") -> MySQLConnectionWrapper:
    """
    Returns a pooled MySQL connection wrapper to the unified MySQL database.
    Calling `.close()` returns the underlying connection cleanly to SQLAlchemy's QueuePool.
    """
    eng = _get_sync_engine()
    pooled_conn = eng.raw_connection()
    return MySQLConnectionWrapper(pooled_conn)
