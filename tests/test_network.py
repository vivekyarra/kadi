import hashlib
import sqlite3
import pytest
from kadi.network import Network, NetworkError, AuditError

PHOTO=hashlib.sha256(b"synthetic combined label/seal photo").hexdigest()
REPORT=hashlib.sha256(b"synthetic linked laboratory report").hexdigest()
E={"document":"synthetic-receipt","page":1}

@pytest.fixture
def n(tmp_path):
    net=Network(tmp_path/"ledger.sqlite")
    for name,role in [
        ("Maker-A","maker"),("Trader-A","trader"),("Repacker-A","repacker"),
        ("Factory-A","factory"),("Factory-B","factory"),("Lab-A","lab"),
        ("Lab-B","lab"),("Maker-B","maker")]:
        net.register_tenant(name,role)
    return net

def supply(n):
    n.make("Maker-A","D0","B-001","propylene glycol",215,"S0",E)
    assert n.handoff("Maker-A","D0","Trader-A","S0",E)["status"]=="recorded"
    n.receive("Trader-A","D0",E)
    assert n.handoff("Trader-A","D0","Repacker-A","S0",E)["status"]=="recorded"
    n.receive("Repacker-A","D0",E)
    out=n.repack("Repacker-A","D0",[
        {"drum_id":"D1","batch":"B-001-R1","quantity_kg":100,"seal":"S1"},
        {"drum_id":"D2","batch":"B-001-R2","quantity_kg":114.5,"seal":"S2"}],
        0.5,"S0",PHOTO,E)
    assert out["status"]=="recorded"
    n.handoff("Repacker-A","D1","Factory-A","S1",E);n.receive("Factory-A","D1",E)
    n.handoff("Repacker-A","D2","Factory-B","S2",E);n.receive("Factory-B","D2",E)

def test_complete_chain_gate_lab_recall(n):
    supply(n)
    assert n.gate("Factory-A","D1","B-001-R1","S1",True,PHOTO,observed_drum="D1",review_note="Operator compared printed drum, batch and seal")["status"]=="MATCH RECORDED"
    assert n.status("Factory-A","D1",True)["result"]=="CHAIN COMPLETE: now do the lab test"
    n.sample("Factory-A","D1","SAMPLE-A","Lab-A",E)
    assert n.lab_result("Lab-A","SAMPLE-A","D1","0.10","0.09",REPORT,"GC")["status"]=="PASS RECORDED"
    done=n.status("Factory-A","D1",True)
    assert done["result"]=="CHAIN AND TEST COMPLETE" and done["release_authorized"] is False
    n.use("Factory-A","D1","MED-A",20,"Customer-A",E)
    n.use("Factory-B","D2","MED-B",50,"Customer-B",E)
    recall=n.recall("Factory-A","Maker-A","B-001")
    assert {x["drum_id"] for x in recall["confirmed_drums"]}=={"D1"}
    assert recall["confirmed_medicine"][0]["medicine_batch"]=="MED-A"
    assert "Customer-B" not in str(recall)
    full=n.recall("operator","Maker-A","B-001")
    assert {x["drum_id"] for x in full["confirmed_drums"]}=={"D0","D1","D2"}
    assert {x["medicine_batch"] for x in full["confirmed_medicine"]}=={"MED-A","MED-B"}
    ledger=n.ledger("operator","Maker-A","B-001")
    assert ledger["mass_conserved"] and (ledger["made_kg"],ledger["remaining_kg"],ledger["loss_kg"],ledger["consumed_kg"])==("215","144.5","0.5","70")
    assert n.verify_audit()["valid"]

def test_sample_and_lab_exact_drum_and_tenant(n):
    supply(n)
    n.sample("Factory-A","D1","SAMPLE-A","Lab-A",E)
    with pytest.raises(NetworkError):n.lab_result("Lab-A","SAMPLE-A","D2","0.01","0.02",REPORT,"GC")
    with pytest.raises(NetworkError):n.lab_result("Lab-B","SAMPLE-A","D1","0.01","0.02",REPORT,"GC")
    with pytest.raises(NetworkError):n.sample("Factory-B","D2","SAMPLE-A","Lab-B",E)
    n.gate("Factory-A","D1","B-001-R1","S1",True,PHOTO,observed_drum="D1",review_note="Operator compared label and seal")
    assert n.lab_result("Lab-A","SAMPLE-A","D1","0.11","0.02",REPORT,"GC")["status"]=="HOLD"
    assert n.status("Factory-A","D1",True)["result"]=="HOLD"

def test_physical_gate_missing_and_mismatch(n):
    supply(n)
    assert n.gate("Factory-A","D1","B-001-R1","S1",True,PHOTO)["status"]=="NEEDS A PERSON"
    assert n.gate("Factory-A","D1","B-001-R1","wrong",True,PHOTO,observed_drum="D1")["status"]=="HOLD"
    assert n.gate("Factory-A","D1","B-001-R2","S1",True,PHOTO,observed_drum="D2")["status"]=="HOLD"
    assert n.gate("Factory-A","D1","B-001-R1","S1",False,PHOTO,observed_drum="D1")["status"]=="HOLD"
    with pytest.raises(NetworkError):n.gate("Factory-A","D1","B-001-R1","S1",True,"not a sha",observed_drum="D1")

def test_oversold_and_repack_quantity_fails_closed(n):
    n.make("Maker-A","D0","B","propylene glycol",10,"S0",E)
    n.handoff("Maker-A","D0","Repacker-A","S0",E);n.receive("Repacker-A","D0",E)
    assert n.handoff("Maker-A","D0","Factory-A","S0",E)["status"]=="HOLD"
    assert n.repack("Repacker-A","D0",[{"drum_id":"X","batch":"B2","quantity_kg":10.1,"seal":"SX"}],0,"S0",PHOTO,E)["status"]=="HOLD"
    assert not any(r["drum_id"]=="X" for r in n.list_drums("operator"))
    assert n.ledger("Maker-A","Maker-A","B")["investigation_flag"]
    assert n.ledger("operator","Maker-A","B")["mass_conserved"]

def test_tenant_isolation_protected_identifier_alert_and_possible(n):
    supply(n)
    with pytest.raises(NetworkError):n.history("Factory-B","D1")
    with pytest.raises(NetworkError):n.ledger("Maker-B","Maker-A","B-001")
    assert n.recall("Maker-B","Maker-A","B-001")["batch_token"] is None
    assert n.list_tenants("Factory-A")==[{"tenant":"Factory-A","role":"factory"}]
    n.make("Maker-B","D3","OTHER","propylene glycol",20,"S3",E)
    n.handoff("Maker-B","D3","Factory-A","S3",E);n.receive("Factory-A","D3",E)
    n.possible_link("Factory-A","D3","Maker-A","B-001",E)
    a=n.import_alert("Factory-A","https://example.invalid/alert","Synthetic alert","Maker-A","B-001")
    with pytest.raises(NetworkError):n.alert_matches("Factory-A",a["alert_id"])
    c=n.confirm_alert("Factory-A",a["alert_id"],"Human matched synthetic alert batch")
    assert {r["drum_id"] for r in c["matches"]["possible_drums"]}=={"D3"}
    assert {r["drum_id"] for r in c["matches"]["confirmed_drums"]}=={"D1"}
    assert c["source_verified"] is False
    with pytest.raises(NetworkError):n.alert_matches("Factory-B",a["alert_id"])
    token=c["matches"]["batch_token"]
    plain=hashlib.sha256(b"Maker-A:B-001").hexdigest()
    assert token!=plain and len(token)==64
    assert n.ledger("Factory-A","Maker-A","B-001")["batch_token"]==token

def test_persistent_key_and_tamper_detection(n):
    supply(n);a=n.verify_audit()["anchor"]
    reopened=Network(n.path)
    assert reopened.verify_audit(a)["valid"]
    with sqlite3.connect(n.path) as db:
        with pytest.raises(sqlite3.DatabaseError):db.execute("UPDATE events SET kind='fake' WHERE seq=1")
        db.execute("DROP TRIGGER events_no_update")
        db.execute("UPDATE events SET kind='fake' WHERE seq=1")
    with pytest.raises(AuditError):reopened.verify_audit()

def test_external_checkpoint_detects_tail_truncation(n):
    supply(n);a=n.verify_audit()["anchor"]
    with sqlite3.connect(n.path) as db:
        db.execute("DROP TRIGGER events_no_delete")
        db.execute("DELETE FROM events WHERE seq=(SELECT max(seq) FROM events)")
    assert n.verify_audit()["valid"]  # internal MAC chain alone cannot detect valid prefix
    with pytest.raises(NetworkError):n.verify_audit(a)

def test_non_pg_rule_not_automatically_applied(n):
    n.make("Maker-A","D0","B","glycerin",5,"S0",E)
    n.handoff("Maker-A","D0","Factory-A","S0",E);n.receive("Factory-A","D0",E)
    n.gate("Factory-A","D0","B","S0",True,PHOTO,observed_drum="D0",review_note="Operator compared label and seal")
    n.sample("Factory-A","D0","SAMPLE","Lab-A",E)
    assert n.lab_result("Lab-A","SAMPLE","D0","0.01","0.01",REPORT,"GC")["status"]=="NEEDS A PERSON"
    assert n.status("Factory-A","D0",True)["result"]=="NEEDS A PERSON"




def test_gate_prior_hold_requires_explicit_correction(n):
    supply(n)
    assert n.gate("Factory-A","D1","B-001-R1","bad",True,PHOTO,observed_drum="D1")["status"]=="HOLD"
    assert n.gate("Factory-A","D1","B-001-R1","S1",True,PHOTO,observed_drum="D1")["status"]=="HOLD"
    with pytest.raises(NetworkError):
        n.gate("Factory-A","D1","B-001-R1","S1",True,PHOTO,observed_drum="D1",label_photo_sha256=PHOTO)
    rr=n.gate("Factory-A","D1","B-001-R1","S1",True,PHOTO,observed_drum="D1",review_note="Warehouse rechecked photo and corrected earlier transcription")
    assert rr["status"]=="MATCH RECORDED" and rr["prior_observation_seq"] and rr["review_note"]
    st=n.status("Factory-A","D1",True)
    assert (st["maker"],st["batch"],st["product"],st["seal"],st["owner"])==("Maker-A","B-001-R1","propylene glycol","S1","Factory-A")




def photo_proof(drum="D1",batch="B-001-R1",seal="S1",proof="GROUNDED"):
    return {"source":"photo_ocr","photo_sha256":PHOTO,"engine":"synthetic unit test OCR evidence",
            "fields":{k:{"state":"READ","proof":proof,"value":v,"photo_sha256":PHOTO}
                      for k,v in {"drum_id":drum,"batch":batch,"seal":seal}.items()}}

def test_photo_grounding_or_explicit_manual_review_required(n):
    supply(n)
    typed=n.gate("Factory-A","D1","B-001-R1","S1",True,PHOTO,observed_drum="D1")
    assert typed["status"]=="NEEDS A PERSON"
    good=n.gate("Factory-A","D1","B-001-R1","S1",True,PHOTO,observed_drum="D1",observation_provenance=photo_proof())
    assert good["status"]=="MATCH RECORDED" and len(good["grounded_photo_fields"])==3
    assert good["observation_mode"]=="photo-grounded text"
    ungrounded=n.gate("Factory-A","D1","B-001-R1","S1",True,PHOTO,observed_drum="D1",observation_provenance=photo_proof(proof="UNLOCATED"))
    assert ungrounded["status"]=="NEEDS A PERSON"
    human=n.gate("Factory-A","D1","B-001-R1","S1",True,PHOTO,observed_drum="D1",observation_provenance=photo_proof(proof="UNLOCATED"),review_note="Reviewed physical label and seal in original uploaded image")
    assert human["status"]=="MATCH RECORDED" and human["observation_mode"]=="human review"

def test_ocr_manual_conflict_never_silently_passes(n):
    supply(n)
    conflict=n.gate("Factory-A","D1","B-001-R1","S1",True,PHOTO,observed_drum="D1",observation_provenance=photo_proof(drum="D2"),review_note="Typed observation differs")
    assert conflict["status"]=="HOLD"
    assert "OCR/manual observation conflict: drum_id" in conflict["reasons"]
    assert conflict["observation_provenance"]["fields"]["drum_id"]["value"]=="D2"
    good=n.gate("Factory-A","D1","B-001-R1","S1",True,PHOTO,observed_drum="D1",observation_provenance=photo_proof())
    assert good["status"]=="HOLD"
    wrong_hash=photo_proof();wrong_hash["fields"]["batch"]["photo_sha256"]=REPORT
    with pytest.raises(NetworkError):
        n.gate("Factory-A","D1","B-001-R1","S1",True,PHOTO,observed_drum="D1",observation_provenance=wrong_hash)




def test_two_photos_conflict_and_same_photo_manual_override_blocked(n):
    supply(n)
    p=photo_proof()
    p["photo_conflicts"]=[{"field":"seal","observations":[
        {"value":"S1","photo_sha256":PHOTO},{"value":"S2","photo_sha256":REPORT}]}]
    out=n.gate("Factory-A","D1","B-001-R1","S1",True,PHOTO,observed_drum="D1",label_photo_sha256=REPORT,observation_provenance=p,review_note="Two photos differ")
    assert out["status"]=="HOLD" and "Uploaded photos disagree: seal" in out["reasons"]
    same=n.gate("Factory-A","D1","B-001-R1","S1",True,PHOTO,observed_drum="D1",label_photo_sha256=REPORT,review_note="Attempted manual override")
    assert same["status"]=="HOLD"
    with pytest.raises(NetworkError):
        bad=photo_proof();bad["photo_conflicts"]=[{"field":"seal","observations":[{"value":"S1","photo_sha256":PHOTO},{"value":"S2","photo_sha256":PHOTO}]}]
        n.gate("Factory-A","D1","B-001-R1","S1",True,PHOTO,observed_drum="D1",observation_provenance=bad)




def test_alert_manual_source_digest_and_excerpt_are_scoped(n):
    source=hashlib.sha256(b"synthetic alert text").hexdigest()
    a=n.import_alert("operator","https://example.invalid/notice","Synthetic notice","Maker-A","B-001",source_sha256=source,excerpt="Batch B-001; manually imported synthetic text")
    assert a["source_sha256"]==source and a["source_verified"] is False
    assert n.list_alerts("operator")[0]["excerpt"].startswith("Batch")
    assert not n.list_alerts("Factory-A")
    n.confirm_alert("operator",a["alert_id"],"Human confirmed batch")
    member=n.list_alerts("Factory-A")[0]
    assert member["confirmed"] and member["excerpt"] is None and member["source_sha256"] is None
    with pytest.raises(NetworkError):n.import_alert("operator","https://example.invalid/notice","Fake","Maker-A","B",source_sha256="wrong")

