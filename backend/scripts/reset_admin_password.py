"""
Print a password reset link for an admin account, e.g. when email is not set up or the only superadmin
is locked out. Whoever can run this already controls the server.

Usage (from the project root, with the server's .env):
  python backend/scripts/reset_admin_password.py --username admin
"""

import argparse
import sys
from pathlib import Path

BACKEND_SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(BACKEND_SRC))

from flight_aggregator.core.config import settings
from flight_aggregator.services.password_reset_service import PasswordResetService


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Print a one-time password reset link for an admin account.")
    parser.add_argument("--username", "-u", required=True)
    username = parser.parse_args(argv).username
    token = PasswordResetService.create_token(username)
    if not token:
        print(f"There is no active admin account '{username}'.", file=sys.stderr)
        return 1
    link = PasswordResetService.link(token)
    print(f"Valid once, for {settings.ADMIN_RESET_EXPIRE_MINUTES} minutes. Do not share it:")
    print(link if settings.SITE_BASE_URL.strip() else f"<address of your site>{link}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
