from __future__ import annotations

import csv
import io
import json
import sys
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from xml.etree import ElementTree

BASE = "http://127.0.0.1:8766"
ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "demo"
EXPECTED = DEMO / "expected.csv"
STATE = ROOT / "test-results" / "compose-run.json"
LOCAL = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def request(path: str, *, method: str = "GET", headers: dict[str, str] | None = None,
            data: bytes | None = None) -> tuple[int, dict[str, str], bytes]:
    req = urllib.request.Request(BASE + path, data=data, headers=headers or {}, method=method)
    try:
        with LOCAL.open(req, timeout=15) as response:
            headers = {key.lower(): value for key, value in response.headers.items()}
            return response.status, headers, response.read()
    except urllib.error.HTTPError as exc:
        headers = {key.lower(): value for key, value in exc.headers.items()}
        return exc.code, headers, exc.read()


def get_json(path: str):
    status, headers, body = request(path)
    assert status == 200, f"GET {path}: HTTP {status}"
    assert headers.get("content-type", "").startswith("application/json"), headers
    return json.loads(body.decode("utf-8"))


def multipart(files: list[tuple[str, Path]]) -> tuple[bytes, str]:
    boundary = "----CatalogGuardComposeSmokeBoundary"
    chunks: list[bytes] = []
    for field, path in files:
        chunks.append(
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="{field}"; filename="{path.name}"\r\n'
                "Content-Type: text/csv\r\n\r\n"
            ).encode("utf-8")
        )
        chunks.append(path.read_bytes())
        chunks.append(b"\r\n")
    chunks.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


def expected_rows() -> list[tuple[str, str, str, str, str]]:
    with EXPECTED.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, delimiter=";")
        header = next(reader)
        assert header == ["sku", "field", "status", "source", "card"], header
        return [(row[0], row[1], row[2], row[3], row[4]) for row in reader]


def report_rows(report: dict) -> list[tuple[str, str, str, str, str]]:
    rows: list[tuple[str, str, str, str, str]] = []
    for card in report["cards"]:
        if not card["issues"]:
            rows.append((card["sku"], "", "ok", "", ""))
        for issue in card["issues"]:
            for key in ("field", "status", "source", "card", "quote", "location",
                        "reason", "action", "method"):
                assert isinstance(issue.get(key), str), (card["sku"], key, issue)
            assert issue["reason"].strip() and issue["action"].strip()
            assert issue["method"] == "rules", issue
            rows.append(
                (card["sku"], issue["field"], issue["status"], issue["source"], issue["card"])
            )
    return rows


def validate_config() -> None:
    config = get_json("/api/config")
    assert config["ai_enabled"] is False, config
    assert config["limit"] == 6, config
    assert isinstance(config["model"], str) and config["model"], config


def validate_form() -> None:
    status, headers, body = request("/")
    assert status == 200, f"GET /: HTTP {status}"
    assert headers.get("content-type", "").startswith("text/html"), headers
    html = body.decode("utf-8")
    assert 'id="checkForm"' in html
    assert 'id="supplierInput"' in html and 'id="cardsInput"' in html
    assert 'id="demoBtn"' in html
    for asset in ("/static/app.js", "/static/style.css"):
        asset_status, _, asset_body = request(asset)
        assert asset_status == 200 and asset_body, f"GET {asset}: HTTP {asset_status}"


def validate_a(report: dict) -> None:
    assert report["id"] == 1, report.get("id")
    assert "ai" not in report, "AI must be disabled"
    summary = report["summary"]
    assert summary["cards_checked"] == 6, summary
    assert summary["cards_with_issues"] == 5, summary
    assert summary["cards_without_issues"] == 1, summary
    assert summary["issues"] == 5, summary
    assert len(report["cards"]) == 6
    assert sorted(report_rows(report)) == sorted(expected_rows())
    org = next(card for card in report["cards"] if card["sku"] == "ORG-003")
    issue = next(item for item in org["issues"] if item["field"] == "pack_qty")
    assert issue["status"] == "conflict"
    assert issue["source"] == "1" and issue["card"] == "2"
    assert issue["quote"] == "Количество в упаковке: 2 шт.", issue["quote"]


def validate_xlsx(run_id: int) -> None:
    status, headers, body = request(f"/api/runs/{run_id}/xlsx")
    assert status == 200, f"GET xlsx: HTTP {status}"
    assert headers.get("content-type", "").startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    ), headers
    assert f'filename="CatalogGuard-{run_id}.xlsx"' in headers.get("content-disposition", ""), headers
    assert body[:2] == b"PK", "XLSX must be a ZIP archive"
    with zipfile.ZipFile(io.BytesIO(body)) as archive:
        assert archive.testzip() is None
        book = ElementTree.fromstring(archive.read("xl/workbook.xml"))
        assert [s.get("name") for s in book.findall(".//{*}sheet")] == [
            "Сводка", "Карточки", "Замечания",
        ]
        for index, expected in [(2, 6), (3, 5)]:
            sheet = ElementTree.fromstring(archive.read(f"xl/worksheets/sheet{index}.xml"))
            rows = [r for r in sheet.findall(".//{*}row") if int(r.get("r")) >= 6]
            assert len(rows) == expected
            assert not sheet.findall(".//{*}f")


def create() -> None:
    validate_config()
    validate_form()
    assert get_json("/api/runs") == [], "Compose smoke requires a clean volume"

    body, content_type = multipart([
        ("supplier", DEMO / "supplier.csv"),
        ("cards", DEMO / "cards.csv"),
    ])
    status, _, response_body = request(
        "/api/check",
        method="POST",
        headers={"Content-Type": content_type, "X-CatalogGuard-AI": "1"},
        data=body,
    )
    assert status == 409, f"AI header must be rejected when disabled, got HTTP {status}"

    assert get_json("/api/runs") == [], "Rejected request must not create a run"
    status, _, response_body = request(
        "/api/check",
        method="POST",
        headers={"Content-Type": content_type},
        data=body,
    )
    assert status == 200, f"POST /api/check: HTTP {status}: {response_body[:300]!r}"
    report = json.loads(response_body.decode("utf-8"))
    validate_a(report)

    runs = get_json("/api/runs")
    assert len(runs) == 1 and runs[0]["id"] == 1, runs
    assert runs[0]["summary"] == report["summary"], runs
    assert get_json("/api/runs/1") == report
    validate_xlsx(1)
    assert len(get_json("/api/runs")) == 1

    STATE.parent.mkdir(exist_ok=True)
    STATE.write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
    print("create OK: AI disabled, run #1 matches expected.csv, 6 cards, 5 issues, XLSX OK")


def verify() -> None:
    validate_config()
    runs = get_json("/api/runs")
    assert len(runs) == 1, f"Expected one persisted run, got {len(runs)}"
    assert runs[0]["id"] == 1, runs
    report = get_json("/api/runs/1")
    validate_a(report)
    assert runs[0]["summary"] == report["summary"], runs
    stored = json.loads(STATE.read_text(encoding="utf-8"))
    assert report == stored, "Report changed after container recreation"
    validate_xlsx(1)
    assert len(get_json("/api/runs")) == 1, "Read endpoints must not create runs"
    print("verify OK: run #1 unchanged after recreation, XLSX OK")


def main() -> None:
    if len(sys.argv) != 2 or sys.argv[1] not in {"create", "verify"}:
        raise SystemExit("usage: compose_smoke.py create|verify")
    if sys.argv[1] == "create":
        create()
    else:
        verify()


if __name__ == "__main__":
    main()
