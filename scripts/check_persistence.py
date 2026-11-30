"""Probe the CI database's named volume across a Compose container restart.

This script is sent to the running backend through stdin so it uses the same
connection configuration and psycopg installation as the application. It is
restricted to an explicitly opted-in test database; no private messages are used.

    docker compose exec -T -e SCARD_TEST_DATABASE=1 backend python - seed RUN-ID < scripts/check_persistence.py
    # docker compose down && docker compose up --wait (without --volumes)
    docker compose exec -T -e SCARD_TEST_DATABASE=1 backend python - verify RUN-ID < scripts/check_persistence.py
    docker compose exec -T -e SCARD_TEST_DATABASE=1 backend python - cleanup RUN-ID < scripts/check_persistence.py
"""

import argparse
import hashlib
import os
import re

from app.db import connect


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("seed", "verify", "cleanup"))
    parser.add_argument("token", help="Unique identifier for this disposable CI run")
    args = parser.parse_args()
    if os.getenv("SCARD_TEST_DATABASE") != "1":
        parser.error("Set SCARD_TEST_DATABASE=1 only for a disposable test database.")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", args.token):
        parser.error("The run token must contain 1-100 letters, digits, underscores, or hyphens.")

    payload = "S-Card retained-volume probe: " + args.token
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    with connect() as conn:
        with conn.cursor() as cur:
            if args.action == "seed":
                cur.execute("CREATE SCHEMA IF NOT EXISTS scard_ci")
                cur.execute("""CREATE TABLE IF NOT EXISTS scard_ci.persistence_probe (
                    token text PRIMARY KEY,
                    payload text NOT NULL,
                    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP
                )""")
                cur.execute(
                    "INSERT INTO scard_ci.persistence_probe(token, payload) VALUES (%s, %s)",
                    (args.token, payload),
                )
            elif args.action == "verify":
                # Never create or reinsert the row here: bootstrap must not mask lost storage.
                cur.execute(
                    "SELECT payload FROM scard_ci.persistence_probe WHERE token = %s",
                    (args.token,),
                )
                row = cur.fetchone()
                if row is None or row["payload"] != payload:
                    raise RuntimeError("The exact persistence marker did not survive the restart.")
            else:
                cur.execute(
                    "DELETE FROM scard_ci.persistence_probe WHERE token = %s", (args.token,)
                )
    print(f"PASS: persistence {args.action}; payload SHA-256 {digest}")


if __name__ == "__main__":
    main()
