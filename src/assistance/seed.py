"""Reset command: delete the database and recreate the synthetic seed data (R17).

Run with `assistance-reset`. Starting the server never calls this.
"""

import logging
import sys
from pathlib import Path

from . import db

log = logging.getLogger("assistance.seed")

NONPROFITS = [
    ("np_cb", "Community Bridge"),
    ("np_hk", "Hope Kitchen"),
]

STAFF = [
    ("staff_cb_caseworker", "np_cb", "Priya Sharma", "CASE_WORKER"),
    ("staff_cb_manager", "np_cb", "Arjun Rao", "PROGRAM_MANAGER"),
    ("staff_cb_finance", "np_cb", "Meena Iyer", "FINANCE"),
    ("staff_hk_caseworker", "np_hk", "Daniel Okafor", "CASE_WORKER"),
    ("staff_hk_manager", "np_hk", "Grace Kim", "PROGRAM_MANAGER"),
    ("staff_hk_finance", "np_hk", "Luis Moreno", "FINANCE"),
]

PARTICIPANTS = [
    ("part_cb_ravi", "np_cb", "Ravi Kumar"),
    ("part_cb_lakshmi", "np_cb", "Lakshmi Devi"),
    ("part_cb_sam", "np_cb", "Sam Taylor"),
    ("part_hk_maria", "np_hk", "Maria Lopez"),
    ("part_hk_james", "np_hk", "James Brown"),
    ("part_hk_aisha", "np_hk", "Aisha Bello"),
]

FUNDS = [
    ("fund_cb_rent", "np_cb", "Rent Relief Fund", 1_000_000),  # $10,000.00
    ("fund_cb_utilities", "np_cb", "Utilities Fund", 500_000),  # $5,000.00
    ("fund_hk_food", "np_hk", "Food Assistance Fund", 800_000),  # $8,000.00
    ("fund_hk_transport", "np_hk", "Transportation Fund", 200_000),  # $2,000.00
]


def reset(path: Path | str | None = None) -> Path:
    """Delete the database file (if any), create the schema and load the seed data."""
    target = Path(path or db.db_path())
    target.parent.mkdir(parents=True, exist_ok=True)
    for suffix in ("", "-journal", "-wal", "-shm"):
        Path(f"{target}{suffix}").unlink(missing_ok=True)

    conn = db.connect(target)
    try:
        db.create_schema(conn)
        with db.immediate_transaction(conn):
            conn.executemany("INSERT INTO nonprofits VALUES (?, ?)", NONPROFITS)
            conn.executemany("INSERT INTO staff VALUES (?, ?, ?, ?)", STAFF)
            conn.executemany("INSERT INTO participants VALUES (?, ?, ?)", PARTICIPANTS)
            conn.executemany("INSERT INTO funds VALUES (?, ?, ?, ?)", FUNDS)
    finally:
        conn.close()
    return target


def main() -> None:
    logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    target = reset()
    log.info("Database reset and seeded at %s", target)
    log.info("Fixture identities: %s", ", ".join(s[0] for s in STAFF))


if __name__ == "__main__":
    main()
