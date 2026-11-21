"""
importer.py — copy tradIm history from another database (the old Railway
Postgres) into this profile's SQLite database.

It merges rather than replaces, so it works on a profile that's already in
use and is safe to run twice:
  - rows are inserted with INSERT OR IGNORE, so anything already here (same
    id, same watchlist symbol, same Alpaca order id...) is kept as is;
  - the source's user isn't copied; its rows are re-owned by the local user;
  - only columns both sides have are copied (the old schema may lag behind).
"""

import logging

import sqlalchemy as sa

from db.models import Base, User

logger = logging.getLogger(__name__)


def import_database(source_url: str, dest: sa.engine.Engine) -> dict[str, int]:
    """Returns {table: rows added}. Raises on connection or copy errors;
    the destination is unchanged if anything fails."""
    if dest.dialect.name != "sqlite":
        raise ValueError("The destination must be a tradIm SQLite database.")
    source_url = source_url.strip().replace("postgres://", "postgresql://", 1)
    connect_args = {"connect_timeout": 15} if source_url.startswith("postgresql") else {}
    source = sa.create_engine(source_url, connect_args=connect_args)

    Base.metadata.create_all(dest)
    added: dict[str, int] = {}
    try:
        source_inspector = sa.inspect(source)
        source_tables = set(source_inspector.get_table_names())
        with source.connect() as src, dest.begin() as dst:
            local_user = dst.execute(sa.select(User.id)).scalar()
            if local_user is None:
                dst.execute(sa.insert(User).values(email="local@tradim", clerk_id="local"))
                local_user = dst.execute(sa.select(User.id)).scalar()

            for table in Base.metadata.sorted_tables:  # parents before children
                if table.name == "users" or table.name not in source_tables:
                    continue
                present = {c["name"] for c in source_inspector.get_columns(table.name)}
                columns = [c for c in table.columns if c.name in present]
                rows = [dict(r._mapping) for r in src.execute(sa.select(*columns))]
                if "user_id" in table.columns:
                    for row in rows:
                        row["user_id"] = local_user
                before = dst.execute(sa.select(sa.func.count()).select_from(table)).scalar()
                if rows:
                    dst.execute(table.insert().prefix_with("OR IGNORE"), rows)
                after = dst.execute(sa.select(sa.func.count()).select_from(table)).scalar()
                added[table.name] = after - before
    finally:
        source.dispose()

    logger.info(f"History import: {added}")
    return added
