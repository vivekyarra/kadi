import io, json, time
from pathlib import Path
import pytest
import fitz
from PIL import Image
from fastapi.testclient import TestClient
from kadi import api

@pytest.fixture
def client(tmp_path,monkeypatch):
    monkeypatch.setattr(api,"ROOT",tmp_path/"store")
    monkeypatch.delenv("KADI_API_KEY",raising=False)
    with TestClient(api.app) as c:
        yield c

def pdf(*rows):
    d=fitz.open();p=d.new_page()
    for i,r in enumerate(rows): p.insert_text((55,60+28*i),r,fontsize=16)
    b=d.tobytes();d.close()
    return b

def wait(c,jid,seconds=150):
    until=time.monotonic()+seconds
    while time.monotonic()<until:
        j=c.get(f"/api/jobs/{jid}").json()
        if j["status"] in ("complete","failed"):return j
        time.sleep(.1)
    pytest.fail("Intake timed out")

def test_actual_document_upload_review_audit(client):
    c=client
    d=c.post("/api/deliveries",json={"title":"Test source","synthetic_oracle":True}).json()
    assert d["audit_valid"] and "synthetic_oracle" not in d["packet"]
    id=d["id"]
    raw=pdf("Certificate of Analysis","Original maker: Fictional Origin","Batch: FX-8192","Product: propylene glycol","Grade: USP","DEG: 0.03%","EG: 0.02%")
    response=c.post(f"/api/deliveries/{id}/intake",files=[("files",("coa.pdf",raw,"application/pdf"))])
    assert response.status_code==200,response.text
    j=wait(c,response.json()["job_id"])
    assert j["status"]=="complete",j
    d=c.get(f"/api/deliveries/{id}").json()
    doc=d["packet"]["documents"][0]
    assert doc["type"]=="coa" and doc["fields"]["batch"]["value"]=="FX-8192"
    assert c.get(doc["original_url"]).content==raw
    assert (api.ROOT/"objects"/doc["hash"]).read_bytes()!=raw
    art=doc["pages"][0]["image"]
    assert art.startswith("/api/deliveries/") and c.get(art).headers["content-type"].startswith("image/")
    assert d["result"]["status"] in {"HOLD","NEEDS A PERSON"}
    rev=c.post(f"/api/deliveries/{id}/review",json={"document_id":doc["id"],"field":"batch","action":"correct","value":"FX-8193","reason":"Test reviewer inspected paper"})
    assert rev.status_code==200,rev.text
    v=rev.json(); field=v["packet"]["documents"][0]["fields"]["batch"]
    assert field["value"]=="FX-8193" and field["human_correction"]["previous"]["value"]=="FX-8192" and v["audit_valid"]
    assert c.get(f"/api/deliveries/{id}/inspection").status_code==200
    # Direct DB state tampering must not look audit-valid.
    with api.db() as conn:
        data=json.loads(conn.execute("SELECT data FROM deliveries WHERE id=?",(id,)).fetchone()[0])
        data["title"]="tampered"
        conn.execute("UPDATE deliveries SET data=? WHERE id=?",(json.dumps(data),id))
        with pytest.raises(Exception): conn.execute("DELETE FROM audit WHERE delivery_id=?",(id,))
    assert c.get(f"/api/deliveries/{id}").status_code==409

def test_file_and_origin_safety(client):
    c=client; d=c.post("/api/deliveries",json={}).json(); id=d["id"]
    assert c.post("/api/deliveries",json={},headers={"Origin":"https://other.invalid"}).status_code==403
    assert c.post(f"/api/deliveries/{id}/intake",files={"files":("wrong.pdf",b"bad","application/pdf")}).status_code==415
    assert c.get(f"/api/deliveries/{id}/documents/../../local.key/original").status_code==404
    assert c.post("/api/network/not_an_action",json={}).status_code==404

def test_network_api_real_objects_and_no_user_supplied_pass(client):
    c=client
    def go(action,**kw):
        r=c.post("/api/network/"+action,json=kw)
        assert r.status_code==200,(action,r.text)
        return r.json()["result"]
    for t,role in [("Fictional Maker","maker"),("Fictional Factory","factory"),("Fictional Lab","lab")]:
        go("register_tenant",tenant=t,role=role)
    m="Fictional Maker"; f="Fictional Factory"; l="Fictional Lab";drum="DRUM-001"
    b=io.BytesIO(); Image.new("RGB",(80,80),"white").save(b,"PNG")
    photo=c.post("/api/network/photo",files={"file":("seal.png",b.getvalue(),"image/png")}).json()["sha256"]
    report=c.post("/api/network/photo",files={"file":("lab.pdf",pdf("Fictional lab report"),"application/pdf")}).json()["sha256"]
    go("make",tenant=m,drum_id=drum,batch="B-1",product="propylene glycol",quantity_kg=20,seal="S-1",evidence=[photo])
    go("handoff",tenant=m,drum_id=drum,buyer=f,seal="S-1",evidence=[report])
    go("receive",tenant=f,drum_id=drum,evidence=[photo])
    r=c.post("/api/network/gate",json={"tenant":f,"drum_id":drum,"observed_drum":drum,"observed_batch":"B-1","observed_seal":"S-1","intact":True,"photo_sha256":"0"*64})
    assert r.status_code==422
    go("gate",tenant=f,drum_id=drum,observed_drum=drum,observed_batch="B-1",observed_seal="S-1",intact=True,photo_sha256=photo,review_note="Test operator reviewed fictional photo and typed identity")
    go("sample",tenant=f,drum_id=drum,sample_id="SAMPLE-1",lab=l,evidence=[photo])
    go("lab_result",tenant=l,sample_id="SAMPLE-1",drum_id=drum,deg_pct="0.01",eg_pct="0.02",report_sha256=report,method="Fictional test method")
    result=go("status",tenant=f,drum_id=drum,chain_complete=True)
    assert not result["chain_complete_reported"] and not result["release_authorized"]
    assert go("verify_audit")["valid"]
    assert c.get("/api/network/tenants").status_code==200
    assert c.get("/api/network/drums/"+f).status_code==200

def test_job_receipt_persisted(client):
    c=client; d=c.post("/api/deliveries",json={}).json()
    r=c.post(f"/api/deliveries/{d['id']}/intake",files={"files":("test.pdf",pdf("Unknown note","Sample words"),"application/pdf")})
    jid=r.json()["job_id"]
    j=wait(c,jid)
    with api.db() as conn:
        persistent=json.loads(conn.execute("SELECT data FROM jobs WHERE id=?",(jid,)).fetchone()[0])
    assert persistent["status"]==j["status"]

def test_watch_source_parse_and_record(client):
    c=client
    r=c.post("/api/watch/parse",json={"source_url":"https://example.invalid/fictional-alert","text":"Manufacturer: Fictional Labs\nBatch number: DR-1008\nFor a synthetic test only."})
    assert r.status_code==200,r.text
    a=r.json()
    assert not a["source_verified"] and a["maker_candidates"][0]["value"]=="Fictional Labs"
    assert a["batch_candidates"][0]["value"]=="DR-1008"
    r=c.post("/api/network/import_alert",json={"tenant":"operator","source_url":"https://example.invalid/fictional-alert","title":"Synthetic alert","maker":"Fictional Labs","batch":"DR-1008","source_sha256":a["source_sha256"],"excerpt":a["batch_candidates"][0]["excerpt"]})
    assert r.status_code==200,r.text
    record=r.json()["result"]
    assert record["status"]=="NEEDS A PERSON" and not record["source_verified"]
    r=c.post("/api/network/confirm_alert",json={"tenant":"operator","alert_id":record["alert_id"],"review_note":"Test-only human confirmation"})
    assert r.status_code==200,r.text
    assert not r.json()["result"]["source_verified"]
    r=c.post("/api/network/alert_matches",json={"tenant":"operator","alert_id":record["alert_id"]})
    assert r.status_code==200 and r.json()["result"]["confirmed_drums"]==[]

def test_metadata_review_cannot_be_injected(client):
    c=client
    r=c.post("/api/deliveries",json={"order":{"buyer":{"value":"fake","state":"READ","proof":"GROUNDED"}}})
    assert r.status_code==422
    d=c.post("/api/deliveries",json={"order":{"buyer":"Fictional receiver"}}).json()
    assert not d.get("metadata_attestation",{}).get("order")
    r=c.patch(f"/api/deliveries/{d['id']}",json={"order":{"buyer":"Fictional receiver"},"metadata_review_note":"Synthetic test operator reviewed purchase order"})
    assert r.status_code==200
    assert r.json()["metadata_attestation"]["order"]["reason"].startswith("Synthetic")
    r=c.patch(f"/api/deliveries/{d['id']}",json={"order":{"buyer":"Other"}})
    assert r.status_code==200 and not r.json()["metadata_attestation"].get("order")

def test_all_demo_manifests_accept_nullable_optional_sample(client,monkeypatch):
    c=client
    monkeypatch.setattr(api,"enqueue",lambda id,files:{"delivery_id":id,"job_id":"queue-contract-test","file_count":len(files)})
    demos=c.get("/api/demo").json()["demos"]
    assert len(demos)>=6
    for d in demos:
        r=c.post("/api/demo/"+d["id"])
        assert r.status_code==200,(d["id"],r.text)
        x=r.json();assert x["file_count"]>0
        created=c.get("/api/deliveries/"+x["delivery_id"]).json()
        assert "synthetic_oracle" not in created["packet"]
        assert created["audit_valid"]

