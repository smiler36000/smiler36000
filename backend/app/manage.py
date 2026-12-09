"""ClipPilot AI admin commands (run on the server itself).

    python -m app.manage users                      list accounts
    python -m app.manage set-password owner         set/replace a password (asks twice)
    python -m app.manage create-user NAME [--admin] new account (asks for the password)
    python -m app.manage invite [--note TEXT] [--days 14]   new single-use invite code
    python -m app.manage disable NAME | enable NAME

The first admin password can only be set here, never through the website,
so nobody on the internet can claim the admin account first.
Add --password-stdin to read the password from standard input (scripts).
"""

import argparse
import getpass
import sys

from app.database import SessionLocal, User, init_db
from app.services import accounts


def _password(args) -> str:
    if args.password_stdin:
        return sys.stdin.readline().rstrip("\r\n")
    p1 = getpass.getpass("New password: ")
    if p1 != getpass.getpass("Repeat it: "):
        sys.exit("Passwords don't match.")
    return p1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m app.manage")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("users")
    sp = sub.add_parser("set-password"); sp.add_argument("username"); sp.add_argument("--password-stdin", action="store_true")
    cu = sub.add_parser("create-user"); cu.add_argument("username"); cu.add_argument("--admin", action="store_true")
    cu.add_argument("--password-stdin", action="store_true")
    iv = sub.add_parser("invite"); iv.add_argument("--note", default=""); iv.add_argument("--days", type=int, default=14)
    for name in ("disable", "enable"):
        sub.add_parser(name).add_argument("username")
    args = ap.parse_args(argv)
    init_db()

    with SessionLocal() as db:
        if args.cmd == "users":
            for u in db.query(User).order_by(User.id):
                print(f"{u.id:>4}  {u.username:<20} {u.role:<6} {'disabled' if u.disabled else 'active':<9}"
                      f"{'password set' if u.password_hash else 'NO PASSWORD (cannot sign in)'}")
            return 0
        if args.cmd == "invite":
            code, inv = accounts.create_invite(db, None, args.note, args.days)
            print(f"Invite code (shown once): {code}")
            print(f"Expires: {inv.expires_at or 'never'}")
            return 0
        user = db.query(User).filter(User.username == args.username.strip().lower()).first()
        try:
            if args.cmd == "create-user":
                if user:
                    sys.exit("That username exists.")
                name = accounts.check_new_credentials(args.username, "x" * accounts.MIN_PASSWORD + "!")
                pw = _password(args)
                accounts.check_new_credentials(name, pw)
                user = User(username=name, role="admin" if args.admin else "user", password_hash=accounts.hash_password(pw))
                db.add(user)
                db.commit()
                print(f"Created {user.role} '{user.username}'.")
                return 0
            if user is None:
                sys.exit(f"No account named '{args.username}'.")
            if args.cmd == "set-password":
                accounts.set_password(db, user, _password(args))
                print(f"Password set for '{user.username}'. Their other sign-ins were ended.")
            elif args.cmd in ("disable", "enable"):
                user.disabled = args.cmd == "disable"
                db.commit()
                if user.disabled:
                    accounts.end_all_sessions(db, user.id)
                print(f"'{user.username}' is now {'disabled' if user.disabled else 'active'}.")
        except accounts.AccountError as e:
            sys.exit(str(e))
    return 0


if __name__ == "__main__":
    sys.exit(main())
