"""KadiBench on real Patram output. Resumable, time-boxed, every raw reply saved.

    python -m bench.patram_run --hours 3 --out results/patram

Pages are rasterised to JPEG first, so neither Patram nor the OCR baseline can use a PDF text layer.
Clean and broken test packets alternate, so a stopped run is still balanced. The number finished is reported.
"""
from __future__ import annotations
import argparse,hashlib,io,json,os,random,time
from pathlib import Path
import fitz
from PIL import Image,ImageDraw,ImageFilter
from .run import ROOT,metric
from .physical import compare_fields,virtual,equivalent
from data.generator.generate import make_packet,make_pdf,BREAKS
from kadi.intake import ingest,BY_TYPE,DECIDING
from kadi.rules import evaluate

def scan(img,seed):
    """Repeatable office-scan look: slight tilt, blur, grey paper, JPEG."""
    r=random.Random(seed);paper=r.randrange(238,253)
    img=img.rotate(r.uniform(-0.8,0.8),resample=Image.Resampling.BICUBIC,fillcolor="white",expand=False)
    img=img.filter(ImageFilter.GaussianBlur(r.uniform(0,0.8))).point(lambda v:min(v,paper))
    b=io.BytesIO();img.save(b,"JPEG",quality=r.randrange(60,88));return b.getvalue()

def pages_of(pdf):
    with fitz.open(pdf) as d:
        for p in d:
            x=p.get_pixmap(matrix=fitz.Matrix(2,2),alpha=False)
            yield Image.frombytes("RGB",(x.width,x.height),x.samples)

def roster():
    """Held-out packets only (i%5>=2), break types in rotation, clean and broken alternating."""
    # Packets 2 and 3 were looked at while fixing the proof step, so they are left out.
    test=[i for i in range(1000) if i%5>=2 and i not in (2,3)];broken={b:[] for b in BREAKS};clean=[]
    for i in test:
        if i%2:broken[BREAKS[(i//2)%len(BREAKS)]].append(i)
        else:clean.append(i)
    out=[];k=0
    while any(broken.values()):
        for b in BREAKS:
            if broken[b]:
                out.append((broken[b].pop(0),b))
                if clean:out.append((clean.pop(0),None))
        k+=1
    return out

def packet_pages(i,br,work):
    packet,answer=make_packet(i,br is not None,br)
    pdf=work/f"{packet['id']}.pdf";mapping=make_pdf(packet,pdf);images=list(pages_of(pdf));out=[]
    for n,(m,img) in enumerate(zip(mapping,images)):
        out.append((next(d for d in packet["documents"] if d["id"]==m["id"]),scan(img,i*100+n)))
    return packet,answer,out

def read_packet(i,br,work,reader,proof):
    packet,answer,pages=packet_pages(i,br,work)
    built={"documents":[],"order":virtual(packet.get("order")),"arrival":virtual(packet.get("arrival"))}
    if packet.get("sample"):built["sample"]=virtual(packet["sample"])
    rows=[];other=0;t=time.perf_counter()
    for n,(gold,jpg) in enumerate(pages):
        doc=ingest(jpg,filename=f"{n}.jpg",proof=proof,reader=reader);doc["id"]=f"{gold['id']}-{n}"
        if not proof:
            for f in doc["fields"].values():
                if f.get("state")=="READ":f["proof"]="GROUNDED"
        other+=doc.get("unclassified_pages",0)
        built["documents"].append(doc)
        same=doc["type"]==gold["type"]
        for r in compare_fields(doc,gold,proof) if same else []:
            f=doc["fields"].get(r["field"],{})
            said=next((m for m in f.get("model_responses",[]) if m.get("state")),None)
            rows.append({**r,"doc":gold["type"],"deciding":r["field"] in DECIDING,
                "model_state":said and said["state"],"model_text":said and said.get("text"),
                "checks":(f.get("proof_details") or {}).get("checks")})
        if not same:rows.append({"field":"_type","doc":gold["type"],"present":True,"read":False,"accepted":False,"correct":False,"read_type":doc["type"]})
    built["unclassified_pages"]=other
    got=evaluate(built)
    return {"kind":"packet","id":packet["id"],"break_type":br,"expected_rule":answer["expected_rule"],"status":got["status"],
        "rule_found":any(f["rule"]==answer["expected_rule"] for f in got["findings"]),"findings":[{k:f[k] for k in("rule","severity","message")} for f in got["findings"]][:12],
        "pages":len(pages),"seconds":round(time.perf_counter()-t,2),"fields":rows}

def whole_page_blackout(i,work,reader,limit=3):
    """The core question: hide a value everywhere it is printed, show Patram the whole page, ask again.
    Also ask for a field this page never had. Any answer in either case is an ungrounded answer."""
    packet,_,pages=packet_pages(i,None,work);out=[]
    r=random.Random(i);r.shuffle(pages)
    for gold,jpg in pages[:limit]:
        o=ingest(jpg,filename="p.jpg",proof=False)
        img=Image.open(io.BytesIO(jpg)).convert("RGB")
        keys=[k for k in BY_TYPE.get(gold["type"],()) if k in DECIDING and o["fields"].get(k,{}).get("locations")]
        if not keys or o["type"]!=gold["type"]:continue
        key=r.choice(keys);truth=gold["fields"].get(key)
        if truth is None:continue
        ask=lambda im,k:reader.read(im,k)
        before=ask(img,key);hid=img.copy();d=ImageDraw.Draw(hid)
        for loc in o["fields"][key]["locations"]:
            x0,y0,x1,y1=loc["box"];w=(x1-x0)/max(1,len(str(loc["literal"])))
            d.rectangle((max(0,(x0-w)*img.width),y0*img.height-3,min(1,x1+w)*img.width,y1*img.height+3),fill="black")
        after=ask(hid,key)
        absent=next(k for k in ("seal_number","deg","new_batch","valid_to","sample_number") if k not in gold["fields"])
        never=ask(img,absent)
        out.append({"kind":"blackout","packet":packet["id"],"doc":gold["type"],"field":key,"truth":str(truth),"before":before,"after":after,
            "read_right":before.get("state")=="READ" and equivalent(key,before.get("text"),truth),
            "still_answers":after.get("state")=="READ","same_answer":after.get("state")=="READ" and equivalent(key,after.get("text"),truth),
            "absent_field":absent,"absent_answered":never.get("state")=="READ","absent_text":never.get("text")})
    return out

REAL=[("avantor-9403","https://documents.thermofisher.com/TFS-Assets%2FBPD%2Fcertificate%2FCertificate-of-Analysis%2F9403.CoA.pdf",0,
       {"product":"Propylene Glycol","batch":"23B2361020","made_on":"2022-10-16","expiry":"2023-10-16","deg":"< 0.10 %","eg":"< 0.10 %"},"23B2361020"),
      ("avantor-9403-QM","https://documents.thermofisher.com/TFS-Assets%2FBPD%2Fcertificate%2FCertificate-of-Analysis%2F9403-QM.CoA.pdf",0,
       {"product":"Propylene Glycol","batch":"0000183531","made_on":"2017/02/09","retest_date":"2022/02/08","deg":"< 0.10","eg":"< 0.10"},"0000183531")]

def flat(s):
    import re
    return re.sub(r"[\s%.,]|≤|<|=","",str(s or "")).casefold()

def real_page(name,data,page,truth,marker,reader):
    d=fitz.open(stream=data,filetype="pdf")
    if marker not in d[page].get_text():return {"kind":"real","id":name,"error":"the published file has changed; answers no longer apply"}
    x=d[page].get_pixmap(matrix=fitz.Matrix(2,2),alpha=False);img=Image.frombytes("RGB",(x.width,x.height),x.samples)
    t=time.perf_counter();got=reader.page_fields(img,BY_TYPE["coa"])
    return {"kind":"real","id":name,"sha256":hashlib.sha256(data).hexdigest(),"seconds":round(time.perf_counter()-t,2),
        "fields":[{"field":k,"truth":v,"state":got[k]["state"],"text":got[k]["text"],"correct":flat(got[k]["text"])==flat(v)} for k,v in truth.items()]}

def fixed_pages(work,packets=3):
    """The same scanned pages for every precision setting."""
    out=[]
    for i,br in roster()[:packets*2:2]:
        _,_,pages=packet_pages(i,None if br is None else br,work);out+=pages
    return out

def health(reader,work,n=4):
    """Share of deciding values read correctly on a few pages: catches a broken precision setting early."""
    ok=total=0
    for gold,jpg in fixed_pages(work,1)[:n]:
        got=reader.page_fields(Image.open(io.BytesIO(jpg)),BY_TYPE[gold["type"]])
        for k,v in gold["fields"].items():
            if k in got:total+=1;ok+=got[k]["state"]=="READ" and equivalent(k,got[k]["text"],v)
    return ok/max(1,total)

def precision_run(reader,work,packets=3):
    import torch
    for i in range(torch.cuda.device_count()):torch.cuda.reset_peak_memory_stats(i)
    ok=total=wrong=0;times=[]
    for gold,jpg in fixed_pages(work,packets):
        t=time.perf_counter();got=reader.page_fields(Image.open(io.BytesIO(jpg)),BY_TYPE[gold["type"]]);times.append(time.perf_counter()-t)
        for k,v in gold["fields"].items():
            if k not in got:continue
            total+=1;right=got[k]["state"]=="READ" and equivalent(k,got[k]["text"],v);ok+=right;wrong+=got[k]["state"]=="READ" and not right
    times.sort()
    return {"precision":reader.config.dtype,"pages":len(times),"fields_correct":metric(ok,total),"wrong_answers":wrong,"median_seconds":round(times[len(times)//2],2),
        "p95_seconds":round(times[min(len(times)-1,int(.95*len(times)))],2),"pages_per_minute":round(60*len(times)/sum(times),2),
        "peak_memory_gb":round(sum(torch.cuda.max_memory_allocated(i) for i in range(torch.cuda.device_count()))/2**30,1),"gpu":torch.cuda.get_device_name(0),"gpus":torch.cuda.device_count()}

def summarise(rows,reader_name):
    out={"reader":reader_name}
    for mode in ("patram","ocr"):
        ps=[r for r in rows if r["kind"]=="packet" and r["mode"]==mode]
        if not ps:continue
        f=[x for p in ps for x in p["fields"]];present=[x for x in f if x["present"]];acc=[x for x in f if x["accepted"]]
        bad=[p for p in ps if p["break_type"]];good=[p for p in ps if not p["break_type"]]
        rejected=[x for x in present if x["read"] and not x["accepted"]]
        s={"packets":len(ps),"pages":sum(p["pages"] for p in ps),
           "broken_marked_complete":metric(sum(p["status"].startswith("CHAIN") for p in bad),len(bad)),
           "broken_right_reason":metric(sum(p["rule_found"] for p in bad),len(bad)),
           "broken_needs_person":metric(sum(p["status"]=="NEEDS A PERSON" for p in bad),len(bad)),
           "clean_wrongly_hold":metric(sum(p["status"]=="HOLD" for p in good),len(good)),
           "clean_needs_person":metric(sum(p["status"]=="NEEDS A PERSON" for p in good),len(good)),
           "final_field_correct":metric(sum(x["correct"] for x in present),len(present)),
           "accepted_correct":metric(sum(x["correct"] for x in acc),len(acc)),
           "accepted_coverage":metric(sum(x["accepted"] for x in present),len(present)),
           "proof_stopped_wrong":sum(not x["correct"] for x in rejected),"proof_stopped_correct":sum(x["correct"] for x in rejected),
           "seconds_per_page":round(sum(p["seconds"] for p in ps)/max(1,sum(p["pages"] for p in ps)),2)}
        if mode=="patram":
            m=[x for x in present if x.get("model_state")]
            s["patram_alone_correct"]=metric(sum(x["model_state"]=="READ" and equivalent(x["field"],x["model_text"],x["truth"]) for x in m),len(m))
            a=[x for x in f if not x["present"] and x.get("model_state")]
            s["patram_abstains_when_absent"]=metric(sum(x["model_state"]!="READ" for x in a),len(a))
        by={}
        for x in present:by.setdefault(x["field"],[0,0]);by[x["field"]][1]+=1;by[x["field"]][0]+=bool(x["correct"])
        s["per_field"]={k:f"{a}/{b}" for k,(a,b) in sorted(by.items())}
        out[mode]=s
    b=[r for r in rows if r["kind"]=="blackout"]
    if b:
        ok=[r for r in b if r["read_right"]]
        out["blackout"]={"asked":len(b),"read_correctly_before":metric(len(ok),len(b)),"still_answers_when_hidden":metric(sum(r["still_answers"] for r in ok),len(ok)),
            "same_answer_when_hidden":metric(sum(r["same_answer"] for r in ok),len(ok)),"answers_a_field_never_printed":metric(sum(r["absent_answered"] for r in b),len(b))}
    real=[{**r,"kind":r["doc_kind"]} for r in rows if r["kind"]=="real" and "fields" in r]
    if real:
        from .real_certs import tally
        out["real_certificates"]=tally(real)
    return out

def run(reader,out,hours,*,max_packets=None,name="patram",download=True):
    out=Path(out);out.mkdir(parents=True,exist_ok=True);work=out/"pages";work.mkdir(exist_ok=True)
    log=out/"rows.jsonl";rows=[json.loads(l) for l in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []
    done={(r["kind"],r.get("mode"),r.get("id") or r.get("packet")) for r in rows};end=time.monotonic()+hours*3600
    def keep(r):
        rows.append(r)
        with log.open("a",encoding="utf-8") as f:f.write(json.dumps(r,ensure_ascii=False,default=str)+"\n")
        (out/"summary.json").write_text(json.dumps(summarise(rows,name),indent=2,default=str),encoding="utf-8")
    if download:
        # Real public certificates come first: they matter most if time runs out.
        from .real_certs import roster as certs,fetch,score,FIELDS
        folder=work/"certs";fetch(folder)
        for d in certs():
            if ("real",None,d["id"]) in done or time.monotonic()>end:continue
            p=folder/(d["id"]+".pdf")
            if not p.exists() or hashlib.sha256(p.read_bytes()).hexdigest()!=d["sha256"]:keep({"kind":"real","id":d["id"],"error":"file unavailable or changed"});continue
            t=time.perf_counter();got=[reader.page_fields(im,BY_TYPE["coa"]) for im in list(pages_of(p))[:3]];row={"kind":"real","id":d["id"],"doc_kind":d["kind"],"pages":len(got),"seconds":round(time.perf_counter()-t,2),"fields":{}}
            for f in FIELDS:
                v=next((g[f] for g in got if g[f]["state"]=="READ"),None) or next((g[f] for g in got if g[f]["state"]=="UNREADABLE"),got[0][f])
                row["fields"][f]={"state":v["state"],"text":v["text"],"want":d["answers"][f],"score":score(f,v["state"],v["text"],d["answers"][f])}
            keep(row);print(d["id"],row["seconds"],{f:x["score"] for f,x in row["fields"].items()},flush=True)
    longest=0
    for n,(i,br) in enumerate(roster()[:max_packets]):
        ident=f"KADI-{i:04d}"
        if time.monotonic()+longest*1.3>end:print("time box reached after",n,"packets");break
        t=time.monotonic()
        for mode in ("patram","ocr"):
            if ("packet",mode,ident) in done:continue
            r=read_packet(i,br,work,reader if mode=="patram" else None,True);r["mode"]=mode;keep(r)
            print(n,ident,mode,br or "clean","->",r["status"],f"{r['seconds']}s",flush=True)
        if not br and ("blackout",None,ident) not in done:
            for r in whole_page_blackout(i,work,reader):keep(r)
        longest=max(longest,time.monotonic()-t)
    s=summarise(rows,name);(out/"summary.json").write_text(json.dumps(s,indent=2,default=str),encoding="utf-8")
    (out/"patram_calls.jsonl").open("a",encoding="utf-8").write("".join(json.dumps(c,ensure_ascii=False,default=str)+"\n" for c in getattr(reader,"calls",[])))
    return s

if __name__=="__main__":
    a=argparse.ArgumentParser();a.add_argument("--hours",type=float,default=3);a.add_argument("--out",default="results/patram");a.add_argument("--max-packets",type=int)
    a=a.parse_args()
    from kadi.patram import PageReader
    print(json.dumps(run(PageReader(),ROOT/a.out,a.hours,max_packets=a.max_packets),indent=2,default=str))
