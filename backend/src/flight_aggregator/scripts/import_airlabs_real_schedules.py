"""
AirLabs Real Flight Schedules Sync & 365-Day MySQL Expander.
1. Reads AIRLABS_API_KEY from settings (.env) — never hardcoded.
2. Fetches standing weekly schedules from AirLabs /v9/routes (1 query per route).
3. Updates MySQL `flight_schedules` with clean deduplicated weekly timetables.
4. Expands every flight across all 365 calendar days (today -> today + 364 days)
   matching its operating weekdays (`days_of_week`) into MySQL `flights` via batch inserts.
"""

import json
import sys
import time
import uuid
from datetime import datetime, date, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Tuple
import httpx

BACKEND_SRC = Path(__file__).resolve().parents[2]
if str(BACKEND_SRC) not in sys.path:
    sys.path.insert(0, str(BACKEND_SRC))

from flight_aggregator.core.config import settings
from flight_aggregator.core.db_helper import get_db_connection

WORKSPACE_ROOT = Path(__file__).resolve().parents[4]
CACHE_JSON_PATH = WORKSPACE_ROOT / "scratch" / "airlabs_routes_cache.json"

WEEKDAY_ABBR = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]

AIRLINE_MAP = {
    "6E": ("IndiGo", "IGO"),
    "AI": ("Air India", "AIC"),
    "SG": ("SpiceJet", "SEJ"),
    "QP": ("Akasa Air", "AKJ"),
    "IX": ("Air India Express", "AXB"),
    "I5": ("AirAsia India / AIX", "IAD"),
    "UK": ("Vistara (merged AI)", "VTI"),
    "9I": ("Alliance Air", "LLR"),
    "S9": ("Star Air", "SDG"),
}


def fetch_airlabs_routes(
    orig: str,
    dest: str,
    api_key: str,
    client: Optional[httpx.Client] = None,
) -> Optional[List[dict]]:
    """
    Query AirLabs /v9/routes endpoint once for standing weekly timetables on this route.
    Returns list on API success (possibly empty), or None on API/network error.
    """
    if not api_key:
        raise ValueError("AIRLABS_API_KEY is not configured in .env")
    url = "https://airlabs.co/api/v9/routes"
    params = {"api_key": api_key, "dep_iata": orig, "arr_iata": dest}
    try:
        if client is not None:
            resp = client.get(url, params=params, timeout=15.0, follow_redirects=False)
        else:
            resp = httpx.get(url, params=params, timeout=15.0, follow_redirects=False)
        if resp.status_code != 200:
            print(f"  [AirLabs HTTP {resp.status_code}] {orig}->{dest}")
            return None
        data = resp.json()
        if "error" in data:
            err_msg = data["error"].get("message", str(data["error"]))
            print(f"  [AirLabs API Error] {orig}->{dest}: {err_msg}")
            return None
        return data.get("response") or []
    except Exception as e:
        print(f"  [AirLabs Network Error] {orig}->{dest}: {type(e).__name__}")
        return None


def fetch_all_routes_to_cache() -> Path:
    """Fetches all routes in MySQL from AirLabs API and saves them to scratch JSON cache."""
    api_key = (settings.AIRLABS_API_KEY or "").strip()
    if not api_key:
        raise RuntimeError("AIRLABS_API_KEY is missing. Set it in .env / backend/.env.")

    with get_db_connection("flight_aggregator") as conn:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT r.id as route_id, a1.iata_code as orig, a2.iata_code as dest
            FROM routes r
            JOIN airports a1 ON r.origin_airport_id = a1.id
            JOIN airports a2 ON r.destination_airport_id = a2.id
            ORDER BY r.id ASC
            """
        )
        all_routes = [dict(r) for r in cur.fetchall()]

    CACHE_JSON_PATH.parent.mkdir(parents=True, exist_ok=True)
    cached: Dict[str, dict] = {}
    errors = 0
    non_empty = 0

    print(f"=== Fetching {len(all_routes)} routes from AirLabs /v9/routes ===", flush=True)
    with httpx.Client(headers={"User-Agent": "MapsOfIndia-FlightAggregator/1.0"}) as client:
        for idx, r in enumerate(all_routes, 1):
            rid = str(r["route_id"])
            orig = str(r["orig"]).upper().strip()
            dest = str(r["dest"]).upper().strip()
            items = fetch_airlabs_routes(orig, dest, api_key, client=client)
            if items is None:
                errors += 1
                if errors >= 5:
                    print("  [Aborting] Too many consecutive/total API errors.", flush=True)
                    break
                continue
            cached[rid] = {"orig": orig, "dest": dest, "items": items}
            if items:
                non_empty += 1
            if idx % 25 == 0 or idx == len(all_routes):
                print(f"  Progress: {idx}/{len(all_routes)} routes fetched (non_empty={non_empty}, errors={errors})", flush=True)
            time.sleep(0.12)

    CACHE_JSON_PATH.write_text(json.dumps(cached), encoding="utf-8")
    print(f"Saved AirLabs snapshot to {CACHE_JSON_PATH} ({len(cached)} routes, {non_empty} with flights).", flush=True)
    return CACHE_JSON_PATH


def _parse_hhmm(time_str: str, fallback: str = "08:00:00") -> Tuple[int, int, str]:
    clean = (time_str or "").strip()
    parts = clean.split(":")
    try:
        hr = int(parts[0]) % 24
        mn = int(parts[1]) % 60 if len(parts) > 1 else 0
        return hr, mn, f"{hr:02d}:{mn:02d}:00"
    except Exception:
        fb_h, fb_m = map(int, fallback.split(":")[:2])
        return fb_h, fb_m, fallback


def sync_airlabs_and_expand_365(
    days_count: int = 365,
    skip_api: bool = False,
    from_cache: bool = False,
) -> Dict[str, int]:
    """
    Syncs all routes in MySQL from AirLabs /v9/routes (or scratch cache),
    updates `flight_schedules`, and expands every schedule across `days_count` days into `flights`.
    """
    api_key = (settings.AIRLABS_API_KEY or "").strip()
    if not skip_api and not from_cache and not api_key:
        raise RuntimeError("AIRLABS_API_KEY is missing. Set it in .env / backend/.env.")

    cached_data: Dict[str, dict] = {}
    if from_cache:
        if not CACHE_JSON_PATH.exists():
            raise FileNotFoundError(f"Cache file not found at {CACHE_JSON_PATH}")
        cached_data = json.loads(CACHE_JSON_PATH.read_text(encoding="utf-8"))

    with get_db_connection("flight_aggregator") as conn:
        cur = conn.cursor()

        # 1. Ensure AIRLABS_REAL_API data source exists
        cur.execute("SELECT id FROM data_sources WHERE name = 'AIRLABS_REAL_API' LIMIT 1")
        ds_row = cur.fetchone()
        now_dt_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        if ds_row:
            data_source_id = int(ds_row["id"])
        else:
            cur.execute(
                """
                INSERT INTO data_sources (name, source_type, is_active, rate_limit_per_min, confidence_score, uuid, created_at, updated_at)
                VALUES ('AIRLABS_REAL_API', 'API', 1, 60, 1.0, ?, ?, ?)
                """,
                (str(uuid.uuid4()), now_dt_str, now_dt_str),
            )
            data_source_id = int(cur.lastrowid)
            conn.commit()

        # 2. Ensure default aircraft_id=1 exists
        cur.execute("SELECT id FROM aircraft ORDER BY id ASC LIMIT 1")
        ac_row = cur.fetchone()
        default_aircraft_id = int(ac_row["id"]) if ac_row else None

        # 3. Airline cache & seed major carriers
        airline_map: Dict[str, int] = {}
        cur.execute("SELECT id, iata_code, icao_code FROM airlines")
        for r in cur.fetchall():
            if r["iata_code"]:
                airline_map[r["iata_code"].upper().strip()] = int(r["id"])
            if r["icao_code"]:
                airline_map[r["icao_code"].upper().strip()] = int(r["id"])

        for code, (name, icao) in AIRLINE_MAP.items():
            if code not in airline_map:
                cur.execute(
                    """
                    INSERT INTO airlines (iata_code, icao_code, name, country, is_active, uuid, created_at, updated_at)
                    VALUES (?, ?, ?, 'India', 1, ?, ?, ?)
                    """,
                    (code, icao, name, str(uuid.uuid4()), now_dt_str, now_dt_str),
                )
                cur.execute("SELECT id FROM airlines WHERE iata_code = ? OR icao_code = ? LIMIT 1", (code, icao))
                ar = cur.fetchone()
                if ar:
                    airline_map[code] = int(ar["id"])
                    airline_map[icao] = int(ar["id"])
        conn.commit()

        # 4. Fetch all routes from DB
        cur.execute(
            """
            SELECT r.id as route_id, a1.iata_code as orig, a2.iata_code as dest, r.distance_km
            FROM routes r
            JOIN airports a1 ON r.origin_airport_id = a1.id
            JOIN airports a2 ON r.destination_airport_id = a2.id
            ORDER BY r.id ASC
            """
        )
        all_routes = [dict(r) for r in cur.fetchall()]

        today = date.today()
        eff_from_str = f"{today.isoformat()} 00:00:00"
        eff_to_str = f"{(today + timedelta(days=days_count - 1)).isoformat()} 23:59:59"

        api_queries_used = 0
        routes_synced = 0
        routes_empty_kept = 0
        api_errors = 0
        api_meta: Dict[Tuple[int, str], dict] = {}

        if not skip_api:
            print(f"=== Syncing {len(all_routes)} routes ({'from cache' if from_cache else 'from AirLabs /v9/routes'}) ===", flush=True)
            for idx, r in enumerate(all_routes, 1):
                route_id = int(r["route_id"])
                orig = str(r["orig"]).upper().strip()
                dest = str(r["dest"]).upper().strip()

                if from_cache:
                    entry = cached_data.get(str(route_id))
                    items = entry.get("items") if entry else None
                else:
                    api_queries_used += 1
                    items = fetch_airlabs_routes(orig, dest, api_key)

                if items is None:
                    if not from_cache:
                        api_errors += 1
                        if api_errors >= 5:
                            print("  [Aborting API loop] Multiple AirLabs API errors detected (possible quota/key issue).")
                            break
                    continue

                if not items:
                    routes_empty_kept += 1
                    continue

                # Replace schedules for this route cleanly with deduplicated AirLabs items
                cur.execute("DELETE FROM flight_schedules WHERE route_id = ?", (route_id,))
                seen_sched = set()

                for item in items:
                    carrier_iata = (item.get("airline_iata") or "").upper().strip()
                    carrier_icao = (item.get("airline_icao") or "").upper().strip()
                    carrier = carrier_iata or carrier_icao
                    flight_num = str(item.get("flight_number") or "").strip()
                    flight_iata = (item.get("flight_iata") or f"{carrier}{flight_num}").strip()
                    if not flight_iata:
                        continue

                    if "-" not in flight_iata and len(flight_iata) > 2:
                        formatted_fno = f"{flight_iata[:2]}-{flight_iata[2:]}"
                    else:
                        formatted_fno = flight_iata

                    airline_id = airline_map.get(carrier_iata) or airline_map.get(carrier_icao) or airline_map.get(carrier)
                    if not airline_id:
                        new_iata = (carrier_iata or carrier[:3] or "XX")[:3]
                        new_icao = (carrier_icao or (f"{new_iata}X" if len(new_iata) < 4 else new_iata))[:4]
                        cur.execute(
                            "SELECT id FROM airlines WHERE iata_code = ? OR icao_code = ? LIMIT 1",
                            (new_iata, new_icao),
                        )
                        existing_al = cur.fetchone()
                        if existing_al:
                            airline_id = int(existing_al["id"])
                        else:
                            try:
                                cur.execute(
                                    """
                                    INSERT INTO airlines (iata_code, icao_code, name, country, is_active, uuid, created_at, updated_at)
                                    VALUES (?, ?, ?, 'India', 1, ?, ?, ?)
                                    """,
                                    (new_iata, new_icao, f"{new_iata} Airlines", str(uuid.uuid4()), now_dt_str, now_dt_str),
                                )
                                airline_id = int(cur.lastrowid)
                            except Exception:
                                cur.execute("SELECT id FROM airlines ORDER BY id ASC LIMIT 1")
                                fallback_al = cur.fetchone()
                                airline_id = int(fallback_al["id"])
                        if carrier_iata:
                            airline_map[carrier_iata] = airline_id
                        if carrier_icao:
                            airline_map[carrier_icao] = airline_id

                    _, _, dept_time_val = _parse_hhmm(item.get("dep_time"), "08:00:00")
                    _, _, arr_time_val = _parse_hhmm(item.get("arr_time"), "10:00:00")

                    sched_key = (formatted_fno, dept_time_val[:5])
                    if sched_key in seen_sched:
                        continue
                    seen_sched.add(sched_key)

                    term_o_raw = item.get("dep_terminals")[0] if item.get("dep_terminals") else "T1"
                    term_d_raw = item.get("arr_terminals")[0] if item.get("arr_terminals") else "T2"
                    api_meta[(route_id, formatted_fno)] = {
                        "duration_minutes": item.get("duration") or None,
                        "stops": 0,
                        "terminal_origin": str(term_o_raw) if str(term_o_raw).startswith("T") else f"T{term_o_raw}",
                        "terminal_destination": str(term_d_raw) if str(term_d_raw).startswith("T") else f"T{term_d_raw}",
                    }

                    days_raw = item.get("days") or WEEKDAY_ABBR
                    days_clean = [str(d).strip().lower()[:3] for d in days_raw if str(d).strip()]
                    if not days_clean:
                        days_clean = WEEKDAY_ABBR
                    days_joined = ",".join(d.capitalize() for d in days_clean)

                    cur.execute(
                        """
                        INSERT INTO flight_schedules (
                            flight_number, airline_id, route_id, days_of_week,
                            scheduled_departure, scheduled_arrival, effective_from, effective_to,
                            uuid, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            formatted_fno, airline_id, route_id, days_joined,
                            dept_time_val, arr_time_val, eff_from_str, eff_to_str,
                            str(uuid.uuid4()), now_dt_str, now_dt_str,
                        ),
                    )
                conn.commit()
                routes_synced += 1
                if idx % 25 == 0 or idx == len(all_routes):
                    print(f"  Progress: {idx}/{len(all_routes)} routes checked (synced={routes_synced}, empty={routes_empty_kept})")
                time.sleep(0.15)

        # Ensure all existing schedules carry full 365-day effective window
        cur.execute(
            "UPDATE flight_schedules SET effective_from = ?, effective_to = ?, updated_at = ?",
            (eff_from_str, eff_to_str, now_dt_str),
        )
        conn.commit()

        # 5. Collect terminal/duration metadata from existing flights before replacing with clean 365-day expansion
        cur.execute(
            """
            SELECT route_id, flight_number,
                   MAX(duration_minutes) as duration_minutes,
                   MAX(stops) as stops,
                   MAX(terminal_origin) as terminal_origin,
                   MAX(terminal_destination) as terminal_destination
            FROM flights
            GROUP BY route_id, flight_number
            """
        )
        existing_meta: Dict[Tuple[int, str], dict] = {
            (int(r["route_id"]), r["flight_number"]): dict(r) for r in cur.fetchall()
        }
        existing_meta.update(api_meta)

        # Read all deduplicated flight_schedules
        cur.execute(
            """
            SELECT id, flight_number, airline_id, route_id, days_of_week,
                   scheduled_departure, scheduled_arrival
            FROM flight_schedules
            ORDER BY route_id ASC, scheduled_departure ASC
            """
        )
        schedules = [dict(r) for r in cur.fetchall()]
        print(f"=== Expanding {len(schedules)} standing schedules across {days_count} days into `flights` ===")

        # Clear old flights and rebuild clean 365-day schedule instances (no duplicates!)
        cur.execute("DELETE FROM flights")
        conn.commit()

        # Precompute calendar dates for the next `days_count` days
        date_calendar: List[Tuple[date, str]] = [
            (today + timedelta(days=offset), WEEKDAY_ABBR[(today + timedelta(days=offset)).weekday()])
            for offset in range(days_count)
        ]

        insert_sql = """
            INSERT INTO flights (
                flight_number, airline_id, route_id, aircraft_id, data_source_id,
                departure_time, arrival_time, duration_minutes, stops, stopover_airports,
                terminal_origin, terminal_destination, flight_status, codeshare_info,
                uuid, created_at, updated_at
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """
        raw_cur = conn._conn.cursor()
        batch_rows = []
        total_inserted = 0
        seen_schedule_keys = set()

        for sched in schedules:
            r_id = int(sched["route_id"])
            a_id = int(sched["airline_id"])
            fno = sched["flight_number"]
            dep_h, dep_m, dep_hms = _parse_hhmm(str(sched["scheduled_departure"]), "08:00:00")
            arr_h, arr_m, arr_hms = _parse_hhmm(str(sched["scheduled_arrival"]), "10:00:00")

            s_key = (r_id, fno, dep_hms[:5])
            if s_key in seen_schedule_keys:
                continue
            seen_schedule_keys.add(s_key)

            days_set = {
                d.strip().lower()[:3]
                for d in str(sched.get("days_of_week") or "").split(",")
                if d.strip()
            }
            if not days_set:
                days_set = set(WEEKDAY_ABBR)

            meta = existing_meta.get((r_id, fno), {})
            dep_total_mins = dep_h * 60 + dep_m
            arr_total_mins = arr_h * 60 + arr_m
            overnight = arr_total_mins < dep_total_mins
            calc_dur = (arr_total_mins - dep_total_mins) + (1440 if overnight else 0)
            dur_mins = int(meta.get("duration_minutes") or (calc_dur if calc_dur > 0 else 120))
            stops = int(meta.get("stops") or 0)
            t_orig = meta.get("terminal_origin") or "T1"
            t_dest = meta.get("terminal_destination") or "T2"

            for cal_date, wd_abbr in date_calendar:
                if wd_abbr not in days_set:
                    continue
                dep_dt_str = f"{cal_date.isoformat()} {dep_hms}"
                arr_date = cal_date + timedelta(days=1) if overnight else cal_date
                arr_dt_str = f"{arr_date.isoformat()} {arr_hms}"

                batch_rows.append((
                    fno,
                    a_id,
                    r_id,
                    default_aircraft_id,
                    data_source_id,
                    dep_dt_str,
                    arr_dt_str,
                    dur_mins,
                    stops,
                    "",
                    t_orig,
                    t_dest,
                    "SCHEDULED",
                    "",
                    str(uuid.uuid4()),
                    now_dt_str,
                    now_dt_str,
                ))

                if len(batch_rows) >= 5000:
                    raw_cur.executemany(insert_sql, batch_rows)
                    conn.commit()
                    total_inserted += len(batch_rows)
                    batch_rows.clear()

        if batch_rows:
            raw_cur.executemany(insert_sql, batch_rows)
            conn.commit()
            total_inserted += len(batch_rows)
            batch_rows.clear()

        raw_cur.close()

    print(
        f"DONE: api_queries_used={api_queries_used}, routes_synced={routes_synced}, "
        f"routes_empty_kept={routes_empty_kept}, api_errors={api_errors}, total_flights_365d={total_inserted}"
    )
    return {
        "api_queries_used": api_queries_used,
        "routes_synced": routes_synced,
        "routes_empty_kept": routes_empty_kept,
        "api_errors": api_errors,
        "schedules_count": len(seen_schedule_keys),
        "flights_inserted": total_inserted,
    }


if __name__ == "__main__":
    if "--fetch-only" in sys.argv:
        fetch_all_routes_to_cache()
    else:
        skip = "--skip-api" in sys.argv
        use_cache = "--from-cache" in sys.argv
        from flight_aggregator.cache.clear import section_changing

        # This script commits straight to MySQL many times: the cached flight pages are cleared at the end,
        # also if it stops half way
        with section_changing("flights"):
            sync_airlabs_and_expand_365(days_count=365, skip_api=skip, from_cache=use_cache)
