"""
Enterprise Admin Service Layer:
Provides universal CRUD operations, database schema discovery,
smart search/pagination, bulk import/export for Excel, CSV, DOCX, JSON,
and template generation across all project databases.
"""

import io
import re
import csv
import json
import math
import uuid
import datetime
from typing import Dict, List, Any, Optional, Tuple, Union, Set
import pandas as pd
import pymysql

from flight_aggregator.core.db_helper import get_db_connection, DbRow
from flight_aggregator.core.security import (
    escape_like_wildcards,
    neutralize_spreadsheet_cell,
    sanitize_external_url,
)

try:
    import docx
    HAS_DOCX = True
except ImportError:
    HAS_DOCX = False


TABLE_DEFINITIONS: Dict[str, Dict[str, Any]] = {
    "flights": {
        "title": "Commercial Flights",
        "category": "Flights",
        "description": "Active Indian domestic flight operations, statuses, terminals and schedule links.",
        "icon": "plane",
        "primary_key": "id",
        "search_fields": ["flight_number", "terminal_origin", "terminal_destination", "flight_status"],
        "default_sort": "id",
    },
    "flight_schedules": {
        "title": "Flight Timetables",
        "category": "Flights",
        "description": "Weekly recurring operating schedules, days of operation, and standard timings.",
        "icon": "calendar",
        "primary_key": "id",
        "search_fields": ["flight_number", "days_of_week"],
        "default_sort": "id",
    },
    "airports": {
        "title": "Airports Directory",
        "category": "Flights",
        "description": "All domestic and international airport nodes with IATA/ICAO codes and coordinates.",
        "icon": "map-pin",
        "primary_key": "id",
        "search_fields": ["iata_code", "icao_code", "name", "city", "country"],
        "default_sort": "city",
    },
    "airlines": {
        "title": "Airlines",
        "category": "Flights",
        "description": "Operating commercial carriers, callsigns, country and logo URLs.",
        "icon": "send",
        "primary_key": "id",
        "search_fields": ["iata_code", "icao_code", "name", "country"],
        "default_sort": "name",
    },
    "routes": {
        "title": "Flight Routes",
        "category": "Flights",
        "description": "Origin-Destination airport connectivity corridors and physical aerial distance.",
        "icon": "navigation",
        "primary_key": "id",
        "search_fields": ["origin_airport_id", "destination_airport_id"],
        "default_sort": "id",
    },
    "rail_time": {
        "title": "Trains Timetable Master",
        "category": "Trains",
        "description": "Indian Railways trains, types (Vande Bharat, Rajdhani, etc.), timings and days.",
        "icon": "train",
        "primary_key": "id",
        "search_fields": ["trainno", "trainname", "traintype", "origin_stationname", "destination_stationname", "slug"],
        "default_sort": "trainno",
    },
    "rail_route": {
        "title": "Train Halts & Stops",
        "category": "Trains",
        "description": "Intermediate station halts, stop sequence, arrival/departure timings, and distances.",
        "icon": "git-commit",
        "primary_key": "id",
        "search_fields": ["trainno", "stationcode", "stationname", "route"],
        "default_sort": "id",
    },
    "rail_stations": {
        "title": "Railway Stations",
        "category": "Trains",
        "description": "Indian Railway stations directory with IRCTC codes and train frequency counts.",
        "icon": "disc",
        "primary_key": "stationcode",
        "search_fields": ["stationcode", "stationname", "station_slug"],
        "default_sort": "train_count",
    },
    "bus_info": {
        "title": "City Bus Routes",
        "category": "City Buses",
        "description": "Metropolitan municipal bus routes across Delhi (DTC), Mumbai, Bengaluru & Chennai.",
        "icon": "bus",
        "primary_key": "id",
        "search_fields": ["bus_no", "origin_stationname", "destination_stationname", "city", "slug"],
        "default_sort": "bus_no",
    },
    "bus_route_info": {
        "title": "City Bus Stops & Route Sequence",
        "category": "City Buses",
        "description": "Bus route stops, sequence order, and GPS coordinates for route mapping.",
        "icon": "list",
        "primary_key": "id",
        "search_fields": ["bus_no", "station_between", "city"],
        "default_sort": "id",
    },
    "intracity_bus_routes": {
        "title": "Intracity Master Corridors",
        "category": "City Buses",
        "description": "High-frequency city corridors with telemetry, fares, operating slots and major stops.",
        "icon": "layers",
        "primary_key": "id",
        "search_fields": ["city", "route_number", "operator", "origin_terminal", "destination_terminal", "major_stops"],
        "default_sort": "route_number",
    },
    "bus_services": {
        "title": "Intercity Bus Trips",
        "category": "Intercity Buses",
        "description": "Intercity luxury sleeper and Volvo express buses connecting major Indian cities.",
        "icon": "truck",
        "primary_key": "id",
        "search_fields": ["service_number", "origin_city", "destination_city", "bus_type"],
        "default_sort": "id",
    },
    "bus_operators": {
        "title": "Bus Fleet Operators",
        "category": "Intercity Buses",
        "description": "Intercity private and state transport operators and safety ratings.",
        "icon": "shield",
        "primary_key": "id",
        "search_fields": ["name"],
        "default_sort": "name",
    },
    "hotels": {
        "title": "Hotels & Stays Directory",
        "category": "Hotels",
        "description": "Verified hotel stays, categories, reviews, geo-coordinates, and directory contacts.",
        "icon": "home",
        "primary_key": "id",
        "search_fields": [
            "name", "area", "city", "state", "category", "review", "amenity", "address",
            "phone", "run_id", "source_file", "pincode"
        ],
        "default_sort": "id",
        "column_order": [
            "run_id", "name", "category", "review", "amenity", "area", "latitude", "longitude",
            "distance_km", "address", "rating", "phone", "opening_hours",
            "coordinate_source", "category_source", "aliases", "maps_url", "source_file",
            "city", "state", "pincode", "is_active", "created_at"
        ],
        "template_columns": [
            "Run ID", "Name", "Category", "Review", "Area", "Latitude", "Longitude",
            "Distance Km", "Address", "Rating", "Phone", "Opening Hours",
            "Coordinate Source", "Category Source", "Aliases", "Maps Url", "Source File"
        ],
    },
}


class AdminService:
    # Ordered natural duplicate-key tuples per table (checked case-insensitively on strings).
    # If ALL columns in any tuple are non-empty and match an existing DB row, the row is a duplicate.
    UNIQUE_KEY_STRATEGIES: Dict[str, List[Tuple[str, ...]]] = {
        "hotels": [
            ("maps_url",),
            ("name", "city"),
            ("name", "cityslug"),
            ("name", "area"),
            ("name", "address"),
            ("name", "pincode"),
            ("name", "phone"),
        ],
        "airports": [("iata_code",), ("icao_code",), ("name", "city")],
        "airlines": [("iata_code",), ("icao_code",), ("name",)],
        "routes": [("origin_airport_id", "destination_airport_id")],
        "flights": [
            ("flight_number", "route_id", "departure_time"),
            ("flight_number", "airline_id", "departure_time"),
            ("flight_number", "departure_time"),
        ],
        "flight_schedules": [
            ("flight_number", "airline_id", "route_id", "days_of_week", "scheduled_departure"),
            ("flight_number", "route_id", "days_of_week", "scheduled_departure"),
            ("flight_number", "scheduled_departure", "days_of_week"),
        ],
        "rail_time": [("trainno",), ("slug",), ("trainname", "origin_stationname", "destination_stationname")],
        "rail_route": [("trainno", "stationcode", "stationno"), ("trainno", "stationcode"), ("trainno", "stationno", "stationname")],
        "rail_stations": [("stationcode",), ("station_slug",), ("stationname",)],
        "bus_info": [("bus_no", "city"), ("slug",), ("bus_no", "origin_stationname", "destination_stationname")],
        "bus_route_info": [("bus_no", "city", "stop_seq", "station_between"), ("bus_no", "stop_seq", "station_between")],
        "intracity_bus_routes": [
            ("city", "route_number", "origin_terminal", "destination_terminal"),
            ("city", "route_number", "bus_type", "origin_terminal"),
            ("city", "route_number", "operator"),
        ],
        "bus_services": [
            ("service_number", "origin_city", "destination_city", "departure_time"),
            ("service_number", "operator_id", "departure_time"),
            ("service_number", "departure_time"),
        ],
        "bus_operators": [("name",)],
    }

    _SYSTEM_AUDIT_COLS: Set[str] = {"id", "uuid", "created_at", "updated_at", "slug", "cityslug", "stateslug"}

    @staticmethod
    def _norm_key_val(val: Any) -> str:
        if val is None:
            return ""
        if isinstance(val, bool):
            return "1" if val else "0"
        if isinstance(val, float):
            if math.isnan(val):
                return ""
            if val.is_integer():
                return str(int(val))
            return str(val).strip().lower()
        if isinstance(val, (datetime.datetime,)):
            return val.strftime("%Y-%m-%d %H:%M:%S")
        if isinstance(val, (datetime.date,)):
            return val.strftime("%Y-%m-%d")
        if isinstance(val, datetime.timedelta):
            total_secs = int(val.total_seconds())
            hrs = (total_secs // 3600) % 24
            mins = (total_secs % 3600) // 60
            secs = total_secs % 60
            return f"{hrs:02d}:{mins:02d}:{secs:02d}"
        s = re.sub(r"\s+", " ", str(val).strip().lower())
        s = re.sub(r"^(\d{4}-\d{2}-\d{2})t(\d{2}:\d{2}(?::\d{2})?).*$", r"\1 \2", s)
        tm = re.match(r"^(\d{1,2}):(\d{2})(?::(\d{2}))?$", s)
        if tm:
            h, m, sec = int(tm.group(1)), int(tm.group(2)), int(tm.group(3) or 0)
            if 0 <= h <= 23 and 0 <= m <= 59 and 0 <= sec <= 59:
                return f"{h:02d}:{m:02d}:{sec:02d}"
        return s

    @staticmethod
    def _build_col_match(col: str, val: Any) -> Optional[Tuple[str, Any]]:
        if val is None or val == "":
            return None
        if isinstance(val, bool):
            return (f"`{col}` = ?", 1 if val else 0)
        if isinstance(val, (int, float)):
            if isinstance(val, float) and math.isnan(val):
                return None
            return (f"`{col}` = ?", int(val) if isinstance(val, float) and val.is_integer() else val)
        norm_v = AdminService._norm_key_val(val)
        if not norm_v:
            return None
        # Datetime string (YYYY-MM-DD HH:MM or YYYY-MM-DD HH:MM:SS) matches MySQL DATETIME columns cleanly
        if re.match(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}(?::\d{2})?$", norm_v):
            ts_val = norm_v + ":00" if len(norm_v) == 16 else norm_v
            return (f"(`{col}` = ? OR LOWER(TRIM(CAST(`{col}` AS CHAR))) = ?)", (ts_val, norm_v))
        # Time string (H:MM, HH:MM or HH:MM:SS) matches MySQL TIME and VARCHAR time columns cleanly
        tm = re.match(r"^(\d{1,2}):(\d{2})(?::(\d{2}))?$", norm_v)
        if tm:
            h, m, s = int(tm.group(1)), int(tm.group(2)), int(tm.group(3) or 0)
            if 0 <= h <= 23 and 0 <= m <= 59 and 0 <= s <= 59:
                hhmmss = f"{h:02d}:{m:02d}:{s:02d}"
                hhmm = f"{h:02d}:{m:02d}"
                return (
                    f"(`{col}` = ? OR LOWER(TRIM(CAST(`{col}` AS CHAR))) = ? OR LOWER(TRIM(CAST(`{col}` AS CHAR))) = ?)",
                    (hhmmss, hhmmss, hhmm),
                )
        return (f"LOWER(TRIM(`{col}`)) = ?", norm_v)

    @staticmethod
    def _find_existing_duplicate(
        cur,
        table_key: str,
        row_data: Dict[str, Any],
        pk_col: str,
        valid_col_names: Set[str],
        check_pk: bool = True,
        exclude_pk_val: Optional[Any] = None,
    ) -> Optional[Any]:
        """
        Checks if a matching record already exists in `table_key` by primary key,
        configured natural unique-key tuples, or exact non-system user field match.
        Returns matching primary key or None.
        """
        def _exclude_clause(parts: List[str], params: List[Any]) -> None:
            if exclude_pk_val is not None:
                parts.append(f"`{pk_col}` != ?")
                params.append(exclude_pk_val)

        if check_pk and pk_col in row_data and row_data[pk_col] not in (None, ""):
            m = AdminService._build_col_match(pk_col, row_data[pk_col])
            if m:
                expr, pval = m
                parts = [expr]
                params = list(pval) if isinstance(pval, tuple) else [pval]
                _exclude_clause(parts, params)
                cur.execute(f"SELECT `{pk_col}` FROM `{table_key}` WHERE {' AND '.join(parts)} LIMIT 1", params)
                res = cur.fetchone()
                if res:
                    return res[0]

        strategy_checked = False
        for key_tuple in AdminService.UNIQUE_KEY_STRATEGIES.get(table_key, []):
            if not all(k in valid_col_names and row_data.get(k) not in (None, "") for k in key_tuple):
                continue
            where_parts: List[str] = []
            params: List[Any] = []
            for k in key_tuple:
                m = AdminService._build_col_match(k, row_data[k])
                if not m:
                    where_parts = []
                    break
                expr, pval = m
                where_parts.append(expr)
                if isinstance(pval, tuple):
                    params.extend(pval)
                else:
                    params.append(pval)
            if not where_parts:
                continue
            strategy_checked = True
            _exclude_clause(where_parts, params)
            cur.execute(
                f"SELECT `{pk_col}` FROM `{table_key}` WHERE {' AND '.join(where_parts)} LIMIT 1",
                params,
            )
            res = cur.fetchone()
            if res:
                return res[0]

        # Exact fallback when partial form/file data omits part of a natural strategy tuple
        if not strategy_checked:
            fallback_parts: List[str] = []
            fallback_params: List[Any] = []
            for k, v in row_data.items():
                if k in AdminService._SYSTEM_AUDIT_COLS or k == pk_col or k not in valid_col_names:
                    continue
                if v in (None, ""):
                    continue
                m = AdminService._build_col_match(k, v)
                if m:
                    expr, pval = m
                    fallback_parts.append(expr)
                    if isinstance(pval, tuple):
                        fallback_params.extend(pval)
                    else:
                        fallback_params.append(pval)
            if fallback_parts:
                _exclude_clause(fallback_parts, fallback_params)
                cur.execute(
                    f"SELECT `{pk_col}` FROM `{table_key}` WHERE {' AND '.join(fallback_parts)} LIMIT 1",
                    fallback_params,
                )
                res = cur.fetchone()
                if res:
                    return res[0]

        return None

    @staticmethod
    def _build_batch_key_signatures(
        table_key: str,
        row_data: Dict[str, Any],
        pk_col: str,
        include_pk: bool = False,
    ) -> List[Tuple[str, ...]]:
        """Builds normalized hashable signatures for deduplicating rows within a single import batch."""
        sigs: List[Tuple[str, ...]] = []
        if include_pk and pk_col in row_data and row_data[pk_col] not in (None, ""):
            sigs.append(("__pk__", AdminService._norm_key_val(row_data[pk_col])))
        for key_tuple in AdminService.UNIQUE_KEY_STRATEGIES.get(table_key, []):
            vals = [AdminService._norm_key_val(row_data.get(k)) for k in key_tuple]
            if all(vals):
                sigs.append(tuple([",".join(key_tuple)] + vals))
        if not sigs:
            row_items = sorted(
                (k, AdminService._norm_key_val(v))
                for k, v in row_data.items()
                if k not in AdminService._SYSTEM_AUDIT_COLS and k != pk_col and v not in (None, "")
            )
            if row_items:
                sigs.append(("__exact__",) + tuple(f"{k}={v}" for k, v in row_items))
        return sigs

    @staticmethod
    def _ensure_hotel_slug(cur, row_data: Dict[str, Any], valid_col_names: Set[str]) -> None:
        """Auto-populates cityslug, stateslug, and a unique hotel slug if missing."""
        if row_data.get("city") and "cityslug" in valid_col_names and not row_data.get("cityslug"):
            row_data["cityslug"] = AdminService.slugify(str(row_data["city"]))
        if row_data.get("state") and "stateslug" in valid_col_names and not row_data.get("stateslug"):
            row_data["stateslug"] = AdminService.slugify(str(row_data["state"]))
        if "slug" in valid_col_names and not row_data.get("slug") and row_data.get("name"):
            base_slug = AdminService.slugify(str(row_data["name"])) or "hotel"
            candidate = base_slug
            cur.execute("SELECT id FROM `hotels` WHERE `slug` = ? LIMIT 1", (candidate,))
            if cur.fetchone():
                c_slug = row_data.get("cityslug") or AdminService.slugify(str(row_data.get("city", "")))
                if c_slug:
                    candidate = f"{base_slug}-{c_slug}"
                    cur.execute("SELECT id FROM `hotels` WHERE `slug` = ? LIMIT 1", (candidate,))
                if c_slug and cur.fetchone() or not c_slug:
                    candidate = f"{base_slug}-{uuid.uuid4().hex[:6]}"
            row_data["slug"] = candidate

    @staticmethod
    def get_overview_stats() -> Dict[str, Any]:
        """Fetches live record counts and health status across all transport tables."""
        with get_db_connection("flight_aggregator") as conn:
            cur = conn.cursor()
            stats = {}
            total_records = 0
            for tbl in TABLE_DEFINITIONS.keys():
                try:
                    cur.execute(f"SELECT COUNT(*) FROM `{tbl}`")
                    c = cur.fetchone()[0]
                    stats[tbl] = c
                    total_records += c
                except Exception:
                    stats[tbl] = 0

            return {
                "status": "healthy",
                "database_engine": "MySQL 8.0 Enterprise (InnoDB)",
                "total_records": total_records,
                "table_counts": stats,
                "summary": {
                    "flights": stats.get("flights", 0),
                    "flight_schedules": stats.get("flight_schedules", 0),
                    "airports": stats.get("airports", 0),
                    "airlines": stats.get("airlines", 0),
                    "trains": stats.get("rail_time", 0),
                    "train_halts": stats.get("rail_route", 0),
                    "rail_stations": stats.get("rail_stations", 0),
                    "city_buses": stats.get("bus_info", 0),
                    "city_stops": stats.get("bus_route_info", 0),
                    "intercity_buses": stats.get("bus_services", 0),
                    "hotels": stats.get("hotels", 0),
                }
            }

    @staticmethod
    def get_table_metadata() -> List[Dict[str, Any]]:
        """Returns metadata, categories, icons, and primary keys for all manageable tables."""
        tables = []
        with get_db_connection("flight_aggregator") as conn:
            cur = conn.cursor()
            for key, meta in TABLE_DEFINITIONS.items():
                try:
                    cur.execute(f"SELECT COUNT(*) FROM `{key}`")
                    row_count = cur.fetchone()[0]
                except Exception:
                    row_count = 0

                columns = AdminService._get_columns_for_table(conn, key)
                tables.append({
                    "key": key,
                    "title": meta["title"],
                    "category": meta["category"],
                    "description": meta["description"],
                    "icon": meta["icon"],
                    "primary_key": meta["primary_key"],
                    "row_count": row_count,
                    "columns": columns,
                    "search_fields": meta["search_fields"]
                })
        return tables

    @staticmethod
    def _get_columns_for_table(conn, table_name: str) -> List[Dict[str, Any]]:
        """Retrieves column schema details (name, type, nullable, is_pk) for a table."""
        cur = conn.cursor()
        cols = []
        try:
            cur.execute(f"DESCRIBE `{table_name}`")
            for r in cur.fetchall():
                col_name = r["Field"]
                col_type = r["Type"]
                is_nullable = (r["Null"] == "YES")
                is_pk = (r["Key"] == "PRI")
                auto_inc = ("auto_increment" in str(r.get("Extra", "")).lower())

                # Classify data type for frontend forms
                field_type = "text"
                type_lower = col_type.lower()
                if "int" in type_lower:
                    field_type = "number"
                elif "float" in type_lower or "double" in type_lower or "decimal" in type_lower:
                    field_type = "decimal"
                elif "bool" in type_lower or "tinyint(1)" in type_lower:
                    field_type = "boolean"
                elif "datetime" in type_lower or "timestamp" in type_lower:
                    field_type = "datetime"
                elif "time" in type_lower:
                    field_type = "time"
                elif "date" in type_lower:
                    field_type = "date"
                elif "text" in type_lower:
                    field_type = "textarea"

                col_default = r["Default"] if "Default" in r else None

                label_map = {
                    "run_id": "Run ID",
                    "name": "Name",
                    "amenity": "Amenity",
                    "category": "Category",
                    "area": "Area",
                    "latitude": "Latitude",
                    "longitude": "Longitude",
                    "distance_km": "Distance Km",
                    "address": "Address",
                    "rating": "Rating",
                    "phone": "Phone",
                    "opening_hours": "Opening Hours",
                    "coordinate_source": "Coordinate Source",
                    "category_source": "Category Source",
                    "aliases": "Aliases",
                    "maps_url": "Maps Url",
                    "source_file": "Source File",
                    "city": "City",
                    "state": "State",
                    "pincode": "Pincode",
                    "is_active": "Status",
                    "created_at": "Created At"
                }
                col_label = label_map.get(col_name, col_name.replace("_", " ").title())

                cols.append({
                    "name": col_name,
                    "type": col_type,
                    "field_type": field_type,
                    "is_nullable": is_nullable,
                    "is_pk": is_pk,
                    "is_auto": auto_inc,
                    "default": col_default,
                    "label": col_label
                })
        except Exception:
            pass

        # If explicit column_order is configured, prioritize that order
        if table_name in TABLE_DEFINITIONS and "column_order" in TABLE_DEFINITIONS[table_name]:
            order_list = TABLE_DEFINITIONS[table_name]["column_order"]
            cols_dict = {c["name"]: c for c in cols}
            ordered_cols = []
            for col_target in order_list:
                if col_target in cols_dict:
                    ordered_cols.append(cols_dict.pop(col_target))
            for rem_col in cols_dict.values():
                ordered_cols.append(rem_col)
            cols = ordered_cols

        return cols

    @staticmethod
    def _search_where(table_key: str, search: Optional[str], valid_col_names: List[str]) -> Tuple[str, List[Any]]:
        """WHERE clause and parameters for the grid search across the table's search fields."""
        fields = [f for f in TABLE_DEFINITIONS[table_key]["search_fields"] if f in valid_col_names]
        if not (search and search.strip() and fields):
            return "", []
        term = f"%{escape_like_wildcards(search)}%"
        return "WHERE (" + " OR ".join(f"`{f}` LIKE ? ESCAPE '!'" for f in fields) + ")", [term] * len(fields)

    @staticmethod
    def count_records(table_key: str, search: Optional[str] = None) -> Optional[int]:
        """Rows matching a grid search. None instead of 0, so that the cache never remembers "no rows"."""
        if table_key not in TABLE_DEFINITIONS:
            raise ValueError(f"Unknown table key: {table_key}")
        with get_db_connection("flight_aggregator") as conn:
            cur = conn.cursor()
            columns = [c["name"] for c in AdminService._get_columns_for_table(conn, table_key)]
            where_sql, params = AdminService._search_where(table_key, search, columns)
            cur.execute(f"SELECT COUNT(*) FROM `{table_key}` {where_sql}", params)
            return cur.fetchone()[0] or None

    @staticmethod
    def get_records(
        table_key: str,
        page: int = 1,
        limit: int = 25,
        search: Optional[str] = None,
        sort_by: Optional[str] = None,
        sort_order: str = "asc",
        total: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Queries paginated records with dynamic multi-field search and sorting.
        `total` is the matching row count when the caller already knows it (see count_records).
        """
        if table_key not in TABLE_DEFINITIONS:
            raise ValueError(f"Unknown table key: {table_key}")

        meta = TABLE_DEFINITIONS[table_key]
        page = max(1, int(page))
        limit = min(200, max(5, int(limit)))
        offset = (page - 1) * limit

        with get_db_connection("flight_aggregator") as conn:
            cur = conn.cursor()
            cols_meta = AdminService._get_columns_for_table(conn, table_key)
            valid_col_names = [c["name"] for c in cols_meta]

            # Validate sort column
            if not sort_by or sort_by not in valid_col_names:
                sort_by = meta["default_sort"]
                if sort_by not in valid_col_names:
                    sort_by = meta["primary_key"]

            sort_order = "DESC" if str(sort_order).lower() == "desc" else "ASC"

            where_sql, params = AdminService._search_where(table_key, search, valid_col_names)
            pk_col = meta["primary_key"]
            from_end = False
            if total is None or (not where_sql and offset > total // 2):
                # A page in the second half is counted from the end, which needs the exact current total
                cur.execute(f"SELECT COUNT(*) FROM `{table_key}` {where_sql}", params)
                total = cur.fetchone()[0]
                from_end = not where_sql and offset > total // 2

            take, skip, inner_order = limit, offset, sort_order
            if from_end:
                take = max(0, min(limit, total - offset))
                skip = max(0, total - offset - take)
                inner_order = "ASC" if sort_order == "DESC" else "DESC"

            # Pick the page's ids first (from an index where there is one) and read full rows only for
            # those. The primary key settles ties, so a row never repeats or goes missing between pages.
            def _order(prefix: str, direction: str) -> str:
                keys = [sort_by] if sort_by == pk_col else [sort_by, pk_col]
                return ", ".join(f"{prefix}`{k}` {direction}" for k in keys)

            rows = []
            if total and take:
                page_cols = ", ".join(f"t.`{c}`" for c in valid_col_names)
                cur.execute(
                    f"SELECT {page_cols} FROM ("
                    f"SELECT `{pk_col}` FROM `{table_key}` {where_sql} ORDER BY {_order('', inner_order)} LIMIT ? OFFSET ?"
                    f") page_ids JOIN `{table_key}` t ON t.`{pk_col}` = page_ids.`{pk_col}` ORDER BY {_order('t.', sort_order)}",
                    params + [int(take), int(skip)],
                )
                rows = [dict(r) for r in cur.fetchall()]

            pages = math.ceil(total / limit) if limit else 1

            return {
                "table": table_key,
                "title": meta["title"],
                "primary_key": meta["primary_key"],
                "records": rows,
                "total": total,
                "page": page,
                "limit": limit,
                "pages": pages,
                "sort_by": sort_by,
                "sort_order": sort_order.lower(),
                "columns": cols_meta,
            }

    @staticmethod
    def get_record_by_id(table_key: str, record_id: Any) -> Optional[Dict[str, Any]]:
        """Retrieves a single record by primary key."""
        if table_key not in TABLE_DEFINITIONS:
            raise ValueError(f"Unknown table key: {table_key}")
        pk_col = TABLE_DEFINITIONS[table_key]["primary_key"]

        with get_db_connection("flight_aggregator") as conn:
            cur = conn.cursor()
            cur.execute(f"SELECT * FROM `{table_key}` WHERE `{pk_col}` = ? LIMIT 1", (record_id,))
            row = cur.fetchone()
            return dict(row) if row else None

    @staticmethod
    def create_record(table_key: str, data: Dict[str, Any]) -> Dict[str, Any]:
        """Creates a new record with auto-generation of UUIDs and timestamps where appropriate."""
        if table_key not in TABLE_DEFINITIONS:
            raise ValueError(f"Unknown table key: {table_key}")

        with get_db_connection("flight_aggregator") as conn:
            cur = conn.cursor()
            cols_meta = AdminService._get_columns_for_table(conn, table_key)
            col_info_map = {c["name"]: c for c in cols_meta}
            valid_col_names = set(col_info_map.keys())

            insert_dict = {}
            for k, v in data.items():
                if k in valid_col_names:
                    # Sanitize empty string to None if nullable
                    if v == "" and k != TABLE_DEFINITIONS[table_key]["primary_key"]:
                        v = None
                    elif v is not None and col_info_map[k].get("field_type") == "datetime" and isinstance(v, str):
                        v = re.sub(r'^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}(?::\d{2})?).*$', r'\1 \2', v.strip())
                    elif k in ("maps_url", "logo_url") and isinstance(v, str) and v.strip():
                        cleaned_url = sanitize_external_url(v, allow_relative=(k == "logo_url"), default="")
                        if not cleaned_url:
                            raise ValueError(f"Unsafe or unsupported URL scheme in '{k}'. Only http/https URLs are allowed.")
                        v = cleaned_url
                    insert_dict[k] = v

            # Check duplicate BEFORE populating auto uuid/timestamps so partial fallback only checks user fields
            pk_col = TABLE_DEFINITIONS[table_key]["primary_key"]
            if table_key == "hotels" and insert_dict.get("city") and "cityslug" in valid_col_names and not insert_dict.get("cityslug"):
                insert_dict["cityslug"] = AdminService.slugify(str(insert_dict["city"]))
            existing_match = AdminService._find_existing_duplicate(
                cur, table_key, insert_dict, pk_col, valid_col_names, check_pk=True
            )
            if existing_match is not None:
                raise ValueError(
                    f"Duplicate entry detected in {TABLE_DEFINITIONS[table_key]['title']} "
                    f"(matches existing record ID: {existing_match}). Duplicate data cannot be inserted again."
                )

            # Auto-populate uuid if exists in table and not provided
            if "uuid" in valid_col_names and "uuid" not in insert_dict:
                insert_dict["uuid"] = str(uuid.uuid4())

            now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            if "created_at" in valid_col_names and "created_at" not in insert_dict:
                insert_dict["created_at"] = now_str
            if "updated_at" in valid_col_names and "updated_at" not in insert_dict:
                insert_dict["updated_at"] = now_str

            # Auto-compute slugs and inferred location for hotels
            if table_key == "hotels":
                AdminService._ensure_hotel_slug(cur, insert_dict, valid_col_names)

            # Auto-populate missing non-nullable columns without defaults
            for c_info in cols_meta:
                c_name = c_info["name"]
                if c_name not in insert_dict or insert_dict[c_name] is None:
                    if not c_info.get("is_nullable") and c_info.get("default") is None and not c_info.get("is_auto"):
                        if c_name == TABLE_DEFINITIONS[table_key]["primary_key"]:
                            continue
                        f_type = c_info.get("field_type")
                        if "active" in c_name.lower() or "enabled" in c_name.lower():
                            insert_dict[c_name] = 1
                        elif f_type in ("number", "decimal"):
                            insert_dict[c_name] = 0
                        elif f_type == "boolean":
                            insert_dict[c_name] = 1
                        elif f_type == "datetime":
                            insert_dict[c_name] = now_str
                        elif f_type == "time":
                            insert_dict[c_name] = "00:00:00"
                        elif f_type == "date":
                            insert_dict[c_name] = datetime.datetime.now().strftime("%Y-%m-%d")
                        else:
                            insert_dict[c_name] = ""

            col_names = list(insert_dict.keys())
            if not col_names:
                raise ValueError("No valid columns provided for insertion.")

            cols_sql = ", ".join([f"`{c}`" for c in col_names])
            placeholders = ", ".join(["?"] * len(col_names))
            values = [insert_dict[c] for c in col_names]

            cur.execute(f"INSERT INTO `{table_key}` ({cols_sql}) VALUES ({placeholders})", values)
            conn.commit()

            pk_col = TABLE_DEFINITIONS[table_key]["primary_key"]
            last_id = cur.lastrowid
            if last_id and pk_col in ("id", "id"):
                insert_dict[pk_col] = last_id

            return insert_dict

    @staticmethod
    def update_record(table_key: str, record_id: Any, data: Dict[str, Any]) -> Dict[str, Any]:
        """Updates an existing record matching primary key."""
        if table_key not in TABLE_DEFINITIONS:
            raise ValueError(f"Unknown table key: {table_key}")
        pk_col = TABLE_DEFINITIONS[table_key]["primary_key"]

        with get_db_connection("flight_aggregator") as conn:
            cur = conn.cursor()
            cols_meta = AdminService._get_columns_for_table(conn, table_key)
            valid_col_names = set(c["name"] for c in cols_meta)

            update_dict = {}
            for k, v in data.items():
                if k in valid_col_names and k != pk_col:
                    if v == "":
                        v = None
                    elif k in ("maps_url", "logo_url") and isinstance(v, str) and v.strip():
                        cleaned_url = sanitize_external_url(v, allow_relative=(k == "logo_url"), default="")
                        if not cleaned_url:
                            raise ValueError(f"Unsafe or unsupported URL scheme in '{k}'. Only http/https URLs are allowed.")
                        v = cleaned_url
                    update_dict[k] = v

            if "updated_at" in valid_col_names and "updated_at" not in update_dict:
                update_dict["updated_at"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

            # Auto-update slugs if city or state was modified
            if table_key == "hotels":
                if "city" in update_dict and update_dict["city"] and "cityslug" in valid_col_names:
                    update_dict["cityslug"] = AdminService.slugify(str(update_dict["city"]))
                if "state" in update_dict and update_dict["state"] and "stateslug" in valid_col_names:
                    update_dict["stateslug"] = AdminService.slugify(str(update_dict["state"]))

            if not update_dict:
                raise ValueError("No fields to update.")

            # Prevent updating a record into a duplicate of another existing record
            cur.execute(f"SELECT * FROM `{table_key}` WHERE `{pk_col}` = ? LIMIT 1", (record_id,))
            existing_row = cur.fetchone()
            if existing_row:
                merged_row = dict(existing_row)
                merged_row.update(update_dict)
                dup_id = AdminService._find_existing_duplicate(
                    cur, table_key, merged_row, pk_col, valid_col_names, check_pk=False, exclude_pk_val=record_id
                )
                if dup_id is not None:
                    raise ValueError(
                        f"Duplicate entry detected in {TABLE_DEFINITIONS[table_key]['title']} "
                        f"(matches existing record ID: {dup_id}). Update cancelled to prevent duplicates."
                    )

            set_clauses = [f"`{k}` = ?" for k in update_dict.keys()]
            values = list(update_dict.values()) + [record_id]

            cur.execute(f"UPDATE `{table_key}` SET {', '.join(set_clauses)} WHERE `{pk_col}` = ?", values)
            conn.commit()

            return AdminService.get_record_by_id(table_key, record_id) or update_dict

    @staticmethod
    def delete_record(table_key: str, record_id: Any) -> bool:
        """Deletes a single record by primary key."""
        if table_key not in TABLE_DEFINITIONS:
            raise ValueError(f"Unknown table key: {table_key}")
        pk_col = TABLE_DEFINITIONS[table_key]["primary_key"]

        with get_db_connection("flight_aggregator") as conn:
            cur = conn.cursor()
            cur.execute(f"DELETE FROM `{table_key}` WHERE `{pk_col}` = ?", (record_id,))
            conn.commit()
            return cur.rowcount > 0

    @staticmethod
    def bulk_delete_records(table_key: str, record_ids: List[Any]) -> int:
        """Bulk deletes multiple records by a bounded list of primary keys (max 500)."""
        if table_key not in TABLE_DEFINITIONS:
            raise ValueError(f"Unknown table key: {table_key}")
        if not record_ids:
            return 0
        if len(record_ids) > 500:
            raise ValueError("Bulk delete is limited to a maximum of 500 records per request.")
        pk_col = TABLE_DEFINITIONS[table_key]["primary_key"]

        with get_db_connection("flight_aggregator") as conn:
            cur = conn.cursor()
            placeholders = ", ".join(["?"] * len(record_ids))
            cur.execute(f"DELETE FROM `{table_key}` WHERE `{pk_col}` IN ({placeholders})", record_ids)
            conn.commit()
            return cur.rowcount

    # =========================================================================
    # UNIVERSAL FILE IMPORT & EXPORT (EXCEL, CSV, DOCX, JSON)
    # =========================================================================

    COMMON_COLUMN_ALIASES: Dict[str, List[str]] = {
        # Hotels & Scraper / Excel Data
        "run_id": ["run id", "run_id", "runid", "run", "job_id", "run_uuid", "job_run", ""],
        "name": [
            "hotel_name", "hotel name", "property_name", "property name", "hotel", "property", "stay_name", "stay name",
            "stay", "resort_name", "resort", "hotelname", "title", "establishment", "name_of_hotel", "hotel_title",
            "place_name", "hotel_nm"
        ],
        "amenity": ["amenity", "amenities", "facilities", "features", "services", "amenity_list", "tags", "inclusions", "perks"],
        "category": [
            "type", "hotel_type", "hotel type", "property_type", "property type", "stay_type", "stay type",
            "star_category", "star category", "class", "classification", "tier", "grade", "hotel_category", "stars"
        ],
        "area": ["area", "locality", "suburb", "zone", "sector", "neighbourhood", "neighborhood"],
        "latitude": ["latitude", "lat", "lat_coord", "gps_lat"],
        "longitude": ["longitude", "lng", "lon", "long", "lng_coord", "gps_lng"],
        "distance_km": ["distance km", "distance_km", "distance", "distance (km)", "dist_km", "dist km", "dist"],
        "address": ["full_address", "full address", "street", "locality", "address_line", "location_address", "street_address", "hotel_address", "hotel address"],
        "rating": ["stars", "star_rating", "star rating", "user_rating", "user rating", "rating_score", "score", "review_rating", "ratings", "reviews_score"],
        "phone": ["phone", "phone_number", "phone number", "mobile", "mobile_number", "mobile no", "contact", "contact_no", "contact no", "telephone", "tel", "contact_phone"],
        "opening_hours": ["opening hours", "opening_hours", "hours", "timing", "timings", "operating_hours", "schedule"],
        "coordinate_source": ["coordinate source", "coordinate_source", "coord_source", "coord source", "location_source"],
        "category_source": ["category source", "category_source", "cat_source", "cat source"],
        "aliases": ["aliases", "alias", "alternative names", "alt_name", "alt_names"],
        "maps_url": ["maps url", "maps_url", "map_url", "map url", "google maps url", "google map link", "google_maps_url", "gmaps_url", "maps link", "map link"],
        "source_file": ["source file", "source_file", "sourcefile", "filename", "file_source", "batch_file", "chunk_file"],
        "city": ["location", "town", "city_name", "city name", "place", "destination", "city_town"],
        "state": ["province", "region", "state_name", "state name", "state_ut", "state/ut", "territory"],
        "hotel_group": ["chain", "hotel_chain", "hotel chain", "brand", "group", "operator", "company", "chain_name", "hotel_brand"],
        "contact_phone": ["phone", "phone_number", "phone number", "mobile", "mobile_number", "mobile no", "contact", "contact_no", "contact no", "telephone", "tel"],
        "is_active": ["active", "status", "enabled", "is_enabled", "is active", "published"],

        # Flights & Timetables
        "flight_number": ["flight_no", "flight no", "flight", "flight_code", "flight code", "flight_id", "code"],
        "airline_code": ["airline", "carrier", "carrier_code", "airline_code", "airline code", "airline_name"],
        "terminal_origin": ["origin_terminal", "departure_terminal", "dept_terminal", "origin_gate", "departure_gate"],
        "terminal_destination": ["dest_terminal", "destination_terminal", "arrival_terminal", "dest_gate", "arrival_gate"],
        "flight_status": ["status", "state", "operational_status"],
        "departure_time": ["dep_time", "dept_time", "departure", "dept", "dep"],
        "arrival_time": ["arr_time", "arrival", "arr"],
        "origin_code": ["origin", "from", "departure_airport", "source", "source_code"],
        "destination_code": ["dest", "destination", "to", "arrival_airport"],
        "aircraft_type": ["aircraft", "plane_type", "plane"],

        # Trains & Railway Stations
        "train_number": ["train_no", "train no", "train_num", "number", "train_code"],
        "train_name": ["name", "train", "train_title"],
        "source_station_name": ["source", "origin", "from_station", "source_station", "from"],
        "dest_station_name": ["dest", "destination", "to_station", "dest_station", "to"],
        "days_of_run": ["days", "running_days", "operating_days"],
        "station_code": ["code", "stn_code", "stn code", "ir_code"],
        "station_name": ["name", "station", "stn_name", "station_name"],

        # Buses
        "route_code": ["route_no", "route no", "route", "bus_no", "bus no", "code", "route_number"],
        "bus_name": ["name", "service_name", "bus"],
        "operator_name": ["operator", "agency", "travels", "bus_operator"],
        "origin_city": ["origin", "from", "source", "source_city"],
        "destination_city": ["destination", "dest", "to", "dest_city"],
        "fare": ["price", "ticket_price", "cost", "amount", "rate"]
    }

    CITY_TO_STATE: Dict[str, str] = {
        "agra": "Uttar Pradesh", "lucknow": "Uttar Pradesh", "varanasi": "Uttar Pradesh", "kanpur": "Uttar Pradesh",
        "noida": "Uttar Pradesh", "greater noida": "Uttar Pradesh", "mathura": "Uttar Pradesh", "vrindavan": "Uttar Pradesh",
        "prayagraj": "Uttar Pradesh", "allahabad": "Uttar Pradesh", "ayodhya": "Uttar Pradesh", "bareilly": "Uttar Pradesh",
        "jaipur": "Rajasthan", "udaipur": "Rajasthan", "jodhpur": "Rajasthan", "jaisalmer": "Rajasthan",
        "bikaner": "Rajasthan", "pushkar": "Rajasthan", "ajmer": "Rajasthan", "mount abu": "Rajasthan", "sawai madhopur": "Rajasthan",
        "delhi": "Delhi", "new delhi": "Delhi",
        "mumbai": "Maharashtra", "pune": "Maharashtra", "nagpur": "Maharashtra", "nashik": "Maharashtra", "shirdi": "Maharashtra",
        "lonavala": "Maharashtra", "mahabaleshwar": "Maharashtra", "aurangabad": "Maharashtra", "chhatrapati sambhajinagar": "Maharashtra",
        "bengaluru": "Karnataka", "bangalore": "Karnataka", "mysore": "Karnataka", "mysuru": "Karnataka", "coorg": "Karnataka",
        "hampi": "Karnataka", "mangalore": "Karnataka", "chikmagalur": "Karnataka",
        "chennai": "Tamil Nadu", "madurai": "Tamil Nadu", "coimbatore": "Tamil Nadu", "ooty": "Tamil Nadu",
        "kodaikanal": "Tamil Nadu", "rameshwaram": "Tamil Nadu", "kanyakumari": "Tamil Nadu",
        "kolkata": "West Bengal", "darjeeling": "West Bengal", "siliguri": "West Bengal", "kalimpong": "West Bengal",
        "hyderabad": "Telangana", "visakhapatnam": "Andhra Pradesh", "tirupati": "Andhra Pradesh", "vijayawada": "Andhra Pradesh",
        "panaji": "Goa", "goa": "Goa", "calangute": "Goa", "candolim": "Goa", "baga": "Goa", "margao": "Goa", "north goa": "Goa", "south goa": "Goa",
        "shimla": "Himachal Pradesh", "manali": "Himachal Pradesh", "dharamshala": "Himachal Pradesh", "kullu": "Himachal Pradesh", "dalhousie": "Himachal Pradesh", "kasauli": "Himachal Pradesh",
        "srinagar": "Jammu & Kashmir", "gulmarg": "Jammu & Kashmir", "pahalgam": "Jammu & Kashmir", "jammu": "Jammu & Kashmir", "leh": "Ladakh",
        "amritsar": "Punjab", "chandigarh": "Punjab / Haryana", "ludhiana": "Punjab", "jalandhar": "Punjab",
        "dehradun": "Uttarakhand", "rishikesh": "Uttarakhand", "haridwar": "Uttarakhand", "nainital": "Uttarakhand", "mussoorie": "Uttarakhand", "jim corbett": "Uttarakhand",
        "kochi": "Kerala", "thiruvananthapuram": "Kerala", "munnar": "Kerala", "alleppey": "Kerala", "alappuzha": "Kerala", "wayanad": "Kerala", "kovalam": "Kerala", "thekkady": "Kerala",
        "ahmedabad": "Gujarat", "surat": "Gujarat", "vadodara": "Gujarat", "rajkot": "Gujarat", "bhuj": "Gujarat", "gir": "Gujarat",
        "bhopal": "Madhya Pradesh", "indore": "Madhya Pradesh", "gwalior": "Madhya Pradesh", "khajuraho": "Madhya Pradesh", "ujjain": "Madhya Pradesh",
        "patna": "Bihar", "bodh gaya": "Bihar", "bhubaneswar": "Odisha", "puri": "Odisha", "ranchi": "Jharkhand",
        "guwahati": "Assam", "kaziranga": "Assam", "gangtok": "Sikkim", "shillong": "Meghalaya",
        "port blair": "Andaman and Nicobar", "havelock": "Andaman and Nicobar", "neil island": "Andaman and Nicobar"
    }

    PIN_PREFIX_MAP: Dict[str, Tuple[str, str]] = {
        "744": ("Port Blair", "Andaman and Nicobar"),
        "248": ("Dehradun", "Uttarakhand"),
        "249": ("Rishikesh", "Uttarakhand"),
        "685": ("Munnar", "Kerala"),
        "688": ("Alappuzha", "Kerala"),
        "686": ("Kumarakom", "Kerala"),
        "734": ("Darjeeling", "West Bengal"),
        "530": ("Visakhapatnam", "Andhra Pradesh"),
        "194": ("Leh", "Ladakh"),
        "230": ("Pratapgarh", "Uttar Pradesh"),
        "282": ("Agra", "Uttar Pradesh"),
        "302": ("Jaipur", "Rajasthan"),
        "110": ("Delhi", "Delhi"),
        "403": ("Goa", "Goa"),
    }

    SPECIFIC_CITIES: List[Tuple[str, str, str]] = [
        ("havelock", "Havelock Island", "Andaman and Nicobar"),
        ("neil island", "Neil Island", "Andaman and Nicobar"),
        ("shaheed dweep", "Neil Island", "Andaman and Nicobar"),
        ("swaraj dweep", "Havelock Island", "Andaman and Nicobar"),
        ("port blair", "Port Blair", "Andaman and Nicobar"),
        ("diglipur", "Diglipur", "Andaman and Nicobar"),
        ("leh", "Leh", "Ladakh"),
        ("kargil", "Kargil", "Ladakh"),
        ("nubra", "Nubra Valley", "Ladakh"),
        ("diskit", "Diskit", "Ladakh"),
        ("hunder", "Hunder", "Ladakh"),
        ("pangong", "Pangong", "Ladakh"),
        ("mussoorie", "Mussoorie", "Uttarakhand"),
        ("rishikesh", "Rishikesh", "Uttarakhand"),
        ("haridwar", "Haridwar", "Uttarakhand"),
        ("nainital", "Nainital", "Uttarakhand"),
        ("dehradun", "Dehradun", "Uttarakhand"),
        ("manali", "Manali", "Himachal Pradesh"),
        ("shimla", "Shimla", "Himachal Pradesh"),
        ("dharamshala", "Dharamshala", "Himachal Pradesh"),
        ("alappuzha", "Alappuzha", "Kerala"),
        ("alleppey", "Alappuzha", "Kerala"),
        ("munnar", "Munnar", "Kerala"),
        ("kochi", "Kochi", "Kerala"),
        ("darjeeling", "Darjeeling", "West Bengal"),
        ("calangute", "Calangute", "Goa"),
        ("panaji", "Panaji", "Goa"),
        ("baga", "Baga", "Goa"),
        ("candolim", "Candolim", "Goa"),
        ("agra", "Agra", "Uttar Pradesh"),
        ("jaipur", "Jaipur", "Rajasthan"),
        ("udaipur", "Udaipur", "Rajasthan"),
        ("jodhpur", "Jodhpur", "Rajasthan"),
    ]

    @staticmethod
    def slugify(text: str) -> str:
        """Generates clean, URL-safe alphanumeric kebab-case slugs."""
        if not text:
            return ""
        s = str(text).lower().strip()
        s = re.sub(r'[\s_]+', '-', s)
        s = re.sub(r'[^a-z0-9\-]', '', s)
        s = re.sub(r'-+', '-', s)
        return s.strip('-')

    @staticmethod
    def _infer_hotel_location(full_text: str, raw_row: Optional[Dict[str, Any]] = None) -> Tuple[Optional[str], Optional[str]]:
        """Infers (city, state) from address text, hotel name, and Indian 6-digit PIN codes."""
        text = str(full_text or "").lower()
        found_city = None
        found_state = None

        # 1. Pincode regex match
        m_pin = re.search(r'\b([1-9][0-9]{5})\b', text)
        if m_pin:
            p3 = m_pin.group(1)[:3]
            if p3 in AdminService.PIN_PREFIX_MAP:
                found_city, found_state = AdminService.PIN_PREFIX_MAP[p3]

        # 2. Specific landmark/city matching
        if not found_city:
            for kw, c_name, s_name in AdminService.SPECIFIC_CITIES:
                if kw in text:
                    found_city = c_name
                    found_state = s_name
                    break

        # 3. State keyword check if state is still unresolved
        if not found_state:
            if "andaman" in text:
                found_city = found_city or "Port Blair"
                found_state = "Andaman and Nicobar"
            elif "ladakh" in text:
                found_city = found_city or "Leh"
                found_state = "Ladakh"
            elif "kerala" in text or "keralam" in text:
                found_city = found_city or "Alappuzha"
                found_state = "Kerala"
            elif "uttarakhand" in text:
                found_city = found_city or "Dehradun"
                found_state = "Uttarakhand"
            elif "himachal" in text:
                found_city = found_city or "Shimla"
                found_state = "Himachal Pradesh"
            elif "goa" in text:
                found_city = found_city or "Panaji"
                found_state = "Goa"
            elif "delhi" in text:
                found_city = found_city or "Delhi"
                found_state = "Delhi"
            elif "rajasthan" in text:
                found_city = found_city or "Jaipur"
                found_state = "Rajasthan"
            elif "bengal" in text:
                found_city = found_city or "Kolkata"
                found_state = "West Bengal"
            elif "andhra" in text:
                found_city = found_city or "Visakhapatnam"
                found_state = "Andhra Pradesh"

        return found_city, found_state

    @staticmethod
    def _resolve_column_name(raw_k: str, valid_cols: Set[str], table_key: str = "") -> Optional[str]:
        """Resolves human or exported column name into valid database column name."""
        k_str = str(raw_k).strip()
        if not k_str or k_str.lower().startswith("unnamed:"):
            # Check if this is the first column in hotels import (e.g. Run ID)
            if table_key == "hotels" and "run_id" in valid_cols and ("unnamed: 0" in k_str.lower() or not k_str):
                return "run_id"
            return None
        k_lower = k_str.lower()
        k_norm = re.sub(r'[\s\-_/\.]+', '_', k_lower).strip('_')

        # Special check for hotels: in scraper and excel datasets like Agra Hotels.xlsx:
        # 'amenity' header holds the property category (hotel, resort, guest_house, villa, etc.)
        # 'category' header holds the review/rating string (e.g. 4.0 stars, 4.5 stars)
        if table_key == "hotels":
            if k_norm in ("amenity", "amenities", "hotel_amenity", "stay_type", "property_type"):
                return "category"
            if k_norm in ("category", "categories", "hotel_category", "review", "reviews", "review_stars"):
                return "review"

        # 1. Exact match (case-sensitive or lowercase or normalized)
        if k_str in valid_cols:
            return k_str
        if k_lower in valid_cols:
            return k_lower
        if k_norm in valid_cols:
            return k_norm

        # 2. Universal alias map
        for target_col, aliases in AdminService.COMMON_COLUMN_ALIASES.items():
            if target_col in valid_cols:
                if k_lower in aliases or k_norm in aliases:
                    return target_col
                for a in aliases:
                    a_norm = re.sub(r'[\s\-_/\.]+', '_', a.lower()).strip('_')
                    if k_norm == a_norm:
                        return target_col

        # 3. Substring matching: e.g. "hotel_address" -> "address", "stay_city" -> "city"
        for vc in valid_cols:
            vc_norm = re.sub(r'[\s\-_/\.]+', '_', vc.lower()).strip('_')
            if vc_norm == k_norm:
                return vc

        return None

    @staticmethod
    def _clean_field_value(val: Any, target_col: str, col_info: Dict[str, Any]) -> Any:
        """Sanitizes raw values into expected database column types."""
        if val is None or (isinstance(val, float) and math.isnan(val)):
            return None
        f_type = col_info.get("field_type")
        val_str = str(val).strip()
        if not val_str or val_str.lower() in ("nan", "none", "null"):
            return None

        # Numeric / Decimal fields (price, rating, fare, duration, distance, latitude, longitude, etc.)
        if f_type in ("number", "decimal") or target_col in ("price_per_night", "rating", "fare", "latitude", "longitude", "distance_km"):
            if isinstance(val, (int, float)) and not math.isnan(val):
                return int(val) if (f_type == "number" and isinstance(val, float) and val.is_integer()) else val
            # Strip currency and units: ₹ 4,500 / night -> 4500
            m = re.search(r'[-+]?\d*\.?\d+', val_str.replace(',', ''))
            if m:
                s = m.group(0)
                try:
                    return float(s) if '.' in s else int(s)
                except Exception:
                    return None
            return None

        # Normalize pandas whole-number floats read into VARCHAR columns (e.g. 12002.0 -> "12002")
        if isinstance(val, float) and val.is_integer():
            return str(int(val))

        # Normalize ISO datetime/date strings for MySQL compatibility and deduplication
        if f_type == "datetime":
            return re.sub(r'^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}(?::\d{2})?).*$', r'\1 \2', val_str)

        # Boolean / Active fields
        if f_type == "boolean" or target_col in ("is_active", "active", "enabled"):
            lower = val_str.lower()
            if lower in ("1", "true", "yes", "y", "active", "enabled"):
                return 1
            if lower in ("0", "false", "no", "n", "inactive", "disabled"):
                return 0
            return 1

        # URL fields (block javascript:, data:, vbscript: during bulk import)
        if target_col in ("maps_url", "logo_url") and val_str:
            cleaned_url = sanitize_external_url(
                val_str, allow_relative=(target_col == "logo_url"), default=""
            )
            if not cleaned_url:
                raise ValueError(f"Unsafe or unsupported URL scheme in '{target_col}'.")
            return cleaned_url

        return val_str

    @staticmethod
    def parse_file_to_records(file_bytes: bytes, filename: str) -> List[Dict[str, Any]]:
        """
        Parses uploaded file bytes into a list of row dictionaries.
        Supports:
        - Excel: .xlsx, .xls
        - CSV: .csv, .tsv
        - Word Tables: .docx
        - JSON: .json
        - Plain Text: .txt (tab or comma separated)
        """
        fn_lower = filename.lower()
        records: List[Dict[str, Any]] = []

        if fn_lower.endswith((".xlsx", ".xls")):
            df = pd.read_excel(io.BytesIO(file_bytes), sheet_name=0)

            # Auto-detect title banner or offset header:
            # Check if columns are mostly 'Unnamed:'
            unnamed_count = sum(1 for c in df.columns if str(c).startswith("Unnamed:"))
            if unnamed_count >= len(df.columns) / 2 and len(df) > 0:
                for r_idx in range(min(5, len(df))):
                    candidate_header = df.iloc[r_idx]
                    non_nulls = [str(v).strip() for v in candidate_header if pd.notnull(v) and str(v).strip()]
                    if len(non_nulls) >= 2:
                        new_cols = []
                        for i, v in enumerate(candidate_header):
                            val_str = str(v).strip() if pd.notnull(v) and str(v).strip() else f"col_{i}"
                            new_cols.append(val_str)
                        df = df.iloc[r_idx + 1:].reset_index(drop=True)
                        df.columns = new_cols
                        break

            # If column 0 is blank or space (common in scraper exports like Agra Hotels.xlsx sheet 0), rename to Run ID
            if len(df.columns) > 0 and (str(df.columns[0]).strip() in ("", " ") or str(df.columns[0]).lower() == "unnamed: 0"):
                new_cols = list(df.columns)
                new_cols[0] = "Run ID"
                df.columns = new_cols

            # Drop completely empty rows
            df = df.dropna(how="all")
            # Clean NaN to None
            df = df.where(pd.notnull(df), None)
            records = df.to_dict(orient="records")

        elif fn_lower.endswith((".csv", ".tsv", ".txt")):
            try:
                # Detect separator
                text_sample = file_bytes[:2048].decode("utf-8", errors="ignore")
                sep = "\t" if "\t" in text_sample and "," not in text_sample else ","
                df = pd.read_csv(io.BytesIO(file_bytes), sep=sep)
                df = df.where(pd.notnull(df), None)
                records = df.to_dict(orient="records")
            except Exception:
                # Fallback to python csv
                decoded = file_bytes.decode("utf-8", errors="ignore")
                reader = csv.DictReader(io.StringIO(decoded))
                records = [dict(r) for r in reader]

        elif fn_lower.endswith(".json"):
            parsed = json.loads(file_bytes.decode("utf-8", errors="ignore"))
            if isinstance(parsed, list):
                records = parsed
            elif isinstance(parsed, dict) and "data" in parsed and isinstance(parsed["data"], list):
                records = parsed["data"]
            elif isinstance(parsed, dict):
                records = [parsed]

        elif fn_lower.endswith(".docx"):
            if not HAS_DOCX:
                raise ValueError("python-docx is required to parse .docx files.")
            doc = docx.Document(io.BytesIO(file_bytes))
            if not doc.tables:
                raise ValueError("No table found inside the uploaded Word document.")
            table = doc.tables[0]
            headers = [c.text.strip() for c in table.rows[0].cells]
            for r in table.rows[1:]:
                vals = [c.text.strip() for c in r.cells]
                records.append(dict(zip(headers, vals)))
        else:
            raise ValueError(f"Unsupported file format '{filename}'. Supported: .xlsx, .xls, .csv, .tsv, .docx, .json, .txt")

        return records

    @staticmethod
    def import_records(
        table_key: str,
        file_bytes: bytes,
        filename: str,
        mode: str = "append",
    ) -> Dict[str, Any]:
        """
        Executes file import into target table with 'append', 'upsert', or 'replace' mode.
        If mode == 'preview', returns parsed columns and first 10 sample records without modifying DB.
        """
        if table_key not in TABLE_DEFINITIONS:
            raise ValueError(f"Unknown table key: {table_key}")

        records = AdminService.parse_file_to_records(file_bytes, filename)
        if not records:
            return {
                "status": "empty",
                "message": f"File '{filename}' contained 0 data rows.",
                "total_parsed": 0,
                "inserted": 0,
                "updated": 0,
                "error_count": 0,
                "errors": []
            }

        with get_db_connection("flight_aggregator") as conn:
            cur = conn.cursor()
            cols_meta = AdminService._get_columns_for_table(conn, table_key)
            col_info_map = {c["name"]: c for c in cols_meta}
            valid_col_names = set(col_info_map.keys())
            pk_col = TABLE_DEFINITIONS[table_key]["primary_key"]

            # If Preview mode, return sample
            if mode == "preview":
                return {
                    "status": "preview",
                    "filename": filename,
                    "total_rows": len(records),
                    "columns": list(records[0].keys()) if records else [],
                    "valid_table_columns": list(valid_col_names),
                    "sample": records[:10],
                    "preview": records[:10]
                }

            # If replace mode, clear table atomically inside the SAME transaction (never commit early)
            if mode == "replace":
                if not records:
                    raise ValueError("Replace import rejected because uploaded file contains 0 records.")
                cur.execute(f"DELETE FROM `{table_key}`")

            # City inference from filename for hotels
            detected_city_from_fn = None
            if table_key == "hotels":
                fn_lower = filename.lower()
                for c_name in [
                    "agra", "jaipur", "udaipur", "jodhpur", "jaisalmer", "delhi", "mumbai",
                    "bengaluru", "bangalore", "chennai", "kolkata", "hyderabad", "goa", "shimla",
                    "manali", "varanasi", "amritsar", "pune", "kochi", "ahmedabad", "lucknow"
                ]:
                    if c_name in fn_lower:
                        detected_city_from_fn = c_name.title()
                        break

            inserted_count = 0
            updated_count = 0
            skipped_duplicates = 0
            seen_batch_keys: Set[Tuple[str, ...]] = set()
            errors = []
            pk_is_auto = bool(col_info_map.get(pk_col, {}).get("is_auto"))
            now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

            for idx, raw_row in enumerate(records):
                try:
                    row_data = {}
                    for k, v in raw_row.items():
                        resolved_col = AdminService._resolve_column_name(k, valid_col_names, table_key)
                        if resolved_col:
                            cleaned_v = AdminService._clean_field_value(v, resolved_col, col_info_map[resolved_col])
                            row_data[resolved_col] = cleaned_v

                    # Fallback if name is missing in hotels table: grab first non-empty text column
                    if table_key == "hotels" and "name" in valid_col_names and not row_data.get("name"):
                        for rk, rv in raw_row.items():
                            if rv and str(rv).strip() and not str(rk).startswith("Unnamed:"):
                                row_data["name"] = str(rv).strip()
                                break

                    # If table is hotels, infer missing city/state and auto-compute slugs
                    if table_key == "hotels":
                        # Sync area and city
                        if row_data.get("area") and (not row_data.get("city") or not str(row_data["city"]).strip()):
                            row_data["city"] = row_data["area"]
                        if row_data.get("city") and (not row_data.get("area") or not str(row_data["area"]).strip()):
                            row_data["area"] = row_data["city"]

                        # Keep lat / lng in sync with latitude / longitude
                        if row_data.get("latitude") is not None and not row_data.get("lat"):
                            row_data["lat"] = str(row_data["latitude"])
                        if row_data.get("longitude") is not None and not row_data.get("lng"):
                            row_data["lng"] = str(row_data["longitude"])
                        if row_data.get("lat") and row_data.get("latitude") is None:
                            try:
                                row_data["latitude"] = float(row_data["lat"])
                            except Exception:
                                pass
                        if row_data.get("lng") and row_data.get("longitude") is None:
                            try:
                                row_data["longitude"] = float(row_data["lng"])
                            except Exception:
                                pass

                        # Keep phone in sync with contact_phone
                        if row_data.get("phone") and not row_data.get("contact_phone"):
                            row_data["contact_phone"] = row_data["phone"]
                        if row_data.get("contact_phone") and not row_data.get("phone"):
                            row_data["phone"] = row_data["contact_phone"]

                        # Format category cleanly from imported amenity/category slug
                        cat_format_map = {
                            "hotel": "Hotel", "villa": "Villa", "dormitory": "Hostel & Dormitory",
                            "homestay": "Homestay", "luxury_hotel": "Luxury Hotel", "guest_house": "Guest House",
                            "resort": "Resort", "budget_hotel": "Budget Hotel", "farmhouse_resort": "Farmhouse Resort",
                            "lodge": "Lodge", "cottage": "Cottage", "service_villa": "Service Villa",
                            "motel": "Motel", "bed_and_breakfast": "Bed & Breakfast",
                            "campground_glamping": "Campground & Glamping", "resort_hotel": "Resort Hotel",
                            "heritage_hotel": "Heritage Hotel", "student dormitory": "Hostel & PG",
                            "student_dormitory": "Hostel & PG"
                        }
                        if row_data.get("category"):
                            raw_cat_lower = str(row_data["category"]).strip().lower()
                            row_data["category"] = cat_format_map.get(raw_cat_lower, str(row_data["category"]).strip().replace('_', ' ').title())
                        else:
                            row_data["category"] = "Hotel"

                        # Ensure review string is present
                        if not row_data.get("review") and row_data.get("rating"):
                            try:
                                row_data["review"] = f"{float(row_data['rating']):.1f} stars"
                            except Exception:
                                row_data["review"] = "4.0 stars"
                        elif not row_data.get("review"):
                            row_data["review"] = "4.0 stars"

                        # Provide clean amenities if empty or equal to category slug
                        if not row_data.get("amenity") or row_data.get("amenity").lower() in ("hotel", "resort", "villa", "nan"):
                            row_data["amenity"] = "Free Wi-Fi, Air Conditioning, Room Service, Parking"

                        # Keep amenity in sync with amenities
                        if row_data.get("amenity") and not row_data.get("amenities"):
                            row_data["amenities"] = row_data["amenity"]
                        if row_data.get("amenities") and not row_data.get("amenity"):
                            row_data["amenity"] = row_data["amenities"]

                        full_addr = f"{row_data.get('name', '')} {row_data.get('address', '')} {raw_row.get('Address', '')} {raw_row.get('address', '')}"

                        # 1. Infer city if missing
                        if "city" in valid_col_names and (not row_data.get("city") or not str(row_data["city"]).strip()):
                            inf_city, inf_state = AdminService._infer_hotel_location(full_addr, raw_row)
                            if inf_city:
                                row_data["city"] = inf_city
                                row_data["area"] = inf_city
                            elif detected_city_from_fn:
                                row_data["city"] = detected_city_from_fn
                                row_data["area"] = detected_city_from_fn

                        # 2. Infer state if missing
                        if "state" in valid_col_names and (not row_data.get("state") or not str(row_data["state"]).strip()):
                            c_val = str(row_data.get("city", "")).strip().lower()
                            if c_val in AdminService.CITY_TO_STATE:
                                row_data["state"] = AdminService.CITY_TO_STATE[c_val]
                            else:
                                _, inf_state = AdminService._infer_hotel_location(full_addr, raw_row)
                                if inf_state:
                                    row_data["state"] = inf_state

                        # Fallback defaults if still unspecified
                        if not row_data.get("city") or not str(row_data["city"]).strip():
                            row_data["city"] = "India"
                            row_data["area"] = row_data.get("area") or "India"
                        if not row_data.get("state") or not str(row_data["state"]).strip():
                            row_data["state"] = "India"

                        # ALWAYS auto-generate cityslug and stateslug
                        if "cityslug" in valid_col_names and not row_data.get("cityslug"):
                            row_data["cityslug"] = AdminService.slugify(row_data.get("city", "india"))
                        if "stateslug" in valid_col_names and not row_data.get("stateslug"):
                            row_data["stateslug"] = AdminService.slugify(row_data.get("state", "india"))

                    if not row_data or (table_key == "hotels" and not row_data.get("name")):
                        if mode == "replace":
                            # Replace is all-or-nothing: a row that cannot be imported must block
                            # the replace instead of being silently dropped from the new table.
                            errors.append(f"Row {idx+1}: no importable data (missing required fields)")
                            if len(errors) >= 50:
                                break
                        continue

                    # Auto populate uuid and timestamps
                    if "uuid" in valid_col_names and not row_data.get("uuid"):
                        row_data["uuid"] = str(uuid.uuid4())
                    if "created_at" in valid_col_names and not row_data.get("created_at"):
                        row_data["created_at"] = now_str
                    if "updated_at" in valid_col_names and not row_data.get("updated_at"):
                        row_data["updated_at"] = now_str

                    # Check duplicate within the same uploaded file/batch
                    batch_sigs = AdminService._build_batch_key_signatures(
                        table_key, row_data, pk_col, include_pk=(not pk_is_auto or mode == "upsert")
                    )
                    if any(sig in seen_batch_keys for sig in batch_sigs):
                        skipped_duplicates += 1
                        continue

                    # Check mode: upsert vs append vs replace
                    is_update = False
                    if mode == "upsert":
                        match_id = AdminService._find_existing_duplicate(
                            cur, table_key, row_data, pk_col, valid_col_names, check_pk=True
                        )
                        if match_id is not None:
                            if table_key == "hotels":
                                AdminService._ensure_hotel_slug(cur, row_data, valid_col_names)
                            set_clauses = [f"`{k}` = ?" for k in row_data.keys() if k != pk_col]
                            vals = [row_data[k] for k in row_data.keys() if k != pk_col] + [match_id]
                            if set_clauses:
                                cur.execute(f"UPDATE `{table_key}` SET {', '.join(set_clauses)} WHERE `{pk_col}` = ?", vals)
                            updated_count += 1
                            seen_batch_keys.update(batch_sigs)
                            is_update = True
                    elif mode == "append":
                        if pk_col in row_data and pk_is_auto:
                            del row_data[pk_col]
                        existing_id = AdminService._find_existing_duplicate(
                            cur, table_key, row_data, pk_col, valid_col_names, check_pk=(not pk_is_auto)
                        )
                        if existing_id is not None:
                            skipped_duplicates += 1
                            seen_batch_keys.update(batch_sigs)
                            continue

                    if not is_update:
                        if table_key == "hotels":
                            AdminService._ensure_hotel_slug(cur, row_data, valid_col_names)
                        for c_info in cols_meta:
                            c_name = c_info["name"]
                            if c_name not in row_data or row_data[c_name] is None:
                                if not c_info.get("is_nullable") and c_info.get("default") is None and not c_info.get("is_auto"):
                                    if c_name == pk_col:
                                        continue
                                    f_type = c_info.get("field_type")
                                    if "active" in c_name.lower() or "enabled" in c_name.lower():
                                        row_data[c_name] = 1
                                    elif f_type in ("number", "decimal"):
                                        row_data[c_name] = 0
                                    elif f_type == "boolean":
                                        row_data[c_name] = 1
                                    elif f_type == "datetime":
                                        row_data[c_name] = now_str
                                    elif f_type == "time":
                                        row_data[c_name] = "00:00:00"
                                    elif f_type == "date":
                                        row_data[c_name] = datetime.datetime.now().strftime("%Y-%m-%d")
                                    else:
                                        row_data[c_name] = ""

                        col_names = list(row_data.keys())
                        cols_sql = ", ".join([f"`{c}`" for c in col_names])
                        placeholders = ", ".join(["?"] * len(col_names))
                        values = [row_data[c] for c in col_names]
                        cur.execute("SAVEPOINT import_row_sp")
                        cur.execute(f"INSERT INTO `{table_key}` ({cols_sql}) VALUES ({placeholders})", values)
                        cur.execute("RELEASE SAVEPOINT import_row_sp")
                        inserted_count += 1
                        seen_batch_keys.update(batch_sigs)

                except pymysql.err.IntegrityError as ie:
                    try:
                        cur.execute("ROLLBACK TO SAVEPOINT import_row_sp")
                    except Exception:
                        pass
                    if ie.args and ie.args[0] == 1062:
                        skipped_duplicates += 1
                        seen_batch_keys.update(batch_sigs)
                    else:
                        errors.append(f"Row {idx+1}: {str(ie)[:120]}")
                        if len(errors) >= 50:
                            break
                except Exception as e:
                    try:
                        cur.execute("ROLLBACK TO SAVEPOINT import_row_sp")
                    except Exception:
                        pass
                    errors.append(f"Row {idx+1}: {str(e)[:120]}")
                    if len(errors) >= 50:
                        break

            if mode == "replace" and (errors or inserted_count == 0):
                # The DELETE above ran in this same transaction: rolling back restores every
                # existing row. Replace only commits when ALL rows validated and inserted.
                conn.rollback()
                first = "; ".join(errors[:3])
                raise ValueError(
                    f"Replace import aborted and rolled back; existing data left unchanged: "
                    f"{len(errors)} invalid row(s), {inserted_count} valid row(s)."
                    + (f" First errors: {first}" if first else "")
                )

            conn.commit()

            detected_cols = list(records[0].keys()) if records else []
            is_success = (inserted_count > 0 or updated_count > 0)
            if is_success:
                msg = (
                    f"Successfully imported {inserted_count} new record(s), updated {updated_count} record(s), "
                    f"and skipped {skipped_duplicates} duplicate(s) from '{filename}' into {TABLE_DEFINITIONS[table_key]['title']}."
                )
            elif skipped_duplicates > 0:
                msg = (
                    f"Parsed {len(records)} row(s) from '{filename}': all {skipped_duplicates} duplicate record(s) "
                    f"already exist in {TABLE_DEFINITIONS[table_key]['title']} and were skipped."
                )
            else:
                msg = (
                    f"Parsed {len(records)} row(s) from '{filename}', but 0 records were saved. "
                    f"Detected headers: [{', '.join(str(c) for c in detected_cols[:6])}]. "
                    f"Please verify required columns ('name', 'city') exist."
                )

            return {
                "status": "success" if is_success else ("warning" if len(records) > 0 else "empty"),
                "message": msg,
                "filename": filename,
                "mode": mode,
                "total_parsed": len(records),
                "inserted": inserted_count,
                "updated": updated_count,
                "skipped_duplicates": skipped_duplicates,
                "error_count": len(errors),
                "errors": errors[:10]
            }

    @staticmethod
    def export_records(table_key: str, format_type: str = "xlsx", search: Optional[str] = None) -> Tuple[io.BytesIO, str, str]:
        """
        Exports all (or searched) records to Excel (.xlsx), CSV (.csv), or JSON (.json).
        Returns (buffer, filename, mime_type).
        """
        if table_key not in TABLE_DEFINITIONS:
            raise ValueError(f"Unknown table key: {table_key}")

        meta = TABLE_DEFINITIONS[table_key]
        with get_db_connection("flight_aggregator") as conn:
            cur = conn.cursor()
            cols_meta = AdminService._get_columns_for_table(conn, table_key)
            col_names = [c["name"] for c in cols_meta]

            where_sql = ""
            params = []
            if search and search.strip():
                esc_search = escape_like_wildcards(search)
                field_conditions = [f"`{fld}` LIKE ? ESCAPE '!'" for fld in meta["search_fields"] if fld in col_names]
                if field_conditions:
                    where_sql = "WHERE " + " OR ".join(field_conditions)
                    params = [f"%{esc_search}%"] * len(field_conditions)

            cur.execute(f"SELECT * FROM `{table_key}` {where_sql} ORDER BY `{meta['default_sort']}` ASC", params)
            rows = [dict(r) for r in cur.fetchall()]

        df = pd.DataFrame(rows)

        if table_key == "hotels" and not df.empty:
            # Format and order columns matching Agra Hotels.xlsx exactly
            preferred_order = [
                "run_id", "name", "amenity", "category", "area", "latitude", "longitude",
                "distance_km", "address", "rating", "phone", "opening_hours",
                "coordinate_source", "category_source", "aliases", "maps_url", "source_file",
                "city", "state", "pincode"
            ]
            ordered_cols = [c for c in preferred_order if c in df.columns]
            for c in df.columns:
                if c not in ordered_cols:
                    ordered_cols.append(c)
            df = df[ordered_cols]

            header_rename = {
                "run_id": "Run ID",
                "name": "Name",
                "amenity": "Amenity",
                "category": "Category",
                "area": "Area",
                "latitude": "Latitude",
                "longitude": "Longitude",
                "distance_km": "Distance Km",
                "address": "Address",
                "rating": "Rating",
                "phone": "Phone",
                "opening_hours": "Opening Hours",
                "coordinate_source": "Coordinate Source",
                "category_source": "Category Source",
                "aliases": "Aliases",
                "maps_url": "Maps Url",
                "source_file": "Source File",
                "city": "City",
                "state": "State",
                "pincode": "Pincode"
            }
            df = df.rename(columns={c: header_rename.get(c, c.replace("_", " ").title()) for c in df.columns})

        timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        buf = io.BytesIO()

        fmt = format_type.lower().strip()
        if fmt == "csv":
            safe_df = AdminService._sanitize_export_dataframe(df)
            safe_df.to_csv(buf, index=False, encoding="utf-8-sig")
            buf.seek(0)
            return buf, f"{table_key}_export_{timestamp}.csv", "text/csv"

        elif fmt == "json":
            json_str = df.to_json(orient="records", indent=2, date_format="iso")
            buf.write(json_str.encode("utf-8"))
            buf.seek(0)
            return buf, f"{table_key}_export_{timestamp}.json", "application/json"

        else:
            # Default Excel (.xlsx) with formula injection neutralization
            safe_df = AdminService._sanitize_export_dataframe(df)
            with pd.ExcelWriter(buf, engine="openpyxl") as writer:
                safe_df.to_excel(writer, sheet_name=meta["title"][:31], index=False)
            buf.seek(0)
            return buf, f"{table_key}_export_{timestamp}.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

    @staticmethod
    def _sanitize_export_dataframe(df: pd.DataFrame) -> pd.DataFrame:
        safe_df = df.copy()
        for col in safe_df.columns:
            if pd.api.types.is_string_dtype(safe_df[col]) or safe_df[col].dtype == object:
                safe_df[col] = safe_df[col].map(neutralize_spreadsheet_cell)
        return safe_df

    @staticmethod
    def generate_template(table_key: str, format_type: str = "xlsx") -> Tuple[io.BytesIO, str, str]:
        """
        Generates a sample import template with column headers and 1 sample row.
        """
        if table_key not in TABLE_DEFINITIONS:
            raise ValueError(f"Unknown table key: {table_key}")

        with get_db_connection("flight_aggregator") as conn:
            cur = conn.cursor()
            cols_meta = AdminService._get_columns_for_table(conn, table_key)
            col_names = [c["name"] for c in cols_meta if not c["is_auto"]]
            cur.execute(f"SELECT * FROM `{table_key}` LIMIT 1")
            sample_row = cur.fetchone()

        if table_key == "hotels":
            sample_dict = {
                "Run ID": "run_20261117_150232_ac566cb6",
                "Name": "Mansingh Palace",
                "Amenity": "hotel",
                "Category": "4.0 stars",
                "Area": "Agra",
                "Latitude": 27.1612428,
                "Longitude": 78.0353126,
                "Distance Km": 0.0,
                "Address": "8, Fatehabad Rd, Bansal Nagar, Tajganj, Agra, Uttar Pradesh 282001",
                "Rating": 4.0,
                "Phone": "097194 56998",
                "Opening Hours": "Open 24 hours",
                "Coordinate Source": "exact_place",
                "Category Source": "place_page",
                "Aliases": "",
                "Maps Url": "https://www.google.com/maps/place/Mansingh+Palace/",
                "Source File": "job001_hotel_Agra_chunk0001.xlsx"
            }
        else:
            sample_dict = {}
            for c in col_names:
                if sample_row and c in sample_row:
                    sample_dict[c] = sample_row[c]
                else:
                    sample_dict[c] = f"Example {c}"

        df = pd.DataFrame([sample_dict])
        buf = io.BytesIO()

        safe_df = AdminService._sanitize_export_dataframe(df)
        if format_type.lower() == "csv":
            safe_df.to_csv(buf, index=False, encoding="utf-8-sig")
            buf.seek(0)
            return buf, f"{table_key}_template.csv", "text/csv"
        else:
            with pd.ExcelWriter(buf, engine="openpyxl") as writer:
                safe_df.to_excel(writer, sheet_name="Template", index=False)
            buf.seek(0)
            return buf, f"{table_key}_template.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
