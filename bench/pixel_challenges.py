"""Small preselected actual pixel-counterfactual challenge, separate from 5k text baseline."""
from __future__ import annotations
import argparse,copy,json,time
from pathlib import Path
from collections import Counter
import fitz
from PIL import Image
from kadi.intake import ingest
from kadi.proof import prove_field
from .run import ROOT,read,sha,dump,metric

def run(per_mode=2):
    qs=read("data/synthetic/proof_inputs.json");ys={r["id"]:r for r in read("data/answer_keys/proof_values.json")}
    packets={r["id"]:r["packet"]["split"] for r in read("data/synthetic/packets.json")}
    # Preselect first per-mode challenges on each split; deterministic, no results used.
    chosen=[];counts=Counter()
    for q in qs:
        y=ys[q["id"]];key=(packets[q["packet_id"]],y["mode"])
        if counts[key]<per_mode:
            chosen.append(q);counts[key]+=1
    paths=[ROOT/"kadi/intake.py",ROOT/"kadi/proof.py",ROOT/"kadi/reader.py",Path(__file__)]
    before={str(p.relative_to(ROOT)):sha(p) for p in paths}
    rows=[];t0=time.monotonic()
    for q in chosen:
        y=ys[q["id"]]
        try:
            with fitz.open(ROOT/q["file"]) as full:
                p=full[q["page"]-1]
                pix=p.get_pixmap(matrix=fitz.Matrix(2,2),alpha=False)
                im=Image.frombytes("RGB",(pix.width,pix.height),pix.samples)
                mini=fitz.open();mini.insert_pdf(full,from_page=q["page"]-1,to_page=q["page"]-1)
                blob=mini.tobytes(garbage=3,deflate=True);mini.close()
            d=ingest(blob,filename="challenge.pdf",proof=False)
            field=copy.deepcopy(d.get("fields",{}).get(q["field"],{}))
            # Model proposal may be wrong. Inject proposal raw text only, preserving
            # actual located source box if it exists. No answer used for reading.
            if q["candidate"]!=field.get("raw"):
                field["raw"]=q["candidate"];field["value"]=q["candidate"]
            proof=prove_field(q["field"],field,{1:im})
            accepted=proof.get("proof")=="GROUNDED"
            rows.append({"id":q["id"],"split":packets[q["packet_id"]],"mode":y["mode"],
                "state":field.get("state"),"proof":proof.get("proof"),
                "accepted":accepted,"expected_supported":y["expected_candidate_supported"],
                "classification_correct":accepted==y["expected_candidate_supported"],
                "details":proof.get("proof_details",{})})
        except Exception as e:
            rows.append({"id":q["id"],"split":packets[q["packet_id"]],"mode":y["mode"],
                "accepted":False,"expected_supported":y["expected_candidate_supported"],"error":f"{type(e).__name__}: {e}"})
    after={str(p.relative_to(ROOT)):sha(p) for p in paths}
    accepted=[r for r in rows if r["accepted"]];present=[r for r in rows if r["mode"]=="present"];bad=[r for r in rows if r["mode"]!="present"]
    return {"schema":"kadi_actual_pixel_candidate_subset_v1","mode":"Actual local RapidOCR pixel rereads, NOT Patram",
        "source_hashes_before":before,"source_hashes_after":after,"source_hashes_unchanged":before==after,
        "elapsed_seconds":round(time.monotonic()-t0,3),"challenges":len(rows),
        "accepted_accuracy":metric(sum(r["expected_supported"] for r in accepted),len(accepted)),
        "present_coverage":metric(sum(r["accepted"] for r in present),len(present)),
        "wrong_or_absent_accepted":metric(sum(r["accepted"] for r in bad),len(bad)),
        "outcomes":dict(Counter(str(r.get("proof","error")) for r in rows)),
        "errors":sum("error" in r for r in rows),"rows":rows,
        "note":"Preselected tiny actual proof subset (each split and candidate class); text layer locates source, OCR sees edited pixel crops. A wrong proposal may be rejected before OCR when unlocated. Not real-world calibration."}

def main():
    p=argparse.ArgumentParser();p.add_argument("--per-mode",type=int,default=2);a=p.parse_args()
    o=run(a.per_mode);dump("results/pixel_proof_subset.json",o)
    print(json.dumps({k:v for k,v in o.items() if k!="rows"},indent=2))
if __name__=="__main__":main()

