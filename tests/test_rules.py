from __future__ import annotations

import pytest

from catalogguard.inputs import parse_pair, read_pair
from catalogguard.rules import build_report
from tests.helpers import (
    DEMO,
    card_row,
    default_bullets,
    expected_rows,
    make_report,
    report_rows,
    supplier_row,
)

A_SUMMARY = {
    "cards_checked": 6,
    "cards_with_issues": 5,
    "cards_without_issues": 1,
    "issues": 5,
    "by_status": {
        "conflict": 3,
        "missing": 1,
        "unsupported": 1,
        "review": 0,
        "insufficient_data": 0,
        "no_source": 0,
    },
}


def _demo_report():
    suppliers, cards = read_pair(DEMO / "supplier.csv", DEMO / "cards.csv")
    return build_report(suppliers, cards), cards


def test_demo_a_matches_expected_and_counts():
    report, _ = _demo_report()
    assert sorted(report_rows(report)) == sorted(expected_rows())
    assert report["summary"] == A_SUMMARY


def test_demo_a_quotes_lines_locations_and_method():
    report, cards = _demo_report()
    cards_by_sku = {card.sku: card for card in cards}
    issue_keys = {
        "field", "status", "source", "card", "quote", "location", "reason", "action", "method"
    }
    for card in report["cards"]:
        record = cards_by_sku[card["sku"]]
        texts = (record.title, *record.bullets, record.description)
        for issue in card["issues"]:
            assert set(issue) == issue_keys
            assert issue["method"] == "rules"
            assert issue["reason"] and issue["action"]
            assert all(isinstance(issue[key], str) for key in issue_keys)
            if issue["quote"]:
                assert any(issue["quote"] in text for text in texts)

    org = next(card for card in report["cards"] if card["sku"] == "ORG-003")
    assert (org["supplier_line"], org["card_line"]) == (4, 2)
    issue = org["issues"][0]
    assert issue["field"] == "pack_qty"
    assert issue["status"] == "conflict"
    assert issue["source"] == "1"
    assert issue["card"] == "2"
    assert issue["quote"] == "Количество в упаковке: 2 шт."
    assert issue["location"] == "bullet_4"

    warranty = next(card for card in report["cards"] if card["sku"] == "CG-006")["issues"][0]
    assert warranty["quote"] == warranty["card"] == "Гарантия 5 лет."
    assert warranty["location"] == "description"

    missing = next(card for card in report["cards"] if card["sku"] == "CG-005")["issues"][0]
    assert (missing["status"], missing["source"], missing["card"], missing["quote"]) == (
        "missing",
        "Серый",
        "",
        "",
    )


def test_demo_b_in_memory_keeps_a_and_removes_only_org_conflict():
    supplier_bytes = (DEMO / "supplier.csv").read_bytes()
    cards_bytes = (DEMO / "cards.csv").read_bytes()
    text = cards_bytes.decode("utf-8")
    lines = text.splitlines(keepends=True)
    index = next(i for i, line in enumerate(lines) if line.startswith("ORG-003;"))
    assert "Количество в упаковке: 2 шт." in lines[index]
    lines[index] = lines[index].replace(
        "Количество в упаковке: 2 шт.",
        "Количество в упаковке: 1 шт.",
    )
    cards_b_bytes = "".join(lines).encode("utf-8")

    suppliers_a, cards_a = parse_pair(supplier_bytes, cards_bytes)
    report_a = build_report(suppliers_a, cards_a)
    suppliers_b, cards_b = parse_pair(supplier_bytes, cards_b_bytes)
    report_b = build_report(suppliers_b, cards_b)

    assert report_a["summary"] == A_SUMMARY
    assert sorted(report_rows(report_a)) == sorted(expected_rows())

    expected_b = [
        ("ORG-003", "", "ok", "", "")
        if row[0] == "ORG-003" and row[1] == "pack_qty"
        else row
        for row in expected_rows()
    ]
    assert sorted(report_rows(report_b)) == sorted(expected_b)
    assert report_b["summary"] == {
        "cards_checked": 6,
        "cards_with_issues": 4,
        "cards_without_issues": 2,
        "issues": 4,
        "by_status": {
            "conflict": 2,
            "missing": 1,
            "unsupported": 1,
            "review": 0,
            "insufficient_data": 0,
            "no_source": 0,
        },
    }
    assert next(c for c in report_b["cards"] if c["sku"] == "ORG-003")["issues"] == []
    assert next(c for c in report_b["cards"] if c["sku"] == "CG-001")["issues"] == []
    assert (DEMO / "cards.csv").read_bytes() == cards_bytes


def test_new_skus_order_and_two_issues_on_one_card():
    supplier_rows = [
        supplier_row(sku="B-2", name="Второй"),
        supplier_row(
            sku="A-1",
            name="Первый",
            material="Металл",
            color="Белый",
            width="1",
            depth="2",
            height="3",
            pack_qty="1",
        ),
        supplier_row(sku="Z-9", name="Лишний"),
    ]
    card_rows = [
        card_row(
            sku="A-1",
            title="Первый",
            bullets=(
                "Материал: дерево.",
                "Цвет: белый.",
                "Размеры: 1 x 2 х 3 см.",
                "Количество в упаковке: 2 шт.",
            ),
        ),
        card_row(sku="B-2", title="Второй"),
    ]
    report = make_report(supplier_rows, card_rows)
    assert [card["sku"] for card in report["cards"]] == ["A-1", "B-2"]
    first, second = report["cards"]
    assert (first["supplier_line"], first["card_line"]) == (3, 2)
    assert {
        (issue["field"], issue["status"], issue["source"], issue["card"])
        for issue in first["issues"]
    } == {
        ("material", "conflict", "Металл", "дерево"),
        ("pack_qty", "conflict", "1", "2"),
    }
    assert second["issues"] == []
    assert report["summary"]["cards_checked"] == 2
    assert report["summary"]["cards_with_issues"] == 1
    assert report["summary"]["cards_without_issues"] == 1
    assert report["summary"]["issues"] == 2
    assert report["summary"]["by_status"]["conflict"] == 2


def test_leading_zero_and_case_skus_are_distinct():
    suppliers = [
        supplier_row(sku="001", material="Металл", pack_qty="1"),
        supplier_row(sku="1", material="Дерево", pack_qty="2"),
    ]
    cards = [
        card_row(sku="001", bullets=default_bullets(material="Металл", qty="1 шт.")),
        card_row(sku="1", bullets=default_bullets(material="Дерево", qty="2 шт.")),
    ]
    report = make_report(suppliers, cards)
    assert [card["sku"] for card in report["cards"]] == ["001", "1"]
    assert [card["supplier_line"] for card in report["cards"]] == [2, 3]
    assert [card["issues"] for card in report["cards"]] == [[], []]


@pytest.mark.parametrize(
    "field,bad_bullet,source",
    [
        ("dimensions", "Размеры: 10 × 20 × 30 мм.", "10 × 20 × 30 см"),
        ("dimensions", "Размеры: 10 × 20 × 30.", "10 × 20 × 30 см"),
        ("dimensions", "Размеры: 10 × 20 × 30e1 см.", "10 × 20 × 30 см"),
        ("dimensions", "Размеры: 0 × 20 × 30 см.", "10 × 20 × 30 см"),
        ("pack_qty", "Количество в упаковке: 1 уп.", "1"),
        ("pack_qty", "Количество в упаковке: 1 шт. неизвестно", "1"),
        ("pack_qty", "Количество в упаковке: 2.5 шт.", "1"),
        ("pack_qty", "Количество в упаковке: 1e2 шт.", "1"),
        ("pack_qty", "Количество в упаковке: 0 шт.", "1"),
    ],
)
def test_unrecognized_values_go_to_review(field, bad_bullet, source):
    bullets = list(default_bullets())
    index = {"dimensions": 2, "pack_qty": 3}[field]
    bullets[index] = bad_bullet
    report = make_report([supplier_row()], [card_row(bullets=tuple(bullets))])
    issues = report["cards"][0]["issues"]
    assert len(issues) == 1
    issue = issues[0]
    assert (issue["field"], issue["status"], issue["source"]) == (field, "review", source)
    assert issue["quote"] == bad_bullet
    assert issue["location"] == f"bullet_{index + 1}"
    assert issue["reason"] and issue["action"]


def test_duplicate_labels_go_to_review():
    bullets = (
        "Материал: Металл.",
        "Материал: Дерево.",
        "Размеры: 10 × 20 × 30 см.",
        "Количество в упаковке: 1 шт.",
    )
    report = make_report([supplier_row()], [card_row(bullets=bullets)])
    issues = report["cards"][0]["issues"]
    material = [issue for issue in issues if issue["field"] == "material"]
    assert len(material) == 1
    assert material[0]["status"] == "review"
    assert material[0]["quote"] == "Материал: Металл."
    assert material[0]["location"] == "bullet_1"
    assert "bullet_1" in material[0]["reason"] and "bullet_2" in material[0]["reason"]
    assert any(issue["field"] == "color" and issue["status"] == "missing" for issue in issues)


@pytest.mark.parametrize(
    "where,location",
    [
        ("title", "title"),
        ("bullet_1", "bullet_1"),
        ("description", "description"),
    ],
)
def test_warranty_in_any_text_is_unsupported(where, location):
    title = "Товар"
    bullets = default_bullets()
    description = "Описание."
    if where == "title":
        title = "Товар. Гарантия 5 лет."
    elif where == "bullet_1":
        bullets = (bullets[0] + " Гарантия 5 лет.", *bullets[1:])
    else:
        description = "Описание. Гарантия 5 лет."
    report = make_report(
        [supplier_row()],
        [card_row(title=title, bullets=bullets, description=description)],
    )
    warranty = [issue for issue in report["cards"][0]["issues"] if issue["field"] == "warranty"]
    assert len(warranty) == 1
    issue = warranty[0]
    assert issue["status"] == "unsupported"
    assert issue["source"] == ""
    assert issue["card"] == issue["quote"] == "Гарантия 5 лет."
    assert issue["location"] == location


def test_warranty_not_declared_creates_no_issue():
    report = make_report([supplier_row()], [card_row(description="Гарантия не указана.")])
    assert report["cards"][0]["issues"] == []
    assert report["summary"]["cards_without_issues"] == 1


def test_empty_source_characteristic_is_insufficient_data():
    report = make_report([supplier_row(color="")], [card_row()])
    issues = report["cards"][0]["issues"]
    assert len(issues) == 1
    issue = issues[0]
    assert (issue["field"], issue["status"], issue["source"], issue["card"]) == (
        "color",
        "insufficient_data",
        "",
        "Белый",
    )
    assert issue["quote"] == "Цвет: Белый."
    assert issue["location"] == "bullet_2"

    partial = make_report([supplier_row(width="")], [card_row()])
    issue = partial["cards"][0]["issues"][0]
    assert (issue["field"], issue["status"], issue["source"], issue["card"]) == (
        "dimensions",
        "insufficient_data",
        "",
        "10 × 20 × 30 см",
    )
    assert "width_cm" in issue["reason"]


@pytest.mark.parametrize(
    "bullet,quote,location",
    [("", "", ""), ("Цвет: .", "Цвет: .", "bullet_2")],
)
def test_missing_card_characteristic(bullet, quote, location):
    bullets = list(default_bullets())
    bullets[1] = bullet
    report = make_report([supplier_row()], [card_row(bullets=tuple(bullets))])
    issues = report["cards"][0]["issues"]
    assert len(issues) == 1
    issue = issues[0]
    assert (issue["field"], issue["status"], issue["source"], issue["card"]) == (
        "color",
        "missing",
        "Белый",
        "",
    )
    assert issue["quote"] == quote
    assert issue["location"] == location


def test_no_source_and_extra_supplier_rows():
    suppliers = [supplier_row(sku="S-1")] + [
        supplier_row(sku=f"EXTRA-{i}") for i in range(9)
    ]
    cards = [
        card_row(sku="S-1"),
        card_row(sku="NEW-1", description="Гарантия 5 лет."),
    ]
    report = make_report(suppliers, cards)
    assert len(report["cards"]) == 2
    matched, orphan = report["cards"]
    assert matched["issues"] == []
    assert matched["supplier_line"] == 2
    assert orphan["supplier_line"] is None
    assert orphan["card_line"] == 3
    assert len(orphan["issues"]) == 1
    issue = orphan["issues"][0]
    assert (issue["field"], issue["status"], issue["source"], issue["card"]) == (
        "sku",
        "no_source",
        "",
        "NEW-1",
    )
    assert issue["quote"] == "NEW-1" and issue["location"] == "sku"
    assert report["summary"]["issues"] == 1
    assert report["summary"]["by_status"]["no_source"] == 1


def test_multiline_bullet_quote_preserved():
    bullets = list(default_bullets())
    bullets[3] = "Количество в упаковке: 2\nшт."
    report = make_report([supplier_row()], [card_row(bullets=tuple(bullets))])
    issue = report["cards"][0]["issues"][0]
    assert (issue["field"], issue["status"], issue["source"], issue["card"]) == (
        "pack_qty",
        "conflict",
        "1",
        "2",
    )
    assert issue["quote"] == "Количество в упаковке: 2\nшт."
    assert issue["location"] == "bullet_4"
