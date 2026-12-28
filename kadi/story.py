"""Turn rule findings into one readable chain: who handed the drum to whom, and which link broke.

Presentation only. It never changes a status and never hides a finding.
"""
from __future__ import annotations
import re

ORDER=["R1","R4","R6","R5","R8","R7","R9","R10","R2","R3","R15","R12","R11","R13","R14"]
ROOT=re.compile(r"unreadable or not grounded|reading uncertain|cannot be interpreted|day-first or month-first|cannot be converted|written differently|is written as|^Confirm ",re.I)

def chain(engine,sales,repacks,status):
    """`sales` and `repacks` are the engine's own parsed events."""
    known=lambda v:isinstance(v,str) and v!=""
    text=lambda v:str(v) if v is not None and not type(v) is object else None
    rows=[s for s in sales if known(s["seller"]) or known(s["buyer"])]
    rows.sort(key=lambda s:(s["date"] is None,str(s["date"] or "")))
    coa=engine.by["coa"][0] if engine.by["coa"] else None
    first=engine.raw(coa,"batch") if coa else None
    links=[]
    for n,s in enumerate(rows,1):
        links.append({"n":n,"from":text(s["seller"]) or "Not readable","to":text(s["buyer"]) or "Not readable","date":text(s["date"]),
            "batch":text(s["batch"]),"quantity_kg":text(s["q"]),"documents":{str(s["doc"]["id"])},"status":"PASS","reasons":[],"repack":None})
    moves=engine.by["delivery_note"]+engine.by["import_paper"]
    for l,s in zip(links,rows):
        for m in moves:
            if all(engine.raw(m,k) is s[k] or str(engine.raw(m,k))==str(s[k]) for k in("seller","buyer","batch")):l["documents"].add(str(m["id"]))
        for r in repacks:
            if str(r["firm"])==str(s["seller"]) and str(r["new_batch"])==str(s["batch"]):
                l["documents"].add(str(r["doc"]["id"]));l["repack"]={"from":text(r["source_batch"]),"to":text(r["new_batch"]),"document":str(r["doc"]["id"])}
    holders={}
    for d in engine.by["licence"]:holders.setdefault(str(engine.raw(d,"holder")),[]).append(str(d["id"]))
    changed=next((l for l in links if known(first) and l["batch"] and l["batch"].casefold()!=first.casefold()),None)
    arrival={str(d["id"]) for d in engine.by["label"]+engine.by["seal"]}|({str(engine.arr["id"])} if engine.arr else set())
    start={"status":"PASS","reasons":[]};end={"status":"PASS","reasons":[]};loose=[]
    coa_id=str(coa["id"]) if coa else None
    for f in engine.findings:
        ids=set(f["evidence"]);item={"rule":f["rule"],"severity":f["severity"],"message":f["message"],"evidence":f["evidence"]}
        if f["rule"] in ("R4","R2") and changed and coa_id in ids:target=changed
        else:
            hit=[l for l in links if ids&l["documents"]]
            # A finding about the whole route belongs where the route breaks, not on every link before it.
            target=(changed if changed in hit else hit[-1]) if hit else None
            if target is None and f["rule"]=="R5":target=next((l for l in links if any(ids&set(holders.get(l[w],[])) for w in("from","to"))),None)
            if target is None:target=end if ids&arrival else start if coa_id and coa_id in ids or f["rule"]=="R1" else None
        if target is None:loose.append(item);continue
        target["reasons"].append(item)
        if target["status"]!="RED":target["status"]=f["severity"]
    for l in links:l["documents"]=sorted(l["documents"])
    reds=sorted((f for f in engine.findings if f["severity"]=="RED"),key=lambda f:ORDER.index(f["rule"]) if f["rule"] in ORDER else 99)
    headline=None
    if reds:
        top=reds[0]
        where=next((l for l in links if any(r["severity"]=="RED" and r["message"]==top["message"] for r in l["reasons"])),None)
        headline={"title":f"Link {where['n']} is broken" if where else "The certificate has a problem" if any(r["message"]==top["message"] for r in start["reasons"]) else "The arrival does not match" if any(r["message"]==top["message"] for r in end["reasons"]) else "Required evidence is missing",
            "where":f"{where['from']} to {where['to']}" if where else None,"why":top["message"],"rule":top["rule"]}
    roots=[f for f in engine.findings if f["severity"]=="AMBER" and ROOT.search(f["message"])]
    if not headline and engine.findings:
        n=len(roots) or len(engine.findings)
        headline={"title":f"{n} {'value needs' if n==1 else 'values need'} a person","where":None,"why":"Check them against the original page. Everything else is waiting on these.","rule":None}
    if not headline:headline={"title":"Every hand-off has matching paper","where":None,"why":"Now do the lab test." if "test" in status and "COMPLETE:" in status else "A linked lab result is recorded. A qualified person decides on release.","rule":None}
    return {"headline":headline,"maker":start,"arrival":end,"links":links,"other":loose,
        "to_check":[{k:f[k] for k in("rule","message","evidence")} for f in roots],"follow_on":sum(f["severity"]=="AMBER" for f in engine.findings)-len(roots)}
