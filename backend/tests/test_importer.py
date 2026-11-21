"""
Tests for the history import: rows are re-owned by the local user, existing
data is kept, and running it twice adds nothing. A SQLite file stands in for
the Railway Postgres (the importer only uses portable SQL on the source).

    cd backend && python -m pytest tests/
"""

import os
import sys
import tempfile
import uuid
from datetime import datetime, timezone

os.environ.setdefault("DATABASE_URL", f"sqlite:///{tempfile.mkdtemp(prefix='tradim-test-')}/test.db")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import sqlalchemy as sa
from sqlalchemy.orm import Session

from db.models import Base, Signal, SignalPerformance, User, WatchlistItem
from importer import import_database


def _engine(path):
    return sa.create_engine(f"sqlite:///{path}")


def test_merge_reowns_rows_keeps_local_data_and_is_idempotent(tmp_path):
    source, dest = _engine(tmp_path / "railway.db"), _engine(tmp_path / "local.db")
    Base.metadata.create_all(source)
    Base.metadata.create_all(dest)

    railway_user = uuid.uuid4()
    signal_id = uuid.uuid4()
    with Session(source) as s:
        s.add(User(id=railway_user, email="me@example.com", clerk_id="user_railway"))
        s.add(WatchlistItem(user_id=railway_user, symbol="AAPL"))
        s.add(WatchlistItem(user_id=railway_user, symbol="NVDA"))
        s.add(Signal(id=signal_id, user_id=railway_user, symbol="NVDA", signal_type="buy",
                     reasoning="r", triggered_at=datetime.now(timezone.utc)))
        s.add(SignalPerformance(signal_id=signal_id, symbol="NVDA", signal_type="buy",
                                price_at=100, triggered_at=datetime.now(timezone.utc)))
        s.commit()

    local_user = uuid.uuid4()
    with Session(dest) as s:
        s.add(User(id=local_user, email="local@tradim", clerk_id="local"))
        s.add(WatchlistItem(user_id=local_user, symbol="AAPL", notes="mine"))
        s.commit()

    added = import_database(f"sqlite:///{tmp_path / 'railway.db'}", dest)

    assert added["watchlist_items"] == 1        # NVDA; the local AAPL stays
    assert added["signals"] == 1
    assert added["signal_performance"] == 1
    assert "users" not in added
    with Session(dest) as s:
        assert s.query(User).count() == 1
        assert {w.user_id for w in s.query(WatchlistItem)} == {local_user}
        assert s.query(WatchlistItem).filter_by(symbol="AAPL").one().notes == "mine"
        assert s.query(Signal).one().user_id == local_user

    again = import_database(f"sqlite:///{tmp_path / 'railway.db'}", dest)
    assert sum(again.values()) == 0
