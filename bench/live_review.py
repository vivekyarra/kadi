"""End-to-end synthetic operator acceptance test; never a runtime oracle or real release.
The independent answer key is read only by this test after file inference to decide
whether to simulate a human confirmation; the API and reader never receive it.
"""
from __future__ import annotations
import json, os, time, tempfile, hashlib
from pathlib import Path
from fastapi.testclient import TestClient
from .physical import equivalent
from .run import ROOT, read
def run():
    from kadi import api
    manifest=read("data/demo/manifest.json")["demos"]
    m=next(x for x in manifest if x["id"]=="complete")
    oracle=read(m["packet_file"])
    # Map each physical filename to its independently generated test key.
    truth={Path(x["path"]).name:next(d for d in oracle["documents"] if d["id"]==x["id"]) for x in m["documents"]}
    checks=[]; started=time.monotonic()
    def expect(c,action,**body):
        response=c.post("/api/network/"+action,json=body)
        if not response.is_success:raise RuntimeError(action+": "+response.text)
        return response.json()["result"]
    with tempfile.TemporaryDirectory(prefix="kadi_live_") as td:
        api.ROOT=Path(td)/"private"
        with TestClient(api.app) as c:
            res=c.post("/api/demo/complete");res.raise_for_status(); j=res.json()
            while True:
                job=c.get("/api/jobs/"+j["job_id"]).json()
                if job["status"] in {"complete","failed"}:break
                if time.monotonic()-started>300:raise TimeoutError("Delivery intake")
                time.sleep(.25)
            if job["status"]!="complete":raise RuntimeError(str(job))
            did=j["delivery_id"]; d=c.get("/api/deliveries/"+did).json()
            before=d["result"]["status"]; confirms=[]; rejected=[]
            for doc in d["packet"]["documents"]:
                expected=truth[doc["filename"]]["fields"]
                for k,f in doc["fields"].items():
                    if f.get("state")!="READ" or f.get("proof")=="GROUNDED":continue
                    alias={"licence_type":"type"}.get(k,k)
                    v=expected.get(alias)
                    if v is None or not equivalent(alias,f.get("value"),v):
                        rejected.append({"doc":doc["filename"],"field":k});continue
                    # Simulated reviewer; test-only comparison to independent key, no correction by oracle.
                    rr=c.post(f"/api/deliveries/{did}/review",json={"document_id":doc["id"],"field":k,"action":"confirm","reason":"Synthetic acceptance test: test operator checked this matching printed value against independent fixture answer."})
                    rr.raise_for_status()
                    confirms.append({"document":doc["filename"],"field":k,"value":f["value"]})
            d=c.get(f"/api/deliveries/{did}").json()
            checks.append({"step":"actual files then explicit simulated reviewer confirmations","initial_status":before,"reviewed_status":d["result"]["status"],"signed_audit":d["audit_valid"],"documents":len(d["packet"]["documents"]),"confirmed_fields":confirms,"not_confirmed":rejected,"findings":d["result"]["findings"]})
            a=m["arrival"]; maker=a["maker"]; factory=a["buyer"]; drum=a["drum_number"];batch=a["batch"];seal=a["seal_number"]
            lab_doc=next(x for x in d["packet"]["documents"] if x["type"]=="lab_report")
            field=lambda k:lab_doc["fields"][k]["value"]
            lab=field("lab"); sample=field("sample_number")
            for tenant,role in [(maker,"maker"),(factory,"factory"),(lab,"lab")]:expect(c,"register_tenant",tenant=tenant,role=role)
            file_hashes={}
            for x in m["documents"]:
                path=ROOT/x["path"]
                if x["type"] in {"label","seal","lab_report","coa","invoice","delivery_note"}:
                    r=c.post("/api/network/photo",files={"file":(path.name,path.read_bytes())});r.raise_for_status()
                    file_hashes[x["type"]]=r.json()
            expect(c,"make",tenant=maker,drum_id=drum,batch=batch,product=a["product"],quantity_kg=a["quantity"],seal=seal,evidence=[file_hashes["coa"]["sha256"]])
            expect(c,"handoff",tenant=maker,drum_id=drum,buyer=factory,seal=seal,evidence=[file_hashes["invoice"]["sha256"]])
            expect(c,"receive",tenant=factory,drum_id=drum,evidence=[file_hashes["delivery_note"]["sha256"]])
            gate=expect(c,"gate",tenant=factory,drum_id=drum,observed_batch=batch,observed_seal=seal,observed_drum=drum,intact=True,photo_sha256=file_hashes["seal"]["sha256"],label_photo_sha256=file_hashes["label"]["sha256"],review_note="Synthetic test operator explicitly inspected fictional printed seal and label.")
            expect(c,"sample",tenant=factory,drum_id=drum,sample_id=sample,lab=lab,evidence=[file_hashes["label"]["sha256"]])
            lb=expect(c,"lab_result",tenant=lab,sample_id=sample,drum_id=drum,deg_pct=field("deg"),eg_pct=field("eg"),report_sha256=file_hashes["lab_report"]["sha256"],method=field("method"))
            r=c.post(f"/api/deliveries/{did}/link-network",json={"tenant":factory,"drum_id":drum});r.raise_for_status()
            linked=r.json()
            checks.append({"step":"exact photographed drum, supplier handoff, sample, lab report and document link","gate":gate,"lab":lb,"status":linked["result"]["status"],"network_status":linked.get("network_status"),"signed_audit":linked["audit_valid"],"release_authorized":False})
            # Record fictional medicine production and trace it; not a release step.
            use=expect(c,"use",tenant=factory,drum_id=drum,medicine_batch="FICTIONAL-KADI-MED-TEST",quantity_kg=1,evidence=[file_hashes["lab_report"]["sha256"]])
            rec=expect(c,"recall",tenant="operator",maker=maker,batch=batch)
            led=expect(c,"ledger",tenant="operator",maker=maker,batch=batch)
            watch=c.post("/api/watch/parse",json={"source_url":"https://example.invalid/synthetic-test-alert","text":f"Manufacturer: {maker}\nBatch Number: {batch}\nSYNTHETIC NOT OFFICIAL"});watch.raise_for_status()
            parsed=watch.json(); alert=expect(c,"import_alert",tenant="operator",source_url="https://example.invalid/synthetic-test-alert",title="Fictional alert for acceptance test",maker=parsed["maker_candidates"][0]["value"],batch=parsed["batch_candidates"][0]["value"],source_sha256=parsed["source_sha256"],excerpt=parsed["batch_candidates"][0]["excerpt"])
            confirmed=expect(c,"confirm_alert",tenant="operator",alert_id=alert["alert_id"],review_note="Simulated confirmation of fictional alert only")
            audit=expect(c,"verify_audit")
            checks.append({"step":"ledger, trace and watch","ledger":led,"recall":rec,"alert":confirmed,"network_audit":audit,"use":use})
    receipt={"schema":"kadi_actual_api_synthetic_operator_acceptance_v1","seconds":round(time.monotonic()-started,2),"note":"Synthetic operator approvals were deliberately simulated only for exact fixture values after actual file extraction and proof. No real human pharmacist, official alert or production release; API does not receive oracle.","checks":checks}
    (ROOT/"results"/"live_review_acceptance.json").write_text(json.dumps(receipt,ensure_ascii=False,indent=2,default=str),encoding="utf-8")
    print(json.dumps({"seconds":receipt["seconds"],"initial":checks[0]["initial_status"],"reviewed":checks[0]["reviewed_status"],"linked":checks[1]["status"],"confirmed_fields":len(checks[0]["confirmed_fields"]),"network_audit":checks[2]["network_audit"]["valid"],"ledger":checks[2]["ledger"],"recall":checks[2]["recall"]},indent=2))
if __name__=="__main__":run()

