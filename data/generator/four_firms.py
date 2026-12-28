"""A fictional four-firm packet with the same pattern of breaks reported in a real 2025 cough-syrup case.

All names, numbers and documents are invented. The pattern: a sealed 215 kg drum is opened and repacked by a
firm outside the drug trade, then 50 kg reaches the factory in fresh containers, with no record of the opening.
    python -m data.generator.four_firms
"""
import json
from .generate import ROOT,doc,make_pdf,dump
import fitz

def packet():
    c={"product":"propylene glycol","grade":"USP"}
    maker,dist,blend,trade,works="Hanbit Fictional Chemicals","Asha Fictional Distributors","Malar Fictional Fragrances","Udaya Fictional Traders","Neem Fictional Pharma"
    docs=[doc("FF-COA","coa",{"number":"HB-22017","issuer":maker,"original_maker":maker,**c,"batch":"HB-4471","made_on":"2026-06-02","expiry":"2028-06-01","deg":"0.02","eg":"0.01","testing_lab":maker,"signatory":"Fictional Analyst"})]
    def sale(n,a,b,ba,q,s,d):
        f={"number":f"FF-{n}01","date":d,"seller":a,"buyer":b,**c,"batch":ba,"quantity":q,"unit":"kg","containers":2 if n==4 else 1,"seal_number":s}
        docs.append(doc(f"FF-INV{n}","invoice",dict(f)));docs.append(doc(f"FF-DEL{n}","delivery_note",dict(f)))
    sale(1,maker,dist,"HB-4471",215,"HB-SEAL-88","2026-07-10")
    sale(2,dist,blend,"HB-4471",215,"HB-SEAL-88","2026-08-04")
    sale(3,blend,trade,"MF-219",50,"MF-01","2026-08-20")
    sale(4,trade,works,"MF-219",50,"MF-01","2026-08-25")
    def lic(n,who,acts):docs.append(doc(f"FF-LIC{n}","licence",{"holder":who,"number":f"FICTIONAL-{n}","type":"drug","valid_from":"2025-01-01","valid_to":"2028-12-31","address":"Fictional estate","permitted_activity":acts}))
    lic(1,maker,"manufacture,sale");lic(2,dist,"sale,receipt");lic(5,works,"manufacture,receipt")
    a={"maker":maker,**c,"batch":"MF-219","drum_number":"MF-D1","quantity":50,"unit":"kg","seal_number":"MF-01","seal_state":"unsealed","date":"2026-08-26","buyer":works}
    docs.append(doc("FF-LABEL","label",{"maker":maker,**c,"batch":"MF-219","drum_number":"MF-D1","net_weight":50,"quantity":50,"unit":"kg","seal_number":"MF-01","seal_state":"unsealed"}))
    return {"id":"FOUR-FIRMS","synthetic_oracle":True,"order":{**c,"buyer":works},"arrival":a,"documents":docs,"layout_id":0}

def build():
    p=packet();folder=ROOT/"data/demo/four_firms";folder.mkdir(parents=True,exist_ok=True);files=[];ds=[]
    for d in p["documents"]:
        f=folder/(d["id"]+".pdf");make_pdf(p,f,only=d["id"])
        if d["type"]=="label":
            with fitz.open(f) as x:x[0].get_pixmap(matrix=fitz.Matrix(2,2)).save(f.with_suffix(".png"))
            f.unlink();f=f.with_suffix(".png")
        rel=f.relative_to(ROOT).as_posix();files.append(rel);ds.append({"id":d["id"],"type":d["type"],"path":rel,"page":1})
    dump(folder/"oracle_packet.json",p)
    dump(ROOT/"data/answer_keys/demo_four_firms.json",{"id":p["id"],"broken":True,"break_type":"several","expected_rule":"R4","expected_status":"HOLD"})
    m=ROOT/"data/demo/manifest.json";x=json.loads(m.read_text(encoding="utf-8"))
    x["demos"]=[{"id":"four_firms","title":"Four firms, one drum","description":"Fictional packet: a sealed drum is opened and repacked by a fragrance firm before it reaches the factory","files":files,"documents":ds,
        "order":p["order"],"arrival":p["arrival"],"sample":None,"packet_file":(folder/"oracle_packet.json").relative_to(ROOT).as_posix()}]+[d for d in x["demos"] if d["id"]!="four_firms"]
    dump(m,x);return len(files)
if __name__=="__main__":print(build(),"files")
