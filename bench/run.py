"""KadiBench: run the rule-engine oracle logic, text-location checks, real intake subset.

No Patram calls. Synthetic oracle logic and actual file reading are separate.
"""
from __future__ import annotations
import argparse
from collections import Counter,defaultdict
import importlib
import hashlib
import json
import math
from pathlib import Path
import time
import fitz

ROOT=Path(__file__).resolve().parents[1]
def read(p):return json.loads((ROOT/p).read_text(encoding="utf-8-sig"))
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def dump(p,x):
    p=ROOT/p;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(x,indent=2)+"\n",encoding="utf-8")

def metric(k,n):
    if not n:return {"count":k,"n":n,"rate":None,"wilson95":None}
    z=1.95996398454;p=k/n;d=1+z*z/n
    c=(p+z*z/(2*n))/d;r=z*math.sqrt(p*(1-p)/n+z*z/(4*n*n))/d
    return {"count":k,"n":n,"rate":p,"wilson95":[0.0 if not k else max(0,c-r),1.0 if k==n else min(1,c+r)]}

def get_evaluate():
    for name in ("kadi.rules","kadi.core.rules","core.rules","kadi.domain"):
        try:
            m=importlib.import_module(name)
            if hasattr(m,"evaluate"):return m.evaluate,Path(m.__file__)
        except ImportError:continue
    raise ImportError("Kadi rule engine evaluate() not found")

def complete(s):return str(s).upper().startswith("CHAIN")
def hold(s):return str(s).upper().startswith("HOLD")
def needs(s):return "NEEDS A PERSON" in str(s).upper()

def certificate_only(packet):
    """Certificate-only screen, not release: intentionally no chain/physical checks."""
    coa=next((d["fields"] for d in packet["documents"] if d["type"]=="coa"),None)
    if not coa:return False
    try:
        return bool(coa.get("original_maker") and coa.get("issuer")==coa["original_maker"] and
             coa.get("product")==packet["order"]["product"] and coa.get("grade")==packet["order"]["grade"] and
             float(coa["deg"])<=0.10 and float(coa["eg"])<=0.10 and
             coa["made_on"]<=packet["arrival"]["date"]<=coa["expiry"])
    except (ValueError,TypeError,KeyError):return False

def score(rows):
    n=len(rows);bad=[r for r in rows if r["broken"]];good=[r for r in rows if not r["broken"]]
    return {"packets":n,"clean":len(good),"broken":len(bad),
      "broken_marked_complete":metric(sum(complete(r.get("status")) for r in bad),len(bad)),
      "correct_planted_rule":metric(sum(r.get("rule_found",False) for r in bad),len(bad)),
      "correct_planted_rule_and_link":metric(sum(r.get("rule_found_with_link",False) for r in bad),len(bad)),
      "clean_wrongly_hold":metric(sum(hold(r.get("status")) for r in good),len(good)),
      "clean_needs_person":metric(sum(needs(r.get("status")) for r in good),len(good)),
      "broken_needs_person":metric(sum(needs(r.get("status")) for r in bad),len(bad)),
      "clean_complete":metric(sum(complete(r.get("status")) for r in good),len(good)),
      "certificate_only_broken_pass":metric(sum(r.get("certificate_only_pass",False) for r in bad),len(bad)),
      "certificate_only_clean_pass":metric(sum(r.get("certificate_only_pass",False) for r in good),len(good)),
      "exceptions":sum(r.get("error") is not None for r in rows),
      "break_categories":{k:{"n":len(rs),"found":sum(r.get("rule_found",False) for r in rs),
                             "marked_complete":sum(complete(r.get("status")) for r in rs),
                             "statuses":dict(Counter(str(r.get("status")) for r in rs))}
          for k in sorted({r["break_type"] for r in bad})
          for rs in [[r for r in bad if r["break_type"]==k]]}}

def oracle_logic():
    ev,path=get_evaluate()
    manifest=read("data/synthetic/manifest.json")
    for key,p in (("packet_input_sha","data/synthetic/packets.json"),("answer_sha","data/answer_keys/packets.json")):
        if sha(ROOT/p)!=manifest[key]:raise ValueError("corpus hash mismatch "+p)
    inputs=read("data/synthetic/packets.json");labels={x["id"]:x for x in read("data/answer_keys/packets.json")}
    before=sha(path);start=time.monotonic();rows=[]
    if set(labels)!={x["id"] for x in inputs}:raise ValueError("packet roster mismatch")
    for x in inputs:
        y=labels[x["id"]];p=x["packet"]
        try:
            if not p.get("synthetic_oracle"):raise ValueError("oracle marker required")
            outcome=ev(p)
            matches=[f for f in outcome.get("findings",[]) if f.get("rule")==y["expected_rule"]]
            rows.append({**y,"status":outcome.get("status"),"rule_found":bool(matches),
                "rule_found_with_link":any(f.get("link") for f in matches),
                "findings":[{"rule":f.get("rule"),"severity":f.get("severity"),"link":f.get("link"),"message":f.get("message")} for f in outcome.get("findings",[])],
                "certificate_only_pass":certificate_only(p)})
        except Exception as exc:
            rows.append({**y,"status":"EXCEPTION","error":f"{type(exc).__name__}: {exc}"})
    after=sha(path)
    out={"schema":"kadi_logic_oracle_benchmark_v1","mode":"perfect synthetic field inputs only; not OCR or Patram accuracy",
       "seed":manifest["seed"],"source_file":str(path.relative_to(ROOT)),"source_hash_before":before,"source_hash_after":after,
       "hashes_unchanged":before==after,"manifest":manifest,"elapsed_seconds":round(time.monotonic()-start,3),
       "overall":score(rows),"splits":{k:score([r for r in rows if r["split"]==k]) for k in ("development","calibration","test")},
       "rows":rows,"notes":["Labels never passed to rule engine.","Certificate-only baseline screens certificate fields; it is intentionally not traceability or safe/release decision.","No-proof vs proof model ablation cannot be inferred from perfect readings; use measured actual-file subset separately."]}
    return out

def text_location():
    """Actual PDF text-layer presence baseline, not cover/swap/zoom proof."""
    inputs=read("data/synthetic/proof_inputs.json");truth={x["id"]:x for x in read("data/answer_keys/proof_values.json")}
    manifest=read("data/synthetic/manifest.json")
    if sha(ROOT/"data/synthetic/proof_inputs.json")!=manifest["proof_input_sha"] or sha(ROOT/"data/answer_keys/proof_values.json")!=manifest["proof_answer_sha"]:
        raise ValueError("proof input hash mismatch")
    rows=[];start=time.monotonic();current=None;pdf=None;page_cache={}
    try:
        for q in inputs:
            if current!=q["file"]:
                if pdf:pdf.close()
                current=q["file"];pdf=fitz.open(ROOT/current);page_cache={}
            if q["page"] not in page_cache:page_cache[q["page"]]=pdf[q["page"]-1].get_text()
            text=page_cache[q["page"]]
            field={"deg":"DEG","eg":"EG"}.get(q["field"],q["field"].replace("_"," ").title())
            candidate=q["candidate"]
            located=any(line.strip()==f"{field}: {candidate}" for line in text.splitlines())
            y=truth[q["id"]]
            rows.append({"id":q["id"],"mode":y["mode"],"supported":located,"correct":located==y["expected_candidate_supported"]})
    finally:
        if pdf:pdf.close()
    return {"schema":"kadi_actual_pdf_text_location_baseline_v1","challenges":len(rows),
       "correct":metric(sum(r["correct"] for r in rows),len(rows)),
       "by_mode":{k:metric(sum(r["correct"] for r in rows if r["mode"]==k),sum(r["mode"]==k for r in rows)) for k in ("present","wrong","absent")},
       "elapsed_seconds":round(time.monotonic()-start,3),"note":"Actual generated PDF text searched for exact visible label:value; NOT Patram, optical OCR, causal proof, or proof of document authenticity.",
       "rows":rows}

def main():
    p=argparse.ArgumentParser();p.add_argument("--phase",choices=("logic","location","all"),default="all")
    a=p.parse_args()
    if a.phase in ("logic","all"):
        o=oracle_logic();dump("results/logic_oracle.json",o);print(json.dumps({k:v for k,v in o.items() if k!="rows"},indent=2))
    if a.phase in ("location","all"):
        o=text_location();dump("results/pdf_location_baseline.json",o);print(json.dumps({k:v for k,v in o.items() if k!="rows"},indent=2))
if __name__=="__main__":main()

