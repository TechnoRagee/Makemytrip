"""
Non-destructive Enterprise Security Audit & Audit Logging Verification Suite.
Covers Authentication, Authorization/RBAC, API Security, Input Validation,
SQLi, XSS/CRLF Sanitization, CSRF, IDOR/Immutability, Upload/Export, Session Scope,
Rate Limiting, Hash-Chain Audit Integrity, Security Headers, and Security Dashboard APIs.
Does not modify or delete any production transit/hotel records.
"""

import os
import sys
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT_DIR / "backend" / "src"))

from fastapi import Depends
from fastapi.testclient import TestClient

from flight_aggregator.api.app import create_app
from flight_aggregator.api.dependencies import require_admin_role
from flight_aggregator.api.routers.admin_security import _neutralize_csv_cell
from flight_aggregator.core.config import settings
from flight_aggregator.core.db_helper import get_db_connection
from flight_aggregator.core.security import create_access_token, create_admin_access_token
from flight_aggregator.services.audit_service import (
    AuditService,
    _compute_record_hash,
    redact_sensitive,
    sanitize_log_value,
)
from flight_aggregator.services.auth_service import AuthService, validate_password_policy


class _BrowserLikeAdminClient(TestClient):
    """
    Behaves like the real admin frontend (admin.js): on mutating requests that carry the
    admin session cookie it sends a same-origin Origin and the session-bound X-CSRF-Token.
    Headers a test sets explicitly (e.g. a hostile Origin) are never overridden.
    """

    def request(self, method, url, **kwargs):
        if str(method).upper() not in ("GET", "HEAD", "OPTIONS"):
            from flight_aggregator.api.dependencies import CSRF_HEADER_NAME, compute_admin_csrf_token

            headers = dict(kwargs.get("headers") or {})
            present = {k.lower() for k in headers}
            cookies = kwargs.get("cookies")
            session = cookies.get(settings.ADMIN_COOKIE_NAME) if isinstance(cookies, dict) else None
            session = session or self.cookies.get(settings.ADMIN_COOKIE_NAME)
            if session:
                if "origin" not in present and "referer" not in present:
                    headers["Origin"] = str(self.base_url).rstrip("/")
                if CSRF_HEADER_NAME.lower() not in present:
                    headers[CSRF_HEADER_NAME] = compute_admin_csrf_token(session)
            kwargs["headers"] = headers
        return super().request(method, url, **kwargs)


class SecurityAuditVerificationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with get_db_connection("flight_aggregator") as conn:
            cur = conn.cursor()
            cur.execute("SELECT id, username, role, token_version FROM admin_users WHERE is_active = 1 LIMIT 1")
            row = cur.fetchone()
            assert row is not None, "Active admin_users row required for non-destructive security verification"
            cls.admin_id = int(row["id"])
            cls.admin_username = row["username"]
            cls.admin_role = row["role"]
            cls.admin_token_ver = int(row["token_version"])

        cls.admin_token = create_admin_access_token(
            user_id=cls.admin_id,
            username=cls.admin_username,
            role=cls.admin_role,
            token_version=cls.admin_token_ver,
        )
        cls.app = create_app()
        # Add an in-memory test-only superadmin route to verify RBAC enforcement
        @cls.app.get("/api/v1/admin/_test_rbac_superadmin")
        async def _test_superadmin_only(u: dict = Depends(require_admin_role("superadmin"))):
            return {"ok": True}

        cls.client_ctx = _BrowserLikeAdminClient(cls.app, client=("127.0.0.1", 50001))
        cls.client = cls.client_ctx.__enter__()

    @classmethod
    def tearDownClass(cls):
        AuthService.reset_rate_limits_for_testing()
        cls.client_ctx.__exit__(None, None, None)

    def _auth_cookies(self):
        return {settings.ADMIN_COOKIE_NAME: self.admin_token}

    def test_01_authentication_and_brute_force_lockout(self):
        AuthService.reset_rate_limits_for_testing()
        try:
            for _ in range(settings.ADMIN_LOGIN_MAX_ATTEMPTS):
                r = self.client.post(
                    "/api/v1/admin/auth/login",
                    json={"username": "__nonexistent_sec_probe__", "password": "WrongPassword1"},
                )
                self.assertEqual(r.status_code, 401)
            locked = self.client.post(
                "/api/v1/admin/auth/login",
                json={"username": "__nonexistent_sec_probe__", "password": "WrongPassword1"},
            )
            self.assertEqual(locked.status_code, 429)
        finally:
            AuthService.reset_rate_limits_for_testing()

    def test_02_authorization_and_privilege_escalation(self):
        # Unauthenticated admin & security dashboard routes must reject with 401
        for method, url in [
            ("GET", "/api/v1/admin/overview"),
            ("GET", "/api/v1/admin/security/summary"),
            ("GET", "/api/v1/admin/security/logs"),
            ("GET", "/api/v1/admin/security/export"),
            ("GET", "/admin/scheduler-status"),
            ("POST", "/admin/refresh-fares"),
            ("POST", "/api/flight-schedule/sync-live?origin=DEL&destination=BOM"),
        ]:
            r = self.client.request(method, url)
            self.assertEqual(r.status_code, 401, f"{method} {url} unexpectedly returned {r.status_code}")

        # Public API key (exposed in frontend JS) must NEVER access admin or scheduler endpoints
        r_sched = self.client.get("/admin/scheduler-status", headers={"X-API-Key": "dev-api-key-123"})
        self.assertEqual(r_sched.status_code, 401)
        r_ref = self.client.post("/admin/refresh-fares", headers={"X-API-Key": "dev-api-key-123"})
        self.assertEqual(r_ref.status_code, 401)

        # Non-admin JWT scope rejected
        user_jwt = create_access_token({"sub": "regular_user", "scope": "user"})
        r_scope = self.client.get("/api/v1/admin/security/summary", headers={"Authorization": f"Bearer {user_jwt}"})
        self.assertEqual(r_scope.status_code, 401)

        # RBAC role check rejects 'admin' when 'superadmin' required
        r_rbac = self.client.get("/api/v1/admin/_test_rbac_superadmin", cookies=self._auth_cookies())
        self.assertEqual(r_rbac.status_code, 403)

    def test_03_csrf_and_session_validation(self):
        # Cross-origin mutation blocked by CSRF guard
        r_csrf = self.client.post(
            "/api/v1/admin/data/airlines",
            cookies=self._auth_cookies(),
            headers={"Origin": "https://attacker.example"},
            json={"iata_code": "ZZ", "name": "Attacker Air"},
        )
        self.assertEqual(r_csrf.status_code, 403)

        # Revoked/stale token_version rejected
        stale_token = create_admin_access_token(
            user_id=self.admin_id,
            username=self.admin_username,
            role=self.admin_role,
            token_version=self.admin_token_ver + 999,
        )
        r_stale = self.client.get("/api/v1/admin/auth/me", cookies={settings.ADMIN_COOKIE_NAME: stale_token})
        self.assertEqual(r_stale.status_code, 401)

    def test_04_sqli_and_input_validation(self):
        r_sqli = self.client.get(
            "/api/v1/admin/data/airlines",
            params={"search": "' OR 1=1 --", "sort_by": "id; DROP TABLE airlines;--"},
            cookies=self._auth_cookies(),
        )
        self.assertEqual(r_sqli.status_code, 200)
        self.assertEqual(r_sqli.json()["records"], [])

        r_bad_iata = self.client.post(
            "/api/flight-schedule/sync-live?origin=12&destination=BOM",
            cookies=self._auth_cookies(),
        )
        self.assertIn(r_bad_iata.status_code, (400, 422))

    def test_05_upload_security_and_csv_formula_neutralization(self):
        # Disallowed executable upload blocked with 400
        r_exe = self.client.post(
            "/api/v1/admin/upload/airlines",
            cookies=self._auth_cookies(),
            files={"file": ("payload.exe", b"MZ\x90\x00", "application/octet-stream")},
            data={"mode": "append"},
        )
        self.assertEqual(r_exe.status_code, 400)

        # Formula injection neutralization on CSV export helper
        self.assertEqual(_neutralize_csv_cell("=cmd|' /C calc'!A0"), "'=cmd|' /C calc'!A0")
        self.assertEqual(_neutralize_csv_cell("+SUM(A1:A2)"), "'+SUM(A1:A2)")
        self.assertEqual(_neutralize_csv_cell("normal_text"), "normal_text")

    def test_06_idor_and_audit_log_immutability(self):
        # audit_logs must not be manageable via admin CRUD
        for method in ("GET", "PUT", "DELETE"):
            r = self.client.request(
                method,
                "/api/v1/admin/data/audit_logs/1",
                cookies=self._auth_cookies(),
                **({"json": {"action": "TAMPER"}} if method == "PUT" else {}),
            )
            self.assertEqual(r.status_code, 404)

    def test_07_redaction_crlf_sanitization_and_headers(self):
        # Sensitive keys masked & CRLF neutralized
        redacted = redact_sensitive({"password": "MySecret123", "token": "abc", "nested": {"api_key": "xyz", "ok": "line1\r\nFAKE"}})
        self.assertEqual(redacted["password"], "[REDACTED]")
        self.assertEqual(redacted["token"], "[REDACTED]")
        self.assertEqual(redacted["nested"]["api_key"], "[REDACTED]")
        self.assertNotIn("\n", redacted["nested"]["ok"])
        self.assertNotIn("\r", sanitize_log_value("abc\r\ndef"))

        # Malicious X-Correlation-ID replaced with safe UUID4
        r = self.client.get("/health", headers={"X-Correlation-ID": "bad\nid\r\nX-Injected: 1"})
        self.assertEqual(r.status_code, 200)
        self.assertNotIn("\n", r.headers["X-Correlation-ID"])
        self.assertEqual(r.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(r.headers.get("X-Frame-Options"), "SAMEORIGIN")

        r_adm = self.client.get("/admin/login")
        self.assertEqual(r_adm.headers.get("X-Frame-Options"), "DENY")

    def test_08_password_policy(self):
        for weak in ("short", "alllowercase1", "ALLUPPERCASE1", "NoDigitsHere"):
            with self.assertRaises(Exception):
                validate_password_policy(weak)
        validate_password_policy("StrongPass123")

    def test_09_audit_dashboard_and_hash_chain_integrity(self):
        r_sum = self.client.get("/api/v1/admin/security/summary", cookies=self._auth_cookies())
        self.assertEqual(r_sum.status_code, 200)
        data = r_sum.json()["data"]
        self.assertGreater(data["total_events"], 0)
        self.assertTrue(data["integrity"]["verified"], f"Hash chain failed: {data['integrity']}")

        r_logs = self.client.get("/api/v1/admin/security/logs?severity=HIGH&limit=10", cookies=self._auth_cookies())
        self.assertEqual(r_logs.status_code, 200)

        r_exp = self.client.get("/api/v1/admin/security/export?format=csv", cookies=self._auth_cookies())
        self.assertEqual(r_exp.status_code, 200)
        self.assertIn("record_hash", r_exp.text)

        # In-memory tamper-detection proof
        sample_payload = {
            "event_id": "test", "timestamp": "2026-12-08T00:00:00Z", "actor_id": "1",
            "actor_role": "ADMIN", "action": "UPDATE", "module": "TEST",
            "resource_type": "T", "resource_id": "1", "event_category": "ADMIN_ACTIVITY",
            "severity": "LOW", "outcome": "SUCCESS", "request_id": "req",
            "metadata": None, "before_values": None, "after_values": None, "failure_reason": None,
        }
        h1 = _compute_record_hash("0" * 64, sample_payload)
        sample_payload["outcome"] = "BLOCKED"
        h2 = _compute_record_hash("0" * 64, sample_payload)
        self.assertNotEqual(h1, h2)

    def test_10_rate_limiting_and_alerting(self):
        statuses = [
            self.client.get(
                "/api/flight-schedule/autocomplete/airports?q=del",
                headers={"CF-Connecting-IP": "198.51.100.77"},
            ).status_code
            for _ in range(63)
        ]
        self.assertEqual(statuses.count(200), 60)
        self.assertEqual(statuses.count(429), 3)
        # Static assets & admin stay accessible even when that IP is rate-limited
        self.assertEqual(self.client.get("/assets/Logo.png", headers={"CF-Connecting-IP": "198.51.100.77"}).status_code, 200)
        self.assertEqual(self.client.get("/admin/login", headers={"CF-Connecting-IP": "198.51.100.77"}).status_code, 200)

    def test_11_admin_user_management_rbac_and_audit(self):
        # Unauthenticated requests blocked
        self.assertEqual(self.client.get("/api/v1/admin/auth/users").status_code, 401)
        self.assertEqual(
            self.client.post("/api/v1/admin/auth/users", json={"username": "x", "password": "StrongPass1"}).status_code,
            401,
        )

        # Cross-origin CSRF blocked
        r_csrf = self.client.post(
            "/api/v1/admin/auth/users",
            cookies=self._auth_cookies(),
            headers={"Origin": "https://evil.example"},
            json={
                "username": "__sec_temp_editor__",
                "email": "sec.temp.editor@example.com",
                "display_name": "Temp",
                "role": "editor",
                "password": "StrongPass1",
            },
        )
        self.assertEqual(r_csrf.status_code, 403)

        # Weak password or invalid email rejected
        r_weak = self.client.post(
            "/api/v1/admin/auth/users",
            cookies=self._auth_cookies(),
            json={
                "username": "__sec_temp_editor__",
                "email": "sec.temp.editor@example.com",
                "display_name": "Temp",
                "role": "editor",
                "password": "weak",
            },
        )
        self.assertIn(r_weak.status_code, (400, 422))

        r_bad_email = self.client.post(
            "/api/v1/admin/auth/users",
            cookies=self._auth_cookies(),
            json={
                "username": "__sec_temp_editor__",
                "email": "not-an-email",
                "display_name": "Temp",
                "role": "editor",
                "password": "StrongPass1",
            },
        )
        self.assertIn(r_bad_email.status_code, (400, 422))

        # Non-superadmin cannot create superadmin (privilege escalation guard)
        if self.admin_role.lower() != "superadmin":
            r_esc = self.client.post(
                "/api/v1/admin/auth/users",
                cookies=self._auth_cookies(),
                json={
                    "username": "__sec_temp_editor__",
                    "email": "sec.temp.editor@example.com",
                    "display_name": "Temp",
                    "role": "superadmin",
                    "password": "StrongPass1",
                },
            )
            self.assertEqual(r_esc.status_code, 403)

        created_id = None
        try:
            # Create valid editor user with unique email
            r_create = self.client.post(
                "/api/v1/admin/auth/users",
                cookies=self._auth_cookies(),
                json={
                    "username": "__sec_temp_editor__",
                    "email": "Sec.Temp.Editor@Example.com",
                    "display_name": "Temp Editor",
                    "role": "editor",
                    "password": "StrongPass1",
                },
            )
            self.assertEqual(r_create.status_code, 201, r_create.text)
            created_user = r_create.json()["user"]
            created_id = created_user["id"]
            self.assertEqual(created_user["email"], "sec.temp.editor@example.com")
            self.assertNotIn("password_hash", created_user)

            # Duplicate username rejected with 409
            r_dup = self.client.post(
                "/api/v1/admin/auth/users",
                cookies=self._auth_cookies(),
                json={
                    "username": "__sec_temp_editor__",
                    "email": "other.editor@example.com",
                    "display_name": "Temp Editor",
                    "role": "editor",
                    "password": "StrongPass1",
                },
            )
            self.assertEqual(r_dup.status_code, 409)

            # Duplicate email rejected with 409 even for new username
            r_dup_email = self.client.post(
                "/api/v1/admin/auth/users",
                cookies=self._auth_cookies(),
                json={
                    "username": "__sec_temp_editor_2__",
                    "email": "sec.temp.editor@example.com",
                    "display_name": "Temp Editor 2",
                    "role": "editor",
                    "password": "StrongPass1",
                },
            )
            self.assertEqual(r_dup_email.status_code, 409)

            # List users omits password_hash
            r_list = self.client.get("/api/v1/admin/auth/users", cookies=self._auth_cookies())
            self.assertEqual(r_list.status_code, 200)
            users = r_list.json()["users"]
            self.assertTrue(any(u["username"] == "__sec_temp_editor__" for u in users))
            for u in users:
                self.assertNotIn("password_hash", u)

            # Editor cannot access user management endpoints (RBAC 403)
            editor_tok = create_admin_access_token(
                user_id=created_id,
                username="__sec_temp_editor__",
                role="editor",
                token_version=1,
            )
            r_ed = self.client.get("/api/v1/admin/auth/users", cookies={settings.ADMIN_COOKIE_NAME: editor_tok})
            self.assertEqual(r_ed.status_code, 403)

            # Deactivate & reset password bumps token_version -> old editor session rejected (401)
            r_upd = self.client.patch(
                f"/api/v1/admin/auth/users/{created_id}",
                cookies=self._auth_cookies(),
                json={"is_active": False, "role": "viewer"},
            )
            self.assertEqual(r_upd.status_code, 200)
            self.assertFalse(r_upd.json()["user"]["is_active"])

            r_old_tok = self.client.get("/api/v1/admin/auth/me", cookies={settings.ADMIN_COOKIE_NAME: editor_tok})
            self.assertEqual(r_old_tok.status_code, 401)
        finally:
            if created_id is not None:
                with get_db_connection("flight_aggregator") as conn:
                    cur = conn.cursor()
                    cur.execute("DELETE FROM admin_users WHERE id = ? AND username = ?", (created_id, "__sec_temp_editor__"))
                    conn.commit()

    def test_12_admin_duplicate_prevention_all_tables(self):
        from decimal import Decimal
        from flight_aggregator.services.admin_service import AdminService, TABLE_DEFINITIONS

        # 1. Verify single-record duplicate rejection across every populated table
        checked_tables = 0
        with get_db_connection("flight_aggregator") as conn:
            cur = conn.cursor()
            for table_key, meta in TABLE_DEFINITIONS.items():
                pk_col = meta["primary_key"]
                cur.execute(f"SELECT * FROM `{table_key}` LIMIT 1")
                sample = cur.fetchone()
                if not sample:
                    continue
                checked_tables += 1
                payload = {
                    k: (float(v) if isinstance(v, Decimal) else (v.isoformat() if hasattr(v, "isoformat") else v))
                    for k, v in dict(sample).items()
                    if k not in (pk_col, "uuid", "created_at", "updated_at") and v not in (None, "")
                }
                r_dup = self.client.post(
                    f"/api/v1/admin/data/{table_key}",
                    cookies=self._auth_cookies(),
                    json=payload,
                )
                if r_dup.status_code == 200:
                    created_pk = (r_dup.json().get("data") or {}).get(pk_col)
                    if created_pk is not None:
                        with get_db_connection("flight_aggregator") as dconn:
                            dcur = dconn.cursor()
                            dcur.execute(f"DELETE FROM `{table_key}` WHERE `{pk_col}` = ?", (created_pk,))
                            dconn.commit()
                self.assertEqual(
                    r_dup.status_code,
                    409,
                    f"Duplicate insert unexpectedly succeeded on table '{table_key}': {r_dup.status_code} {r_dup.text}",
                )
        self.assertGreaterEqual(checked_tables, 10)

        # 2. Verify bulk CSV append skips duplicates and inserts ONLY new rows cleanly
        existing_op = None
        with get_db_connection("flight_aggregator") as conn:
            cur = conn.cursor()
            cur.execute("SELECT name FROM bus_operators LIMIT 1")
            row = cur.fetchone()
            if row:
                existing_op = row["name"]

        new_op = "__SecDupTestOperator__"
        try:
            csv_lines = ["name,rating,is_active"]
            if existing_op:
                # Upper/whitespace variant of existing operator must be skipped
                csv_lines.append(f"  {existing_op.upper()}  ,4.2,1")
            # Duplicate of the brand-new row inside the same file must also be skipped once inserted
            csv_lines.append(f"{new_op},4.8,1")
            csv_lines.append(f"  {new_op.lower()}  ,4.8,1")
            csv_bytes = "\n".join(csv_lines).encode("utf-8")

            r_imp1 = self.client.post(
                "/api/v1/admin/upload/bus_operators",
                cookies=self._auth_cookies(),
                files={"file": ("dedup_test.csv", csv_bytes, "text/csv")},
                data={"mode": "append"},
            )
            self.assertEqual(r_imp1.status_code, 200, r_imp1.text)
            d1 = r_imp1.json()
            self.assertEqual(d1["inserted"], 1)
            self.assertEqual(d1["skipped_duplicates"], 2 if existing_op else 1)

            # Re-uploading identical CSV skips all rows (0 inserted)
            r_imp2 = self.client.post(
                "/api/v1/admin/upload/bus_operators",
                cookies=self._auth_cookies(),
                files={"file": ("dedup_test.csv", csv_bytes, "text/csv")},
                data={"mode": "append"},
            )
            self.assertEqual(r_imp2.status_code, 200, r_imp2.text)
            d2 = r_imp2.json()
            self.assertEqual(d2["inserted"], 0)
            self.assertEqual(d2["skipped_duplicates"], 3 if existing_op else 2)
        finally:
            with get_db_connection("flight_aggregator") as conn:
                cur = conn.cursor()
                cur.execute("DELETE FROM bus_operators WHERE name = ?", (new_op,))
                conn.commit()

    def test_13_connection_pool_cache_and_perf_bounds(self):
        import time
        from flight_aggregator.core.db_helper import _get_sync_engine

        # 1. Verify SQLAlchemy QueuePool is active on db_helper and reuses pooled connections
        eng = _get_sync_engine()
        self.assertEqual(eng.pool.__class__.__name__, "QueuePool")

        start = time.perf_counter()
        for _ in range(15):
            with get_db_connection("flight_aggregator") as conn:
                cur = conn.cursor()
                cur.execute("SELECT 1 AS ok")
                self.assertEqual(cur.fetchone()["ok"], 1)
        elapsed_ms = (time.perf_counter() - start) * 1000
        self.assertLess(elapsed_ms, 2000.0, f"15 pooled DB round-trips took too long: {elapsed_ms:.1f}ms")

        # 2. Verify cached hotel states endpoint and bounded pagination / input length checks
        r1 = self.client.get("/api/v1/hotels/states")
        self.assertEqual(r1.status_code, 200)
        t0 = time.perf_counter()
        r2 = self.client.get("/api/v1/hotels/states")
        cache_hit_ms = (time.perf_counter() - t0) * 1000
        self.assertEqual(r2.status_code, 200)
        self.assertLess(cache_hit_ms, 250.0, f"Cached /api/v1/hotels/states hit took {cache_hit_ms:.1f}ms")

        # 3. Verify pagination caps and max_length input validation
        self.assertEqual(self.client.get("/api/dtc-bus/routes?limit=999999").status_code, 422)
        self.assertEqual(self.client.get("/api/flight-schedule/autocomplete/airports?q=" + ("A" * 120)).status_code, 422)
        self.assertEqual(self.client.get("/api/v1/hotels/search/autocomplete?q=" + ("B" * 120)).status_code, 422)

    def test_14_phase1_rbac_proxy_csrf_and_token_hardening(self):
        import jwt as pyjwt
        from sqlalchemy.engine import make_url
        from flight_aggregator.core.security import resolve_client_ip, verify_jwt_token

        # 1. Verify RBAC matrix for 'viewer' and 'editor' accounts
        probe_id = None
        try:
            r_create = self.client.post(
                "/api/v1/admin/auth/users",
                cookies=self._auth_cookies(),
                json={
                    "username": "__sec_rbac_probe__",
                    "email": "sec.rbac.probe@example.com",
                    "display_name": "RBAC Probe",
                    "role": "viewer",
                    "password": "StrongPass123",
                },
            )
            self.assertEqual(r_create.status_code, 201, r_create.text)
            probe_id = r_create.json()["user"]["id"]

            viewer_tok = create_admin_access_token(
                user_id=probe_id, username="__sec_rbac_probe__", role="viewer", token_version=1
            )
            viewer_cookies = {settings.ADMIN_COOKIE_NAME: viewer_tok}

            # Viewer can read overview/data/template
            self.assertEqual(self.client.get("/api/v1/admin/overview", cookies=viewer_cookies).status_code, 200)
            self.assertEqual(self.client.get("/api/v1/admin/data/airlines", cookies=viewer_cookies).status_code, 200)
            self.assertEqual(self.client.get("/api/v1/admin/template/airlines", cookies=viewer_cookies).status_code, 200)

            # Viewer must get 403 on all mutations, uploads, exports, security monitoring, and scheduler actions
            self.assertEqual(
                self.client.post("/api/v1/admin/data/airlines", cookies=viewer_cookies, json={"iata_code": "ZZ", "name": "X"}).status_code,
                403,
            )
            self.assertEqual(
                self.client.put("/api/v1/admin/data/airlines/1", cookies=viewer_cookies, json={"name": "X"}).status_code,
                403,
            )
            self.assertEqual(self.client.delete("/api/v1/admin/data/airlines/1", cookies=viewer_cookies).status_code, 403)
            self.assertEqual(
                self.client.post("/api/v1/admin/data/airlines/bulk-delete", cookies=viewer_cookies, json={"ids": [1]}).status_code,
                403,
            )
            self.assertEqual(
                self.client.post(
                    "/api/v1/admin/upload/airlines",
                    cookies=viewer_cookies,
                    files={"file": ("test.csv", b"iata_code,name\nZZ,Test", "text/csv")},
                    data={"mode": "preview"},
                ).status_code,
                403,
            )
            self.assertEqual(self.client.get("/api/v1/admin/export/airlines", cookies=viewer_cookies).status_code, 403)
            self.assertEqual(self.client.get("/api/v1/admin/security/summary", cookies=viewer_cookies).status_code, 403)
            self.assertEqual(self.client.get("/api/v1/admin/security/logs", cookies=viewer_cookies).status_code, 403)
            self.assertEqual(self.client.get("/api/v1/admin/security/export", cookies=viewer_cookies).status_code, 403)
            self.assertEqual(self.client.get("/admin/scheduler-status", cookies=viewer_cookies).status_code, 403)
            self.assertEqual(self.client.post("/admin/refresh-fares", cookies=viewer_cookies).status_code, 403)
            self.assertEqual(
                self.client.post("/api/flight-schedule/sync-live?origin=DEL&destination=BOM", cookies=viewer_cookies).status_code,
                403,
            )

            # Promote to editor -> token_version bumps to 2
            r_ed_upd = self.client.patch(
                f"/api/v1/admin/auth/users/{probe_id}",
                cookies=self._auth_cookies(),
                json={"role": "editor"},
            )
            self.assertEqual(r_ed_upd.status_code, 200)
            editor_tok = create_admin_access_token(
                user_id=probe_id, username="__sec_rbac_probe__", role="editor", token_version=2
            )
            editor_cookies = {settings.ADMIN_COOKIE_NAME: editor_tok}

            # Editor cannot delete, bulk-delete, replace-upload, export, or access security/scheduler
            self.assertEqual(self.client.delete("/api/v1/admin/data/airlines/1", cookies=editor_cookies).status_code, 403)
            self.assertEqual(
                self.client.post("/api/v1/admin/data/airlines/bulk-delete", cookies=editor_cookies, json={"ids": [1]}).status_code,
                403,
            )
            self.assertEqual(
                self.client.post(
                    "/api/v1/admin/upload/airlines",
                    cookies=editor_cookies,
                    files={"file": ("test.csv", b"iata_code,name\nZZ,Test", "text/csv")},
                    data={"mode": "replace"},
                ).status_code,
                403,
            )
            self.assertEqual(self.client.get("/api/v1/admin/export/airlines", cookies=editor_cookies).status_code, 403)
            self.assertEqual(self.client.get("/api/v1/admin/security/summary", cookies=editor_cookies).status_code, 403)
            self.assertEqual(self.client.get("/admin/scheduler-status", cookies=editor_cookies).status_code, 403)
        finally:
            if probe_id is not None:
                with get_db_connection("flight_aggregator") as conn:
                    cur = conn.cursor()
                    cur.execute("DELETE FROM admin_users WHERE id = ? AND username = ?", (probe_id, "__sec_rbac_probe__"))
                    conn.commit()

        # 2. Verify X-Forwarded-For cannot bypass login lockout from an untrusted remote peer
        AuthService.reset_rate_limits_for_testing()
        try:
            ext_client = TestClient(self.app, client=("198.51.100.10", 50002))
            for idx in range(settings.ADMIN_LOGIN_MAX_ATTEMPTS):
                resp = ext_client.post(
                    "/api/v1/admin/auth/login",
                    headers={"X-Forwarded-For": f"203.0.113.{idx + 1}"},
                    json={"username": "__xff_bypass_probe__", "password": "WrongPassword1"},
                )
                self.assertEqual(resp.status_code, 401)
            locked_resp = ext_client.post(
                "/api/v1/admin/auth/login",
                headers={"X-Forwarded-For": "203.0.113.250"},
                json={"username": "__xff_bypass_probe__", "password": "WrongPassword1"},
            )
            self.assertEqual(locked_resp.status_code, 429)
        finally:
            AuthService.reset_rate_limits_for_testing()

        # 3. Verify malformed forwarded IP on trusted proxy falls back safely to peer IP
        class _DummyClient:
            host = "127.0.0.1"

        class _DummyReq:
            client = _DummyClient()
            headers = {"CF-Connecting-IP": "not-an-ip\ninjection"}

        self.assertEqual(resolve_client_ip(_DummyReq()), "127.0.0.1")

        # 4. Verify Sec-Fetch-Site cross-site CSRF rejection
        r_sfs = self.client.post(
            "/api/v1/admin/data/airlines",
            cookies=self._auth_cookies(),
            headers={"Sec-Fetch-Site": "cross-site"},
            json={"iata_code": "ZZ", "name": "CrossSite"},
        )
        self.assertEqual(r_sfs.status_code, 403)

        # 5. Verify exp/iat claims required by verify_jwt_token and DB URL masking hides password
        no_exp_tok = pyjwt.encode({"sub": "x", "scope": "admin"}, settings.SECRET_KEY, algorithm=settings.ALGORITHM)
        with self.assertRaises(Exception):
            verify_jwt_token(no_exp_tok)

        masked = make_url(settings.DATABASE_URL).render_as_string(hide_password=True)
        if settings.MYSQL_PASSWORD:
            self.assertNotIn(f":{settings.MYSQL_PASSWORD}@", masked)

    def test_15_phase2_api_input_url_and_endpoint_security(self):
        from flight_aggregator.core.security import escape_like_wildcards, sanitize_external_url

        # 1. /metrics and /search-history reject anonymous and public API key callers
        for url in ("/metrics", "/search-history"):
            self.assertEqual(self.client.get(url).status_code, 401)
            self.assertEqual(self.client.get(url, headers={"X-API-Key": "dev-api-key-123"}).status_code, 401)
            self.assertEqual(self.client.get(url, cookies=self._auth_cookies()).status_code, 200)

        # 2. Swagger/OpenAPI docs disabled when DEBUG=False
        if not settings.DEBUG:
            for doc_path in ("/docs", "/redoc", "/openapi.json"):
                self.assertEqual(self.client.get(doc_path).status_code, 404)

        # 3. Request body size limit & malformed Content-Length enforcement
        r_big = self.client.post(
            "/api/v1/admin/auth/login",
            headers={"Content-Length": str(2 * 1024 * 1024)},
            content=b"{}",
        )
        self.assertEqual(r_big.status_code, 413)
        r_bad_len = self.client.post(
            "/api/v1/admin/auth/login",
            headers={"Content-Length": "not-an-int"},
            content=b"{}",
        )
        self.assertEqual(r_bad_len.status_code, 400)

        # 4. URL scheme sanitization (blocks javascript:, data:, vbscript:, // redirect tricks)
        self.assertEqual(sanitize_external_url("javascript:alert(1)", default=""), "")
        self.assertEqual(sanitize_external_url("DATA:text/html,<script>", default=""), "")
        self.assertEqual(sanitize_external_url("//evil.example/phish", default=""), "")
        self.assertEqual(
            sanitize_external_url("https://www.google.com/maps/place/Test", allow_relative=False),
            "https://www.google.com/maps/place/Test",
        )
        self.assertEqual(sanitize_external_url("/hotels/goa", allow_relative=True), "/hotels/goa")

        # Reject javascript: URL on admin hotel creation
        r_js_url = self.client.post(
            "/api/v1/admin/data/hotels",
            cookies=self._auth_cookies(),
            json={"name": "__SecUrlProbeHotel__", "city": "Goa", "state": "Goa", "maps_url": "javascript:alert(1)"},
        )
        self.assertEqual(r_js_url.status_code, 400)

        # 5. LIKE wildcard escaping prevents '%' / '_' full-scan wildcard injection
        self.assertEqual(escape_like_wildcards("%_test!"), "!%!_test!!")
        r_wild_hotels = self.client.get("/api/v1/hotels/search/autocomplete?q=" + ("%25" * 4))
        self.assertEqual(r_wild_hotels.status_code, 200)
        self.assertEqual(r_wild_hotels.json().get("cities", []), [])

        r_wild_air = self.client.get("/api/flight-schedule/autocomplete/airports?q=%%%%")
        self.assertEqual(r_wild_air.status_code, 200)
        self.assertEqual(r_wild_air.json(), [])

        # 6. Intracity dataset download validates format safely
        self.assertEqual(self.client.get("/buses/intracity/download/../../etc/passwd").status_code, 404)
        self.assertEqual(self.client.get("/buses/intracity/download/exe").status_code, 400)

    def test_16_phase3_frontend_xss_csp_and_public_token(self):
        from flight_aggregator.core.security import dumps_safe_json_ld

        # 1. JSON-LD serializer escapes </script> breakouts safely while staying valid JSON
        encoded = dumps_safe_json_ld({"name": "</script><img src=x onerror=alert(1)>&test"})
        self.assertNotIn("</script>", encoded)
        self.assertIn("\\u003c/script\\u003e", encoded)

        # 2. Content-Security-Policy and frame-ancestors enforced on public and admin pages
        r_login = self.client.get("/admin/login")
        csp_admin = r_login.headers.get("Content-Security-Policy", "")
        self.assertIn("object-src 'none'", csp_admin)
        self.assertIn("frame-ancestors 'none'", csp_admin)

        r_pub = self.client.get("/flight-schedule/")
        self.assertEqual(r_pub.status_code, 200)
        csp_pub = r_pub.headers.get("Content-Security-Policy", "")
        self.assertIn("frame-ancestors 'self'", csp_pub)

        # 3. Short-lived public-token minting works for web search, blocked on admin/security/metrics
        self.assertEqual(
            self.client.post("/api/v1/public-token", headers={"Sec-Fetch-Site": "cross-site"}).status_code,
            403,
        )
        r_tok = self.client.post("/api/v1/public-token")
        self.assertEqual(r_tok.status_code, 200)
        pub_jwt = r_tok.json().get("access_token")
        self.assertTrue(pub_jwt)

        # Accepted on public authenticated search endpoint
        r_air = self.client.get("/airlines", headers={"Authorization": f"Bearer {pub_jwt}"})
        self.assertEqual(r_air.status_code, 200)

        # Strictly rejected on admin/security/metrics routes
        for priv in ("/api/v1/admin/overview", "/api/v1/admin/security/summary", "/metrics", "/search-history"):
            r_priv = self.client.get(priv, headers={"Authorization": f"Bearer {pub_jwt}"})
            self.assertEqual(r_priv.status_code, 401, f"Public token leaked into {priv}: {r_priv.status_code}")

        # 4. Static frontend JS no longer ships hardcoded dev-api-key-123 or 127.0.0.1:8000
        for rel_path in ("frontend/js/app.js", "frontend/js/flight_search.js", "frontend/city-buses.html"):
            txt = (ROOT_DIR / rel_path).read_text(encoding="utf-8")
            self.assertNotIn("dev-api-key-123", txt, f"Hardcoded API key still present in {rel_path}")
            self.assertNotIn("127.0.0.1:8000", txt, f"Hardcoded localhost URL still present in {rel_path}")

    def test_17_phase4_db_integrity_cache_and_transactions(self):
        import asyncio
        import json
        from flight_aggregator.cache.memory_cache import MemoryCache
        from flight_aggregator.core.database import Base
        from flight_aggregator.core.db_helper import normalize_query_for_mysql
        import flight_aggregator.models  # noqa: F401
        from flight_aggregator.services.admin_service import AdminService

        # 1. Quote-aware SQL placeholder & reserved-word rewriting
        sql_in = "SELECT long FROM tbl WHERE a = ? AND note = 'keep ? and long inside literal'"
        sql_out = normalize_query_for_mysql(sql_in)
        self.assertEqual(
            sql_out,
            "SELECT `long` FROM tbl WHERE a = %s AND note = 'keep ? and long inside literal'",
        )

        # 2. Scoped cache delete_pattern removes matching keys without touching unrelated namespaces
        async def _verify_cache():
            mc = MemoryCache()
            await mc.set("hotels:city:goa", {"ok": True}, ttl_seconds=60)
            await mc.set("hotels:states", {"ok": True}, ttl_seconds=60)
            await mc.set("flights:DEL-BOM", {"ok": True}, ttl_seconds=60)
            removed = await mc.delete_pattern("hotels:*")
            self.assertEqual(removed, 2)
            self.assertIsNone(await mc.get("hotels:city:goa"))
            self.assertIsNotNone(await mc.get("flights:DEL-BOM"))

        asyncio.run(_verify_cache())

        # 3. Bulk delete upper bound enforced (>500 rejected)
        with self.assertRaises(ValueError):
            AdminService.bulk_delete_records("airlines", list(range(501)))

        # 4. Empty or all-failing replace import rolls back cleanly without premature commit
        from unittest.mock import patch

        empty_res = AdminService.import_records("airlines", b"iata_code,name\n", "empty.csv", mode="replace")
        self.assertEqual(empty_res["status"], "empty")

        class _FakeCur:
            def __init__(self):
                self.queries = []

            def execute(self, sql, params=None):
                self.queries.append(sql)

            def fetchall(self):
                return []

            def fetchone(self):
                return None

        class _FakeConn:
            def __init__(self):
                self.cur = _FakeCur()
                self.committed = 0
                self.rolled_back = 0

            def cursor(self):
                return self.cur

            def commit(self):
                self.committed += 1

            def rollback(self):
                self.rolled_back += 1

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc_val, exc_tb):
                return False

        fake_conn = _FakeConn()
        fake_cols = [
            {"name": "id", "is_auto": True, "is_nullable": False, "default": None, "field_type": "number"},
            {"name": "iata_code", "is_auto": False, "is_nullable": False, "default": None, "field_type": "text"},
            {"name": "name", "is_auto": False, "is_nullable": False, "default": None, "field_type": "text"},
            {"name": "logo_url", "is_auto": False, "is_nullable": True, "default": None, "field_type": "text"},
        ]
        bad_json = json.dumps([{"iata_code": "ZZ", "name": "BadURL", "logo_url": "javascript:alert(1)"}]).encode("utf-8")
        with (
            patch("flight_aggregator.services.admin_service.get_db_connection", return_value=fake_conn),
            patch.object(AdminService, "_get_columns_for_table", return_value=fake_cols),
        ):
            with self.assertRaises(ValueError):
                AdminService.import_records("airlines", bad_json, "bad_replace.json", mode="replace")
        self.assertEqual(fake_conn.committed, 0)
        self.assertEqual(fake_conn.rolled_back, 1)

        # 5. ORM metadata covers admin_users & audit_logs alongside core models
        self.assertIn("admin_users", Base.metadata.tables)
        self.assertIn("audit_logs", Base.metadata.tables)

    def test_18_phase5_upload_magic_zipbomb_and_xlsx_formula(self):
        import io
        import zipfile
        import pandas as pd
        from flight_aggregator.core.security import neutralize_spreadsheet_cell, validate_uploaded_file_content
        from flight_aggregator.services.admin_service import AdminService

        # 1. Spoofed executable / non-OOXML / NUL-byte / fake XLS uploads rejected with 400
        for fname, payload in [
            ("evil.csv", b"MZ\x90\x00spoofed_exe"),
            ("nul.csv", b"name,rating\r\nBad\x00Row,4.0"),
            ("fake.xlsx", b"not-a-real-xlsx-zip"),
            ("fake.xls", b"<html><script>alert(1)</script></html>"),
        ]:
            r_bad = self.client.post(
                "/api/v1/admin/upload/bus_operators",
                cookies=self._auth_cookies(),
                files={"file": (fname, payload, "application/octet-stream")},
                data={"mode": "append"},
            )
            self.assertEqual(r_bad.status_code, 400, f"Expected 400 for spoofed {fname}, got {r_bad.status_code}")

        # 2. OOXML ZIP archive with path traversal member rejected
        trav_buf = io.BytesIO()
        with zipfile.ZipFile(trav_buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("[Content_Types].xml", "<Types/>")
            zf.writestr("xl/workbook.xml", "<workbook/>")
            zf.writestr("../../pwned.txt", "bad")
        r_trav = self.client.post(
            "/api/v1/admin/upload/bus_operators",
            cookies=self._auth_cookies(),
            files={"file": ("trav.xlsx", trav_buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            data={"mode": "append"},
        )
        self.assertEqual(r_trav.status_code, 400)

        # 3. Synthetic ZIP bomb rejected via compression ratio / uncompressed size guard
        bomb_buf = io.BytesIO()
        with zipfile.ZipFile(bomb_buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("[Content_Types].xml", "<Types/>")
            zf.writestr("xl/sharedStrings.xml", b"A" * (3 * 1024 * 1024))
        with self.assertRaises(ValueError):
            validate_uploaded_file_content("bomb.xlsx", bomb_buf.getvalue())

        # 4. Spreadsheet formula neutralization covers leading spaces & XLSX DataFrame
        self.assertEqual(neutralize_spreadsheet_cell("  =SUM(A1:A2)"), "'  =SUM(A1:A2)")
        df = pd.DataFrame([{"col": "=1+1", "num": -42, "neg": "-cmd|calc"}])
        safe_df = AdminService._sanitize_export_dataframe(df)
        self.assertEqual(safe_df.loc[0, "col"], "'=1+1")
        self.assertEqual(safe_df.loc[0, "num"], -42)
        self.assertEqual(safe_df.loc[0, "neg"], "'-cmd|calc")

        # 5. Export headers set quoted filename, nosniff, and no-store
        r_exp = self.client.get("/api/v1/admin/export/bus_operators?format=xlsx", cookies=self._auth_cookies())
        self.assertEqual(r_exp.status_code, 200)
        self.assertIn('attachment; filename="bus_operators_export_', r_exp.headers.get("Content-Disposition", ""))
        self.assertEqual(r_exp.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertIn("no-store", r_exp.headers.get("Cache-Control", ""))

    def test_19_phase6_rate_limiting_workers_and_bounds(self):
        import asyncio
        import time
        from unittest.mock import patch
        from flight_aggregator.api.middleware import rate_limit as rl_mod
        from flight_aggregator.services.audit_service import AuditService
        from flight_aggregator.services.refresher_service import FareRefresherService
        from flight_aggregator.workers.async_queue import AsyncIOJobQueue
        from flight_aggregator.schemas.search import FlightSearchRequest
        from datetime import date, timedelta

        # 1. Rotating arbitrary/fake X-API-Key values must NOT bypass per-IP rate limiting
        fake_ip = {"CF-Connecting-IP": "198.51.100.88"}
        statuses = []
        for idx in range(62):
            hdrs = {**fake_ip, "X-API-Key": f"attacker-fake-key-{idx}"}
            resp = self.client.get("/api/flight-schedule/autocomplete/airports?q=del", headers=hdrs)
            statuses.append(resp.status_code)
        self.assertEqual(statuses.count(200), 60, f"Expected 60 OK before IP limit triggers: {statuses}")
        self.assertEqual(statuses.count(429), 2, f"Expected 2 HTTP 429 after 60 hits: {statuses}")

        # 2. Valid X-API-Key hashes identifier instead of storing/exposing raw key
        hashed_id = rl_mod._validate_api_key(settings.valid_api_keys[0])
        self.assertIsNotNone(hashed_id)
        self.assertTrue(hashed_id.startswith("key:"))
        self.assertNotIn(settings.valid_api_keys[0], hashed_id)
        self.assertIsNone(rl_mod._validate_api_key("not-a-configured-key"))

        # 3. Route-scoped stricter limit on /api/v1/public-token (30/min per IP)
        tok_statuses = []
        for _ in range(32):
            resp = self.client.post("/api/v1/public-token", headers={"CF-Connecting-IP": "198.51.100.89"})
            tok_statuses.append(resp.status_code)
        self.assertEqual(tok_statuses.count(200), 30, f"Expected 30 OK on /api/v1/public-token: {tok_statuses}")
        self.assertEqual(tok_statuses.count(429), 2, f"Expected 2 HTTP 429 on /api/v1/public-token: {tok_statuses}")

        # 4. Bounded LRU eviction in RateLimitMiddleware & AuditService._anomaly_windows
        rl_inst = rl_mod.RateLimitMiddleware(self.app)
        now = time.time()
        with patch.object(rl_mod, "_MAX_MEMORY_BUCKETS", 10):
            for i in range(25):
                rl_inst._check_memory_limit(f"ip:198.51.100.{i}", now, now - 60.0, 60)
            self.assertLessEqual(len(rl_inst._history), 10)

        saved_win = dict(AuditService._anomaly_windows)
        saved_cd = dict(AuditService._alert_cooldowns)
        try:
            with patch.object(AuditService, "MAX_MONITOR_BUCKETS", 8), patch.object(AuditService, "log_event", return_value="evt"):
                for i in range(20):
                    AuditService._evaluate_security_alerts(
                        {
                            "action": "RATE_LIMIT_EXCEEDED",
                            "outcome": "BLOCKED",
                            "source_ip": f"203.0.113.{i}",
                        }
                    )
                self.assertLessEqual(len(AuditService._anomaly_windows), 8)
                self.assertLessEqual(len(AuditService._alert_cooldowns), 8)
        finally:
            AuditService._anomaly_windows.clear()
            AuditService._anomaly_windows.update(saved_win)
            AuditService._alert_cooldowns.clear()
            AuditService._alert_cooldowns.update(saved_cd)

        # 5. AsyncIOJobQueue bounded shutdown & FareRefresherService concurrent single-flight guard
        async def _verify_workers():
            q = AsyncIOJobQueue(concurrency=1, max_queue_size=10)
            # Fake a worker startup and verify shutdown cleanly cancels worker tasks
            await q._ensure_workers()
            self.assertTrue(q._workers_started)
            self.assertEqual(len(q._worker_tasks), 1)
            await q.shutdown()
            self.assertFalse(q._workers_started)
            self.assertEqual(len(q._worker_tasks), 0)

            # Verify FareRefresherService rejects overlapping execution deterministically
            FareRefresherService._is_running_cycle = True
            try:
                res_overlap = await FareRefresherService.refresh_all_routes(days_ahead=1)
                self.assertEqual(res_overlap.get("status"), "already_running")
            finally:
                FareRefresherService._is_running_cycle = False

        asyncio.run(_verify_workers())

    def test_20_phase7_docker_infra_and_dependencies(self):
        root_dir = Path(__file__).resolve().parents[2]

        # 1. .dockerignore blocks secrets, logs, sqlite artifacts, and scratch state
        dockerignore = (root_dir / ".dockerignore").read_text(encoding="utf-8")
        for blocked in (".env", "backend/.env", ".git/", "scratch/", "logs/", "*.sqlite*"):
            self.assertIn(blocked, dockerignore)

        # 2. Dockerfile uses non-root user, HEALTHCHECK, MySQL-only runtime, and copies frontend/database
        dockerfile = (root_dir / "backend" / "docker" / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn("USER appuser", dockerfile)
        self.assertIn("HEALTHCHECK", dockerfile)
        self.assertIn("COPY frontend/ /app/frontend/", dockerfile)
        self.assertIn("COPY database/ /app/database/", dockerfile)
        # Runtime folders outside backend/src: side panels, railway images, city-bus downloads
        for folder in ("left-panels", "railway-timetable", "backend/data"):
            self.assertIn(f"COPY {folder}/ /app/{folder}/", dockerfile)
            self.assertTrue((root_dir / folder).is_dir())
        self.assertNotIn("libpq-dev", dockerfile)
        self.assertNotIn("build-essential", dockerfile)
        self.assertNotIn("--reload", dockerfile)

        # 3. docker-compose.yml uses MySQL 8.4, loopback DB/Redis bindings, Redis password, and required env secrets
        compose = (root_dir / "backend" / "docker" / "docker-compose.yml").read_text(encoding="utf-8")
        self.assertIn("image: mysql:8.4", compose)
        self.assertNotIn("postgres", compose.lower())
        self.assertNotIn("asyncpg", compose.lower())
        self.assertNotIn("secure_dev_password", compose)
        self.assertNotIn("dev-api-key-123", compose)
        self.assertIn('127.0.0.1:3306:3306', compose)
        self.assertIn('127.0.0.1:6379:6379', compose)
        self.assertIn("--requirepass", compose)
        self.assertIn("no-new-privileges:true", compose)
        self.assertIn("SCHEDULER_ENABLED: \"false\"", compose)

        # 4. Root and backend requirements.txt are synchronized, upper-bounded, and cover runtime packages
        req_root = (root_dir / "requirements.txt").read_text(encoding="utf-8")
        req_backend = (root_dir / "backend" / "requirements.txt").read_text(encoding="utf-8")
        self.assertEqual(req_root, req_backend)
        for pkg in ("bcrypt", "cryptography", "pandas", "openpyxl", "Jinja2", "python-multipart", "PyJWT"):
            self.assertIn(pkg, req_root)
            self.assertIn("<", req_root.split(pkg, 1)[1].splitlines()[0])

        # 5. Startup scripts & env examples enforce safe defaults
        start_bat = (root_dir / "START_SERVER.bat").read_text(encoding="utf-8")
        self.assertIn("--host 127.0.0.1", start_bat)
        self.assertNotIn("--reload", start_bat)
        fw_bat = (root_dir / "allow_firewall.bat").read_text(encoding="utf-8")
        self.assertIn("profile=private", fw_bat)
        self.assertNotIn("profile=any", fw_bat)
        be_env_ex = (root_dir / "backend" / ".env.example").read_text(encoding="utf-8")
        self.assertIn("SCHEDULER_ENABLED=false", be_env_ex)

    def test_21_phase8_logging_audit_redaction_and_logout_role(self):
        import logging
        from unittest.mock import MagicMock, patch
        from flight_aggregator.core.logging import CorrelationAndRedactionFilter, _sanitize_for_log
        from flight_aggregator.services.audit_service import AuditService
        from flight_aggregator.services.auth_service import AuthService

        # 1. CRLF log-injection & inline secret redaction in app logger + audit failure_reason
        dirty = "Login\r\nFAKE CRITICAL ALERT Bearer secret-jwt-123 api_key=key999 password=MyPass1!"
        cleaned = _sanitize_for_log(dirty)
        self.assertNotIn("\r", cleaned)
        self.assertNotIn("\n", cleaned)
        self.assertNotIn("secret-jwt-123", cleaned)
        self.assertNotIn("key999", cleaned)
        self.assertNotIn("MyPass1!", cleaned)
        self.assertIn("[REDACTED]", cleaned)

        rec = logging.LogRecord("test", logging.INFO, __file__, 1, dirty, (), None)
        self.assertTrue(CorrelationAndRedactionFilter().filter(rec))
        self.assertTrue(hasattr(rec, "correlation_id"))
        self.assertNotIn("\n", rec.msg)
        self.assertNotIn("secret-jwt-123", rec.msg)

        audit_rec = AuditService._build_record(
            action="TEST",
            module="SEC",
            event_category="SECURITY",
            metadata={"api_key": "raw-api-key", "nested": {"token": "jwt-xyz"}},
            failure_reason="Rejected Bearer header_secret_abc",
        )
        self.assertEqual(audit_rec["metadata"]["api_key"], "[REDACTED]")
        self.assertEqual(audit_rec["metadata"]["nested"]["token"], "[REDACTED]")
        self.assertNotIn("header_secret_abc", audit_rec["failure_reason"])

        # 2. AuditService.safe_log_event never swallows silently — logs error via logger
        with (
            patch.object(AuditService, "log_event", side_effect=RuntimeError("DB down")),
            patch("flight_aggregator.services.audit_service.app_logger.error") as mock_err,
        ):
            res = AuditService.safe_log_event(action="PROBE", module="TEST", event_category="SECURITY")
            self.assertIsNone(res)
            self.assertTrue(mock_err.called)

        # 3. Logout audit records actual actor_role and actor_id instead of hardcoded ADMIN
        fake_cur = MagicMock()
        fake_conn = MagicMock()
        fake_conn.__enter__.return_value = fake_conn
        fake_conn.cursor.return_value = fake_cur
        captured = {}

        def _capture_audit(**kwargs):
            captured.update(kwargs)
            return "evt-logout"

        with (
            patch.object(AuthService, "_ensure_schema"),
            patch("flight_aggregator.services.auth_service.get_db_connection", return_value=fake_conn),
            patch("flight_aggregator.services.auth_service.AuditService.log_event", side_effect=_capture_audit),
        ):
            AuthService.invalidate_admin_sessions(
                username="editor_user",
                client_ip="127.0.0.1",
                actor_id=42,
                actor_role="editor",
            )
        self.assertEqual(captured.get("action"), "LOGOUT")
        self.assertEqual(captured.get("actor_role"), "EDITOR")
        self.assertEqual(captured.get("actor_id"), 42)

        # 4. Audit logs endpoints remain strictly read-only (no PUT/PATCH/DELETE allowed)
        r_del = self.client.delete("/api/v1/admin/security/logs", cookies=self._auth_cookies())
        self.assertEqual(r_del.status_code, 405)

        # 5. Correlation ID propagated consistently on HTTP responses
        r_cid = self.client.get("/health", headers={"X-Correlation-ID": "trace-phase8-check.1"})
        self.assertEqual(r_cid.status_code, 200)
        self.assertEqual(r_cid.headers.get("X-Correlation-ID"), "trace-phase8-check.1")


if __name__ == "__main__":
    unittest.main(verbosity=2)
