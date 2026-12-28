"""Kadi's local trusted-operator handoff, gate, sample, ledger, recall and alert prototype.

Quantities use integer grams, percentages use exact Decimals. An event is a
signed statement, not proof that a physical action occurred. SQLite stores
private evidence locally; production needs independent authentication,
encryption/access control and external signed checkpoints. There is no live
regulator feed, automated release, or claim of drug safety.
"""
from __future__ import annotations
from contextlib import contextmanager
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from pathlib import Path
import copy
import hmac
import json
import os
import re
import secrets
import sqlite3
import tempfile
from datetime import datetime, timezone
from uuid import uuid4

ROLES={"maker","importer","trader","repacker","factory","lab","regulator"}
SUPPLIERS={"maker","importer","trader","repacker"}
ZERO="0"*64
KADI_LIMIT="0.10"  # prototype only, expert review required
SCHEMA="kadi-event-v1"


class NetworkError(ValueError):pass
class AuditError(NetworkError):pass


def _need(ok,message):
    if not ok:raise NetworkError(message)


def _json(x):
    try:return json.dumps(x,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False).encode("utf-8")
    except (ValueError,TypeError,UnicodeError) as e:raise NetworkError("Evidence must be finite JSON") from e


def _txt(x,name="value",maxlen=512):
    _need(isinstance(x,str) and bool(x.strip()) and len(x)<=maxlen,f"Missing or invalid {name}")
    return x.strip()


def _sha(x,name):
    _need(isinstance(x,str) and re.fullmatch(r"[0-9a-fA-F]{64}",x) is not None,f"Required SHA-256 of {name}")
    return x.lower()


def _quantity(x,allow_zero=False):
    _need(type(x) is not bool,"Boolean is not quantity")
    try:d=Decimal(str(x))*1000
    except (InvalidOperation,ValueError):raise NetworkError("Invalid kg quantity") from None
    _need(d.is_finite() and d==d.to_integral_value() and (d>=0 if allow_zero else d>0) and d<=10**12,"Quantity must be exact nonnegative/positive grams expressed in kg")
    return int(d)


def _pct(x):
    _need(type(x) is not bool,"Boolean is not a lab reading")
    try:v=Decimal(str(x))
    except (InvalidOperation,ValueError):raise NetworkError("Invalid percentage") from None
    _need(v.is_finite() and 0<=v<=100,"Lab percentage must be finite 0–100")
    return str(v.normalize())


def _evidence(x):
    _need(isinstance(x,(str,dict,list)) and bool(x) and (not isinstance(x,str) or x.strip()),"Required evidence reference")
    _need(len(_json(x))<=65536,"Evidence reference too large; store original separately")
    return copy.deepcopy(x)


def _kg(n):return str(Decimal(n)/1000)


class Network:
    def __init__(self,db_path):
        self._tmp=None
        if str(db_path)==":memory:":
            self._tmp=tempfile.TemporaryDirectory(prefix="kadi-network-")
            db_path=Path(self._tmp.name)/"ledger.sqlite"
        self.path=Path(db_path)
        self.path.parent.mkdir(parents=True,exist_ok=True)
        self.key_path=self.path.with_suffix(self.path.suffix+".operator-key")
        if self.path.exists() and not self.key_path.exists():
            raise AuditError("Existing ledger has no operator key; refusing to create replacement")
        try:
            fd=os.open(self.key_path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        except FileExistsError:pass
        else:
            with os.fdopen(fd,"wb") as f:f.write(secrets.token_bytes(32))
        self.key=self.key_path.read_bytes()
        if len(self.key)!=32:raise AuditError("Invalid operator key")
        with self._connection() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS events(
                    seq INTEGER PRIMARY KEY, tenant TEXT NOT NULL,
                    kind TEXT NOT NULL, at TEXT NOT NULL, payload TEXT NOT NULL,
                    prev TEXT NOT NULL, mac TEXT NOT NULL UNIQUE);
                CREATE TRIGGER IF NOT EXISTS events_no_update BEFORE UPDATE ON events
                  BEGIN SELECT RAISE(ABORT,'append-only event store'); END;
                CREATE TRIGGER IF NOT EXISTS events_no_delete BEFORE DELETE ON events
                  BEGIN SELECT RAISE(ABORT,'append-only event store'); END;
            """)

    @contextmanager
    def _connection(self,write=False):
        db=sqlite3.connect(self.path,timeout=10,isolation_level=None)
        db.row_factory=sqlite3.Row
        try:
            if write:db.execute("BEGIN IMMEDIATE")
            yield db
            if write:db.execute("COMMIT")
        except BaseException:
            if write and db.in_transaction:db.execute("ROLLBACK")
            raise
        finally:db.close()

    def _sign(self,data,domain=b"event\0"):
        return hmac.new(self.key,domain+_json(data),sha256).hexdigest()

    def _token(self,maker,batch):
        # Keyed, domain-separated, exact case/whitespace-normalized identifiers;
        # near matches are not merged. Trusted operator is allowed to match.
        return self._sign([_txt(maker,"maker").casefold(),_txt(batch,"batch").casefold()],b"batch\0")

    def _verified(self,db):
        events=[]; previous=ZERO
        for n,r in enumerate(db.execute("SELECT * FROM events ORDER BY seq"),1):
            try:p=json.loads(r["payload"]);body={"schema":SCHEMA,"seq":r["seq"],"tenant":r["tenant"],"kind":r["kind"],"at":r["at"],"payload":p,"prev":r["prev"]}
            except Exception as e:raise AuditError("Unreadable event") from e
            if r["seq"]!=n or r["prev"]!=previous or not hmac.compare_digest(r["mac"],self._sign(body)):
                raise AuditError(f"Audit chain mismatch at record {n}")
            previous=r["mac"]
            events.append(dict(body,mac=previous))
        return events

    def _append(self,db,events,tenant,kind,payload):
        seq=len(events)+1;prev=events[-1]["mac"] if events else ZERO
        at=datetime.now(timezone.utc).isoformat()
        body={"schema":SCHEMA,"seq":seq,"tenant":tenant,"kind":kind,"at":at,"payload":payload,"prev":prev}
        mac=self._sign(body)
        db.execute("INSERT INTO events(seq,tenant,kind,at,payload,prev,mac) VALUES(?,?,?,?,?,?,?)",(seq,tenant,kind,at,_json(payload).decode(),prev,mac))
        e=dict(body,mac=mac);events.append(e)
        return e

    def _state(self,events):
        s={"tenants":{"operator":"operator"},"drums":{},"samples":{},"alerts":{},"uses":[],"possible":[],"flags":[]}
        for e in events:
            a,k,p=e["tenant"],e["kind"],e["payload"];d=s["drums"]
            if k=="tenant":s["tenants"][p["name"]]=p["role"]
            elif k=="make":
                d[p["drum_id"]]=dict(p,owner=a,members=[a],remaining_g=p["quantity_g"],received=True,active=True,gate=None,lab_sample_ids=[],parent=None,root=p["root"])
            elif k=="handoff":
                r=d[p["drum_id"]];r["owner"]=p["buyer"];r["members"].append(p["buyer"]);r["received"]=False;r["gate"]=None
            elif k=="receive":d[p["drum_id"]]["received"]=True
            elif k=="repack":
                r=d[p["source_drum"]];r["active"]=False;r["remaining_g"]=0
                for q in p["new_drums"]:
                    d[q["drum_id"]]=dict(q,owner=a,members=list(dict.fromkeys(r["members"]+[a])),remaining_g=q["quantity_g"],received=True,active=True,gate=None,lab_sample_ids=[],parent=r["drum_id"],root=r["root"],maker=r["maker"],product=r["product"])
            elif k=="gate":d[p["drum_id"]]["gate"]=dict(p,event_seq=e["seq"])
            elif k=="sample":
                s["samples"][p["sample_id"]]=dict(p,owner=a,result=None)
                d[p["drum_id"]]["lab_sample_ids"].append(p["sample_id"])
            elif k=="lab":s["samples"][p["sample_id"]]["result"]=dict(p,lab=a,event_seq=e["seq"])
            elif k=="use":
                d[p["drum_id"]]["remaining_g"]-=p["quantity_g"];s["uses"].append(dict(p,tenant=a,event_seq=e["seq"]))
            elif k=="possible":s["possible"].append(dict(p,tenant=a,event_seq=e["seq"]))
            elif k=="alert_import":s["alerts"][p["alert_id"]]=dict(p,tenant=a,confirmed=False)
            elif k=="alert_confirm":s["alerts"][p["alert_id"]].update(confirmed=True,confirmation=p["review_note"],confirmed_by=a)
            elif k=="discrepancy":s["flags"].append(dict(p,tenant=a,event_seq=e["seq"]))
        return s

    def _load(self,db):
        ev=self._verified(db)
        return ev,self._state(ev)

    def _role(self,s,tenant,allowed=None):
        _need(tenant in s["tenants"],"Unknown tenant")
        r=s["tenants"][tenant]
        _need(allowed is None or r in allowed,"Tenant role cannot perform this action")
        return r

    def _owned(self,s,tenant,drum_id,active=True):
        self._role(s,tenant)
        r=s["drums"].get(drum_id)
        _need(r is not None and r["owner"]==tenant,"Unknown or inaccessible drum")
        _need(not active or r["active"],"Drum retired")
        return r

    def _known(self,s,tenant,drum_id):
        self._role(s,tenant)
        r=s["drums"].get(drum_id)
        _need(r is not None and (tenant=="operator" or tenant in r["members"]),"Unknown or inaccessible drum")
        return r

    def _flag(self,db,events,tenant,r,reason,attempt_g=None):
        return self._append(db,events,tenant,"discrepancy",{"drum_id":r["drum_id"],"root":r["root"],"reason":reason,"attempt_g":attempt_g,"investigation_only":True})

    def register_tenant(self,tenant,role):
        tenant=_txt(tenant,"tenant")
        _need(role in ROLES and tenant!="operator","Unsupported tenant role or reserved role")
        with self._connection(True) as db:
            e,s=self._load(db)
            _need(tenant not in s["tenants"],"Tenant already registered")
            self._append(db,e,"operator","tenant",{"name":tenant,"role":role})
        return {"tenant":tenant,"role":role,"status":"recorded"}

    def make(self,tenant,drum_id,batch,product,quantity_kg,seal,evidence):
        drum_id,batch,product,seal=(_txt(drum_id,"drum"),_txt(batch,"batch"),_txt(product,"product"),_txt(seal,"seal"))
        grams=_quantity(quantity_kg);proof=_evidence(evidence)
        with self._connection(True) as db:
            e,s=self._load(db);self._role(s,tenant,{"maker"})
            _need(drum_id not in s["drums"],"Drum code already registered")
            _need(all(r["seal"]!=seal for r in s["drums"].values()),"Seal code already recorded")
            p={"drum_id":drum_id,"batch":batch,"maker":tenant,"product":product,"quantity_g":grams,"seal":seal,"root":self._token(tenant,batch),"evidence":proof}
            event=self._append(db,e,tenant,"make",p)
        return {"drum_id":drum_id,"batch_token":p["root"],"quantity_kg":_kg(grams),"event_seq":event["seq"],"status":"recorded"}

    def handoff(self,tenant,drum_id,buyer,seal,evidence):
        buyer,seal=_txt(buyer,"buyer"),_txt(seal,"seal");proof=_evidence(evidence)
        with self._connection(True) as db:
            e,s=self._load(db);self._role(s,tenant,SUPPLIERS)
            self._role(s,buyer,{"importer","trader","repacker","factory"})
            r=self._known(s,tenant,drum_id)
            if r["owner"]!=tenant or not r["active"] or r["remaining_g"]!=r["quantity_g"]:
                self._flag(db,e,tenant,r,"Handoff exceeds currently held intact inventory")
                return {"status":"HOLD","reason":"Inventory discrepancy; investigation required"}
            _need(tenant!=buyer and r["received"],"Self handoff or unreceived inventory")
            if seal!=r["seal"]:
                self._flag(db,e,tenant,r,"Handoff seal mismatch")
                return {"status":"HOLD","reason":"Seal mismatch"}
            event=self._append(db,e,tenant,"handoff",{"drum_id":drum_id,"buyer":buyer,"seal":seal,"quantity_g":r["remaining_g"],"root":r["root"],"evidence":proof})
            return {"status":"recorded","drum_id":drum_id,"event_seq":event["seq"],"receipt_required":True}

    def receive(self,tenant,drum_id,evidence):
        proof=_evidence(evidence)
        with self._connection(True) as db:
            e,s=self._load(db);r=self._owned(s,tenant,drum_id)
            _need(not r["received"],"Already received")
            event=self._append(db,e,tenant,"receive",{"drum_id":drum_id,"evidence":proof})
        return {"status":"recorded","drum_id":drum_id,"event_seq":event["seq"]}

    def repack(self,tenant,source_drum,new_drums,loss_kg,old_seal,photo_sha256,evidence):
        loss=_quantity(loss_kg,allow_zero=True);photo=_sha(photo_sha256,"old seal photo");proof=_evidence(evidence)
        _need(isinstance(new_drums,list) and 1<=len(new_drums)<=500,"Require new container list")
        new=[{"drum_id":_txt(q["drum_id"],"drum"),"batch":_txt(q["batch"],"batch"),"quantity_g":_quantity(q["quantity_kg"]),"seal":_txt(q["seal"],"seal")} for q in new_drums]
        _need(len({q["drum_id"] for q in new})==len(new) and len({q["seal"] for q in new})==len(new),"Duplicate output drum/seal")
        with self._connection(True) as db:
            e,s=self._load(db);self._role(s,tenant,{"repacker"});r=self._owned(s,tenant,source_drum)
            _need(r["received"],"Source drum not received")
            _need(all(q["drum_id"] not in s["drums"] for q in new),"Output drum already exists")
            _need(all(q["seal"] not in {x["seal"] for x in s["drums"].values()} for q in new),"Output seal reused")
            if old_seal!=r["seal"] or sum(q["quantity_g"] for q in new)+loss!=r["remaining_g"]:
                self._flag(db,e,tenant,r,"Repack mass or old-seal discrepancy",sum(q["quantity_g"] for q in new)+loss)
                return {"status":"HOLD","reason":"Repack mass/seal must match; no new inventory created"}
            event=self._append(db,e,tenant,"repack",{"source_drum":source_drum,"new_drums":new,"loss_g":loss,"old_seal":old_seal,"photo_sha256":photo,"evidence":proof,"root":r["root"]})
        return {"status":"recorded","event_seq":event["seq"],"source_drum":source_drum,"new_drums":[q["drum_id"] for q in new]}

    def gate(self,tenant,drum_id,observed_batch,observed_seal,intact,photo_sha256,observed_drum=None,label_photo_sha256=None,review_note=None,observation_provenance=None):
        photo=_sha(photo_sha256,"seal photo")
        label_photo=_sha(label_photo_sha256,"label photo") if label_photo_sha256 else None
        _need(label_photo is None or label_photo!=photo,"If separate label photo is supplied, it must be a different image; otherwise provide one combined photo")
        review_note=_txt(review_note,"human observation correction note",2000) if review_note is not None else None
        _need(type(intact) is bool,"Seal state must be explicit boolean")
        provenance=copy.deepcopy(observation_provenance)
        grounded=set();conflicts=[]
        if provenance is not None:
            _need(isinstance(provenance,dict) and provenance.get("source")=="photo_ocr","Unrecognized observation provenance")
            _need(provenance.get("photo_sha256")==photo,"OCR provenance not bound to uploaded seal photo")
            _need(len(_json(provenance))<=65536,"Observation provenance too large")
            fields=provenance.get("fields")
            _need(isinstance(fields,dict),"OCR field evidence missing")
            cross=provenance.get("photo_conflicts",[])
            _need(isinstance(cross,list),"Photo conflicts must be an evidence list")
            for item in cross:
                _need(isinstance(item,dict) and item.get("field") in {"drum_id","batch","seal"},"Unknown conflicting identity field")
                observations=item.get("observations")
                _need(isinstance(observations,list) and len(observations)>=2,"Photo conflict needs two observations")
                pairs=[]
                for obs in observations:
                    _need(isinstance(obs,dict) and isinstance(obs.get("value"),str) and obs.get("value").strip(),"Malformed conflicting photo reading")
                    ph=obs.get("photo_sha256")
                    _need(ph==photo or (label_photo is not None and ph==label_photo),"Photo conflict evidence hash differs")
                    val=obs["value"].strip()
                    pairs.append((ph,val.casefold() if item["field"]=="batch" else val))
                _need(len({x[0] for x in pairs})>=2 and len({x[1] for x in pairs})>=2,"Conflicting values must be linked to distinct uploaded photos")
                conflicts.append("Uploaded photos disagree: "+item["field"])
            for name,typed in (("drum_id",observed_drum),("batch",observed_batch),("seal",observed_seal)):
                field=fields.get(name)
                if field is None:continue
                _need(isinstance(field,dict),"Malformed OCR field evidence")
                source_hash=field.get("photo_sha256",photo)
                _need(source_hash==photo or (label_photo is not None and source_hash==label_photo),"OCR field is linked to a different photo")
                if field.get("state")!="READ":continue
                v=field.get("value")
                if not isinstance(v,str) or not v.strip():continue
                norm=lambda x:str(x).strip().casefold() if name=="batch" else str(x).strip()
                if typed is not None and norm(v)!=norm(typed):
                    conflicts.append("OCR/manual observation conflict: "+name)
                elif typed is not None and field.get("proof")=="GROUNDED":
                    grounded.add(name)
        with self._connection(True) as db:
            e,s=self._load(db);r=self._owned(s,tenant,drum_id);_need(r["received"],"Drum not received")
            reasons=list(conflicts)
            if observed_drum is not None and observed_drum!=drum_id:reasons.append("Observed drum code differs")
            if observed_batch is not None and str(observed_batch).strip().casefold()!=r["batch"].casefold():reasons.append("Observed batch differs")
            if observed_seal is not None and observed_seal!=r["seal"]:reasons.append("Observed seal differs")
            if not intact:reasons.append("Seal not intact")
            status="HOLD" if reasons else "NEEDS A PERSON" if any(x is None for x in (observed_drum,observed_batch,observed_seal)) else "MATCH RECORDED"
            if status=="NEEDS A PERSON":reasons.append("Physical identity observation missing")
            if status=="MATCH RECORDED" and len(grounded)<3 and not review_note:
                status="NEEDS A PERSON"
                reasons.append("Photo did not independently ground all three identity values; explicit human review required")
            prior=r.get("gate")
            if status!="HOLD" and prior and prior["status"]=="HOLD" and not review_note:
                status="HOLD";reasons.append("Earlier gate mismatch remains unresolved; human observation correction required")
            prior_ocr_conflict=prior and any(x.startswith(("OCR/manual observation conflict","Uploaded photos disagree")) for x in prior.get("reasons",[]))
            if status=="MATCH RECORDED" and prior_ocr_conflict and {photo,label_photo}=={prior.get("photo_sha256"),prior.get("label_photo_sha256")} and len(grounded)<3:
                status="HOLD";reasons.append("Earlier photo conflict requires new photo evidence or fully grounded reread, not manual override of the same images")
            p={"drum_id":drum_id,"review_note":review_note,"observation_provenance":provenance,"grounded_photo_fields":sorted(grounded),"observation_mode":"photo-grounded text" if len(grounded)==3 and not conflicts else "human review" if review_note and not conflicts else "unresolved","prior_observation_seq":prior["event_seq"] if prior else None,"capture_mode":"separate label/seal photos" if label_photo else "declared combined photo","observed_drum":observed_drum,"observed_batch":observed_batch,"observed_seal":observed_seal,"intact":intact,"photo_sha256":photo,"label_photo_sha256":label_photo,"status":status,"reasons":reasons,"statement":"Recorded observation; OCR text and hashes do not prove contents or detect tampering. Seal state is human-declared."}
            event=self._append(db,e,tenant,"gate",p)
        return dict(p,event_seq=event["seq"])

    def sample(self,tenant,drum_id,sample_id,lab,evidence):
        sample_id=_txt(sample_id,"sample code");proof=_evidence(evidence)
        with self._connection(True) as db:
            e,s=self._load(db);self._role(s,tenant,{"factory"});self._role(s,lab,{"lab"});r=self._owned(s,tenant,drum_id)
            _need(r["received"],"Cannot sample unreceived drum")
            _need(sample_id not in s["samples"],"Sample ID already bound")
            event=self._append(db,e,tenant,"sample",{"drum_id":drum_id,"sample_id":sample_id,"lab":lab,"evidence":proof})
        return {"status":"recorded","sample_id":sample_id,"drum_id":drum_id,"event_seq":event["seq"]}

    def lab_result(self,tenant,sample_id,drum_id,deg_pct,eg_pct,report_sha256,method):
        deg,eg=_pct(deg_pct),_pct(eg_pct);report=_sha(report_sha256,"lab report");method=_txt(method,"lab method")
        with self._connection(True) as db:
            e,s=self._load(db);self._role(s,tenant,{"lab"});sample=s["samples"].get(sample_id)
            _need(sample is not None and sample["lab"]==tenant,"Unknown or inaccessible sample")
            _need(sample["drum_id"]==drum_id,"Lab drum does not match exact sample binding")
            _need(sample["result"] is None,"Sample result already recorded; use a new sample or controlled correction")
            product=s["drums"][drum_id]["product"].casefold().strip()
            pg=product in {"propylene glycol","pg"}
            result=("PASS RECORDED" if Decimal(deg)<=Decimal(KADI_LIMIT) and Decimal(eg)<=Decimal(KADI_LIMIT) else "HOLD") if pg else "NEEDS A PERSON"
            p={"sample_id":sample_id,"drum_id":drum_id,"deg_pct":deg,"eg_pct":eg,"report_sha256":report,"method":method,"status":result,"limit_pct":KADI_LIMIT if pg else None,"rule_version":"prototype-PG-DEG-EG-v1" if pg else None,"expert_review_required":True}
            event=self._append(db,e,tenant,"lab",p)
        return dict(p,event_seq=event["seq"])

    def use(self,tenant,drum_id,medicine_batch,quantity_kg,customer=None,evidence=None):
        grams=_quantity(quantity_kg);medicine_batch=_txt(medicine_batch,"medicine batch");proof=_evidence(evidence)
        customer=_txt(customer,"customer") if customer is not None else None
        with self._connection(True) as db:
            e,s=self._load(db);self._role(s,tenant,{"factory"});r=self._owned(s,tenant,drum_id);_need(r["received"],"Cannot record use of unreceived drum")
            if grams>r["remaining_g"]:
                self._flag(db,e,tenant,r,"Medicine use exceeds remaining material",grams)
                return {"status":"HOLD","reason":"Quantity discrepancy; investigation required"}
            event=self._append(db,e,tenant,"use",{"drum_id":drum_id,"medicine_batch":medicine_batch,"quantity_g":grams,"customer":customer,"evidence":proof,"statement":"Record of reported use, not a release authorization"})
        return {"status":"recorded","event_seq":event["seq"],"drum_id":drum_id,"medicine_batch":medicine_batch}

    def possible_link(self,tenant,drum_id,maker,batch,evidence):
        token=self._token(maker,batch);proof=_evidence(evidence)
        with self._connection(True) as db:
            e,s=self._load(db);self._owned(s,tenant,drum_id,False)
            event=self._append(db,e,tenant,"possible",{"drum_id":drum_id,"root":token,"evidence":proof})
        return {"status":"possible link recorded","event_seq":event["seq"]}

    def _recall(self,s,tenant,token):
        role=self._role(s,tenant)
        visible=lambda r:tenant=="operator" or tenant in r["members"]
        confirmed={rid for rid,r in s["drums"].items() if r["root"]==token and visible(r)}
        possibles={p["drum_id"] for p in s["possible"] if p["root"]==token and visible(s["drums"][p["drum_id"]])}-confirmed
        # Propagate a possible lineage to descendants, never promote to confirmed.
        changed=True
        while changed:
            old=len(possibles)
            possibles.update(rid for rid,r in s["drums"].items() if r["parent"] in possibles and visible(r) and rid not in confirmed)
            changed=len(possibles)>old
        def rows(ids):
            return [{"drum_id":i,"batch":s["drums"][i]["batch"],"active":s["drums"][i]["active"]} for i in sorted(ids)]
        def uses(ids):
            return [{"drum_id":u["drum_id"],"medicine_batch":u["medicine_batch"],"quantity_kg":_kg(u["quantity_g"]),"customer":u["customer"]} for u in s["uses"] if u["drum_id"] in ids and (tenant=="operator" or u["tenant"]==tenant)]
        return {"batch_token":token if tenant=="operator" or confirmed or possibles else None,"confirmed_drums":rows(confirmed),"possible_drums":rows(possibles),"confirmed_medicine":uses(confirmed),"possible_medicine":uses(possibles),"scope":"Tenant-visible records only; not a complete real-world recall","statement":"Investigate possible links; do not treat as confirmed"}

    def recall(self,tenant,maker,batch):
        with self._connection() as db:
            _,s=self._load(db);return self._recall(s,tenant,self._token(maker,batch))

    def ledger(self,tenant,maker,batch):
        token=self._token(maker,batch)
        with self._connection() as db:
            e,s=self._load(db);self._role(s,tenant)
            linked=[r for r in s["drums"].values() if r["root"]==token and tenant in r["members"]]
            _need(tenant=="operator" or linked,"Unknown or inaccessible batch")
            flags=[f for f in s["flags"] if f["root"]==token]
            owned=sum(r["remaining_g"] for r in linked if r["owner"]==tenant and r["active"])
            result={"batch_token":token,"own_remaining_kg":_kg(owned),"investigation_flag":bool(flags),"flag_count":len(flags),"statement":"Flag starts investigation, not proof of fraud. No other member's customer or price data."}
            if tenant=="operator":
                made=sum(ev["payload"]["quantity_g"] for ev in e if ev["kind"]=="make" and ev["payload"]["root"]==token)
                remaining=sum(r["remaining_g"] for r in s["drums"].values() if r["root"]==token and r["active"])
                consumed=sum(u["quantity_g"] for u in s["uses"] if s["drums"][u["drum_id"]]["root"]==token)
                loss=sum(ev["payload"]["loss_g"] for ev in e if ev["kind"]=="repack" and ev["payload"]["root"]==token)
                result.update(made_kg=_kg(made),remaining_kg=_kg(remaining),consumed_kg=_kg(consumed),loss_kg=_kg(loss),mass_conserved=made==remaining+consumed+loss)
            return result

    def import_alert(self,tenant,source_url,title,maker,batch,source_date=None,source_sha256=None,excerpt=None):
        source_url,title=_txt(source_url,"alert source URL",2000),_txt(title,"alert title",2000)
        _need(source_url.startswith(("https://","http://")),"Source URL required; not fetched or authenticated")
        source_sha256=_sha(source_sha256,"manually imported alert source") if source_sha256 is not None else None
        excerpt=_txt(excerpt,"source excerpt",4000) if excerpt is not None else None
        if source_date is not None:source_date=_txt(source_date,"source date",80)
        alert_id=uuid4().hex;token=self._token(maker,batch)
        with self._connection(True) as db:
            e,s=self._load(db);self._role(s,tenant,{"operator","factory","regulator"})
            event=self._append(db,e,tenant,"alert_import",{"alert_id":alert_id,"source_url":source_url,"title":title,"maker":maker,"batch":batch,"root":token,"source_date":source_date,"source_sha256":source_sha256,"excerpt":excerpt})
        return {"status":"NEEDS A PERSON","alert_id":alert_id,"event_seq":event["seq"],"source_sha256":source_sha256,"source_verified":False,"statement":"Manually imported source; hash binds supplied bytes but does not authenticate official source; not an official live alert feed"}

    def confirm_alert(self,tenant,alert_id,review_note):
        note=_txt(review_note,"human review note",2000)
        with self._connection(True) as db:
            e,s=self._load(db);self._role(s,tenant,{"operator","factory","regulator"});a=s["alerts"].get(alert_id)
            _need(a is not None and (a["tenant"]==tenant or tenant=="operator"),"Unknown or inaccessible alert")
            _need(not a["confirmed"],"Alert already confirmed")
            event=self._append(db,e,tenant,"alert_confirm",{"alert_id":alert_id,"review_note":note})
            result=self._recall(s,tenant,a["root"])
        return {"status":"human-confirmed batch match","alert_id":alert_id,"event_seq":event["seq"],"matches":result,"source_sha256":a.get("source_sha256"),"source_verified":False}

    def alert_matches(self,tenant,alert_id):
        with self._connection() as db:
            _,s=self._load(db);self._role(s,tenant);a=s["alerts"].get(alert_id)
            _need(a is not None and a["confirmed"] and (tenant=="operator" or a["tenant"]==tenant or a["tenant"]=="operator"),"Unknown, inaccessible or unconfirmed alert")
            return self._recall(s,tenant,a["root"])

    def status(self,tenant,drum_id,chain_complete=False):
        _need(type(chain_complete) is bool,"Chain completion must be explicit local rule result")
        with self._connection() as db:
            _,s=self._load(db);r=self._known(s,tenant,drum_id)
            # No historical ownership access to later lab/quality decisions.
            _need(tenant=="operator" or r["owner"]==tenant,"Only current owner can view delivery status")
            g=r["gate"]
            labs=[s["samples"][x]["result"] for x in r["lab_sample_ids"] if s["samples"][x]["result"] is not None and s["samples"][x]["owner"]==r["owner"]]
            reasons=[]
            if not r["received"]:reasons.append("Receipt missing")
            if not r["active"]:reasons.append("Drum retired")
            if g and g["status"]=="HOLD":reasons.extend(g["reasons"])
            if any(x["status"]=="HOLD" for x in labs):reasons.append("Lab threshold exceeded")
            if not chain_complete:reasons.append("Document-chain rules have not reported completion")
            if reasons:result="HOLD"
            elif not g or g["status"]!="MATCH RECORDED":
                result="NEEDS A PERSON";reasons.append("Physical drum identity not completely recorded")
            elif not labs:
                result="CHAIN COMPLETE: now do the lab test";reasons.append("No linked lab result recorded")
            elif any(x["status"]!="PASS RECORDED" for x in labs):
                result="NEEDS A PERSON";reasons.append("Lab rule not available for this material")
            else:result="CHAIN AND TEST COMPLETE"
            return {"drum_id":drum_id,"maker":r["maker"],"batch":r["batch"],"product":r["product"],"seal":r["seal"],"owner":r["owner"],"result":result,"chain_complete_reported":chain_complete,"gate":g,"samples":[{"sample_id":x,"lab":s["samples"][x]["lab"],"result_recorded":s["samples"][x]["result"] is not None} for x in r["lab_sample_ids"] if s["samples"][x]["owner"]==r["owner"]],"lab_results":labs,"reasons":reasons,"remaining_kg":_kg(r["remaining_g"]),"release_authorized":False,"statement":"A qualified human must make the release decision; prototype limits need expert review"}

    def history(self,tenant,drum_id):
        with self._connection() as db:
            ev,s=self._load(db);r=self._known(s,tenant,drum_id)
            # Own/direct receipts only. Cross-member quantities/customer details
            # remain confidential, even if the supplied drum is known.
            rows=[]
            for e in ev:
                p=e["payload"]
                related=p.get("drum_id")==drum_id or p.get("source_drum")==drum_id or any(q.get("drum_id")==drum_id for q in p.get("new_drums",[]))
                if not related:continue
                if tenant=="operator" or e["tenant"]==tenant or p.get("buyer")==tenant or (e["kind"]=="lab" and s["samples"][p["sample_id"]]["owner"]==tenant):
                    rows.append(copy.deepcopy(e))
                else:
                    rows.append({"seq":e["seq"],"kind":e["kind"],"at":e["at"],"redacted":True,"mac":e["mac"]})
            return {"drum_id":drum_id,"events":rows,"scope":"Own/authorized receipts; unrelated member details redacted"}

    def list_alerts(self,tenant):
        with self._connection() as db:
            _,s=self._load(db);self._role(s,tenant)
            return [{"alert_id":a["alert_id"],"title":a["title"],"source_url":a["source_url"],
                     "source_date":a["source_date"],"confirmed":a["confirmed"],"source_verified":False,
                     "source_sha256":a.get("source_sha256") if tenant=="operator" or a["tenant"]==tenant else None,
                     "excerpt":a.get("excerpt") if tenant=="operator" or a["tenant"]==tenant else None}
                    for a in s["alerts"].values() if tenant=="operator" or a["tenant"]==tenant or (a["tenant"]=="operator" and a["confirmed"])]

    def list_tenants(self,tenant="operator"):
        with self._connection() as db:
            _,s=self._load(db);self._role(s,tenant)
            return [{"tenant":n,"role":role} for n,role in sorted(s["tenants"].items()) if tenant=="operator" or n==tenant]

    def list_drums(self,tenant):
        with self._connection() as db:
            _,s=self._load(db);self._role(s,tenant)
            return [{"drum_id":r["drum_id"],"batch":r["batch"],"product":r["product"],
                     "active":r["active"],"current_owner":r["owner"] if tenant=="operator" or r["owner"]==tenant else None,
                     "remaining_kg":_kg(r["remaining_g"]) if tenant=="operator" or r["owner"]==tenant else None,
                     "received":r["received"] if tenant=="operator" or r["owner"]==tenant else None}
                    for r in s["drums"].values() if tenant=="operator" or tenant in r["members"]]

    def verify_audit(self,expected_anchor=None):
        with self._connection() as db:
            e=self._verified(db)
        head=e[-1]["mac"] if e else ZERO
        anchor={"records":len(e),"head":head,"signature":self._sign({"records":len(e),"head":head},b"anchor\0")}
        if expected_anchor is not None:
            _need(isinstance(expected_anchor,dict) and expected_anchor==anchor,"External checkpoint mismatch")
        return {"valid":True,"records":len(e),"anchor":anchor,"statement":"HMAC chain verified; externally retained checkpoint needed to detect full rollback/tail truncation"}

