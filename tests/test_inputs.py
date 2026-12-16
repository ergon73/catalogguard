from __future__ import annotations

import pytest

from catalogguard.inputs import (
    MAX_BYTES,
    CatalogGuardError,
    parse_cards,
    parse_supplier,
    read_pair,
    read_supplier,
)
from tests.helpers import (
    CARDS_HEADER_LINE,
    DEMO,
    SUPPLIER_HEADER_LINE,
    card_row,
    make_cards,
    make_supplier,
    supplier_row,
)


@pytest.mark.parametrize("kind", ["supplier", "cards"])
def test_row_count_limits_and_empty_file(kind):
    if kind == "supplier":
        make = lambda n: make_supplier([supplier_row(sku=f"S-{i}") for i in range(n)])
        parse = parse_supplier
    else:
        make = lambda n: make_cards([card_row(sku=f"S-{i}") for i in range(n)])
        parse = parse_cards
    filename = f"{kind}.csv"

    assert len(parse(make(1))) == 1
    assert len(parse(make(50))) == 50

    with pytest.raises(CatalogGuardError) as exc:
        parse(make(51))
    assert exc.value.file == filename
    assert exc.value.line == 52

    with pytest.raises(CatalogGuardError) as exc:
        parse(make(0))
    assert exc.value.file == filename
    assert exc.value.line is None

    with pytest.raises(CatalogGuardError) as exc:
        parse(b"")
    assert exc.value.file == filename
    assert exc.value.line == 1


def test_exact_byte_limit_long_field_and_one_extra_byte():
    header = (CARDS_HEADER_LINE + "\n").encode("utf-8")
    prefix = (
        "LONG;Товар;Материал: Металл.;Цвет: Белый.;"
        "Размеры: 10 × 20 × 30 см.;Количество в упаковке: 1 шт.;"
    ).encode("utf-8")
    pad = MAX_BYTES - len(header) - len(prefix) - 1
    data = header + prefix + b"x" * pad + b"\n"
    assert len(data) == MAX_BYTES

    records = parse_cards(data)
    assert len(records) == 1
    assert len(records[0].description) == pad

    with pytest.raises(CatalogGuardError) as exc:
        parse_cards(data + b"x")
    assert exc.value.file == "cards.csv"
    assert str(MAX_BYTES) in str(exc.value)


def test_bom_quotes_delimiters_and_multiline_line_numbers_preserved():
    suppliers = parse_supplier(
        make_supplier(
            [
                supplier_row(
                    sku=" S-1 ",
                    name='Товар; "особый"',
                    material='Металл "А"; Б',
                )
            ],
            bom=True,
        )
    )
    supplier = suppliers[0]
    assert supplier.sku == "S-1"
    assert supplier.name == 'Товар; "особый"'
    assert supplier.material == 'Металл "А"; Б'
    assert supplier.line == 2

    cards = parse_cards(
        make_cards(
            [
                card_row(
                    sku="S-1",
                    title='Товар; "особый"',
                    description="Первая.\nВторая; строка.",
                ),
                card_row(sku="S-2", title="Второй"),
            ],
            bom=True,
        )
    )
    assert len(cards) == 2
    assert cards[0].title == 'Товар; "особый"'
    assert cards[0].description == "Первая.\nВторая; строка."
    assert cards[0].line == 2
    assert cards[1].line == 4


def test_wrong_header_encoding_and_field_count_name_file_and_line():
    wrong_header = make_supplier([supplier_row()]).replace(b"pack_qty", b"qty")
    with pytest.raises(CatalogGuardError) as exc:
        parse_supplier(wrong_header)
    assert exc.value.file == "supplier.csv" and exc.value.line == 1
    assert "заголовок" in str(exc.value)

    with pytest.raises(CatalogGuardError) as exc:
        parse_cards(b"sku;title\nS;T\n")
    assert exc.value.file == "cards.csv" and exc.value.line == 1

    with pytest.raises(CatalogGuardError) as exc:
        parse_cards(b"\xff\xfe" + make_cards([card_row()]))
    assert exc.value.file == "cards.csv"
    assert "UTF-8" in str(exc.value)

    broken = (SUPPLIER_HEADER_LINE + "\nS-1;Товар\n").encode("utf-8")
    with pytest.raises(CatalogGuardError) as exc:
        parse_supplier(broken)
    assert exc.value.file == "supplier.csv" and exc.value.line == 2
    assert "8" in str(exc.value)

    unclosed = (CARDS_HEADER_LINE + '\nS-1;"незакрыто').encode("utf-8")
    with pytest.raises(CatalogGuardError) as exc:
        parse_cards(unclosed)
    assert exc.value.file == "cards.csv" and exc.value.line == 2


def test_sku_trim_case_leading_zeros_duplicates_and_required_text():
    records = parse_supplier(
        make_supplier(
            [
                supplier_row(sku="001"),
                supplier_row(sku="1"),
                supplier_row(sku="a"),
                supplier_row(sku="A"),
            ]
        )
    )
    assert [record.sku for record in records] == ["001", "1", "a", "A"]

    with pytest.raises(CatalogGuardError) as exc:
        parse_supplier(make_supplier([supplier_row(sku="   ")]))
    assert (exc.value.file, exc.value.line, exc.value.field) == ("supplier.csv", 2, "sku")

    with pytest.raises(CatalogGuardError) as exc:
        parse_supplier(
            make_supplier([supplier_row(sku=" A-1 "), supplier_row(sku="A-1")])
        )
    assert (exc.value.file, exc.value.line, exc.value.field) == ("supplier.csv", 3, "sku")
    assert "строке 2" in str(exc.value)

    with pytest.raises(CatalogGuardError) as exc:
        parse_cards(make_cards([card_row(sku="S-1"), card_row(sku=" S-1 ")]))
    assert (exc.value.file, exc.value.line, exc.value.field) == ("cards.csv", 3, "sku")
    assert "строке 2" in str(exc.value)

    with pytest.raises(CatalogGuardError) as exc:
        parse_supplier(make_supplier([supplier_row(name="   ")]))
    assert (exc.value.file, exc.value.line, exc.value.field) == ("supplier.csv", 2, "name")

    with pytest.raises(CatalogGuardError) as exc:
        parse_cards(make_cards([card_row(title="   ")]))
    assert (exc.value.file, exc.value.line, exc.value.field) == ("cards.csv", 2, "title")

    with pytest.raises(CatalogGuardError) as exc:
        parse_cards(make_cards([card_row(description=" \n ")]))
    assert (exc.value.file, exc.value.line, exc.value.field) == (
        "cards.csv",
        2,
        "description",
    )


@pytest.mark.parametrize(
    "field,value",
    [
        ("width_cm", "0"),
        ("width_cm", "-1"),
        ("width_cm", "1e2"),
        ("width_cm", "NaN"),
        ("width_cm", "Infinity"),
        ("width_cm", "1_0"),
        ("width_cm", "1 2"),
        ("width_cm", "1,5"),
        ("pack_qty", "0"),
        ("pack_qty", "-1"),
        ("pack_qty", "2.5"),
        ("pack_qty", "1e2"),
        ("pack_qty", "NaN"),
        ("pack_qty", "inf"),
        ("pack_qty", "1_0"),
        ("pack_qty", "+1"),
    ],
)
def test_strict_supplier_numbers_rejected_with_address(field, value):
    from catalogguard.inputs import SUPPLIER_HEADER

    row = list(supplier_row())
    row[SUPPLIER_HEADER.index(field)] = value
    with pytest.raises(CatalogGuardError) as exc:
        parse_supplier(make_supplier([row]))
    error = exc.value
    assert (error.file, error.line, error.field) == ("supplier.csv", 2, field)
    assert "supplier.csv:2" in str(error) and field in str(error)


def test_valid_decimal_dimensions_and_empty_source_characteristics_allowed():
    record = parse_supplier(
        make_supplier(
            [
                supplier_row(
                    material="",
                    color="",
                    width="1.5",
                    depth="2.50",
                    height="3",
                    pack_qty="",
                )
            ]
        )
    )[0]
    assert (
        record.material,
        record.color,
        record.width_cm,
        record.depth_cm,
        record.height_cm,
        record.pack_qty,
    ) == ("", "", "1.5", "2.50", "3", "")


def test_file_read_errors(tmp_path):
    missing = tmp_path / "нет.csv"
    with pytest.raises(CatalogGuardError) as exc:
        read_pair(missing, DEMO / "cards.csv")
    assert str(missing) in str(exc.value)

    big = tmp_path / "big.csv"
    big.write_bytes(b"x" * (MAX_BYTES + 1))
    with pytest.raises(CatalogGuardError) as exc:
        read_supplier(big)
    assert str(big) in str(exc.value)
    assert str(MAX_BYTES) in str(exc.value)
