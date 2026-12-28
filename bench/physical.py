"""Actual physical-file intake/no-proof comparison and counterfactual proof subset.
Synthetic operator-confirmed metadata supplies order/arrival/sample only, never oracle
document reading. Tests local PDF text + image OCR, not Patram.
"""
from __future__ import annotations
import argparse,copy,json,time,hashlib
from pathlib import Path
from decimal import Decimal,InvalidOperation
from collections import Counter
from .run import ROOT,read,sha,dump,metric,get_evaluate
from kadi.intake import ingest,BY_TYPE

NUM={"quantity","quantity_in","quantity_out","quantity_lost","net_weight","deg","eg","quantity_made"}
def equivalent(k,a,b):
    if k in NUM:
        try:return Decimal(str(a))==Decimal(str(b))
        except InvalidOperation:return False
    if isinstance(a,list) or isinstance(b,list):
        def vals(v):return sorted(str(x).strip().casefold() for x in (v if isinstance(v,list) else str(v).split(",")))
        return vals(a)==vals(b)
    return " ".join(str(a).split()).casefold()==" ".join(str(b).split()).casefold()

def virtual(fields):
    return {k:{"value":v,"raw":str(v),"state":"READ","proof":"HUMAN_CONFIRMED",
            "human_correction":{"action":"confirm","reason":"Synthetic benchmark operator metadata only; not actual human validation","previous":None,"at":"2026-12-28"}} for k,v in (fields or {}).items()}

def compare_fields(doc,expected,proof_enabled):
    fields=doc.get("fields",{});out=[]
    aliases={"licence_type":"type"}
    for k in BY_TYPE.get(expected["type"],()):
        truth=expected["fields"].get(aliases.get(k,k))
        f=fields.get(k,{})
        read_=f.get("state")=="READ"
        accepted=read_ and (f.get("proof")=="GROUNDED" if proof_enabled else True)
        exact=truth is not None and read_ and equivalent(k,f.get("value"),truth)
        out.append({"field":k,"present":truth is not None,"truth":truth,"read":read_,
            "accepted":accepted,"correct":bool(exact),"state":f.get("state"),"proof":f.get("proof"),
            "read_value":f.get("value"),"raw":f.get("raw")})
    return out

def inspect_case(entry,proof):
    t0=time.monotonic();expected=read(entry["packet_file"]);gold={d["id"]:d for d in expected["documents"]}
    packet={"documents":[],"order":virtual(entry.get("order")),"arrival":virtual(entry.get("arrival"))}
    if entry.get("sample"):packet["sample"]=virtual(entry["sample"])
    rows=[];errors=[];n_unc=0
    for item in entry["documents"]:
        try:
            file=ROOT/item["path"];o=ingest(file,proof=proof)
            ds=o.get("documents",[o])
            if len(ds)!=1:errors.append({"id":item["id"],"error":"unexpected grouping","count":len(ds)})
            for d in ds:
                fields=compare_fields(d,gold[item["id"]],proof)
                rows.extend({**r,"expected_doc_id":item["id"],"file_type":file.suffix.lower(),
                             "expected_type":item["type"],"read_type":d.get("type")} for r in fields)
                n_unc+=d.get("unclassified_pages",0) if isinstance(d.get("unclassified_pages"),int) else len(d.get("unclassified_pages",[]))
                if not proof:
                    # EXPLICIT PROOF-BYPASS BASELINE, only for evaluation:
                    # use actual extracted READ values but skip proof gate.
                    d=copy.deepcopy(d)
                    for f in d.get("fields",{}).values():
                        if f.get("state")=="READ":f["proof"]="GROUNDED"
                packet["documents"].append(d)
        except Exception as e:errors.append({"id":item["id"],"error":f"{type(e).__name__}: {e}"})
    packet["unclassified_pages"]=n_unc
    outcome=get_evaluate()[0](packet)
    expected_label=read("data/answer_keys/demo_"+entry["id"]+".json")
    return {"id":entry["id"],"proof_enabled":proof,"expected_status":expected_label["expected_status"],
       "expected_rule":expected_label["expected_rule"],"status":outcome.get("status"),"findings":outcome.get("findings",[]),
       "field_rows":rows,"errors":errors,"elapsed_seconds":round(time.monotonic()-t0,3),
       "wrong_complete":bool(expected_label["broken"] and str(outcome.get("status")).startswith("CHAIN")),
       "intake_document_count":len(packet["documents"]),"file_count":len(entry["documents"])}

def summary(rs):
    fields=[r for p in rs for r in p["field_rows"]];present=[r for r in fields if r["present"]]
    accepted=[r for r in fields if r["accepted"]]
    return {"packets":len(rs),"actual_files":sum(p["file_count"] for p in rs),
       "elapsed_seconds":round(sum(p["elapsed_seconds"] for p in rs),3),
       "status_counts":dict(Counter(p["status"] for p in rs)),
       "wrong_complete":sum(p["wrong_complete"] for p in rs),
       "intake_errors":sum(len(p["errors"]) for p in rs),
       "actual_present_fields_read_exact":metric(sum(r["correct"] for r in present),len(present)),
       "accepted_field_accuracy":metric(sum(r["correct"] for r in accepted),len(accepted)),
       "accepted_present_coverage":metric(sum(r["accepted"] for r in present),len(present)),
       "proof_outcomes":dict(Counter(str(r["proof"]) for r in fields)),
       "by_file_type":{ft:{"fields":len(a),"accepted":sum(r["accepted"] for r in a),
          "correct_accepted":sum(r["accepted"] and r["correct"] for r in a)} for ft in sorted({r["file_type"] for r in fields}) for a in [[r for r in fields if r["file_type"]==ft]]}}

def run(proof_ids):
    manifest=read("data/demo/manifest.json")["demos"]
    paths=[ROOT/"kadi"/n for n in ("rules.py","intake.py","proof.py","reader.py")]+[Path(__file__),ROOT/"data/demo/manifest.json"]
    hashes={str(p.relative_to(ROOT)):sha(p) for p in paths}
    before=time.monotonic();no=[];yes=[]
    for p in manifest:
        no.append(inspect_case(p,False))
        print("no proof",p["id"],no[-1]["status"],no[-1]["elapsed_seconds"],flush=True)
    for p in manifest:
        if p["id"] in proof_ids:
            yes.append(inspect_case(p,True))
            print("proof",p["id"],yes[-1]["status"],yes[-1]["elapsed_seconds"],flush=True)
    after={str(p.relative_to(ROOT)):sha(p) for p in paths}
    return {"schema":"kadi_physical_intake_proof_subset_v1","source_hashes_before":hashes,"source_hashes_after":after,"source_hashes_unchanged":hashes==after,
       "elapsed_seconds":round(time.monotonic()-before,3),"no_proof":summary(no),"proof":summary(yes),
       "paired_no_proof":summary([r for r in no if r["id"] in proof_ids]),"rows_no_proof":no,"rows_proof":yes,
       "notes":["Actual synthetic physical files (PDF text layer and PNG OCR). Proof executes pixel cover/swap/control/zoom reader, not Patram.",
       "No-proof comparison deliberately bypasses gate for actually READ fields; never production evidence.","Synthetic operator-confirmed metadata supplied for order/arrival/sample; document values only from actual files.","Small preselected demo subset, not representative blind real-world field accuracy."]}

def main():
    p=argparse.ArgumentParser();p.add_argument("--proof",nargs="*",default=["complete","broken"])
    a=p.parse_args();o=run(a.proof);dump("results/physical_intake_subset.json",o)
    print(json.dumps({k:v for k,v in o.items() if not k.startswith("rows")},indent=2))
if __name__=="__main__":main()

