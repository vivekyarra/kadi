"""Build bharatgen.ipynb: the Patram GPU run for Kaggle (GPU T4 x2, internet on, secret HF_TOKEN).

    python notebooks/build_notebook.py --mode smoke|full [--hours 5] [--out FOLDER]

The project source is embedded so the notebook runs on its own; it is the same code as this repository.
"""
import argparse,base64,hashlib,io,json,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
FILES=[*ROOT.glob("kadi/*.py"),*ROOT.glob("bench/*.py"),*ROOT.glob("config/*"),ROOT/"data/generator/generate.py",ROOT/"data/public_index/real_answers.json"]

def source():
    b=io.BytesIO()
    with zipfile.ZipFile(b,"w",zipfile.ZIP_DEFLATED,compresslevel=9) as z:
        for p in sorted(FILES):
            if p.is_file():
                i=zipfile.ZipInfo(p.relative_to(ROOT).as_posix(),(2026,12,28,0,0,0));i.compress_type=zipfile.ZIP_DEFLATED;z.writestr(i,p.read_bytes())
    return b.getvalue()

SETUP='''import subprocess,sys
subprocess.run([sys.executable,"-m","pip","install","-q","transformers==4.57.6","accelerate","einops","bitsandbytes","pymupdf","onnxruntime","pyclipper","shapely","pyyaml","six"],check=True)
# The OCR package is pure Python; its version limit only excludes newer Python releases.
subprocess.run([sys.executable,"-m","pip","install","-q","--no-deps","--ignore-requires-python","rapidocr-onnxruntime==1.4.4"],check=True)
import torch;print(sys.version.split()[0],torch.__version__,[torch.cuda.get_device_name(i) for i in range(torch.cuda.device_count())])'''
UNPACK='''import base64,hashlib,io,zipfile,os
from pathlib import Path
data=base64.b64decode(SOURCE);assert hashlib.sha256(data).hexdigest()=="%s"
ROOT=Path("/kaggle/working/kadi_src");ROOT.mkdir(exist_ok=True);zipfile.ZipFile(io.BytesIO(data)).extractall(ROOT)
os.chdir(ROOT);sys.path.insert(0,str(ROOT));from kadi.reader import ocr_crop
from PIL import Image,ImageDraw,ImageFont
im=Image.new("RGB",(260,40),"white");ImageDraw.Draw(im).text((8,4),"Batch: PG-4321",fill="black",font=ImageFont.load_default(26))
said=ocr_crop(im)["text"];print("OCR check:",said);assert "4321" in said'''
SECRET='''from kaggle_secrets import UserSecretsClient
try:os.environ["HF_TOKEN"]=UserSecretsClient().get_secret("HF_TOKEN")  # never printed
except Exception as e:raise SystemExit("Add-ons > Secrets: tick HF_TOKEN for this notebook, then run this cell again. ("+type(e).__name__+")")
from huggingface_hub import HfApi
REVISION=HfApi().model_info("bharatgenai/Patram1.5-7B",token=os.environ["HF_TOKEN"]).sha
print("Patram revision",REVISION)'''
LOAD='''import time,json
from kadi.patram import PageReader,PatramConfig
def reader(dtype="float16"):
    return PageReader(PatramConfig(backend="hf",revision=REVISION,allow_download=True,trust_remote_code=True,dtype=dtype,max_new_tokens=700,raw_log_dir="/kaggle/working/raw"))
patram=reader();t=time.time();patram._load_hf();print("loaded in",round(time.time()-t),"s",patram._runtime)
for i in range(torch.cuda.device_count()):print(i,round(torch.cuda.memory_allocated(i)/2**30,1),"GB")'''
SMOKE='''import urllib.request
from bench.patram_run import REAL,real_page,packet_pages,whole_page_blackout,read_packet
work=Path("/kaggle/working/pages");work.mkdir(exist_ok=True);rows=[]
for nm,url,page,truth,marker in REAL:
    d=urllib.request.urlopen(urllib.request.Request(url,headers={"User-Agent":"Mozilla/5.0"}),timeout=60).read()
    r=real_page(nm,d,page,truth,marker,patram);rows.append(r);print(json.dumps(r,indent=1))
for r in whole_page_blackout(2,work,patram):rows.append(r);print(json.dumps(r,default=str))
t=time.time();r=read_packet(3,"missing_movement",work,patram,True);rows.append(r);print(r["status"],r["seconds"],"s for",r["pages"],"pages")
for x in r["fields"]:
    if x["present"] and not x["accepted"]:print({k:x.get(k) for k in("doc","field","truth","model_state","model_text","read_value","proof","checks")})
for c in patram.calls[:6]:print("RAW",c["elapsed_seconds"],"s",c.get("generated_tokens"),repr(c["raw"])[:700],c["error"])
big=[c["elapsed_seconds"] for c in patram.calls if len(c["keys"])>1];one=[c["elapsed_seconds"] for c in patram.calls if len(c["keys"])==1]
print("page call mean",sum(big)/len(big),"n",len(big),"| single-field mean",sum(one)/max(1,len(one)),"n",len(one))
json.dump({"rows":rows,"calls":patram.calls},open("/kaggle/working/smoke.json","w"),default=str)'''
CHOOSE='''from bench.patram_run import run,health,precision_run
score=health(patram,work);print("reading check at float16:",round(score,2))
if score<0.5:  # T4 has no native BF16; if half precision misbehaves, use slower emulated BF16, then 4-bit
    for d in ("bfloat16","int4"):
        patram.unload();patram=reader(d);score=health(patram,work);print("reading check at",d,round(score,2))
        if score>=0.5:break
assert score>=0.5,"Patram is not reading these pages: inspect the raw replies above before spending more GPU time"
MAIN=patram.config.dtype'''
ZIP='''import shutil
def pack():
    shutil.make_archive("/kaggle/working/patram_results","zip","/kaggle/working/patram");print("saved patram_results.zip")
pack()'''
REALC='''from pathlib import Path
summary=run(patram,"/kaggle/working/patram",hours=%s,max_packets=0,name="Patram 1.5 "+MAIN)
print(json.dumps(summary.get("real_certificates"),indent=1,default=str))'''
PRECISION='''table=[]
for d in dict.fromkeys([MAIN,"int4"]):
    try:
        if d!=patram.config.dtype:patram.unload();patram=reader(d)
        patram._cache.clear();table.append(precision_run(patram,work,packets=1))
    except Exception as e:table.append({"precision":d,"error":type(e).__name__+": "+str(e)[:200]})
    print(table[-1]);json.dump(table,open("/kaggle/working/patram/precision.json","w"),indent=1)
patram.unload();patram=reader(MAIN);pack()'''
FULL='''summary=run(patram,"/kaggle/working/patram",hours=%s,name="Patram 1.5 "+MAIN)
print(json.dumps(summary,indent=1,default=str));pack()'''
def cell(kind,s):
    c={"cell_type":kind,"metadata":{},"source":s.splitlines(True)}
    if kind=="code":c.update(outputs=[],execution_count=None)
    return c
def build(mode,hours):
    z=source();b=base64.b64encode(z).decode()
    cells=[cell("markdown","# Kadi (कड़ी): Patram 1.5 on Kaggle\nReads scanned delivery papers with Patram, then hides and changes each deciding value to see whether Patram notices. All documents are synthetic, except public certificates fetched from their publisher. Needs **GPU T4 x2**, internet, and the secret `HF_TOKEN`."),
        cell("code",SETUP),cell("markdown","The Kadi source, embedded so this notebook runs alone. It is unpacked to `kadi_src/` where you can read it."),
        cell("code","SOURCE=\"\"\""+"\n".join(b[i:i+160] for i in range(0,len(b),160))+"\"\"\"\n"+UNPACK%hashlib.sha256(z).hexdigest()),
        cell("code",SECRET),cell("code",LOAD),cell("code",SMOKE)]
    if mode=="full":cells+=[cell("code",CHOOSE),cell("markdown","## 41 real public certificates"),cell("code",REALC%round(min(1.2,hours*.8),2)),cell("code",ZIP),cell("markdown","## Same pages, three precision settings"),cell("code",PRECISION),cell("markdown","## Scanned packets, and hiding values on the whole page\nStops itself when the time is up. Results are saved after every packet."),cell("code",FULL%hours)]
    return {"nbformat":4,"nbformat_minor":5,"metadata":{"kernelspec":{"display_name":"Python 3","language":"python","name":"python3"},"language_info":{"name":"python"}},"cells":cells}
if __name__=="__main__":
    a=argparse.ArgumentParser();a.add_argument("--mode",default="full",choices=("smoke","full"));a.add_argument("--hours",type=float,default=2);a.add_argument("--out",default=str(ROOT/"notebooks"));a=a.parse_args()
    p=Path(a.out)/"bharatgen.ipynb";p.write_text(json.dumps(build(a.mode,a.hours),ensure_ascii=False,indent=1),encoding="utf-8");print(p,p.stat().st_size)
