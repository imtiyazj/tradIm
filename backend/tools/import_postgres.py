"""
Copy tradIm history from a Postgres database into a SQLite file, from the
command line. The app does the same from Settings → Import History (which
also works on the app's sandboxed data, which Terminal can't reach).

    SOURCE_DATABASE_URL=postgresql://... python tools/import_postgres.py path/to/tradim.db

Merges (see importer.py) and only reads from the source.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def main() -> int:
    if len(sys.argv) != 2 or "SOURCE_DATABASE_URL" not in os.environ:
        print(__doc__)
        return 2
    dest_path = os.path.abspath(os.path.expanduser(sys.argv[1]))
    os.makedirs(os.path.dirname(dest_path), exist_ok=True)
    os.environ["DATABASE_URL"] = f"sqlite:///{dest_path}"  # read by db.models at import

    from db.models import get_engine
    from importer import import_database

    for table, count in import_database(os.environ["SOURCE_DATABASE_URL"], get_engine()).items():
        print(f"  {table:<22} +{count}")
    print(f"Imported into {dest_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
