"""End-to-end check on image-only scans: file in, decision out. No text layer, no answer key, no human confirmation.

    python -m bench.scans --packets 40 --workers 4        (local OCR reader, no GPU)

Order, arrival and sample details are what a warehouse would type in; everything else is read from the scan.
Packets come from the held-out split. The first 40 were used to find and fix problems (results/scans_ocr_before.json),
so the default skips them and measures the next ones, with the code frozen.
"""
import argparse,json,tempfile,time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from .run import ROOT,sha
from .patram_run import roster,read_packet,summarise
SEEN={7,12,3,39,2}

def one(job):
    i,br=job
    with tempfile.TemporaryDirectory() as t:r=read_packet(i,br,Path(t),None,True)
    r["mode"]="ocr";return r

if __name__=="__main__":
    a=argparse.ArgumentParser();a.add_argument("--packets",type=int,default=40);a.add_argument("--workers",type=int,default=4);a.add_argument("--skip",type=int,default=40);a=a.parse_args()
    code={p.name:sha(p) for p in sorted((ROOT/"kadi").glob("*.py"))};t=time.time()
    jobs=[j for j in roster() if j[0] not in SEEN][a.skip:a.skip+a.packets]
    rows=[]
    with ProcessPoolExecutor(a.workers) as ex:
        for r in ex.map(one,jobs):rows.append(r);print(len(rows),r["id"],r["break_type"] or "clean",r["status"],r["seconds"],flush=True)
    s=summarise(rows,"RapidOCR")["ocr"]
    (ROOT/"results/scans_ocr.json").write_text(json.dumps({"summary":s,"wall_seconds":round(time.time()-t),"workers":a.workers,"code":code,"rows":rows},indent=1,default=str),encoding="utf-8")
    print(json.dumps({k:v for k,v in s.items() if k!="per_field"},indent=1))
