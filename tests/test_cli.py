from __future__ import annotations

import json
import subprocess
import sys

from tests.helpers import DEMO, ROOT, expected_rows, report_rows


def _run(*args):
    return subprocess.run(
        [sys.executable, "-B", "-m", "catalogguard", *map(str, args)],
        cwd=ROOT,
        capture_output=True,
        check=False,
    )


def test_cli_demo_a_prints_only_utf8_json():
    proc = _run(DEMO / "supplier.csv", DEMO / "cards.csv")
    assert proc.returncode == 0
    assert proc.stderr == b""
    report = json.loads(proc.stdout.decode("utf-8"))
    assert sorted(report_rows(report)) == sorted(expected_rows())
    assert report["summary"]["issues"] == 5
    assert report["summary"]["cards_with_issues"] == 5


def test_cli_errors_are_nonzero_without_traceback():
    missing = DEMO / "missing.csv"
    proc = _run(missing, DEMO / "cards.csv")
    assert proc.returncode != 0
    assert proc.stdout == b""
    error = proc.stderr.decode("utf-8")
    assert "Ошибка" in error and "missing.csv" in error
    assert "Traceback" not in error

    usage = _run()
    assert usage.returncode == 2
    assert usage.stdout == b""
    message = usage.stderr.decode("utf-8")
    assert "Использование" in message and "Traceback" not in message
