"""Local alert source parser. Candidate extraction only; never authenticates a regulator."""
from __future__ import annotations
import re
from urllib.parse import urlsplit

def candidates(text:str):
    if not isinstance(text,str) or not text.strip() or len(text)>300_000:
        raise ValueError("Alert text must be nonempty and under 300,000 characters")
    makers=[]; batches=[]; seen=set()
    patterns=[
        ("maker",re.compile(r"(?im)^\s*(?:manufacturer(?:'s name)?|manufactured by|original maker|name of manufacturer|maker|supplier)\s*[:\-]\s*([^\n\r;]{2,180})")),
        ("batch",re.compile(r"(?im)^\s*(?:affected\s+)?(?:batch(?:\s*(?:no\.?|number|id|code|numbers?))?|lot(?:\s*(?:no\.?|number|id|code))?)\s*[:\-]\s*([^\n\r;]{1,180})")),
        ("batch",re.compile(r"(?i)\b(?:batch|lot)\s+(?:no\.?|number|code|id)\s*[:#]?\s*([A-Z0-9][A-Z0-9./_-]{1,40})\b")),
    ]
    for kind,pattern in patterns:
        for m in pattern.finditer(text):
            value=m.group(1).strip()
            vals=[v.strip() for v in re.split(r"\s*(?:,|\band\b|\|)\s*",value,flags=re.I)] if kind=="batch" else [value]
            for val in vals:
                if not val or len(val)>180 or (kind=="batch" and not re.search(r"\d",val)): continue
                key=(kind,val.casefold())
                if key in seen: continue
                seen.add(key); target=makers if kind=="maker" else batches
                target.append({"value":val,"excerpt":text[max(0,m.start()-36):min(len(text),m.end()+48)].strip(),"offset":m.start()})
                if len(target)>=40:break
    return {"maker_candidates":makers[:40],"batch_candidates":batches[:40],"source_verified":False,"statement":"Candidates from source text; confirm exact maker and batch with official publication. Not an authenticated alert."}

def source_url(url):
    if not isinstance(url,str) or len(url)>2000:raise ValueError("Source URL required")
    p=urlsplit(url)
    if p.scheme not in {"https","http"} or not p.hostname or p.username or p.password:
        raise ValueError("Use an HTTP(S) publication URL; it will not be fetched")
    return p.hostname

