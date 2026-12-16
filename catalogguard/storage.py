from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    cards_checked INTEGER NOT NULL,
    cards_with_issues INTEGER NOT NULL,
    cards_without_issues INTEGER NOT NULL,
    issues INTEGER NOT NULL,
    by_status TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ai_runs (
    run_id INTEGER PRIMARY KEY REFERENCES runs(id) ON DELETE CASCADE,
    model TEXT NOT NULL,
    results TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cards (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    sku TEXT NOT NULL,
    supplier_line INTEGER,
    card_line INTEGER
);

CREATE TABLE IF NOT EXISTS issues (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    card_id INTEGER NOT NULL REFERENCES cards(id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    field TEXT NOT NULL,
    status TEXT NOT NULL,
    source TEXT NOT NULL,
    card TEXT NOT NULL,
    quote TEXT NOT NULL,
    location TEXT NOT NULL,
    reason TEXT NOT NULL,
    action TEXT NOT NULL,
    method TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_cards_run ON cards(run_id, position);
CREATE INDEX IF NOT EXISTS idx_issues_run ON issues(run_id);
CREATE INDEX IF NOT EXISTS idx_issues_card ON issues(card_id, position);
"""

ISSUE_COLUMNS = (
    "field",
    "status",
    "source",
    "card",
    "quote",
    "location",
    "reason",
    "action",
    "method",
)


def _connect(db_path: str | Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(db_path: str | Path) -> None:
    path = Path(db_path)
    if str(path) != ":memory:":
        path.parent.mkdir(parents=True, exist_ok=True)
    conn = _connect(path)
    try:
        conn.executescript(SCHEMA)
        conn.commit()
    finally:
        conn.close()


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _summary_from_row(row: sqlite3.Row) -> dict:
    return {
        "cards_checked": row["cards_checked"],
        "cards_with_issues": row["cards_with_issues"],
        "cards_without_issues": row["cards_without_issues"],
        "issues": row["issues"],
        "by_status": json.loads(row["by_status"]),
    }


def save_report(db_path: str | Path, report: dict) -> dict:
    summary = report["summary"]
    created_at = utc_now()
    cards = report["cards"]

    conn = _connect(db_path)
    try:
        with conn:
            cursor = conn.execute(
                """
                INSERT INTO runs (
                    created_at,
                    cards_checked,
                    cards_with_issues,
                    cards_without_issues,
                    issues,
                    by_status
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    created_at,
                    summary["cards_checked"],
                    summary["cards_with_issues"],
                    summary["cards_without_issues"],
                    summary["issues"],
                    json.dumps(summary["by_status"], ensure_ascii=False),
                ),
            )
            run_id = int(cursor.lastrowid)
            if "ai" in report:
                ai = report["ai"]
                conn.execute(
                    "INSERT INTO ai_runs(run_id, model, results) VALUES (?, ?, ?)",
                    (run_id, ai["model"], json.dumps(ai["results"], ensure_ascii=False)),
                )

            for card_position, card in enumerate(cards):
                card_cursor = conn.execute(
                    """
                    INSERT INTO cards (
                        run_id,
                        position,
                        sku,
                        supplier_line,
                        card_line
                    ) VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        run_id,
                        card_position,
                        card["sku"],
                        card["supplier_line"],
                        card["card_line"],
                    ),
                )
                card_id = int(card_cursor.lastrowid)

                for issue_position, issue in enumerate(card["issues"]):
                    values = [issue[column] for column in ISSUE_COLUMNS]
                    conn.execute(
                        """
                        INSERT INTO issues (
                            run_id,
                            card_id,
                            position,
                            field,
                            status,
                            source,
                            card,
                            quote,
                            location,
                            reason,
                            action,
                            method
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        [run_id, card_id, issue_position, *values],
                    )
    finally:
        conn.close()

    return {"id": run_id, "created_at": created_at, **report}


def list_runs(db_path: str | Path) -> list[dict]:
    conn = _connect(db_path)
    try:
        rows = conn.execute(
            """
            SELECT
                id,
                created_at,
                cards_checked,
                cards_with_issues,
                cards_without_issues,
                issues,
                by_status,
                ai_runs.model AS ai_model
            FROM runs
            LEFT JOIN ai_runs ON ai_runs.run_id = runs.id
            ORDER BY id DESC
            """
        ).fetchall()
    finally:
        conn.close()
    return [
        {
            "id": row["id"],
            "created_at": row["created_at"],
            "summary": _summary_from_row(row),
            **({"ai_model": row["ai_model"]} if row["ai_model"] else {}),
        }
        for row in rows
    ]


def get_run(db_path: str | Path, run_id: int) -> dict | None:
    conn = _connect(db_path)
    try:
        row = conn.execute(
            """
            SELECT
                id,
                created_at,
                cards_checked,
                cards_with_issues,
                cards_without_issues,
                issues,
                by_status
            FROM runs
            WHERE id = ?
            """,
            (run_id,),
        ).fetchone()
        if row is None:
            return None

        ai = conn.execute(
            "SELECT model, results FROM ai_runs WHERE run_id = ?", (run_id,)
        ).fetchone()

        card_rows = conn.execute(
            """
            SELECT id, sku, supplier_line, card_line
            FROM cards
            WHERE run_id = ?
            ORDER BY position, id
            """,
            (run_id,),
        ).fetchall()

        issue_rows = conn.execute(
            """
            SELECT
                card_id,
                field,
                status,
                source,
                card,
                quote,
                location,
                reason,
                action,
                method
            FROM issues
            WHERE run_id = ?
            ORDER BY card_id, position, id
            """,
            (run_id,),
        ).fetchall()
    finally:
        conn.close()

    issues_by_card: dict[int, list[dict]] = {}
    for issue_row in issue_rows:
        issues_by_card.setdefault(issue_row["card_id"], []).append(
            {column: issue_row[column] for column in ISSUE_COLUMNS}
        )

    cards = [
        {
            "sku": card_row["sku"],
            "supplier_line": card_row["supplier_line"],
            "card_line": card_row["card_line"],
            "issues": issues_by_card.get(card_row["id"], []),
        }
        for card_row in card_rows
    ]

    return {
        "id": row["id"],
        "created_at": row["created_at"],
        "summary": _summary_from_row(row),
        "cards": cards,
        **({"ai": {"model": ai["model"], "results": json.loads(ai["results"])}} if ai else {}),
    }


__all__ = [
    "init_db",
    "utc_now",
    "save_report",
    "list_runs",
    "get_run",
]
