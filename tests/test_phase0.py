from pathlib import Path
import hashlib,json
from PIL import Image
import pytest
from kadi.phase0 import load_manifest,run,locate_candidate,_pdf_page_render_and_lines,_score

def fixture(tmp_path):
    p=tmp_path/"page.png";Image.new("RGB",(12,12),"white").save(p)
    return {"id":"SYN-1","source_class":"synthetic","source_url":None,"path":p.name,
            "sha256":hashlib.sha256(p.read_bytes()).hexdigest(),"supplier_group":"SYN-A",
            "layout_group":"layout-a","split":"development","analysis_permission":True,
            "fields":[{"field":"batch","page":1,"state":"READ","text":"BATCH-1"}]}
def save(tmp_path,d):
    p=tmp_path/"manifest.json";p.write_text(json.dumps({"schema":"kadi_phase0_v1","documents":d}),encoding="utf-8")
    return p

def test_small_synthetic_not_phase_gate(tmp_path):
    d=fixture(tmp_path); manifest=save(tmp_path,[d])
    with pytest.raises(ValueError,match="30 real"):load_manifest(manifest)
    out=tmp_path/"receipt.json"; r=run(manifest,out,allow_pilot=True)
    assert r["status"]=="PREFLIGHT_ONLY" and r["phase0_gate"]=="NO_GO"
    assert not r["performed_model_inference"] and out.is_file()

def test_hash_path_and_consent_fail_closed(tmp_path):
    d=fixture(tmp_path);d["sha256"]="0"*64
    with pytest.raises(ValueError,match="hash"):load_manifest(save(tmp_path,[d]),allow_pilot=True)
    d=fixture(tmp_path);d["analysis_permission"]=False
    with pytest.raises(ValueError,match="permission"):load_manifest(save(tmp_path,[d]),allow_pilot=True)
    d=fixture(tmp_path);d["path"]="../unknown.pdf"
    with pytest.raises(ValueError,match="path"):load_manifest(save(tmp_path,[d]),allow_pilot=True)

def test_group_leakage_fails(tmp_path):
    a=fixture(tmp_path)
    b=dict(a,id="SYN-2",path="new.png",split="test")
    p=tmp_path/"new.png";Image.new("RGB",(12,12),"black").save(p)
    b["sha256"]=hashlib.sha256(p.read_bytes()).hexdigest()
    with pytest.raises(ValueError,match="leakage"):load_manifest(save(tmp_path,[a,b]),allow_pilot=True)

def test_pdf_location_uses_candidate_only(tmp_path):
    fitz=pytest.importorskip("fitz")
    p=tmp_path/"label.pdf"
    d=fitz.open(); page=d.new_page(); page.insert_text((60,80),"Batch: SYN-0001");page.insert_text((60,100),"Copy: SYN-0001");d.save(p);d.close()
    images,lines=_pdf_page_render_and_lines(p)
    loc=locate_candidate("SYN-0001",lines)
    assert len(loc)==2 and all(x["locator"]=="pdf-characters" and x["page"]==1 for x in loc)
    assert not locate_candidate("SYN-9999",lines)
    assert images[1].size[0]>0

def test_coverage_and_accepted_accuracy_separate():
    rows=[{"performed_inference":True,"correct_reading":True,"proof":"GROUNDED","state":"READ","expected_state":"READ"},
          {"performed_inference":True,"correct_reading":False,"proof":"UNGROUNDED","state":"READ","expected_state":"READ"},
          {"performed_inference":True,"correct_reading":True,"proof":"UNLOCATED","state":"READ","expected_state":"READ"}]
    s=_score(rows)
    assert s["accepted"]==1 and s["accepted_correct"]==1 and s["correct_read_values_rejected"]==1
    assert s["wrong_read_values_rejected"]==1 and s["attempted_fields"]==3

