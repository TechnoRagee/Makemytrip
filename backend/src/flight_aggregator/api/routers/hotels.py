"""
Hotels Router: APIs for State and City Hotel Directories, Leaflet Geo-Points, and Filters.
"""

from typing import Optional, List, Dict, Any
from fastapi import APIRouter, HTTPException, Query
from starlette.concurrency import run_in_threadpool
from flight_aggregator.cache import get_or_load
from flight_aggregator.core.logging import logger
from flight_aggregator.core.security import escape_like_wildcards, sanitize_external_url
from flight_aggregator.services.admin_service import get_db_connection
from flight_aggregator.services.left_panel_service import (
    STATE_LEFT_PANEL_MAP,
    normalize_state_slug,
    get_left_panel_for_state,
)

router = APIRouter(prefix="/api/v1/hotels", tags=["Hotels & Lodging Engine"])

KNOWN_CITY_COORDINATES: Dict[str, List[float]] = {
    "delhi": [28.6139, 77.2090],
    "new-delhi": [28.6139, 77.2090],
    "newdelhi": [28.6139, 77.2090],
    "agra": [27.1767, 78.0081],
    "mumbai": [19.0760, 72.8777],
    "bengaluru": [12.9716, 77.5946],
    "bangalore": [12.9716, 77.5946],
    "jaipur": [26.9124, 75.7873],
    "goa": [15.2993, 74.1240],
    "panaji": [15.4989, 73.8278],
    "calangute": [15.5439, 73.7553],
    "candolim": [15.5176, 73.7634],
    "baga": [15.5553, 73.7517],
    "cavelossim": [15.1764, 73.9452],
    "varanasi": [25.3176, 82.9739],
    "kolkata": [22.5726, 88.3639],
    "chennai": [13.0827, 80.2707],
    "hyderabad": [17.3850, 78.4867],
    "ahmedabad": [23.0225, 72.5714],
    "pune": [18.5204, 73.8567],
    "shimla": [31.1048, 77.1734],
    "manali": [32.2396, 77.1887],
    "leh": [34.1526, 77.5771],
    "ladakh": [34.1526, 77.5771],
    "srinagar": [34.0837, 74.7973],
    "amritsar": [31.6340, 74.8723],
    "udaipur": [24.5854, 73.7125],
    "jodhpur": [26.2389, 73.0243],
    "jaisalmer": [26.9157, 70.9083],
    "kochi": [9.9312, 76.2673],
    "thiruvananthapuram": [8.5241, 76.9366],
    "port-blair": [11.6234, 92.7265],
    "guwahati": [26.1445, 91.7362],
    "rishikesh": [30.0869, 78.2676],
    "haridwar": [29.9457, 78.1642],
    "lucknow": [26.8467, 80.9462],
    "kanpur": [26.4499, 80.3319],
    "indore": [22.7196, 75.8577],
    "bhopal": [23.2599, 77.4126],
    "chandigarh": [30.7333, 76.7794],
    "mysore": [12.2958, 76.6394],
    "mysuru": [12.2958, 76.6394],
    "ooty": [11.4102, 76.6950],
    "kodaikanal": [10.2381, 77.4892],
    "darjeeling": [27.0410, 88.2663],
    "gangtok": [27.3389, 88.6065],
    "dharamshala": [32.2190, 76.3234],
    "nainital": [29.3919, 79.4542],
    "mussoorie": [30.4598, 78.0644],
    "mathura": [27.4924, 77.6737],
    "vrindavan": [27.5806, 77.7006]
}

CITY_SLUG_ALIASES: Dict[str, str] = {
    "new-delhi": "delhi",
    "newdelhi": "delhi",
    "delhi-ncr": "delhi",
    "goa": "north-goa",
    "panaji": "north-goa",
    "panjim": "north-goa",
    "calangute": "north-goa",
    "baga": "north-goa",
    "candolim": "north-goa",
    "anjuna": "north-goa",
    "vagator": "north-goa",
    "morjim": "north-goa",
    "saligao": "north-goa",
    "porvorim": "north-goa",
    "cavelossim": "south-goa",
    "arossim": "south-goa",
    "varca": "south-goa",
    "vasco-da-gama": "south-goa",
    "vasco": "south-goa",
    "margao": "south-goa",
    "madgaon": "south-goa",
    "colva": "south-goa",
    "benaulim": "south-goa",
    "palolem": "south-goa",
    # NOTE: aliases here drive 301 redirects, so they MUST be strictly one-way
    # (old -> canonical). A reverse entry creates an infinite redirect loop.
    # Spelling variants that only matter for DB matching go in CITY_SLUG_DB_VARIANTS.
    "bangalore": "bengaluru",
    "bombay": "mumbai",
    "calcutta": "kolkata",
    "madras": "chennai",
    "bhubaneshwar": "bhubaneswar",
    "patna": "bihar",
    "alleppey": "alappuzha",
    "portblair": "port-blair",
    "havelock": "havelock-island",
    "vizag": "visakhapatnam",
    "puttaparthy": "puttaparthi",
    "pondicherry": "puducherry",
    "ootacamund": "ooty",
    "trivandrum": "thiruvananthapuram",
    "cochin": "kochi",
    "benares": "varanasi",
    "baroda": "vadodara",
    "allahabad": "prayagraj",
    "gurgaon": "gurugram",
    "mysore": "mysuru",
    "mangalore": "mangaluru"
}

STATE_SLUG_ALIASES: Dict[str, str] = {
    "andamanandnicobar": "andaman-and-nicobar",
    "andhrapradesh": "andhra-pradesh",
    "arunachalpradesh": "arunachal-pradesh",
    "dadraandnagarhaveli": "dadra-and-nagar-haveli",
    "damananddiu": "daman-and-diu",
    "himachalpradesh": "himachal-pradesh",
    "jammuandkashmir": "jammu-and-kashmir",
    "madhyapradesh": "madhya-pradesh",
    "tamilnadu": "tamil-nadu",
    "uttarpradesh": "uttar-pradesh",
    "westbengal": "west-bengal",
    "orissa": "odisha",
    "uttaranchal": "uttarakhand",
    "pondicherry": "puducherry",
}

# Bidirectional spelling variants used ONLY for DB lookups (never for redirects):
# hotel rows may be stored under either spelling of the city slug.
CITY_SLUG_DB_VARIANTS: Dict[str, List[str]] = {
    "bengaluru": ["bengaluru", "bangalore"],
    "bangalore": ["bengaluru", "bangalore"],
}


def city_slug_db_candidates(canonical_slug: str) -> List[str]:
    """All DB slug spellings to try for a canonical city slug, canonical first."""
    variants = CITY_SLUG_DB_VARIANTS.get(canonical_slug)
    if not variants:
        return [canonical_slug]
    return [canonical_slug] + [v for v in variants if v != canonical_slug]


def _query_hotel_states_sync() -> Dict[str, Any]:
    with get_db_connection("flight_aggregator") as conn:
        cur = conn.cursor()
        cur.execute("""
            SELECT stateslug, state, CAST(SUM(hotels_in_city) AS SIGNED) as hotel_count, COUNT(cityslug) as city_count
            FROM (
                SELECT stateslug, state, cityslug, COUNT(*) as hotels_in_city
                FROM hotels
                WHERE is_active = 1 AND stateslug IS NOT NULL AND stateslug != ''
                GROUP BY stateslug, state, cityslug
            ) per_city
            GROUP BY stateslug, state
            ORDER BY state ASC
        """)
        states_data = cur.fetchall()

    return {
        "status": "success",
        "total_states": len(states_data),
        "states": states_data,
    }


@router.get("/states")
async def get_all_hotel_states():
    """Returns all states with hotel counts and top cities."""
    return await get_or_load("hotels:states", 300, lambda: run_in_threadpool(_query_hotel_states_sync))


def _query_hotel_autocomplete_sync(term: str) -> Dict[str, Any]:
    escaped_term = escape_like_wildcards(term)
    search_prefix = f"{escaped_term}%"
    search_sub = f"%{escaped_term}%"
    with get_db_connection("flight_aggregator") as conn:
        cur = conn.cursor()
        cur.execute("""
            SELECT DISTINCT city, cityslug, state, stateslug, COUNT(*) as hotel_count
            FROM hotels
            WHERE (city LIKE ? ESCAPE '!' OR cityslug LIKE ? ESCAPE '!' OR state LIKE ? ESCAPE '!' OR stateslug LIKE ? ESCAPE '!')
              AND cityslug IS NOT NULL AND cityslug != ''
              AND stateslug IS NOT NULL AND stateslug != ''
              AND is_active = 1
            GROUP BY city, cityslug, state, stateslug
            ORDER BY hotel_count DESC
            LIMIT 8
        """, (search_prefix, search_prefix, search_prefix, search_prefix))
        cities = cur.fetchall()

        if len(cities) < 4:
            existing_slugs = {c["cityslug"] for c in cities}
            cur.execute("""
                SELECT DISTINCT city, cityslug, state, stateslug, COUNT(*) as hotel_count
                FROM hotels
                WHERE (city LIKE ? ESCAPE '!' OR cityslug LIKE ? ESCAPE '!' OR state LIKE ? ESCAPE '!' OR stateslug LIKE ? ESCAPE '!')
                  AND cityslug IS NOT NULL AND cityslug != ''
                  AND stateslug IS NOT NULL AND stateslug != ''
                  AND is_active = 1
                GROUP BY city, cityslug, state, stateslug
                ORDER BY hotel_count DESC
                LIMIT 8
            """, (search_sub, search_sub, search_sub, search_sub))
            more_cities = cur.fetchall()
            for mc in more_cities:
                if mc["cityslug"] not in existing_slugs and len(cities) < 8:
                    cities.append(mc)
                    existing_slugs.add(mc["cityslug"])

        cur.execute("""
            SELECT id, name, city, cityslug, state, stateslug, category, rating
            FROM hotels
            WHERE name LIKE ? ESCAPE '!'
              AND cityslug IS NOT NULL AND cityslug != ''
              AND stateslug IS NOT NULL AND stateslug != ''
              AND is_active = 1
            ORDER BY rating DESC
            LIMIT 5
        """, (search_sub,))
        hotels = cur.fetchall()

    return {
        "status": "success",
        "query": term,
        "cities": cities,
        "hotels": hotels,
    }


@router.get("/search/autocomplete")
async def autocomplete_hotel_destinations(q: str = Query(..., min_length=2, max_length=80)):
    """Provides autocomplete search for city destinations and hotel names."""
    term = q.strip()
    res = await get_or_load(
        f"hotels:ac:{term.lower()}", 180, lambda: run_in_threadpool(_query_hotel_autocomplete_sync, term)
    )
    return {**res, "query": q}


def _query_hotel_item_detail_sync(hotel_identifier: str) -> Dict[str, Any]:
    clean_id = hotel_identifier.strip() if hotel_identifier else ""
    if not clean_id or len(clean_id) > 180:
        raise HTTPException(status_code=400, detail="Invalid hotel identifier.")

    with get_db_connection("flight_aggregator") as conn:
        cur = conn.cursor()
        if clean_id.isdigit():
            cur.execute("""
                SELECT id, slug, run_id, name, category, review, amenity, area, city, cityslug, state, stateslug,
                       address, pincode, rating, rooms, latitude, longitude, lat, lng,
                       distance_km, phone, contact_phone, opening_hours, maps_url,
                       coordinate_source, category_source, aliases, source_file
                FROM hotels
                WHERE id = ? AND is_active = 1
                LIMIT 1
            """, (int(clean_id),))
        else:
            cur.execute("""
                SELECT id, slug, run_id, name, category, review, amenity, area, city, cityslug, state, stateslug,
                       address, pincode, rating, rooms, latitude, longitude, lat, lng,
                       distance_km, phone, contact_phone, opening_hours, maps_url,
                       coordinate_source, category_source, aliases, source_file
                FROM hotels
                WHERE slug = ? AND is_active = 1
                LIMIT 1
            """, (clean_id,))

        hotel = cur.fetchone()

        if not hotel and not clean_id.isdigit():
            cur.execute("""
                SELECT id, slug, run_id, name, category, review, amenity, area, city, cityslug, state, stateslug,
                       address, pincode, rating, rooms, latitude, longitude, lat, lng,
                       distance_km, phone, contact_phone, opening_hours, maps_url,
                       coordinate_source, category_source, aliases, source_file
                FROM hotels
                WHERE (slug = ? OR name = REPLACE(?, '-', ' ')) AND is_active = 1
                LIMIT 1
            """, (clean_id, clean_id))
            hotel = cur.fetchone()

        if not hotel:
            raise HTTPException(status_code=404, detail=f"Hotel '{hotel_identifier}' not found.")

        hotel_dict = dict(hotel)
        hotel_dict["maps_url"] = sanitize_external_url(
            hotel_dict.get("maps_url"), allow_relative=False, default=""
        )
        c_slug = hotel_dict.get("cityslug")
        s_slug = hotel_dict.get("stateslug")
        target_id = hotel_dict.get("id")
        cur.execute("""
            SELECT id, slug, name, category, rating, review, area, city, cityslug, state, stateslug,
                   address, distance_km, rooms, phone, contact_phone, latitude, longitude, lat, lng
            FROM hotels
            WHERE cityslug = ? AND id != ? AND is_active = 1
            ORDER BY rating DESC, name ASC
            LIMIT 4
        """, (c_slug, target_id))
        nearby_hotels = cur.fetchall()

        if len(nearby_hotels) < 4:
            existing_ids = {h["id"] if isinstance(h, dict) else h[0] for h in nearby_hotels}
            existing_ids.add(target_id)
            cur.execute("""
                SELECT id, slug, name, category, rating, review, area, city, cityslug, state, stateslug,
                       address, distance_km, rooms, phone, contact_phone, latitude, longitude, lat, lng
                FROM hotels
                WHERE stateslug = ? AND id != ? AND is_active = 1
                ORDER BY rating DESC, name ASC
                LIMIT 8
            """, (s_slug, target_id))
            state_hotels = cur.fetchall()
            for sh in state_hotels:
                s_id = sh["id"] if isinstance(sh, dict) else sh[0]
                if s_id not in existing_ids and len(nearby_hotels) < 4:
                    nearby_hotels.append(sh)
                    existing_ids.add(s_id)

    return {
        "status": "success",
        "hotel": hotel_dict,
        "nearby": nearby_hotels,
    }


@router.get("/item/{hotel_identifier}")
async def get_hotel_item_detail(hotel_identifier: str):
    """Returns complete single property details and nearby hotels by numeric ID or by hotel name slug."""
    cache_key = f"hotels:item:{hotel_identifier.strip().lower()}"
    return await get_or_load(
        cache_key, 300, lambda: run_in_threadpool(_query_hotel_item_detail_sync, hotel_identifier)
    )


def _stored_slugs(cur, column: str, slug: str) -> List[str]:
    """
    Stored spellings of a slug, ignoring hyphens ('westbengal' finds 'west-bengal').
    Only the distinct slugs are read, from the index, so callers can filter hotels by exact value.
    """
    if column not in ("stateslug", "cityslug"):
        raise ValueError(f"Not a slug column: {column}")
    cur.execute(
        f"SELECT {column} FROM (SELECT DISTINCT {column} FROM hotels) known_slugs "
        f"WHERE {column} = ? OR REPLACE({column}, '-', '') = ?",
        (slug, slug.replace("-", "")),
    )
    return [row[column] for row in cur.fetchall()]


def _first_hotel_state(cur, column: str, slugs: List[str]):
    if not slugs:
        return None
    cur.execute(
        f"SELECT state, stateslug FROM hotels WHERE {column} IN ({','.join(['?'] * len(slugs))}) "
        "AND is_active = 1 ORDER BY id LIMIT 1",
        slugs,
    )
    return cur.fetchone()


def _query_state_hotels_hub_sync(state_slug: str, slug_raw: str) -> Dict[str, Any]:
    with get_db_connection("flight_aggregator") as conn:
        cur = conn.cursor()

        state_slugs = _stored_slugs(cur, "stateslug", slug_raw)
        state_row = _first_hotel_state(cur, "stateslug", state_slugs)
        if not state_row:
            # The address may name a city: use the state that city is in
            state_row = _first_hotel_state(cur, "cityslug", _stored_slugs(cur, "cityslug", slug_raw))
            if state_row:
                state_slugs = _stored_slugs(cur, "stateslug", state_row["stateslug"])

        if not state_row:
            panel_entry = STATE_LEFT_PANEL_MAP.get(slug_raw)
            if panel_entry:
                left_panel = get_left_panel_for_state(slug_raw, set())
                return {
                    "status": "success",
                    "state": panel_entry[0],
                    "stateslug": slug_raw,
                    "total_hotels": 0,
                    "total_cities": 0,
                    "cities": [],
                    "featured_hotels": [],
                    "left_panel": left_panel,
                }
            raise HTTPException(status_code=404, detail=f"State '{state_slug}' not found.")

        state_name = state_row["state"] if isinstance(state_row, dict) else state_row[0]
        actual_s_slug = state_row["stateslug"] if isinstance(state_row, dict) else state_row[1]
        in_state = f"stateslug IN ({','.join(['?'] * len(state_slugs))}) AND is_active = 1"

        cur.execute(f"""
            SELECT city, cityslug, COUNT(*) as hotel_count
            FROM hotels
            WHERE {in_state}
            GROUP BY city, cityslug
            ORDER BY hotel_count DESC, city ASC
        """, state_slugs)
        cities = cur.fetchall()

        cur.execute(f"""
            SELECT id, slug, run_id, name, category, review, amenity, area, city, cityslug, state, stateslug,
                   address, pincode, rating, rooms, latitude, longitude, lat, lng,
                   distance_km, phone, contact_phone, opening_hours, maps_url
            FROM hotels
            WHERE {in_state}
            ORDER BY rating DESC, name ASC
            LIMIT 12
        """, state_slugs)
        featured_hotels = cur.fetchall()

        cur.execute(f"SELECT COUNT(*) as total FROM hotels WHERE {in_state}", state_slugs)
        tot_row = cur.fetchone()
        total_hotels = tot_row["total"] if isinstance(tot_row, dict) else tot_row[0]

    valid_city_slugs = {
        (c.get("cityslug") if isinstance(c, dict) else c[1])
        for c in cities
        if (c.get("cityslug") if isinstance(c, dict) else c[1])
    }
    left_panel = get_left_panel_for_state(actual_s_slug, valid_city_slugs)

    return {
        "status": "success",
        "state": state_name,
        "stateslug": actual_s_slug,
        "total_hotels": total_hotels,
        "total_cities": len(cities),
        "cities": cities,
        "featured_hotels": featured_hotels,
        "left_panel": left_panel,
    }


@router.get("/{state_slug}")
async def get_state_hotels_hub(state_slug: str):
    """Returns state summary, city directory with counts, featured state stays, and curated travel left panel."""
    slug_raw = normalize_state_slug(state_slug)
    if slug_raw in ("null", "undefined", "") or len(slug_raw) > 120:
        raise HTTPException(status_code=400, detail="Invalid state slug")

    return await get_or_load(
        f"hotels:hub:{slug_raw}", 300, lambda: run_in_threadpool(_query_state_hotels_hub_sync, state_slug, slug_raw)
    )


def _query_city_hotels_detail_sync(state_slug: str, city_slug: str, category: Optional[str]) -> Dict[str, Any]:
    s_slug = normalize_state_slug(state_slug)
    s_slug_clean = s_slug.replace("-", "")
    c_slug_raw = city_slug.lower().strip().replace(".html", "")

    if s_slug in ("null", "undefined", "") or c_slug_raw in ("null", "undefined", "") or len(s_slug) > 120 or len(c_slug_raw) > 120:
        raise HTTPException(status_code=400, detail="Invalid destination parameters")

    c_slug = CITY_SLUG_ALIASES.get(c_slug_raw, c_slug_raw)

    with get_db_connection("flight_aggregator") as conn:
        cur = conn.cursor()

        dest_row = None
        for c_candidate in city_slug_db_candidates(c_slug):
            cur.execute("""
                SELECT DISTINCT city, state, stateslug, cityslug
                FROM hotels
                WHERE (stateslug = ? OR stateslug = ?) AND (cityslug = ? OR cityslug = REPLACE(?, '-', '')) AND is_active = 1
                LIMIT 1
            """, (s_slug, s_slug_clean, c_candidate, c_candidate))
            dest_row = cur.fetchone()
            if dest_row:
                break

        if not dest_row:
            esc_c = escape_like_wildcards(c_slug)
            cur.execute("""
                SELECT DISTINCT city, state, stateslug, cityslug
                FROM hotels
                WHERE (stateslug = ? OR stateslug = ?)
                  AND (cityslug LIKE ? ESCAPE '!' OR city LIKE ? ESCAPE '!' OR area LIKE ? ESCAPE '!' OR address LIKE ? ESCAPE '!')
                  AND is_active = 1
                ORDER BY rating DESC
                LIMIT 1
            """, (s_slug, s_slug_clean, f"%{esc_c}%", f"%{esc_c}%", f"%{esc_c}%", f"%{esc_c}%"))
            dest_row = cur.fetchone()

        if not dest_row:
            esc_c = escape_like_wildcards(c_slug)
            cur.execute("""
                SELECT DISTINCT city, state, stateslug, cityslug
                FROM hotels
                WHERE (cityslug = ? OR cityslug = REPLACE(?, '-', '') OR city LIKE ? ESCAPE '!') AND is_active = 1
                LIMIT 1
            """, (c_slug, c_slug, f"%{esc_c}%"))
            dest_row = cur.fetchone()

        if not dest_row:
            cur.execute("""
                SELECT city, state, stateslug, cityslug, COUNT(*) as cnt
                FROM hotels
                WHERE (stateslug = ? OR stateslug = ?) AND is_active = 1
                GROUP BY city, state, stateslug, cityslug
                ORDER BY cnt DESC
                LIMIT 1
            """, (s_slug, s_slug_clean))
            dest_row = cur.fetchone()

        if not dest_row:
            raise HTTPException(status_code=404, detail=f"Destination '{city_slug}' not found.")

        city_name = dest_row["city"] if isinstance(dest_row, dict) else dest_row[0]
        state_name = dest_row["state"] if isinstance(dest_row, dict) else dest_row[1]
        resolved_s_slug = dest_row["stateslug"] if isinstance(dest_row, dict) else dest_row[2]
        resolved_c_slug = dest_row["cityslug"] if isinstance(dest_row, dict) else dest_row[3]

        # Base query for all hotels in city with all attributes from Excel schema
        sql = """
            SELECT id, slug, run_id, name, category, review, amenity, area, city, cityslug, state, stateslug,
                   address, pincode, rating, rooms, latitude, longitude, lat, lng,
                   distance_km, phone, contact_phone, opening_hours, maps_url,
                   coordinate_source, category_source, aliases, source_file
            FROM hotels
            WHERE (stateslug = ? OR stateslug = ?) AND cityslug = ? AND is_active = 1
        """
        params = [resolved_s_slug, resolved_s_slug.replace("-", ""), resolved_c_slug]

        cat_str = category if isinstance(category, str) else None
        if cat_str and cat_str.strip() and cat_str.lower() != "all":
            esc_cat = escape_like_wildcards(cat_str)
            # %% is a literal % here: PyMySQL treats a single % as a parameter marker
            sql += " AND (category LIKE ? ESCAPE '!' OR ? LIKE CONCAT('%%', category, '%%'))"
            params.extend([f"%{esc_cat}%", cat_str.strip()])

        sql += " ORDER BY rating DESC, name ASC"
        cur.execute(sql, tuple(params))
        hotels = []
        for row in cur.fetchall():
            if isinstance(row, dict) and "maps_url" in row:
                row["maps_url"] = sanitize_external_url(
                    row.get("maps_url"), allow_relative=False, default=""
                )
            hotels.append(row)

        # Category breakdown counts
        cur.execute("""
            SELECT category, COUNT(*) as cnt
            FROM hotels
            WHERE (stateslug = ? OR stateslug = ?) AND cityslug = ? AND is_active = 1
              AND category IS NOT NULL AND category != ''
            GROUP BY category
            ORDER BY cnt DESC
        """, (resolved_s_slug, resolved_s_slug.replace("-", ""), resolved_c_slug))
        category_counts = cur.fetchall()

        # Sibling cities in same state (excluding current city and state-as-city)
        cur.execute("""
            SELECT city, cityslug, stateslug, COUNT(*) as hotel_count
            FROM hotels
            WHERE (stateslug = ? OR stateslug = ?)
              AND cityslug != ?
              AND LOWER(city) != LOWER(?)
              AND is_active = 1
            GROUP BY city, cityslug, stateslug
            ORDER BY hotel_count DESC, city ASC
            LIMIT 15
        """, (resolved_s_slug, resolved_s_slug.replace("-", ""), resolved_c_slug, state_name))
        sibling_cities = cur.fetchall()

        is_popular_destinations = False
        if not sibling_cities:
            # Fallback for single-city states (like Delhi, Chandigarh)
            cur.execute("""
                SELECT city, cityslug, state, stateslug, COUNT(*) as hotel_count
                FROM hotels
                WHERE cityslug != ? AND is_active = 1
                GROUP BY city, cityslug, state, stateslug
                ORDER BY hotel_count DESC
                LIMIT 10
            """, (resolved_c_slug,))
            sibling_cities = cur.fetchall()
            is_popular_destinations = True

        # Prepare Map Markers with Outlier Filtering
        c_key = resolved_c_slug.lower()
        s_key = resolved_s_slug.lower()
        known_ref = KNOWN_CITY_COORDINATES.get(c_key) or KNOWN_CITY_COORDINATES.get(s_key)

        markers = []
        for h in hotels:
            lat_raw = h.get("latitude") if (isinstance(h, dict) and h.get("latitude") is not None) else (h.get("lat") if isinstance(h, dict) else None)
            lng_raw = h.get("longitude") if (isinstance(h, dict) and h.get("longitude") is not None) else (h.get("lng") if isinstance(h, dict) else None)
            if lat_raw is not None and lng_raw is not None and str(lat_raw).strip() and str(lng_raw).strip():
                try:
                    f_lat = float(str(lat_raw).strip())
                    f_lng = float(str(lng_raw).strip())
                    if -90 <= f_lat <= 90 and -180 <= f_lng <= 180:
                        # If city has known reference coordinates, filter out pins > 0.75 deg (~80km) away
                        if known_ref:
                            dist_to_ref = ((f_lat - known_ref[0])**2 + (f_lng - known_ref[1])**2)**0.5
                            if dist_to_ref > 0.75:
                                continue

                        markers.append({
                            "id": h["id"] if isinstance(h, dict) else h[0],
                            "slug": h.get("slug") if isinstance(h, dict) else (h[1] if len(h) > 1 else ""),
                            "stateslug": resolved_s_slug,
                            "cityslug": resolved_c_slug,
                            "name": h["name"] if isinstance(h, dict) else (h[3] if len(h) > 3 else h[2]),
                            "category": h["category"] if isinstance(h, dict) else (h[4] if len(h) > 4 else "Hotel"),
                            "review": h.get("review") if isinstance(h, dict) else "",
                            "amenity": h.get("amenity") if isinstance(h, dict) else "",
                            "area": h.get("area") if isinstance(h, dict) else "",
                            "rating": float(h["rating"]) if (isinstance(h, dict) and h.get("rating")) else 4.0,
                            "address": h["address"] if isinstance(h, dict) else "",
                            "phone": (h.get("phone") or h.get("contact_phone")) if isinstance(h, dict) else "",
                            "maps_url": sanitize_external_url(h.get("maps_url"), allow_relative=False, default="") if isinstance(h, dict) else "",
                            "lat": f_lat,
                            "lng": f_lng
                        })
                except Exception as marker_err:
                    logger.warning(f"Skipped invalid hotel map marker row: {marker_err}")

        # Calculate city center coordinates
        if markers:
            avg_lat = sum(m["lat"] for m in markers) / len(markers)
            avg_lng = sum(m["lng"] for m in markers) / len(markers)
            city_center = {"lat": round(avg_lat, 6), "lng": round(avg_lng, 6)}
        else:
            coords = known_ref or [28.6139, 77.2090]
            city_center = {"lat": coords[0], "lng": coords[1]}

    valid_city_slugs = {resolved_c_slug}
    for sc in sibling_cities:
        sc_slug = sc.get("cityslug") if isinstance(sc, dict) else sc[1]
        if sc_slug:
            valid_city_slugs.add(sc_slug)
    left_panel = get_left_panel_for_state(resolved_s_slug, valid_city_slugs)

    return {
        "status": "success",
        "city": city_name,
        "cityslug": resolved_c_slug,
        "state": state_name,
        "stateslug": resolved_s_slug,
        "total_hotels": len(hotels),
        "category_filter": category or "all",
        "categories": category_counts,
        "hotels": hotels,
        "markers": markers,
        "city_center": city_center,
        "sibling_cities": sibling_cities,
        "is_popular_destinations": is_popular_destinations,
        "left_panel": left_panel,
    }


@router.get("/{state_slug}/{city_slug}")
async def get_city_hotels_detail(state_slug: str, city_slug: str, category: Optional[str] = Query(None, max_length=80)):
    """Returns complete hotels for a city with geo-markers for Leaflet map, sibling cities, and state left panel."""
    s_slug = normalize_state_slug(state_slug)
    c_slug_raw = city_slug.lower().strip().replace(".html", "")
    c_slug = CITY_SLUG_ALIASES.get(c_slug_raw, c_slug_raw)
    cat_key = (category or "all").strip().lower()
    res = await get_or_load(
        f"hotels:city:{s_slug}:{c_slug}:{cat_key}",
        300,
        lambda: run_in_threadpool(_query_city_hotels_detail_sync, state_slug, city_slug, category),
    )
    # The key ignores the category's letter case, so echo back what this request asked for
    return {**res, "category_filter": category or "all"}


