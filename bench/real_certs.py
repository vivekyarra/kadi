"""Per-field accuracy on 41 real, public propylene glycol certificates. The PDFs are fetched from their publishers, never redistributed.

    python -m bench.real_certs --fetch FOLDER      download them once and check their fingerprints
    python -m bench.real_certs --folder FOLDER     score the local OCR reader
"""
import argparse,hashlib,json,re,time,urllib.request
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from .run import ROOT,metric,sha
FIELDS=("batch","made_on","expiry","retest_date","deg","eg")
def roster():return json.loads((ROOT/"data/public_index/real_answers.json").read_text(encoding="utf-8"))["documents"]
def fetch(folder):
    folder=Path(folder);folder.mkdir(parents=True,exist_ok=True);ok=0
    for d in roster():
        p=folder/(d["id"]+".pdf")
        if not p.exists():
            try:p.write_bytes(urllib.request.urlopen(urllib.request.Request(d["url"].replace(" ","%20"),headers={"User-Agent":"Mozilla/5.0"}),timeout=30).read())
            except OSError as e:print(d["id"],type(e).__name__);continue
        same=hashlib.sha256(p.read_bytes()).hexdigest()==d["sha256"];ok+=same
        if not same:print(d["id"],"has changed since the answers were written; it will be skipped")
    return ok
def same_value(field,got,want):
    if field in("made_on","expiry","retest_date"):
        from kadi.values import parse_day
        try:return any(parse_day(got,order="MDY",end=field!="made_on")[0]==parse_day(w,order="MDY",end=field!="made_on")[0] for w in want.split("|"))
        except ValueError:return False
    def flat(s):
        s=str(s).casefold().replace("less than","<").replace("lt","<").replace("≤","<").replace("<=","<")
        if field in("deg","eg"):
            if re.search(r"not\s*detected|\bnd\b",s):return "not detected"
            if re.search(r"pass|conform|complies|meets",s):return "pass"
            s=re.sub(r"\s*(?:wt\.?\s*)?%","",s)
        return re.sub(r"[\s]+","",s)
    return any(flat(got)==flat(w) for w in want.split("|"))
def score(field,state,text,want):
    if want=="?":return None
    if want is None:return "absent_ok" if state!="READ" else "invented"
    if state=="READ":return "right" if same_value(field,text,want) else "wrong"
    return "said_absent" if state=="NOT_ON_PAGE" else "asked"
def ocr_one(a):
    d,folder,proof=a
    from kadi.intake import ingest
    b=(Path(folder)/(d["id"]+".pdf")).read_bytes();t=time.time()
    if hashlib.sha256(b).hexdigest()!=d["sha256"]:return {"id":d["id"],"skipped":"file changed"}
    o=ingest(b,filename="c.pdf",proof=proof);docs=[x for x in o.get("documents",[o]) if x["type"]=="coa"] or o.get("documents",[o])
    row={"id":d["id"],"kind":d["kind"],"type":docs[0]["type"],"fields":{}}
    for f in FIELDS:
        c=[x["fields"].get(f) for x in docs if x["fields"].get(f)];v=next((x for x in c if x["state"]=="READ"),c[0] if c else {"state":"UNREADABLE","raw":None})
        row["fields"][f]={"state":v["state"],"text":v.get("raw"),"proof":v.get("proof"),"want":d["answers"][f],"score":score(f,v["state"],v.get("raw"),d["answers"][f])}
    row["seconds"]=round(time.time()-t,1);return row
def tally(rows):
    out={}
    for name,rs in (("all",rows),("scan",[r for r in rows if r.get("kind")=="scan"]),("digital",[r for r in rows if r.get("kind")=="digital"])):
        s=[f["score"] for r in rs for f in r.get("fields",{}).values() if f["score"]];printed=[x for x in s if x in("right","wrong","asked","said_absent")];absent=[x for x in s if x in("absent_ok","invented")]
        answered=[x for x in s if x in("right","wrong","invented")]
        out[name]={"documents":len([r for r in rs if "fields" in r]),"printed_read_right":metric(printed.count("right"),len(printed)),"printed_read_wrong":printed.count("wrong"),"sent_to_person":printed.count("asked"),"wrongly_called_absent":printed.count("said_absent"),
            "absent_not_invented":metric(absent.count("absent_ok"),len(absent)),"answers_given_that_were_right":metric(answered.count("right"),len(answered))}
    out["per_field"]={f:metric(sum(r["fields"][f]["score"]=="right" for r in rows if "fields" in r),sum(r["fields"][f]["score"] in("right","wrong","asked","said_absent") for r in rows if "fields" in r)) for f in FIELDS}
    return out
if __name__=="__main__":
    a=argparse.ArgumentParser();a.add_argument("--fetch");a.add_argument("--folder");a.add_argument("--out",default="real_certs_ocr.json");a.add_argument("--proof",action="store_true");a.add_argument("--workers",type=int,default=4);a=a.parse_args()
    if a.fetch:print(fetch(a.fetch),"files match");a.folder=a.folder or a.fetch
    with ProcessPoolExecutor(a.workers) as ex:rows=list(ex.map(ocr_one,[(d,a.folder,a.proof) for d in roster()]))
    t=tally(rows);(ROOT/"results"/a.out).write_text(json.dumps({"summary":t,"code":{p.name:sha(p) for p in (ROOT/"kadi").glob("*.py")},"rows":rows},indent=1),encoding="utf-8")
    m=lambda v:f"{v['count']}/{v['n']}"
    for k in("all","scan","digital"):print(k,{x:m(y) if isinstance(y,dict) else y for x,y in t[k].items()})
    print({k:m(v) for k,v in t["per_field"].items()})
    for r in rows:
        bad={k:(v["want"],v["state"],v["text"]) for k,v in r.get("fields",{}).items() if v["score"] in("wrong","invented","said_absent","asked")}
        if bad:print(r["id"],r["type"],bad)
