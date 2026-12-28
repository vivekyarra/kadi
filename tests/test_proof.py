import hashlib
import pytest
from kadi.intake import ingest,_load
from kadi.proof import prove_field
from kadi.reader import locate_literal

def pdf_bytes():
    import fitz
    d=fitz.open();p=d.new_page(width=520,height=250)
    p.insert_text((25,35),"CERTIFICATE OF ANALYSIS",fontsize=20)
    p.insert_text((25,85),"Batch: PG-4321",fontsize=22)
    p.insert_text((25,130),"Identity copy: PG-4321",fontsize=22)
    p.insert_text((25,175),"Independent text zone",fontsize=18)
    return d.tobytes()

def test_real_pixels_all_detected_copies_grounded(tmp_path):
    pytest.importorskip("rapidocr_onnxruntime")
    raw=pdf_bytes();sha=hashlib.sha256(raw).hexdigest()
    page=_load(raw,"one.pdf")[0];img,lines=page
    original=hashlib.sha256(img.tobytes()).hexdigest()
    d=ingest(raw,"one.pdf",proof=True,artifact_dir=tmp_path)
    f=d["fields"]["batch"];receipt=f["proof_details"]
    assert d["hash"]==sha and hashlib.sha256(img.tobytes()).hexdigest()==original
    assert receipt["copies"]==2 and len(receipt["views"])==2
    assert f["proof"]=="GROUNDED",receipt["checks"]
    assert all(receipt["checks"].values())
    hashes=receipt["pixel_hashes"][0]
    assert hashes["covered"]!=hashes["original"]!=hashes["swapped"]
    assert len(hashes["control_boxes"])==len(hashes["mutation_boxes"])==2
    for c,m in zip(hashes["control_boxes"],hashes["mutation_boxes"]):
        assert (c[2]-c[0],c[3]-c[1])==(m[2]-m[0],m[3]-m[1])
    assert receipt["test_images_only"] is True
    assert all(r["tests"]["swapped"]["value"]!=r["tests"]["original"]["value"] for r in receipt["reads"])

def test_constant_answer_reader_fails_actual_cover_and_swap():
    raw=pdf_bytes(); d=ingest(raw,"one.pdf",proof=False)
    img,_=_load(raw,"one.pdf")[0]
    class Fake:
        def read(self,img,key,region=None,context=None):
            return {"text":"PG-4321","state":"READ","backend":"constant synthetic test double"}
    result=prove_field("batch",d["fields"]["batch"],{1:img},reader=Fake())
    assert result["proof"]=="UNGROUNDED"
    assert result["proof_details"]["checks"]["cover"] is False
    assert result["proof_details"]["checks"]["swap"] is False

def test_unlocated_is_not_grounded():
    assert prove_field("batch",{"raw":"XX","locations":[]},{})["proof"]=="UNLOCATED"


def test_equivalent_formatting_copies_are_all_located_and_covered():
    pytest.importorskip("rapidocr_onnxruntime")
    import fitz
    from kadi.intake import ingest
    d=fitz.open();p=d.new_page(width=520,height=200)
    p.insert_text((25,30),"CERTIFICATE OF ANALYSIS",fontsize=20)
    p.insert_text((25,85),"DEG: 0.04",fontsize=22)
    p.insert_text((25,130),"DEG: 0.040",fontsize=22)
    result=ingest(d.tobytes(),"formatted.pdf")
    field=result["fields"]["deg"]
    assert field["state"]=="READ" and field["value"]==0.04
    assert {r["literal"] for r in field["locations"]}=={"0.04","0.040"}
    assert field["proof_details"]["copies"]==2
    assert field["proof"]=="GROUNDED",field["proof_details"]["checks"]

