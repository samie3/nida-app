"""Admin commands.

  python -m app.cli create-platform-owner --email you@example.com --org "My Company" [--name "Your Name"]
  python -m app.cli billing-sweep      # mark ended trials / unpaid periods (daily)
  python -m app.cli billing-renew      # open next-period invoices + email pay links (daily)

The password is asked interactively (never pass it on the command line), or read
from NIDA_OWNER_PASSWORD for automated setups.
"""

import argparse
import getpass
import os
import sys
from datetime import UTC, datetime

from sqlalchemy import select

from app.db import SessionLocal
from app.models import Role, User
from app.provisioning import create_org, create_user
from app.security import MIN_PASSWORD_LENGTH


def create_platform_owner(email: str, org_name: str, name: str) -> int:
    password = os.environ.get("NIDA_OWNER_PASSWORD") or getpass.getpass("Password (10+ chars): ")
    if len(password) < MIN_PASSWORD_LENGTH:
        print(f"Password must be at least {MIN_PASSWORD_LENGTH} characters.", file=sys.stderr)
        return 2
    with SessionLocal() as db:
        existing = db.execute(select(User).where(User.email == email.lower())).scalar_one_or_none()
        if existing:
            existing.is_platform_owner = True
            db.commit()
            print(f"{email} already existed; it is now a platform owner.")
            return 0
        org = create_org(db, name=org_name)
        # The platform's own workspace is not a customer: no sector wizard.
        org.onboarding = {"step": "done"}
        org.onboarding_completed_at = datetime.now(UTC)
        create_user(
            db, org=org, email=email, password=password, full_name=name, role=Role.owner, platform_owner=True
        )
        db.commit()
    print(f"Created platform owner {email} in org '{org_name}'.")
    return 0


def billing_sweep() -> int:
    from app.billing.service import sweep

    with SessionLocal() as db:
        changed = sweep(db)
        db.commit()
    print(f"billing sweep: {changed}")
    return 0


def billing_renew() -> int:
    from app.billing.service import create_renewal_invoices

    with SessionLocal() as db:
        counts = create_renewal_invoices(db)
        db.commit()
    print(f"billing renewals: {counts}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("create-platform-owner", help="Create (or promote) the platform owner account")
    p.add_argument("--email", required=True)
    p.add_argument("--org", default="Nida Platform")
    p.add_argument("--name", default="")
    sub.add_parser("billing-sweep", help="Mark ended trials/periods (run daily from cron or the jobs worker)")
    sub.add_parser(
        "billing-renew", help="Open next-period invoices for plans ending soon and email the link (daily)"
    )
    args = parser.parse_args(argv)
    if args.cmd == "create-platform-owner":
        return create_platform_owner(args.email, args.org, args.name)
    if args.cmd == "billing-sweep":
        return billing_sweep()
    if args.cmd == "billing-renew":
        return billing_renew()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
