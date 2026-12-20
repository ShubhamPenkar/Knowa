#!/usr/bin/env python
"""Print a one-time password reset link, for an owner who is locked out.

    python scripts/reset_link.py person@example.com
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.database import SessionLocal, init_db
from app.services.auth_service import AuthService


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    init_db()
    with SessionLocal() as db:
        service = AuthService(db)
        user = service.find_user(sys.argv[1])
        if not user or not user.is_active:
            sys.exit("No active account has that email")
        print(service.reset_url(service.create_password_reset(user)))


if __name__ == "__main__":
    main()
