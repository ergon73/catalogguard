from __future__ import annotations

import csv
import io
from pathlib import Path

from catalogguard.inputs import CARDS_HEADER, SUPPLIER_HEADER, parse_pair
from catalogguard.rules import build_report

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "demo"
SUPPLIER_HEADER_LINE = ";".join(SUPPLIER_HEADER)
CARDS_HEADER_LINE = ";".join(CARDS_HEADER)


def _csv_bytes(rows, header, bom=False):
    out = io.StringIO(newline="")
    writer = csv.writer(out, delimiter=";", lineterminator="\n")
    writer.writerow(header)
    writer.writerows(rows)
    data = out.getvalue().encode("utf-8")
    return (b"\xef\xbb\xbf" + data) if bom else data


def make_supplier(rows, bom=False):
    return _csv_bytes(rows, SUPPLIER_HEADER, bom)


def make_cards(rows, bom=False):
    return _csv_bytes(rows, CARDS_HEADER, bom)


def supplier_row(
    sku="S-1",
    name="Товар",
    material="Металл",
    color="Белый",
    width="10",
    depth="20",
    height="30",
    pack_qty="1",
):
    return (sku, name, material, color, width, depth, height, pack_qty)


def default_bullets(
    material="Металл",
    color="Белый",
    dims="10 × 20 × 30 см",
    qty="1 шт.",
):
    return (
        f"Материал: {material}.",
        f"Цвет: {color}.",
        f"Размеры: {dims}.",
        f"Количество в упаковке: {qty}",
    )


def card_row(sku="S-1", title="Товар", bullets=None, description="Описание."):
    if bullets is None:
        bullets = default_bullets()
    b1, b2, b3, b4 = bullets
    return (sku, title, b1, b2, b3, b4, description)


def make_report(supplier_rows, card_rows):
    suppliers, cards = parse_pair(make_supplier(supplier_rows), make_cards(card_rows))
    return build_report(suppliers, cards)


def report_rows(report):
    rows = []
    for card in report["cards"]:
        if not card["issues"]:
            rows.append((card["sku"], "", "ok", "", ""))
        for issue in card["issues"]:
            rows.append(
                (
                    card["sku"],
                    issue["field"],
                    issue["status"],
                    issue["source"],
                    issue["card"],
                )
            )
    return rows


def expected_rows():
    with (DEMO / "expected.csv").open(encoding="utf-8-sig", newline="") as stream:
        return [
            (row["sku"], row["field"], row["status"], row["source"], row["card"])
            for row in csv.DictReader(stream, delimiter=";")
        ]
