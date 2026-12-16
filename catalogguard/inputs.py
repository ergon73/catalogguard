from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Iterable

MAX_ROWS = 50
MAX_BYTES = 1_048_576

SUPPLIER_HEADER = (
    "sku",
    "name",
    "material",
    "color",
    "width_cm",
    "depth_cm",
    "height_cm",
    "pack_qty",
)
CARDS_HEADER = (
    "sku",
    "title",
    "bullet_1",
    "bullet_2",
    "bullet_3",
    "bullet_4",
    "description",
)

_NUMBER_RE = re.compile(r"[0-9]+(?:\.[0-9]+)?")
_INTEGER_RE = re.compile(r"[0-9]+")


class CatalogGuardError(ValueError):
    def __init__(
        self,
        message: str,
        *,
        file: str | None = None,
        line: int | None = None,
        field: str | None = None,
    ) -> None:
        super().__init__(message)
        self.file = file
        self.line = line
        self.field = field


@dataclass(frozen=True, slots=True)
class SupplierRecord:
    line: int
    sku: str
    name: str
    material: str
    color: str
    width_cm: str
    depth_cm: str
    height_cm: str
    pack_qty: str


@dataclass(frozen=True, slots=True)
class CardRecord:
    line: int
    sku: str
    title: str
    bullet_1: str
    bullet_2: str
    bullet_3: str
    bullet_4: str
    description: str

    @property
    def bullets(self) -> tuple[str, str, str, str]:
        return (self.bullet_1, self.bullet_2, self.bullet_3, self.bullet_4)


def parse_positive_number(value: str) -> Decimal:
    text = value.strip()
    if not _NUMBER_RE.fullmatch(text):
        raise ValueError(
            "должно быть положительным числом (без экспоненты, NaN, бесконечности и подчёркиваний)"
        )
    number = Decimal(text)
    if not number.is_finite() or number <= 0:
        raise ValueError("должно быть положительным числом")
    return number


def parse_positive_int(value: str) -> Decimal:
    text = value.strip()
    if not _INTEGER_RE.fullmatch(text):
        raise ValueError(
            "должно быть целым положительным числом (без экспоненты, NaN, бесконечности и подчёркиваний)"
        )
    number = Decimal(text)
    if not number.is_finite() or number <= 0:
        raise ValueError("должно быть целым положительным числом")
    return number


def _error(
    filename: str,
    message: str,
    *,
    line: int | None = None,
    field: str | None = None,
) -> CatalogGuardError:
    prefix = f"{filename}:{line}" if line is not None else filename
    return CatalogGuardError(f"{prefix}: {message}", file=filename, line=line, field=field)


def _check_size(data: bytes, filename: str) -> None:
    if len(data) > MAX_BYTES:
        raise _error(
            filename,
            f"размер файла {len(data)} байт превышает лимит {MAX_BYTES} байт",
        )


def _read_rows(
    data: bytes,
    filename: str,
    expected_header: Iterable[str],
) -> list[tuple[int, list[str]]]:
    _check_size(data, filename)
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise _error(
            filename,
            f"файл не в кодировке UTF-8 (ошибка в байте {exc.start})",
        ) from None

    expected = tuple(expected_header)
    if csv.field_size_limit() < MAX_BYTES:
        csv.field_size_limit(MAX_BYTES)

    stream = io.StringIO(text, newline="")
    reader = csv.reader(
        stream,
        delimiter=";",
        quotechar='"',
        doublequote=True,
        strict=True,
    )

    try:
        header = next(reader)
    except StopIteration:
        raise _error(filename, "отсутствует строка заголовка", line=1) from None
    except csv.Error as exc:
        raise _error(filename, f"некорректный CSV: {exc}", line=1) from None

    if tuple(header) != expected:
        raise _error(
            filename,
            f"неверный заголовок: ожидается «{';'.join(expected)}», получено «{';'.join(header)}»",
            line=1,
        )

    rows: list[tuple[int, list[str]]] = []
    while True:
        start_line = reader.line_num + 1
        try:
            row = next(reader)
        except StopIteration:
            break
        except csv.Error as exc:
            raise _error(
                filename,
                f"некорректный CSV: {exc}",
                line=start_line,
            ) from None

        if len(row) != len(expected):
            raise _error(
                filename,
                f"ожидается {len(expected)} полей, получено {len(row)}",
                line=start_line,
            )
        if len(rows) >= MAX_ROWS:
            raise _error(
                filename,
                f"строк данных больше {MAX_ROWS} (допустимо от 1 до {MAX_ROWS})",
                line=start_line,
            )
        rows.append((start_line, row))

    if not rows:
        raise _error(
            filename,
            f"нет строк данных (допустимо от 1 до {MAX_ROWS})",
        )
    return rows


def _clean_sku(raw: str, filename: str, line: int) -> str:
    sku = raw.strip()
    if not sku:
        raise _error(filename, "пустой артикул (sku)", line=line, field="sku")
    return sku


def _require_text(raw: str, filename: str, line: int, field: str) -> None:
    if not raw.strip():
        raise _error(
            filename,
            f"поле {field} обязательно и не может быть пустым",
            line=line,
            field=field,
        )


def _check_optional_number(
    raw: str,
    filename: str,
    line: int,
    field: str,
    parser,
) -> None:
    if not raw.strip():
        return
    try:
        parser(raw)
    except ValueError as exc:
        raise _error(filename, f"поле {field}: {exc}", line=line, field=field) from None


def parse_supplier(data: bytes, filename: str = "supplier.csv") -> list[SupplierRecord]:
    rows = _read_rows(data, filename, SUPPLIER_HEADER)
    records: list[SupplierRecord] = []
    seen: dict[str, int] = {}
    for line, row in rows:
        sku_raw, name, material, color, width, depth, height, pack_qty = row
        sku = _clean_sku(sku_raw, filename, line)
        if sku in seen:
            raise _error(
                filename,
                f"артикул «{sku}» уже встречался в строке {seen[sku]}",
                line=line,
                field="sku",
            )
        seen[sku] = line
        _require_text(name, filename, line, "name")
        _check_optional_number(width, filename, line, "width_cm", parse_positive_number)
        _check_optional_number(depth, filename, line, "depth_cm", parse_positive_number)
        _check_optional_number(height, filename, line, "height_cm", parse_positive_number)
        _check_optional_number(pack_qty, filename, line, "pack_qty", parse_positive_int)
        records.append(
            SupplierRecord(
                line=line,
                sku=sku,
                name=name,
                material=material,
                color=color,
                width_cm=width,
                depth_cm=depth,
                height_cm=height,
                pack_qty=pack_qty,
            )
        )
    return records


def parse_cards(data: bytes, filename: str = "cards.csv") -> list[CardRecord]:
    rows = _read_rows(data, filename, CARDS_HEADER)
    records: list[CardRecord] = []
    seen: dict[str, int] = {}
    for line, row in rows:
        sku_raw, title, b1, b2, b3, b4, description = row
        sku = _clean_sku(sku_raw, filename, line)
        if sku in seen:
            raise _error(
                filename,
                f"артикул «{sku}» уже встречался в строке {seen[sku]}",
                line=line,
                field="sku",
            )
        seen[sku] = line
        _require_text(title, filename, line, "title")
        _require_text(description, filename, line, "description")
        records.append(
            CardRecord(
                line=line,
                sku=sku,
                title=title,
                bullet_1=b1,
                bullet_2=b2,
                bullet_3=b3,
                bullet_4=b4,
                description=description,
            )
        )
    return records


def parse_pair(
    supplier_data: bytes,
    cards_data: bytes,
    supplier_name: str = "supplier.csv",
    cards_name: str = "cards.csv",
) -> tuple[list[SupplierRecord], list[CardRecord]]:
    suppliers = parse_supplier(supplier_data, supplier_name)
    cards = parse_cards(cards_data, cards_name)
    return suppliers, cards


def _read_file(path: str | Path) -> bytes:
    file_path = Path(path)
    try:
        size = file_path.stat().st_size
    except OSError as exc:
        raise _error(
            str(file_path),
            f"не удалось открыть файл: {exc.strerror or exc}",
        ) from None
    if size > MAX_BYTES:
        raise _error(
            str(file_path),
            f"размер файла {size} байт превышает лимит {MAX_BYTES} байт",
        )
    try:
        return file_path.read_bytes()
    except OSError as exc:
        raise _error(
            str(file_path),
            f"не удалось прочитать файл: {exc.strerror or exc}",
        ) from None


def read_supplier(path: str | Path) -> list[SupplierRecord]:
    return parse_supplier(_read_file(path), str(path))


def read_cards(path: str | Path) -> list[CardRecord]:
    return parse_cards(_read_file(path), str(path))


def read_pair(
    supplier_path: str | Path,
    cards_path: str | Path,
) -> tuple[list[SupplierRecord], list[CardRecord]]:
    return parse_pair(
        _read_file(supplier_path),
        _read_file(cards_path),
        str(supplier_path),
        str(cards_path),
    )


__all__ = [
    "MAX_ROWS",
    "MAX_BYTES",
    "SUPPLIER_HEADER",
    "CARDS_HEADER",
    "CatalogGuardError",
    "SupplierRecord",
    "CardRecord",
    "parse_positive_number",
    "parse_positive_int",
    "parse_supplier",
    "parse_cards",
    "parse_pair",
    "read_supplier",
    "read_cards",
    "read_pair",
]
