"""Isolated browser fixture. No Ollama connection and no production database."""
import json
import os
from pathlib import Path
import time

import httpx

from catalogguard import ai
from catalogguard.web import create_app


def simulated_answer(supplier, card):
    # A deliberately slow first reply makes the busy indicator observable.
    if card.sku == "ORG-003":
        time.sleep(0.35)
        raise httpx.ReadTimeout("simulated timeout")
    if card.sku == "CG-001":
        raise httpx.HTTPStatusError(
            "simulated refusal", request=httpx.Request("POST", "http://localhost"),
            response=httpx.Response(403),
        )
    if card.sku == "CG-002":
        return "invalid JSON"
    issues = []
    if card.sku == "CG-004":
        issues.append(dict(field="color", status="conflict", location="title",
                           quote="Отсутствующая фраза", reason="Тест цитаты"))
    return json.dumps({"sku": card.sku, "issues": issues}, ensure_ascii=False)


# Loaded only in the isolated Playwright server process. Label both UI and exports.
db = Path(os.environ["CG_SIMULATION_DB"])
ai.MODEL = "ИМИТАЦИЯ ОТВЕТОВ API"
app = create_app(db, ai_enabled=True, ask_fn=simulated_answer)
