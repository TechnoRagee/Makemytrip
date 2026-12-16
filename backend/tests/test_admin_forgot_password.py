"""Forgotten admin password: request, email, one-time link, new password. Test schema and a local mail server only."""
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
    for name in ("SMTP_HOST", "SMTP_FROM", "SMTP_USER", "SMTP_PASSWORD", "ADMIN_RECOVERY_EMAILS"):
        monkeypatch.setattr(settings, name, "")
    P._requests.clear()
    AuthService.reset_rate_limits_for_testing()


def _row(name):
    with get_db_connection() as conn:
        return dict(conn.execute("SELECT * FROM admin_users WHERE username = ?", (name,)).fetchone())


@pytest.fixture
def account():
    assert settings.MYSQL_DATABASE.endswith("_test")
    AuthService._ensure_schema()
    name = f"pytest-reset-{secrets.token_hex(4)}"
    with get_db_connection() as conn:
        conn.execute("INSERT INTO admin_users (username, display_name, password_hash, role, is_active, token_version) VALUES (?, 'T', ?, 'editor', 1, 1)",
                     (name, hash_password(OLD)))
    yield name
    with get_db_connection() as conn:
        conn.execute("DELETE FROM admin_users WHERE username = ?", (name,))


@pytest.fixture
def mailbox(monkeypatch, account):
    """A minimal SMTP server on localhost."""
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
        for key, value in {"SMTP_HOST": "127.0.0.1", "SMTP_PORT": server.server_address[1], "SMTP_SECURITY": "none", "SMTP_FROM": "admin@example.com",
                           "SITE_BASE_URL": "https://site.example/", "ADMIN_RECOVERY_EMAILS": f"someone:x@example.com, {account}:owner@example.com"}.items():
            monkeypatch.setattr(settings, key, value)
        yield received
        server.shutdown()


async def _login(client, name, password):
    return (await client.post(f"{API}/login", json={"username": name, "password": password})).status_code


async def _forgot(client, name, **kw):
    return await client.post(f"{API}/forgot-password", json={"username": name}, **kw)


async def _reset(client, token, password=NEW):
    return await client.post(f"{API}/reset-password", json={"token": token, "new_password": password})


# --------------------------------------------------------------------------- #
async def test_whole_flow_by_email(client, account, mailbox):
    assert await _login(client, account, OLD) == 200
    client.cookies.clear()  # the visitor is not signed in
    version = _row(account)["token_version"]
    res = await _forgot(client, account, headers={"Host": "evil.example"})
    assert res.status_code == 200 and "reset link has been sent" in res.json()["message"]

    mail, = mailbox
    assert mail["To"] == "owner@example.com" and mail["From"] == "admin@example.com"
    body = mail.get_payload(decode=True).decode()
    link = re.search(r"https://\S+", body).group(0)
    assert link.startswith("https://site.example/admin/reset-password#") and "evil" not in body
    token = link.split("#")[1]
    assert token not in res.text

    done = await _reset(client, token)
    assert done.status_code == 200 and done.json()["message"].startswith("Your password has been changed")
    assert await _login(client, account, OLD) == 401 and await _login(client, account, NEW) == 200
    assert _row(account)["token_version"] == version + 1  # existing sessions are signed out
    assert AuthService.get_active_admin(account, version) is None

    client.cookies.clear()
    again = await _reset(client, token, "Another-Passw0rd")  # works once
    assert again.status_code == 400 and again.json()["detail"] == INVALID_LINK


async def test_answer_does_not_reveal_accounts(client, account, mailbox):
    answers = [(await _forgot(client, name)) for name in (account, "no-such-user", "' OR 1=1 -- ")]
    assert {a.status_code for a in answers} == {200} and len({a.text for a in answers}) == 1
    assert len(mailbox) == 1


async def test_without_email_the_page_says_what_to_do(client, account):
    res = (await _forgot(client, account)).json()
    assert res["email_enabled"] is False and "Ask another admin" in res["message"] and "has been sent" not in res["message"]


async def test_mail_server_failure_is_not_an_error_for_the_visitor_but_is_audited(client, account, mailbox, monkeypatch):
    monkeypatch.setattr(settings, "SMTP_PORT", 1)
    assert (await _forgot(client, account)).status_code == 200
    with get_db_connection() as conn:
        event = conn.execute("SELECT outcome, failure_reason FROM audit_logs WHERE action = 'PASSWORD_RESET_REQUESTED' AND resource_id = ? ORDER BY id DESC LIMIT 1", (account,)).fetchone()
    assert event["outcome"] == "FAILURE" and event["failure_reason"].startswith("email_failed")


async def test_links_die_with_time_change_or_deactivation(client, account, monkeypatch):
    token = P.create_token(account)
    real = time.time
    monkeypatch.setattr(prs.time, "time", lambda: real() + settings.ADMIN_RESET_EXPIRE_MINUTES * 60 + 5)
    assert (await _reset(client, token)).status_code == 400
    monkeypatch.setattr(prs.time, "time", real)

    with get_db_connection() as conn:  # sessions revoked, e.g. by signing out
        conn.execute("UPDATE admin_users SET token_version = token_version + 1 WHERE username = ?", (account,))
    assert (await _reset(client, token)).status_code == 400

    token = P.create_token(account)
    with get_db_connection() as conn:
        conn.execute("UPDATE admin_users SET is_active = 0 WHERE username = ?", (account,))
    assert (await _reset(client, token)).status_code == 400 and P.create_token(account) is None
    assert verify_password(OLD, _row(account)["password_hash"])


async def test_forged_tokens_are_refused(client, account):
    uid, expires, signature = P.create_token(account).split(".")
    other = _row(account)["id"] + 1
    for token in ("x", "..", f"{uid}.{expires}.", f"{uid}.{expires}.{'0' * 64}", f"{other}.{expires}.{signature}", f"{uid}.{int(expires) + 999}.{signature}",
                  f"{uid}.{expires}.é", "²." + expires + "." + signature, f"{uid}.{'9' * 100}.{signature}", f"{uid} OR 1=1.{expires}.{signature}"):
        res = await _reset(client, token)
        assert res.status_code == 400 and res.json()["detail"] == INVALID_LINK, token
    assert verify_password(OLD, _row(account)["password_hash"])


async def test_weak_password_is_refused_and_the_link_stays_usable(client, account):
    token = P.create_token(account)
    for weak in ("alllowercase1", "NOLOWER123", "NoDigitsHere"):
        assert (await _reset(client, token, weak)).status_code == 400
    assert (await _reset(client, token, "short")).status_code == 422
    assert (await _reset(client, token)).status_code == 200


def test_two_simultaneous_uses_change_the_password_once(account):
    token, results = P.create_token(account), []

    def use(password):
        try:
            P.reset_password(token, password, "127.0.0.1")
            results.append(password)
        except Exception as exc:
            results.append(exc.status_code)

    threads = [threading.Thread(target=use, args=(f"Passw0rd-number-{i}",)) for i in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    winners = [r for r in results if isinstance(r, str)]
    assert len(winners) == 1 and results.count(400) == 3 and verify_password(winners[0], _row(account)["password_hash"])


async def test_requests_are_limited_alike_for_known_and_unknown_accounts(client, account):
    for name in (account, "no-such-user"):
        assert [(await _forgot(client, name)).status_code for _ in range(4)] == [200, 200, 200, 429]
    assert [(await _forgot(client, f"user-{i}")).status_code for i in range(5)] == [200, 200, 200, 200, 429]  # 10 per address


async def test_cross_site_requests_are_refused(client, account):
    headers = {"Origin": "https://evil.example", "Sec-Fetch-Site": "cross-site"}
    assert (await _forgot(client, account, headers=headers)).status_code == 403
    res = await client.post(f"{API}/reset-password", json={"token": P.create_token(account), "new_password": NEW}, headers=headers)
    assert res.status_code == 403 and verify_password(OLD, _row(account)["password_hash"])


def test_command_prints_a_working_link(account, capsys, monkeypatch):
    spec = importlib.util.spec_from_file_location("reset_cmd", ROOT / "backend" / "scripts" / "reset_admin_password.py")
    command = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(command)
    monkeypatch.setattr(settings, "SITE_BASE_URL", "https://site.example")
    assert command.main(["--username", account]) == 0
    token = re.search(r"https://site\.example/admin/reset-password#(\S+)", capsys.readouterr().out).group(1)
    P.reset_password(token, NEW, "127.0.0.1")
    assert verify_password(NEW, _row(account)["password_hash"])
    assert command.main(["--username", "no-such-user"]) == 1


async def test_page_offers_it_and_keeps_the_token_private(client):
    login = await client.get("/admin/login")
    assert login.status_code == 200 and "Forgot password?" in login.text
    page = await client.get("/admin/reset-password")
    assert page.status_code == 200 and 'id="resetForm"' in page.text
    assert "no-store" in page.headers["cache-control"] and page.headers["referrer-policy"] == "same-origin"
    assert "history.replaceState" in page.text


def test_recovery_addresses_are_parsed_safely(monkeypatch):
    monkeypatch.setattr(settings, "ADMIN_RECOVERY_EMAILS", " Admin : a@x.com ,bad, :b@x.com, c:not-an-address,")
    assert settings.admin_recovery_emails == {"admin": "a@x.com"}
