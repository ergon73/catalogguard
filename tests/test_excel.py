"""Check the bytes served to the browser, including reports read after a restart."""
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from catalogguard.web import create_app
from tests.helpers import (
    card_row, default_bullets, expected_rows, make_cards, make_supplier, supplier_row,
)
from tests.test_web import CARDS, upload


def read_book(client, number):
    response = client.get(f"/api/runs/{number}/xlsx").raise_for_status()
    assert response.headers["content-type"] == (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    assert response.headers["content-disposition"] == (
        f'attachment; filename="CatalogGuard-{number}.xlsx"'
    )
    assert response.headers["cache-control"] == "no-store"
    book = load_workbook(BytesIO(response.content), data_only=False)
    assert book.sheetnames == ["Сводка", "Карточки", "Замечания"]
    assert book["Сводка"]["C5"].value == number
    for sheet in book:
        for row in sheet:
            assert not any(c.data_type in ("f", "e") or c.hyperlink for c in row)
    return book


def test_download_complete_history_after_restart(tmp_path):
    db = tmp_path / "history.db"
    with TestClient(create_app(db)) as client:
        upload(client).raise_for_status()
        upload(client, cards=CARDS.replace("2 шт.".encode(), "1 шт.".encode(), 1)).raise_for_status()
        before = client.get("/api/runs").json()
    with TestClient(create_app(db)) as client:
        for number, total in [(1, 5), (2, 4)]:
            summary, cards, issues = read_book(client, number).worksheets
            assert summary["C7"].value == "Только правила"
            assert summary["C8"].value == "ИИ не использовался"
            assert [summary[f"C{i}"].value for i in range(9, 13)] == [6, total, 6-total, total]
            assert cards.freeze_panes == issues.freeze_panes == "C6"
            assert cards.auto_filter.ref == "B5:F11"
            assert issues.auto_filter.ref == f"B5:O{5+total}"
            expected = expected_rows()
            if number == 2:
                expected = [r for r in expected if r[0] != "ORG-003"]
                expected.append(("ORG-003", "", "ok", "", ""))
            actual = [(r[1], r[13], r[14], r[4] or "", r[5] or "")
                      for r in issues.iter_rows(min_row=6, values_only=True)]
            actual.extend((r[1], "", "ok", "", "")
                          for r in cards.iter_rows(min_row=6, values_only=True) if r[4] == 0)
            assert sorted(actual) == sorted(expected)
            assert all(c.data_type == "s" for c in cards["B"][5:])
        assert client.get("/api/runs/0/xlsx").status_code == 400
        assert client.get("/api/runs/55/xlsx").status_code == 404
        assert client.get("/api/runs").json() == before


def test_text_and_multiple_issues(tmp_path):
    tricky = ["00123", "=1+2", "+42", "-7", "@test", "#REF!", "000"]
    supplier = make_supplier([supplier_row(sku=k, material="=2*2") for k in tricky])
    cards = make_cards([card_row(sku=k, bullets=default_bullets(
        material="#REF!", color="Синий")) for k in tricky])
    with TestClient(create_app(tmp_path / "text.db")) as client:
        upload(client, supplier, cards).raise_for_status()
        summary, rows, issues = read_book(client, 1).worksheets
        assert [c.value for c in rows["B"][5:]] == tricky
        assert summary["C10"].value == len(tricky)
        assert summary["C12"].value == 2 * len(tricky)
        for i, sku in enumerate(tricky):
            line = 6 + 2*i
            for col, value in [("B", sku), ("E", "=2*2"), ("F", "#REF!")]:
                cell = issues[f"{col}{line}"]
                assert cell.data_type == "s" and cell.value == value


def test_clean_and_unmatched_cards(tmp_path):
    with TestClient(create_app(tmp_path / "clean.db")) as client:
        supplier = make_supplier([supplier_row()])
        upload(client, supplier, make_cards([card_row()])).raise_for_status()
        summary, cards, issues = read_book(client, 1).worksheets
        assert summary["C12"].value == 0 and cards["E6"].value == 0
        assert issues.max_row == 5
        upload(client, supplier, make_cards([card_row(sku="unknown")])).raise_for_status()
        _, cards, issues = read_book(client, 2).worksheets
        assert cards["C6"].value is None and issues["L6"].value is None
        assert issues["O6"].value == "no_source"


@pytest.mark.parametrize("sku", ["a" * 32768, "a\x01b"], ids=["long", "control-char"])
def test_unrepresentable_text_keeps_saved_report(tmp_path, sku):
    with TestClient(create_app(tmp_path / "limits.db")) as client:
        run = upload(client, make_supplier([supplier_row(sku=sku)]),
                     make_cards([card_row(sku=sku)])).raise_for_status().json()
        response = client.get("/api/runs/1/xlsx")
        assert response.status_code == 422
        assert "Excel" in response.json()["detail"]
        assert client.get("/api/runs/1").json() == run
