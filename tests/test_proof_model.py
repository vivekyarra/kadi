"""The hide / change / zoom tests with a page model, and on a machine without Arial."""
import pytest
from PIL import ImageFont
from kadi.intake import _load,ingest
from kadi.proof import prove_field
from kadi.reader import ocr_crop
from test_proof import pdf_bytes

class Model:
    """Reads the row with OCR, and gives the chosen reply when the value is hidden."""
    def __init__(self,hidden):self.hidden=hidden
    def page_fields(self,*a):raise AssertionError("proof must ask about one row")
    def read(self,img,key,region=None,context=None):
        from kadi.intake import field_match
        text="\n".join(l["text"] for l in __import__("kadi.reader",fromlist=["ocr_lines"]).ocr_lines(img.crop(region) if region else img))
        for line in text.split("\n"):
            m=field_match(line,key)
            if m and m[0].strip():return {"state":"READ","text":m[0].strip(),"answered":True}
        return dict(self.hidden)

def batch(model):
    raw=pdf_bytes();img,lines=_load(raw,"one.pdf")[0]
    f=ingest(raw,"one.pdf",proof=False)["fields"]["batch"]
    return prove_field("batch",f,{1:img} if f["locations"][0]["page"]==1 else {f["locations"][0]["page"]:img},reader=model)

@pytest.mark.parametrize("hidden,ok",[
    ({"state":"UNREADABLE","text":None,"answered":True},True),
    ({"state":"NOT_ON_PAGE","text":None,"answered":True},True),
    ({"state":"UNREADABLE","text":None,"answered":False},False),   # a failed reply proves nothing
    ({"state":"UNREADABLE","text":None},False),
    ({"state":"READ","text":"PG-4321","answered":True},False),     # still answers from memory
    ({"state":"READ","text":"ZZ-9","answered":True},False)])       # invents something else
def test_hidden_value(hidden,ok):
    c=batch(Model(hidden))["proof_details"]["checks"]
    assert c["cover"] is ok and c["baseline"] and c["swap"] and c["control"] and c["zoom"],c

def test_change_test_works_without_system_fonts(monkeypatch):
    real=ImageFont.truetype
    def none(f=None,*a,**k):
        if isinstance(f,str) and f.endswith(".ttf"):raise OSError("no such font")
        return real(f,*a,**k)
    monkeypatch.setattr(ImageFont,"truetype",none)
    f=ingest(pdf_bytes(),"one.pdf",proof=True)["fields"]["batch"]
    assert f["proof"]=="GROUNDED",f["proof_details"]["checks"]
