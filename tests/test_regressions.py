from __future__ import annotations

from dataclasses import replace

import pytest

from catalogguard.inputs import read_pair
from catalogguard.rules import build_report
from tests.helpers import DEMO


def _cg001():
    suppliers, cards = read_pair(DEMO / "supplier.csv", DEMO / "cards.csv")
    card = next(record for record in cards if record.sku == "CG-001")
    return suppliers, card


def _report_with(suppliers, card, **changes):
    modified = replace(card, **changes)
    return build_report(suppliers, [modified])


@pytest.mark.parametrize(
    "attribute,replacement,field,source,location",
    [
        ("bullet_1", "Материал:   ", "material", "Текстиль", "bullet_1"),
        ("bullet_2", "Цвет: .", "color", "Бежевый", "bullet_2"),
        ("bullet_3", "Размеры:  ", "dimensions", "30 × 20 × 15 см", "bullet_3"),
        ("bullet_4", "Количество в упаковке: .", "pack_qty", "1", "bullet_4"),
    ],
)
def test_empty_values_on_cg001_copy_are_missing(attribute, replacement, field, source, location):
    suppliers, original = _cg001()
    report = _report_with(suppliers, original, **{attribute: replacement})
    issues = report["cards"][0]["issues"]
    assert len(issues) == 1
    issue = issues[0]
    assert (issue["field"], issue["status"], issue["source"], issue["card"]) == (
        field,
        "missing",
        source,
        "",
    )
    assert issue["quote"] == replacement
    assert issue["location"] == location
    assert report["summary"]["by_status"]["missing"] == 1
    assert report["summary"]["by_status"]["review"] == 0


@pytest.mark.parametrize(
    "attribute,replacement,field,source,location",
    [
        ("bullet_3", "Размеры: 30 × 20 × 15 мм.", "dimensions", "30 × 20 × 15 см", "bullet_3"),
        ("bullet_4", "Количество в упаковке: 1 уп.", "pack_qty", "1", "bullet_4"),
    ],
)
def test_nonempty_unknown_units_on_cg001_copy_remain_review(
    attribute, replacement, field, source, location
):
    suppliers, original = _cg001()
    report = _report_with(suppliers, original, **{attribute: replacement})
    issues = report["cards"][0]["issues"]
    assert len(issues) == 1
    issue = issues[0]
    assert (issue["field"], issue["status"], issue["source"]) == (field, "review", source)
    assert issue["quote"] == replacement
    assert issue["location"] == location
    assert report["summary"]["by_status"]["review"] == 1
    assert report["summary"]["by_status"]["missing"] == 0


def test_one_day_warranty_in_description_is_unsupported():
    suppliers, original = _cg001()
    report = _report_with(
        suppliers,
        original,
        description="Короб для хранения вещей. Гарантия 1 день.",
    )
    issues = report["cards"][0]["issues"]
    assert len(issues) == 1
    issue = issues[0]
    assert (issue["field"], issue["status"], issue["source"]) == (
        "warranty",
        "unsupported",
        "",
    )
    assert issue["card"] == issue["quote"] == "Гарантия 1 день."
    assert issue["location"] == "description"
    assert report["summary"]["by_status"]["unsupported"] == 1
