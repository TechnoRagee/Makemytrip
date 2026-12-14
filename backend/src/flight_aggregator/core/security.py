"""
Security and authentication utilities.
Supports API Key validation and JWT Bearer token generation/verification.
"""

import hmac
import ipaddress
import io
import json
import os
import re
import zipfile
from datetime import datetime, timedelta, timezone
from typing import Optional, Dict, Any
from urllib.parse import urlparse
import bcrypt
import jwt
from fastapi import Request, Security, HTTPException, status
from fastapi.security import APIKeyHeader, HTTPBearer, HTTPAuthorizationCredentials
from starlette.concurrency import run_in_threadpool
from flight_aggregator.core.config import settings
from flight_aggregator.core.logging import logger

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)
bearer_scheme = HTTPBearer(auto_error=False)


def hash_password(plain_password: str) -> str:
    """Hash a plaintext password using bcrypt with a random 12-round salt."""
    if not plain_password:
        raise ValueError("Password cannot be empty")
    salt = bcrypt.gensalt(rounds=12)
    hashed = bcrypt.hashpw(plain_password.encode("utf-8"), salt)
    return hashed.decode("utf-8")


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Timing-safe bcrypt password verification."""
    if not plain_password or not password_hash:
        return False
    try:
        return bcrypt.checkpw(
            plain_password.encode("utf-8"),
            password_hash.encode("utf-8"),
        )
    except Exception:
        return False


def create_access_token(data: Dict[str, Any], expires_delta: Optional[timedelta] = None) -> str:
    """Create a signed JWT access token."""
    to_encode = data.copy()
    now = datetime.now(timezone.utc)
    if expires_delta:
        expire = now + expires_delta
    else:
        expire = now + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    to_encode.update({"exp": expire, "iat": now})
    encoded_jwt = jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM)
    return encoded_jwt


def create_admin_access_token(
    user_id: int,
    username: str,
    role: str,
    token_version: int,
    expires_delta: Optional[timedelta] = None,
) -> str:
    """Create a signed JWT session token scoped specifically for Admin Panel access."""
    delta = expires_delta or timedelta(minutes=settings.ADMIN_SESSION_EXPIRE_MINUTES)
    return create_access_token(
        data={
            "sub": username,
            "uid": user_id,
            "role": role,
            "ver": token_version,
            "scope": "admin",
        },
        expires_delta=delta,
    )


def verify_jwt_token(token: str) -> Dict[str, Any]:
    """Verify and decode JWT token."""
    try:
        payload = jwt.decode(
            token,
            settings.SECRET_KEY,
            algorithms=[settings.ALGORITHM],
            options={"require": ["exp", "iat"]},
        )
        return payload
    except jwt.PyJWTError as e:
        logger.warning(f"JWT verification failed: {e}")
        from flight_aggregator.services.audit_service import AuditService
        AuditService.safe_log_event(
            action="INVALID_TOKEN",
            module="AUTH_SECURITY",
            event_category="SECURITY",
            outcome="BLOCKED",
            severity="MEDIUM",
            failure_reason=f"JWT verification failed: {type(e).__name__}",
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication token",
            headers={"WWW-Authenticate": "Bearer"},
        )


def neutralize_spreadsheet_cell(val: Any) -> Any:
    """Prefix leading formula characters (=, +, -, @, tab, CR) so CSV/XLSX opens safely."""
    if val is None or not isinstance(val, str):
        return val
    stripped_leading = val.lstrip(" \t\r\n")
    if val.startswith(("=", "+", "-", "@", "\t", "\r")) or stripped_leading.startswith(("=", "+", "-", "@")):
        return "'" + val
    return val


def sanitize_download_filename(filename: str, fallback: str = "download.bin") -> str:
    """Restrict download filenames to safe ASCII basename characters to prevent header injection."""
    base = os.path.basename((filename or "").strip())
    clean = re.sub(r"[^A-Za-z0-9._-]", "_", base)
    return clean or fallback


def validate_uploaded_file_content(
    filename: str,
    content: bytes,
    *,
    max_zip_entries: int = 500,
    max_uncompressed_bytes: int = 100 * 1024 * 1024,
    max_compression_ratio: int = 100,
) -> str:
    """
    Validate uploaded file magic bytes, OOXML archive structure, ZIP-bomb bounds,
    and text encoding safety. Raises ValueError on spoofed or dangerous payloads.
    """
    safe_name = sanitize_download_filename(filename, fallback="uploaded_data")
    ext = os.path.splitext(safe_name.lower())[1]
    if not content:
        raise ValueError("Uploaded file is empty.")

    # Block common executable / script headers regardless of extension
    binary_exec_prefixes = (b"MZ", b"\x7fELF", b"\xca\xfe\xba\xbe", b"\xfe\xed\xfa\xce", b"#!")
    if content.startswith(binary_exec_prefixes):
        raise ValueError(f"Executable or script payload blocked for file '{safe_name}'.")

    if ext in (".xlsx", ".docx"):
        if not (content.startswith(b"PK\x03\x04") or content.startswith(b"PK\x05\x06")):
            raise ValueError(f"Invalid {ext} signature: file is not a valid OOXML ZIP archive.")
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as zf:
                infos = zf.infolist()
                if len(infos) == 0 or len(infos) > max_zip_entries:
                    raise ValueError(f"Archive entry count ({len(infos)}) exceeds safe limits.")
                total_uncompressed = 0
                names = set()
                for info in infos:
                    if ".." in info.filename.split("/") or info.filename.startswith(("/", "\\")):
                        raise ValueError("Archive contains unsafe path traversal entry.")
                    names.add(info.filename)
                    total_uncompressed += max(0, int(info.file_size))
                    if total_uncompressed > max_uncompressed_bytes:
                        raise ValueError("Archive uncompressed size exceeds 100 MB safety limit (possible ZIP bomb).")
                    if info.compress_size > 0 and (info.file_size / info.compress_size) > max_compression_ratio and info.file_size > 1024 * 1024:
                        raise ValueError("Archive compression ratio exceeds safe threshold (possible ZIP bomb).")
                if "[Content_Types].xml" not in names:
                    raise ValueError(f"Invalid {ext} archive structure: missing [Content_Types].xml.")
                expected_prefix = "xl/" if ext == ".xlsx" else "word/"
                if not any(n.startswith(expected_prefix) for n in names):
                    raise ValueError(f"Invalid {ext} archive content: missing '{expected_prefix}' folder.")
        except zipfile.BadZipFile as exc:
            raise ValueError(f"Corrupted OOXML archive '{safe_name}'.") from exc
    elif ext == ".xls":
        ole2_sig = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
        if not content.startswith(ole2_sig):
            raise ValueError("Invalid .xls signature: expected OLE2 compound document header.")
    elif ext in (".csv", ".tsv", ".txt", ".json"):
        if content.startswith((b"PK\x03\x04", b"\xd0\xcf\x11\xe0", b"%PDF-")):
            raise ValueError(f"Binary container payload disallowed for text format '{ext}'.")
        if b"\x00" in content:
            raise ValueError(f"NUL bytes detected in text upload '{safe_name}'.")
        try:
            decoded = content.decode("utf-8")
        except UnicodeDecodeError:
            decoded = content.decode("cp1252", errors="strict")
        if ext == ".json":
            try:
                json.loads(decoded)
            except Exception as exc:
                raise ValueError("Uploaded JSON file is not valid JSON.") from exc
    else:
        raise ValueError(f"Unsupported upload extension '{ext}'.")

    return safe_name


def dumps_safe_json_ld(payload: Any) -> str:
    """Serialize JSON-LD safely for <script> embedding, preventing </script> breakout XSS."""
    raw = json.dumps(payload, indent=2, ensure_ascii=False)
    return raw.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def escape_like_wildcards(term: Optional[str], escape_char: str = "!") -> str:
    """Escape LIKE wildcard characters (%, _) so user search terms match literally."""
    clean = (term or "").strip()
    if not clean:
        return ""
    return (
        clean.replace(escape_char, escape_char + escape_char)
        .replace("%", f"{escape_char}%")
        .replace("_", f"{escape_char}_")
    )


def sanitize_external_url(
    raw_url: Optional[str],
    *,
    allow_relative: bool = True,
    default: str = "",
) -> str:
    """Allow only http(s) URLs or safe relative paths; reject javascript:, data:, vbscript:, and // redirects."""
    if raw_url is None:
        return default
    cleaned = re.sub(r"[\x00-\x1f\x7f]", "", str(raw_url)).strip()
    if not cleaned or cleaned.lower() in ("nan", "none", "null"):
        return default
    if cleaned.startswith("//"):
        return default
    parsed = urlparse(cleaned)
    scheme = (parsed.scheme or "").lower()
    if scheme:
        if scheme not in ("http", "https") or not parsed.netloc:
            return default
        return cleaned
    if not allow_relative:
        return default
    # Disallow hidden scheme prefixes like 'javascript:...' before first '/'
    first_seg = cleaned.split("/", 1)[0]
    if ":" in first_seg:
        return default
    return cleaned


def resolve_client_ip(request: Request) -> str:
    """
    Resolve client IP safely. Only honors CF-Connecting-IP / X-Forwarded-For when
    the immediate TCP peer matches settings.TRUSTED_PROXY_IPS and the forwarded value
    parses as a valid IPv4/IPv6 address.
    """
    peer_ip = request.client.host if request.client else "unknown"
    if peer_ip == "localhost":
        peer_ip = "127.0.0.1"

    trusted: set[str] = set()
    for entry in settings.trusted_proxy_ips:
        try:
            trusted.add(str(ipaddress.ip_address(entry)))
        except ValueError:
            continue

    normalized_peer = peer_ip
    try:
        normalized_peer = str(ipaddress.ip_address(peer_ip))
    except ValueError:
        pass

    if normalized_peer in trusted:
        for raw_candidate in (
            request.headers.get("CF-Connecting-IP"),
            (request.headers.get("X-Forwarded-For") or "").split(",")[0],
        ):
            candidate = (raw_candidate or "").strip()
            if candidate:
                try:
                    return str(ipaddress.ip_address(candidate))
                except ValueError:
                    logger.warning(f"Rejected malformed forwarded client IP header from proxy {normalized_peer}")
                    return normalized_peer
    return normalized_peer


def verify_admin_jwt_token(token: str) -> Dict[str, Any]:
    """Verify an admin JWT token and require explicit admin scope."""
    payload = verify_jwt_token(token)
    if payload.get("scope") != "admin" or not payload.get("sub"):
        from flight_aggregator.services.audit_service import AuditService
        AuditService.safe_log_event(
            action="INVALID_TOKEN_SCOPE",
            module="AUTH_SECURITY",
            event_category="SECURITY",
            outcome="BLOCKED",
            severity="HIGH",
            actor_username=str(payload.get("sub") or ""),
            failure_reason="Non-admin token attempted admin access",
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid admin session scope",
        )
    return payload


async def get_api_key_or_token(
    api_key: Optional[str] = Security(api_key_header),
    bearer: Optional[HTTPAuthorizationCredentials] = Security(bearer_scheme),
) -> Dict[str, Any]:
    """
    Authenticate request via X-API-Key header OR Bearer JWT token.
    API keys are strictly non-admin read/search credentials.
    """
    # 1. Check API Key (constant-time comparison)
    if api_key:
        if any(hmac.compare_digest(api_key, k) for k in settings.valid_api_keys):
            masked = f"{api_key[:4]}***" if len(api_key) > 4 else "***"
            return {"type": "api_key", "identity": masked, "is_admin": False}
        else:
            from flight_aggregator.services.audit_service import AuditService
            await run_in_threadpool(
                AuditService.safe_log_event,
                action="INVALID_API_KEY",
                module="API_AUTH",
                event_category="SECURITY",
                outcome="BLOCKED",
                severity="MEDIUM",
                failure_reason="Invalid X-API-Key header rejected",
            )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid API Key provided in X-API-Key header",
            )

    # 2. Check Bearer Token
    if bearer and bearer.credentials:
        # Rejected tokens are audited via blocking pymysql: verify in a worker thread.
        payload = await run_in_threadpool(verify_jwt_token, bearer.credentials)
        return {
            "type": "jwt",
            "identity": payload.get("sub", "user"),
            "is_admin": payload.get("scope") == "admin",
            "payload": payload,
        }

    # 3. Neither provided
    from flight_aggregator.services.audit_service import AuditService
    await run_in_threadpool(
        AuditService.safe_log_event,
        action="UNAUTHORIZED_ACCESS",
        module="API_AUTH",
        event_category="SECURITY",
        outcome="BLOCKED",
        severity="LOW",
        failure_reason="Missing X-API-Key header or Bearer token",
    )
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Authentication required. Provide X-API-Key header or Bearer token.",
        headers={"WWW-Authenticate": "Bearer, ApiKey"},
    )
