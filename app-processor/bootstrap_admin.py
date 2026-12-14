"""Trusted operator CLI, NOT an HTTP endpoint. Run only in the intended environment."""
import argparse
from auth_core import normalize_email
from auth_admin import initialize_first_admin


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--email', required=True)
    parser.add_argument('--confirm-first-admin', action='store_true', required=True)
    args = parser.parse_args()
    from main import get_db
    try:
        email = normalize_email(args.email)
        with get_db() as conn:
            initialize_first_admin(conn, email)
    except ValueError as exc:
        parser.exit(1, str(exc)+'\n')
    print('First administrator initialized; no password or secret displayed.')

if __name__ == '__main__':
    main()
