from pathlib import Path
import importlib.util
import json
import fitz
ROOT=Path(__file__).resolve().parents[1]
def _load_script(name,path):
    spec=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
g=_load_script("generator",ROOT/"data/generator/generate.py")
b=_load_script("bench",ROOT/"bench/run.py")

def test_deterministic_packets_and_splits():
    p,a=g.make_packet(2);p2,a2=g.make_packet(2);assert p==p2 and a==a2
    splits={}
    for i in range(30):
        p,a=g.make_packet(i)
        splits.setdefault(p["split"],[set(),set()])
        splits[p["split"]][0].add(p["supplier_id"]);splits[p["split"]][1].add(p["layout_id"])
    assert all(not a[0]&b[0] and not a[1]&b[1] for k,a in splits.items() for l,b in splits.items() if k!=l)

def test_physical_pdf_not_answer_key(tmp_path):
    p,a=g.make_packet(21,True,"broken_seal")
    f=tmp_path/"packet.pdf";pages=g.make_pdf(p,f)
    with fitz.open(f) as d:
        text="\n".join(x.get_text() for x in d);assert "SYNTHETIC TRAINING DOCUMENT" in text;assert "Seal State: broken" in text
        assert "expected_rule" not in text and "HOLD" not in text
    assert len(pages)==len(p["documents"])

def test_valid_repack_and_baseline():
    p,a=g.make_packet(40,False,None,True)
    assert a["valid_repack"]
    assert b.certificate_only(p)
    rep=next(x["fields"] for x in p["documents"] if x["type"]=="repack_record")
    assert rep["quantity_in"]==rep["quantity_out"]+rep["quantity_lost"]

def test_wilson_denominator():
    assert b.metric(0,50)["wilson95"][0]==0
    assert b.metric(50,50)["wilson95"][1]==1

