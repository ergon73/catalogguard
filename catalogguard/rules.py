from __future__ import annotations

import re
from dataclasses import dataclass

from .inputs import CardRecord, SupplierRecord, parse_positive_int, parse_positive_number

FIELD_ORDER = ("material", "color", "dimensions", "pack_qty")
BULLET_LOCATIONS = ("bullet_1", "bullet_2", "bullet_3", "bullet_4")
FIELD_LABELS = {
    "material": "Материал",
    "color": "Цвет",
    "dimensions": "Размеры",
    "pack_qty": "Количество в упаковке",
}
MISSING_ACTIONS = {
    "material": "Дописать материал в карточку",
    "color": "Дописать цвет в карточку",
    "dimensions": "Дописать размеры в карточку (ширина × глубина × высота, см)",
    "pack_qty": "Дописать количество в упаковке в карточку",
}
CONFLICT_ACTIONS = {
    "material": "Сверить материал с поставщиком",
    "color": "Сверить цвет с поставщиком",
    "dimensions": "Вернуть порядок ширина × глубина × высота",
    "pack_qty": "Исправить количество в упаковке по данным поставщика",
}
STATUSES = (
    "conflict",
    "missing",
    "unsupported",
    "review",
    "insufficient_data",
    "no_source",
)

_LABEL_RE = re.compile(
    r"^\s*(?P<label>материал|цвет|размеры?|количество(?:\s+в\s+упаковке)?)\s*:\s*(?P<value>.*)\Z",
    re.IGNORECASE | re.DOTALL,
)
_DIM_RE = re.compile(
    r"^\s*(?P<w>[0-9]+(?:\.[0-9]+)?)\s*[xх×]\s*"
    r"(?P<d>[0-9]+(?:\.[0-9]+)?)\s*[xх×]\s*"
    r"(?P<h>[0-9]+(?:\.[0-9]+)?)\s*(?P<unit>[^\s.]+)?\s*\.?\s*\Z",
    re.IGNORECASE,
)
_QTY_RE = re.compile(
    r"^\s*(?P<num>[0-9]+)\s*(?P<unit>[A-Za-zА-Яа-яЁё]+)?\s*\.?\s*\Z"
)
_WARRANTY_RE = re.compile(
    r"гаранти[а-яё]*\s*(?:срок\s*)?(?:[:—–-]\s*)?(?:на\s+)?\d+\s*"
    r"(?:год(?:а|ов)?|лет|месяц(?:а|ев)?|мес\.?|день|дн(?:я|ей)?)(?![а-яё])",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class _Occurrence:
    location: str
    quote: str
    value: str


@dataclass(frozen=True, slots=True)
class _Parsed:
    kind: str
    display: str = ""
    key: object = None
    reason: str = ""


@dataclass(frozen=True, slots=True)
class _Source:
    display: str = ""
    key: object = None
    missing_reason: str = ""
    missing_action: str = ""


def _issue(
    field: str,
    status: str,
    source: str,
    card: str,
    quote: str,
    location: str,
    reason: str,
    action: str,
) -> dict[str, str]:
    return {
        "field": field,
        "status": status,
        "source": source,
        "card": card,
        "quote": quote,
        "location": location,
        "reason": reason,
        "action": action,
        "method": "rules",
    }


def _strip_period(value: str) -> str:
    return value.strip().rstrip(".").rstrip()


def _norm_text(value: str) -> str:
    return " ".join(_strip_period(value).split()).casefold()


def _parse_text(raw_value: str) -> _Parsed:
    display = _strip_period(raw_value)
    if not display:
        return _Parsed("missing")
    return _Parsed("ok", display, _norm_text(display))


def _parse_dimensions(raw_value: str) -> _Parsed:
    match = _DIM_RE.match(raw_value)
    if not match:
        return _Parsed(
            "review",
            _strip_period(raw_value),
            reason="Не удалось распознать размеры (ожидается: ширина × глубина × высота, см)",
        )
    tokens = [match.group("w"), match.group("d"), match.group("h")]
    base = " × ".join(tokens)
    unit = match.group("unit")
    if unit is None:
        return _Parsed("review", base, reason="Не указана единица измерения размеров")
    if unit.casefold() != "см":
        return _Parsed(
            "review",
            f"{base} {unit}",
            reason=f"Неизвестная единица измерения «{unit}»",
        )
    try:
        key = tuple(parse_positive_number(token) for token in tokens)
    except ValueError:
        return _Parsed(
            "review",
            f"{base} см",
            reason="Размеры должны быть положительными числами",
        )
    return _Parsed("ok", f"{base} см", key)


def _parse_quantity(raw_value: str) -> _Parsed:
    match = _QTY_RE.match(raw_value)
    if not match:
        return _Parsed(
            "review",
            _strip_period(raw_value),
            reason="Не удалось распознать количество (ожидается целое число и «шт.»)",
        )
    number = match.group("num")
    unit = match.group("unit")
    if unit is None:
        return _Parsed("review", number, reason="Не указана единица измерения количества")
    if unit.casefold() != "шт":
        return _Parsed(
            "review",
            f"{number} {unit}",
            reason=f"Неизвестная единица измерения «{unit}»",
        )
    try:
        key = parse_positive_int(number)
    except ValueError:
        return _Parsed(
            "review",
            number,
            reason="Количество должно быть целым положительным числом",
        )
    return _Parsed("ok", number, key)


def _parse_card(field: str, raw_value: str) -> _Parsed:
    if not _strip_period(raw_value):
        return _Parsed("missing")
    if field in ("material", "color"):
        return _parse_text(raw_value)
    if field == "dimensions":
        return _parse_dimensions(raw_value)
    return _parse_quantity(raw_value)


def _source_fact(field: str, supplier: SupplierRecord) -> _Source:
    if field == "material":
        raw = supplier.material.strip()
        if not raw:
            return _Source(
                missing_reason="В источнике не заполнен материал",
                missing_action="Запросить материал у поставщика",
            )
        return _Source(raw, _norm_text(raw))
    if field == "color":
        raw = supplier.color.strip()
        if not raw:
            return _Source(
                missing_reason="В источнике не заполнен цвет",
                missing_action="Запросить цвет у поставщика",
            )
        return _Source(raw, _norm_text(raw))
    if field == "dimensions":
        raw_values = (
            ("width_cm", supplier.width_cm),
            ("depth_cm", supplier.depth_cm),
            ("height_cm", supplier.height_cm),
        )
        missing = [name for name, raw in raw_values if not raw.strip()]
        if missing:
            return _Source(
                missing_reason=f"В источнике не заполнены размеры ({', '.join(missing)})",
                missing_action="Запросить размеры у поставщика",
            )
        tokens = [raw.strip() for _, raw in raw_values]
        return _Source(
            f"{tokens[0]} × {tokens[1]} × {tokens[2]} см",
            tuple(parse_positive_number(token) for token in tokens),
        )
    raw = supplier.pack_qty.strip()
    if not raw:
        return _Source(
            missing_reason="В источнике не заполнено количество в упаковке",
            missing_action="Запросить количество в упаковке у поставщика",
        )
    return _Source(raw, parse_positive_int(raw))


def _collect_occurrences(card: CardRecord) -> dict[str, list[_Occurrence]]:
    occurrences: dict[str, list[_Occurrence]] = {field: [] for field in FIELD_ORDER}
    for location, bullet in zip(BULLET_LOCATIONS, card.bullets):
        match = _LABEL_RE.match(bullet)
        if not match:
            continue
        label = match.group("label").casefold()
        if label.startswith("материал"):
            field = "material"
        elif label.startswith("цвет"):
            field = "color"
        elif label.startswith("размер"):
            field = "dimensions"
        else:
            field = "pack_qty"
        occurrences[field].append(
            _Occurrence(location=location, quote=bullet, value=match.group("value"))
        )
    return occurrences


def _evaluate_field(
    field: str,
    occurrences: list[_Occurrence],
    supplier: SupplierRecord,
) -> dict[str, str] | None:
    source = _source_fact(field, supplier)
    label = FIELD_LABELS[field]

    if len(occurrences) > 1:
        first = occurrences[0]
        parsed = _parse_card(field, first.value)
        locations = ", ".join(item.location for item in occurrences)
        return _issue(
            field,
            "review",
            source.display,
            parsed.display if parsed.kind == "ok" else "",
            first.quote,
            first.location,
            f"Подпись «{label}» встречается несколько раз ({locations}) — нужна ручная сверка",
            "Проверить, какой из пунктов верен, и оставить одну подпись",
        )

    if not occurrences:
        return _issue(
            field,
            "missing",
            source.display,
            "",
            "",
            "",
            f"Отсутствует подписанная характеристика «{label}»",
            MISSING_ACTIONS[field],
        )

    occurrence = occurrences[0]
    parsed = _parse_card(field, occurrence.value)
    if parsed.kind == "missing":
        return _issue(
            field,
            "missing",
            source.display,
            "",
            occurrence.quote,
            occurrence.location,
            f"Пустая подписанная характеристика «{label}»",
            MISSING_ACTIONS[field],
        )
    if parsed.kind == "review":
        return _issue(
            field,
            "review",
            source.display,
            parsed.display,
            occurrence.quote,
            occurrence.location,
            parsed.reason,
            "Проверить значение вручную и привести к формату из примера",
        )
    if source.key is None:
        return _issue(
            field,
            "insufficient_data",
            "",
            parsed.display,
            occurrence.quote,
            occurrence.location,
            source.missing_reason,
            source.missing_action,
        )
    if parsed.key != source.key:
        return _issue(
            field,
            "conflict",
            source.display,
            parsed.display,
            occurrence.quote,
            occurrence.location,
            f"Значение в карточке не совпадает с данными поставщика (поле «{label}»)",
            CONFLICT_ACTIONS[field],
        )
    return None


def _find_warranty(card: CardRecord) -> tuple[str, str] | None:
    columns = [("title", card.title)]
    columns.extend(zip(BULLET_LOCATIONS, card.bullets))
    columns.append(("description", card.description))
    for location, text in columns:
        match = _WARRANTY_RE.search(text)
        if not match:
            continue
        end = match.end()
        if end < len(text) and text[end] in ".!?":
            end += 1
        return location, text[match.start() : end]
    return None


def _check_card(card: CardRecord, supplier: SupplierRecord) -> list[dict[str, str]]:
    occurrences = _collect_occurrences(card)
    issues: list[dict[str, str]] = []
    for field in FIELD_ORDER:
        issue = _evaluate_field(field, occurrences[field], supplier)
        if issue is not None:
            issues.append(issue)
    warranty = _find_warranty(card)
    if warranty is not None:
        location, quote = warranty
        issues.append(
            _issue(
                "warranty",
                "unsupported",
                "",
                quote,
                quote,
                location,
                "В источнике нет подтверждения гарантии: явное обещание гарантии",
                "Запросить подтверждение гарантии у поставщика или убрать обещание",
            )
        )
    return issues


def _no_source_issue(card: CardRecord) -> dict[str, str]:
    return _issue(
        "sku",
        "no_source",
        "",
        card.sku,
        card.sku,
        "sku",
        f"Артикул «{card.sku}» отсутствует в таблице поставщика",
        "Проверить артикул или добавить строку поставщика",
    )


def _summary(cards: list[dict]) -> dict:
    by_status = {status: 0 for status in STATUSES}
    issues_total = 0
    for card in cards:
        issues_total += len(card["issues"])
        for issue in card["issues"]:
            by_status[issue["status"]] = by_status.get(issue["status"], 0) + 1
    with_issues = sum(1 for card in cards if card["issues"])
    return {
        "cards_checked": len(cards),
        "cards_with_issues": with_issues,
        "cards_without_issues": len(cards) - with_issues,
        "issues": issues_total,
        "by_status": by_status,
    }


def build_report(
    suppliers: list[SupplierRecord],
    cards: list[CardRecord],
) -> dict:
    by_sku = {supplier.sku: supplier for supplier in suppliers}
    report_cards: list[dict] = []
    for card in cards:
        supplier = by_sku.get(card.sku)
        if supplier is None:
            supplier_line = None
            issues = [_no_source_issue(card)]
        else:
            supplier_line = supplier.line
            issues = _check_card(card, supplier)
        report_cards.append(
            {
                "sku": card.sku,
                "supplier_line": supplier_line,
                "card_line": card.line,
                "issues": issues,
            }
        )
    return {"cards": report_cards, "summary": _summary(report_cards)}


__all__ = ["build_report", "STATUSES", "FIELD_ORDER"]
