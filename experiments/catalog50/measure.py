"""One explicit, metered run of the committed synthetic fixture. No network on import."""
from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
from hashlib import sha256
import io
import json
from pathlib import Path
import platform
import statistics
import sys
import time
from unittest.mock import patch

import httpx

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from catalogguard import ai, inputs, rules

MODEL = "deepseek-v4.1-flash:1214-cloud"
ENDPOINT = "http://127.0.0.1:11434/api/chat"
COUNTERS = ("prompt_eval_count", "eval_count", "prompt_eval_cached_count",
            "total_duration", "prompt_eval_duration", "eval_duration")
SOURCES = ("catalogguard/ai.py", "catalogguard/inputs.py", "catalogguard/rules.py",
           "experiments/catalog50/supplier.csv", "experiments/catalog50/cards.csv",
           "experiments/catalog50/labels.csv", "experiments/catalog50/PROTOCOL.md")
clock = time.perf_counter_ns


def manifest():
    return {f: sha256((ROOT / f).read_bytes()).hexdigest() for f in SOURCES}


def batches():
    """Only the supplier and card CSVs enter either method."""
    def read(name):
        with (HERE / name).open(encoding="utf-8-sig", newline="") as stream:
            return list(csv.reader(stream, delimiter=";"))

    def encode(rows):
        buf = io.StringIO(newline="")
        csv.writer(buf, delimiter=";", lineterminator="\n").writerows(rows)
        return buf.getvalue().encode()

    sh, *supplier = read("supplier.csv")
    ch, *cards = read("cards.csv")
    if len(cards) != 50 or len(supplier) != 50 or ai.MAX_MATCHED != 6:
        raise ValueError("Unexpected experiment size")
    inputs.parse_pair(encode([sh, *supplier]), encode([ch, *cards]))
    for start in range(0, 50, 6):
        group = cards[start:start+6]
        keys = {r[0] for r in group}
        facts = [r for r in supplier if r[0] in keys]
        if len(facts) != len(group):
            raise ValueError("Unmatched SKU")
        yield encode([sh, *facts]), encode([ch, *group])


def timed(pair, ask=None):
    start = clock()
    supplier, cards = inputs.parse_pair(*pair)
    report = rules.build_report(supplier, cards)
    if ask is not None:
        report = ai.enrich(report, supplier, cards, ask_fn=ask)
    return report, clock() - start


def run(output):
    if ai.MODEL != MODEL or ai.URL != ENDPOINT:
        raise ValueError("Unexpected model or endpoint")
    hashes = manifest()
    if hashes != json.loads((HERE / "manifest.json").read_text("utf8")):
        raise ValueError("The benchmark fixture or implementation changed")
    groups = list(batches())
    local_samples = [sum(timed(pair)[1] for pair in groups) for _ in range(101)]
    called, streak, stop = set(), 0, None

    with output.open("x", encoding="utf8", newline="\n") as stream:
        def save(obj):
            stream.write(json.dumps(obj, ensure_ascii=False) + "\n")
            stream.flush()

        save(dict(kind="start", utc=datetime.now(timezone.utc).isoformat(),
                  python=platform.python_version(), model=MODEL, hashes=hashes,
                  local_samples_ns=local_samples, median_ns=statistics.median(local_samples)))

        for index, pair in enumerate(groups, 1):
            events = []
            def observed(supplier, card):
                nonlocal streak, stop
                if stop or len(called) >= 50 or card.sku in called:
                    raise RuntimeError("Request guard")
                called.add(card.sku)
                event = dict(sku=card.sku, utc=datetime.now(timezone.utc).isoformat())
                events.append(event)
                original = httpx.Client.send

                def meter(client, req, **kwargs):
                    if req.method != "POST" or str(req.url) != ENDPOINT or "request_sha256" in event:
                        raise RuntimeError("Unexpected provider call")
                    body = json.loads(req.content)
                    payload = json.loads(body["messages"][1]["content"])
                    if set(payload) != {"sku", "facts", "title", "description"} or payload["sku"] != card.sku:
                        raise RuntimeError("Unexpected request fields")
                    event["request_sha256"] = sha256(req.content).hexdigest()
                    response = original(client, req, **kwargs)
                    event["http"] = response.status_code
                    if response.is_success:
                        meta = response.json()
                        event.update({k: meta[k] for k in COUNTERS if type(meta.get(k)) is int})
                        event["response_model"] = meta.get("model")
                        event["finish"] = meta.get("done_reason")
                    return response

                # Instrument the actual HTTP transport. Neither prompt nor options are changed.
                with patch.object(httpx.Client, "send", meter):
                    t = clock()
                    try:
                        text = ai.ask(supplier, card)
                        event["content"] = text
                        streak = 0
                        return text
                    except Exception as exc:
                        streak += 1
                        event["error"] = type(exc).__name__
                        if event.get("http") in (401, 402, 403, 429) or streak >= 3:
                            stop = "provider_limit_or_repeated_failure"
                        raise
                    finally:
                        event["elapsed_ns"] = clock() - t

            local, local_ns = timed(pair)
            hybrid, hybrid_ns = timed(pair, observed)
            save(dict(kind="batch", batch=index, local_ns=local_ns, combined_ns=hybrid_ns,
                      events=events, local=local, combined=hybrid))
            print(index, len(called), [e.get("http") for e in events],
                  [e.get("prompt_eval_count") for e in events],
                  [e.get("eval_count") for e in events], flush=True)
            if stop:
                break
        save(dict(kind="end", utc=datetime.now(timezone.utc).isoformat(), calls=len(called), stop=stop))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live-50", required=True, type=Path, metavar="NEW.jsonl",
                        help="Use Ollama Cloud quota for up to 50 calls. Never repeat a partial run.")
    run(parser.parse_args().live_50)
