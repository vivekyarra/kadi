"""Failures found by outside checking of the first build. Each one was wrong before it was fixed."""
import json
from datetime import date
import fitz,pytest
from data.generator.generate import make_packet
from kadi.intake import ingest
from kadi.patram import PageReader,PatramConfig
from kadi.rules import evaluate
from kadi.values import identity,parse_day

def packet(repack=False):
    p,_=make_packet(7001,False,None,repack);by={}
    for d in p["documents"]:by.setdefault(d["type"],[]).append(d["fields"])
    return p,by
def status(p):return evaluate(p)["status"]
def rules(p,s):return {f["rule"] for f in evaluate(p)["findings"] if f["severity"]==s}

@pytest.mark.parametrize("text,want",[("2026-10-05",date(2026,10,5)),("2026/10/05",date(2026,10,5)),("05/10/2026",date(2026,10,5)),("05.10.26",date(2026,10,5)),
    ("5 Oct 2026",date(2026,10,5)),("16-NOV-2022",date(2022,11,16)),("20/Oct/2025",date(2025,10,20)),("October 5, 2026",date(2026,10,5)),("10/25/2026",date(2026,10,25))])
def test_dates_as_people_write_them(text,want):assert parse_day(text)[0]==want
def test_month_only_expiry_runs_to_month_end():assert parse_day("Oct 2027",end=True)[0]==date(2027,10,31)
def test_unreadable_date_is_a_question_not_an_accusation():
    p,by=packet();by["invoice"][0]["date"]="sometime in October";assert status(p)=="NEEDS A PERSON"
def test_indian_dates_on_trade_papers():
    p,by=packet()
    for f in by["invoice"]+by["delivery_note"]:f["date"]="01/10/2026"
    assert status(p).startswith("CHAIN COMPLETE")
def test_ambiguous_date_on_a_certificate_goes_to_a_person():
    p,by=packet();by["coa"][0]["expiry"]="01/09/2027";assert status(p)=="NEEDS A PERSON"

def test_passed_retest_date_is_a_hold():
    p,by=packet();by["coa"][0]["retest_date"]="2026-09-15";assert status(p)=="HOLD" and "R9" in rules(p,"RED")
def test_retest_date_alone_is_enough():
    p,by=packet();f=by["coa"][0];f["retest_date"]=f.pop("expiry");assert status(p).startswith("CHAIN COMPLETE")
def test_unexplained_repack_loss_is_questioned():
    p,by=packet(True);by["repack_record"][0].update(quantity_in=215,quantity_out=50,quantity_lost=3)
    for t in("invoice","delivery_note"):by[t][0]["quantity"]=215;by[t][1]["quantity"]=50
    p["arrival"]["quantity"]=50;by["label"][0].update(quantity=50,net_weight=50)
    assert status(p)=="NEEDS A PERSON" and "R6" in rules(p,"AMBER")

def test_firm_names():
    assert identity("firm","Asha Pvt. Ltd.")==identity("firm","ASHA PVT LTD")
    a,b=identity("firm","Asha Ltd"),identity("firm","Asha");assert a[0]==b[0] and a[1]!=b[1]
    assert identity("firm","Fisher Scientific L.L.C.")[0]=="fisherscientific"
    assert identity("firm","Asha Chemicals")[0]!=identity("firm","Asha Pharma")[0]
def test_suffix_difference_asks_different_firm_holds():
    p,by=packet();by["licence"][0]["holder"]+=" Ltd";assert status(p)=="NEEDS A PERSON"
    p,by=packet();by["invoice"][0]["seller"]="Someone Else";assert status(p)=="HOLD"
def test_grade_overlap_asks_wrong_grade_holds():
    p,by=packet();by["invoice"][0]["grade"]="USP/EP";assert status(p)=="NEEDS A PERSON"
    p,by=packet();by["invoice"][0]["grade"]="Industrial";assert status(p)=="HOLD"
def test_units():
    p,by=packet()
    for t in("invoice","delivery_note"):by[t][0].update(quantity=str(by[t][0]["quantity"]/1000),unit="MT")
    assert status(p).startswith("CHAIN COMPLETE")
    by["invoice"][0]["unit"]="L";assert status(p)=="NEEDS A PERSON"

def table_pdf(result="< 0.10 %",limit="<= 0.10 %",name="Diethylene Glycol",extra=()):
    d=fitz.open();p=d.new_page()
    for x,y,t in ((40,40,"Example Chemicals Ltd"),(200,150,"Certificate of Analysis"),(40,180,"Lot Number"),(200,180,"AB-778"),(40,195,"Expiration date"),(200,195,"16-NOV-2028"),
        (40,230,"Test"),(280,230,"Specification"),(450,230,"Result"),(40,250,"USP - Identification B - "+name),(280,250,limit),(450,250,result),*extra):p.insert_text((x,y),t,fontsize=9)
    return d.tobytes()
def fields(b):return ingest(b,filename="t.pdf",proof=False)["fields"]
def test_test_table_reads_result_not_limit():
    f=fields(table_pdf("0.03 %"));assert f["deg"]["value"]==0.03 and f["deg"]["method"]=="test table"
    assert f["batch"]["value"]=="AB-778" and f["expiry"]["raw"]=="16-NOV-2028" and f["issuer"]["value"]=="Example Chemicals Ltd"
def test_ppm_is_converted_and_unitless_uses_the_limit_column():
    assert fields(table_pdf("200 ppm","NMT 1000 ppm"))["deg"]["value"]==pytest.approx(0.02)
    assert fields(table_pdf("200","1000 ppm"))["deg"]["value"]==pytest.approx(0.02)
def test_blank_result_is_not_filled_from_the_limit():
    d=fitz.open(stream=table_pdf("x"),filetype="pdf");f=fields(d.tobytes());assert f["deg"]["state"]!="READ"
def test_printed_but_unparsed_is_unreadable_and_truly_absent_is_absent():
    f=fields(table_pdf(name="(all listed)"));assert f["deg"]["state"]=="UNREADABLE"
    d=fitz.open();p=d.new_page();p.insert_text((40,40),"CERTIFICATE OF ANALYSIS");p.insert_text((40,80),"Batch: A1");assert fields(d.tobytes())["deg"]["state"]=="NOT_ON_PAGE"
def test_letterhead_never_becomes_the_original_maker():
    assert fields(table_pdf())["original_maker"]["state"]!="READ"

class Stub(PageReader):
    def __init__(self,reply):super().__init__(PatramConfig(backend="vllm",revision="0"*40,raw_log_dir=None));self.reply=reply
    def _infer(self,images,blobs,prompt):return self.reply,{}
@pytest.mark.parametrize("reply,state",[('{"batch":"A1"}',"READ"),('Sure!\n```json\n{"batch":"A1"}\n```',"READ"),('{"batch":"NOT_ON_PAGE"}',"NOT_ON_PAGE"),('{"batch":"not on page"}',"NOT_ON_PAGE"),
    ('{"batch":null}',"NOT_ON_PAGE"),('{"batch":"UNREADABLE"}',"UNREADABLE"),('{"other":"A1"}',"UNREADABLE"),('{"batch":"A1"',"UNREADABLE"),("A1","UNREADABLE"),("","UNREADABLE")])
def test_model_reply_parsing_never_invents(reply,state):
    from PIL import Image
    assert Stub(reply).page_fields(Image.new("RGB",(200,200),"white"),["batch"])["batch"]["state"]==state
def test_model_that_ignores_the_page_is_never_grounded():
    pytest.importorskip("rapidocr_onnxruntime")
    d=fitz.open();p=d.new_page(width=520,height=250);p.insert_text((25,35),"CERTIFICATE OF ANALYSIS",fontsize=20);p.insert_text((25,85),"Batch: PG-4321",fontsize=22)
    f=ingest(d.tobytes(),filename="a.pdf",reader=Stub('{"batch":"PG-4321"}'))["fields"]["batch"]
    assert f["proof"]=="UNGROUNDED"

@pytest.mark.parametrize("text,order,want,unsure",[("20130204","DMY",date(2013,2,4),False),("09302015","DMY",date(2015,9,30),False),("DEC. 04, 2013","DMY",date(2013,12,4),False),("APR.10.2014","DMY",date(2014,4,10),False),
    ("Dec/2026","DMY",date(2026,12,1),False),("05082015","MDY",date(2015,5,8),True),("05082015","DMY",date(2015,8,5),True)])
def test_dates_seen_on_real_certificates(text,order,want,unsure):assert parse_day(text,order=order)==(want,unsure)
def test_result_in_words_is_read_but_not_accepted_as_a_number():
    f=fields(table_pdf("Not Detected"));assert f["deg"]["state"]=="READ" and f["deg"]["value"]=="Not detected"
    p,by=packet();by["coa"][0]["deg"]="Pass";assert status(p)=="NEEDS A PERSON"
def test_less_than_a_number_above_the_limit_proves_nothing():
    p,by=packet();by["coa"][0]["deg"]={"value":1.0,"raw":"LT 1.0","state":"READ","proof":"GROUNDED"};assert status(p)=="NEEDS A PERSON"
    p,by=packet();by["coa"][0]["deg"]={"value":1.0,"raw":"1.0","state":"READ","proof":"GROUNDED"};assert status(p)=="HOLD"
def test_lot_without_colon():
    for t,w in (("Lot 133194589","133194589"),("LOT #: 132954161","132954161"),("Lot# 152303713","152303713"),("Batch BL50213524","BL50213524")):
        d=fitz.open();p=d.new_page();p.insert_text((40,40),"CERTIFICATE OF ANALYSIS");p.insert_text((40,80),t);assert fields(d.tobytes())["batch"]["value"]==w
    d=fitz.open();p=d.new_page();p.insert_text((40,40),"CERTIFICATE OF ANALYSIS");p.insert_text((40,80),"Lot Number and Traceability");assert fields(d.tobytes())["batch"]["state"]!="READ"
