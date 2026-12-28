"""Pixel counterfactual tests on detected field locations.

Proof confirms reader sensitivity to changed evidence, never authenticity,
correctness or physical contents. The local OCR lane re-reads each affected
line crop from newly edited page pixels; it does not use cached page text.
"""
from __future__ import annotations
import hashlib,re
from pathlib import Path
from PIL import Image,ImageDraw,ImageFont
from .reader import ocr_crop,pixel_box
from . import words

def _norm(s):
    return re.sub(r"\s+","",str(s or "")).casefold().replace("–","-").replace("−","-").replace("—","-")

_CONFUSED=str.maketrans({"i":"1","l":"1","|":"1","o":"0"})
def _fold(s,exact):
    """If the PDF text layer already gives exact characters, ignore OCR's I/1 and O/0 mix-ups.
    For scans the comparison stays strict, because the mix-up itself could be the error."""
    s=_norm(s).strip(":|")
    return s.translate(_CONFUSED) if exact else s

def _snap(img,box,line_box,chars):
    """OCR only estimates where a value starts. Move that edge to the real blank gap nearest to it, measured in the ink."""
    import numpy as np
    x0,y0,x1,y1=pixel_box(line_box,img.size);bx0=int(box[0]*img.width);bx1=int(box[2]*img.width)
    strip=np.asarray(img.crop((x0,y0,x1,y1)).convert("L")).astype(int);h=y1-y0
    if strip.size==0 or h<6:return None
    paper=np.median(strip);dark=(strip<paper-45)[max(1,h//8):h-max(1,h//8)].any(0)
    cols=np.flatnonzero(dark)
    if not len(cols):return None
    char=max(3,(bx1-bx0)/max(1,chars));left=bx0-x0;best=None
    if left>char:
        run=None
        for i in range(cols[0],cols[-1]+1):
            if not dark[i]:run=i if run is None else run
            elif run is not None:
                width=i-run
                # A word gap, close to the estimate. Prefer wide and near.
                if width>=0.13*h and abs(i-left)<=3.2*char:
                    score=width/h-0.12*abs(i-left)/char
                    if best is None or score>best[0]:best=(score,i,width)
                run=None
        if best is None:return None
        start=best[1]-min(3,best[2]//2)
    else:start=cols[0]-2
    end=min(cols[-1]+3,x1-x0) if x1-bx1<=1.5*char else bx1-x0
    return (max(0,(x0+start)/img.width),box[1],min(1,(x0+end)/img.width),box[3]) if end>start+2 else None

def _digits(s):return re.sub(r"\D","",_norm(s))  # printed digits, before I/1 folding
def _ratio(a,b):
    from difflib import SequenceMatcher
    return SequenceMatcher(None,a,b).ratio()
def _agrees(read,want,N,exact):
    """Does the ink say `want`? A scan must match exactly. When the PDF text layer already gives
    the exact characters, OCR only confirms the ink: every digit must match, letters may be slightly off."""
    a,b=N(read),N(want)
    return a==b or (exact and bool(a) and _digits(read)==_digits(want) and _ratio(a,b)>=0.8)
def _changed_to(read,changed,literal,N,exact):
    """The reading must follow the swapped value, not the original."""
    a,b,c=N(read),N(changed),N(literal)
    if a==b:return True
    return exact and _digits(read)==_digits(changed) and _ratio(a,b)>=0.7 and (_digits(changed)!=_digits(literal) or _ratio(a,b)>_ratio(a,c))

def _splits(text,key):
    """Ways to split "label value" when an edit erased the separator, e.g. "DEG0.05".
    The value must still match exactly; only the label may differ by one character."""
    from .intake import COMMON
    t=_norm(text);out=set()
    for a in {_norm(a) for a in COMMON.get(key,[])}:
        if len(a)<2:continue
        for cut in (len(a)-1,len(a),len(a)+1):
            if 0<cut<len(t) and (t[:cut]==a or len(a)>=4 and _near_label(t[:cut],a)):out.add(t[cut:].lstrip(":：|;.="))
    return {o for o in out if o}

def _after_label(text,key):
    from .intake import field_match
    found=field_match(str(text or ""),key)
    if found:return found[0]
    return re.sub(r"^.{0,4}?[:：]\s*","",str(text or ""))

def _zoom_same(text,literal,N,exact):
    if _agrees(text,literal,N,exact):return True
    # A widened crop may include the end of the label, which stops at its separator.
    rest=re.sub(r"^.{0,4}?[:：;.|\s\"']+","",str(text or "").strip())
    return not exact and N(rest)==N(literal)

def alternate(raw):
    """Similar-length value with one deterministic digit/letter changed."""
    for i in range(len(raw)-1,-1,-1):
        if raw[i].isascii() and raw[i].isdigit():
            # +3 keeps the swap visibly different and away from I/1 and O/0.
            return raw[:i]+{"8":"4","7":"4"}.get(raw[i],str((int(raw[i])+3)%10))+raw[i+1:]
    for i,c in enumerate(raw):
        if c.isascii() and c.isalpha():
            n="B" if c.upper()=="A" else "A"
            return raw[:i]+(n.lower() if c.islower() else n)+raw[i+1:]
    return None

def _overlap(a,b):
    return a[0]<b[2] and a[2]>b[0] and a[1]<b[3] and a[3]>b[1]

def _control_box(img,target,avoid):
    """Find same-size unrelated rectangle, preferring actual dark pixels."""
    w,h=target[2]-target[0],target[3]-target[1]
    if not w or not h or w>img.width or h>img.height:return None
    # Ink counts come from a summed-area table, so large scans stay fast.
    import numpy as np
    dark=getattr(img,"_kadi_ink",None)
    if dark is None:
        dark=np.pad((np.asarray(img.convert("L"))<180).cumsum(0,dtype=np.int32).cumsum(1,dtype=np.int32),((1,0),(1,0)))
        img._kadi_ink=dark  # page images are never edited in place; tests edit copies
    best=None;score=-1
    for y in range(0,img.height-h+1,max(h,20)):
        for x in range(0,img.width-w+1,max(w,20)):
            r=(x,y,x+w,y+h)
            if any(_overlap(r,z) for z in avoid):continue
            ink=int(dark[y+h,x+w]-dark[y,x+w]-dark[y+h,x]+dark[y,x])
            if ink>score:best,score=r,ink
    return best

def _font(size):
    for name in ("arial.ttf","Arial.ttf","DejaVuSans.ttf"):
        try:return ImageFont.truetype(name,max(8,size))
        except OSError:pass
    try:return ImageFont.load_default(max(8,size))  # scalable font shipped with Pillow; the plain default is tiny
    except (TypeError,OSError):return ImageFont.load_default()

def _replace(img,rect,text):
    draw=ImageDraw.Draw(img);draw.rectangle(rect,fill="white")
    if not text:return
    x0,y0,x1,y1=rect;w,h=x1-x0,y1-y0
    size=max(8,int(h*.9));font=_font(size)
    while size>8:
        b=draw.textbbox((0,0),text,font=font)
        if b[2]-b[0]<=w-2 and b[3]-b[1]<=h-2:break
        size-=1;font=_font(size)
    b=draw.textbbox((0,0),text,font=font)
    draw.text((x0+1,y0+max(0,(h-(b[3]-b[1]))//2)-b[1]),text,font=font,fill="black")

def _adapt(reader,img,key,region=None):
    if reader is None:
        return ocr_crop(img.crop(region) if region is not None else img)
    try:
        value=reader.read(img,key,region=region,context=None) if hasattr(reader,"read") else reader(img,key,region=region)
        if isinstance(value,dict):return value
        return {"text":getattr(value,"text",None),"state":getattr(value,"state","UNREADABLE"),
                "raw":getattr(value,"raw",None),"receipt":getattr(value,"receipt",None),"backend":"configured reader"}
    except Exception as exc:
        return {"text":None,"state":"UNREADABLE","backend":"configured reader","error":type(exc).__name__}

def _near_label(a,b):
    # One deleted/inserted/substituted character in the visible label only.
    if abs(len(a)-len(b))>1:return False
    if a==b:return True
    if len(a)==len(b):return sum(x!=y for x,y in zip(a,b))==1
    if len(a)>len(b):a,b=b,a
    return any(b[:i]+b[i+1:]==a for i in range(len(b)))

def _read_line(reader,img,key,line_box,pad=5):
    from .intake import field_match
    region=pixel_box(line_box,img.size,pad=pad)
    if hasattr(reader,"page_fields"):
        # Give the model the whole printed row, so label and value are both visible.
        gap=int(0.6*(region[3]-region[1]));region=(0,max(0,region[1]-gap),img.width,min(img.height,region[3]+gap))
    receipt=_adapt(reader,img,key,region)
    text=receipt.get("text") or ""
    if reader is not None:
        return receipt.get("state","UNREADABLE"),text,receipt
    found=field_match(text,key)
    if found:return "READ",found[0],receipt
    # A visible label with empty answer establishes detected absence.
    from .intake import COMMON
    label_only=re.sub(r"[\s:：=|.]+","",text).casefold()
    aliases={re.sub(r"[\s:：=|.]+","",v).casefold() for v in COMMON.get(key,[])}
    if label_only and any(_near_label(label_only,a) for a in aliases):return "NOT_ON_PAGE","",receipt
    if not text.strip():return "NOT_ON_PAGE","",receipt
    options=_splits(text,key)
    if options:return "READ",text,{**receipt,"options":sorted(options)}
    return "UNREADABLE","",receipt

def _store(img,dir,prefix,name):
    if dir is None:return None
    path=Path(dir)/(prefix+"-"+name+".png");img.save(path,compress_level=1);return str(path)

def _hash_image(img):
    done=getattr(img,"_kadi_sha",None)
    if done is None:done=img._kadi_sha=hashlib.sha256(img.tobytes()).hexdigest()
    return done

def prove_field(key,field,images,*,artifact_dir=None,prefix="proof",reader=None):
    """Hide, change, enlarge, and hide something else, then read again.

    A scan is read at two crop margins, because a clumsy crop can clip a letter. One margin is enough to show that a
    value is there. To show that a value is gone, both must agree.
    """
    raw=field.get("raw");locations=field.get("locations") or []
    if not raw or not locations or not field.get("box"):
        return {"proof":"UNLOCATED","proof_details":{"reason":"No detected printed occurrence"}}
    listed=words.exact(key,raw) if reader is None else None
    swap_for=lambda v:(words.other(key,v) if listed else None) or alternate(v)
    changed=swap_for(raw)
    if changed is None:return {"proof":"UNLOCATED","proof_details":{"reason":"Cannot construct similar replacement"}}
    perpage={}
    for loc in locations:
        if loc.get("page") not in images:continue
        perpage.setdefault(loc["page"],[]).append(loc)
    if not perpage:return {"proof":"UNLOCATED","proof_details":{"reason":"Page pixels unavailable"}}
    details={"original":raw,"replacement":changed,"copies":len(locations),"backend":"RapidOCR ONNX recognition-only on edited pixel crops" if reader is None else "configured reader",
             "test_images_only":True,"scope":"all detected literal occurrences; crop-based rereads, not claim of exhaustive hidden-copy detection","views":[],"reads":[]}
    original_ok=True;cover_ok=True;swap_ok=True;control_ok=True;zoom_ok=True
    for page,locs in perpage.items():
        src=images[page]; cover=src.copy();swap=src.copy();control=src.copy();rects=[];lb=[]
        for loc in locs:
            box=loc["box"]
            if loc.get("locator")!="pdf-characters":
                # OCR gives a line box, so character positions are estimates: widen by part of a character.
                measured=_snap(src,box,loc["line_box"],len(loc.get("literal",raw)))
                if measured:box=loc["ink_box"]=measured
                else:
                    step=0.6*(box[2]-box[0])/max(1,len(loc.get("literal",raw)))
                    box=[max(loc["line_box"][0],box[0]-step),box[1],min(1,box[2]+step),box[3]]
            r=pixel_box(box,src.size,pad=2)
            rects.append(r);lb.append(pixel_box(loc["line_box"],src.size,pad=4))
            _replace(cover,r,None);_replace(swap,r,swap_for(loc.get("literal") or raw) or changed)
        chosen=[]
        for r in rects:
            c=_control_box(src,r,lb+chosen)
            if c is None:control_ok=False;continue
            chosen.append(c);_replace(control,c,None)
        if len(chosen)!=len(rects):control_ok=False
        # Primary field lines may be duplicated. Other literal occurrences are
        # checked in actual crop OCR without feeding the expected value to reader.
        from .intake import field_match
        page_model=hasattr(reader,"page_fields")
        # Every copy is covered or swapped at once, so a page model is asked about one row only.
        for loc in (locs[:1] if page_model else locs):
            literal=loc.get("literal",raw)
            exact=loc.get("locator")=="pdf-characters"
            N=lambda s,exact=exact:_fold(s,exact)
            replaced=swap_for(literal) or changed
            pads=(5,) if exact or reader is not None else (5,2)
            strip=lambda v:_after_label(v,key)
            def same(v,want):
                """Same characters, or for listed words the same word."""
                return _agrees(v,want,N,exact) or bool(listed and words.meaning(key,strip(v))==words.meaning(key,want)!=None)
            known=field_match(loc["line_text"],key)
            primary=page_model or bool(known and N(known[0])==N(literal))
            reads={};seen={}
            for tag,img in (("original",src),("covered",cover),("swapped",swap),("control",control)):
                seen[tag]=[]
                for pad in pads:
                    if primary:state,value,receipt=_read_line(reader,img,key,loc["line_box"],pad)
                    else:
                        receipt=_adapt(reader,img,key,pixel_box(loc["line_box"],src.size,pad=pad));state,value=receipt.get("state"),receipt.get("text")
                    seen[tag].append((state,[value or "",*(receipt or {}).get("options",[]),*([receipt.get("text") or ""] if listed else [])],bool((receipt or {}).get("answered"))))
                    if tag not in reads:reads[tag]={"state":state,"value":value,"receipt":receipt}
                    if tag!="covered" and state=="READ" and any(same(v,{"original":literal,"control":literal,"swapped":replaced}[tag]) for v in seen[tag][-1][1]):
                        if pad==pads[0]:break  # already clear; the second margin is only for a doubtful look
                    elif tag!="covered" and not reads[tag].get("best"):
                        # Show the reader's clearer look in the record, and keep the first one too.
                        want={"original":literal,"control":literal,"swapped":replaced}[tag]
                        if not any(same(v,want) for v in seen[tag][0][1]) and any(same(v,want) for v in seen[tag][-1][1]):
                            reads[tag]={"state":state,"value":value,"receipt":receipt,"best":True,"first_look":reads[tag]["value"]}
            if primary:
                shows=lambda tag,test:any(st=="READ" and any(test(v) for v in vs) for st,vs,_ in seen[tag])
                original_ok &= shows("original",lambda v:same(v,literal))
                control_ok &= shows("control",lambda v:same(v,literal))
                # The new value must appear, and the old one must not survive at either margin.
                swap_ok &= shows("swapped",lambda v:same(v,replaced) or _changed_to(v,replaced,literal,N,exact)) and not shows("swapped",lambda v:N(v)==N(literal))
                # A model must say the value is gone. OCR cannot abstain and may return stray marks, so there
                # the test is whether anything like the original answer survives.
                # "Not on page" and a deliberate "unreadable" both mean the hidden value is no longer given.
                # A failed or unparsed reply proves nothing.
                def gone(st,vs,answered):
                    if st=="NOT_ON_PAGE" or (st=="UNREADABLE" and answered):return True
                    if reader is not None:return False
                    return all(not N(v) or (N(literal) not in N(v) and _ratio(N(v),N(literal))<0.5 and not (listed and words.meaning(key,strip(v))==listed)) for v in vs)
                cover_ok &= all(gone(*x) for x in seen["covered"])
            else:
                has=lambda v,want:N(want) in N(v) or _agrees(v,want,N,exact)
                original_ok &= any(has(v,literal) for _,vs,_a in seen["original"] for v in vs)
                control_ok &= any(has(v,literal) for _,vs,_a in seen["control"] for v in vs)
                cover_ok &= all(N(literal) not in N(v) for _,vs,_a in seen["covered"] for v in vs)
                was=N(replaced)
                swap_ok &= any((was in N(v) and N(literal) not in N(v).replace(was,"",1)) or _changed_to(v,replaced,literal,N,exact) for _,vs,_a in seen["swapped"] for v in vs)
            zb=loc.get("ink_box") or loc["box"]
            if not exact and "ink_box" not in loc:
                step=0.9*(zb[2]-zb[0])/max(1,len(str(literal)))
                zb=[max(loc["line_box"][0],zb[0]-step),zb[1],min(1,zb[2]+step),zb[3]]
            area=pixel_box(zb,src.size,pad=3)
            if page_model:
                # A bare number has no name. Enlarge the whole printed row, so the model can tell which field it is.
                a=pixel_box(loc["line_box"],src.size,pad=5);gap=int(0.6*(a[3]-a[1]));area=(0,max(0,a[1]-gap),src.width,min(src.height,a[3]+gap))
            z=src.crop(area)
            z=z.resize((max(1,z.width*2),max(1,z.height*2)),Image.Resampling.LANCZOS)
            framed=Image.new("RGB",(z.width+24,z.height+24),"white");framed.paste(z,(12,12));z=framed
            zr=_adapt(reader,z,key,None)
            zoom_ok &= zr.get("state")=="READ" and (_zoom_same(zr.get("text"),literal,N,exact) or same(zr.get("text"),literal))
            if not exact and reader is None and not zoom_ok:
                tight=src.crop(pixel_box(loc.get("ink_box") or loc["box"],src.size,pad=2));tight=tight.resize((tight.width*3,tight.height*3),Image.Resampling.LANCZOS)
                framed=Image.new("RGB",(tight.width+36,tight.height+24),"white");framed.paste(tight,(18,12));again=_adapt(None,framed,key,None)
                if len(locations)==1 and (_zoom_same(again.get("text"),literal,N,exact) or same(again.get("text"),literal)):zoom_ok=True;zr={**again,"second_crop":True}
            reads["zoom"]={"state":zr.get("state"),"value":zr.get("text"),"receipt":zr}
            details["reads"].append({"page":page,"location":loc["box"],"literal":literal,"primary":primary,"tests":reads})
            if artifact_dir:
                tag=f"{prefix}-{key}-p{page}-{len(details['reads'])}"
                details["views"].append({"page":page,
                    "original":_store(src.crop(pixel_box(loc["line_box"],src.size,5)),artifact_dir,tag,"original-crop"),
                    "covered":_store(cover.crop(pixel_box(loc["line_box"],src.size,5)),artifact_dir,tag,"covered-test"),
                    "swapped":_store(swap.crop(pixel_box(loc["line_box"],src.size,5)),artifact_dir,tag,"swapped-test"),
                    # The whole page is only for looking at, so a smaller picture is enough.
                    "control":_store(control.resize((900,round(control.height*900/control.width))) if control.width>900 else control,artifact_dir,tag,"control-test"),
                    "zoom":_store(z,artifact_dir,tag,"zoom-test")})
        details.setdefault("pixel_hashes",[]).append({"page":page,"original":_hash_image(src),"covered":_hash_image(cover),
            "swapped":_hash_image(swap),"control":_hash_image(control),"control_boxes":chosen,"mutation_boxes":rects})
    details["checks"]={"baseline":bool(original_ok),"cover":bool(cover_ok),"swap":bool(swap_ok),"control":bool(control_ok),"zoom":bool(zoom_ok)}
    if not original_ok:outcome="DISAGREES"
    elif not cover_ok or not swap_ok:outcome="UNGROUNDED"
    elif not control_ok:outcome="UNSTABLE"
    elif not zoom_ok:outcome="DISAGREES"
    else:outcome="GROUNDED"
    details["outcome"]=outcome
    return {"proof":outcome,"proof_details":details}

