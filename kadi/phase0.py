"""Kadi Phase 0: actual local Patram reading + proof, scored against separately authored labels.

No request/download by default. See docs/PATRAM.md and docs/VALIDATION.md.
"""
from __future__ import annotations
import argparse, hashlib, json, math, re, sys, time, unicodedata
from collections import Counter
from pathlib import Path
from datetime import datetime, timezone
from .patram import PatramReader, PatramConfig
STATES={"READ","NOT_ON_PAGE","UNREADABLE"}
ROSTER_KEYS={"id","source_class","source_url","path","sha256","supplier_group","layout_group","split","analysis_permission","fields"}
FIELD_KEYS={"field","page","state","text"}
MAX_BYTES=50*1024*1024
MAX_PAGES=20

def digest_file(path):
    h=hashlib.sha256()
    with path.open("rb") as f:
        for b in iter(lambda:f.read(1024*1024),b""):h.update(b)
    return h.hexdigest()

def canonical(s):
    if not isinstance(s,str):return s
    return " ".join(unicodedata.normalize("NFKC",s).split())

def load_manifest(path,*,allow_pilot=False):
    base=path.resolve().parent
    obj=json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(obj,dict) or set(obj)!={"schema","documents"} or obj["schema"]!="kadi_phase0_v1" or not isinstance(obj["documents"],list):
        raise ValueError("manifest schema must be kadi_phase0_v1 with documents array")
    rows=obj["documents"]; seen=set(); seen_hash=set();groups={};real=0
    for d in rows:
        if not isinstance(d,dict) or set(d)!=ROSTER_KEYS:raise ValueError("invalid document entry")
        if not isinstance(d["id"],str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}",d["id"]) or d["id"] in seen:raise ValueError("duplicate or missing id")
        seen.add(d["id"])
        p=(base/d["path"]).resolve()
        # A manifest points to files beneath its own approved data directory only.
        if not p.is_relative_to(base) or not p.is_file() or p.suffix.lower() not in {".pdf",".jpg",".jpeg",".png"}:
            raise ValueError("document path missing/outside manifest folder or unsupported")
        if p.stat().st_size<=0 or p.stat().st_size>MAX_BYTES:raise ValueError("document byte limit")
        sha=digest_file(p)
        if sha!=d["sha256"] or sha in seen_hash:raise ValueError("document hash mismatch or duplicate bytes")
        seen_hash.add(sha)
        if d["analysis_permission"] is not True:raise ValueError("explicit document-analysis permission required")
        if d["source_class"] not in {"public","permitted","synthetic"}:raise ValueError("unknown document source class")
        if d["source_class"]=="public" and (not isinstance(d["source_url"],str) or not d["source_url"].startswith("https://")):
            raise ValueError("public document original HTTPS URL required")
        if d["source_class"]!="synthetic":real+=1
        if d["split"] not in {"development","calibration","test"}:raise ValueError("invalid split")
        for kind in ("supplier_group","layout_group"):
            value=d[kind]
            if not isinstance(value,str) or not value.strip():raise ValueError("supplier/layout group required")
            group=(kind,value.casefold())
            if group in groups and groups[group]!=d["split"]:raise ValueError("supplier or layout leakage between splits")
            groups[group]=d["split"]
        if not isinstance(d["fields"],list) or not d["fields"]:raise ValueError("empty fields")
        seen_fields=set()
        for f in d["fields"]:
            if not isinstance(f,dict) or set(f)!=FIELD_KEYS:raise ValueError("invalid field schema")
            if not isinstance(f["field"],str) or not re.fullmatch(r"[A-Za-z0-9_ -]{1,120}",f["field"]) or type(f["page"]) is not int or f["page"]<1:
                raise ValueError("invalid field/page")
            if (f["field"],f["page"]) in seen_fields:raise ValueError("duplicate field/page")
            seen_fields.add((f["field"],f["page"]))
            if not isinstance(f["state"],str) or f["state"] not in STATES:raise ValueError("invalid expected state")
            if f["state"]=="READ":
                if not isinstance(f["text"],str) or not f["text"].strip():raise ValueError("READ label must be literal text")
            elif f["text"] is not None:raise ValueError("abstained labels must have null text")
        d["_local_path"]=str(p);d["_observed_sha256"]=sha
    if not allow_pilot and real<30:raise ValueError(f"Phase0 gate requires >=30 real (public or permitted) distinct CoAs, found {real}; pilot may use less")
    if not rows:raise ValueError("no documents")
    return rows

def _pdf_page_render_and_lines(p):
    """Original render and exact character positions. No answer key used."""
    import fitz
    from PIL import Image
    images={};lines={}
    with fitz.open(p) as doc:
        if not 1<=len(doc)<=MAX_PAGES:raise ValueError("PDF page limit")
        for i,page in enumerate(doc,1):
            # Render coordinate frame explicitly based on page rectangle.
            if page.rotation!=0:
                # Rotated PDF text coordinates differ from raster; don't claim locations until transformed.
                text_lines=[]
            else:
                text_lines=[]
                for block in page.get_text("rawdict").get("blocks",[]):
                    if block.get("type")!=0:continue
                    for line in block.get("lines",[]):
                        chars=[c for span in line.get("spans",[]) for c in span.get("chars",[])]
                        literal="".join(c["c"] for c in chars)
                        if literal:
                            text_lines.append((literal,chars,line["bbox"],page.rect))
            # Scale capped to prevent oversize rasters.
            m=min(2.0,math.sqrt(12_000_000/(max(1,page.rect.width*page.rect.height))))
            px=page.get_pixmap(matrix=fitz.Matrix(m,m),alpha=False,colorspace=fitz.csRGB)
            images[i]=Image.frombytes("RGB",(px.width,px.height),px.samples)
            lines[i]=text_lines
    return images,lines

def _images(p):
    if p.suffix.lower()==".pdf":return _pdf_page_render_and_lines(p)
    from PIL import Image
    with Image.open(p) as im:
        if im.width*im.height>16_000_000:raise ValueError("image pixel limit")
        copy=im.convert("RGB")
    # Image-only localization is intentionally not fabricated; proof remains UNLOCATED absent a trusted detector.
    return {1:copy},{1:[]}

def _norm_bbox(bb,page_rect):
    return [max(0.,min(1.,(bb[0]-page_rect.x0)/page_rect.width)),
            max(0.,min(1.,(bb[1]-page_rect.y0)/page_rect.height)),
            max(0.,min(1.,(bb[2]-page_rect.x0)/page_rect.width)),
            max(0.,min(1.,(bb[3]-page_rect.y0)/page_rect.height))]

def locate_candidate(candidate,lines):
    if not isinstance(candidate,str) or not candidate:return []
    result=[]
    for page,items in lines.items():
        for line,chars,line_box,rect in items:
            start=0
            while True:
                at=line.find(candidate,start)
                if at<0:break
                end=at+len(candidate);start=end
                # Exact contiguous chars; no fuzzy fabricated position.
                if len(chars)!=len(line) or end>len(chars):continue
                boxes=[c["bbox"] for c in chars[at:end]]
                if not boxes:continue
                bbox=[min(b[0] for b in boxes),min(b[1] for b in boxes),
                      max(b[2] for b in boxes),max(b[3] for b in boxes)]
                box=_norm_bbox(bbox,rect)
                if box[0]>=box[2] or box[1]>=box[3]:continue
                result.append({"page":page,"box":box,"line_box":_norm_bbox(line_box,rect),
                               "line_text":line,"start":at,"end":end,"locator":"pdf-characters"})
    return result

def wilson(k,n):
    if not n:return None
    z=1.959963984540054; p=k/n; denom=1+z*z/n
    c=(p+z*z/(2*n))/denom; d=z*math.sqrt(p*(1-p)/n+z*z/(4*n*n))/denom
    return [max(0,c-d),min(1,c+d)]

def _score(rows):
    n=len(rows);performed=sum(bool(x["performed_inference"]) for x in rows)
    correct=sum(x["correct_reading"] for x in rows)
    accepted=[x for x in rows if x["proof"]=="GROUNDED" and x["state"]=="READ"]
    good=sum(x["correct_reading"] for x in accepted)
    correct_read=[x for x in rows if x["correct_reading"] and x["expected_state"]=="READ"]
    wrong_read=[x for x in rows if not x["correct_reading"] and x["state"]=="READ"]
    rejected_wrong=sum(x["proof"]!="GROUNDED" for x in wrong_read)
    rejected_correct=sum(x["proof"]!="GROUNDED" for x in correct_read)
    return {"attempted_fields":n,"actual_model_inferences":performed,"correct_readings":correct,
            "reading_accuracy_wilson95":wilson(correct,n),"accepted":len(accepted),
            "accepted_correct":good,"accepted_wrong":len(accepted)-good,
            "accepted_accuracy_wilson95":wilson(good,len(accepted)),
            "accepted_coverage_wilson95":wilson(len(accepted),n),
            "correct_read_values_rejected":rejected_correct,"correct_read_values":len(correct_read),
            "wrong_read_values_rejected":rejected_wrong,"wrong_read_values":len(wrong_read),
            "proof_counts":dict(Counter(x["proof"] for x in rows)),"state_counts":dict(Counter(x["state"] for x in rows))}

def run(manifest,output,*,allow_pilot=False,run_real=False,max_fields=None):
    manifest=Path(manifest);output=Path(output);start=time.perf_counter()
    report={"schema":"kadi_phase0_receipt_v1","timestamp_utc":datetime.now(timezone.utc).isoformat(),
            "status":"BLOCKED","performed_model_inference":False,"phase0_gate":"NO_GO",
            "phase0_gate_reason":"Real reading and proof/calibration gates not established.",
            "scope":"Real model reading only when explicitly enabled. Correct proof behavior is not evidence of material authenticity.",
            "rows":[]}
    try:
        report["manifest_sha256"]=digest_file(manifest)
        docs=load_manifest(manifest,allow_pilot=allow_pilot)
        report["documents"]=len(docs)
        report["real_documents"]=sum(d["source_class"]!="synthetic" for d in docs)
        report["requested_fields"]=sum(len(d["fields"]) for d in docs)
        if not run_real:
            report["status"]="PREFLIGHT_ONLY";report["reason"]="--run-real absent; no model invocation";return report
        cfg=PatramConfig.from_env();cfg.validate()
        if cfg.backend=="disabled":raise ValueError("Patram backend disabled")
        if cfg.raw_log_dir is None:raise ValueError("raw response receipts are required")
        from .proof import prove_field
        reader=PatramReader(cfg)
        if type(max_fields) is not int and max_fields is not None:raise ValueError("max fields invalid")
        if max_fields is not None and max_fields<1:raise ValueError("max fields invalid")
        report["backend"]=cfg.backend
        for d in docs:
            imgs,lines=_images(Path(d["_local_path"]))
            for f in d["fields"]:
                if max_fields is not None and len(report["rows"])>=max_fields:break
                if f["page"] not in imgs:raise ValueError("field page outside document")
                # Expected answer/state are only accessed AFTER baseline/proof calls.
                baseline=reader.read(imgs[f["page"]],f["field"])
                proof_code="UNLOCATED"
                details={}
                if baseline.state=="READ" and baseline.text:
                    locations=locate_candidate(baseline.text,lines)
                    if locations:
                        primary=next((x for x in locations if x["page"]==f["page"]),None)
                        if primary is not None:
                            candidate={"raw":baseline.text,"value":baseline.text,"state":"READ",
                                       "page":primary["page"],"box":primary["box"],"locations":locations}
                            proof_dir=output.parent/"phase0_proof";proof_dir.mkdir(parents=True,exist_ok=True)
                            pr=prove_field(f["field"],candidate,imgs,artifact_dir=proof_dir,
                                           prefix=d["id"]+"-"+str(len(report["rows"])),reader=reader)
                            proof_code=pr.get("proof","UNLOCATED");details=pr.get("proof_details",{})
                exact=baseline.state==f["state"] and (f["state"]!="READ" or canonical(baseline.text)==canonical(f["text"]))
                report["rows"].append({"doc_id":d["id"],"split":d["split"],"source_class":d["source_class"],
                    "source_sha256":d["_observed_sha256"],"field":f["field"],"page":f["page"],
                    "state":baseline.state,"text":baseline.text,"raw":baseline.raw,
                    "receipt":baseline.receipt,"performed_inference":bool(baseline.receipt.get("performed_inference")),
                    "expected_state":f["state"],"expected_text":f["text"],"correct_reading":bool(exact),
                    "proof":proof_code,"proof_details":details})
            if max_fields is not None and len(report["rows"])>=max_fields:break
        report["metrics"]=_score(report["rows"])
        report["performed_model_inference"]=bool(report["metrics"]["actual_model_inferences"])
        report["status"]="MEASURED" if report["performed_model_inference"] else "BLOCKED"
        if not report["performed_model_inference"]:report["reason"]="no actual model inference completed"
        # Do not declare gate automatically: requires predeclared separate calibration/test error thresholds,
        # acceptable true-value rejection and domain expert confirmation.
        return report
    except Exception as exc:
        report["status"]="BLOCKED" if not report["rows"] else "PARTIAL"
        report["reason"]=str(exc) if isinstance(exc,ValueError) else type(exc).__name__
        return report
    finally:
        if report["rows"] and "metrics" not in report:report["metrics"]=_score(report["rows"])
        report["performed_model_inference"]=bool(report.get("metrics",{}).get("actual_model_inferences",0))
        report["elapsed_seconds"]=round(time.perf_counter()-start,6)
        output.parent.mkdir(parents=True,exist_ok=True)
        output.write_text(json.dumps(report,ensure_ascii=False,indent=2,default=str)+"\n",encoding="utf-8")

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--manifest",type=Path,default=Path("data/public_index/phase0_manifest.json"))
    p.add_argument("--output",type=Path,default=Path("results/phase0_receipt.json"))
    p.add_argument("--run-real",action="store_true")
    p.add_argument("--pilot",action="store_true",help="allow <30 real documents; not a Phase0 gate pass")
    p.add_argument("--max-fields",type=int)
    args=p.parse_args(argv)
    report=run(args.manifest,args.output,allow_pilot=args.pilot,run_real=args.run_real,max_fields=args.max_fields)
    print(json.dumps({k:v for k,v in report.items() if k!="rows"},ensure_ascii=False,indent=2,default=str))
    return 0 if report["status"] in {"MEASURED","PREFLIGHT_ONLY"} else 2

if __name__=="__main__":raise SystemExit(main())


