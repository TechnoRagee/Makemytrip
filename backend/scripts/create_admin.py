"""
Interactive / CLI Admin User Provisioning Utility.
Creates or updates an administrator account in the `admin_users` table
using bcrypt (12 rounds) password hashing.

Usage:
  Interactive: python backend/scripts/create_admin.py
  CLI flags:   python backend/scripts/create_admin.py --username admin --display-name "Site Admin"
"""

import sys
import getpass
import argparse
from pathlib import Path

# Add backend/src to sys.path
BACKEND_SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(BACKEND_SRC))

from flight_aggregator.services.auth_service import AuthService


def main():
    parser = argparse.ArgumentParser(description="Create or reset a Maps of India Admin Portal user.")
    parser.add_argument("--username", "-u", type=str, help="Admin User ID (min 3 characters)")
    parser.add_argument("--email", "-e", type=str, default=None, help="Unique admin email address")
    parser.add_argument("--password", "-p", type=str, help="Admin Password (min 8 characters; omit for hidden prompt)")
    parser.add_argument("--display-name", "-n", type=str, default=None, help="Display Name")
    parser.add_argument("--role", "-r", type=str, default="admin", choices=["admin", "superadmin"], help="Role")
    args = parser.parse_args()

    AuthService.ensure_admin_users_table()

    username = args.username
    if not username:
        username = input("Enter Admin User ID (min 3 chars): ").strip()

    email = args.email
    if email is None and sys.stdin.isatty():
        entered_email = input("Enter Admin Email (optional if updating legacy account): ").strip()
        email = entered_email or None

    password = args.password
    if not password:
        password = getpass.getpass("Enter Password (min 8 chars): ")
        confirm = getpass.getpass("Confirm Password: ")
        if password != confirm:
            print("Error: Passwords do not match.")
            sys.exit(1)

    try:
        result = AuthService.create_or_update_admin(
            username=username,
            plain_password=password,
            display_name=args.display_name,
            role=args.role,
            email=email,
        )
        print(f"Success: Admin user '{result['username']}' ({result['role']}) {result['action']}.")
    except Exception as err:
        detail = getattr(err, "detail", str(err))
        print(f"Error: {detail}")
        sys.exit(1)


if __name__ == "__main__":
    main()
