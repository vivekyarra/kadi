from __future__ import annotations
import os, json, hashlib, hmac, secrets, sqlite3, threading, uuid, tempfile, time, html, mimetypes, inspect
from datetime import datetime, timezone
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from functools import lru_cache
from typing import Any
from fastapi import FastAPI, HTTPException, UploadFile, File, Request, Body
from fastapi.responses import FileResponse, Response, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

BASE=Path(__file__).resolve().parents[1]
ROOT=Path(os.environ.get("KADI_STORAGE", str(BASE/"storage"))).resolve()
MAX_BYTES=int(os.environ.get("KADI_MAX_BYTES", str(30*1024*1024)))
MAX_FILES=40
STATUS_HOLD="HOLD"
STATUS_REVIEW="NEEDS A PERSON"
LOCK=threading.RLock()
POOL=ThreadPoolExecutor(max_workers=1, thread_name_prefix="kadi-intake")
def warm():
    """Load the OCR model once per reading thread, so the first page does not wait for it."""
    from PIL import Image
    from .reader import ocr_crop
    try: ocr_crop(Image.new("RGB",(64,48),"white"))
    except Exception: pass
READERS=ThreadPoolExecutor(max_workers=int(os.environ.get("KADI_READERS","4")),thread_name_prefix="kadi-read",initializer=warm)
MODEL_LINE=ThreadPoolExecutor(max_workers=1,thread_name_prefix="kadi-model")
JOBS={}
NETWORK=None
def now(): return datetime.now(timezone.utc).isoformat()
def uid(): return uuid.uuid4().hex
def digest(data): return hashlib.sha256(data).hexdigest()
def canonical(v): return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(",",":"),default=str)
def init():
    ROOT.mkdir(parents=True,exist_ok=True)
    (ROOT/"objects").mkdir(exist_ok=True)
    with LOCK:
        kp=ROOT/"local.key"
        if not kp.exists():
            try:
                with kp.open("xb") as f: f.write(secrets.token_bytes(32))
            except FileExistsError: pass
        with db() as c:
            c.executescript("""
            CREATE TABLE IF NOT EXISTS deliveries(id TEXT PRIMARY KEY, data TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS audit(seq INTEGER PRIMARY KEY AUTOINCREMENT, delivery_id TEXT NOT NULL, at TEXT NOT NULL, action TEXT NOT NULL, payload TEXT NOT NULL, previous TEXT NOT NULL, signature TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS uploads(hash TEXT PRIMARY KEY, filename TEXT NOT NULL, media TEXT NOT NULL, observations TEXT NOT NULL DEFAULT '{}');
            CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, data TEXT NOT NULL, files TEXT NOT NULL);
            CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit BEGIN SELECT RAISE(ABORT,'audit is append-only'); END;
            CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit BEGIN SELECT RAISE(ABORT,'audit is append-only'); END;
            """)
            if "observations" not in {r[1] for r in c.execute("PRAGMA table_info(uploads)")}: c.execute("ALTER TABLE uploads ADD COLUMN observations TEXT NOT NULL DEFAULT '{}'")
@contextmanager
def db():
    c=sqlite3.connect(ROOT/"kadi.sqlite",timeout=15)
    c.row_factory=sqlite3.Row
    try:
        with c: yield c
    finally:
        c.close()
def key():
    return (ROOT/"local.key").read_bytes()
def store_bytes(data):
    sha=digest(data)
    p=ROOT/"objects"/sha
    if not p.exists():
        nonce=secrets.token_bytes(12)
        cipher=nonce+AESGCM(key()).encrypt(nonce,data,sha.encode())
        tmp=p.with_name(sha+"."+uid()+".tmp")
        tmp.write_bytes(cipher)
        os.replace(tmp,p)
    return sha
def object_bytes(sha):
    if not isinstance(sha,str) or len(sha)!=64 or any(c not in "0123456789abcdef" for c in sha): raise HTTPException(404,"Object not found")
    p=ROOT/"objects"/sha
    if not p.is_file(): raise HTTPException(404,"Object not found")
    b=p.read_bytes()
    raw=AESGCM(key()).decrypt(b[:12],b[12:],sha.encode())
    if digest(raw)!=sha: raise RuntimeError("Object integrity failure")
    return raw
def audit(c,id,action,payload):
    prev=c.execute("SELECT signature FROM audit WHERE delivery_id=? ORDER BY seq DESC LIMIT 1",(id,)).fetchone()
    prev=prev[0] if prev else "0"*64
    at=now(); encoded=canonical(payload)
    sig=hmac.new(key(),canonical([id,at,action,encoded,prev]).encode(),hashlib.sha256).hexdigest()
    c.execute("INSERT INTO audit(delivery_id,at,action,payload,previous,signature) VALUES(?,?,?,?,?,?)",(id,at,action,encoded,prev,sig))
def audit_history(id):
    with db() as c: rows=c.execute("SELECT * FROM audit WHERE delivery_id=? ORDER BY seq",(id,)).fetchall()
    prev="0"*64; records=[]; valid=True
    for row in rows:
        rec=dict(row)
        sig=hmac.new(key(),canonical([id,rec["at"],rec["action"],rec["payload"],rec["previous"]]).encode(),hashlib.sha256).hexdigest()
        valid &= rec["previous"]==prev and hmac.compare_digest(rec["signature"],sig)
        prev=rec["signature"]; rec["payload"]=json.loads(rec["payload"]); records.append(rec)
    return records,bool(valid)
def read_delivery(id):
    with LOCK:
        with db() as c: r=c.execute("SELECT data FROM deliveries WHERE id=?",(id,)).fetchone()
        if not r: raise HTTPException(404,"Delivery not found")
        d=json.loads(r[0])
        rows,valid=audit_history(id)
        if not valid or not rows or rows[-1]["payload"].get("state_sha256")!=digest(canonical(d).encode()):
            raise HTTPException(409,"Delivery state does not match signed audit. Do not use until restored from verified backup.")
        return d
def save(d,action,payload=None):
    with LOCK,db() as c:
        d["updated_at"]=now()
        c.execute("INSERT INTO deliveries(id,data) VALUES(?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data",(d["id"],canonical(d)))
        audit(c,d["id"],action,{"detail":payload or {},"state_sha256":digest(canonical(d).encode())})
    return d
def evaluate(d):
    evaluate_documents(d)
    if d.get("intake_errors") and d["result"]["status"]!=STATUS_HOLD:
        d["result"]["status"]=STATUS_REVIEW
        d["result"].setdefault("findings",[]).append({"rule":"INTAKE","severity":"amber","message":"Some evidence could not be read. Reupload failed files before completion.","evidence":[]})
    d["document_result"]=json.loads(canonical(d["result"]))
    if d.get("network_link"):
        try:
            link=d["network_link"]; a=d["packet"]["arrival"]
            if str(a.get("drum_number","")).strip()!=link["drum_id"] or str(a.get("buyer","")).strip()!=link["tenant"]: raise ValueError("Delivery drum/receiver differs from linked network identity")
            status=get_network().status(link["tenant"],link["drum_id"],chain_complete=d["result"]["status"].startswith("CHAIN"))
            d["network_status"]=status
            for key_name,field in [("batch","batch"),("product","product"),("maker","maker"),("seal","seal_number")]:
                observed=a.get(field)
                if field=="maker" and observed in (None,""): observed=a.get("original_maker")
                if status.get(key_name) is not None and str(status[key_name]).strip().casefold()!=str(observed or "").strip().casefold(): raise ValueError("Network "+field+" differs from arrival")
            n=status.get("result")
            old=d["result"]["status"]
            if old==STATUS_HOLD or n==STATUS_HOLD: result=STATUS_HOLD
            elif old==STATUS_REVIEW or n==STATUS_REVIEW: result=STATUS_REVIEW
            elif old=="CHAIN AND TEST COMPLETE" and n=="CHAIN AND TEST COMPLETE": result=old
            else: result="CHAIN COMPLETE: now do the lab test"
            d["result"]["status"]=result
            if n in {STATUS_HOLD,STATUS_REVIEW}:
                d["result"].setdefault("findings",[]).append({"rule":"NETWORK","severity":"red" if n==STATUS_HOLD else "amber","message":"; ".join(status.get("reasons",[])) or "Physical or network evidence incomplete","evidence":[]})
        except Exception as e:
            d["network_status"]={"error":str(e)[:200]}
            d["result"]["status"]=STATUS_HOLD
            d["result"].setdefault("findings",[]).append({"rule":"NETWORK","severity":"red","message":"Network identity or integrity could not be linked: "+str(e)[:180],"evidence":[]})
def evaluate_documents(d):
    if not d["packet"]["documents"]:
        d["result"]={"status":STATUS_REVIEW,"findings":[{"rule":"INTAKE","severity":"amber","message":"Upload the delivery evidence before evaluating.","evidence":[]}],"graph":{"nodes":[],"edges":[]}}
        return
    try:
        from .rules import evaluate as run_rules
        packet=json.loads(canonical(d["packet"]))
        for name in ("order","arrival","sample"):
            if name not in packet: continue
            meta={k:v for k,v in packet[name].items() if v is not None and v!=""}
            packet[name]=meta
            att=d.get("metadata_attestation",{}).get(name)
            if att:
                packet[name]={k:{"value":v,"raw":str(v),"state":"READ","proof":"HUMAN_CONFIRMED","human_correction":{"action":"confirm","reason":att["reason"],"previous":None,"at":att["at"]}} for k,v in meta.items()}
        result=run_rules(packet)
        if not isinstance(result,dict) or result.get("status") not in {STATUS_HOLD,STATUS_REVIEW,"CHAIN COMPLETE: now do the lab test","CHAIN AND TEST COMPLETE"}:
            raise ValueError("Unexpected rule evaluator response")
        d["result"]=result
        d.pop("engine_error",None)
    except Exception as e:
        d["result"]={"status":STATUS_REVIEW,"findings":[{"rule":"ENGINE","severity":"amber","message":"Rule evaluation failed; manual review required ("+type(e).__name__+").","evidence":[]}],"graph":{"nodes":[],"edges":[]}}
        d["engine_error"]=str(e)[:500]
def metadata(body,name):
    val=body.get(name,{})
    if not isinstance(val,dict): raise HTTPException(422,name+" must be object")
    if len(val)>40 or any(not isinstance(k,str) or len(k)>80 or not isinstance(v,(str,int,float,bool,type(None))) or len(str(v))>1000 for k,v in val.items()):
        raise HTTPException(422,"Metadata must contain scalar operator-entered values")
    return val
def attestation(d,body,names):
    if "metadata_review_note" in body:
        note=body["metadata_review_note"]
        if not isinstance(note,str) or not note.strip() or len(note)>1000: raise HTTPException(422,"Metadata confirmation requires a review note")
        for name in names: d.setdefault("metadata_attestation",{})[name]={"reason":note.strip(),"at":now(),"source":"operator declaration, not machine recognition"}
    else:
        for name in names: d.setdefault("metadata_attestation",{}).pop(name,None)
def new_delivery(body):
    title=str(body.get("title") or "New delivery").strip()[:150]
    order=metadata(body,"order"); arrival=metadata(body,"arrival"); sample=metadata(body,"sample")
    d={"id":uid(),"title":title,"created_at":now(),"packet":{"documents":[],"order":order,"arrival":arrival,"sample":sample},"artifacts":{},"result":{}}
    attestation(d,body,("order","arrival","sample"))
    evaluate(d)
    return save(d,"created",{"title":title})
def public_delivery(d):
    r={**d}
    r.pop("artifacts",None)
    audit_rows,valid=audit_history(d["id"])
    r["audit"]=audit_rows
    r["audit_valid"]=valid and bool(audit_rows) and audit_rows[-1]["payload"].get("state_sha256")==digest(canonical(d).encode())
    return r
def allowed_filename(name):
    name=Path(str(name or "document").replace("\\","/")).name
    if not name or Path(name).suffix.lower() not in {".pdf",".png",".jpg",".jpeg",".webp",".eml"}: raise HTTPException(415,"Accepted documents: PDF, PNG, JPG, WEBP or EML")
    return name[:180]
def upload_type(data,filename):
    ext=Path(filename).suffix.lower()
    if ext==".pdf" and data.startswith(b"%PDF-"): return "application/pdf"
    if ext in {".png",".jpg",".jpeg",".webp"}:
        import io
        from PIL import Image
        try:
            with Image.open(io.BytesIO(data)) as im:
                if im.width*im.height>30_000_000: raise ValueError("Image too large")
                im.verify()
                return Image.MIME.get(im.format,"image/png")
        except Exception: raise HTTPException(415,"Invalid or oversized image")
    if ext==".eml": return "message/rfc822"
    raise HTTPException(415,"File header does not match its extension")
def ingest_inputs(raw,filename):
    if Path(filename).suffix.lower()!=".eml": return [(raw,filename)]
    from email import policy
    from email.parser import BytesParser
    msg=BytesParser(policy=policy.default).parsebytes(raw)
    out=[]
    for part in msg.iter_attachments():
        n=part.get_filename()
        if n and Path(n).suffix.lower() in {".pdf",".png",".jpg",".jpeg",".webp"}:
            payload=part.get_payload(decode=True)
            if payload and len(payload)<=MAX_BYTES:
                n=allowed_filename(n); upload_type(payload,n); out.append((payload,n))
    if not out: raise ValueError("No supported attachments in email")
    if len(out)>MAX_FILES: raise ValueError("Too many attachments in email")
    return out
def replace_paths(value, mapping, id):
    if isinstance(value,list): return [replace_paths(x,mapping,id) for x in value]
    if isinstance(value,dict): return {k:replace_paths(v,mapping,id) for k,v in value.items()}
    if isinstance(value,str):
        if value.startswith("data:image/"): return value
        try:
            normalized=str(Path(value).resolve()) if len(value)<1000 else ""
            if normalized in mapping: return f"/api/deliveries/{id}/artifacts/{mapping[normalized]}"
            if value in mapping: return f"/api/deliveries/{id}/artifacts/{mapping[value]}"
        except (OSError,ValueError): pass
    return value
@lru_cache(maxsize=256)
def small_picture(sha,page=1):
    import io,fitz
    from PIL import Image,ImageOps
    raw=object_bytes(sha)
    if raw.startswith(b"%PDF"):
        with fitz.open(stream=raw,filetype="pdf") as d:
            p=d[max(0,min(len(d),page)-1)];x=p.get_pixmap(matrix=fitz.Matrix(420/p.rect.width,420/p.rect.width),alpha=False);im=Image.frombytes("RGB",(x.width,x.height),x.samples)
    else:im=ImageOps.exif_transpose(Image.open(io.BytesIO(raw))).convert("RGB");im.thumbnail((420,1200))
    b=io.BytesIO();im.save(b,"JPEG",quality=80);return b.getvalue()
def set_job(jid, **state):
    with LOCK,db() as c:
        JOBS[jid].update(state)
        c.execute("UPDATE jobs SET data=? WHERE id=?",(canonical(JOBS[jid]),jid))
@lru_cache(maxsize=1)
def model_reader():
    from .patram import PageReader, PatramConfig
    from dataclasses import replace
    config=replace(PatramConfig.from_env(),raw_log_dir=str(ROOT/"private_model_logs"))
    return PageReader(config)
def run_job(job_id,id,files):
    try:
        set_job(job_id,status="running",progress=0)
        from .intake import ingest
        reader_mode=os.environ.get("KADI_READER","ocr").lower()
        if reader_mode not in {"ocr","patram"}: raise ValueError("Unknown KADI_READER; use ocr or explicitly configured patram")
        reader=model_reader() if reader_mode=="patram" else None
        processed=[]; artifacts={}; errors=[]
        with tempfile.TemporaryDirectory(prefix="kadi-intake-") as tmp:
            temp=Path(tmp)
            expanded=[]
            for name,sha,media in files:
                try:
                    for raw,n in ingest_inputs(object_bytes(sha),name): expanded.append((raw,n,sha))
                except Exception as e: errors.append({"file":name,"error":str(e)[:250]})
            if len(expanded)>MAX_FILES: raise ValueError("Expansion exceeds document cap")
            def read_file(i,raw,name):
                tiles[i]["state"]="reading"; set_job(job_id,files=tiles)
                itemdir=temp/str(i); itemdir.mkdir()
                artdir=itemdir/"artifacts"; artdir.mkdir()
                p=itemdir/name; p.write_bytes(raw)
                return ingest(p,filename=name,artifact_dir=artdir,reader=reader,rules_only=True)
            # OCR reads three files at a time. A GPU model reads one at a time.
            readers=MODEL_LINE if reader else READERS
            tiles=[{"name":name,"sha":store_bytes(raw),"state":"waiting","type":None} for raw,name,_ in expanded]
            set_job(job_id,files=tiles)
            def finished(i):
                def note(done):
                    # Live progress: each page is ticked off when it has really been read.
                    try:
                        o=done.result();ds=o.get("documents") or [o];tiles[i].update(state="done",type=ds[0].get("type"))
                    except Exception:tiles[i].update(state="failed")
                    set_job(job_id,files=tiles)
                return note
            # Photos take longest, so they go first and nothing is left waiting for one at the end.
            started={}
            for i in sorted(range(len(expanded)),key=lambda i:expanded[i][0].startswith(b"%PDF")):
                raw,name,_=expanded[i];f=readers.submit(read_file,i,raw,name);f.add_done_callback(finished(i));started[i]=f
            for i,(raw,name,source_sha) in enumerate(expanded):
                try:
                    artdir=temp/str(i)/"artifacts"
                    sha=store_bytes(raw)
                    try:
                        obj=started[i].result()
                    except TypeError as e:
                        raise RuntimeError("Intake interface mismatch: "+str(e)) from e
                    documents=obj if isinstance(obj,list) else (obj.get("documents") if isinstance(obj,dict) and isinstance(obj.get("documents"),list) else [obj])
                    local_mapping={}
                    for ap in artdir.rglob("*"):
                        if ap.is_file() and ap.stat().st_size<=MAX_BYTES:
                            ah=store_bytes(ap.read_bytes())
                            token=uid()+ap.suffix.lower()
                            artifacts[token]={"hash":ah,"media":mimetypes.guess_type(ap.name)[0] or "application/octet-stream"}
                            local_mapping[str(ap.resolve())]=token
                            local_mapping[ap.name]=token
                            local_mapping[str(ap.relative_to(artdir))]=token
                    for j,doc in enumerate(documents):
                        if not isinstance(doc,dict): raise TypeError("Intake produced non-object document")
                        doc=replace_paths(doc,local_mapping,id)
                        doc_id=str(doc.get("id") or sha[:16])
                        doc["id"]=doc_id if len(documents)==1 else doc_id+"-"+str(j+1)
                        doc["filename"]=name; doc["hash"]=sha; doc["source_hash"]=source_sha
                        doc["original_url"]=f"/api/deliveries/{id}/documents/{doc['id']}/original"
                        doc["original_media"]=upload_type(raw,name)
                        processed.append(doc)
                except Exception as e:
                    errors.append({"file":name,"error":f"{type(e).__name__}: {str(e)[:200]}"})
                set_job(job_id,progress=round(100*(i+1)/max(1,len(expanded))))
        with LOCK:
            d=read_delivery(id)
            old={x["id"]:x for x in d["packet"]["documents"]}
            for doc in processed: old.setdefault(doc["id"],doc)
            d["packet"]["documents"]=list(old.values())
            d["artifacts"].update(artifacts)
            successful_names={x["filename"] for x in processed}
            prev_errors=[e for e in d.get("intake_errors",[]) if e.get("file") not in successful_names]
            d["intake_errors"]=prev_errors+errors
            evaluate(d)
            save(d,"intake",{"files":[x[0] for x in files],"document_hashes":[x["hash"] for x in processed],"errors":errors})
            set_job(job_id,status="complete" if processed else "failed",progress=100,error=None if processed else canonical(errors),document_count=len(processed),errors=errors)
    except Exception as e:
        set_job(job_id,status="failed",error=type(e).__name__+": "+str(e)[:400])
def enqueue(id,files):
    jid=uid()
    with LOCK:
        if len([j for j in JOBS.values() if j["status"] in {"queued","running"}])>=20: raise HTTPException(429,"Intake queue full")
        JOBS[jid]={"job_id":jid,"delivery_id":id,"status":"queued","progress":0}
        with db() as c: c.execute("INSERT INTO jobs(id,data,files) VALUES(?,?,?)",(jid,canonical(JOBS[jid]),canonical(files)))
    POOL.submit(run_job,jid,id,files)
    return {"job_id":jid,"delivery_id":id}
def demos():
    p=BASE/"data"/"demo"/"manifest.json"
    if not p.is_file(): return []
    obj=json.loads(p.read_text(encoding="utf-8-sig"))
    return obj.get("demos",[]) if isinstance(obj,dict) else obj
def demo_path(name):
    for p in [BASE/str(name),BASE/"data"/"demo"/str(name)]:
        p=p.resolve()
        if p.is_relative_to((BASE/"data"/"demo").resolve()) and p.is_file(): return p
    raise HTTPException(404,"Demo file unavailable")
def get_network():
    global NETWORK
    with LOCK:
        if NETWORK is None:
            from .network import Network
            NETWORK=Network(ROOT/"network.sqlite")
        return NETWORK

app=FastAPI(title="Kadi | Evidence chain",version="0.1.0",docs_url="/api/docs",openapi_url="/api/openapi.json")
@app.on_event("startup")
def startup():
    global NETWORK
    init(); NETWORK=None
    if os.environ.get("KADI_READER","ocr").lower()=="ocr":
        for _ in range(READERS._max_workers): READERS.submit(time.sleep,.3)
    with LOCK,db() as c:
        JOBS.clear()
        for row in c.execute("SELECT * FROM jobs"):
            j=json.loads(row["data"]); JOBS[row["id"]]=j
            if j["status"] in {"queued","running"}:
                POOL.submit(run_job,row["id"],j["delivery_id"],json.loads(row["files"]))

@app.middleware("http")
async def local_guard(request:Request,call_next):
    # Restrict host as well as origin; local-only by default, no DNS rebinding.
    if request.url.hostname not in {"localhost","127.0.0.1","::1","testserver"}:
        return JSONResponse({"detail":"Kadi is a local research service"},status_code=403)
    # Prototype is local-only, with same-origin mutations; no cross-site browser drive-by writes.
    if request.method not in ("GET","HEAD","OPTIONS"):
        origin=request.headers.get("origin")
        if origin and origin.rstrip("/")!=str(request.base_url).rstrip("/"):
            return JSONResponse({"detail":"Cross-origin mutation denied"},status_code=403)
    configured=os.environ.get("KADI_API_KEY")
    if configured and request.url.path.startswith("/api/") and not hmac.compare_digest(request.headers.get("x-kadi-key",""),configured):
        return JSONResponse({"detail":"API key required"},status_code=401)
    resp=await call_next(request)
    resp.headers["X-Content-Type-Options"]="nosniff"
    resp.headers["Referrer-Policy"]="no-referrer"
    if request.url.path.startswith("/api/"): resp.headers["Cache-Control"]="no-store"
    return resp
@app.get("/api/health")
def health(): return {"status":"ok","mode":"local research prototype"}
@app.get("/api/config")
def config():
    return {"mode":"local research prototype","reader":"Patram (explicit configured mode; no fallback)" if os.environ.get("KADI_READER","").lower()=="patram" else "PyMuPDF + RapidOCR ONNX (deterministic; not Patram)","clinical_release":False,"policy_expert_approved":False,"patram_configured":os.environ.get("KADI_READER","").lower()=="patram","patram_inference_verified":False,"storage":"AES-GCM original/artifact objects; local metadata DB","network":"local trusted operator; no enterprise authentication","limits":{"max_file_bytes":MAX_BYTES,"max_files":MAX_FILES}}
@app.get("/api/deliveries")
def listing():
    with db() as c: rows=c.execute("SELECT data FROM deliveries").fetchall()
    values=[]
    for row in rows:
        d=json.loads(row[0])
        try:
            if d.get("network_link"): d=detail(d["id"]); d.pop("audit",None)
            else: d=read_delivery(d["id"])
        except HTTPException:
            d["result"]={"status":STATUS_REVIEW}
            d["title"]="Audit integrity issue: "+str(d.get("title","Delivery"))[:100]
        values.append(d)
    rank={STATUS_HOLD:0,STATUS_REVIEW:1,"CHAIN COMPLETE: now do the lab test":2,"CHAIN AND TEST COMPLETE":3}
    values.sort(key=lambda d:(rank.get(d["result"]["status"],9),d["created_at"]))
    return {"deliveries":[{"id":d["id"],"title":d["title"],"created_at":d["created_at"],"status":d["result"]["status"],"document_count":len(d["packet"]["documents"])} for d in values]}
@app.post("/api/deliveries")
def create(body:dict=Body(...)): return public_delivery(new_delivery(body))
@app.get("/api/deliveries/{id}")
def detail(id:str):
    with LOCK:
        d=read_delivery(id)
        if d.get("network_link"):
            before=canonical([d.get("result"),d.get("network_status")]); evaluate(d)
            if before!=canonical([d.get("result"),d.get("network_status")]): save(d,"network_refresh")
        return public_delivery(d)
@app.post("/api/deliveries/{id}/link-network")
def link_network(id:str,body:dict=Body(...)):
    tenant=body.get("tenant"); drum=body.get("drum_id")
    if not isinstance(tenant,str) or not isinstance(drum,str) or not tenant or not drum: raise HTTPException(422,"Tenant and drum required")
    with LOCK:
        d=read_delivery(id); d["network_link"]={"tenant":tenant,"drum_id":drum}; evaluate(d)
        return public_delivery(save(d,"network_link",d["network_link"]))

@app.patch("/api/deliveries/{id}")
def patch(id:str,body:dict=Body(...)):
    with LOCK:
        d=read_delivery(id)
        if "title" in body: d["title"]=str(body["title"])[:150]
        names=[]
        for name in ("order","arrival","sample"):
            if name in body:
                d["packet"].setdefault(name,{}).update(metadata(body,name)); names.append(name)
        if names or "metadata_review_note" in body:
            attestation(d,body,names or ("order","arrival","sample"))
        evaluate(d)
        return public_delivery(save(d,"metadata_review",{"changed":list(body)}))
@app.post("/api/deliveries/{id}/intake")
async def intake(id:str,files:list[UploadFile]=File(...)):
    read_delivery(id)
    if not 1<=len(files)<=MAX_FILES: raise HTTPException(413,"Upload 1–40 files")
    entries=[]
    for file in files:
        name=allowed_filename(file.filename); raw=await file.read(MAX_BYTES+1)
        if not raw or len(raw)>MAX_BYTES: raise HTTPException(413,"File empty or too large")
        media=upload_type(raw,name); entries.append((name,store_bytes(raw),media))
    return enqueue(id,entries)
@app.get("/api/jobs/{jid}")
def job(jid:str):
    with LOCK:
        if jid not in JOBS: raise HTTPException(404,"Job unavailable (jobs are process-local)")
        return dict(JOBS[jid])
@app.get("/api/jobs/{jid}/page/{i}")
def job_page(jid:str,i:int):
    """A small picture of an uploaded file, shown while it is being read."""
    with LOCK:files=list(JOBS.get(jid,{}).get("files") or [])
    if not 0<=i<len(files): raise HTTPException(404,"Page unavailable")
    return Response(small_picture(files[i]["sha"]),media_type="image/jpeg",headers={"Cache-Control":"private, max-age=600"})
@app.get("/api/deliveries/{id}/documents/{docid}/small")
def small(id:str,docid:str):
    d=read_delivery(id); doc=next((x for x in d["packet"]["documents"] if x["id"]==docid),None)
    if not doc: raise HTTPException(404,"Document not found")
    return Response(small_picture(doc["hash"],(doc.get("pages") or [{}])[0].get("page",1)),media_type="image/jpeg",headers={"Cache-Control":"private, max-age=600"})
@app.post("/api/deliveries/{id}/review")
def review(id:str,body:dict=Body(...)):
    action=body.get("action"); reason=str(body.get("reason","")).strip()
    if action not in {"confirm","correct","reject"} or not reason: raise HTTPException(422,"Choose confirm/correct/reject and provide an audit reason")
    with LOCK:
        d=read_delivery(id)
        doc=next((x for x in d["packet"]["documents"] if x["id"]==body.get("document_id")),None)
        if doc is None: raise HTTPException(404,"Document not found")
        fields=doc.setdefault("fields",{}); field=body.get("field")
        if not isinstance(field,str) or not field or len(field)>80: raise HTTPException(422,"Field required")
        prev=fields.get(field)
        if action=="confirm" and (not isinstance(prev,dict) or prev.get("value") is None): raise HTTPException(422,"No value to confirm")
        value=(prev.get("value") if isinstance(prev,dict) else prev) if action=="confirm" else body.get("value")
        if action=="correct" and (value is None or value==""): raise HTTPException(422,"Corrected value required")
        new=dict(prev) if isinstance(prev,dict) else {}
        new.update(value=value if action!="reject" else None,state="READ" if action!="reject" else "UNREADABLE",proof="HUMAN_CONFIRMED" if action!="reject" else "UNLOCATED",human_correction={"action":action,"reason":reason[:1000],"at":now(),"previous":prev})
        fields[field]=new
        evaluate(d)
        return public_delivery(save(d,"human_review",{"document_id":doc["id"],"field":field,"action":action,"reason":reason[:1000]}))
@app.get("/api/deliveries/{id}/documents/{docid}/original")
def original(id:str,docid:str):
    d=read_delivery(id); doc=next((x for x in d["packet"]["documents"] if x["id"]==docid),None)
    if not doc: raise HTTPException(404,"Document not found")
    return Response(object_bytes(doc["hash"]),media_type=doc.get("original_media","application/octet-stream"),headers={"Content-Security-Policy":"sandbox"})
@app.get("/api/deliveries/{id}/artifacts/{name}")
def artifact(id:str,name:str):
    a=read_delivery(id)["artifacts"].get(name)
    if not a: raise HTTPException(404,"Artifact not found")
    return Response(object_bytes(a["hash"]),media_type=a["media"],headers={"Content-Security-Policy":"sandbox"})
@app.get("/api/demo")
def demo_list(): return {"demos":[{k:d[k] for k in ("id","title","description") if k in d} for d in demos()]}
@app.post("/api/demo/{demo_id}")
def load_demo(demo_id:str):
    demo=next((d for d in demos() if d["id"]==demo_id),None)
    if not demo: raise HTTPException(404,"Demo not found")
    names=demo.get("files") or [d["path"] for d in demo.get("documents",[])]
    names=list(dict.fromkeys(names))
    entries=[]
    for name in names:
        p=demo_path(name); raw=p.read_bytes(); media=upload_type(raw,p.name); entries.append((p.name,store_bytes(raw),media))
    if not entries: raise HTTPException(422,"Demo contains no files")
    d=new_delivery({"title":demo.get("title","Synthetic demo"),"order":demo.get("order") or {},"arrival":demo.get("arrival") or {},"sample":demo.get("sample") or {},"metadata_review_note":"Synthetic demonstration: order, arrival and sampling metadata declared by simulated operator; document values still read from files."})
    return enqueue(d["id"],entries)
@app.get("/api/network")
def network_meta(): return {"mode":"research, local trusted operator","actions":sorted(NETWORK_ACTIONS),"note":"A ledger flag starts investigation; it is not proof of fraud."}
NETWORK_ACTIONS={"register_tenant","make","handoff","receive","repack","gate","sample","lab_result","use","possible_link","import_alert","confirm_alert","recall","ledger","history","status","verify_audit","list_alerts","alert_matches","list_tenants","list_drums"}
@app.post("/api/network/photo")
async def net_photo(file:UploadFile=File(...)):
    name=allowed_filename(file.filename); raw=await file.read(MAX_BYTES+1)
    if not raw or len(raw)>MAX_BYTES: raise HTTPException(413,"Upload too large")
    media=upload_type(raw,name); sha=store_bytes(raw)
    observations={}
    if media.startswith("image/"):
        try:
            from .intake import ingest
            doc=await run_in_threadpool(lambda:ingest(raw,filename=name,proof=True))
            for field in ("drum_number","batch","seal_number","seal_state"):
                f=doc.get("fields",{}).get(field,{})
                if isinstance(f,dict): observations[field]={k:f.get(k) for k in ("value","raw","state","proof","box")}
        except Exception as e:
            observations={"error":"Photo reading unavailable; manual review required: "+type(e).__name__}
    with LOCK,db() as c: c.execute("INSERT INTO uploads(hash,filename,media,observations) VALUES(?,?,?,?) ON CONFLICT(hash) DO UPDATE SET observations=excluded.observations",(sha,name,media,canonical(observations)))
    return {"sha256":sha,"filename":name,"media":media,"observations":observations,"statement":"Printed identifiers only; inspect the physical seal and record human observation."}
@app.post("/api/watch/parse")
def watch_parse(body:dict=Body(...)):
    from .alerts import candidates,source_url
    try:
        host=source_url(body.get("source_url"))
        text=body.get("text")
        sha=body.get("file_sha256")
        if sha:
            with db() as c: row=c.execute("SELECT filename,media FROM uploads WHERE hash=?",(sha,)).fetchone()
            if not row: raise ValueError("Upload the alert file first")
            from .intake import ingest
            raw=object_bytes(sha)
            doc=ingest(raw,filename=row["filename"],proof=False)
            text="\n".join(str(p.get("text","")) for p in doc.get("pages",[]))
        elif isinstance(text,str):
            if len(text)>300000: raise ValueError("Source text too long")
            sha=store_bytes(text.encode("utf-8"))
        else: raise ValueError("Provide pasted alert text or uploaded document")
        result=candidates(text)
        return {**result,"source_sha256":sha,"source_host":host}
    except ValueError as e: raise HTTPException(422,str(e))
@app.get("/api/network/tenants")
def tenants(): return {"result":get_network().list_tenants()}
@app.get("/api/network/drums/{tenant}")
def drums(tenant:str): return {"result":get_network().list_drums(tenant)}
@app.post("/api/network/{action}")
def net_action(action:str,body:dict=Body(default={})):
    if action not in NETWORK_ACTIONS: raise HTTPException(404,"Unsupported network action")
    try:
        net=get_network(); fn=getattr(net,action)
        if action=="status":
            # A user-supplied boolean is not evidence. Only a linked evaluated packet can authorize this research status.
            body=dict(body)
            delivery_id=body.pop("delivery_id",None)
            body["chain_complete"]=False
            if delivery_id:
                d=read_delivery(delivery_id)
                if d.get("network_link")=={"tenant":body.get("tenant"),"drum_id":body.get("drum_id")}:
                    evaluate(d)
                    status=dict(d.get("network_status",{}))
                    status["result"]=d["result"]["status"]
                    status["release_authorized"]=False
                    return {"result":status}
        if action=="gate":
            body=dict(body)
            note=body.get("review_note")
            if not isinstance(note,str) or not note.strip(): raise ValueError("Inspect physical seal and enter a human review note; a photo cannot prove seal integrity")
            fields={"drum_number":("drum_id","observed_drum"),"batch":("batch","observed_batch"),"seal_number":("seal","observed_seal")}
            observed={}; photo_conflicts=[]
            for photo_field in ("photo_sha256","label_photo_sha256"):
                photo_hash=body.get(photo_field)
                if photo_hash:
                    with db() as c: row=c.execute("SELECT observations FROM uploads WHERE hash=?",(photo_hash,)).fetchone()
                    if row:
                        candidates=json.loads(row["observations"])
                        for field,(network_field,typed_field) in fields.items():
                            f=candidates.get(field)
                            if isinstance(f,dict) and f.get("state")=="READ" and f.get("proof")=="GROUNDED":
                                candidate={"value":str(f["value"]),"raw":f.get("raw"),"box":f.get("box"),"state":"READ","proof":"GROUNDED","photo_sha256":photo_hash}
                                # If two grounded photos differ, retain the one that contradicts the typed observation.
                                norm=lambda v: str(v).strip().casefold() if field=="batch" else str(v).strip()
                                previous=observed.get(network_field)
                                if previous and previous["photo_sha256"]!=candidate["photo_sha256"] and norm(previous["value"])!=norm(candidate["value"]):
                                    photo_conflicts.append({"field":network_field,"observations":[{"value":previous["value"],"photo_sha256":previous["photo_sha256"]},{"value":candidate["value"],"photo_sha256":candidate["photo_sha256"]}]})
                                if not previous or norm(candidate["value"])!=norm(body.get(typed_field)):
                                    observed[network_field]=candidate
            if "observation_provenance" in inspect.signature(fn).parameters:
                body["observation_provenance"]={"source":"photo_ocr","photo_sha256":body.get("photo_sha256"),"fields":observed,"photo_conflicts":photo_conflicts,"engine":"Kadi OCR-assisted typed observation; explicit human seal check"}
        if action=="import_alert" and body.get("source_sha256"):
            object_bytes(body["source_sha256"])
        inspect.signature(fn).bind(**body)
        for name in ("photo_sha256","label_photo_sha256","report_sha256"):
            if body.get(name):
                with db() as c: row=c.execute("SELECT media FROM uploads WHERE hash=?",(body[name],)).fetchone()
                if row is None: raise ValueError("Upload the physical photo or original report first")
                if name in {"photo_sha256","label_photo_sha256"} and not row["media"].startswith("image/"): raise ValueError("Physical evidence must be an image")
        with LOCK: result=fn(**body)
        return {"result":result}
    except HTTPException: raise
    except (ValueError,TypeError,KeyError,PermissionError) as e: raise HTTPException(422,str(e)[:350])
    except sqlite3.IntegrityError as e: raise HTTPException(409,"Conflicting network record")
@app.get("/api/deliveries/{id}/inspection")
def inspection(id:str):
    d=public_delivery(read_delivery(id)); esc=lambda x:html.escape(str(x))
    rows="".join(f"<tr><td>{esc(f.get('rule'))}</td><td>{esc(f.get('severity'))}</td><td>{esc(f.get('message'))}</td><td>{esc(f.get('evidence'))}</td></tr>" for f in d["result"].get("findings",[]))
    docs="".join(f"<li>{esc(x.get('filename'))} · {esc(x.get('type'))} · SHA-256 {esc(x.get('hash'))}</li>" for x in d["packet"]["documents"])
    return HTMLResponse(f"""<!doctype html><meta charset=utf-8><title>Kadi inspection record</title><style>body{{font:16px system-ui;margin:3em;color:#183634}} table{{width:100%;border-collapse:collapse}}td,th{{padding:8px;border:1px solid #999;text-align:left}}pre{{white-space:pre-wrap;word-break:break-word}}@media print{{button{{display:none}}}}</style><button onclick="print()">Print</button><h1>Kadi inspection record</h1><h2>{esc(d['title'])}</h2><h3>{esc(d['result']['status'])}</h3><p>Research prototype. This is not a material release decision. Qualified person required.</p><p>Created {esc(d['created_at'])} | Audit integrity {esc(d['audit_valid'])}</p><h2>Findings</h2><table><tr><th>Rule</th><th>Severity</th><th>Finding</th><th>Evidence</th></tr>{rows}</table><h2>Original documents</h2><ul>{docs}</ul><h2>Structured evidence and signed audit</h2><pre>{esc(json.dumps(d,indent=2,ensure_ascii=False))}</pre>""")
@app.get("/")
def index():
    p=BASE/"web"/"index.html"
    if not p.exists(): return HTMLResponse("<h1>Kadi</h1><p>Interface building. API docs: /api/docs</p>")
    return FileResponse(p)
@app.get("/{asset}")
def web_asset(asset:str):
    if asset not in {"styles.css","app.js","sw.js","manifest.json","manifest.webmanifest","icon.svg"}: raise HTTPException(404)
    p=BASE/"web"/asset
    if not p.is_file(): raise HTTPException(404)
    return FileResponse(p)
app.mount("/web",StaticFiles(directory=str(BASE/"web"),check_dir=False),name="web")

