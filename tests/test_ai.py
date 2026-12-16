"""Offline contract tests. No Ollama service or credentials required."""
import json
from io import BytesIO

import httpx
import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from catalogguard import ai
from catalogguard.inputs import parse_pair
from catalogguard.web import create_app
from tests.helpers import DEMO, card_row, make_cards, make_supplier, supplier_row

OPT_IN = {"X-CatalogGuard-AI": "1"}
QUOTE = "Короб полностью изготовлен из металла."
FINDING = dict(field="material", status="conflict", location="description",
               quote=QUOTE, reason="В описании металл, у поставщика текстиль.")


def result(sku, *items):
    return json.dumps({"sku": sku, "issues": items}, ensure_ascii=False)


def files(n=1, extra=False, material="Текстиль"):
    src = [supplier_row(sku=str(i), material=material) for i in range(n)]
    cards = [card_row(sku=str(i), description=QUOTE) for i in range(n + extra)]
    return {"supplier": ("s.csv", make_supplier(src)), "cards": ("c.csv", make_cards(cards))}


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def forbidden(*args):
        pytest.fail("A test tried to reach the network")
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", forbidden)


def test_enablement_and_default_no_calls(tmp_path):
    def fail(*args):
        pytest.fail("Local mode must not contact the provider")
    for enabled in (False, True):
        with TestClient(create_app(tmp_path/"local.db", ai_enabled=enabled, ask_fn=fail)) as app:
            assert app.get("/api/config").json()["ai_enabled"] is enabled
            assert "ai" not in app.post("/api/demo").json()
            assert "ai" not in app.post("/api/check", files=files()).json()
            if not enabled:
                assert app.post("/api/check", files=files(), headers=OPT_IN).status_code == 409
                assert app.post("/api/demo", headers=OPT_IN).status_code == 409


def test_seven_blocked_six_allowed_no_source_skipped(tmp_path):
    calls = []
    def reply(supplier, card):
        calls.append(card.sku)
        return result(card.sku, FINDING, FINDING)

    with TestClient(create_app(tmp_path/"limit.db", ai_enabled=True, ask_fn=reply)) as app:
        blocked = app.post("/api/check", headers=OPT_IN, files=files(7))
        assert blocked.status_code == 422 and calls == []
        assert app.get("/api/runs").json() == []
        accepted = app.post("/api/check", headers=OPT_IN, files=files(6, extra=True)).json()
        assert calls == list("012345")
        assert accepted["summary"]["issues"] == 7
        assert accepted["ai"]["results"][-1]["status"] == "skipped"
        assert all(len(c["issues"]) == 1 and c["issues"][0]["method"] == "rules"
                   for c in accepted["cards"])


@pytest.mark.parametrize("bad", [
    "invalid", "[]", '{"sku":"0","issues":[],"issues":[]}', result("other"), result("0", {}),
    result("0", {**FINDING, "location":"title"}), result("0", {**FINDING, "quote":"нет в тексте"}),
    result("0", {**FINDING, "reason":"\ud800"}), result("0", {**FINDING, "reason":" "}),
    result("0", {**FINDING, "field":"unknown"}), result("0", {**FINDING, "status":"ok"}),
    result("0", {**FINDING, "source":"invented"}), result("0", FINDING, {"partial":"x"}),
], ids=["json", "array", "duplicate-key", "sku", "shape", "wrong-column", "quote",
        "surrogate", "blank-reason", "field", "status", "extra-key", "partial"])
def test_invalid_reply_rejected_as_a_whole(bad):
    pair = files()
    suppliers, cards = parse_pair(pair["supplier"][1], pair["cards"][1])
    with pytest.raises(ValueError):
        ai.validate(bad, suppliers[0], cards[0])


def test_absent_fact_cannot_be_invented():
    pair = files(material="")
    suppliers, cards = parse_pair(pair["supplier"][1], pair["cards"][1])
    with pytest.raises(ValueError, match="недостаточно"):
        ai.validate(result("0", FINDING), suppliers[0], cards[0])


def test_transport_errors_coverage_history_and_xlsx(tmp_path, monkeypatch):
    calls = []
    def transport(self, request):
        assert str(request.url) == ai.URL and request.method == "POST"
        body = json.loads(request.content)
        assert body["model"] == ai.MODEL and body["stream"] is False
        data = json.loads(body["messages"][1]["content"])
        assert set(data) == {"sku", "facts", "title", "description"}
        assert set(data["facts"]) == {"material","color","width_cm","depth_cm","height_cm","pack_qty"}
        sku = data["sku"]
        calls.append(sku)
        if sku == "0":
            raise httpx.ReadTimeout("private-error",request=request)
        if sku == "1":
            return httpx.Response(403, text="private-error")
        if sku == "2":
            return httpx.Response(200, content=b"not json")
        if sku == "3":
            text = result(sku,{**FINDING, "quote":"выдумка"})
        elif sku == "4":
            raise httpx.ConnectError("private-error",request=request)
        else:
            text = result(sku, {**FINDING, "field":"color", "quote":"Чёрный короб",
                                "reason":"В описании чёрный, у поставщика белый"})
        return httpx.Response(200,json={"done":True,"message":{"content":text}})

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", transport)
    db = tmp_path / "ai.db"
    with TestClient(create_app(db, ai_enabled=True)) as app:
        mixed = files(6)
        mixed["cards"] = ("c.csv", make_cards([
            card_row(sku=str(i), description=QUOTE if i < 5 else "Чёрный короб")
            for i in range(6)
        ]))
        local = app.post("/api/check", files=mixed).json()
        response = app.post("/api/check", files=mixed, headers=OPT_IN)
        assert "private-error" not in response.text
        run = response.raise_for_status().json()
        assert calls == list("012345")
        assert [x["status"] for x in run["ai"]["results"]] == ["error"]*5 + ["ok"]
        assert run["summary"]["issues"] == 7
        for before, after in zip(local["cards"],run["cards"],strict=True):
            assert before["issues"] == [x for x in after["issues"] if x["method"] == "rules"]
        assert run["cards"][-1]["issues"][-1]["method"] == "ai"
    with TestClient(create_app(db, ai_enabled=False)) as app:
        assert app.get("/api/runs/1").json() == local
        assert app.get("/api/runs/2").json() == run
        assert app.get("/api/runs").json()[0]["ai_model"] == ai.MODEL
        book = load_workbook(BytesIO(app.get("/api/runs/2/xlsx").content))
        summary, cards, issues = book.worksheets
        assert summary["C7"].value == "Правила + ИИ"
        assert "1 из 6" in summary["C8"].value and summary["C22"].value == ai.MODEL
        assert summary["C23"].value == 1
        assert [c.value for c in cards["G"][5:]] == ["Ошибка"]*5+["Выполнена"]
        assert [c.value for c in cards["H"][5:]] == [x["message"] for x in run["ai"]["results"]]
        assert [c.value for c in issues["K"][5:]] == ["rules"]*6 + ["ai"]
        assert calls == list("012345")


def test_controlled_pair_without_provider(tmp_path):
    """Reproduce the expected comparison with a mock, independently of live inference."""
    data = DEMO / "ai"
    def stub(supplier, card):
        issues = [FINDING] if QUOTE in card.description else []
        return result(card.sku, *issues)

    with TestClient(create_app(tmp_path/"pair.db", ai_enabled=True, ask_fn=stub)) as app:
        for name in ("control", "changed"):
            inputs = {"supplier": ("s.csv", (data/"supplier.csv").read_bytes()),
                      "cards": ("c.csv", (data/f"{name}.csv").read_bytes())}
            local = app.post("/api/check", files=inputs).raise_for_status().json()
            checked = app.post("/api/check", files=inputs, headers=OPT_IN).raise_for_status().json()
            assert local["summary"]["issues"] == 0
            assert checked["ai"]["results"][0]["status"] == "ok"
            assert checked["summary"]["issues"] == int(name == "changed")
            if name == "changed":
                item, = checked["cards"][0]["issues"]
                assert (item["quote"], item["source"], item["method"]) == (QUOTE, "Текстиль", "ai")
