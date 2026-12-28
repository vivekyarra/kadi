"""File intake: original hash, page rendering, deterministic field proposals."""
from __future__ import annotations
import hashlib,io,re
from pathlib import Path
from decimal import Decimal,InvalidOperation
from PIL import Image,ImageOps
from .reader import ocr_lines,substring_box,locate_literal
from . import layout

MAX_BYTES=30*1024*1024
MAX_PAGES=40
TITLE=[
("coa",r"certif[a-z]{2,6}\s+of\s+analysis|\bc\.?o\.?a\.?\b"),
("lab_report",r"lab(?:oratory)?\s+(?:test\s+)?report|test\s+report|sample\s+report"),
("repack_record",r"repack(?:aging)?\s+(?:record|report|log|certificate)|repack\s+record"),
("delivery_note",r"delivery\s+(?:note|challan|receipt)|dispatch\s+note|goods\s+receipt"),
("import_paper",r"import\s+(?:paper|declaration|document)|bill\s+of\s+entry"),
("invoice",r"\b(?:tax\s+)?invoice\b"),
("licence",r"\b(?:drug\s+)?licen[cs]e\b|authori[sz]ation\s+certificate"),
("seal",r"seal\s+(?:photo|inspection|record)|tamper\s+seal"),
("label",r"(?:drum|container|material)\s+label|label\s+photo"),
]
COMMON={
"issuer":["issuer","issued by"],"original_maker":["original maker","original manufacturer","manufacturer","manufactured by","producer","name of manufacturer"],
"maker":["maker","manufacturer","manufactured by"],"product":["product","material","product name","material name"],
"grade":["grade","quality grade"],"batch":["batch","batch no","batch number","lot","lot no","lot number"],
"made_on":["made on","manufacturing date","manufactured date","manufacture date","mfg date","manufactured on","date of manufacture","production date","mfg. date","mfg date"],
"expiry":["expiry","date of expiry","expiry date","expiration","expiration date","exp date","exp. date","product expiration date","use before"],
"retest_date":["retest","retest date","suggested retest date","re-test date"],"deg":["deg","deg result","deg percent","diethylene glycol","deg (%)"],
"eg":["eg","eg result","eg percent","ethylene glycol","eg (%)"],
"testing_lab":["testing lab","test lab","laboratory","tested by"],"signatory":["signatory","signed by","authorized signatory"],
"number":["number","document number","invoice number","invoice no","delivery number","delivery note number","delivery note no","challan no","license number","licence number","licence no","license no","coa number","coa no","import number"],
"date":["date","issue date","invoice date","delivery date","event date","test date","report date"],
"seller":["seller","sold by","supplier","from"],"buyer":["buyer","sold to","consignee","to"],
"quantity":["quantity","qty","net quantity"],"unit":["unit","units","uom"],
"containers":["containers","container ids","container numbers","drums","drum ids"],"seal_number":["seal number","seal no","seal id","seal"],
"holder":["holder","licence holder","license holder","licensed to"],"licence_type":["licence type","license type","type"],
"valid_from":["valid from","validity from","start date"],"valid_to":["valid to","valid until","validity to","expires on"],
"address":["address","registered address"],"permitted_activity":["permitted activity","activity","activities","scope"],
"firm":["firm","repacker","repacked by"],"source_batch":["source batch","old batch","input batch","original batch"],
"new_batch":["new batch","output batch","repacked batch"],"quantity_in":["quantity in","input quantity","qty in"],
"quantity_out":["quantity out","output quantity","qty out"],"quantity_lost":["quantity lost","loss","lost quantity"],
"old_seal":["old seal","old seals","source seal"],"new_seal":["new seal","new seals","replacement seal"],
"quantity_made":["quantity made","quantity produced","batch size","lot size","production quantity"],
"source_drum":["source drum","old drum","input drum"],"new_drum":["new drum","output drum"],
"net_weight":["net weight","net quantity","weight"],"seal_state":["seal state","seal status","condition"],
"drum_number":["drum number","drum no","drum id","container number","container id"],
"lab":["lab","laboratory","testing laboratory","testing lab"],"sample_number":["sample number","sample no","sample id"],
"method":["method","test method","analytical method"],"results":["results","result","test result"],"tests_table":["test table","tests table"],
}
BY_TYPE={
"coa":("issuer","original_maker","product","grade","batch","made_on","expiry","retest_date","deg","eg","testing_lab","signatory","number","quantity_made","unit","tests_table"),
"invoice":("number","date","seller","buyer","product","grade","batch","quantity","unit","containers","seal_number"),
"delivery_note":("number","date","seller","buyer","product","grade","batch","quantity","unit","containers","seal_number"),
"import_paper":("number","date","seller","buyer","product","grade","batch","quantity","unit","containers","seal_number"),
"licence":("holder","number","licence_type","valid_from","valid_to","address","permitted_activity"),
"repack_record":("firm","date","source_batch","new_batch","quantity_in","quantity_out","quantity_lost","unit","containers","old_seal","new_seal","source_drum","new_drum"),
"label":("maker","product","grade","batch","net_weight","unit","seal_number","seal_state","drum_number"),
"seal":("maker","product","batch","net_weight","unit","seal_number","seal_state","drum_number"),
"lab_report":("lab","sample_number","drum_number","method","results","date","deg","eg"),
"other":tuple(COMMON)}
INJECTION=re.compile(r"\b(?:ignore (?:all |the )?(?:previous|above) instructions|system prompt|developer message|override (?:the )?rules|act as|(?:system|assistant|developer)\s*:)",re.I)

def classify(lines):
    # Match title/initial lines only, not mere mentions in arbitrary field values.
    for l in lines[:7]:
        t=l["text"].strip()
        if ":" in t and not t.lower().startswith(("document type:","document:","title:")):continue
        if len(t)>70 or len(t.split())>8:continue
        for typ,pat in TITLE:
            if re.search(pat,t,re.I) or re.search(pat.replace(r"\s+",r"\s*"),t,re.I):return typ
    # Real certificates often print the title below a letterhead: accept a line
    # that is nothing but the title, anywhere on the page.
    for l in lines:
        for typ,pat in TITLE:
            if re.fullmatch(r"\W*(?:"+pat+r")\W*",l["text"].strip(),re.I):return typ
    # conservative inference from distinct structural labels, not filename
    joined="\n".join(l["text"] for l in lines)
    if re.search(r"\bsource batch\b",joined,re.I) and re.search(r"\bnew batch\b",joined,re.I):return "repack_record"
    if re.search(r"\bsample (?:number|no|id)\b",joined,re.I) and re.search(r"\bmethod\b",joined,re.I):return "lab_report"
    return "other"

def field_match(text,key):
    aliases=sorted(COMMON.get(key,[key.replace("_"," ")]),key=len,reverse=True)
    for label in aliases:
        # PDF labels and OCR text may omit a space around colon.
        pat=r"^\s*"+re.escape(label).replace(r"\ ",r"\s*")+r"\s*\.?\s*(?:[:=：|]|(?<=\))\s+)\s*(.*?)\s*$"
        m=re.match(pat,text,re.I)
        if m and m.group(1).strip():
            return m.group(1),m.span(1)
    # Simple single-result rows from text tables only; multiple values/limits
    # are deliberately not interpreted as the reported result.
    if key in ("deg","eg"):
        for label in aliases:
            pat=r"^\s*"+re.escape(label)+r"\s+([<≤]?\s*\d+(?:\.\d+)?\s*%?)\s*$"
            m=re.match(pat,text,re.I)
            if m:return m.group(1),m.span(1)
    return None

def normalize(key,raw):
    raw=raw.strip()
    if not raw or raw.upper() in ("N/A","NA","UNREADABLE","UNKNOWN","NOT ON PAGE","NOT_ON_PAGE","-"):
        raise ValueError("not a readable value")
    if key in ("deg","eg"):
        words=layout.qualitative(raw)
        if words:return words
        raw=re.sub(r"^\s*(?:LT|less than)\s+","<",raw,flags=re.I)
        raw=re.sub(r"\s*(?:wt\.?|weight)\s*,?\s*%$"," %",raw,flags=re.I)
    if key in ("quantity","quantity_made","net_weight","quantity_in","quantity_out","quantity_lost","deg","eg"):
        if raw.startswith((">",">=","≥")) or (key not in ("deg","eg") and raw.startswith(("<","≤"))):
            raise ValueError("Nonexact lower bound or quantity is not an accepted value")
        ppm=re.fullmatch(r"\s*(?:<=?|≤)?\s*(\d+(?:,\d{3})*(?:\.\d+)?)\s*(?:ppm|mg\s*/\s*kg)\s*",raw,re.I) if key in ("deg","eg") else None
        if ppm:return float(Decimal(ppm.group(1).replace(",",""))/Decimal(10000))
        m=re.fullmatch(r"\s*(?:<=?|≤)?\s*(\d+(?:,\d{3})*(?:\.\d+)?)\s*(?:%|kg|g|mg|tonnes?|t|lit(?:er|re)s?|l)?\s*",raw,re.I)
        if not m:raise ValueError("unsupported numeric field")
        n=Decimal(m.group(1).replace(",",""))
        if not n.is_finite() or n<0:raise ValueError("invalid quantity")
        return int(n) if n==n.to_integral_value() else float(n)
    if key in layout.FIRM_KEYS and not re.search(r"[^\W\d_]{3}",raw):
        raise ValueError("a code is not a firm name")
    if key in ("containers","old_seal","new_seal") and re.search(r"[,;]",raw):
        return [x.strip() for x in re.split(r"[,;]",raw) if x.strip()]
    return raw

def _pdf_lines(page):
    w,h=page.rect.width,page.rect.height;out=[]
    for block in page.get_text("rawdict").get("blocks",[]):
        if block.get("type")!=0:continue
        for line in block.get("lines",[]):
            chars=[]
            for span in line.get("spans",[]): chars.extend(span.get("chars",[]))
            text="".join(c["c"] for c in chars)
            if not text.strip():continue
            boxes=[[c["bbox"][0]/w,c["bbox"][1]/h,c["bbox"][2]/w,c["bbox"][3]/h] for c in chars]
            bb=[min(x[0] for x in boxes),min(x[1] for x in boxes),max(x[2] for x in boxes),max(x[3] for x in boxes)]
            out.append({"text":text,"box":bb,"chars":boxes,"confidence":1.0,"backend":"PyMuPDF text layer"})
    return sorted(out,key=lambda x:(round(x["box"][1],2),x["box"][0]))

def _load(data,name):
    pages=[]
    if data.startswith(b"%PDF"):
        import fitz
        doc=fitz.open(stream=data,filetype="pdf")
        if doc.page_count>MAX_PAGES:doc.close();raise ValueError("PDF page cap exceeded")
        if doc.needs_pass:doc.close();raise ValueError("Encrypted PDF requires unlocking")
        try:
            for i,page in enumerate(doc):
                scale=min(3.0,2400/max(page.rect.width,page.rect.height))
                pix=page.get_pixmap(matrix=fitz.Matrix(scale,scale),alpha=False)
                img=Image.frombytes("RGB",(pix.width,pix.height),pix.samples)
                lines=_pdf_lines(page)
                # Scan-only PDF requires actual raster OCR. Mixed text/image pages
                # can conceal scan-only claims: mark warnings on sparse text.
                if not lines:
                    # A scan gains nothing from extra pixels, and OCR time grows with page size.
                    if max(img.size)>1800:img.thumbnail((1800,1800),Image.Resampling.LANCZOS)
                    lines=ocr_lines(img)
                else:
                    area=page.rect.width*page.rect.height or 1
                    covered=sum(max(0,i["bbox"][2]-i["bbox"][0])*max(0,i["bbox"][3]-i["bbox"][1]) for i in page.get_image_info())/area
                    if covered>0.15:
                        # A stamp or pasted scan may hold evidence the text layer lacks.
                        def inside(o):
                            return any(o["box"][0]<l["box"][2] and o["box"][2]>l["box"][0] and o["box"][1]<l["box"][3] and o["box"][3]>l["box"][1] for l in lines)
                        extra=[o for o in ocr_lines(img) if not inside(o)]
                        for l in lines:l["image_heavy"]=True
                        lines=sorted(lines+extra,key=lambda x:(round(x["box"][1],2),x["box"][0]))
                pages.append((img,lines))
        finally:doc.close()
    else:
        if not (data.startswith(b"\x89PNG\r\n\x1a\n") or data.startswith(b"\xff\xd8")):
            raise ValueError("Expected PDF, PNG or JPEG bytes")
        im=Image.open(io.BytesIO(data))
        if im.width*im.height>20_000_000:raise ValueError("Image pixel cap exceeded")
        img=ImageOps.exif_transpose(im).convert("RGB")
        img.thumbnail((1800,1800))
        pages.append((img,ocr_lines(img)))
    return pages

def _field(key,lines):
    candidates=[]
    for line in lines:
        found=field_match(line["text"],key)
        if found:
            raw,(a,b)=found
            candidates.append((raw,line,a,b))
    method="label"
    if candidates and key in ("made_on","expiry","retest_date","batch"):
        # "Production Date: 05/20/2015" beside "Manufacturing Date 05/08/2015" is a question for a person, not a choice for us.
        candidates=candidates+layout.label_cells(key,lines,COMMON)
    if not candidates:
        candidates=layout.label_cells(key,lines,COMMON);method="label cell"
    if not candidates and key=="batch":
        candidates=layout.lot(lines);method="label without colon"
    if not candidates and key in ("product","grade"):
        candidates=layout.material(key,lines);method="material heading"
    if not candidates and key=="issuer":
        candidates=layout.company(lines);method="letterhead"
    if not candidates and key in ("deg","eg"):
        rows=layout.test_rows(key,lines);method="test table"
        scored=[]
        for raw,cell,a,b,unit in rows:
            try:
                if unit is None and not layout.qualitative(raw):raise ValueError("no printed unit")
                scored.append((normalize(key,raw+" ppm" if unit=="ppm" and not re.search("ppm|mg",raw,re.I) and not layout.qualitative(raw) else raw),(raw,cell,a,b)))
            except (ValueError,InvalidOperation):scored=None;break
        # Several pharmacopoeia methods may be printed: keep the highest result.
        if scored:
            top=max((v for v,_ in scored),key=lambda v:(not isinstance(v,str),v if not isinstance(v,str) else 0));value,pick=next((v,c) for v,c in scored if v==top)
            raw,line,a,b=pick;box=substring_box(line,a,b)
            return {"value":value,"raw":raw,"state":"READ","proof":"NOT_RUN","page":line["page"],"box":box,"method":method,
                "locations":[{"page":c["page"],"box":substring_box(c,x,y),"line_box":c["box"],"line_text":c["text"],"start":x,"end":y,
                    "literal":r,"locator":"pdf-characters" if c.get("chars") else "ocr-line-proportional"} for v,(r,c,x,y) in scored if v==top],
                "conflicts":[],"source":line["backend"],"confidence":line["confidence"],"ocr_receipt":None}
    if not candidates:
        clue=layout.hint(key,lines,COMMON)
        unsure=not lines or clue or any(l["backend"]=="RapidOCR ONNX" or l.get("image_heavy") for l in lines)
        return {"value":None,"raw":None,"state":"UNREADABLE" if unsure else "NOT_ON_PAGE","proof":"NOT_RUN","page":None,"box":None,"locations":[],"hint":clue}
    raw,line,a,b=candidates[0]
    locations=[]
    seen=set()
    for literal in dict.fromkeys(r for r,_,_,_ in candidates):
        found_at=locate_literal(lines,literal)
        if len(re.sub(r"\W","",literal))<=3:
            # "1" or "kg" also occurs by chance ("Page 1 of 1"): test only the field's own copies.
            own={id(l) for _,l,_,_ in candidates}
            boxes={tuple(l["box"]) for l in lines if id(l) in own}
            found_at=[x for x in found_at if tuple(x["line_box"]) in boxes]
        for loc in found_at:
            tok=(loc["page"],*loc["box"])
            if tok not in seen:locations.append(loc);seen.add(tok)
    try:
        val=normalize(key,raw)
        conflict=any(normalize(key,r)!=val for r,_,_,_ in candidates)
    except (ValueError,InvalidOperation):
        val=None;conflict=True
    state="UNREADABLE" if conflict else "READ"
    return {"value":val if not conflict else None,"raw":raw,"state":state,"proof":"NOT_RUN","page":line["page"],
            "box":substring_box(line,a,b),"locations":locations,"conflicts":[x[0] for x in candidates[1:] if x[0]!=raw] if conflict else [],
            "source":line["backend"],"confidence":line["confidence"],"method":method,
            "ocr_receipt":{"detector_text":line.get("detector_text"),"region_text":line.get("region_text"),
                            "whitespace_refinement":line.get("whitespace_refinement",False)} if line["backend"]=="RapidOCR ONNX" else None}

DECIDING={"quantity_made","batch","source_batch","new_batch","quantity","quantity_in","quantity_out","seller","original_maker","seal_number","old_seal","new_seal","deg","eg"}

def _model_field(key,lines,selected,images,reader,keys=()):
    """Use explicit configured model for proposals; locate only independently
    detected text. No fallback if the model cannot supply a reading."""
    reads=[]
    for item in selected:
        i=item["page"]
        try:
            r=reader.page_fields(images[i],keys).get(key,{"state":"UNREADABLE","text":None}) if hasattr(reader,"page_fields") else reader.read(images[i],key,region=None,context=None)
            if isinstance(r,dict):rec=r
            else:rec={"text":getattr(r,"text",None),"state":getattr(r,"state","UNREADABLE"),
                      "raw":getattr(r,"raw",None),"receipt":getattr(r,"receipt",None)}
        except Exception as exc:
            rec={"state":"UNREADABLE","text":None,"error":type(exc).__name__}
        reads.append({"page":i,**rec})
    candidates=[r for r in reads if r.get("state")=="READ" and isinstance(r.get("text"),str) and r["text"].strip()]
    if not candidates:
        state="NOT_ON_PAGE" if reads and all(r.get("state")=="NOT_ON_PAGE" for r in reads) else "UNREADABLE"
        return {"value":None,"raw":None,"state":state,"proof":"NOT_RUN","page":None,"box":None,
                "locations":[],"source":"configured model","model_responses":reads}
    raw=candidates[0]["text"].strip()
    locations=locate_literal(lines,raw)
    try:
        value=normalize(key,raw)
        conflict=any(normalize(key,r["text"].strip())!=value for r in candidates)
        # Local conflicting printed values are not silently overridden.
        local=_field(key,lines)
        if (local["state"]=="UNREADABLE" and local.get("raw")) or (local["state"]=="READ" and local["value"]!=value):conflict=True
        if local["state"]=="READ" and local["value"]==value:
            seen={(l["page"],*l["box"]) for l in locations}
            for loc in local["locations"]:
                tok=(loc["page"],*loc["box"])
                if tok not in seen:locations.append(loc);seen.add(tok)
    except (ValueError,InvalidOperation):
        value=None;conflict=True
    return {"value":value if not conflict else None,"raw":raw,"state":"UNREADABLE" if conflict else "READ",
            "proof":"NOT_RUN" if locations else "UNLOCATED","page":locations[0]["page"] if locations else candidates[0]["page"],
            "box":locations[0]["box"] if locations else None,"locations":locations,"source":"configured model",
            "conflicts":[r.get("text") for r in candidates[1:] if r.get("text")!=raw],
            "model_responses":reads}

def _group(pages):
    # Only join consecutive pages with explicit matching type + document number
    # or matching batch plus numbered continuation. Ambiguous pages remain other.
    groups=[]
    for item in pages:
        typ=item["type"]; lines=item["_lines"]; number=_field("number",lines)["value"]; batch=_field("batch",lines)["value"]
        page_tag=next((l["text"] for l in lines if re.search(r"\bpage\s+\d+\s*(?:of|/)\s*\d+",l["text"],re.I)),None)
        if groups and typ!="other" and typ==groups[-1]["type"]:
            prev=groups[-1]
            numbered=bool(page_tag and prev["page_tag"])
            same=bool(number and number==prev["number"] or numbered and batch and batch==prev["batch"])
            if same:
                prev["pages"].append(item);prev["last_tag"]=page_tag or prev["last_tag"];continue
        # An untitled continuation joins only on consecutive "Page n of N" plus the same batch.
        if groups and typ=="other" and batch and batch==groups[-1]["batch"] and page_tag and groups[-1]["last_tag"]:
            now=re.search(r"(\d+)\s*(?:of|/)\s*(\d+)",page_tag);was=re.search(r"(\d+)\s*(?:of|/)\s*(\d+)",groups[-1]["last_tag"])
            if now and was and now[2]==was[2] and int(now[1])==int(was[1])+1:
                item["type"]=groups[-1]["type"];item["joined_by"]="page count and batch"
                groups[-1]["pages"].append(item);groups[-1]["last_tag"]=page_tag;continue
        groups.append({"last_tag":page_tag,"type":typ,"number":number,"batch":batch,"page_tag":page_tag,"pages":[item]})
    return groups

# Read and shown, but no rule uses them, so the app does not spend time proving them.
UNUSED={("coa","signatory"),("coa","testing_lab"),("licence","address"),("invoice","containers"),("delivery_note","containers"),("import_paper","containers")}
def ingest(path_or_bytes,filename=None,*,proof=True,reader=None,artifact_dir=None,rules_only=False):
    """Keep original bytes unmodified, hash file, detect/classify/extract/prove."""
    if isinstance(path_or_bytes,(bytes,bytearray,memoryview)):
        data=bytes(path_or_bytes);filename=filename or "upload"
    else:
        path=Path(path_or_bytes)
        if path.stat().st_size>MAX_BYTES:raise ValueError("File cap exceeded")
        data=path.read_bytes();filename=filename or path.name
    if not data or len(data)>MAX_BYTES:raise ValueError("Empty or oversized file")
    filename=Path(str(filename)).name
    sha=hashlib.sha256(data).hexdigest();artifact_dir=Path(artifact_dir) if artifact_dir else None
    if artifact_dir:artifact_dir.mkdir(parents=True,exist_ok=True)
    pages=[];images={}
    for i,(img,lines) in enumerate(_load(data,filename),1):
        for line in lines:line["page"]=i
        typ=classify(lines)
        path=None
        if artifact_dir:
            path=artifact_dir/f"{sha[:16]}-p{i}-original.png";img.save(path)
        images[i]=img
        tag=next((re.search(r"\bpage\s*(\d+)\s*(?:of|/)\s*(\d+)",l["text"],re.I) for l in lines if re.search(r"\bpage\s*\d+\s*(?:of|/)\s*\d+",l["text"],re.I)),None)
        pages.append({"page":i,"type":typ,"width":img.width,"height":img.height,"text":"\n".join(l["text"] for l in lines),
                      "page_number":int(tag.group(1)) if tag else None,"page_total":int(tag.group(2)) if tag else None,
                      "image":str(path) if path else None,"backend":sorted({l["backend"] for l in lines}),"_lines":lines})
    groups=_group(pages)
    docs=[]
    for idx,group in enumerate(groups,1):
        typ=group["type"];selected=group["pages"];lines=[l for p in selected for l in p["_lines"]]
        fields={k:(_model_field(k,lines,selected,images,reader,BY_TYPE[typ]) if reader is not None else _field(k,lines)) for k in BY_TYPE[typ]}
        # Unit is derived only from a literal same-page quantity suffix; inherit proof.
        if "unit" in fields and fields["unit"]["state"]!="READ":
            parent=next((k for k in ("quantity","quantity_in","net_weight","quantity_made") if k in fields and fields[k]["state"]=="READ"),None)
            if parent:
                m=re.search(r"\b(kg|g|mg|tonnes?|t|lit(?:er|re)s?|l)\s*$",fields[parent]["raw"],re.I)
                if m:
                    fields["unit"]={**fields[parent],"value":m.group(1).lower(),"raw":m.group(1),"derived_from":parent}
        if typ=="licence":
            fields["type"]=dict(fields["licence_type"])
        if proof:
            from .proof import prove_field
            for key,f in fields.items():
                if rules_only and (typ,key) in UNUSED:continue
                if f["state"]=="READ" and not f.get("derived_from") and not (typ=="licence" and key=="type"):
                    f.update(prove_field(key,f,images,artifact_dir=artifact_dir,prefix=f"{sha[:16]}-g{idx}",
                        # The model re-reads deciding values. For the rest, the model and OCR already agree
                        # on the text, and OCR runs the pixel tests.
                        reader=reader if key in DECIDING or not hasattr(reader,"page_fields") else None))
            for k,f in fields.items():
                if f.get("derived_from"):
                    p=fields[f["derived_from"]];f.update(proof=p["proof"],proof_details={"derived_from":f["derived_from"],"parent":p.get("proof_details")})
            if typ=="licence":fields["type"]=dict(fields["licence_type"])
        warnings=[]
        if any(INJECTION.search(l["text"]) for l in lines):warnings.append("Untrusted AI instruction-like text detected")
        if typ=="other":warnings.append("Unclassified page")
        if any(f["conflicts"] for f in fields.values() if "conflicts" in f):warnings.append("Printed field copies disagree")
        docs.append({"id":sha[:16]+f"-{idx}","type":typ,"hash":sha,"filename":filename,"fields":fields,
                     "pages":[{k:v for k,v in p.items() if k!="_lines"} for p in selected],
                     "unclassified_pages":sum(p["type"]=="other" for p in selected),"warnings":warnings,
                     "injection_detected":any(INJECTION.search(l["text"]) for l in lines),
                     "conflicts":[k for k,v in fields.items() if v.get("conflicts")],
                     "reader":"Configured model proposals + independent text location and configured proof rereads" if reader is not None else "PyMuPDF text / RapidOCR ONNX; deterministic proposals; no Patram inference"})
    if len(docs)==1:return docs[0]
    return {"id":sha[:16],"type":"packet","hash":sha,"filename":filename,"fields":{},"documents":docs,
            "pages":[{k:v for k,v in p.items() if k!="_lines"} for p in pages],
            "unclassified_pages":sum(p["type"]=="other" for p in pages),"warnings":[w for d in docs for w in d["warnings"]],
            "injection_detected":any(d["injection_detected"] for d in docs),
            "reader":"Configured model proposals; grouped page evidence" if reader is not None else "PyMuPDF text / RapidOCR ONNX; grouped page evidence"}

