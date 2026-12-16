"""Integration checks with a real, temporary SQLite file."""
from contextlib import closing
import sqlite3

import pytest
from fastapi.testclient import TestClient

from catalogguard.inputs import MAX_BYTES
from catalogguard.web import create_app
from tests.helpers import DEMO, expected_rows, report_rows

SUPPLIER = (DEMO / "supplier.csv").read_bytes()
CARDS = (DEMO / "cards.csv").read_bytes()


def upload(client, supplier=SUPPLIER, cards=CARDS):
    return client.post("/api/check", files={
        "supplier": ("supplier.csv", supplier, "text/csv"),
        "cards": ("cards.csv", cards, "text/csv"),
    })


def test_full_reports_survive_restart(tmp_path):
    db = tmp_path / "store" / "test.sqlite3"
    with TestClient(create_app(db)) as client:
        assert client.get("/").status_code == 200
        assert client.get("/api/runs").json() == []
        a = upload(client).raise_for_status().json()
        demo = client.post("/api/demo").raise_for_status().json()
        assert a["id"] != demo["id"]
        assert a["cards"] == demo["cards"]
        assert a["summary"] == demo["summary"]
        assert sorted(report_rows(a)) == sorted(expected_rows())
        corrected = CARDS.replace("2 шт.".encode(), "1 шт.".encode(), 1)
        b = upload(client, cards=corrected).raise_for_status().json()
        assert b["summary"]["issues"] == 4
        assert b["cards"][0]["sku"] == "ORG-003"
        assert b["cards"][0]["issues"] == []
        assert b["cards"][1:] == a["cards"][1:]
    with TestClient(create_app(db)) as client:
        history = client.get("/api/runs").json()
        assert history == [
            {k: run[k] for k in ("id", "created_at", "summary")}
            for run in (b, demo, a)
        ]
        for run in (a, demo, b):
            assert client.get(f"/api/runs/{run['id']}").json() == run
    assert list(db.parent.iterdir()) == [db]


def test_rejected_upload_preserves_history(tmp_path):
    with TestClient(create_app(tmp_path / "test.db")) as client:
        a = client.post("/api/demo").json()
        history = client.get("/api/runs").json()
        for response, code in [
            (upload(client, cards=b"bad"), 400),
            (upload(client, supplier=b""), 400),
            (upload(client, supplier=b"x" * (MAX_BYTES + 1)), 413),
            (upload(client, cards=b"x" * (MAX_BYTES + 1)), 413),
            (client.post("/api/check"), 400),
            (client.get("/api/runs/0"), 400),
            (client.get("/api/runs/9223372036854775808"), 400),
            (client.get("/api/runs/unknown"), 400),
            (client.get("/api/runs/999"), 404),
        ]:
            assert response.status_code == code
            assert response.json()["detail"]
        assert client.get("/api/runs").json() == history
        assert client.get(f"/api/runs/{a['id']}").json() == a


def test_partial_insert_rolls_back(tmp_path):
    db = tmp_path / "test.db"
    with TestClient(create_app(db)) as client:
        original = upload(client).json()
        with closing(sqlite3.connect(db)) as con:
            con.execute("""CREATE TRIGGER simulate_error BEFORE INSERT ON issues
                         WHEN NEW.field = 'color'
                         BEGIN SELECT RAISE(ABORT, 'qa interrupted'); END;""")
        with pytest.raises(sqlite3.IntegrityError, match="qa interrupted"):
            upload(client)
        assert client.get(f"/api/runs/{original['id']}").json() == original
        with closing(sqlite3.connect(db)) as con:
            assert con.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 1
            assert con.execute("SELECT COUNT(*) FROM cards").fetchone()[0] == 6
            assert con.execute("SELECT COUNT(*) FROM issues").fetchone()[0] == 5
            assert con.execute("PRAGMA foreign_key_check").fetchall() == []
