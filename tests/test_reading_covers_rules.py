"""The rules once checked a value the reader never looked for, so an over-sold batch passed. Never again."""
import tempfile
from pathlib import Path
import fitz
from bench.patram_run import roster
from bench.physical import virtual
from data.generator.generate import BREAKS,make_packet,make_pdf
from kadi.intake import BY_TYPE,ingest
from kadi.rules import evaluate

def test_every_printed_field_has_a_reader():
    for i,b in [(2*k+1,b) for k,b in enumerate(BREAKS)]+[(0,None),(4,None),(10,None)]:
        packet,_=make_packet(i,b is not None,b,i%4==0 or b in("excess_quantity","missing_repack") or None)
        for d in packet["documents"]:
            unread={k for k in d["fields"] if k not in BY_TYPE[d["type"]]}-{"type","quantity"}  # read as licence_type and net_weight
            assert not unread,(d["type"],unread)

def test_every_break_is_caught_from_the_files_themselves():
    """Digital PDFs in, decision out: nothing from the answer key reaches the rules."""
    for k,b in enumerate(BREAKS):
        packet,answer=make_packet(2*k+1,True,b)
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/"p.pdf";make_pdf(packet,p);data=p.read_bytes()
        built={"documents":[],"order":virtual(packet["order"]),"arrival":virtual(packet["arrival"])}
        if packet.get("sample"):built["sample"]=virtual(packet["sample"])
        o=ingest(data,filename="p.pdf",proof=False)
        for n,d in enumerate(o.get("documents",[o])):
            for f in d["fields"].values():
                if f["state"]=="READ":f["proof"]="GROUNDED"
            d["id"]=f"d{n}";d.pop("hash",None);built["documents"].append(d)
        got=evaluate(built)
        assert not got["status"].startswith("CHAIN"),(b,got["status"])
        assert any(f["rule"]==answer["expected_rule"] for f in got["findings"]),(b,[f["message"] for f in got["findings"]])

def dropped(demo):
    import glob
    docs=[]
    for f in sorted(glob.glob(f"data/demo/{demo}/*.p[dn][fg]")):
        if f.endswith(".pdf") and glob.glob(f[:-4]+".png"):continue
        d=ingest(f,proof=False);docs.append(d)
        for x in d["fields"].values():
            if x["state"]=="READ":x["proof"]="GROUNDED"
    return evaluate({"documents":docs,"order":{},"arrival":{}})
def test_dropping_only_files_never_blames_a_good_delivery():
    r=dropped("complete");assert r["status"]=="NEEDS A PERSON" and all(f["message"].startswith("Confirm ") for f in r["findings"]),r["findings"]
def test_dropping_only_files_still_finds_the_broken_link():
    r=dropped("four_firms");assert r["status"]=="HOLD" and r["story"]["headline"]["title"]=="Link 3 is broken"
