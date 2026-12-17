"""
Admin user email creation, username-or-email sign-in, forgot password, and
single-use hashed password reset token verification against isolated *_test schema.
"""

import importlib.util
import re
import secrets
import socketserver
import threading
import time
from email import message_from_bytes
from pathlib import Path

import pytest

import flight_aggregator.services.password_reset_service as prs
from flight_aggregator.core.config import settings
from flight_aggregator.core.db_helper import get_db_connection
from flight_aggregator.core.security import hash_password, verify_password
from flight_aggregator.services.auth_service import AuthService
from flight_aggregator.services.password_reset_service import INVALID_LINK, PasswordResetService as P

API = "/api/v1/admin/auth"
OLD, NEW = "Old-Passw0rd-x", "New-Passw0rd-y"
ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def _setup(monkeypatch):
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", False)
    for name in ("SMTP_HOST", "SMTP_FROM", "SMTP_USER", "SMTP_PASSWORD"):
        monkeypatch.setattr(settings, name, "")
    P._requests.clear()
    AuthService.reset_rate_limits_for_testing()


def _row(username):
    with get_db_connection() as conn:
        return dict(conn.execute("SELECT * FROM admin_users WHERE username = ?", (username,)).fetchone())


def _token_row_by_hash(token_hash):
    with get_db_connection() as conn:
        row = conn.execute("SELECT * FROM admin_password_reset_tokens WHERE token_hash = ?", (token_hash,)).fetchone()
        return dict(row) if row else None


@pytest.fixture
def account(init_test_database):
    assert settings.MYSQL_DATABASE.endswith("_test")
    AuthService.ensure_admin_users_table()
    P.ensure_reset_tokens_table()
    suffix = secrets.token_hex(4)
    name = f"pytest-reset-{suffix}"
    email = f"owner.{suffix}@example.com"
    with get_db_connection() as conn:
        conn.execute(
            "INSERT INTO admin_users (username, email, display_name, password_hash, role, is_active, token_version) "
            "VALUES (?, ?, 'T', ?, 'editor', 1, 1)",
            (name, email, hash_password(OLD)),
        )
        conn.commit()
    yield name, email
    with get_db_connection() as conn:
        conn.execute("DELETE FROM admin_users WHERE username = ?", (name,))
        conn.commit()


@pytest.fixture
def mailbox(monkeypatch):
    """Minimal SMTP server on localhost capturing dispatched emails."""
    received = []

    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            say = lambda text: self.wfile.write(text.encode() + b"\r\n")
            say("220 test")
            while line := self.rfile.readline():
                word = line[:4].upper()
                if word == b"DATA":
                    say("354 go")
                    body = b""
                    while (line := self.rfile.readline()) != b".\r\n":
                        body += line
                    received.append(message_from_bytes(body))
                    say("250 ok")
                elif word == b"QUIT":
                    return say("221 bye")
                else:
                    say("250 ok")

    with socketserver.ThreadingTCPServer(("127.0.0.1", 0), Handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        for key, value in {
            "SMTP_HOST": "127.0.0.1",
            "SMTP_PORT": server.server_address[1],
            "SMTP_SECURITY": "none",
            "SMTP_FROM": "admin@example.com",
            "SITE_BASE_URL": "https://site.example/",
        }.items():
            monkeypatch.setattr(settings, key, value)
        yield received
        server.shutdown()


async def _login(client, identifier, password):
    return (await client.post(f"{API}/login", json={"username": identifier, "password": password})).status_code


async def _forgot(client, email, **kw):
    return await client.post(f"{API}/forgot-password", json={"email": email}, **kw)


async def _reset(client, token, password=NEW):
    return await client.post(f"{API}/reset-password", json={"token": token, "new_password": password})


# --------------------------------------------------------------------------- #
async def test_login_with_username_or_email(client, account):
    username, email = account
    # Login via username works
    assert await _login(client, username, OLD) == 200
    client.cookies.clear()
    # Login via mixed-case registered email works
    assert await _login(client, email.upper(), OLD) == 200
    client.cookies.clear()
    # Legacy admin with email=NULL still works safely via username
    legacy_name = f"legacy-{secrets.token_hex(3)}"
    with get_db_connection() as conn:
        conn.execute(
            "INSERT INTO admin_users (username, email, display_name, password_hash, role, is_active, token_version) "
            "VALUES (?, NULL, 'Legacy', ?, 'admin', 1, 1)",
            (legacy_name, hash_password(OLD)),
        )
        conn.commit()
    try:
        assert await _login(client, legacy_name, OLD) == 200
    finally:
        with get_db_connection() as conn:
            conn.execute("DELETE FROM admin_users WHERE username = ?", (legacy_name,))
            conn.commit()


async def test_whole_flow_by_registered_email_and_hashed_token(client, account, mailbox):
    username, email = account
    assert await _login(client, email, OLD) == 200
    client.cookies.clear()
    version = _row(username)["token_version"]

    res = await _forgot(client, email.upper(), headers={"Host": "evil.example"})
    assert res.status_code == 200 and "password reset link has been sent" in res.json()["message"]

    (mail,) = mailbox
    assert mail["To"] == email and mail["From"] == "admin@example.com"
    body = mail.get_payload(decode=True).decode()
    assert OLD not in body and "password_hash" not in body
    link = re.search(r"https://\S+", body).group(0)
    assert link.startswith("https://site.example/admin/reset-password#") and "evil" not in body
    token = link.split("#")[1]
    assert token not in res.text

    # DB stores ONLY SHA-256 hash of token, never raw token
    with get_db_connection() as conn:
        assert conn.execute("SELECT COUNT(*) AS cnt FROM admin_password_reset_tokens WHERE token_hash = ?", (token,)).fetchone()["cnt"] == 0
    stored = _token_row_by_hash(P.hash_token(token))
    assert stored is not None and stored["used_at"] is None

    done = await _reset(client, token)
    assert done.status_code == 200 and done.json()["message"].startswith("Your password has been changed")
    assert _token_row_by_hash(P.hash_token(token))["used_at"] is not None

    # Old password fails, new password works via username or email, prior sessions revoked
    assert await _login(client, email, OLD) == 401
    assert await _login(client, username, NEW) == 200
    client.cookies.clear()
    assert await _login(client, email, NEW) == 200
    assert _row(username)["token_version"] == version + 1
    assert AuthService.get_active_admin(username, version) is None

    # Re-using the same token is blocked
    client.cookies.clear()
    again = await _reset(client, token, "Another-Passw0rd")
    assert again.status_code == 400 and again.json()["detail"] == INVALID_LINK


async def test_answer_does_not_reveal_registered_emails(client, account, mailbox):
    _, email = account
    answers = [await _forgot(client, addr) for addr in (email, "unknown-admin@example.com", "another.missing@corp.org")]
    assert {a.status_code for a in answers} == {200} and len({a.text for a in answers}) == 1
    assert len(mailbox) == 1


async def test_without_smtp_configured_response_is_still_generic(client, account):
    _, email = account
    r1 = await _forgot(client, email)
    r2 = await _forgot(client, "nonexistent@example.com")
    assert r1.status_code == 200 and r2.status_code == 200
    assert r1.text == r2.text


async def test_mail_server_failure_is_audited_not_exposed(client, account, mailbox, monkeypatch):
    username, email = account
    uid = str(_row(username)["id"])
    monkeypatch.setattr(settings, "SMTP_PORT", 1)
    assert (await _forgot(client, email)).status_code == 200
    with get_db_connection() as conn:
        event = conn.execute(
            "SELECT outcome, failure_reason FROM audit_logs "
            "WHERE action = 'PASSWORD_RESET_REQUESTED' AND resource_id = ? ORDER BY id DESC LIMIT 1",
            (uid,),
        ).fetchone()
    assert event["outcome"] == "FAILURE" and event["failure_reason"].startswith("email_failed")


async def test_tokens_expire_and_honor_deactivation(client, account, monkeypatch):
    username, email = account
    token = P.create_token_for_email(email)
    assert token is not None
    real = time.time
    monkeypatch.setattr(prs.time, "time", lambda: real() + settings.ADMIN_RESET_EXPIRE_MINUTES * 60 + 5)
    assert (await _reset(client, token)).status_code == 400
    monkeypatch.setattr(prs.time, "time", real)

    # Active reset token becomes unusable once account is deactivated
    token2 = P.create_token_for_email(email)
    with get_db_connection() as conn:
        conn.execute("UPDATE admin_users SET is_active = 0 WHERE username = ?", (username,))
        conn.commit()
    assert (await _reset(client, token2)).status_code == 400
    assert P.create_token_for_email(email) is None
    assert verify_password(OLD, _row(username)["password_hash"])


async def test_forged_and_malformed_tokens_are_refused(client, account):
    username, _ = account
    for token in ("x", "short", "a" * 64, "not-a-valid-reset-token-1234567890", "' OR 1=1 -- " + "x" * 20):
        res = await _reset(client, token)
        assert res.status_code == 400 and res.json()["detail"] == INVALID_LINK, token
    assert verify_password(OLD, _row(username)["password_hash"])


async def test_weak_password_is_refused_and_token_remains_single_use_valid(client, account):
    _, email = account
    token = P.create_token_for_email(email)
    for weak in ("alllowercase1", "NOLOWER123", "NoDigitsHere"):
        assert (await _reset(client, token, weak)).status_code == 400
    assert (await _reset(client, token, "short")).status_code == 422
    assert (await _reset(client, token)).status_code == 200
    assert (await _reset(client, token, "Second-Use-123")).status_code == 400


def test_two_simultaneous_uses_change_the_password_once(account):
    username, email = account
    token, results = P.create_token_for_email(email), []

    def use(password):
        try:
            P.reset_password(token, password, "127.0.0.1")
            results.append(password)
        except Exception as exc:
            results.append(getattr(exc, "status_code", 500))

    threads = [threading.Thread(target=use, args=(f"Passw0rd-number-{i}",)) for i in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    winners = [r for r in results if isinstance(r, str)]
    assert len(winners) == 1 and results.count(400) == 3 and verify_password(winners[0], _row(username)["password_hash"])


async def test_reset_requests_are_rate_limited_alike_for_known_and_unknown_emails(client, account):
    _, email = account
    for addr in (email, "nobody@example.com"):
        assert [(await _forgot(client, addr)).status_code for _ in range(4)] == [200, 200, 200, 429]
    assert [(await _forgot(client, f"user{i}@example.com")).status_code for i in range(5)] == [200, 200, 200, 200, 429]


async def test_cross_site_requests_are_refused(client, account):
    username, email = account
    headers = {"Origin": "https://evil.example", "Sec-Fetch-Site": "cross-site"}
    assert (await _forgot(client, email, headers=headers)).status_code == 403
    res = await client.post(
        f"{API}/reset-password",
        json={"token": P.create_token_for_email(email), "new_password": NEW},
        headers=headers,
    )
    assert res.status_code == 403 and verify_password(OLD, _row(username)["password_hash"])


def test_command_prints_a_working_link(account, capsys, monkeypatch):
    username, email = account
    spec = importlib.util.spec_from_file_location("reset_cmd", ROOT / "backend" / "scripts" / "reset_admin_password.py")
    command = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(command)
    monkeypatch.setattr(settings, "SITE_BASE_URL", "https://site.example")
    assert command.main(["--username", email]) == 0
    token = re.search(r"https://site\.example/admin/reset-password#(\S+)", capsys.readouterr().out).group(1)
    P.reset_password(token, NEW, "127.0.0.1")
    assert verify_password(NEW, _row(username)["password_hash"])
    assert command.main(["--username", "no-such-user"]) == 1


async def test_page_offers_forgot_and_keeps_token_in_fragment(client):
    login = await client.get("/admin/login")
    assert login.status_code == 200
    assert "Forgot password?" in login.text
    assert "User ID or Email" in login.text
    assert 'id="forgotEmailInput"' in login.text

    page = await client.get("/admin/reset-password")
    assert page.status_code == 200 and 'id="resetForm"' in page.text
    assert "no-store" in page.headers["cache-control"] and page.headers["referrer-policy"] == "same-origin"
    assert "history.replaceState" in page.text
