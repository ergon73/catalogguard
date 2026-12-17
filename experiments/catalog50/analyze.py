"""Replay the frozen run offline, check transport evidence and score exact issue keys."""
from collections import Counter
import csv
from hashlib import sha256
import json
from pathlib import Path
from statistics import median
from unittest.mock import patch

import httpx
import measure as m

HERE = Path(__file__).resolve().parent
MODES = ("local", "combined")


def csv_rows(name):
    with (HERE/name).open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream, delimiter=";"))


def keyset(sku, issues):
    return {(sku, item["field"], item["status"]) for item in issues}


def ratio(num, den):
    return num/den if den else None


def score(rows, mode):
    expected, found = set(), set()
    exact = clean = false_alarms = 0
    for row in rows:
        gold = row["label"]
        sku = row["sku"]
        truth = set() if gold["status"]=="ok" else {(sku,gold["field"],gold["status"])}
        predicted = keyset(sku, row[mode])
        expected.update(truth)
        found.update(predicted)
        exact += predicted == truth
        clean += not truth
        false_alarms += bool(predicted) and not truth
    tp, fp, fn = len(expected & found), len(found - expected), len(expected - found)
    return dict(cards=len(rows), gold=len(expected), found=len(found), tp=tp, fp=fp, fn=fn,
                precision=ratio(tp,tp+fp), recall=ratio(tp,tp+fn), f1=ratio(2*tp,2*tp+fp+fn),
                exact_cards=exact, exact_rate=ratio(exact,len(rows)), clean_cards=clean,
                clean_flagged=false_alarms, misses=sorted(expected-found), extras=sorted(found-expected))


def token_total(events, key):
    values=[event[key] for event in events if key in event]
    return {"count":len(values),"sum":sum(values) if values else None}


def analyze():
    trace=(HERE/"observations.jsonl").read_bytes()
    start,*groups,end=[json.loads(line) for line in trace.splitlines()]
    assert start["hashes"]==m.manifest()==json.loads((HERE/"manifest.json").read_text("utf8"))
    assert start["model"]==m.MODEL and end["calls"]==50 and end["stop"] is None
    assert len(groups)==9 and len(start["local_samples_ns"])==101
    assert median(start["local_samples_ns"])==start["median_ns"]
    gold={r["sku"]:r for r in csv_rows("labels.csv")}
    assert Counter(r["group"] for r in gold.values())==dict(clean=20,bullet=15,description=10,warranty=5)
    rows=[]
    events=[]
    seen=set()
    with patch.object(httpx.Client,"send",side_effect=AssertionError("network forbidden")) as guard:
        for i,(pair,group) in enumerate(zip(m.batches(),groups,strict=True),1):
            assert group["batch"]==i
            suppliers,cards=m.inputs.parse_pair(*pair)
            assert [c.sku for c in cards]==[e["sku"] for e in group["events"]]
            replies={e["sku"]:e for e in group["events"]}
            events.extend(group["events"])

            def replay(supplier,card):
                e=replies[card.sku]
                assert card.sku not in seen
                seen.add(card.sku)
                body=m.ai._payload(supplier,card)
                raw=httpx.Request("POST",m.ENDPOINT,json=body).content
                assert sha256(raw).hexdigest()==e["request_sha256"]
                assert e["http"]==200 and e["finish"]=="stop"
                assert e["response_model"]==m.MODEL.removesuffix("-cloud")
                return e["content"]

            for mode in MODES:
                report=m.rules.build_report(suppliers,cards)
                if mode=="combined":
                    report=m.ai.enrich(report,suppliers,cards,ask_fn=replay)
                assert report==group[mode],(mode,i)
            for original,a,b,result in zip(cards,group["local"]["cards"],group["combined"]["cards"],
                                           group["combined"]["ai"]["results"],strict=True):
                sku=original.sku
                assert sku==result["sku"]==a["sku"]==b["sku"]
                assert a["issues"]==[t for t in b["issues"] if t["method"]=="rules"]
                assert len(keyset(sku,b["issues"]))==len(b["issues"])
                for t in b["issues"]:
                    assert t["quote"] in getattr(original,t["location"])
                event=replies[sku]
                raw=json.loads(event["content"])["issues"] if result["status"]=="ok" else []
                rows.append(dict(sku=sku,batch=i,label=gold[sku],local=a["issues"],combined=b["issues"],
                                 status=result["status"],raw_ai=raw,input=event.get("prompt_eval_count"),
                                 cached=event.get("prompt_eval_cached_count"),output=event.get("eval_count"),
                                 elapsed_ns=event["elapsed_ns"]))
        assert not guard.called
    assert set(gold)==seen and len(rows)==len(seen)==50
    good=[r for r in rows if r["status"]=="ok"]
    counts={k:token_total(events,k) for k in ("prompt_eval_count","eval_count","prompt_eval_cached_count")}
    ms=sorted(e["elapsed_ns"]/1e6 for e in events)
    summary=dict(trace_sha256=sha256(trace).hexdigest(),model=m.MODEL,calls=len(events),accepted=len(good),
                 groups=len(groups),counts=counts,median_call_ms=median(ms),p95_call_ms=ms[47],
                 median_baseline_ns=start["median_ns"],raw_claims=sum(len(r["raw_ai"]) for r in rows),
                 added=sum(t["method"]=="ai" for r in rows for t in r["combined"]))
    for mode in MODES:
        summary[mode]=dict(overall=score(rows,mode),common=score(good,mode),
                           time_ns=sum(g[mode+"_ns"] for g in groups),
                           by_group={k:score([r for r in rows if r["label"]["group"]==k],mode)
                                     for k in ["clean","bullet","description","warranty"]})
    return summary,rows


if __name__=="__main__":
    if not __debug__:
        raise SystemExit("Run without -O to keep evidence checks enabled")
    stats,details=analyze()
    output=json.dumps(stats,indent=2,ensure_ascii=False)+"\n"
    target=HERE/"metrics.json"
    if target.exists():
        assert target.read_text("utf8")==output, "Results differ from the frozen metrics"
    else:
        target.write_text(output,encoding="utf8",newline="\n")
    for mode in MODES:
        print(mode,stats[mode]["overall"],stats[mode]["time_ns"]/1e9,"s")
    print(stats["counts"],"accepted",stats["accepted"],"calls",stats["calls"])
