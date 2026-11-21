"""
Tests for the local API auth: loopback Host only, and the per-launch token on /api.

    cd backend && python -m pytest tests/
"""

import os
import sys
import tempfile

os.environ.setdefault("DATABASE_URL", f"sqlite:///{tempfile.mkdtemp(prefix='tradim-test-')}/test.db")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
from fastapi.testclient import TestClient

import auth
import main
from db.models import Base, get_engine


@pytest.fixture
def client(monkeypatch):
    Base.metadata.create_all(get_engine())
    monkeypatch.setattr(auth, "LOCAL_TOKEN", "secret-token")
    return TestClient(main.app, base_url="http://127.0.0.1:8123")


def test_api_requires_token(client):
    assert client.get("/api/watchlist").status_code == 401
    assert client.get("/api/watchlist", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.get("/api/watchlist", headers={"Authorization": "Bearer secret-token"}).status_code == 200


def test_health_needs_no_token(client):
    assert client.get("/health").status_code == 200


def test_non_loopback_host_rejected(client):
    # A DNS-rebinding page reaches 127.0.0.1 but sends its own domain as Host.
    r = client.get("/health", headers={"Host": "evil.example:8123"})
    assert r.status_code == 403
    r = client.get("/api/watchlist", headers={"Host": "evil.example", "Authorization": "Bearer secret-token"})
    assert r.status_code == 403
