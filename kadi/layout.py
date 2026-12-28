"""Layout-aware reading for real certificates: label cells, test tables, headings.

Only proposes values that are literally printed, with their location. When a page
mentions a field but its value cannot be tied to it, the answer is UNREADABLE
(a person looks), never NOT_ON_PAGE.
"""
from __future__ import annotations
import re

GENERIC={"type","date","seal","unit","units","uom","scope","condition","result","results","method","weight","loss",
         "from","to","lab","firm","number","activity","activities","material","drums","deg","eg","product","grade"}
MATERIAL=re.compile(r"^\s*(?P<product>propylene\s+glycol|glycerin|glycerine|glycerol|sorbitol(?:\s+solution)?)\s*[,\-\s]\s*"
                    r"(?P<grade>(?:(?:U\.?S\.?P|E\.?P|B\.?P|I\.?P|J\.?P|N\.?F|F\.?C\.?C)\b\.?\s*[/,&]?\s*)+)\s*$",re.I)
COMPANY=re.compile(r"\b(?:L\.?L\.?C|Inc|Ltd|Limited|Corp|Corporation|GmbH|Pvt|LLP)\b\.?",re.I)
ANALYTE={"deg":re.compile(r"\bdi[\s-]?ethylene\s*glycol\b|\bDEG\b",re.I),
         "eg":re.compile(r"(?<!di)(?<!di[\s-])(?<!tri)(?<!poly)\bethylene\s*glycol\b|\bEG\b",re.I)}
# In the USP monograph the DEG/EG limit test is printed as "Identification B".
INDIRECT=re.compile(r"identification\s*(?:\(?b\)?\b|\(all listed\)|test\s*b\b)",re.I)
RESULT_HEAD=re.compile(r"^\s*(?:test\s+)?(?:results?|analysis|value|values|observed(?:\s+value)?|actual|found|observation)\s*$",re.I)
OTHER_HEAD=re.compile(r"^\s*(?:tests?|property|tested\s+property|description|test\s+descriptions?|minimum|maximum|min|max|method|test\s+method|test\s+name|result\s+name|parameters?|characteristics?|specifications?|limits?|units?|requirements?)\s*$",re.I)
FIRM_KEYS={"issuer","original_maker","maker","seller","buyer","holder","firm","testing_lab","lab"}

def squash(s):return re.sub(r"[\s:：=|.]+"," ",str(s)).strip().casefold()
def same_row(a,b):
    if a["page"]!=b["page"]:return False
    x,y=a["box"],b["box"]
    if "row" in a and "row" in b:return abs(a["row"]-b["row"])<=0.45*min(x[3]-x[1],y[3]-y[1])
    o=min(x[3],y[3])-max(x[1],y[1])
    return o>=0.5*min(x[3]-x[1],y[3]-y[1])
def right_cells(line,lines):
    return sorted((l for l in lines if l is not line and same_row(line,l) and l["box"][0]>=line["box"][2]-0.004),key=lambda l:l["box"][0])
def centre(l):return (l["box"][0]+l["box"][2])/2

def label_cells(key,lines,common):
    """A cell holding only the label, with its value in the next cell on that row."""
    names={squash(a) for a in common.get(key,[]) if squash(a) not in GENERIC}
    known={squash(a) for v in common.values() for a in v}
    out=[]
    for line in lines:
        if squash(line["text"]) not in names:continue
        cells=right_cells(line,lines)
        if cells and squash(cells[0]["text"]) not in known:
            t=cells[0]["text"];raw=t.strip(" :：");a=t.find(raw)
            if raw:out.append((raw,cells[0],a,a+len(raw)))
    return out

LOT=re.compile(r"^\s*(?:batch|lot)\b\s*(?:no\b\.?|number\b|#)?\s*[:#.]*\s*((?=[^\s]*\d)[A-Z0-9][A-Z0-9/.\-]{4,24})\s*$",re.I)
def lot(lines):
    """"Lot 133194589", "LOT #: 132954161": a batch printed after its label with no colon."""
    out=[]
    for line in lines:
        m=LOT.match(line["text"])
        if m:out.append((m.group(1),line,m.start(1),m.end(1)))
    return out

QUALITATIVE=re.compile(r"\b(not\s+detected|n\.?d\.?|pass(?:es|ed)?|conforms?|complies|meets\s+requirements?)\b",re.I)
def qualitative(raw):
    """A result given in words. It is a real reading, but it is not a number."""
    m=QUALITATIVE.search(str(raw))
    if not m or re.search(r"\d",str(raw)):return None
    w=m.group(1).lower();return "Not detected" if w.startswith("n") else "Pass"

def material(key,lines):
    out=[]
    if key not in ("product","grade"):return out
    for line in lines:
        m=MATERIAL.match(line["text"])
        if m:
            raw=m.group(key).strip().rstrip(",/&").strip();a=line["text"].find(raw,m.start(key))
            out.append((raw,line,a,a+len(raw)))
    return out

def company(lines):
    """Letterhead firm. This is who issued the paper, never evidence of the original maker."""
    out={}
    for line in lines:
        t=line["text"].strip()
        if len(t)<=60 and len(t.split())<=7 and COMPANY.search(t) and ":" not in t:
            out.setdefault(re.sub(r"\W","",t).casefold(),(t,line,line["text"].find(t),line["text"].find(t)+len(t)))
    return list(out.values()) if len(out)==1 else []

def test_rows(key,lines):
    """Result cell of a DEG/EG row, chosen by the table's own Result heading."""
    out=[];pattern=ANALYTE[key]
    for line in lines:
        if not pattern.search(line["text"]) or len(line["text"])>75 or ":" in line["text"] or MATERIAL.match(line["text"]):continue
        heads=[h for h in lines if h["page"]==line["page"] and h["box"][3]<=line["box"][1]+0.004 and RESULT_HEAD.match(h["text"])
               and any(OTHER_HEAD.match(o["text"]) for o in lines if o is not h and same_row(h,o))]
        cells=right_cells(line,lines)
        if not cells:
            # The test name wrapped: "Identification B, C (Limit of" / "DEG and EG)". Results sit on the first line.
            tall=line["box"][3]-line["box"][1]
            above=[l for l in lines if l["page"]==line["page"] and abs(l["box"][0]-line["box"][0])<0.03 and 0<line["box"][1]-l["box"][1]<2.2*tall]
            if above and (INDIRECT.search(above[-1]["text"]) or "limit" in above[-1]["text"].casefold()):cells=right_cells(above[-1],lines)
        if not heads or not cells:continue
        head=max(heads,key=lambda h:h["box"][1])
        best=min(cells,key=lambda c:abs(centre(c)-centre(head)))
        if abs(centre(best)-centre(head))>0.09:continue
        raw=best["text"].strip();others=line["text"]+" "+" ".join(c["text"] for c in cells if c is not best)
        unit="ppm" if re.search(r"ppm|mg\s*/\s*kg",raw,re.I) else "%" if "%" in raw else \
             "ppm" if re.search(r"ppm|mg\s*/\s*kg",others,re.I) else "%" if "%" in others else None
        a=best["text"].find(raw)
        out.append((raw,best,a,a+len(raw),unit))
    return out

def hint(key,lines,common):
    """Text showing the page may contain this field although no value was tied to it."""
    if key in ANALYTE:
        pats=[ANALYTE[key],INDIRECT]
    else:
        names=[a for a in common.get(key,[]) if squash(a) not in GENERIC and (len(a)>=5 or " " in a)]
        if key=="original_maker":names+=["manufactured","maker","made by","produced by","source"]
        if key in ("product","grade"):names+=["glycol","glycerin","sorbitol"]
        if key=="signatory":names+=["signature","approved by","quality manager","authorised by","authorized by"]
        pats=[re.compile(r"\b"+re.escape(n)+r"\b",re.I) for n in names]
    for line in lines:
        if any(p.search(line["text"]) for p in pats):return line["text"].strip()[:160]
    return None
