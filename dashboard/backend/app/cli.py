"""Command line:  python -m app.cli <command>

  init-db         create tables and default alert thresholds
  create-admin    create the first admin (reads OGFS_ADMIN_EMAIL / OGFS_ADMIN_PASSWORD, or asks)
  ingest          validate the feeder data and build the location series
  train           train and compare the forecast models, write forecasts
  alerts          evaluate alert rules on the newest forecast and data
  all             ingest + train + alerts
"""
import getpass
import os
import sys
import time


def init_db():
    from .db import Base, SessionLocal, engine
    from . import models  # noqa: F401  (registers tables)
    from .services.alerts import ensure_thresholds
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        ensure_thresholds(db)
    print("Database ready.")


def create_admin():
    from .db import SessionLocal
    from .models import User
    from .security import hash_password, password_problem
    init_db()
    email = (os.getenv("OGFS_ADMIN_EMAIL") or input("Admin e-mail: ")).strip().lower()
    pw = os.getenv("OGFS_ADMIN_PASSWORD") or getpass.getpass("Admin password (hidden): ")
    if (p := password_problem(pw)):
        sys.exit(p)
    with SessionLocal() as db:
        u = db.query(User).filter(User.email == email).first()
        if u:
            u.password_hash, u.role, u.active = hash_password(pw), "admin", True
            print(f"Updated admin {email}.")
        else:
            db.add(User(email=email, name="Administrator", role="admin", password_hash=hash_password(pw)))
            print(f"Created admin {email}.")
        db.commit()


def ingest():
    from .services import ingest as ing
    init_db()
    ing.run()


def train():
    from .services import forecast
    init_db()
    forecast.run()


def alerts():
    from .db import SessionLocal
    from .services import alerts as al
    init_db()
    with SessionLocal() as db:
        print(al.evaluate(db))


COMMANDS = {"init-db": init_db, "create-admin": create_admin, "ingest": ingest, "train": train, "alerts": alerts}


def main(argv):
    if not argv or argv[0] not in COMMANDS and argv[0] != "all":
        print(__doc__)
        sys.exit(1)
    steps = ["ingest", "train", "alerts"] if argv[0] == "all" else [argv[0]]
    for s in steps:
        t = time.time()
        print(f"== {s}")
        COMMANDS[s]()
        print(f"   ({time.time() - t:.0f} s)")


if __name__ == "__main__":
    main(sys.argv[1:])
