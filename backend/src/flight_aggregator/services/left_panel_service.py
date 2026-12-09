"""
State Left Panel Service:
Reads, sanitizes, and parses legacy Maps of India state travel left-panel HTML fragments
from <workspace>/left-panels/ into clean, structured navigation sections for state & city pages.
"""

from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Any, Optional, Set
from urllib.parse import urlparse
import re
from bs4 import BeautifulSoup, Comment, Tag
from flight_aggregator.core.security import sanitize_external_url

WORKSPACE_ROOT = Path(__file__).resolve().parents[4]
LEFT_PANELS_DIR = WORKSPACE_ROOT / "left-panels"

# Canonical state slug -> (Display Name, filename in left-panels/)
STATE_LEFT_PANEL_MAP: Dict[str, tuple[str, str]] = {
    "andaman-and-nicobar": ("Andaman and Nicobar", "leftpanel-andaman-nicobar-travel.html"),
    "andhra-pradesh": ("Andhra Pradesh", "leftpanel-andhra-pradesh-travel.html"),
    "arunachal-pradesh": ("Arunachal Pradesh", "leftpanel-arunachal-pradesh-travel.html"),
    "assam": ("Assam", "leftpanel-assam-travel.html"),
    "bihar": ("Bihar", "leftpanel-bihar-travel.html"),
    "chandigarh": ("Chandigarh", "left-panel-chandigarh-travel.html"),
    "chhattisgarh": ("Chhattisgarh", "leftpanel-chhattisgarh-travel.html"),
    "dadra-and-nagar-haveli": ("Dadra and Nagar Haveli", "leftpanel-dadra-nagar-haveli-travel.html"),
    "daman-and-diu": ("Daman and Diu", "left-panel-diu-hotels.html"),
    "delhi": ("Delhi", "leftpanel-delhi-travel.html"),
    "goa": ("Goa", "leftpanel-goa-travel.html"),
    "gujarat": ("Gujarat", "leftpanel-gujarat-travel.html"),
    "haryana": ("Haryana", "leftpanel-haryana-travel.html"),
    "himachal-pradesh": ("Himachal Pradesh", "leftpanel-himachal-pradesh-travel.html"),
    "jammu-and-kashmir": ("Jammu and Kashmir", "leftpanel-jammu-kashmir-travel.html"),
    "jharkhand": ("Jharkhand", "leftpanel-jharkhand-travel.html"),
    "karnataka": ("Karnataka", "leftpanel-karnataka-travel.html"),
    "kerala": ("Kerala", "leftpanel-kerala-travel.html"),
    "madhya-pradesh": ("Madhya Pradesh", "leftpanel-madhya-pradesh-travel.html"),
    "maharashtra": ("Maharashtra", "leftpanel-maharashtra-travel.html"),
    "meghalaya": ("Meghalaya", "leftpanel-meghalaya-travel.html"),
    "nagaland": ("Nagaland", "leftpanel-nagaland-travel.html"),
    "odisha": ("Odisha", "leftpanel-orissa-travel.html"),
    "puducherry": ("Puducherry", "leftpanel-pondicherry-travel.html"),
    "punjab": ("Punjab", "leftpanel-punjab-travel.html"),
    "rajasthan": ("Rajasthan", "leftpanel-rajasthan-travel.html"),
    "sikkim": ("Sikkim", "leftpanel-sikkim-travel.html"),
    "tamil-nadu": ("Tamil Nadu", "leftpanel-tamilnadu-travel.html"),
    "telangana": ("Telangana", "left-panel-telangana-hotels.html"),
    "uttar-pradesh": ("Uttar Pradesh", "leftpanel-uttarpradesh-travel.html"),
    "uttarakhand": ("Uttarakhand", "leftpanel-uttarakhand-travel.html"),
    "west-bengal": ("West Bengal", "leftpanel-west-bengal-travel.html"),
}

STATE_SLUG_ALIASES: Dict[str, str] = {
    "andamanandnicobar": "andaman-and-nicobar",
    "andaman-nicobar": "andaman-and-nicobar",
    "andaman-nicobar-islands": "andaman-and-nicobar",
    "andhrapradesh": "andhra-pradesh",
    "arunachalpradesh": "arunachal-pradesh",
    "dadra": "dadra-and-nagar-haveli",
    "dadra-nagar-haveli": "dadra-and-nagar-haveli",
    "damananddiu": "daman-and-diu",
    "diu": "daman-and-diu",
    "new-delhi": "delhi",
    "newdelhi": "delhi",
    "himachalpradesh": "himachal-pradesh",
    "jammuandkashmir": "jammu-and-kashmir",
    "jammu-kashmir": "jammu-and-kashmir",
    "madhyapradesh": "madhya-pradesh",
    "orissa": "odisha",
    "pondicherry": "puducherry",
    "tamilnadu": "tamil-nadu",
    "uttarpradesh": "uttar-pradesh",
    "westbengal": "west-bengal",
}


def normalize_state_slug(raw_slug: str) -> str:
    clean = (raw_slug or "").strip().lower().replace(".html", "").replace(" ", "-")
    return STATE_SLUG_ALIASES.get(clean, clean)


def _rewrite_panel_url(raw_url: str, canonical_state_slug: str, valid_city_slugs: Set[str]) -> tuple[str, bool]:
    """
    Normalizes URLs from legacy left-panel fragments.
    Returns (url, is_external).
    """
    url = sanitize_external_url(raw_url, allow_relative=True, default="")
    if not url:
        return "#", False

    parsed = urlparse(url)
    path = parsed.path or ""

    # Rewrite local portal sections to relative app paths
    if "mapsofindia.com" in parsed.netloc.lower() or not parsed.netloc:
        p_clean = path.rstrip("/")
        if p_clean == "/flight-schedule":
            return "/flight-schedule/", False
        if p_clean == "/railway-timetable":
            return "/railway-timetable/", False
        if p_clean == "/bus-schedule":
            return "/buses.html", False
        if p_clean == "/hotels-india":
            return "/hotels.html", False
        if p_clean.startswith("/hotels-india/"):
            parts = [x for x in p_clean.split("/") if x]
            # e.g. ['hotels-india', 'goa']
            if len(parts) == 2:
                return f"/hotels/{normalize_state_slug(parts[1])}", False
            # e.g. ['hotels-india', 'goa', 'candolim.html']
            if len(parts) == 3:
                s_part = normalize_state_slug(parts[1])
                c_part = parts[2].replace(".html", "").strip().lower()
                if c_part in valid_city_slugs:
                    return f"/hotels/{s_part}/{c_part}", False

    is_ext = bool(parsed.netloc) and not url.startswith("/")
    return url, is_ext


def _parse_left_panel_html(
    html_text: str,
    canonical_state_slug: str,
    valid_city_slugs: Optional[Set[str]] = None,
) -> List[Dict[str, Any]]:
    """Parses any of the 3 legacy left-panel DOM structures into clean heading/link groups."""
    valid_cities = valid_city_slugs or set()
    soup = BeautifulSoup(html_text, "html.parser")

    # Remove ads, scripts, styles, comments
    for tag in soup(["script", "style", "iframe", "noscript"]):
        tag.decompose()
    for comment in soup.find_all(string=lambda t: isinstance(t, Comment)):
        comment.extract()
    for ad in soup.find_all(id=re.compile(r"amaz_banner|gpt-ad", re.I)):
        ad.decompose()

    # Unwrap container wrapper divs used in some files (e.g. chandigarh)
    wrapper = soup.find(class_="left_links_container")
    top_nodes: List[Tag] = []
    if wrapper:
        for bg in soup.find_all(class_="left_blue_bg"):
            top_nodes.append(bg)
        for child in wrapper.children:
            if isinstance(child, Tag):
                top_nodes.append(child)
    else:
        for child in soup.children:
            if isinstance(child, Tag):
                top_nodes.append(child)

    sections: List[Dict[str, Any]] = []
    current_section: Optional[Dict[str, Any]] = None

    def _clean_text(s: str) -> str:
        return re.sub(r"\s+", " ", (s or "").replace("\xa0", " ")).strip()

    for node in top_nodes:
        cls_list = node.get("class") or []
        cls_str = " ".join(cls_list)

        is_heading = (
            "left-heading" in cls_list
            or "left-heading_hotel" in cls_list
            or "nav_head1" in cls_list
            or "left_blue_bg" in cls_list
            or "nav_head" in cls_list
        )

        if is_heading:
            anchor = node.find("a")
            title = _clean_text(anchor.get_text(" ", strip=True) if anchor else node.get_text(" ", strip=True))
            if not title:
                continue
            href = anchor.get("href", "").strip() if anchor else ""
            rewritten_url, is_ext = _rewrite_panel_url(href, canonical_state_slug, valid_cities) if href else ("", False)
            current_section = {
                "title": title,
                "url": rewritten_url or None,
                "external": is_ext,
                "links": [],
                "more_url": None,
                "more_external": False,
            }
            sections.append(current_section)
        elif "left-links" in cls_list or "left_links" in cls_list:
            if current_section is None:
                current_section = {
                    "title": "Explore Travel & Guides",
                    "url": None,
                    "external": False,
                    "links": [],
                    "more_url": None,
                    "more_external": False,
                }
                sections.append(current_section)

            for a in node.select("ul li a"):
                lbl = _clean_text(a.get_text(" ", strip=True))
                href = (a.get("href") or "").strip()
                if not lbl or not href:
                    continue
                rewritten_url, is_ext = _rewrite_panel_url(href, canonical_state_slug, valid_cities)
                current_section["links"].append({
                    "label": lbl,
                    "url": rewritten_url,
                    "external": is_ext,
                })

            more_div = node.find(class_=re.compile(r"^(more|morelink)$"))
            if more_div:
                more_a = more_div.find("a")
                if more_a and more_a.get("href"):
                    m_url, m_ext = _rewrite_panel_url(more_a.get("href"), canonical_state_slug, valid_cities)
                    current_section["more_url"] = m_url
                    current_section["more_external"] = m_ext

    return sections


@lru_cache(maxsize=64)
def _load_cached_panel(canonical_state_slug: str, city_slugs_key: tuple[str, ...]) -> Optional[Dict[str, Any]]:
    entry = STATE_LEFT_PANEL_MAP.get(canonical_state_slug)
    if not entry:
        return None
    display_name, filename = entry
    file_path = LEFT_PANELS_DIR / filename
    if not file_path.exists():
        return None

    html_text = file_path.read_text(encoding="utf-8", errors="ignore")
    sections = _parse_left_panel_html(html_text, canonical_state_slug, set(city_slugs_key))
    return {
        "state": display_name,
        "stateslug": canonical_state_slug,
        "source_file": filename,
        "sections": sections,
    }


def get_left_panel_for_state(
    state_slug: str,
    valid_city_slugs: Optional[Set[str]] = None,
) -> Optional[Dict[str, Any]]:
    """Returns parsed left-panel sections for any supported state slug or alias."""
    canonical = normalize_state_slug(state_slug)
    key_tuple = tuple(sorted(valid_city_slugs)) if valid_city_slugs else ()
    return _load_cached_panel(canonical, key_tuple)
