"""Take and validate an SQLite cutover snapshot, including uploaded banners."""

import argparse
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('database', type=Path)
    parser.add_argument('uploads', type=Path)
    parser.add_argument('destination', type=Path)
    args = parser.parse_args()
    source = args.database.resolve(strict=True)
    destination = args.destination.resolve()
    destination.mkdir(parents=True, exist_ok=False)
    os.environ.update(
        APP_DB=str(source),
        UPLOAD_DIR=str(args.uploads.resolve()),
        BACKUP_DIR=str(destination),
    )
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import server

    # An online backup includes transactions committed to WAL before the snapshot.
    path = destination / server.create_backup('cutover')
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as db:
        for table in ('customer_passwords', 'staff_passwords', 'bookings', 'members', 'points_ledger'):
            result = db.execute(f'SELECT COUNT(*) FROM {table}').fetchone()
            print(f'{table}: {result[0]}')
    print(path)


if __name__ == '__main__':
    main()
