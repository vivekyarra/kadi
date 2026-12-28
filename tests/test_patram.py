from pathlib import Path
import json, os
import pytest
from PIL import Image
from kadi.patram import PatramReader, PatramConfig, _strict_reading, _local_endpoint, PatramError

class FakeReader(PatramReader):
    def __init__(self,cfg,raw):
        super().__init__(cfg); self.answer=raw; self.calls=[]
    def _infer(self,ims,blobs,prompt):
        self.calls.append(([(i.size) for i in ims],prompt))
        return self.answer,{"fixture_backend":"synthetic test stub; no model"}

def config(tmp_path):
    return PatramConfig(backend="vllm",revision="a"*40,raw_log_dir=str(tmp_path))

@pytest.mark.parametrize("raw,state,text",[
    ('{"state":"READ","text":"<0.10 %"}',"READ","<0.10 %"),
    ('{"state":"NOT_ON_PAGE","text":null}',"NOT_ON_PAGE",None),
    ('{"state":"UNREADABLE","text":null}',"UNREADABLE",None),
    ('I do not know',"UNREADABLE",None),
    ('{"state":"NOT_ON_PAGE","text":"0%"}',"UNREADABLE",None),
    ('{"state":"READ","state":"NOT_ON_PAGE","text":null}',"UNREADABLE",None),
    ('{"state":"READ","text":NaN}',"UNREADABLE",None),
    ('{"state":"READ","text":""}',"UNREADABLE",None),
    ('{"state":"READ","text":"0.10%","extra":"pass"}',"UNREADABLE",None),
])
def test_strict_parse(raw,state,text):
    assert _strict_reading(raw)[:2]==(text,state)

def test_disabled_no_inference(tmp_path):
    r=FakeReader(PatramConfig(raw_log_dir=str(tmp_path)),"{}")
    got=r.read(Image.new("RGB",(10,10)),"Batch")
    assert got.state=="UNREADABLE" and got.raw is None and not r.calls
    assert not got.receipt["performed_inference"]

def test_region_and_raw_receipt(tmp_path):
    r=FakeReader(config(tmp_path),'{"state":"READ","text":"LOT-123"}')
    got=r.read(Image.new("RGB",(100,80)),"Batch",region=(10,5,30,25))
    assert got.state=="READ" and got.text=="LOT-123"
    assert got.receipt["performed_inference"]
    assert r.calls[0][0]==[(20,20)]
    assert "printed in the page" in r.calls[0][1]
    p=Path(got.receipt["log_file"])
    data=json.loads(p.read_text(encoding="utf-8"))
    assert data["raw_response"]==got.raw
    x=data["receipt"]["image_inputs"][0]
    assert x["region_xyxy"]==[10,5,30,25]
    assert x["source_raster_sha256"]!=x["exact_request_sha256"]

def test_multi_image_and_bad_region(tmp_path):
    r=FakeReader(config(tmp_path),'{"state":"UNREADABLE","text":null}')
    im=Image.new("RGB",(20,20))
    r.group_pages([im,im])
    assert len(r.calls[0][0])==2
    x=r.read(im,"Batch",region=(0,0,21,20))
    assert x.state=="UNREADABLE" and len(r.calls)==1

def test_log_failure_disallows_read(tmp_path):
    blocked=tmp_path/"not_dir";blocked.write_text("x")
    cfg=PatramConfig(backend="vllm",revision="a"*40,raw_log_dir=str(blocked))
    got=FakeReader(cfg,'{"state":"READ","text":"101"}').read(Image.new("RGB",(6,6)),"Batch")
    assert got.state=="UNREADABLE" and got.text is None and got.raw is not None
    assert got.receipt["log_error"]

@pytest.mark.parametrize("url",[
    "https://external.example/v1/chat/completions","http://127.0.0.1/x",
    "http://evil@127.0.0.1/v1/chat/completions","http://127.0.0.1/v1/chat/completions?token=x"])
def test_vllm_requires_private_loopback(url):
    with pytest.raises(PatramError):_local_endpoint(url)

def test_hf_requires_pin_and_opt_in(tmp_path):
    with pytest.raises(PatramError):PatramConfig(backend="hf").validate()
    with pytest.raises(PatramError):PatramConfig(backend="hf",trust_remote_code=True).validate()
    PatramConfig(backend="hf",trust_remote_code=True,revision="a"*40).validate()

