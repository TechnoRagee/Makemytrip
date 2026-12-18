"""
HTTP caching policy for the public website: Cache-Control headers plus ETag / 304 revalidation.

Policy (GET/HEAD, successful responses only):
  - versioned static files (?v=...)          public, 1 year, immutable (a new version = a new URL)
  - other static files (images, fonts, data)  public, HTTP_CACHE_STATIC_MAX_AGE (1 day)
  - unversioned JS / CSS                      public, HTTP_CACHE_SCRIPT_MAX_AGE (5 min), must-revalidate
  - HTML pages                                public, HTTP_CACHE_HTML_MAX_AGE (5 min) fresh, then kept
                                              HTTP_CACHE_HTML_STALE_SECONDS (1 year) via
                                              stale-while-revalidate: shown instantly from cache while
                                              the browser fetches the latest page in the background
  - sitemaps / robots.txt                     public, HTTP_CACHE_FEED_MAX_AGE (1 hour)
  - public reference lookups (autocomplete,
    timetables, hotel directory JSON)         public, HTTP_CACHE_PUBLIC_API_MAX_AGE (5 min)
  - everything else (search/fare APIs, health, anything with Authorization or Set-Cookie,
    errors, non-GET)                          no-store
Admin paths are handled by the caller (always no-store).

HTML, XML and JSON responses that are cacheable get a weak ETag computed from the body, and a
matching If-None-Match is answered with 304 Not Modified (no body), so revalidation is cheap.
Weak ETags are used because GZip compression is applied after this layer.
"""
from __future__ import annotations

import hashlib
from typing import Optional

from starlette.requests import Request
from starlette.responses import Response

from flight_aggregator.core.config import settings

STATIC_PREFIXES = ("/js/", "/css/", "/assets/", "/img/", "/railway-timetable/img/", "/data/")
STATIC_EXTENSIONS = (".js", ".css", ".png", ".jpg", ".jpeg", ".webp", ".avif", ".gif", ".svg", ".ico",
                     ".woff", ".woff2", ".ttf", ".otf", ".json", ".csv", ".webmanifest")
SCRIPT_EXTENSIONS = (".js", ".css")
PUBLIC_API_PREFIXES = (
    "/api/city-bus/",
    "/api/dtc-bus/",
    "/api/railway-timetable/",
    "/api/flight-schedule/",
    "/api/v1/hotels/",
)
ETAG_MAX_BODY_BYTES = 5 * 1024 * 1024
NO_STORE = "no-store"


def _content_type(response: Response) -> str:
    return (response.headers.get("content-type") or "").split(";")[0].strip().lower()


def _is_static(path: str, ctype: str) -> bool:
    if ctype == "text/html":
        return False
    return path.startswith(STATIC_PREFIXES) or path.lower().endswith(STATIC_EXTENSIONS) or path in ("/favicon.ico", "/favicon.png", "/logo.png")


def _static_policy(request: Request, path: str) -> str:
    if request.query_params.get("v"):
        return f"public, max-age={settings.HTTP_CACHE_VERSIONED_MAX_AGE}, immutable"
    if path.lower().endswith(SCRIPT_EXTENSIONS):
        return f"public, max-age={settings.HTTP_CACHE_SCRIPT_MAX_AGE}, must-revalidate"
    return f"public, max-age={settings.HTTP_CACHE_STATIC_MAX_AGE}"


def cache_control_for(request: Request, response: Response) -> Optional[str]:
    """The Cache-Control value for a public (non-admin) response, or None to leave it untouched."""
    if "cache-control" in response.headers:
        return None  # the route chose its own policy
    if not settings.HTTP_CACHE_ENABLED:
        return "no-cache, no-store, must-revalidate"
    if request.method not in ("GET", "HEAD"):
        return NO_STORE
    status = response.status_code
    path = request.url.path
    if status == 304:
        # Static files answer conditional requests themselves; repeat their policy on the 304.
        return _static_policy(request, path) if _is_static(path, "") else None
    if status in (301, 308):
        return f"public, max-age={settings.HTTP_CACHE_REDIRECT_MAX_AGE}"
    if status not in (200, 203):
        return NO_STORE  # never cache errors or temporary redirects
    if "set-cookie" in response.headers or request.headers.get("authorization"):
        return f"private, {NO_STORE}"

    ctype = _content_type(response)
    if _is_static(path, ctype):
        return _static_policy(request, path)
    if ctype == "text/html":
        # Not must-revalidate: that would forbid serving the stored copy while refreshing.
        return (f"public, max-age={settings.HTTP_CACHE_HTML_MAX_AGE}, "
                f"stale-while-revalidate={settings.HTTP_CACHE_HTML_STALE_SECONDS}")
    if path == "/robots.txt" or path.endswith(".xml") or ctype in ("application/xml", "text/xml"):
        return f"public, max-age={settings.HTTP_CACHE_FEED_MAX_AGE}"
    if path.startswith(PUBLIC_API_PREFIXES) and ctype == "application/json":
        return f"public, max-age={settings.HTTP_CACHE_PUBLIC_API_MAX_AGE}"
    return NO_STORE


def _etag_matches(if_none_match: Optional[str], etag: str) -> bool:
    if not if_none_match:
        return False
    if if_none_match.strip() == "*":
        return True
    bare = etag[2:] if etag.startswith("W/") else etag
    for candidate in if_none_match.split(","):
        c = candidate.strip()
        if (c[2:] if c.startswith("W/") else c) == bare:
            return True
    return False


def _merge_vary(existing_header: str | None) -> str:
    """Merge Accept-Encoding into an existing Vary header without clobbering Vary: Origin."""
    parts = [v.strip() for v in (existing_header or "").split(",") if v.strip()]
    if not any(v.lower() == "accept-encoding" for v in parts):
        parts.append("Accept-Encoding")
    return ", ".join(parts)


async def _chain_stream(prefix_chunks: list[bytes], iterator):
    for chunk in prefix_chunks:
        yield chunk
    async for chunk in iterator:
        yield chunk


def _not_modified(etag: str, cache_control: str, response: Response) -> Response:
    headers = {"etag": etag, "cache-control": cache_control, "vary": _merge_vary(response.headers.get("vary"))}
    if "last-modified" in response.headers:
        headers["last-modified"] = response.headers["last-modified"]
    return Response(status_code=304, headers=headers)


async def apply_http_cache(request: Request, response: Response) -> Response:
    """Set Cache-Control on a public response and answer conditional requests with 304."""
    policy = cache_control_for(request, response)
    if policy is None:
        return response
    response.headers["cache-control"] = policy
    if not policy.startswith("public") or response.status_code == 304:
        return response
    response.headers["vary"] = _merge_vary(response.headers.get("vary"))

    # Revalidation: reuse an existing validator (files) or compute one from the body.
    existing = response.headers.get("etag")
    if existing:
        if _etag_matches(request.headers.get("if-none-match"), existing):
            return _not_modified(existing, policy, response)
        return response
    if _content_type(response) not in ("text/html", "application/xml", "text/xml", "application/json", "text/plain"):
        return response
    try:
        declared = int(response.headers.get("content-length") or 0)
    except ValueError:
        declared = 0
    if declared > ETAG_MAX_BODY_BYTES:
        return response

    body = getattr(response, "body", None)
    if body is None:  # streaming response from the middleware chain: collect up to ETAG_MAX_BODY_BYTES
        from starlette.responses import StreamingResponse
        chunks: list[bytes] = []
        total_bytes = 0
        async for chunk in response.body_iterator:
            b = chunk if isinstance(chunk, bytes) else chunk.encode(response.charset or "utf-8")
            chunks.append(b)
            total_bytes += len(b)
            if total_bytes > ETAG_MAX_BODY_BYTES:
                headers = {k: v for k, v in response.headers.items() if k.lower() != "content-length"}
                return StreamingResponse(
                    _chain_stream(chunks, response.body_iterator),
                    status_code=response.status_code,
                    headers=headers,
                    media_type=response.media_type,
                )
        body = b"".join(chunks)
        headers = {k: v for k, v in response.headers.items() if k.lower() != "content-length"}
        response = Response(content=body, status_code=response.status_code, headers=headers)

    etag = 'W/"' + hashlib.sha256(body).hexdigest()[:32] + '"'
    if _etag_matches(request.headers.get("if-none-match"), etag):
        return _not_modified(etag, policy, response)
    response.headers["etag"] = etag
    return response
