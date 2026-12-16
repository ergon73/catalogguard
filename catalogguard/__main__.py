from __future__ import annotations

import json
import sys

from .inputs import CatalogGuardError, read_pair
from .rules import build_report


def _write(stream, text: str) -> None:
    buffer = getattr(stream, "buffer", None)
    if buffer is not None:
        buffer.write(text.encode("utf-8"))
        buffer.flush()
    else:
        stream.write(text)
        stream.flush()


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 2:
        _write(sys.stderr, "Использование: python -m catalogguard <supplier.csv> <cards.csv>\n")
        return 2
    try:
        suppliers, cards = read_pair(args[0], args[1])
        report = build_report(suppliers, cards)
        payload = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    except CatalogGuardError as exc:
        _write(sys.stderr, f"Ошибка: {exc}\n")
        return 1
    except Exception as exc:  # no traceback in CLI output
        _write(sys.stderr, f"Ошибка: {exc}\n")
        return 1
    try:
        _write(sys.stdout, payload)
    except Exception as exc:
        _write(sys.stderr, f"Ошибка вывода: {exc}\n")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
