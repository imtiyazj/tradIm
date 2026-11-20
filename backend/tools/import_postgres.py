"""
One-time copy of a Railway Postgres database into a tradIm profile's SQLite file.

Quit tradIm first. The source URL is read from SOURCE_DATABASE_URL so the
password stays out of shell history and the process list:

    SOURCE_DATABASE_URL=postgresql://... \\
      python tools/import_postgres.py ~/Library/Containers/com.imtiyaz.tradim/Data/Library/Application\\ Support/tradIm/paper/tradim.db

Needs psycopg2 (requirements-dev.txt). Only reads from the source.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def main() -> int:
    if len(sys.argv) != 2 or "SOURCE_DATABASE_URL" not in os.environ:
        print(__doc__)
        return 2
    dest_path = os.path.abspath(os.path.expanduser(sys.argv[1]))
    source_url = os.environ["SOURCE_DATABASE_URL"].replace("postgres://", "postgresql://", 1)

    # db.models reads DATABASE_URL at import time.
    os.environ["DATABASE_URL"] = f"sqlite:///{dest_path}"
    import sqlalchemy as sa
    from db.models import Base, User, get_engine

    os.makedirs(os.path.dirname(dest_path), exist_ok=True)
    dest = get_engine()
    source = sa.create_engine(source_url)
    Base.metadata.create_all(dest)

    with dest.begin() as conn:
        # The app creates a placeholder user on first launch; anything more
        # means this profile already has data of its own.
        users = conn.execute(sa.select(User.clerk_id)).scalars().all()
        others = [t.name for t in Base.metadata.sorted_tables
                  if t.name != "users" and conn.execute(sa.select(sa.func.count()).select_from(t)).scalar()]
        if others or any(u != "local" for u in users):
            print(f"Refusing: {dest_path} already has data ({', '.join(others) or 'users'}).")
            return 1
        conn.execute(sa.delete(User.__table__))

    source_tables = set(sa.inspect(source).get_table_names())
    with source.connect() as src, dest.begin() as dst:
        for table in Base.metadata.sorted_tables:  # parents before children
            if table.name not in source_tables:
                print(f"  {table.name:<22} (not in source)")
                continue
            # Only columns both sides have: the models may be ahead of the old schema.
            present = {c["name"] for c in sa.inspect(source).get_columns(table.name)}
            columns = [c for c in table.columns if c.name in present]
            rows = [dict(r._mapping) for r in src.execute(sa.select(*columns))]
            if rows:
                dst.execute(table.insert(), rows)
            print(f"  {table.name:<22} {len(rows)}")
    print(f"Imported into {dest_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
