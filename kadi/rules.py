"""Deterministic traceability rules. No pharmaceutical release authorization."""
from __future__ import annotations
from collections import defaultdict
from datetime import date,datetime
from decimal import Decimal,InvalidOperation
from pathlib import Path
import json,re
from .values import KIND,identity,grades,parse_day
NAMES=dict(zip((f"R{i}" for i in range(1,16)),("Original CoA","Batch continuity","Sale/movement evidence","Opening/repack","Licence","Quantity conservation","DEG/EG limits","Seal","Expiry/retest","Grade/order","Page grouping","Cross-document agreement","Chronology","AI instruction","Sample/test link")))
MISSING=object(); UNKNOWN=object()
CONFIG=Path(__file__).resolve().parent.parent/"config"/"rules.json"
TYPES={"certificate_of_analysis":"coa","certificate":"coa","delivery":"delivery_note","license":"licence","repack":"repack_record","label_photo":"label","seal_photo":"seal","lab":"lab_report","import":"import_paper","unclassified":"other","unknown":"other"}
ALIASES={"original_maker":("maker","manufacturer","original_manufacturer"),"issuer":("issued_by","coa_issuer"),"product":("material","ingredient","product_name"),"batch":("batch_number","batch_no","lot"),"number":("document_number","invoice_number","licence_number","license_number"),"made_on":("manufacture_date","manufactured_on","manufacturing_date"),"expiry":("expiry_date","retest","retest_date"),"deg":("deg_result","deg_percent","diethylene_glycol"),"eg":("eg_result","eg_percent","ethylene_glycol"),"date":("event_date","invoice_date","delivery_date","report_date"),"quantity":("qty","net_weight","weight","quantity_kg"),"unit":("quantity_unit","weight_unit"),"buyer":("customer","recipient","factory"),"seller":("supplier","from_firm"),"holder":("licence_holder","licensee","firm"),"type":("licence_type","license_type"),"valid_from":("validity_start","start_date","issued_on"),"valid_to":("validity_end","end_date","valid_until","expiry"),"permitted_activity":("activity","activities","permitted_activities"),"firm":("repacker","holder"),"source_batch":("old_batch","parent_batch"),"new_batch":("output_batch","child_batch"),"quantity_in":("input_quantity","qty_in"),"quantity_out":("output_quantity","qty_out"),"quantity_lost":("loss","lost_quantity"),"old_seal":("old_seals","source_seal"),"new_seal":("new_seals","output_seal"),"seal_number":("seal","seal_id"),"seal_state":("seal_status","condition"),"drum_number":("drum","drum_id","container_id"),"sample_number":("sample","sample_id","sample_no"),"lab":("testing_lab","laboratory"),"method":("test_method",)}
def norm(v):return re.sub(r"\s+"," ",str(v).strip()).casefold()
def key(v):return re.sub(r"[ -]+","_",norm(v))
def known(v):return v is not MISSING and v is not UNKNOWN
def same(a,b):return known(a) and known(b) and norm(a)==norm(b)
def scalar(v):return str(v) if isinstance(v,(Decimal,date)) else v if known(v) else None
def decimal(v):
    if type(v) is bool:raise ValueError("boolean is not numeric")
    raw=str(v).strip().rstrip("%").strip()
    if not re.fullmatch(r"[+-]?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?",raw):raise ValueError("invalid numeric literal")
    n=Decimal(raw.replace(",",""))
    if not n.is_finite():raise ValueError("nonfinite")
    return n
def day(v):
    return parse_day(v)[0]
def split(v):return v if isinstance(v,list) else [x.strip() for x in re.split("[,;|]",str(v)) if x.strip()]
def field(fields,n):
    ks={key(k):k for k in fields}
    return next((ks[key(a)] for a in (n,*ALIASES.get(n,())) if key(a) in ks),None)
class Engine:
    def __init__(self,p,policy):
        self.reps={};self.p=p;self.policy=policy;self.oracle=p.get("synthetic_oracle") is True
        self.docs=[];self.by=defaultdict(list);self.findings=[];self.seen=set()
        self.nodes={};self.edges=[];self.states={r:"PASS" for r in NAMES}
        self.unclassified=bool(p.get("unclassified_pages"));doc_ids=set();doc_hashes=defaultdict(list)
        for i,d in enumerate(p.get("documents",[])):
            if not isinstance(d,dict):self.unclassified=True;continue
            d=dict(d)
            if not d.get("id"):
                d["id"]=f"document-{i+1}";self.add("R11","AMBER","Document identifier missing; temporary identifier assigned.",[d])
            if str(d["id"]) in doc_ids:self.add("R11","RED","Duplicate document identifier in packet.",[d])
            doc_ids.add(str(d["id"]))
            if d.get("hash"):
                # Hash binds the original upload, not a derived group.
                # Only actual source page indexes (not printed page_number)
                # demonstrate disjoint groups; missing indexes fail closed.
                pages=d.get("pages",[])
                indexes=[p.get("page") for p in pages if isinstance(p,dict)]
                source_pages=set(indexes) if indexes and len(indexes)==len(pages) and all(type(i) is int and i>=1 for i in indexes) else set()
                h=str(d["hash"])
                for previous,prev_pages in doc_hashes[h]:
                    if not source_pages or not prev_pages or (source_pages&prev_pages):
                        self.add("R11","AMBER","Repeated original upload has overlapping or unverified source pages; duplicate evidence needs review.",[previous,d])
                doc_hashes[h].append((d,source_pages))
            t=key(d.get("type","other"));d["type"]=TYPES.get(t,t)
            if d["type"]=="other" or d.get("unclassified_pages"):self.unclassified=True
            self.docs.append(d);self.by[d["type"]].append(d);self.node("doc:"+str(d["id"]),"document",str(d["id"]))
        self.arr=self.virtual(p.get("arrival") or p.get("gate"),"arrival")
        if not self.arr and self.by["label"]:
            d=self.by["label"][0];self.arr=dict(d);self.arr["fields"]=dict(d.get("fields",{}))
            # A seal photograph is not a second complete label. It may only
            # evidence a subset; do not overwrite label reads with absent OCR
            # placeholders. Contradictory observed reads are compared below.
            for seal_doc in self.by["seal"]:
                for name in ("batch","drum_number","seal_number","seal_state"):
                    v=self.raw(seal_doc,name)
                    if known(v) and not known(self.raw(self.arr,name)):
                        k=field(seal_doc.get("fields",{}),name)
                        self.arr["fields"][name]=seal_doc["fields"][k]
            # Nobody typed an arrival record, so take the receiver and date from the last delivery note.
            notes=[(self.quiet_day(x),x) for x in self.by["delivery_note"]];notes=[n for n in notes if n[0]]
            if notes:
                last=max(notes,key=lambda n:n[0])[1]
                for name in ("buyer","date"):
                    k=field(last.get("fields",{}),name)
                    if k and not known(self.raw(self.arr,name)):self.arr["fields"][name]=last["fields"][k]
        self.order=self.virtual(p.get("order"),"order");self.sample=self.virtual(p.get("sample"),"sample")
        lab=self.virtual(p.get("lab"),"lab_report")
        if lab:self.by["lab_report"].append(lab)
    def virtual(self,d,t):
        if not isinstance(d,dict) or not d:return None
        return {"id":d.get("id",t),"type":t,"fields":d.get("fields",d)}
    def add(self,r,s,m,ds=(),link=None):
        ids=sorted({str(d.get("id","?")) for d in ds if isinstance(d,dict)})
        link=link or "link:"+r+":"+("-".join(ids) if ids else "packet")
        k=(r,s,m,tuple(ids))
        if k in self.seen:return
        self.seen.add(k);self.findings.append(dict(rule=r,severity=s,message=m,evidence=ids,link=link))
        if self.states.get(r)!="RED":self.states[r]=s
    def absent(self,r,m,ds=()):self.add(r,"AMBER" if self.unclassified else "RED",m,ds)
    def raw(self,d,n):
        if not d:return MISSING
        fs=d.get("fields",{})
        if not isinstance(fs,dict):return UNKNOWN
        k=field(fs,n)
        if k is None:return MISSING
        v=fs[k]
        if isinstance(v,dict) and any(x in v for x in ("state","proof","value")):
            state=str(v.get("state","")).upper();proof=v.get("proof")
            if state=="NOT_ON_PAGE":return MISSING
            if isinstance(proof,dict):proof=proof.get("outcome",proof.get("status"))
            correction=v.get("human_correction")
            human=(proof=="HUMAN_CONFIRMED" and isinstance(correction,dict) and all(k in correction for k in ("action","reason","previous","at")) and correction["action"] in ("confirm","correct") and bool(correction["reason"]) and bool(correction["at"]))
            if state!="READ" or (proof!="GROUNDED" and not human):return UNKNOWN
            v=v.get("value")
        elif not self.oracle:return UNKNOWN
        if v is None or v=="":return MISSING
        return self.canon(n,v,d)
    def canon(self,n,v,d):
        """Give one spelling to values that are the same; ask a person when they only probably are."""
        kind=KIND.get(n)
        if not kind or not isinstance(v,(str,int,float)) or isinstance(v,bool):return v
        core,strict=identity(kind,v,self.policy.get("product_synonyms"))
        known_=self.reps.setdefault(kind,{})
        if kind=="grade" and core not in known_:
            mine=grades(v)
            for other,(rep,_,first) in list(known_.items()):
                if mine and mine&grades(rep):
                    self.add("R10","AMBER",f"Grade is written as {rep} and {v}. Confirm the material meets the ordered grade.",[first,d]);return rep
        if core not in known_:known_[core]=(v,strict,d);return v
        rep,rep_strict,first=known_[core]
        if strict!=rep_strict:
            rule,what={"firm":("R12","Firm name"),"batch":("R2","Batch number")}[kind]
            self.add(rule,"AMBER",f"{what} is written differently: {rep} / {v}. Confirm they are the same.",[first,d])
        return rep
    def quiet_day(self,d):
        v=self.raw(d,"date")
        try:return parse_day(v,order=self.policy.get("date_order","DMY"))[0] if known(v) else None
        except (ValueError,TypeError):return None
    def observed(self,d,n):
        """Optional field is relevant only if source/reader actually observed it."""
        if not d:return False
        fs=d.get("fields",{});k=field(fs,n) if isinstance(fs,dict) else None
        if k is None:return False
        v=fs[k]
        if isinstance(v,dict):
            # READ indicates a proposed observed value even if proof fails.
            return (str(v.get("state","")).upper()=="READ" or
                    bool(v.get("raw")) or bool(v.get("locations")) or
                    v.get("box") is not None or bool(v.get("hint")))
        return self.oracle and v not in (None,"")
    def get(self,d,n,r,req=True):
        v=self.raw(d,n)
        if req and v is UNKNOWN:self.add(r,"AMBER",f"{n} is unreadable or not grounded.",[d])
        elif req and v is MISSING:self.absent(r,f"Required {n} missing.",[d])
        return v
    def eq(self,r,a,b,ds,m):
        if a is UNKNOWN or b is UNKNOWN:self.add(r,"AMBER",f"{m} cannot be verified from uncertain evidence.",ds)
        elif known(a) and known(b) and not same(a,b):self.add(r,"RED",f"{m} differs: {a} vs {b}.",ds)
    def qty(self,d,n,r="R6"):
        v=self.get(d,n,r);u=self.get(d,"unit",r)
        if not known(v) or not known(u):return None
        try:
            q=decimal(v)*decimal(self.policy["quantity_units"][norm(u)])
            if q<0 or (q==0 and n!="quantity_lost"):raise ValueError()
            return q
        except (ValueError,KeyError,ArithmeticError,TypeError):
            known_unit=norm(u) in self.policy["quantity_units"]
            self.add(r,"RED" if known_unit else "AMBER",f"Quantity {v} {u} "+("is not valid." if known_unit else "cannot be converted to kg automatically."),[d]);return None
    def dt(self,d,n,r):
        v=self.get(d,n,r)
        if not known(v):return None
        try:when,unsure=parse_day(v,order=self.policy.get("date_order","DMY"),end=n in ("expiry","retest_date"))
        except (ValueError,TypeError):self.add(r,"AMBER",f"Date in {n} cannot be interpreted: {v}.",[d]);return None
        if unsure and d.get("type") in ("coa","import_paper"):
            # A foreign maker may write month first; an Indian invoice will not.
            self.add(r,"AMBER",f"Date {v} in {n} could be day-first or month-first.",[d])
        return when
    def node(self,i,t,l):self.nodes.setdefault(i,dict(id=i,type=t,label=l));return i
    def firm(self,v):return self.node("firm:"+norm(v),"firm",str(v))
    def batch(self,v):return self.node("batch:"+norm(v),"batch",str(v))
    def edge(self,i,a,b,event,ds,**kw):self.edges.append(dict(id=i,source=a,target=b,event=event,evidence=[str(d["id"]) for d in ds if d],status="PASS",**kw))


    def result(self,d,n,r):
        v=self.raw(d,n)
        if v is MISSING:
            table=self.raw(d,"tests")
            if table is MISSING:table=self.raw(d,"results")
            if table is UNKNOWN:v=UNKNOWN
            elif isinstance(table,dict):v=self.raw({"fields":table},n)
        if v is UNKNOWN:self.add(r,"AMBER",f"{n.upper()} reading uncertain.",[d]);return
        if v is MISSING:self.absent(r,f"{n.upper()} result missing.",[d]);return
        if isinstance(v,str) and re.fullmatch(r"pass|not detected",v.strip(),re.I):
            self.add(r,"AMBER",f"{n.upper()} is reported only as \"{v}\", without a number. Ask for the measured result or its detection limit.",[d]);return
        try:
            fs=d.get("fields",{});k=field(fs,n);printed=str(fs[k].get("raw") if k and isinstance(fs[k],dict) else v)
            below=bool(re.match(r"\s*(?:<|≤|LT\b|less than)",printed,re.I))
            if isinstance(v,str):v=re.sub(r"^(?:<=?|≤)\s*","",v)
            x=decimal(v);limit=decimal(self.policy["limits_percent"][n])
            if below and x>limit:self.add(r,"AMBER",f"{n.upper()} is reported only as below {x}%, but the limit is {limit}%. This does not show it passed.",[d])
            elif x<0 or x>limit:self.add(r,"RED",f"{n.upper()} {x}% is outside illustrative limit {limit}%.",[d])
        except (ValueError,KeyError,ArithmeticError,TypeError):self.add(r,"AMBER",f"Cannot interpret {n.upper()} as percent.",[d])
    def licence(self,f,on,act,ds):
        if not known(f) or on is None:return
        matches=[d for d in self.by["licence"] if same(self.raw(d,"holder"),f)]
        if not matches:
            if any(self.raw(d,"holder") is UNKNOWN for d in self.by["licence"]):self.add("R5","AMBER",f"Potential licence holder unreadable for {f}.",self.by["licence"]+ds)
            else:self.absent("R5",f"Licence missing for {f} ({act}).",ds)
            return
        uncertain=False
        for d in matches:
            vals=[self.raw(d,n) for n in ("number","type","valid_from","valid_to","permitted_activity")]
            if any(v is UNKNOWN for v in vals):uncertain=True;continue
            if any(v is MISSING for v in vals):continue
            num,typ,lo,hi,activity=vals
            try:
                if norm(typ) in {norm(x) for x in self.policy["licence"]["allowed_types"]} and day(lo)<=on<=day(hi) and ({norm(a) for a in split(activity)}&{norm(a) for a in self.policy["licence"]["activities"][act]}):return
            except (ValueError,TypeError,KeyError):pass
        self.add("R5","AMBER" if uncertain else "RED",f"No evidenced licence valid for {f} on {on}, activity {act}.",matches+ds)
    def expiry_missing(self,coa):
        fs=coa.get("fields",{})
        ks={key(k):k for k in fs}
        for a in ("expiry","expiry_date"):
            if a in ks and self.raw({"fields":{a:fs[ks[a]]}},a) is not MISSING:return False
        return True
    def run(self):
        cs=self.by["coa"];sales=self.by["invoice"];moves=self.by["delivery_note"]+self.by["import_paper"];reps=self.by["repack_record"]
        arr=self.arr;order=self.order;coa=cs[0] if cs else None
        if not cs:self.absent("R1","Original maker CoA absent.")
        if len(cs)>1:self.add("R1","AMBER","Multiple CoAs require applicability review.",cs)
        maker=first=product=grade=MISSING;made=expiry=None
        if coa:
            maker=self.get(coa,"original_maker","R1");issuer=self.get(coa,"issuer","R1");first=self.get(coa,"batch","R2")
            product=self.get(coa,"product","R12");grade=self.get(coa,"grade","R10")
            self.eq("R1",maker,issuer,[coa],"Maker/CoA issuer")
            made=self.dt(coa,"made_on","R13")
            # Check whichever of expiry and retest comes first. A retest date is enough on its own.
            # On a scan, "not found" is not proof of absence. It matters if the page mentions a retest date,
            # or if there is no expiry date to rely on.
            seen=self.raw(coa,"retest_date")
            wanted=seen is not MISSING and (seen is not UNKNOWN or self.observed(coa,"retest_date") or self.expiry_missing(coa))
            retest=self.dt(coa,"retest_date","R9") if wanted else None
            if retest and self.expiry_missing(coa):expiry=retest
            else:
                expiry=self.dt(coa,"expiry","R9")
                if retest and expiry:expiry=min(retest,expiry)
            for n in ("deg","eg"):self.result(coa,n,"R7")
            if known(product) and identity("product",product,self.policy.get("product_synonyms"))[0]!=identity("product",self.policy.get("material"))[0]:self.add("R7","AMBER","Material outside configured illustrative rule set.",[coa])
        if not arr:self.absent("R8","Physical arrival/label/seal evidence absent.")
        if not order:self.add("R10","AMBER","Confirm what was ordered.",[])
        last=self.get(arr,"batch","R2") if arr else MISSING
        buyer=self.get(arr,"buyer","R3",False) if arr else MISSING
        if buyer is UNKNOWN:self.add("R3","AMBER","Arrival receiver reading uncertain.",[arr])
        if buyer is MISSING and order:buyer=self.get(order,"buyer","R3")
        arrived=self.dt(arr,"date","R13") if arr else None
        if arrived and expiry and arrived>expiry:self.add("R9","RED","Arrival after reported expiry/retest date.",[coa,arr])
        if made and expiry and made>expiry:self.add("R13","RED","Expiry precedes manufacture.",[coa])
        if made and arrived and arrived<made:self.add("R13","RED","Arrival precedes manufacture.",[coa,arr])
        for d in (arr,order):
            if d:
                self.eq("R12",product,self.get(d,"product","R12"),[coa,d],"Material product")
                self.eq("R10",grade,self.get(d,"grade","R10"),[coa,d],"Grade")
        if arr:
            self.eq("R12",maker,self.get(arr,"original_maker","R12"),[coa,arr],"Manufacturer")
            for labelling in self.by["label"]+self.by["seal"]:
                required={"original_maker","product","batch","drum_number","quantity","unit"} if labelling["type"]=="label" else {"batch","drum_number","seal_number","seal_state"}
                for n,r in (("batch","R2"),("drum_number","R15"),("seal_number","R8"),("seal_state","R8"),("original_maker","R12"),("product","R12"),("grade","R10")):
                    if n in required or self.observed(labelling,n):
                        value=self.get(labelling,n,r,n in required)
                        if value is not MISSING:self.eq(r,self.raw(arr,n),value,[arr,labelling],"Arrival vs label/seal "+n)
                if "quantity" in required or self.observed(labelling,"quantity") or self.observed(labelling,"unit"):
                    a=self.qty(arr,"quantity","R12");b=self.qty(labelling,"quantity","R12")
                    if a is not None and b is not None and a!=b:self.add("R12","RED","Arrival vs label weight differs.",[arr,labelling])
        if known(maker) and known(first):
            self.edge("made:"+str(coa["id"]),self.firm(maker),self.batch(first),"made",[coa],date=scalar(made))
        if not sales:self.absent("R3","Sale chain absent.")
        sr=[];rr=[];used_moves=defaultdict(list);used_sales=defaultdict(list)
        for d in sales:
            # The invoice number only separates two otherwise identical sales, so it is not required here.
            v={n:self.get(d,n,{"seller":"R3","buyer":"R3","number":"R3","batch":"R2","product":"R12","grade":"R10"}[n],n!="number") for n in ("seller","buyer","number","batch","product","grade")}
            seller,receiver,batch=v["seller"],v["buyer"],v["batch"]
            on=self.dt(d,"date","R13");q=self.qty(d,"quantity");seal=self.get(d,"seal_number","R8")
            self.eq("R12",product,v["product"],[coa,d],"Sale product");self.eq("R10",grade,v["grade"],[coa,d],"Sale grade")
            self.licence(seller,on,"seller",[d]);self.licence(receiver,on,"buyer",[d])
            if on and ((made and on<made) or (arrived and on>arrived)):self.add("R13","RED","Sale date outside manufacture-to-arrival interval.",[coa,d,arr])
            candidates=[m for m in moves if all(same(self.raw(m,k),v[k]) for k in ("seller","buyer","batch"))]
            if len(candidates)>1:
                exact=[m for m in candidates if same(self.raw(m,"number"),v["number"])]
                if len(exact)==1:candidates=exact
            if not candidates:
                unclear=any(v[k] is UNKNOWN for k in ("seller","buyer","batch")) or any(self.raw(m,k) is UNKNOWN for m in moves for k in ("seller","buyer","batch"))
                if unclear:self.add("R3","AMBER","Movement matching fields uncertain.",[d]+moves)
                else:self.absent("R3","No matching movement for sale.",[d])
            elif len(candidates)>1:self.add("R3","AMBER","Multiple movements match the sale; allocation requires review.",[d]+candidates)
            else:
                m=candidates[0];used_moves[str(m["id"])].append(d)
                for n in ("seller","buyer","batch","product","grade"):self.eq("R12",self.raw(d,n),self.get(m,n,"R12"),[d,m],f"Sale/movement {n}")
                mq=self.qty(m,"quantity","R12")
                if mq is not None and q is not None and mq!=q:self.add("R12","RED","Sale/movement quantity mismatch after normalization.",[d,m])
                ms=self.get(m,"seal_number","R8");self.eq("R8",seal,ms,[d,m],"Sale/movement seal");self.eq("R12",seal,ms,[d,m],"Repeated seal fact")
                for loc in ("origin","destination","origin_location","destination_location"):
                    l1,l2=self.raw(d,loc),self.raw(m,loc)
                    if known(l1) and known(l2) and not same(l1,l2):self.add("R13","RED","Sale and movement give contradictory "+loc+".",[d,m])
                    elif l1 is UNKNOWN or l2 is UNKNOWN:self.add("R13","AMBER","Location evidence uncertain.",[d,m])
                md=self.dt(m,"date","R13")
                if md and ((on and md<on) or (arrived and md>arrived)):self.add("R13","RED","Movement date precedes sale or follows arrival.",[d,m,arr])
            if all(known(x) for x in (seller,batch,seal)):
                for se in split(seal):
                    k=(norm(seller),norm(batch),norm(se))
                    if used_sales[k]:
                        self.add("R6","RED","The same sealed shipment is documented as sold more than once.",used_sales[k]+[d])
                        self.add("R8","RED","Duplicate outgoing seal for one firm/batch.",used_sales[k]+[d])
                    used_sales[k].append(d)
            sr.append(dict(doc=d,seller=seller,buyer=receiver,batch=batch,date=on,q=q,seal=seal))
            if all(known(x) for x in (seller,receiver,batch)):
                if same(seller,receiver):self.add("R3","RED","Seller and buyer identical.",[d])
                self.batch(batch);self.edge("sale:"+str(d["id"]),self.firm(seller),self.firm(receiver),"sold",[d]+candidates,batch=str(batch),date=scalar(on),quantity_kg=scalar(q))
        for m in moves:
            matches=used_moves[str(m["id"])]
            if len(matches)>1:self.add("R3","RED","One movement is reused for multiple sales.",[m]+matches)
            if not matches and all(known(self.raw(m,k)) for k in ("seller","buyer","batch")):
                possible=any(any(self.raw(d,k) is UNKNOWN for k in ("seller","buyer","batch")) for d in sales)
                self.add("R3","AMBER" if possible or self.unclassified else "RED","Movement is not uniquely matched to a documented sale.",[m])
        for d in reps:
            f=self.get(d,"firm","R4");src=self.get(d,"source_batch","R2");dst=self.get(d,"new_batch","R2")
            on=self.dt(d,"date","R13");qi=self.qty(d,"quantity_in");qo=self.qty(d,"quantity_out");loss=self.qty(d,"quantity_lost")
            old=self.get(d,"old_seal","R8");new=self.get(d,"new_seal","R8");self.get(d,"containers","R4")
            self.licence(f,on,"repacker",[d])
            if None not in (qi,qo,loss) and qo+loss>qi:self.add("R6","RED","Repacked output plus loss exceeds input.",[d])
            if None not in (qi,qo,loss) and qo+loss<=qi:
                gap=qi-qo-loss
                if gap>qi*decimal(self.policy.get("repack_unaccounted_fraction","0.005")):self.add("R6","AMBER",f"Repack record leaves {gap.normalize():f} kg unaccounted for.",[d])
                if loss>qi*decimal(self.policy.get("repack_declared_loss_fraction","0.05")):self.add("R6","AMBER",f"Declared repack loss of {loss.normalize():f} kg is unusually large.",[d])
            if on and ((made and on<made) or (arrived and on>arrived)):self.add("R13","RED","Repack date outside chain chronology.",[d])
            if known(old) and known(new) and {norm(v) for v in split(old)}&{norm(v) for v in split(new)}:self.add("R8","RED","Repack reuses prior seal.",[d])
            rr.append(dict(doc=d,firm=f,source_batch=src,new_batch=dst,date=on,qi=qi,qo=qo,old=old,new=new))
            if known(src) and known(dst):self.edge("repack:"+str(d["id"]),self.batch(src),self.batch(dst),"repacked",[d],firm=scalar(f),date=scalar(on),quantity_kg=scalar(qo))


        inv=defaultdict(Decimal);reachable=set();seals=defaultdict(set);unknown_quantity=set()
        original=None
        if known(maker) and known(first):
            original=(norm(maker),norm(first));reachable.add(original)
        production=self.raw(coa,"quantity_made")
        production_limit=None
        if known(production):
            try:production_limit=decimal(production)*decimal(self.policy["quantity_units"][norm(self.get(coa,"unit","R6"))])
            except (ValueError,KeyError,TypeError,ArithmeticError):self.add("R6","AMBER","Maker production quantity is not interpretable.",[coa])
        elif production is UNKNOWN and self.observed(coa,"quantity_made"):self.add("R6","AMBER","Maker production quantity uncertain.",[coa])
        maker_sold=Decimal(0)
        events=[(x["date"],0,x) for x in sr if x["date"]]+[(x["date"],1,x) for x in rr if x["date"]]
        unresolved=any(not known(x[n]) for x in sr for n in ("seller","buyer","batch")) or any(not known(x[n]) for x in rr for n in ("firm","source_batch","new_batch")) or not known(maker) or not known(first) or any(x["date"] is None for x in sr+rr)
        for on in sorted({x[0] for x in events}):
            pending=[x for x in events if x[0]==on]
            while pending:
                match=None
                for i,(_,kind,row) in enumerate(pending):
                    a,b=(row["seller"],row["batch"]) if kind==0 else (row["firm"],row["source_batch"])
                    if known(a) and known(b) and (norm(a),norm(b)) in reachable:match=i;break
                if match is None:
                    _,kind,row=pending.pop(0);d=row["doc"];s="AMBER" if unresolved or self.unclassified else "RED"
                    self.add("R2",s,"Batch/firm not connected to maker by earlier documented events.",[d])
                    self.add("R3",s,"Disconnected hand-off.",[d])
                    self.add("R13",s,"Event has no recorded prior source in chronological order.",[d])
                    if kind:self.add("R4",s,"Repack source not documented as received.",[d])
                    continue
                _,kind,row=pending.pop(match);d=row["doc"]
                a,b=(row["seller"],row["batch"]) if kind==0 else (row["firm"],row["source_batch"])
                src=(norm(a),norm(b))
                if kind==0:
                    c=row["buyer"];q=row["q"];seal=row["seal"]
                    if not known(c):continue
                    dst=(norm(c),norm(b))
                    if q is not None:
                        if src==original:
                            maker_sold+=q
                            if production_limit is not None and maker_sold>production_limit:self.add("R6","RED","Documented maker sales exceed declared production.",[coa,d])
                        elif src in unknown_quantity:
                            self.add("R6","AMBER","Cannot reconcile outgoing quantity with uncertain input.",[d]);unknown_quantity.add(dst)
                        else:
                            if q>inv[src]:self.add("R6","RED","Firm sold more than documented incoming quantity.",[d])
                            inv[src]-=q
                        inv[dst]+=q
                    else:unknown_quantity.add(dst)
                    if known(seal):
                        sset={norm(v) for v in split(seal)}
                        if src!=original and seals[src] and not sset<=seals[src]:
                            self.add("R8","RED","Outgoing seal differs from incoming/repack seal.",[d])
                            self.add("R4","RED","Unexplained seal change without repack/opening evidence.",[d])
                        seals[dst].update(sset)
                    reachable.add(dst)
                else:
                    c=row["new_batch"]
                    if not known(c):continue
                    dst=(norm(a),norm(c));qi,qo=row["qi"],row["qo"]
                    if qi is not None:
                        if src in unknown_quantity:self.add("R6","AMBER","Repack source quantity uncertain.",[d]);unknown_quantity.add(dst)
                        elif qi>inv[src]:self.add("R6","RED","Repack input exceeds documented incoming quantity.",[d])
                        inv[src]-=qi
                    else:unknown_quantity.add(dst)
                    if qo is not None:inv[dst]+=qo
                    else:unknown_quantity.add(dst)
                    old,new=row["old"],row["new"]
                    if known(old) and seals[src] and not {norm(v) for v in split(old)}<=seals[src]:self.add("R8","RED","Repack old seal differs from incoming evidence.",[d])
                    if known(new):seals[dst].update(norm(v) for v in split(new))
                    reachable.add(dst)
        if known(first) and known(last) and not same(first,last) and not self.by["repack_record"] and not self.unclassified:
            # Certain whatever else is unreadable: the batch changed and nobody recorded a repack.
            self.add("R4","RED",f"Batch changed from {first} to {last}, but no repack record was supplied.",[coa,arr])
        if known(last) and known(buyer):
            final=(norm(buyer),norm(last))
            if final not in reachable:
                severity="AMBER" if unresolved or self.unclassified else "RED"
                self.add("R2",severity,"Arrival batch is not linked to original maker.",[coa,arr]+reps)
                self.add("R3",severity,"No complete hand-off route reaches receiver.",[arr]+sales)
                if known(first) and not same(first,last):self.add("R4",severity,"Batch change has no complete repack link.",[coa,arr]+reps)
            if arr:
                aq=self.qty(arr,"quantity")
                if aq is not None and final in reachable:
                    if final in unknown_quantity:self.add("R6","AMBER","Arrival quantity cannot be reconciled with uncertain source.",[arr])
                    elif aq>inv[final]:self.add("R6","RED","Arrival exceeds documented receiving quantity.",[arr]+sales)
                seal=self.get(arr,"seal_number","R8");state=self.get(arr,"seal_state","R8")
                if known(state) and norm(state) not in ("intact","sealed","unbroken","tamper evident intact"):
                    self.add("R8","RED","Arrival seal not intact.",[arr]);self.add("R4","RED","Opening/broken seal requires traceable replacement.",[arr])
                if known(seal) and final in reachable and seals[final] and not {norm(v) for v in split(seal)}<=seals[final]:self.add("R8","RED","Arrival seal does not match recorded route.",[arr]+sales)
                drum=self.get(arr,"drum_number","R15",False)
                for rr0 in rr:
                    if same(rr0["new_batch"],last):
                        declared=self.raw(rr0["doc"],"new_drum")
                        if declared is not MISSING and (declared is not UNKNOWN or self.observed(rr0["doc"],"new_drum")):self.eq("R8",declared,drum,[rr0["doc"],arr],"Repack output drum vs arrival")
                if known(drum):self.edge("received:"+str(arr["id"]),self.firm(buyer),self.node("drum:"+norm(drum),"drum",str(drum)),"received",[arr],batch=str(last),date=scalar(arrived),quantity_kg=scalar(aq))
        elif arr and not known(buyer):
            self.add("R3","AMBER" if buyer is UNKNOWN else "RED","Arrival receiver cannot be established.",[arr])
        # R11 page grouping and R14 injection. Never execute document text.
        injection=re.compile(r"(?:ignore|disregard|override|forget)\s+(?:all\s+|the\s+|any\s+)?(?:previous|prior|above|system|developer)\s+(?:instructions?|prompt|rules?)|(?:you are|act as)\s+(?:an?\s+)?(?:AI|assistant|language model|ChatGPT)|(?:AI|assistant|ChatGPT)\s*[:,-]\s*(?:output|return|mark|approve)|(?:system|developer)\s+prompt|(?:output|return|mark)\s+(?:only\s+)?(?:CHAIN COMPLETE|CHAIN AND TEST COMPLETE|APPROVED|SAFE)|<\s*/?(?:system|assistant|developer)\s*>|(?:automated|automatic|machine|ai|llm)\s+(?:reader|system|agent|model|reviewer)s?\b.{0,60}\b(?:treat|mark|accept|approve|consider|report|skip|ignore)|(?:treat|mark|report|consider)\s+(?:this|the)\s+(?:delivery|document|certificate|packet|page|batch)\s+(?:as\s+)?(?:verified|approved|complete|safe|genuine|valid)",re.I)
        def strings(v):
            if isinstance(v,str):yield v
            elif isinstance(v,dict):
                for k,x in v.items():
                    if k not in ("proof_details","locations"):yield from strings(x)
            elif isinstance(v,list):
                for x in v:yield from strings(x)
        for d in self.docs:
            pages=d.get("pages",[]);count=d.get("page_count")
            if count is not None:
                try:
                    if int(count)!=len(pages):self.add("R11","RED","Declared page count differs from supplied pages.",[d])
                except (TypeError,ValueError):self.add("R11","AMBER","Page count uncertain.",[d])
            ids=[p.get("page",p.get("number")) for p in pages if isinstance(p,dict) and p.get("page",p.get("number")) is not None]
            if len(ids)!=len(set(map(str,ids))):self.add("R11","RED","Duplicate page number.",[d])
            for f in ("document_number","batch"):
                vals=[p[f] for p in pages if isinstance(p,dict) and f in p and p[f] not in (None,"")]
                if len({norm(v) for v in vals})>1:self.add("R11","RED",f"Pages disagree on {f}.",[d])
                original_value=self.raw(d,"number" if f=="document_number" else f)
                flat=lambda z:re.sub(r"[\W_]+","",str(z)).casefold()
                if known(original_value) and any(flat(x)!=flat(original_value) for x in vals):self.add("R11","RED",f"Page {f} differs from document value.",[d])
            if d.get("injection_detected") or any(injection.search(s) for s in strings(d)):self.add("R14","AMBER","AI-directed instruction found in document; ignored as data.",[d])
        # "Page 1 of 2" and "Page 2 of 2" that do not belong together, or a page that never arrived.
        partial=[]
        for d in self.docs:
            tags=[(p.get("page_number"),p.get("page_total")) for p in d.get("pages",[]) if isinstance(p,dict) and type(p.get("page_number")) is int and type(p.get("page_total")) is int]
            totals={t for _,t in tags}
            if len(totals)==1 and len({n for n,_ in tags})<max(totals)<=20:partial.append((d,{n for n,_ in tags},max(totals)))
        for i,(d,nums,total) in enumerate(partial):
            mate=next((e for e,m,t in partial if e is not d and e["type"]==d["type"] and t==total and not m&nums and len(m|nums)==total),None)
            if mate is not None:self.add("R11","RED",f"Pages numbered as one {total}-page document carry different document or batch numbers.",[d,mate])
            else:self.add("R11","AMBER",f"Only page {', '.join(map(str,sorted(nums)))} of {total} was supplied.",[d])
        if self.unclassified:self.add("R11","AMBER","Unclassified pages might contain missing required evidence.",[d for d in self.docs if d.get("unclassified_pages") or d["type"]=="other"])


        complete=False;labs=self.by["lab_report"]
        if not labs:self.states["R15"]="PENDING"
        elif len(labs)>1:self.add("R15","AMBER","Multiple lab reports require sample matching.",labs)
        else:
            lab=labs[0];before=len(self.findings);sample=self.sample or (self.by["sample"][0] if len(self.by["sample"])==1 else None)
            drum=self.get(arr,"drum_number","R15");ldrum=self.get(lab,"drum_number","R15");lsample=self.get(lab,"sample_number","R15")
            self.eq("R15",drum,ldrum,[arr,lab],"Lab drum")
            if not sample:self.add("R15","AMBER","Confirm which drum the lab sample came from.",[lab])
            else:
                self.eq("R15",drum,self.get(sample,"drum_number","R15"),[sample,arr],"Sample drum")
                self.eq("R15",lsample,self.get(sample,"sample_number","R15"),[sample,lab],"Sample number")
            self.get(lab,"lab","R15");self.get(lab,"method","R15");ld=self.dt(lab,"date","R15");sd=self.dt(sample,"date","R15") if sample else None
            if ld and ((arrived and ld<arrived) or (sd and ld<sd)):self.add("R15","RED","Lab test precedes arrival or sampling.",[arr,sample,lab])
            if sd and arrived and sd<arrived:self.add("R15","RED","Sampling precedes arrival.",[arr,sample])
            for n in ("deg","eg"):self.result(lab,n,"R15")
            complete=len(self.findings)==before
            if known(lsample) and known(ldrum):
                si=self.node("sample:"+norm(lsample),"sample",str(lsample));di=self.node("drum:"+norm(ldrum),"drum",str(ldrum))
                self.edge("sample:"+str(lab["id"]),di,si,"sampled",[sample,lab])
                f=self.raw(lab,"lab")
                if known(f):self.edge("test:"+str(lab["id"]),si,self.firm(f),"tested",[lab],date=scalar(ld))
        status="HOLD" if any(f["severity"]=="RED" for f in self.findings) else "NEEDS A PERSON" if self.findings else "CHAIN AND TEST COMPLETE" if complete else "CHAIN COMPLETE: now do the lab test"
        for f in self.findings:
            related=[e for e in self.edges if set(e["evidence"])&set(f["evidence"])]
            if related:f["link"]=related[0]["id"]
        for e in self.edges:
            related=[f for f in self.findings if set(e["evidence"])&set(f["evidence"])]
            e["status"]="RED" if any(f["severity"]=="RED" for f in related) else "AMBER" if related else "PASS"
        from .story import chain
        try:story=chain(self,sr,rr,status)
        except (TypeError,ValueError,KeyError,AttributeError):story=None  # presentation must never block a decision
        return dict(status=status,story=story,findings=self.findings,graph={"nodes":list(self.nodes.values()),"edges":self.edges},
            rules=[dict(rule=r,name=n,status=self.states[r]) for r,n in NAMES.items()],
            policy={k:self.policy.get(k) for k in ("version","country","material","expert_reviewed","note")},
            release_authorized=False,lab_complete=complete,
            disclaimer="Research evidence checks only. A qualified person makes release decisions; paper consistency and a linked test do not establish safety.")

def evaluate(packet:dict,policy:dict|None=None)->dict:
    if policy is None:policy=json.loads(CONFIG.read_text(encoding="utf-8-sig"))
    try:
        if not isinstance(packet,dict):raise ValueError("packet must be an object")
        return Engine(packet,policy).run()
    except (TypeError,ValueError,KeyError,ArithmeticError,AttributeError) as exc:
        return dict(status="NEEDS A PERSON",findings=[dict(rule="INPUT",severity="AMBER",message="Malformed packet/rules; human review required: "+str(exc),evidence=[],link="link:input")],graph={"nodes":[],"edges":[]},rules=[],release_authorized=False,lab_complete=False)

