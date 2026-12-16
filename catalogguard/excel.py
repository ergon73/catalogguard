from __future__ import annotations

import io
import textwrap
from datetime import datetime, timezone

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.properties import PageSetupProperties
from openpyxl.worksheet.page import PageMargins

from .rules import STATUSES

MAX_TEXT = 32767

FONT = "Calibri"
DARK = "0A5D47"
EMERALD = "0F7A5C"
TEXT = "16231F"
SOFT = "E8F5F0"
SOFT_ALT = "F1F8F5"
WHITE = "FFFFFF"
BORDER = "B7DFD1"

STATUS_LABELS = {
    "conflict": "Противоречие",
    "missing": "Пропуск",
    "unsupported": "Без подтверждения",
    "review": "Нужна сверка",
    "insufficient_data": "Недостаточно данных",
    "no_source": "Нет источника",
}
FIELD_LABELS = {
    "material": "Материал",
    "color": "Цвет",
    "dimensions": "Размеры",
    "pack_qty": "Количество в упаковке",
    "warranty": "Гарантия",
    "sku": "Артикул",
}

_THIN = Side(style="thin", color=BORDER)
_BORDER = Border(bottom=_THIN)


def _text(value: object, where: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{where}: ожидается строка, получено {type(value).__name__}")
    if len(value) > MAX_TEXT or len(value.encode("utf-16-le", errors="surrogatepass")) > MAX_TEXT * 2:
        raise ValueError(
            f"{where}: текст превышает лимит Excel в {MAX_TEXT} символов"
        )
    for char in value:
        code = ord(char)
        if code in (0x9, 0xA, 0xD):
            continue
        if (
            code < 0x20
            or 0xD800 <= code <= 0xDFFF
            or code in (0xFFFE, 0xFFFF)
        ):
            raise ValueError(
                f"{where}: недопустимый для XML/Excel символ U+{code:04X}"
            )
    return value


def _style(
    cell,
    *,
    size: int = 10,
    bold: bool = False,
    color: str = TEXT,
    fill: str | None = None,
    border: bool = True,
    horizontal: str = "left",
    wrap: bool = True,
) -> None:
    cell.font = Font(name=FONT, size=size, bold=bold, color=color)
    if fill:
        cell.fill = PatternFill("solid", fgColor=fill)
    if border:
        cell.border = _BORDER
    cell.alignment = Alignment(
        horizontal=horizontal, vertical="center", wrap_text=wrap,
        indent=1 if cell.row >= 5 and horizontal in {"left", "right"} else 0,
    )


def _text_cell(ws, row: int, col: int, value: str, where: str, **style) -> None:
    cell = ws.cell(row=row, column=col)
    cell.value = _text(value, where)
    # CSV text must remain literal even when it begins with "=" or names an Excel error.
    cell.data_type = "s"
    cell.number_format = "@"
    if row == (15 if ws.title == "Сводка" else 5):
        style["horizontal"] = "center"
    _style(cell, **style)


def _number_cell(ws, row: int, col: int, value: int | None, **style) -> None:
    cell = ws.cell(row=row, column=col)
    if value is not None:
        if type(value) is not int or not 0 <= value < 10**15:
            raise ValueError(f"{ws.title}!{cell.coordinate}: недопустимое целое для Excel")
        cell.value = value
        cell.number_format = "#,##0"
    _style(cell, horizontal="right", **style)


def _setup_sheet(ws, title: str, widths: dict[int, float]) -> None:
    ws.title = title
    ws.sheet_view.showGridLines = False
    ws.column_dimensions["A"].width = 2
    for col, width in widths.items():
        ws.column_dimensions[get_column_letter(col)].width = width

    _text_cell(
        ws, 2, 2, "CatalogGuard", "B2",
        size=14, bold=True, color=DARK, border=False, wrap=False,
    )
    _text_cell(
        ws, 3, 2, title, "B3",
        size=10, bold=True, color=EMERALD, border=False, wrap=False,
    )
    for col in widths:
        ws.cell(2, col).border = _BORDER
    ws.row_dimensions[2].height = 24
    ws.row_dimensions[3].height = 20
    ws.row_dimensions[4].height = 12

    ws.page_margins = PageMargins(left=.25, right=.25, top=.25, bottom=.25, header=.1, footer=.1)
    ws.page_setup.orientation = "landscape"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)
    ws.print_options.horizontalCentered = False
    ws.print_options.gridLines = False


def _finish_sheet(ws, widths: dict[int, float], last_col: int, last_row: int) -> None:
    if ws.freeze_panes:
        ws.print_title_rows = "1:5"
    ws.print_area = f"B1:{get_column_letter(last_col)}{last_row}"
    for row in range(5, last_row + 1):
        lines = 1
        for cell in ws[row]:
            if isinstance(cell.value, str) and cell.value:
                width = widths.get(cell.column, 12)
                capacity = max(4, int(width * 0.82) - 3)
                count = 0
                for part in cell.value.split("\n"):
                    wrapped = textwrap.wrap(
                        part,
                        width=capacity,
                        break_long_words=True,
                        break_on_hyphens=False,
                    )
                    count += max(1, len(wrapped))
                lines = max(lines, count)
        minimum = 32 if row == 5 and ws.freeze_panes else 18
        ws.row_dimensions[row].height = min(409, max(minimum, lines * 15 + 3))


def _summary_sheet(wb, data: dict) -> None:
    ws = wb.active
    widths = {2: 38, 3: 44}
    _setup_sheet(ws, "Сводка", widths)

    def label(row: int, text: str) -> None:
        _text_cell(ws, row, 2, text, f"Сводка!B{row}", bold=True, color=DARK, fill=SOFT)

    def text_value(row: int, text: str, where: str) -> None:
        _text_cell(ws, row, 3, text, where, fill=SOFT_ALT)

    def number_value(row: int, value: int) -> None:
        _number_cell(ws, row, 3, value, fill=SOFT_ALT)

    label(5, "Номер запуска")
    number_value(5, data["id"])
    label(6, "Дата и время (UTC)")
    stamp = datetime.fromisoformat(data["created_at"]).astimezone(timezone.utc)
    when = ws.cell(6, 3, stamp.replace(tzinfo=None))
    when.number_format = "dd.mm.yyyy hh:mm:ss"
    _style(when, horizontal="right", fill=SOFT_ALT)
    ai = data.get("ai")
    label(7, "Режим проверки")
    text_value(7, "Правила + ИИ" if ai else "Только правила", "Сводка!C7")
    label(8, "Проверка ИИ")
    coverage = "ИИ не использовался"
    if ai:
        checked = sum(r["status"] == "ok" for r in ai["results"])
        total = len(ai["results"])
        coverage = f"Проверено {checked} из {total}"
        if checked < total:
            coverage += ". См. пропуски на листе «Карточки»"
    text_value(8, coverage, "Сводка!C8")
    label(9, "Проверено карточек")
    number_value(9, data["summary"]["cards_checked"])
    label(10, "Карточек с замечаниями")
    number_value(10, data["summary"]["cards_with_issues"])
    label(11, "Карточек без замечаний")
    number_value(11, data["summary"]["cards_without_issues"])
    label(12, "Замечаний")
    number_value(12, data["summary"]["issues"])

    _text_cell(
        ws, 14, 2, "Разбивка по статусам", "Сводка!B14",
        bold=True, color=DARK, fill=SOFT, border=False,
    )
    _text_cell(
        ws, 15, 2, "Статус", "Сводка!B15",
        bold=True, color=WHITE, fill=DARK,
    )
    _text_cell(
        ws, 15, 3, "Количество", "Сводка!C15",
        bold=True, color=WHITE, fill=DARK,
    )
    row = 16
    for status in STATUSES:
        count = data["summary"]["by_status"].get(status, 0)
        status_text = STATUS_LABELS[status]
        _text_cell(
            ws, row, 2, status_text, f"Сводка!B{row}",
            fill=SOFT if row % 2 == 0 else SOFT_ALT,
        )
        _number_cell(
            ws, row, 3, count, fill=SOFT if row % 2 == 0 else SOFT_ALT,
        )
        row += 1

    if ai:
        label(row, "Модель")
        text_value(row, ai["model"], f"Сводка!C{row}")
        row += 1
        label(row, "Подсказки ИИ для ручной сверки")
        number_value(row, sum(i["method"] == "ai" for c in data["cards"] for i in c["issues"]))
        row += 1
    _finish_sheet(ws, widths, 3, row - 1)


def _cards_sheet(wb, data: dict) -> None:
    ws = wb.create_sheet()
    widths = {2: 22, 3: 24, 4: 23, 5: 23, 6: 25}
    checks = {r["sku"]: r for r in data.get("ai", {}).get("results", [])}
    if checks:
        widths.update({7: 22, 8: 46})
    _setup_sheet(ws, "Карточки", widths)

    headers = (
        "SKU",
        "Строка поставщика",
        "Строка карточки",
        "Число замечаний",
        "Итог",
    )
    if checks:
        headers += ("Проверка ИИ", "Комментарий")
    for col, header in enumerate(headers, start=2):
        _text_cell(
            ws, 5, col, header, f"Карточки!{get_column_letter(col)}5",
            bold=True, color=WHITE, fill=DARK,
        )

    row = 6
    for card in data["cards"]:
        fill = SOFT_ALT if row % 2 == 0 else WHITE
        issue_count = len(card["issues"])
        _text_cell(
            ws, row, 2, card["sku"], f"Карточки!B{row}", fill=fill,
        )
        _number_cell(ws, row, 3, card["supplier_line"], fill=fill)
        _number_cell(ws, row, 4, card["card_line"], fill=fill)
        _number_cell(ws, row, 5, issue_count, fill=fill)
        outcome = "Без замечаний" if issue_count == 0 else "Есть замечания"
        incomplete = False
        if checks:
            check = checks[card["sku"]]
            incomplete = check["status"] != "ok"
            if incomplete and not issue_count:
                outcome = "Без замечаний по правилам"
            status = {"ok": "Выполнена", "error": "Ошибка", "skipped": "Пропущена"}
            _text_cell(ws, row, 7, status[check["status"]], f"Карточки!G{row}",
                       fill=fill, bold=incomplete, color="9A3B12" if incomplete else DARK)
            _text_cell(ws, row, 8, check["message"], f"Карточки!H{row}", fill=fill)
        _text_cell(
            ws, row, 6,
            outcome,
            f"Карточки!F{row}",
            bold=True,
            color=EMERALD if not issue_count and not incomplete else "9A3B12",
            fill=fill,
        )
        row += 1

    last_row = row - 1
    ws.freeze_panes = "C6"
    last_col = max(widths)
    ws.auto_filter.ref = f"B5:{get_column_letter(last_col)}{last_row}"
    _finish_sheet(ws, widths, last_col, last_row)


def _issues_sheet(wb, data: dict) -> None:
    ws = wb.create_sheet()
    widths = dict(enumerate(
        (22, 22, 22, 18, 18, 32, 17, 38, 35, 13, 16, 16, 17, 20), start=2
    ))
    _setup_sheet(ws, "Замечания", widths)
    ws.page_setup.paperSize = ws.PAPERSIZE_A3
    headers = (
        "SKU", "Поле", "Тип", "Поставщик", "Карточка", "Цитата",
        "Столбец CSV", "Причина", "Что сделать", "Метод",
        "Строка поставщика", "Строка карточки", "Код поля", "Код статуса",
    )
    for col, header in enumerate(headers, start=2):
        _text_cell(
            ws, 5, col, header, f"Замечания!{get_column_letter(col)}5",
            bold=True, color=WHITE, fill=DARK,
        )

    row = 6
    for card in data["cards"]:
        for issue in card["issues"]:
            fill = SOFT_ALT if row % 2 == 0 else WHITE

            field_text = FIELD_LABELS.get(issue["field"], issue["field"])
            status_text = STATUS_LABELS.get(issue["status"], issue["status"])
            values = (
                card["sku"],
                field_text,
                status_text,
                issue["source"],
                issue["card"],
                issue["quote"],
                issue["location"],
                issue["reason"],
                issue["action"],
                issue["method"],
            )
            for offset, value in enumerate(values):
                col = 2 + offset
                _text_cell(
                    ws, row, col, value,
                    f"Замечания!{get_column_letter(col)}{row}",
                    fill=fill,
                )
            _text_cell(ws, row, 14, issue["field"], f"Замечания!N{row}", fill=fill)
            _text_cell(ws, row, 15, issue["status"], f"Замечания!O{row}", fill=fill)
            _number_cell(ws, row, 12, card["supplier_line"], fill=fill)
            _number_cell(ws, row, 13, card["card_line"], fill=fill)
            row += 1

    last_row = row - 1
    ws.freeze_panes = "C6"
    ws.auto_filter.ref = f"B5:O{last_row}"
    _finish_sheet(ws, widths, 15, last_row)


def export_xlsx(report: dict) -> bytes:
    """Export a complete saved report without rerunning the rules or using UI state."""
    wb = Workbook()
    wb.properties.creator = "CatalogGuard"
    wb.properties.description = f"CatalogGuard #{report['id']}  {report['created_at']}"
    wb.calculation.calcMode = "autoNoTable"
    wb.calculation.iterate = True
    wb.calculation.iterateCount = 100
    wb.calculation.iterateDelta = .001
    _summary_sheet(wb, report)
    _cards_sheet(wb, report)
    _issues_sheet(wb, report)
    stream = io.BytesIO()
    wb.save(stream)
    return stream.getvalue()


__all__ = ["export_xlsx"]
